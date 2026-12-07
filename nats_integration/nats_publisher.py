import asyncio
import logging

import nats
from django.conf import settings
from nats.errors import Error as NatsError

logger = logging.getLogger(__name__)


async def _log_connection_error(e):
    logger.debug("NATS connection attempt failed: %r", e)


# Fail fast instead of blocking the request when the NATS server is unreachable.
# Note: in nats-py ``max_reconnect_attempts=0`` means "retry forever".
CONNECT_OPTIONS = {
    "connect_timeout": 2,
    "allow_reconnect": False,
    "max_reconnect_attempts": 1,
    "reconnect_time_wait": 0.5,
    "error_cb": _log_connection_error,
}
CONNECT_DEADLINE = 6


async def publish_to_nats(subject, data):
    """Publish a message to a given NATS subject.

    Returns ``True`` when the message was published, ``False`` otherwise.
    Connection and publish errors are logged and never propagated, so a NATS
    outage does not break the API request that triggered the publish.
    """
    try:
        nc = await asyncio.wait_for(
            nats.connect(settings.NATS_SERVER_URL, **CONNECT_OPTIONS),
            timeout=CONNECT_DEADLINE,
        )
    except (NatsError, OSError, asyncio.TimeoutError) as e:
        logger.error("Could not connect to NATS server: %s", e)
        return False

    try:
        await nc.publish(subject, data.encode())
        await nc.flush()
        logger.info("Published message to subject '%s': %s", subject, data)
        return True
    except (NatsError, asyncio.TimeoutError) as e:
        logger.error("Error publishing to NATS subject '%s': %s", subject, e)
        return False
    finally:
        await nc.close()


async def listen_to_nats(subject):
    """Listen to a given NATS subject and log received messages."""
    nc = await nats.connect(settings.NATS_SERVER_URL)
    logger.info("Connected to NATS server: %s", nc.is_connected)

    async def message_handler(msg):
        logger.info(
            "Received a message on '%s %s': %s",
            msg.subject,
            msg.reply,
            msg.data.decode(),
        )

    await nc.subscribe(subject, cb=message_handler)

    try:
        # Keep the connection alive to continuously listen.
        await asyncio.Event().wait()
    finally:
        await nc.close()

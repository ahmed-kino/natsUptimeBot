import asyncio
import logging

import nats
from django.conf import settings
from nats.errors import Error as NATSError

logger = logging.getLogger(__name__)

# Publishing happens inside a request/response cycle, so a missing or slow
# NATS server must not block the API for minutes while the client retries.
CONNECT_TIMEOUT_SECONDS = 2


async def _connect():
    return await nats.connect(
        settings.NATS_SERVER_URL,
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        allow_reconnect=False,
    )


async def publish_to_nats(subject, data):
    """Publish a message to a given NATS subject.

    Failures are logged rather than raised so that a NATS outage never breaks
    the database write that triggered the publish.
    """
    try:
        nc = await _connect()
    except (NATSError, OSError, asyncio.TimeoutError) as e:
        logger.error("Could not connect to NATS at %s: %s", settings.NATS_SERVER_URL, e)
        return False

    try:
        await nc.publish(subject, data.encode())
        await nc.flush()
        logger.info("Published message to subject '%s': %s", subject, data)
        return True
    except (NATSError, asyncio.TimeoutError) as e:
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

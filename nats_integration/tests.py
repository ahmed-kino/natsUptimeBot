import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from django.test import SimpleTestCase, TestCase, override_settings
from nats.errors import NoServersError, TimeoutError

from api.models import Check, Result, Target

from .nats_publisher import publish_to_nats


@patch("nats_integration.signals.publish_to_nats", new_callable=AsyncMock)
class SignalsTest(TestCase):
    def setUp(self):
        self.target = Target.objects.create(domain_name="https://example.com")

    def _create_check(self):
        return Check.objects.create(target=self.target, name="http", data={"k": "v"})

    def test_check_created_publishes(self, publish_mock):
        check = self._create_check()

        publish_mock.assert_awaited_once()
        subject, payload = publish_mock.await_args.args
        self.assertEqual(subject, "check.created")
        body = json.loads(payload)
        self.assertEqual(body["id"], check.id)
        self.assertEqual(body["target"]["domain_name"], "https://example.com")

    def test_check_update_does_not_publish(self, publish_mock):
        check = self._create_check()
        publish_mock.reset_mock()

        check.name = "renamed"
        check.save()

        publish_mock.assert_not_awaited()

    def test_check_deleted_publishes(self, publish_mock):
        check = self._create_check()
        publish_mock.reset_mock()

        check.delete()

        subject, payload = publish_mock.await_args.args
        self.assertEqual(subject, "check.deleted")
        self.assertEqual(json.loads(payload)["name"], "http")

    def test_result_created_publishes_on_check_subject(self, publish_mock):
        check = self._create_check()
        publish_mock.reset_mock()

        result = Result.objects.create(
            check_field=check,
            timestamp="2023-07-17T12:00:00+00:00",
            data={"status_code": 200},
        )

        subject, payload = publish_mock.await_args.args
        self.assertEqual(subject, f"result.created.{check.id}")
        body = json.loads(payload)
        self.assertEqual(body["id"], result.id)
        self.assertEqual(body["check_id"], check.id)


@override_settings(NATS_SERVER_URL="nats://nats.invalid:4222")
class PublishToNatsTest(SimpleTestCase):
    @patch("nats_integration.nats_publisher.nats.connect", new_callable=AsyncMock)
    def test_publishes_and_closes_connection(self, connect_mock):
        nc = MagicMock()
        nc.publish = AsyncMock()
        nc.flush = AsyncMock()
        nc.close = AsyncMock()
        connect_mock.return_value = nc

        published = asyncio.run(publish_to_nats("check.created", '{"id": 1}'))

        self.assertTrue(published)
        self.assertEqual(connect_mock.await_args.args, ("nats://nats.invalid:4222",))
        nc.publish.assert_awaited_once_with("check.created", b'{"id": 1}')
        nc.close.assert_awaited_once()

    @patch("nats_integration.nats_publisher.nats.connect", new_callable=AsyncMock)
    def test_connection_failure_is_logged_not_raised(self, connect_mock):
        connect_mock.side_effect = NoServersError()

        with self.assertLogs("nats_integration.nats_publisher", "ERROR"):
            published = asyncio.run(publish_to_nats("check.created", "{}"))

        self.assertFalse(published)

    @patch("nats_integration.nats_publisher.nats.connect", new_callable=AsyncMock)
    def test_publish_failure_is_logged_and_connection_closed(self, connect_mock):
        nc = MagicMock()
        nc.publish = AsyncMock(side_effect=TimeoutError())
        nc.close = AsyncMock()
        connect_mock.return_value = nc

        with self.assertLogs("nats_integration.nats_publisher", "ERROR"):
            published = asyncio.run(publish_to_nats("check.created", "{}"))

        self.assertFalse(published)
        nc.close.assert_awaited_once()

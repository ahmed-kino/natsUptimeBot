import asyncio
import json
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings
from nats.errors import NoServersError

from api.models import Check, Result, Target

from .nats_publisher import publish_to_nats


@mock.patch("nats_integration.signals.publish_to_nats", new_callable=mock.AsyncMock)
class SignalsTest(TestCase):
    def setUp(self):
        self.target = Target.objects.create(domain_name="https://example.com")

    def _published(self, publish_mock):
        return [(c.args[0], json.loads(c.args[1])) for c in publish_mock.call_args_list]

    def test_check_created_publishes_after_commit(self, publish_mock):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            check = Check.objects.create(target=self.target, name="http", data={})
        publish_mock.assert_not_called()

        for callback in callbacks:
            callback()

        [(subject, payload)] = self._published(publish_mock)
        self.assertEqual(subject, "check.created")
        self.assertEqual(payload["id"], check.id)
        self.assertEqual(payload["target"]["domain_name"], "https://example.com")

    def test_check_update_does_not_publish(self, publish_mock):
        check = Check.objects.create(target=self.target, name="http", data={})
        with self.captureOnCommitCallbacks(execute=True):
            check.data = {"interval": 30}
            check.save()
        publish_mock.assert_not_called()

    def test_check_deleted_publishes_serialized_check(self, publish_mock):
        check = Check.objects.create(target=self.target, name="http", data={})
        check_id = check.id
        with self.captureOnCommitCallbacks(execute=True):
            check.delete()

        [(subject, payload)] = self._published(publish_mock)
        self.assertEqual(subject, "check.deleted")
        self.assertEqual(payload["id"], check_id)
        self.assertEqual(payload["name"], "http")

    def test_result_created_publishes_to_check_subject(self, publish_mock):
        check = Check.objects.create(target=self.target, name="http", data={})
        with self.captureOnCommitCallbacks(execute=True):
            result = Result.objects.create(
                check_field=check,
                timestamp="2023-07-17T12:00:00+00:00",
                data={"status_code": 200},
            )

        [(subject, payload)] = self._published(publish_mock)
        self.assertEqual(subject, f"result.created.{check.id}")
        self.assertEqual(payload["id"], result.id)
        self.assertEqual(payload["check_id"], check.id)
        self.assertEqual(payload["data"], {"status_code": 200})


@override_settings(NATS_SERVER_URL="nats://nats.invalid:4222")
class PublishToNatsTest(SimpleTestCase):
    @mock.patch("nats_integration.nats_publisher.nats.connect")
    def test_publishes_and_closes_connection(self, connect_mock):
        nc = mock.AsyncMock()
        connect_mock.return_value = nc

        ok = asyncio.run(publish_to_nats("check.created", '{"id": 1}'))

        self.assertTrue(ok)
        nc.publish.assert_awaited_once_with("check.created", b'{"id": 1}')
        nc.close.assert_awaited_once()
        self.assertFalse(connect_mock.call_args.kwargs["allow_reconnect"])

    @mock.patch(
        "nats_integration.nats_publisher.nats.connect",
        side_effect=NoServersError(),
    )
    def test_connection_failure_is_logged_not_raised(self, connect_mock):
        with self.assertLogs("nats_integration.nats_publisher", "ERROR"):
            ok = asyncio.run(publish_to_nats("check.created", "{}"))
        self.assertFalse(ok)

    @mock.patch("nats_integration.nats_publisher.nats.connect")
    def test_publish_failure_still_closes_connection(self, connect_mock):
        nc = mock.AsyncMock()
        nc.publish.side_effect = NoServersError()
        connect_mock.return_value = nc

        with self.assertLogs("nats_integration.nats_publisher", "ERROR"):
            ok = asyncio.run(publish_to_nats("check.created", "{}"))

        self.assertFalse(ok)
        nc.close.assert_awaited_once()

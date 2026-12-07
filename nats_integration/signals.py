import asyncio

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from rest_framework.renderers import JSONRenderer

from api.models import Check, Result
from api.serializers import CheckSerializer, ResultSerializer

from .nats_publisher import publish_to_nats


def _publish_on_commit(subject, serializer):
    """Serialize now, publish once the surrounding transaction has committed.

    Serializing eagerly keeps the payload valid for deletes (the row is gone
    after commit); deferring the publish avoids announcing rows that end up
    rolled back.
    """
    payload = JSONRenderer().render(serializer.data).decode("utf-8")
    transaction.on_commit(lambda: asyncio.run(publish_to_nats(subject, payload)))


@receiver(post_save, sender=Check)
def check_created(sender, instance, created, **kwargs):
    if created:
        _publish_on_commit("check.created", CheckSerializer(instance))


@receiver(post_delete, sender=Check)
def check_deleted(sender, instance, *args, **kwargs):
    _publish_on_commit("check.deleted", CheckSerializer(instance))


@receiver(post_save, sender=Result)
def result_created(sender, instance, created, **kwargs):
    if created:
        _publish_on_commit(
            f"result.created.{instance.check_field_id}", ResultSerializer(instance)
        )

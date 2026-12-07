import asyncio

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from rest_framework.renderers import JSONRenderer

from api.models import Check, Result
from api.serializers import CheckSerializer, ResultSerializer

from .nats_publisher import publish_to_nats


def _publish(subject, serializer):
    payload = JSONRenderer().render(serializer.data).decode("utf-8")
    asyncio.run(publish_to_nats(subject, payload))


@receiver(post_save, sender=Check)
def check_created(sender, instance, created, **kwargs):
    if created:
        _publish("check.created", CheckSerializer(instance))


@receiver(post_delete, sender=Check)
def check_deleted(sender, instance, **kwargs):
    _publish("check.deleted", CheckSerializer(instance))


@receiver(post_save, sender=Result)
def result_created(sender, instance, created, **kwargs):
    if created:
        _publish(
            f"result.created.{instance.check_field_id}", ResultSerializer(instance)
        )

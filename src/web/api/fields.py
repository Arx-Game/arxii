"""Serializer fields that more than one app uses."""

from __future__ import annotations

from django.db.models import Model
from rest_framework import serializers
from rest_framework.relations import MANY_RELATION_KWARGS


class KeptManyRelatedField(serializers.ManyRelatedField):
    """Reads the list a row keeps of a many-to-many relation, ``cached_<relation>``."""

    def get_attribute(self, instance: Model) -> list[Model]:
        return [] if instance.pk is None else getattr(instance, f"cached_{self.source}")


class KeptRowsRelatedField(serializers.PrimaryKeyRelatedField):
    """A ``PrimaryKeyRelatedField`` that, with ``many=True``, reads a ``SharedRows`` list (#5789).

    It writes as DRF's own does. Set it as a model serializer's ``serializer_related_field``
    when each many-to-many field on it has such a list; a foreign key is not affected.
    """

    @classmethod
    def many_init(cls, *args: object, **kwargs: object) -> KeptManyRelatedField:
        shared = {key: kwargs[key] for key in kwargs if key in MANY_RELATION_KWARGS}
        return KeptManyRelatedField(child_relation=cls(*args, **kwargs), **shared)

"""Factory classes for quirk models."""

import factory
from factory.django import DjangoModelFactory

from world.quirks.constants import QuirkKind
from world.quirks.models import Quirk


class QuirkFactory(DjangoModelFactory):
    """A private, active like. Give it a rumor or make it well known through
    ``world.secrets.entry_visibility.set_entry_visibility``, as play does."""

    class Meta:
        model = Quirk

    character = factory.SubFactory("world.character_sheets.factories.CharacterSheetFactory")
    kind = QuirkKind.LIKE
    name = factory.Sequence(lambda n: f"Quirk {n}")
    description = factory.Faker("sentence")

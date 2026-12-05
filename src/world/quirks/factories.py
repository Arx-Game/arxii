"""Factory classes for quirk models."""

import factory
from factory.django import DjangoModelFactory

from world.game_clock.week_services import get_current_game_week
from world.quirks.constants import QuirkKind
from world.quirks.models import Quirk, TaggedCheck
from world.traits.models import CheckOutcome
from world.traits.services import ensure_canonical_check_outcome


class QuirkFactory(DjangoModelFactory):
    """A private, active like. Give it a rumor or make it well known through
    ``world.secrets.entry_visibility.set_entry_visibility``, as play does."""

    class Meta:
        model = Quirk

    character = factory.SubFactory("world.character_sheets.factories.CharacterSheetFactory")
    kind = QuirkKind.LIKE
    name = factory.Sequence(lambda n: f"Quirk {n}")
    description = factory.Faker("sentence")


def _success_tier() -> CheckOutcome:
    return ensure_canonical_check_outcome("Success")


class TaggedCheckFactory(DjangoModelFactory):
    """The record of one roll about a like that ended in a Success, in the current game week.

    Pass ``goal=`` for a roll about a goal (and ``quirk=None`` for a goal alone),
    ``outcome=None`` for a tag on an interaction that rolled nothing, and ``interaction=``
    for the interaction the record hangs on; its timestamp companion is filled from it.
    """

    class Meta:
        model = TaggedCheck

    character = factory.SubFactory("world.character_sheets.factories.CharacterSheetFactory")
    quirk = factory.LazyAttribute(lambda o: QuirkFactory(character=o.character))
    outcome = factory.LazyFunction(_success_tier)
    interaction = None
    interaction_timestamp = factory.LazyAttribute(
        lambda o: o.interaction.timestamp if o.interaction is not None else None
    )
    game_week = factory.LazyFunction(get_current_game_week)

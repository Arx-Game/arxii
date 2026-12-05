"""Factory classes for goal models."""

import factory
from factory.django import DjangoModelFactory

from world.goals.models import CharacterGoal, GoalJournal

# Lazy factory reference (Django app_label.ModuleName.Factory), extracted to satisfy S1192.
CHARACTER_SHEET_FACTORY = "world.character_sheets.factories.CharacterSheetFactory"


class CharacterGoalFactory(DjangoModelFactory):
    """Factory for creating CharacterGoal instances."""

    class Meta:
        model = CharacterGoal

    character = factory.SubFactory(CHARACTER_SHEET_FACTORY)
    title = factory.Sequence(lambda n: f"Goal {n}")
    # Goals are numbered within a horizon per character (#3621); a running sequence
    # keeps factory-made goals on one character from colliding.
    ordinal = factory.Sequence(lambda n: n + 1)
    points = 10
    description = factory.Faker("sentence")


class GoalJournalFactory(DjangoModelFactory):
    """Factory for creating GoalJournal instances."""

    class Meta:
        model = GoalJournal

    character = factory.SubFactory(CHARACTER_SHEET_FACTORY)
    goal = None
    title = factory.Faker("sentence", nb_words=4)
    content = factory.Faker("paragraph")
    is_public = False
    xp_awarded = 0

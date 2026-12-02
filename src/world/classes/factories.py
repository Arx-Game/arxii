"""
Factory classes for classes models.
"""

import factory

from actions.constants import ActionCategory
from world.classes.models import (
    Aspect,
    CharacterClass,
    CharacterClassLevel,
    ClassStageHealthRate,
    DistinctionPathAspectGrant,
    Path,
    PathAspect,
    PathStage,
)


class CharacterClassFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterClass."""

    class Meta:
        model = CharacterClass

    name = factory.Sequence(lambda n: f"Class {n}")
    description = factory.Faker("sentence")
    is_hidden = False
    minimum_level = factory.Faker("random_int", min=1, max=3)


class CharacterClassLevelFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterClassLevel."""

    class Meta:
        model = CharacterClassLevel

    character = factory.SubFactory("world.character_sheets.factories.CharacterSheetFactory")
    character_class = factory.SubFactory(CharacterClassFactory)
    level = factory.Faker("random_int", min=1, max=10)
    is_primary = False


class PathFactory(factory.django.DjangoModelFactory):
    """Factory for Path."""

    class Meta:
        model = Path
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Test Path {n}")
    description = factory.Faker("paragraph")
    stage = PathStage.PROSPECT
    minimum_level = 1
    is_active = True
    sort_order = 0
    action_category = ActionCategory.PHYSICAL

    @factory.post_generation
    def stats(self, create: bool, extracted: list | None, **kwargs: object) -> None:
        """Set the Path's cast stats: ``PathFactory(stats=[stamina])`` (#5394).

        Omitted, the Path keeps whatever stats it already has, so a second call that
        gets an existing row by name does not clear them.
        """
        if not create or extracted is None:
            return
        self.stats.set(extracted)
        # cached_stats is a cached_property on an identity-mapped row.
        self.__dict__.pop("cached_stats", None)


class AspectFactory(factory.django.DjangoModelFactory):
    """Factory for Aspect."""

    class Meta:
        model = Aspect
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Aspect {n}")
    description = factory.Faker("sentence")


class ClassStageHealthRateFactory(factory.django.DjangoModelFactory):
    """Factory for ClassStageHealthRate."""

    class Meta:
        model = ClassStageHealthRate

    character_class = factory.SubFactory(CharacterClassFactory)
    stage = PathStage.PROSPECT
    health_per_level = 10


class PathAspectFactory(factory.django.DjangoModelFactory):
    """Factory for PathAspect."""

    class Meta:
        model = PathAspect

    character_path = factory.SubFactory(PathFactory)
    aspect = factory.SubFactory(AspectFactory)
    weight = factory.Faker("random_int", min=1, max=3)


class DistinctionPathAspectGrantFactory(factory.django.DjangoModelFactory):
    """A card's bonus on the holder's Path's stronger Aspect (#4852); pass ``distinction``."""

    class Meta:
        model = DistinctionPathAspectGrant

    value = 5

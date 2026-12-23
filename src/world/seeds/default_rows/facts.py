"""The rows the default-rows list is made for: one entry for each of them.

Most of the list names its rows. A few parts are one row for every resonance, language or
Path there is, and what those are is content staff write, so it is read here and never
written in code. They are named by id, so renaming one changes nothing.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from world.checks.models import CheckType
from world.classes.models import Path
from world.conditions.models import DamageType
from world.covenants.models import CombatStyle, CombatStyleGear
from world.magic.models import PathGiftGrant, Resonance
from world.npc_services.constants import OfferKind
from world.npc_services.models import NPCServiceOffer, TrainOfferDetails
from world.npc_services.seeds import ACADEMY_GENERALIST_TRAINER_ROLE_NAME
from world.progression.models import ClassLevelUnlock
from world.species.moon_provisioning import (
    LEGACY_MOON_CONTROL_CHECK_NAME,
    MOON_CONTROL_CHECK_NAME,
)
from world.traits.models import Trait, TraitType

SECOND_LEVEL = 2
#: What the styles waiting to be written are called.
PLACEHOLDER_STYLE_PREFIX = "Placeholder"


@dataclass(frozen=True)
class NamedRow:
    """A row staff wrote: its id, and what the page calls it."""

    pk: int
    name: str


@dataclass(frozen=True)
class ResonanceFact(NamedRow):
    affinity: str


@dataclass(frozen=True)
class StyleFact(NamedRow):
    """A placeholder fighting style that no skill belongs to."""

    defense_style: str
    has_gear: bool


@dataclass(frozen=True)
class Level2Unlock(NamedRow):
    """A class's unlock of level 2, named for the class."""

    class_pk: int


@dataclass(frozen=True)
class Facts:
    """What the database holds that the list makes rows for."""

    resonances: tuple[ResonanceFact, ...] = ()
    languages: tuple[NamedRow, ...] = ()
    first_stage_paths: tuple[NamedRow, ...] = ()
    #: The Gifts some Path grants, by name and by substance, in lower case.
    granted_gifts: Collection[str] = frozenset()
    skilless_styles: tuple[StyleFact, ...] = ()
    level_2_unlocks: tuple[Level2Unlock, ...] = ()
    academy_lessons: tuple[NamedRow, ...] = ()
    damage_types: tuple[NamedRow, ...] = ()
    #: Whether some NPC role offers to teach the first anima ritual.
    has_ritual_teacher: bool = False
    #: The id of that role, the oldest when there are several.
    ritual_teacher_role: int | None = None
    #: The id of the check that holds the moon off. Which of its two names a database has
    #: depends on when it was made (#4802).
    moon_check: int | None = None


def read_facts() -> Facts:
    """Read them, one query for each kind."""
    geared = set(CombatStyleGear.objects.values_list("style_id", flat=True))
    ritual_teacher_role = (
        NPCServiceOffer.objects.filter(kind=OfferKind.ANIMA_RITUAL)
        .order_by("pk")
        .values_list("role_id", flat=True)
        .first()
    )
    granted = PathGiftGrant.objects.values_list("gift__name", "gift__substance__name").distinct()
    return Facts(
        resonances=tuple(
            ResonanceFact(*row)
            for row in Resonance.objects.order_by("name").values_list(
                "pk", "name", "affinity__name"
            )
        ),
        languages=tuple(
            NamedRow(*row)
            for row in Trait.objects.filter(trait_type=TraitType.LANGUAGE)
            .order_by("name")
            .values_list("pk", "name")
        ),
        first_stage_paths=tuple(
            NamedRow(*row)
            for row in Path.objects.filter(stage=1, is_active=True)
            .order_by("name")
            .values_list("pk", "name")
        ),
        granted_gifts=frozenset(name.casefold() for row in granted for name in row if name),
        skilless_styles=tuple(
            StyleFact(pk, name, defense, pk in geared)
            for pk, name, defense in CombatStyle.objects.filter(
                skill=None, name__istartswith=PLACEHOLDER_STYLE_PREFIX
            )
            .order_by("name")
            .values_list("pk", "name", "defense_style")
        ),
        level_2_unlocks=tuple(
            Level2Unlock(*row)
            for row in ClassLevelUnlock.objects.filter(target_level=SECOND_LEVEL)
            .order_by("character_class__name")
            .values_list("pk", "character_class__name", "character_class_id")
        ),
        academy_lessons=tuple(
            NamedRow(*row)
            for row in TrainOfferDetails.objects.filter(
                offer__role__name=ACADEMY_GENERALIST_TRAINER_ROLE_NAME
            )
            .order_by("technique__name", "pk")
            .values_list("pk", "technique__name")
        ),
        damage_types=tuple(
            NamedRow(*row) for row in DamageType.objects.order_by("name").values_list("pk", "name")
        ),
        has_ritual_teacher=ritual_teacher_role is not None,
        ritual_teacher_role=ritual_teacher_role,
        moon_check=CheckType.objects.filter(
            name__in=(LEGACY_MOON_CONTROL_CHECK_NAME, MOON_CONTROL_CHECK_NAME)
        )
        .order_by("pk")
        .values_list("pk", flat=True)
        .first(),
    )

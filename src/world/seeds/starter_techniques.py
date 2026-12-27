"""Replacing the old techniques with the placeholder ones every Gift starts with (#5965).

One press makes the listed techniques (``default_rows.starter_technique_rows``) and then
clears the old ones staff tick. An old technique nothing uses is deleted. One that a
character, an item or a story still holds is only taken off the lists that offer it, so
nobody loses anything they have.

No old technique goes until every listed row is there: a Path with neither would have
nothing to offer in character creation. It is one transaction.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.db import models, transaction

from core.identity_map import CacheGuard
from world.magic.constants import GiftKind
from world.magic.models import Gift, PathGiftGrant, Technique, TraditionGiftGrant
from world.magic.models.techniques import (
    TechniqueAppliedCondition,
    TechniqueCapabilityGrant,
    TechniqueCapabilityRequirement,
    TechniqueDamageProfile,
    TechniqueFunctionTag,
    TechniqueMoraleEffect,
    TechniqueRemovedCondition,
    TechniqueTreatment,
)
from world.magic.services.technique_effects import (
    bump_technique_catalog_revision,
    invalidate_technique_payload_caches,
)
from world.seeds.default_rows import DefaultRowsCreated
from world.seeds.default_rows.first_rows import MANCY_GROUP, mancy_gifts
from world.seeds.default_rows.reader import Held, pending_writes
from world.seeds.default_rows.specs import DefaultSpec
from world.seeds.default_rows.starter_technique_rows import (
    STARTER_EFFECTS,
    STARTER_GIFTS,
    TECHNIQUE_GROUP,
    starter_technique_rows,
    technique_lookup,
)
from world.seeds.default_rows.writer import press

if TYPE_CHECKING:
    from world.contributors.models import ContentContributor

_GROUPS = (MANCY_GROUP, TECHNIQUE_GROUP)
#: The rows that say what a technique does. They go with it and never keep it.
_OWN_PARTS: frozenset[type[models.Model]] = frozenset(
    {
        TechniqueAppliedCondition,
        TechniqueCapabilityGrant,
        TechniqueCapabilityRequirement,
        TechniqueDamageProfile,
        TechniqueFunctionTag,
        TechniqueMoraleEffect,
        TechniqueRemovedCondition,
        TechniqueTreatment,
        # What the technique itself links to.
        Technique.restrictions.through,
        Technique.properties.through,
        Technique.target_prerequisites.through,
        # The lists that offer it, which the press takes it off.
        PathGiftGrant.starter_techniques.through,
        TraditionGiftGrant.special_techniques.through,
    }
)


@dataclass(frozen=True)
class OldTechnique:
    """A technique of a Gift some Path grants that is not one of the listed ones."""

    technique: Technique
    #: What still uses it, in the words admin has for those rows.
    used_by: tuple[str, ...]

    @property
    def suggested(self) -> bool:
        """Whether its box starts ticked: nobody has signed off on its text."""
        return self.technique.reviewed_by_id is None


@dataclass
class TechniquesReplaced:
    """What one press did."""

    created: DefaultRowsCreated
    #: The old techniques that were deleted, as they were.
    removed: list[Technique] = field(default_factory=list)
    #: The old ones only taken off the lists, because something still uses them.
    unlisted: list[Technique] = field(default_factory=list)
    #: Whether old ones were ticked but left alone, because a listed row is missing.
    held_back: bool = False


def _specs() -> list[DefaultSpec]:
    names = Gift.objects.exclude(substance=None).order_by("-pk")
    return starter_technique_rows(dict(names.values_list("substance__name", "name")))


def missing_starter_rows() -> int:
    """How many of the listed rows the database lacks. It writes nothing."""
    return len(pending_writes(Held(), _specs(), _GROUPS))


def _listed_ids() -> set[int]:
    held = Held()
    found = (
        held.find(Technique, technique_lookup(effect, gift, substance))
        for gift, substance in STARTER_GIFTS
        for effect in STARTER_EFFECTS
    )
    return {pk for pk in found if pk is not None}


def _uses(techniques: Collection[int]) -> dict[int, tuple[str, ...]]:
    """What points at each of ``techniques``, one query for each table that can.

    A column that Django blanks when the technique goes (who a wound came from, say) is not a
    use, and neither is a part of the technique itself.
    """
    uses: dict[int, set[str]] = defaultdict(set)
    for relation in Technique._meta.get_fields(include_hidden=True):  # noqa: SLF001
        if not relation.auto_created or relation.concrete or relation.many_to_many:
            continue
        pointing = relation.related_model
        if pointing in _OWN_PARTS or relation.on_delete is models.SET_NULL:
            continue
        column = relation.field.attname
        rows = pointing._base_manager.filter(**{f"{column}__in": techniques})  # noqa: SLF001
        for pk in rows.values_list(column, flat=True).distinct():
            uses[pk].add(str(pointing._meta.verbose_name).lower())  # noqa: SLF001
    return {pk: tuple(sorted(names)) for pk, names in uses.items()}


def old_techniques() -> list[OldTechnique]:
    """Every old technique, by Gift and name. It writes nothing.

    Species and vow Gifts have their own techniques, which no Path grants, so they are not
    here. An ultimate is not here either: it is not offered to a new character.
    """
    rows = list(
        Technique.objects.filter(
            gift__kind=GiftKind.MAJOR, gift__path_grants__isnull=False, is_ultimate=False
        )
        .exclude(pk__in=_listed_ids())
        .select_related("gift")
        .order_by("gift__name", "name")
        .distinct()
    )
    uses = _uses([row.pk for row in rows])
    return [OldTechnique(row, uses.get(row.pk, ())) for row in rows]


def _clear(old: OldTechnique, done: TechniquesReplaced, guard: CacheGuard) -> None:
    technique = old.technique
    guard.keep(technique)
    if old.used_by:
        technique.granted_by_path_gifts.clear()
        technique.granted_by_tradition_gifts.clear()
        done.unlisted.append(technique)
        return
    pk = technique.pk
    technique.delete()
    # Django clears the key of the row it deletes, and the admin log needs it.
    technique.pk = pk
    done.removed.append(technique)


def _make_listed(written_by: ContentContributor | None) -> DefaultRowsCreated:
    """Every listed row. The Gifts come first, in a press of their own: the techniques find a
    Gift by its substance, and one that has none yet is given it here."""
    gifts = press(mancy_gifts(), (MANCY_GROUP,), written_by=written_by)
    created = press(_specs(), _GROUPS, written_by=written_by)
    created.rows[:0] = gifts.rows
    return created


def replace_techniques(
    ticked: Collection[int], *, written_by: ContentContributor | None = None
) -> TechniquesReplaced:
    """Make the listed techniques, then clear each old one in ``ticked``."""
    guard = CacheGuard()
    guard.watch_created(Technique)
    try:
        with transaction.atomic():
            created = _make_listed(written_by)
            done = TechniquesReplaced(created)
            for row in created.rows:
                if isinstance(row, Technique):
                    invalidate_technique_payload_caches(row)
            if created.blocked or created.refused:
                done.held_back = bool(ticked)
                return done
            for old in old_techniques():
                if old.technique.pk in ticked:
                    _clear(old, done, guard)
            bump_technique_catalog_revision()
    except BaseException:
        guard.restore()
        raise
    return done

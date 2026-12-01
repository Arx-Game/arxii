"""The one read of an entity's affinity, and which affinity beats which (#5347).

A character, an NPC opponent and a bare game object are all typed by an affinity the same
way, so one function answers for every caller: the attacker and target situations a vow perk
asks, the Soul Tether gates, and the affinity edge a cast or a defence roll carries.

Which affinity beats which is code, read through the affinity manager's getters, so no
affinity name appears here (ADR-4450): Celestial beats Abyssal, Abyssal beats Primal and
Primal beats Celestial.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.magic.exceptions import AffinityNotConfigured
from world.magic.models.affinity import Affinity

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatOpponent


def _sheet_affinity(sheet: CharacterSheet, *, acting: bool) -> Affinity | None:
    """The leading affinity of a sheet's aura, or None when the aura holds no shares.

    ``acting`` reads the aura she acts with, so a worn alternate self counts; otherwise it
    reads her true aura, as her deeds have made it.
    """
    if acting:
        from world.magic.services.acting_aura import acting_aura  # noqa: PLC0415

        aura = acting_aura(sheet)
        if aura is None or not aura.has_shares:
            return None
        return aura.dominant_affinity
    true_aura = sheet.aura_or_none
    if true_aura is None or not true_aura.cached_shares:
        return None
    return true_aura.dominant_affinity


def _opponent_row_affinity(objectdb: ObjectDB) -> Affinity | None:  # noqa: OBJECTDB_PARAM - any object an opponent row is backed by
    """The authored affinity of the latest opponent row this object backs, or None."""
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    opponent = (
        CombatOpponent.objects.filter(objectdb=objectdb)
        .select_related("affinity")
        .order_by("-pk")
        .first()
    )
    return None if opponent is None else opponent.affinity


def entity_affinity(
    entity: CharacterSheet | CombatOpponent | ObjectDB | None,  # noqa: OBJECTDB_PARAM - an opponent may be backed by any object
    *,
    acting: bool = True,
) -> Affinity | None:
    """The affinity of a character, an opponent or a bare object, or None when it has none.

    A ``CombatOpponent`` with an authored ``affinity`` returns it outright. Otherwise the
    entity's sheet, if it has one, returns the leading affinity of its aura: the aura she acts
    with while ``acting`` (an alternate self counts), else her true aura. An ObjectDB with no
    sheet is looked up as the object an opponent row stands on, and that row's authored
    affinity returns. An entity with no authored affinity and no sheet, or a sheet whose aura
    holds no shares, has none. This never raises on a missing relation.
    """
    if entity is None:
        return None

    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    if isinstance(entity, CharacterSheet):
        return _sheet_affinity(entity, acting=acting)

    if isinstance(entity, CombatOpponent):
        if entity.affinity_id is not None:
            return entity.affinity
        objectdb = entity.objectdb
        if objectdb is None:
            return None
    else:
        objectdb = entity

    sheet = objectdb.character_sheet
    if sheet is not None:
        return _sheet_affinity(sheet, acting=acting)
    if isinstance(entity, CombatOpponent):
        return None
    return _opponent_row_affinity(objectdb)


def beaten_affinity(affinity: Affinity) -> Affinity | None:
    """The affinity ``affinity`` has the edge over, or None when it is not one of the three.

    Celestial beats Abyssal, Abyssal beats Primal and Primal beats Celestial. A game missing
    one of the three rows has no edge to give, so it returns None.
    """
    manager = Affinity.objects
    try:
        celestial = manager.get_celestial_affinity()
        primal = manager.get_primal_affinity()
        abyssal = manager.get_abyssal_affinity()
    except AffinityNotConfigured:
        return None
    beats = {celestial.pk: abyssal, abyssal.pk: primal, primal.pk: celestial}
    return beats.get(affinity.pk)

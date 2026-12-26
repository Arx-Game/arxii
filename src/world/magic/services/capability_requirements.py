"""Capability-requirement evaluation for casting (agency gate).

Two requirement sources feed one gate (#2700):

- **The technique** — what performing this ability demands of anyone
  (``TechniqueCapabilityRequirement``; a two-handed strike needs ``limb_use >= 2``).
- **The caster's style** — what working magic *this way* demands of the caster
  (``StyleCapabilityRequirement``, reached through ``Path.style``; an Incantation
  caster needs to be able to speak).

Both are evaluated against the same ``get_effective_capability_value`` oracle, so a
condition that zeroes a capability blocks either kind identically. Keeping them as one
gate rather than two is deliberate: the style set is caster-dependent, which the
per-technique set structurally cannot express, but the *question* they answer — "can
this character perform this cast right now" — is the same one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.conditions.services import get_effective_capability_value

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.magic.models.techniques import (
        StyleCapabilityRequirement,
        Technique,
        TechniqueCapabilityRequirement,
    )


def style_capability_requirements(character_sheet: CharacterSheet) -> list:
    """Capability requirements imposed by the caster's Path style (#2700).

    Empty when the character has no path (pre-awakening, NPCs) or their path
    authors no style — both are unrestricted, matching the pre-#2700 behaviour
    for a character outside the path system.
    """
    from world.progression.selectors import current_path_for_character  # noqa: PLC0415

    path = current_path_for_character(character_sheet)
    if path is None or path.style_id is None:
        return []
    return path.style.cached_capability_requirements


def technique_performable(character_sheet: CharacterSheet | None, technique: Technique) -> bool:
    """True if the character is not dead and meets every capability requirement of
    both the technique and their own Path style (effective value >= minimum_value).

    A None character_sheet (NPC without sheet, etc.) is treated as not-performable.
    One rule: this is ``performable_techniques`` asked about a single technique.
    """
    return bool(performable_techniques(character_sheet, [technique]))


def performable_techniques(
    character_sheet: CharacterSheet | None, techniques: list[Technique]
) -> list[Technique]:
    """The ``techniques`` the character can perform: alive, and every technique and style
    capability requirement met (effective value >= minimum_value).

    A batched variant for a caller listing many techniques: the death check and the style
    requirements are read once, every technique's requirements in one query, and each
    capability's effective value once, so the query count does not grow per technique.
    """
    from world.vitals.services import is_dead  # noqa: PLC0415

    if character_sheet is None or is_dead(character_sheet) or not techniques:
        return []
    unmet = unmet_requirements(character_sheet, techniques)
    return [technique for technique in techniques if technique.pk not in unmet]


def unmet_requirements(
    character_sheet: CharacterSheet, techniques: list[Technique]
) -> dict[int, TechniqueCapabilityRequirement | StyleCapabilityRequirement]:
    """The first requirement the character misses for each technique, by technique id.

    A technique whose requirements are all met has no entry.
    """
    from world.magic.models import TechniqueCapabilityRequirement  # noqa: PLC0415

    style_requirements = style_capability_requirements(character_sheet)
    by_technique: dict[int, list] = {}
    for req in TechniqueCapabilityRequirement.objects.filter(
        technique__in=techniques
    ).select_related("capability"):
        by_technique.setdefault(req.technique_id, []).append(req)
    values: dict[int, int] = {}

    def misses(req) -> bool:
        if req.capability_id not in values:
            values[req.capability_id] = get_effective_capability_value(
                character_sheet, req.capability
            )
        return values[req.capability_id] < req.minimum_value

    first_missed = {
        technique.pk: next(
            filter(misses, [*by_technique.get(technique.pk, []), *style_requirements]), None
        )
        for technique in techniques
    }
    return {pk: req for pk, req in first_missed.items() if req is not None}

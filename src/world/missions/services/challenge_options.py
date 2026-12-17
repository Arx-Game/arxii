"""Expand a challenge into challenge-contributed options for a character.

A ``MissionOption`` with ``source_kind=CHALLENGE`` references one
``mechanics.ChallengeTemplate`` (authored in the challenge tool, referenced
here). The challenge's ``ChallengeApproach``es become options — one per
approach the acting character qualifies for, plus every ``is_default``
approach (offered to everyone). The challenge is consumed as authored
*data*: missions never call ``resolve_challenge`` (findings doc Q2 —
data-source integration). Of the ``ChallengeTemplate`` fields only
``severity`` rides along, as the approach rolls' difficulty (design §8.4 Q4).

An approach is gated exactly as a challenge in a room gates it, with no logic of its own
(#5350). The approach's application has to aim at a property the challenge carries, and a
capability source has to open it: ``world.mechanics.services.approach_sources`` is that one gate
(``challenge_property_ids`` reads the challenge's properties). The sources are the availability
oracle's (``get_capability_sources_for_character``), so trained ability, a known technique, a
condition, a modifier and a carried item all count. A character whose standing capability value
is above 0 (``world.conditions.services.get_effective_capability_value``, which also counts the
innate level and thread grants) qualifies too. (#1010: switched from the condition-only read.)

Knowing a technique is not owning its capability (#5503, ADR-5503): an approach a known technique
opens is a cast of it, and the roll it opens then casts that technique (:func:`technique_to_cast`).
A technique grant with a prerequisite names a target, which a mission option has none of, so it
opens nothing here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.checks.services import difficulty_points
from world.conditions.services import get_effective_capability_value
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.models import ChallengeApproach, ChallengeTemplate
from world.mechanics.services import (
    approach_sources,
    castable_technique_sources,
    challenge_property_ids,
    get_capability_sources_for_character,
)
from world.missions.types import ChallengeOption

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.models import CapabilityType
    from world.mechanics.types import CapabilitySource


def technique_to_cast(
    character: ObjectDB,
    capability: CapabilityType,
    *,
    sources: list[CapabilitySource] | None = None,
) -> CapabilitySource | None:
    """The technique source ``character`` casts to take a roll on ``capability`` (#5503).

    None when her standing value already opens it (no cast) or no technique she knows
    grants it. Otherwise the strongest castable technique; the roll pays its cast.
    """
    if get_effective_capability_value(character.sheet_data, capability) > 0:
        return None
    castable = castable_technique_sources(character, capability.pk, sources=sources)
    return castable[0] if castable else None


def _sources_by_capability(
    sources: list[CapabilitySource],
) -> dict[int, list[CapabilitySource]]:
    """Her capability sources by capability, the shape ``approach_sources`` reads.

    A technique grant with a prerequisite is left out: it names a target and a mission option
    has none (as ``castable_technique_sources`` leaves it out).
    """
    by_capability: dict[int, list[CapabilitySource]] = {}
    for source in sources:
        if source.source_type == CapabilitySourceType.TECHNIQUE and source.prerequisite is not None:
            continue
        by_capability.setdefault(source.capability_id, []).append(source)
    return by_capability


def challenge_options_for_character(
    challenge: ChallengeTemplate,
    character: ObjectDB,
) -> list[ChallengeOption]:
    """Surface the options ``challenge`` contributes for ``character``.

    For each ``ChallengeApproach`` of ``challenge``, build one
    :class:`~world.missions.types.ChallengeOption` when the approach's application aims at a
    property the challenge carries AND the acting ``character`` qualifies: a capability source
    opens it (``world.mechanics.services.approach_sources``, trained ability and known
    techniques included), or her standing capability value is above 0
    (``conditions.services.get_effective_capability_value``), or the approach is ``is_default``
    (offered to everyone who passes the property gate). An approach whose property the challenge
    lacks is never offered; the result is legitimately empty when nothing qualifies.

    Args:
        challenge: The challenge attached to a CHALLENGE-sourced option.
        character: The acting character (an ``ObjectDB``).

    Returns:
        Challenge options in a deterministic order (approach pk). Empty when
        nothing qualifies.
    """
    options: list[ChallengeOption] = []
    approaches = (
        ChallengeApproach.objects.filter(challenge_template=challenge)
        .select_related(
            "application__capability",
            "application__required_effect_property",
            "required_effect_property",
            "check_type",
        )
        .order_by("pk")
    )
    property_ids = challenge_property_ids(challenge)
    # One difficulty for every approach (the challenge's own severity level), read once and
    # only when an approach qualifies.
    difficulty: int | None = None
    # Her capability sources, read once and only when an approach needs them.
    by_capability: dict[int, list[CapabilitySource]] | None = None
    for approach in approaches:
        capability = approach.application.capability
        if approach.application.target_property_id not in property_ids:
            continue
        qualifies = (
            approach.is_default
            or get_effective_capability_value(character.sheet_data, capability) > 0
        )
        if not qualifies:
            if by_capability is None:
                by_capability = _sources_by_capability(
                    get_capability_sources_for_character(character)
                )
            qualifies = bool(approach_sources(approach, property_ids, by_capability))
        if not qualifies:
            continue
        if difficulty is None:
            difficulty = difficulty_points(challenge.severity_level)
        options.append(
            ChallengeOption(
                approach=approach,
                check_type=approach.check_type,
                auto_succeeds=approach.auto_succeeds,
                difficulty=difficulty,
                owner=character,
            )
        )
    return options

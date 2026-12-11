"""Expand a challenge into challenge-contributed options for a character.

A ``MissionOption`` with ``source_kind=CHALLENGE`` references one
``mechanics.ChallengeTemplate`` (authored in the challenge tool, referenced
here). The challenge's ``ChallengeApproach``es become options — one per
approach the acting character qualifies for, plus every ``is_default``
approach (offered to everyone). The challenge is consumed as authored
*data*: missions never call ``resolve_challenge`` (findings doc Q2 —
data-source integration). Of the ``ChallengeTemplate`` fields only
``severity`` rides along, as the approach rolls' difficulty (design §8.4 Q4).

Capability ownership is **not** re-implemented here. It is decided by
``world.conditions.services.get_effective_capability_value`` — the single
definition of "does this acting character own capability X" across all
sources (innate baseline, intrinsic modifiers, thread-passive role grants,
conditions); the Phase-0 ``has_capability`` predicate resolver wraps the same
call. (#1010: switched from the condition-only read.)

Knowing a technique is not owning its capability (#5503, ADR-5503), so an approach is
also offered when a technique she knows grants the capability
(``world.mechanics.services.castable_technique_sources``); the roll it opens then casts
that technique (:func:`technique_to_cast`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.checks.services import difficulty_points
from world.conditions.services import get_effective_capability_value
from world.mechanics.models import ChallengeApproach, ChallengeTemplate
from world.mechanics.services import (
    castable_technique_sources,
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


def challenge_options_for_character(
    challenge: ChallengeTemplate,
    character: ObjectDB,
) -> list[ChallengeOption]:
    """Surface the options ``challenge`` contributes for ``character``.

    For each ``ChallengeApproach`` of ``challenge``, build one
    :class:`~world.missions.types.ChallengeOption` when the acting
    ``character`` qualifies — they hold the approach's
    ``Application.capability`` (per
    ``conditions.services.get_effective_capability_value``), or know a technique
    they could cast for it (:func:`technique_to_cast`) — or the approach is
    ``is_default`` (offered to everyone). Approaches the character neither
    qualifies for nor that are ``is_default`` are excluded; the result is
    legitimately empty when the challenge defines no default and the
    character qualifies for none of its approaches.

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
        .select_related("application__capability", "check_type")
        .order_by("pk")
    )
    # One difficulty for every approach (the challenge's own severity level), read once and
    # only when an approach qualifies.
    difficulty: int | None = None
    # Her capability sources, read once and only when an approach needs a technique.
    sources: list[CapabilitySource] | None = None
    for approach in approaches:
        # approach.application.capability is the live CapabilityType
        # instance (select_related'd above) — call the underlying service
        # directly rather than re-looking-up by name.
        capability = approach.application.capability
        qualifies = (
            approach.is_default
            or get_effective_capability_value(character.sheet_data, capability) > 0
        )
        if not qualifies:
            if sources is None:
                sources = get_capability_sources_for_character(character)
            qualifies = bool(castable_technique_sources(character, capability.pk, sources=sources))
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

"""Affinity edges: each affinity has an edge over the one it beats (#5347).

An edge is an additive power term (ADR-0158), never a multiplier. On a cast, each part of the
power takes the edge of its own affinity against the target's affinity: the cast resonance's
base takes its affinity's edge, and each resonance she burned takes its own. A target the
affinity does not beat gives nothing, and a beneficial cast never takes a penalty. A heal
reads the affinity of the wound it mends, not the patient. On a defence roll the defender's
aura carries her edge over the attacker, and the attacker's edge over her is shrunk by her
affinity skill.

Which affinity beats which is code (``beaten_affinity``); only the size of an edge is staff's
(``AuraPowerConfig.affinity_edge_percent``). Nothing here names an affinity (ADR-4450).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from world.magic.services.entity_affinity import beaten_affinity, entity_affinity
from world.magic.services.resonance_checks import (
    FULL_WORTH_PERCENT,
    active_affinity_skill,
    roll_spend_worth,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import ModifierContribution
    from world.combat.models import CombatOpponent
    from world.conditions.models import ConditionInstance
    from world.magic.models import Affinity, AuraPowerConfig, Resonance, Technique
    from world.magic.types.burn import BurnResult
    from world.skills.models import Trait

PERCENT_SQUARED = 10_000
EDGE_LABEL = "Affinity edge"
VOWELS = frozenset("aeiou")


@dataclass(frozen=True)
class EdgePart:
    """One part of a cast's power and the affinity it was worked in."""

    affinity: Affinity
    power: int


@dataclass(frozen=True)
class EdgeLine:
    """One edge the cast earned: the ledger label, what it was worked from, and its power.

    ``detail`` is the formula the ledger entry cannot carry, and ``affinity_name`` names the
    affinity of the part that earned it.
    """

    label: str
    detail: str
    amount: int
    affinity_name: str = ""


@dataclass(frozen=True)
class CastEdge:
    """Everything the edge term needs to know about one cast (#5347).

    ``parts`` is the cast's power split by affinity. ``target_affinity`` is what the cast is
    measured against: the wound's source affinity for a heal (``target_is_wound``), else the
    target's own affinity for a hostile cast, else None, which gives no edge.
    ``worth_by_affinity`` is the worth roll made for each affinity (an affinity not in it counts
    at full worth: a preview rolls nothing). ``target_skill_rank`` is the target's rating in its
    own affinity's skill, which shrinks a hostile edge.
    """

    parts: tuple[EdgePart, ...] = ()
    target_affinity: Affinity | None = None
    target_is_wound: bool = False
    worth_by_affinity: Mapping[int, int] = field(default_factory=dict)
    target_skill_rank: int = 0


def edge_parts_for_cast(
    *,
    cast_resonance: Resonance | None,
    channeled_power: int,
    strain_power_bonus: int,
    burn: BurnResult | None,
) -> tuple[EdgePart, ...]:
    """The cast's channeled power split by the affinity each part was worked in.

    A burned resonance's part is the strain power bonus shared out by its strain units. The
    rest, the technique's own base, belongs to the cast resonance's affinity. Parts of one
    affinity add into one part. A cast with no resonance has no affinity to carry an edge.
    """
    powers: dict[int, int] = {}
    affinities: dict[int, Affinity] = {}
    burned_total = 0
    units = burn.strain_units if burn is not None else 0
    if burn is not None and units > 0 and strain_power_bonus > 0:
        for part in burn.parts:
            power = strain_power_bonus * part.strain_units // units
            if power <= 0:
                continue
            affinity = part.resonance.affinity
            affinities[affinity.pk] = affinity
            powers[affinity.pk] = powers.get(affinity.pk, 0) + power
            burned_total += power
    if cast_resonance is not None:
        affinity = cast_resonance.affinity
        affinities[affinity.pk] = affinity
        powers[affinity.pk] = powers.get(affinity.pk, 0) + max(0, channeled_power - burned_total)
    return tuple(
        EdgePart(affinity=affinities[pk], power=power) for pk, power in powers.items() if power > 0
    )


def mended_wound_affinity(technique: Technique, target: ObjectDB | None) -> Affinity | None:  # noqa: OBJECTDB_PARAM - the cast's target, any object a sheet may sit behind
    """The source affinity of the wound a Mend technique would close on ``target``, or None.

    Reads the wound the technique's treatment would find on the target (the same lookup the
    treatment makes) and its ``WoundDetails.source_affinity``. A wound from steel carries no
    source, so it reads None and gives no edge.
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.magic.services.condition_application import (  # noqa: PLC0415
        _find_treatment_target_effect,
    )

    sheet = None if target is None else target.character_sheet
    if sheet is None:
        return None
    for row in technique.cached_treatments:
        effect = _find_treatment_target_effect(row.treatment_template, target, sheet)
        if not isinstance(effect, ConditionInstance):
            continue
        affinity = wound_source_affinity(effect)
        if affinity is not None:
            return affinity
    return None


def wound_source_affinity(wound: ConditionInstance) -> Affinity | None:
    """The affinity a wound came from (its ``WoundDetails.source_affinity``), or None.

    A wound from steel carries no source, so it reads None and gives no edge.
    """
    from world.vitals.models import WoundDetails  # noqa: PLC0415

    details = (
        WoundDetails.objects.filter(condition_instance=wound)
        .select_related("source_affinity")
        .first()
    )
    return None if details is None else details.source_affinity


def is_mend_technique(technique: Technique) -> bool:
    """True when the technique is tagged with the Mend function."""
    from world.magic.constants import TechniqueFunction  # noqa: PLC0415

    return any(tag.function == TechniqueFunction.MEND for tag in technique.cached_function_tags)


def skill_rank_in(affinity: Affinity, sheet: CharacterSheet | None) -> int:
    """The sheet's rating in ``affinity``'s own skill, 0 with no sheet or no active skill."""
    from world.skills.services import skill_rating  # noqa: PLC0415

    skill = active_affinity_skill(affinity)
    if sheet is None or skill is None:
        return 0
    return skill_rating(sheet, skill)


def edge_target_for_cast(
    technique: Technique,
    target: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the cast's target, any object
) -> tuple[Affinity | None, bool, int]:
    """What a cast's edge is measured against: ``(affinity, is_wound, target_skill_rank)``.

    A Mend technique reads the wound it would close. A hostile cast reads the target's own
    affinity (``entity_affinity``, an NPC's authored affinity first) and the target's skill in
    it. Any other cast, such as a buff on an ally, reads nothing, so it has no edge and no
    penalty. An NPC with no authored affinity and no sheet has no affinity, so no edge.
    """
    from world.magic.services.hostility import is_technique_hostile  # noqa: PLC0415

    if target is None:
        return None, False, 0
    if is_mend_technique(technique):
        return mended_wound_affinity(technique, target), True, 0
    if not is_technique_hostile(technique):
        return None, False, 0
    affinity = entity_affinity(target)
    if affinity is None:
        return None, False, 0
    return affinity, False, skill_rank_in(affinity, target.character_sheet)


def roll_edge_worths(
    *,
    sheet: CharacterSheet,
    parts: tuple[EdgePart, ...],
    target_affinity: Affinity | None,
    known: Mapping[int, int],
    stat: Trait | None,
) -> dict[int, int]:
    """``known`` plus one worth roll for each part whose edge applies and has not been rolled.

    An affinity that beats nothing here, or that the cast already rolled for (the cast
    resonance's own check), is never rolled, so one cast never rolls an affinity twice.
    """
    worth = dict(known)
    if target_affinity is None:
        return worth
    for part in parts:
        beaten = beaten_affinity(part.affinity)
        if beaten is None or beaten.pk != target_affinity.pk or part.affinity.pk in worth:
            continue
        worth[part.affinity.pk] = roll_spend_worth(sheet, part.affinity, stat=stat)
    return worth


def edge_percent_kept(config: AuraPowerConfig, target_skill_rank: int) -> int:
    """The percent of an attacker's edge left after the target's skill shrinks it, never below 0."""
    shrink = target_skill_rank * config.edge_mitigation_percent_per_skill_point
    return max(0, FULL_WORTH_PERCENT - shrink)


def _with_article(word: str) -> str:
    """``word`` with the right indefinite article: "a Primal", "an Abyssal"."""
    return f"{'an' if word[:1].lower() in VOWELS else 'a'} {word}"


def _worth_name(affinity: Affinity) -> str:
    """What the player calls the affinity's check: its active skill's name, else its own."""
    skill = active_affinity_skill(affinity)
    return skill.name if skill is not None else affinity.name


def edge_lines(
    *,
    edge: CastEdge,
    config: AuraPowerConfig,
) -> tuple[EdgeLine, ...]:
    """One line per part whose affinity beats the cast's target affinity (#5347).

    Each part's edge is its own power times the staff-set edge percent times its affinity's worth
    roll, shrunk by the target's skill, rounded down. A part the target's affinity is not beaten
    by adds nothing, and no line is ever negative. When the cast has more than one part, each
    line names its part.
    """
    target = edge.target_affinity
    if target is None:
        return ()
    kept = edge_percent_kept(config, edge.target_skill_rank)
    named = len(edge.parts) > 1
    lines: list[EdgeLine] = []
    for part in edge.parts:
        beaten = beaten_affinity(part.affinity)
        if beaten is None or beaten.pk != target.pk or part.power <= 0:
            continue
        worth = edge.worth_by_affinity.get(part.affinity.pk, FULL_WORTH_PERCENT)
        amount = (
            part.power
            * config.affinity_edge_percent
            * worth
            * kept
            // (PERCENT_SQUARED * FULL_WORTH_PERCENT)
        )
        if amount <= 0:
            continue
        subject = "wound" if edge.target_is_wound else "target"
        label = f"Edge against {_with_article(target.name)} {subject}"
        if named:
            label += f", {part.affinity.name} part"
        detail = (
            f"{part.power} power x ({config.affinity_edge_percent}% edge x "
            f"{_worth_name(part.affinity)} worth {worth}%)"
            f" = {config.affinity_edge_percent * worth // FULL_WORTH_PERCENT}%"
        )
        if kept < FULL_WORTH_PERCENT:
            detail += f", {kept}% of it after the target's skill"
        lines.append(
            EdgeLine(label=label, detail=detail, amount=amount, affinity_name=part.affinity.name)
        )
    return tuple(lines)


def defence_edge_modifier(
    defender: CharacterSheet,
    attacker: CombatOpponent | ObjectDB,  # noqa: OBJECTDB_PARAM - an attacker may be any object an opponent stands on
) -> ModifierContribution | None:
    """The edge a defence roll carries from the two affinities, or None (#5347).

    Read from her aura, so it holds on any defence she makes. When her affinity beats the
    attacker's, the roll gains the edge percent of one difficulty level, scaled by the worth
    roll of her affinity. When the attacker's affinity beats hers, the roll loses the same edge
    at full worth (an NPC does not roll), shrunk by her skill in her own affinity and never
    below zero, so her skill never gives her an edge of her own. No authored affinity and no
    sheet on the attacker, no aura on her, or no staff config row, gives nothing.
    """
    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415
    from world.checks.services import difficulty_points  # noqa: PLC0415
    from world.checks.types import ModifierContribution  # noqa: PLC0415
    from world.magic.services.power_terms import get_aura_power_config  # noqa: PLC0415

    config = get_aura_power_config()
    if config is None:
        return None
    hers = entity_affinity(defender)
    theirs = entity_affinity(attacker)
    if hers is None or theirs is None:
        return None
    one_level = difficulty_points(1)
    beaten_by_hers = beaten_affinity(hers)
    if beaten_by_hers is not None and beaten_by_hers.pk == theirs.pk:
        worth = roll_spend_worth(defender, hers)
        value = one_level * config.affinity_edge_percent * worth // PERCENT_SQUARED
    else:
        beaten_by_theirs = beaten_affinity(theirs)
        if beaten_by_theirs is None or beaten_by_theirs.pk != hers.pk:
            return None
        kept = edge_percent_kept(config, skill_rank_in(hers, defender))
        value = -(
            one_level
            * config.affinity_edge_percent
            * FULL_WORTH_PERCENT
            * kept
            // (PERCENT_SQUARED * FULL_WORTH_PERCENT)
        )
    if value == 0:
        return None
    return ModifierContribution(
        source_kind=ModifierSourceKind.AFFINITY, source_label=EDGE_LABEL, value=value
    )

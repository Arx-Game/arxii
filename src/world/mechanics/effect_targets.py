"""The maneuver effect reader (#4783).

``effect_value`` is the one place a maneuver's number is read: the effect's catalog base
value plus every modifier total a character has on a target scoped to that effect (or to
its kind). Combat and scene maneuvers call it instead of a constant.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from django.db.models import Q

from world.checks.modifier_values import load_taper_rules
from world.checks.services import modifier_target_contributions
from world.checks.types import ModifierBreakdown, ModifierContribution
from world.conditions.services import (
    _active_matching_instances,
    condition_target_contributions,
    get_condition_modifier_total,
)
from world.magic.services.technique_functions import functions_of
from world.mechanics.constants import MANEUVER_EFFECT_CATEGORY_NAME, EffectKind
from world.mechanics.level_terms import holder_level_of, try_level_share
from world.mechanics.maneuver_effects import get_maneuver_effect
from world.mechanics.models import ManeuverEffect, ModifierTarget, ObjectProperty, Property
from world.mechanics.services import get_modifier_total
from world.mechanics.types import OpponentFacts, TechniqueEffectContext

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Resonance, Technique
    from world.mechanics.derived_amounts import DerivedInputs

PARTIAL_PROTECTION_CAP = 100


def effect_value(sheet: "CharacterSheet | None", key: str) -> int:
    """The value of maneuver effect ``key`` for ``sheet``: base plus its modifiers.

    A target counts when it is active, sits in the maneuver effect category and is scoped to
    this effect, or to this effect's kind. A target with neither scope matches nothing. Each
    target contributes its modifier total (distinctions, gear, vow scaling) and its
    active-condition total. The result is never below 0, and partial protection never
    above 100 (a stop of more than all of the damage means nothing). With no sheet there
    are no modifiers, so the base value comes back.
    """
    effect = get_maneuver_effect(key)
    return _clamp(effect.kind, effect.base_value + effect_modifier_total(sheet, key))


def effect_levels(
    sheet: "CharacterSheet | None", key: str, *, lance: bool = False
) -> Decimal | None:
    """The size of maneuver effect ``key`` as levels, or None when it has no size (#5424).

    A sized effect is a share of a level at the holder's own level (a maneuver is the holder's
    own, so the fall-off rule leaves its fraction whole). A lance doubles it, as it doubles a
    flat base. None means the effect keeps its flat base value: it has no size, there is no
    sheet, or the check lane is not seeded.
    """
    if sheet is None:
        return None
    size = get_maneuver_effect(key).size
    holder_level = holder_level_of(sheet)
    share = try_level_share(size, modifier_level=holder_level, holder_level=holder_level)
    if share is None:
        return None
    return share * 2 if lance else share


def effect_modifier_total(
    sheet: "CharacterSheet | None",
    key: str,
    *,
    kind_wide: bool = True,
    inputs: "DerivedInputs | None" = None,
) -> int:
    """The unclamped sum of every modifier on maneuver effect ``key`` for ``sheet``.

    With ``kind_wide=False`` only targets scoped to this effect itself count; a target
    that names just the kind of effect (it already reaches techniques) is left out.

    The same targets ``effect_value`` counts, without the base value and without the floor
    or cap, so a caller that scales the base itself (a lance doubling a charge) can clamp
    once, on its own total. With no sheet there are no modifiers: 0. ``inputs`` carries the
    soak of the opponent a Charge hits (#4892); without it a soak row reads 0.
    """
    if sheet is None:
        return 0
    targets = _matching_targets(get_maneuver_effect(key), kind_wide=kind_wide)
    return _modifier_total(sheet, targets, inputs)


def effect_values(sheets: Iterable["CharacterSheet"], key: str) -> dict[int, int]:
    """``effect_value`` for several sheets at once, keyed by sheet pk.

    The catalog row and its matching targets are read once for the whole batch; only each
    sheet's own modifier totals are read per sheet. For a maneuver several characters
    perform together (every ally covering one fleer).
    """
    effect = get_maneuver_effect(key)
    targets = _matching_targets(effect)
    return {
        sheet.pk: _clamp(effect.kind, effect.base_value + _modifier_total(sheet, targets))
        for sheet in sheets
    }


def _matching_targets(effect: ManeuverEffect, *, kind_wide: bool = True) -> list[ModifierTarget]:
    """The active maneuver-effect targets scoped to ``effect`` or (``kind_wide``) its kind.

    A target with any technique scope belongs to the technique reader and never matches
    a maneuver, though it names a kind (#4822).
    """
    scope = Q(scope_maneuver_effect_id=effect.pk)
    if kind_wide:
        scope |= Q(scope_effect_kind=effect.kind)
    return list(
        ModifierTarget.objects.filter(
            category__name=MANEUVER_EFFECT_CATEGORY_NAME,
            is_active=True,
            scope_technique__isnull=True,
            scope_gift__isnull=True,
            scope_technique_function="",
            scope_damage_type__isnull=True,
            scope_resonance__isnull=True,
            scope_opponent_property__isnull=True,
            scope_opponent_condition__isnull=True,
        ).filter(scope)
    )


def technique_effect_context(
    sheet: "CharacterSheet",
    technique: "Technique",
    *,
    damage_type_id: int | None = None,
    cast_resonance: "Resonance | None" = None,
) -> TechniqueEffectContext:
    """Describe ``technique`` as cast by ``sheet`` for the technique-scoped targets.

    ``cast_resonance`` is the one resonance a cast is worked in (#5231): a resonance-scoped
    target then matches only it. A caller that is not a cast leaves it out and the context
    holds every resonance the Gift manifests as for the caster.
    """
    from world.magic.specialization.services import cast_working_resonances  # noqa: PLC0415

    gift = technique.gift
    gift_ids = {gift.pk}
    if gift.parent_id is not None:
        gift_ids.add(gift.parent_id)
    return TechniqueEffectContext(
        technique_id=technique.pk,
        gift_ids=frozenset(gift_ids),
        functions=functions_of(technique),
        resonance_ids=frozenset(
            r.pk for r in cast_working_resonances(sheet.character, technique, cast_resonance)
        ),
        damage_type_id=damage_type_id,
    )


def technique_effect_targets(kind: str) -> list[ModifierTarget]:
    """Active maneuver-effect targets for ``kind`` that name no one maneuver effect.

    Kind-only targets (no technique scope) and technique-scoped ones both come back;
    ``technique_effect_total`` narrows them to a cast. One query.
    """
    return list(
        ModifierTarget.objects.filter(
            category__name=MANEUVER_EFFECT_CATEGORY_NAME,
            is_active=True,
            scope_effect_kind=kind,
            scope_maneuver_effect__isnull=True,
        )
    )


def technique_effect_total(
    sheet: "CharacterSheet | None",
    context: TechniqueEffectContext,
    targets: list[ModifierTarget],
    inputs: "DerivedInputs | None" = None,
) -> int:
    """The unclamped sum of ``sheet``'s modifiers over the ``targets`` that fit ``context``.

    A target fits when every technique scope it sets matches the cast. No sheet, no
    modifiers: 0. ``inputs`` carries the soak of the opponent being hit (#4892).
    """
    if sheet is None:
        return 0
    return _modifier_total(sheet, [t for t in targets if _fits(t, context)], inputs)


def opponent_targets_exist(targets: list[ModifierTarget]) -> bool:
    """Whether any of ``targets`` is narrowed by who the effect lands on (#4823)."""
    return any(target.has_opponent_scope for target in targets)


def opponent_facts(
    target: "ObjectDB | None",  # noqa: OBJECTDB_PARAM - an opponent may be any object, or none
) -> OpponentFacts:
    """The properties and conditions ``target`` carries, for an opponent-scoped modifier.

    Property ids are the union of the three surfaces the game's "has property" reads: the
    target's stored ``ObjectProperty`` rows, the ``properties`` of the template and current
    stage of each of its active conditions (``PropertyRequirement._granted_by_condition``),
    and, when it has a character sheet, the primary persona's authored tags
    (``CharacterSheet.has_property``). Condition ids are the templates of those active
    conditions. "Active" is the conditions app's own: not suppressed, not past an in-game
    expiry. A fixed handful of queries however many conditions it holds; with no object,
    nothing.
    """
    if target is None:
        return OpponentFacts()
    from world.scenes.constants import PersonaType  # noqa: PLC0415

    instances = list(
        _active_matching_instances([target], Q()).values_list("condition_id", "current_stage_id")
    )
    condition_ids = {condition_id for condition_id, _ in instances}
    stage_ids = {stage_id for _, stage_id in instances if stage_id is not None}
    property_ids = set(
        ObjectProperty.objects.filter(object_id=target.pk).values_list("property_id", flat=True)
    )
    if condition_ids:
        property_ids.update(
            Property.objects.filter(
                Q(condition_templates__in=condition_ids)
                | Q(condition_stages_carrying__in=stage_ids)
            ).values_list("pk", flat=True)
        )
    # A character's sheet shares the object's pk, so the persona is reached without
    # fetching the sheet.
    property_ids.update(
        Property.objects.filter(
            personas__character_sheet_id=target.pk,
            personas__persona_type=PersonaType.PRIMARY,
        ).values_list("pk", flat=True)
    )
    return OpponentFacts(frozenset(property_ids), frozenset(condition_ids))


@dataclass(frozen=True)
class TechniqueConditionBonus:
    """The caster's modifiers on the conditions one cast applies, worked out per target (#4823).

    Built once per cast by ``for_cast``: both target lists load first, and with neither in
    the game there is nothing to match, so no context is built. ``for_target`` answers "what
    do the matching modifiers add to a condition landing on this target", as a
    ``(severity, duration)`` pair, worked out once per target per cast and reused by every
    later row.
    A target's properties and conditions are read only when a severity or duration target is
    narrowed by who it lands on, and are read before the cast's first condition lands, since
    the builder works out every row before any is applied. ``none`` is ``(0, 0)`` for everyone.
    Unclamped: the condition builder floors a negative bonus at 1.
    """

    sheet: "CharacterSheet | None"
    context: TechniqueEffectContext | None
    severity_targets: list[ModifierTarget]
    duration_targets: list[ModifierTarget]
    totals: dict[int | None, tuple[int, int]] = field(default_factory=dict)

    @classmethod
    def none(cls) -> "TechniqueConditionBonus":
        return cls(sheet=None, context=None, severity_targets=[], duration_targets=[])

    @classmethod
    def for_cast(
        cls,
        sheet: "CharacterSheet | None",
        technique: "Technique",
        *,
        cast_resonance: "Resonance | None" = None,
    ) -> "TechniqueConditionBonus":
        """The bonus for ``sheet`` casting ``technique``'s own conditions; none with no sheet.

        ``cast_resonance`` is the resonance the cast is worked in (#5231), when the caller is
        a cast.
        """
        if sheet is None:
            return cls.none()
        severity_targets = technique_effect_targets(EffectKind.CONDITION_SEVERITY)
        duration_targets = technique_effect_targets(EffectKind.CONDITION_DURATION)
        if not severity_targets and not duration_targets:
            return cls.none()
        return cls(
            sheet=sheet,
            context=technique_effect_context(sheet, technique, cast_resonance=cast_resonance),
            severity_targets=severity_targets,
            duration_targets=duration_targets,
        )

    def for_target(
        self,
        target: "ObjectDB",  # noqa: OBJECTDB_PARAM - a condition may land on any object
    ) -> tuple[int, int]:
        """The ``(severity, duration)`` the modifiers add to a condition landing on ``target``."""
        context = self.context
        if context is None:
            return 0, 0
        narrowed = opponent_targets_exist(self.severity_targets) or opponent_targets_exist(
            self.duration_targets
        )
        # Without an opponent scope every target gets the same answer: one entry, no reads.
        key = target.pk if narrowed else None
        if key not in self.totals:
            if narrowed:
                context = context.landing_on(opponent_facts(target))
            self.totals[key] = (
                technique_effect_total(self.sheet, context, self.severity_targets),
                technique_effect_total(self.sheet, context, self.duration_targets),
            )
        return self.totals[key]


def _fits(target: ModifierTarget, context: TechniqueEffectContext) -> bool:
    """Whether every technique scope ``target`` sets matches ``context``."""
    checks = (
        (target.scope_technique_id, context.technique_id == target.scope_technique_id),
        (target.scope_gift_id, target.scope_gift_id in context.gift_ids),
        (
            target.scope_technique_function,
            target.scope_technique_function in context.functions,
        ),
        (target.scope_damage_type_id, context.damage_type_id == target.scope_damage_type_id),
        (target.scope_resonance_id, target.scope_resonance_id in context.resonance_ids),
        (
            target.scope_opponent_property_id,
            target.scope_opponent_property_id in context.opponent_property_ids,
        ),
        (
            target.scope_opponent_condition_id,
            target.scope_opponent_condition_id in context.opponent_condition_ids,
        ),
    )
    return all(matches for scope, matches in checks if scope)


def _modifier_total(
    sheet: "CharacterSheet",
    targets: list[ModifierTarget],
    inputs: "DerivedInputs | None" = None,
) -> int:
    """``sheet``'s modifier and active-condition totals summed over ``targets``.

    A target whose kind has a value lane (damage, to-hit, partial protection; #4876) is read
    as the stat read is: its CHARACTER, EQUIPMENT and CONDITION contributions, a sized
    distinction effect or technique buff valued from the lane's table, all of them gathered
    into one breakdown that tapers by the lane's rows. Every other target is a flat sum.
    For unsized rows and a lane with no taper rows the two reads agree. ``inputs`` reaches the
    laned rows' derived amounts (#4892); only a damage target can take the soak input, and
    damage is laned.
    """
    flat = 0
    laned: dict[str, list[ModifierContribution]] = {}
    for target in targets:
        lane = target.value_lane
        if lane is None:
            flat += get_modifier_total(sheet, target) + get_condition_modifier_total(sheet, target)
            continue
        laned.setdefault(lane, []).extend(
            modifier_target_contributions(sheet, target, lane=lane, inputs=inputs)
            + condition_target_contributions(sheet, target, lane=lane, inputs=inputs)
        )
    return flat + sum(_tapered_total(lane, rows) for lane, rows in laned.items())


def _tapered_total(lane: str, contributions: list[ModifierContribution]) -> int:
    """One lane's contributions summed, each source kind's piles tapered by the lane's rows.

    The taper rules load only when some kind has two or more contributions, as on the stat
    read, so a read with no pile runs no extra query.
    """
    kinds = Counter(contribution.source_kind for contribution in contributions)
    has_pile = any(count >= 2 for count in kinds.values())  # noqa: PLR2004
    tapers = load_taper_rules(lane) if has_pile else {}
    return ModifierBreakdown(contributions=contributions, tapers=tapers).total


def _clamp(kind: str, value: int) -> int:
    """Floor at 0; cap partial protection at 100."""
    value = max(0, value)
    if kind == EffectKind.PARTIAL_PROTECTION:
        return min(value, PARTIAL_PROTECTION_CAP)
    return value

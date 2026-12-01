"""
Factories for conditions app tests.
"""

from decimal import Decimal

import factory
from factory.django import DjangoModelFactory

from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
    TriggerFactory,
)
from world.conditions.constants import (
    BLEED_OUT_SEED_TEMPLATE_NAME,
    POISONED_CONDITION_NAME,
    UNCONSCIOUS_CONDITION_NAME,
    CompulsionForbidden,
    CompulsionResult,
    CompulsionWant,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
    ControlLossFiresOn,
    DamageTickTiming,
    DurationType,
    TreatmentTargetKind,
)
from world.conditions.models import (
    CapabilityType,
    Compulsion,
    CompulsionForbiddenAction,
    CompulsionResistBand,
    ConditionCapabilityEffect,
    ConditionCategory,
    ConditionCheckModifier,
    ConditionConditionInteraction,
    ConditionDamageInteraction,
    ConditionDamageOverTime,
    ConditionInstance,
    ConditionModifierEffect,
    ConditionResistanceModifier,
    ConditionStage,
    ConditionStruggleBand,
    ConditionTemplate,
    ControlLossBand,
    ControlLossTrigger,
    DamageSuccessLevelMultiplier,
    DamageType,
    PenetrationOutcomeFactor,
    TreatmentTemplate,
)


class ConditionCategoryFactory(DjangoModelFactory):
    """Factory for ConditionCategory."""

    class Meta:
        model = ConditionCategory
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Category {n}")
    description = "Test category"
    is_negative = True
    display_order = factory.Sequence(lambda n: n)


class CapabilityTypeFactory(DjangoModelFactory):
    """Factory for CapabilityType."""

    class Meta:
        model = CapabilityType
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Capability {n}")
    description = "Test capability"
    innate_baseline = 0


class DamageTypeFactory(DjangoModelFactory):
    """Factory for DamageType."""

    class Meta:
        model = DamageType
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Damage {n}")
    description = "Test damage type"
    color_hex = "#FF0000"


def ensure_radiant_damage_type() -> DamageType:
    """Idempotently get-or-create the 'Radiant' DamageType used by sunlight exposure (#1588).

    Returns the same pk across calls; safe to invoke from seeds, factories, and tests.
    """
    dt, _created = DamageType.objects.get_or_create(name="Radiant")
    return dt


def ensure_drowning_damage_type() -> DamageType:
    """Idempotently get-or-create the 'Drowning' DamageType (#1714).

    Returns the same pk across calls; safe to invoke from seeds, factories, and tests.
    """
    dt, _created = DamageType.objects.get_or_create(name="Drowning")
    return dt


def ensure_falling_damage_type() -> DamageType:
    """Idempotently get-or-create the 'Falling' DamageType (#1714).

    Returns the same pk across calls; safe to invoke from seeds, factories, and tests.
    """
    dt, _created = DamageType.objects.get_or_create(name="Falling")
    return dt


class ConditionTemplateFactory(DjangoModelFactory):
    """Factory for ConditionTemplate."""

    class Meta:
        model = ConditionTemplate
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Condition {n}")
    category = factory.SubFactory(ConditionCategoryFactory)
    description = "Test condition"
    default_duration_type = DurationType.ROUNDS
    default_duration_value = 3
    is_stackable = False
    max_stacks = 1
    has_progression = False
    can_be_dispelled = True


class HarmConditionFactory(ConditionTemplateFactory):
    """A condition that deals damage the moment it is applied, with the flow and trigger
    staff author for it (#3771).

    ``damage_type_name`` is the name the flow step hands ``deal_condition_harm``; without it
    a damage type is made. The name is not checked, so a test can author a wrong one.
    """

    name = factory.Sequence(lambda n: f"Harm Condition {n}")
    default_duration_type = DurationType.UNTIL_USED

    @factory.post_generation
    def damage_type_name(
        self,
        create: bool,
        extracted: str | None,
        **kwargs: object,
    ) -> None:
        if not create:
            return
        name = extracted or DamageTypeFactory().name
        flow = FlowDefinitionFactory(name=f"{self.name} harm flow")
        FlowStepDefinitionFactory(
            flow=flow,
            action=FlowActionChoices.CALL_SERVICE_FUNCTION,
            variable_name="deal_condition_harm",
            parameters={"payload": "@payload", "damage_type": name},
        )
        trigger = TriggerDefinitionFactory(
            name=f"{self.name} applied",
            event_name=EventName.CONDITION_APPLIED,
            flow_definition=flow,
            base_filter_condition={
                "and": [
                    {"path": "target", "op": "==", "value": "self"},
                    {"path": "instance.condition.name", "op": "==", "value": self.name},
                ]
            },
        )
        self.reactive_triggers.add(trigger)


class UnconsciousConditionFactory(ConditionTemplateFactory):
    """Seed factory for the 'Unconscious' condition mechanism (Task 5 / #595).

    Sets only the name constant; capability effects and stage wiring are
    added by caller code or ``ConditionCapabilityEffectFactory``.
    The factory does NOT auto-create stages — tests build them explicitly
    via ``ConditionStageFactory``.
    """

    name = UNCONSCIOUS_CONDITION_NAME


def _designate_bleeding_out(obj, create, _extracted, **_kwargs):
    """Point an unset bleed-out designation at a created factory object."""
    if not create:
        return
    from world.vitals.peril_designations import designate_unset_peril_conditions

    designate_unset_peril_conditions(bleed_out=obj)


class BleedingOutConditionFactory(ConditionTemplateFactory):
    """Seed factory for the 'Bleeding Out' condition mechanism (Task 5 / #595).

    Sets only the name constant and marks the template as progressive so
    ``apply_condition`` correctly initialises ``current_stage``.
    Tests build the concrete stages via ``ConditionStageFactory``.
    """

    name = BLEED_OUT_SEED_TEMPLATE_NAME
    has_progression = True

    designate = factory.PostGeneration(_designate_bleeding_out)


class PoisonedConditionFactory(ConditionTemplateFactory):
    """Seed factory for the staged acute 'Poisoned' condition (#1050).

    Sets the name constant and marks the template progressive + stackable so
    ``apply_condition`` initialises ``current_stage`` and stacks correctly.
    Tests build the concrete stages via ``ConditionStageFactory`` (or call
    ``ensure_poison_content`` for the fully seeded content).
    """

    name = POISONED_CONDITION_NAME
    has_progression = True
    is_stackable = True
    max_stacks = 5


class ConditionStageFactory(DjangoModelFactory):
    """Factory for ConditionStage."""

    class Meta:
        model = ConditionStage

    condition = factory.SubFactory(ConditionTemplateFactory, has_progression=True)
    stage_order = factory.Sequence(lambda n: (n % 5) + 1)  # cycle 1..5 to prevent overflow
    name = factory.Sequence(lambda n: f"Stage {n + 1}")
    description = "Test stage"
    rounds_to_next = 2
    severity_multiplier = factory.LazyAttribute(
        lambda o: round(1.0 + ((o.stage_order - 1) * 0.5), 2)
    )
    severity_threshold = None
    consequence_pool = None


class ConditionCapabilityEffectFactory(DjangoModelFactory):
    """Factory for ConditionCapabilityEffect."""

    class Meta:
        model = ConditionCapabilityEffect

    condition = factory.SubFactory(ConditionTemplateFactory)
    stage = None
    capability = factory.SubFactory(CapabilityTypeFactory)
    value = -25


class ConditionModifierEffectFactory(DjangoModelFactory):
    """Factory for ConditionModifierEffect."""

    class Meta:
        model = ConditionModifierEffect

    condition = factory.SubFactory(ConditionTemplateFactory)
    stage = None
    modifier_target = factory.SubFactory("world.mechanics.factories.ModifierTargetFactory")
    value = 0
    scales_with_severity = False


class ConditionCheckModifierFactory(DjangoModelFactory):
    """Factory for ConditionCheckModifier.

    By default creates an exact-FK row (check_type set, check_category null).
    For a category-targeted row, pass check_type=None and check_category=<category>.
    """

    class Meta:
        model = ConditionCheckModifier

    condition = factory.SubFactory(ConditionTemplateFactory)
    stage = None
    check_type = factory.SubFactory("world.checks.factories.CheckTypeFactory")
    check_category = None
    modifier_value = -10
    scales_with_severity = False


class ConditionResistanceModifierFactory(DjangoModelFactory):
    """Factory for ConditionResistanceModifier."""

    class Meta:
        model = ConditionResistanceModifier

    condition = factory.SubFactory(ConditionTemplateFactory)
    stage = None
    damage_type = factory.SubFactory(DamageTypeFactory)
    modifier_value = 25


class ConditionDamageOverTimeFactory(DjangoModelFactory):
    """Factory for ConditionDamageOverTime."""

    class Meta:
        model = ConditionDamageOverTime

    condition = factory.SubFactory(ConditionTemplateFactory)
    stage = None
    damage_type = factory.SubFactory(DamageTypeFactory)
    base_damage = 5
    scales_with_severity = True
    scales_with_stacks = True
    # END_OF_ROUND is the convention + safe default (#1762); START_OF_ROUND is a
    # deliberate, un-shieldable, scene-inert opt-in — pass it explicitly if intended.
    tick_timing = DamageTickTiming.END_OF_ROUND
    is_long_term = False


class ConditionDamageInteractionFactory(DjangoModelFactory):
    """Factory for ConditionDamageInteraction."""

    class Meta:
        model = ConditionDamageInteraction

    condition = factory.SubFactory(ConditionTemplateFactory)
    damage_type = factory.SubFactory(DamageTypeFactory)
    damage_modifier_percent = 50
    removes_condition = False
    applies_condition = None
    applied_condition_severity = 1


class ConditionConditionInteractionFactory(DjangoModelFactory):
    """Factory for ConditionConditionInteraction."""

    class Meta:
        model = ConditionConditionInteraction

    condition = factory.SubFactory(ConditionTemplateFactory)
    other_condition = factory.SubFactory(ConditionTemplateFactory)
    trigger = ConditionInteractionTrigger.ON_OTHER_APPLIED
    outcome = ConditionInteractionOutcome.REMOVE_SELF
    result_condition = None
    priority = 0


class ConditionInstanceFactory(DjangoModelFactory):
    """Factory for ConditionInstance."""

    class Meta:
        model = ConditionInstance

    # A real typeclassed object — bare ObjectDB rows lack the ObjectParent
    # mixin (no trigger_handler/character_sheet) and can't exist in production.
    target = factory.LazyFunction(
        lambda: __import__(
            "evennia_extensions.factories", fromlist=["ObjectDBFactory"]
        ).ObjectDBFactory(db_key="TestTarget")
    )
    condition = factory.SubFactory(ConditionTemplateFactory)
    current_stage = None
    stacks = 1
    severity = 1
    rounds_remaining = 3
    stage_rounds_remaining = None
    source_character = None
    source_technique = None
    source_vow = None
    source_description = ""
    is_suppressed = False


class TreatmentTemplateFactory(DjangoModelFactory):
    """Factory for TreatmentTemplate."""

    class Meta:
        model = TreatmentTemplate

    key = factory.Sequence(lambda n: f"treatment-{n}")
    name = factory.Sequence(lambda n: f"Treatment {n}")
    description = "Test treatment"
    target_condition = factory.SubFactory(ConditionTemplateFactory)
    target_kind = TreatmentTargetKind.AFTERMATH
    check_type = factory.SubFactory("world.checks.factories.CheckTypeFactory")
    target_difficulty_level = 0
    requires_bond = False
    resonance_cost = 0
    anima_cost = 0
    once_per_scene_per_helper = True
    scene_required = True
    backlash_severity_on_failure = 0
    backlash_target_condition = None
    reduction_on_crit = 5
    reduction_on_success = 3
    reduction_on_partial = 1
    reduction_on_failure = 0
    mend_on_crit = 0
    mend_on_success = 0
    mend_on_partial = 0
    once_per_wound_per_helper = False


class _ReactiveConditionFactory:
    """Helper that composes Event + TriggerDefinition + ConditionInstance + Trigger.

    Not a DjangoModelFactory — this is a callable composition wrapper.
    Callers invoke ``ReactiveConditionFactory(event_name=...)`` mimicking the
    DjangoModelFactory API.

    Use ``target=...`` to attach the reactive condition to an existing ObjectDB
    (Character, room, item). If omitted, the underlying ConditionInstanceFactory
    creates a throwaway ObjectDB.
    """

    @classmethod
    def create(
        cls,
        *,
        event_name: str,
        filter_condition: dict | None = None,
        flow_definition=None,
        target=None,
        stage=None,
    ):
        flow_def = flow_definition or FlowDefinitionFactory()
        trigger_def = TriggerDefinitionFactory(
            event_name=event_name,
            flow_definition=flow_def,
        )
        condition_kwargs = {}
        if target is not None:
            condition_kwargs["target"] = target
        condition = ConditionInstanceFactory(**condition_kwargs)
        return TriggerFactory(
            trigger_definition=trigger_def,
            obj=condition.target,
            source_condition=condition,
            source_stage=stage,
            additional_filter_condition=filter_condition,
        )

    def __call__(self, **kwargs):
        return self.create(**kwargs)


ReactiveConditionFactory = _ReactiveConditionFactory()


def install_cancel_damage_trigger(objectdb: object) -> None:
    """Install a DAMAGE_PRE_APPLY trigger on *objectdb* that cancels the event.

    Builds a FlowDefinition with a single CANCEL_EVENT step and a
    TriggerDefinition scoped to DAMAGE_PRE_APPLY with a self-target filter
    (fires only when ``payload.target`` is *objectdb* itself).  Used in tests
    to verify that opponent-side DAMAGE_PRE_APPLY emission honours cancellation.

    Args:
        objectdb: The ObjectDB (Character / CombatNPC / etc.) on which to
            install the trigger.  Must already be in a room so that
            ``emit_event`` can reach it via the room's contents list.
    """
    from flows.constants import EventName
    from flows.consts import FlowActionChoices
    from flows.factories import (
        FlowDefinitionFactory,
        FlowStepDefinitionFactory,
        TriggerDefinitionFactory,
        TriggerFactory,
    )

    flow = FlowDefinitionFactory()
    FlowStepDefinitionFactory(
        flow=flow,
        parent_id=None,
        action=FlowActionChoices.CANCEL_EVENT,
        parameters={},
    )
    trigger_def = TriggerDefinitionFactory(
        event_name=EventName.DAMAGE_PRE_APPLY,
        flow_definition=flow,
    )
    TriggerFactory(
        trigger_definition=trigger_def,
        obj=objectdb,
        additional_filter_condition={"path": "target", "op": "==", "value": "self"},
        source_condition=None,
    )

    # Make the just-installed trigger visible to the next emit_event dispatch in
    # this transaction. A Trigger save notifies the handler via on_trigger_added,
    # whose cache reset is transaction.on_commit-deferred — and on_commit never
    # fires inside a rolled-back TestCase, so the trigger would stay invisible and
    # the cancel would not fire. Refresh synchronously (the #1584 / resolve_round
    # pattern).
    handler = objectdb.trigger_handler
    if handler is not None:
        handler.refresh()


# =============================================================================
# Scope 6 §8.3 — Aftermath condition factories
# =============================================================================


class SoulfrayTemplateFactory(ConditionTemplateFactory):
    """The Soulfray condition template, wired onto an existing ``SoulfrayConfig``.

    The game finds Soulfray through ``SoulfrayConfig.condition`` (#4122), so a test that
    wants Soulfray needs a config row pointing at its template. This factory creates the
    template under the seed name (pass ``name=`` to model a staff rename) and points the
    config row at it when one exists. A config made AFTER the template picks up the
    template made under the seed name (``SoulfrayConfigFactory``'s default); a test that
    never makes a config must make one itself.
    """

    name = factory.LazyFunction(lambda: _soulfray_seed_name())
    has_progression = True
    passive_decay_per_day = 1
    passive_decay_blocked_in_engagement = True

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        template = super()._create(model_class, *args, **kwargs)
        from world.magic.models import SoulfrayConfig

        config = SoulfrayConfig.objects.first()
        if config is not None and config.condition_id != template.pk:
            config.condition = template
            config.save(update_fields=["condition"])
        return template


def _soulfray_seed_name() -> str:
    from world.magic.constants import SOULFRAY_SEED_TEMPLATE_NAME

    return SOULFRAY_SEED_TEMPLATE_NAME


def _get_soulfray_template() -> ConditionTemplate:
    """Return the Soulfray ConditionTemplate, creating it if absent.

    Aftermath factories use this as a LazyFunction so they can be created in
    isolation (without calling SoulfrayContentFactory first). Callers that
    need the full seeded content (stages + properties) should use
    ``SoulfrayContentFactory()`` from ``world.magic.factories`` instead.
    """
    from world.magic.services.soulfray import get_soulfray_template

    return get_soulfray_template() or SoulfrayTemplateFactory()


def _default_treatment_check_type():
    """Return a throwaway CheckType for treatment factories.

    Seed-tuning PRs can replace the check type explicitly; this gives a
    usable default so tests don't require manual wiring.
    """
    from world.checks.factories import CheckTypeFactory

    return CheckTypeFactory()


class SoulAcheTemplateFactory(ConditionTemplateFactory):
    """Seed factory for the 'soul_ache' aftermath condition (§8.3)."""

    name = "soul_ache"
    description = "A dull, persistent ache in the soul."
    parent_condition = factory.LazyFunction(_get_soulfray_template)


class ArcaneTremorTemplateFactory(ConditionTemplateFactory):
    """Seed factory for the 'arcane_tremor' aftermath condition (§8.3)."""

    name = "arcane_tremor"
    description = "Uncontrolled tremors in the magical pathways."
    parent_condition = factory.LazyFunction(_get_soulfray_template)


class AuraBleedTemplateFactory(ConditionTemplateFactory):
    """Seed factory for the 'aura_bleed' aftermath condition (§8.3)."""

    name = "aura_bleed"
    description = "The aura bleeds raw power, leaving the mage dangerously exposed."
    parent_condition = factory.LazyFunction(_get_soulfray_template)


# =============================================================================
# Scope 6 §8.5 — Soulfray treatment template factories
# =============================================================================


class SoulfrayStabilizeAftermathTreatmentFactory(DjangoModelFactory):
    """Seed factory for 'soulfray_stabilize_aftermath' treatment (§8.5)."""

    class Meta:
        model = TreatmentTemplate
        django_get_or_create = ("key",)

    key = "soulfray_stabilize_aftermath"
    name = "Stabilize Soulfray Aftermath"
    description = "An ally attempts to stabilize a Soulfray aftermath condition."
    target_condition = factory.LazyFunction(_get_soulfray_template)
    target_kind = TreatmentTargetKind.AFTERMATH
    check_type = factory.LazyFunction(_default_treatment_check_type)
    requires_bond = True
    resonance_cost = 1
    anima_cost = 0
    once_per_scene_per_helper = True
    backlash_severity_on_failure = 1
    backlash_target_condition = factory.LazyFunction(_get_soulfray_template)
    reduction_on_crit = 3
    reduction_on_success = 2
    reduction_on_partial = 1
    reduction_on_failure = 0


class SoulfrayStabilizeMageScarTreatmentFactory(DjangoModelFactory):
    """Seed factory for 'soulfray_stabilize_mage_scar' treatment (§8.5)."""

    class Meta:
        model = TreatmentTemplate
        django_get_or_create = ("key",)

    key = "soulfray_stabilize_mage_scar"
    name = "Stabilize Pending Mage Scar"
    description = "An ally attempts to reduce the severity of a pending Mage Scar."
    target_condition = factory.LazyFunction(_get_soulfray_template)
    target_kind = TreatmentTargetKind.PENDING_ALTERATION
    check_type = factory.LazyFunction(_default_treatment_check_type)
    requires_bond = True
    resonance_cost = 2
    anima_cost = 0
    once_per_scene_per_helper = True
    backlash_severity_on_failure = 1
    backlash_target_condition = factory.LazyFunction(_get_soulfray_template)
    reduction_on_crit = 2
    reduction_on_success = 1
    reduction_on_partial = 1
    reduction_on_failure = 0


class DamageSuccessLevelMultiplierFactory(DjangoModelFactory):
    class Meta:
        model = DamageSuccessLevelMultiplier
        django_get_or_create = ("min_success_level",)

    min_success_level = 2
    multiplier = Decimal("1.00")
    label = "Full"


class OathboundResolveConditionFactory(ConditionTemplateFactory):
    """Seed factory for the 'Oathbound Resolve' beneficial buff condition.

    Applied to covenant members who participate in the Renew the Oath rite.
    Uses UNTIL_END_OF_COMBAT so the buff expires naturally when the encounter
    ends (no manual cleanup required). Minimal ConditionTemplate — no stages,
    no modifier wiring beyond the default factory; severity is the scaling
    surface (see CovenantRite.base_severity / severity_per_extra_participant).
    """

    name = "Oathbound Resolve"
    description = (
        "Renewed by oath and comradeship, this character fights with heightened resolve. "
        "The bond of covenant fortifies them against doubt and fatigue."
    )
    default_duration_type = DurationType.UNTIL_END_OF_COMBAT
    # default_duration_value is unused for UNTIL_END_OF_COMBAT but the column is
    # NOT NULL; keep the parent's default of 3 (irrelevant at runtime).
    is_stackable = False
    can_be_dispelled = False


# =============================================================================
# Covenant rite role-package condition factories (#753 Task 10)
# =============================================================================


class OathboundFuryIConditionFactory(ConditionTemplateFactory):
    """Seed factory for the 'Oathbound Fury I' Sword-role buff (level 1+ band).

    Offensive package: strength + presence, scaling with severity.
    """

    name = "Oathbound Fury I"
    description = (
        "The covenant's oath sharpens the Sword's edge. This character strikes harder "
        "and commands the field with renewed purpose."
    )
    default_duration_type = DurationType.UNTIL_END_OF_COMBAT
    is_stackable = False
    can_be_dispelled = False


class OathboundFuryIIConditionFactory(ConditionTemplateFactory):
    """Seed factory for the 'Oathbound Fury II' Sword-role buff (level 4+ band).

    Richer offensive package: strength + presence + wits, scaling with severity.
    """

    name = "Oathbound Fury II"
    description = (
        "A veteran Sword's oath burns brighter still. Strength, commanding presence, "
        "and razor-sharp instincts combine into a formidable battlefield force."
    )
    default_duration_type = DurationType.UNTIL_END_OF_COMBAT
    is_stackable = False
    can_be_dispelled = False


class OathboundBulwarkConditionFactory(ConditionTemplateFactory):
    """Seed factory for the 'Oathbound Bulwark' Shield-role buff (level 1+ band).

    Defensive package: stability + stamina, scaling with severity.
    """

    name = "Oathbound Bulwark"
    description = (
        "The covenant's oath fortifies the Shield's resolve. This character endures more, "
        "holds the line longer, and resists punishment that would fell lesser warriors."
    )
    default_duration_type = DurationType.UNTIL_END_OF_COMBAT
    is_stackable = False
    can_be_dispelled = False


class OathboundGraceConditionFactory(ConditionTemplateFactory):
    """Seed factory for the 'Oathbound Grace' Crown-role buff (level 1+ band).

    Support package: composure + charm, scaling with severity.
    """

    name = "Oathbound Grace"
    description = (
        "The covenant's oath lends the Crown a serene authority. This character steadies "
        "allies with poise and draws their trust in the heat of battle."
    )
    default_duration_type = DurationType.UNTIL_END_OF_COMBAT
    is_stackable = False
    can_be_dispelled = False


class PenetrationOutcomeFactorFactory(DjangoModelFactory):
    class Meta:
        model = PenetrationOutcomeFactor
        django_get_or_create = ("min_success_level",)

    min_success_level = 1
    factor = Decimal("1.00")
    label = "Penetrated"


def wire_penetration_factors() -> list[PenetrationOutcomeFactor]:
    """Author the default penetration ladder (#639).

    Small, data-driven mapping from penetration-check success level to a
    power factor. Any failure (SL ≤ -1) bounces off the ward (factor 0); SL 0
    partially penetrates (half power); SL ≥ 1 fully penetrates; SL ≥ 3
    over-penetrates (a modest overpenetration bonus). The bounce tier sits at
    a low sentinel threshold so even a deep failure bounces rather than
    falling through to the full-power safety default. Idempotent via
    ``django_get_or_create``.
    """
    return [
        PenetrationOutcomeFactorFactory(
            min_success_level=-99, factor=Decimal("0.00"), label="Bounced"
        ),
        PenetrationOutcomeFactorFactory(
            min_success_level=0, factor=Decimal("0.50"), label="Partial"
        ),
        PenetrationOutcomeFactorFactory(
            min_success_level=1, factor=Decimal("1.00"), label="Penetrated"
        ),
        PenetrationOutcomeFactorFactory(
            min_success_level=3, factor=Decimal("1.50"), label="Overpenetrated"
        ),
    ]


class CompulsionFactory(DjangoModelFactory):
    """Factory for Compulsion; the condition's category alters behavior."""

    class Meta:
        model = Compulsion

    condition = factory.SubFactory(
        ConditionTemplateFactory,
        category=factory.SubFactory(
            ConditionCategoryFactory, name="Compulsion", alters_behavior=True
        ),
    )
    wants = CompulsionWant.ATTACK_OPPONENT
    check_type = factory.SubFactory("world.checks.factories.CheckTypeFactory")
    base_difficulty_level = 1
    difficulty_per_severity_tenths = 4


class CompulsionForbiddenActionFactory(DjangoModelFactory):
    class Meta:
        model = CompulsionForbiddenAction

    compulsion = factory.SubFactory(CompulsionFactory)
    action = CompulsionForbidden.FLEE
    extra_difficulty_tenths = 0


class CompulsionResistBandFactory(DjangoModelFactory):
    class Meta:
        model = CompulsionResistBand

    compulsion = factory.SubFactory(CompulsionFactory)
    outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    result = CompulsionResult.ACTS_FREELY
    action_penalty = 0
    control_change = 0


class ConditionStruggleBandFactory(DjangoModelFactory):
    """One condition's own row for one struggle outcome (#5347)."""

    class Meta:
        model = ConditionStruggleBand

    condition = factory.SubFactory(ConditionTemplateFactory)
    outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    break_free_result = ""
    break_free_severity = 0
    forced_burn_percent = 0


class ControlLossTriggerFactory(DjangoModelFactory):
    """A moon-pull trigger by default; the wound and stage kinds are traits."""

    class Meta:
        model = ControlLossTrigger

    vulnerability = factory.SubFactory(ConditionTemplateFactory)
    fires_on = ControlLossFiresOn.MOON_PULL
    check_type = factory.SubFactory("world.checks.factories.CheckTypeFactory")
    base_difficulty_level = 1
    relief_per_level_tenths = 0

    class Params:
        wound = factory.Trait(fires_on=ControlLossFiresOn.WOUND_THRESHOLD, health_below_percent=50)
        staged = factory.Trait(
            fires_on=ControlLossFiresOn.CONDITION_STAGE,
            vulnerability=factory.SubFactory(ConditionTemplateFactory, has_progression=True),
            stage=factory.SubFactory(
                ConditionStageFactory, condition=factory.SelfAttribute("..vulnerability")
            ),
        )


class ControlLossBandFactory(DjangoModelFactory):
    class Meta:
        model = ControlLossBand

    trigger = factory.SubFactory(ControlLossTriggerFactory)
    outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    intensity = 0
    control_change = 0
    severity = 1
    duration_rounds = 1

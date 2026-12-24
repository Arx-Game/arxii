from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import logging
from typing import TYPE_CHECKING, Any

import factory

from actions.constants import ActionCategory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSize
from world.classes.models import PathStage
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionModifierEffect
from world.covenants.constants import CovenantType, FocusPickLimitKind
from world.covenants.factories import CovenantFactory, CovenantRoleFactory
from world.magic.audere import (
    AudereThreshold,
    PendingAudereOffer,
)
from world.magic.audere_majora import (
    AudereMajoraCrossing,
    AudereMajoraFaithVariant,
    AudereMajoraThreshold,
)
from world.magic.constants import (
    AUDERE_MAJORA_SEED_TEMPLATE_NAME,
    AUDERE_SEED_TEMPLATE_NAME,
    SOULFRAY_SEED_TEMPLATE_NAME,
    STARTER_POWER_CURVE,
    STARTER_PRIMUM_STEPS,
    STARTER_RESONANCE_CHARGE_STEPS,
    AffinityInteractionAggressor,
    AffinityInteractionKind,
    AlterationKind,
    AlterationTier,
    EffectKind,
    GiftKind,
    GlimpseTagAxis,
    MagicActivity,
    MagicMilestoneKind,
    ParticipationRule,
    PendingAlterationStatus,
    PlaceStage,
    ResonanceValence,
    RestrictionKind,
    RitualExecutionKind,
    SubstanceRelationKind,
    TargetKind,
    TechniqueFunction,
    VitalBonusTarget,
)
from world.magic.exceptions import AffinityNotConfigured
from world.magic.models import (
    Affinity,
    AffinityInteraction,
    AnimaRitualPerformance,
    AuraPowerConfig,
    CharacterAnima,
    CharacterAura,
    CharacterCrossingText,
    CharacterGift,
    CharacterGiftUnlock,
    CharacterGlimpseTag,
    CharacterResonance,
    CharacterSurgeText,
    CharacterTechnique,
    CharacterThreadWeavingUnlock,
    CharacterTradition,
    EffectType,
    Facet,
    FacetEffectBonus,
    Gift,
    GiftUnlock,
    GlimpseTag,
    ImbuingProseTemplate,
    IntensityTier,
    KnownUltimate,
    MagicActivitySkill,
    MagicalAlterationEvent,
    MagicalAlterationTemplate,
    MagicProgressionMilestone,
    MishapPoolTier,
    Motif,
    MotifResonance,
    MotifResonanceAssociation,
    MotifResonanceStyle,
    PathGiftGrant,
    PendingAlteration,
    PortalAnchor,
    PortalAnchorKind,
    PrimumStep,
    Resonance,
    ResonanceChargeStep,
    Restriction,
    Ritual,
    RitualCheckConfig,
    RitualComponentRequirement,
    RitualLiturgy,
    SoulfrayConfig,
    StandingCapBand,
    StyleCapabilityRequirement,
    SubstancePowerStep,
    Technique,
    TechniqueAppliedCondition,
    TechniqueBudgetConfig,
    TechniqueCapabilityGrant,
    TechniqueCapabilityRequirement,
    TechniqueDamageProfile,
    TechniqueDraft,
    TechniqueDraftMoraleEffect,
    TechniqueFunctionTag,
    TechniqueMoraleEffect,
    TechniqueOutcomeModifier,
    TechniqueRemovedCondition,
    TechniqueStyle,
    TechniqueTeachingOffer,
    TechniqueTierBudget,
    Thread,
    ThreadLevelUnlock,
    ThreadPullCost,
    ThreadPullEffect,
    ThreadResonance,
    ThreadSurvivabilityTuning,
    ThreadWeavingTeachingOffer,
    ThreadWeavingUnlock,
    ThreadXPLockedLevel,
    Tradition,
    TraditionGiftGrant,
)
from world.magic.models.anima import AnimaConfig
from world.magic.models.fall_redemption import ConversionType
from world.magic.models.knowledge import CharacterRitualKnowledge
from world.magic.models.manifestation import CharacterManifestation, TechniqueManifestOption
from world.magic.types.ritual import SoulfrayContent
from world.mechanics.constants import MANEUVER_EFFECT_CATEGORY_NAME, EffectKind as ManeuverKind
from world.mechanics.factories import (
    DeathDeferredPropertyFactory,
    FatigueCollapseImmunePropertyFactory,
    ModifierCategoryFactory,
    ModifierTargetFactory,
    PowerMultiplierTargetFactory,
)
from world.roster.factories import RosterEntryFactory
from world.roster.models import RosterEntry
from world.societies.constants import RenownMagnitude, RenownReach, RenownRisk
from world.traits.factories import TraitFactory

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet

# Centralized repeated literals (avoids the duplicated-literal SonarCloud
# smell, python:S1192).
# Factory-path string for the CapabilityType sub-factory.
_CAPABILITY_TYPE_FACTORY = "world.conditions.factories.CapabilityTypeFactory"
# Flow-step parameter sentinel that binds the step's payload to the event payload.
_PAYLOAD_PARAM = "@payload"
# Progression unlock URL path for path-crossing seed rows.
_MAGIC_PROGRESSION_PATH = "/magic/progression"
# SubFactory import paths, extracted to satisfy S1192.
_DISTINCTION_FACTORY = "world.distinctions.factories.DistinctionFactory"
_CONDITION_CATEGORY_FACTORY = "world.conditions.factories.ConditionCategoryFactory"
_CHARACTER_SHEET_FACTORY = "world.character_sheets.factories.CharacterSheetFactory"
_CONDITION_TEMPLATE_FACTORY = "world.conditions.factories.ConditionTemplateFactory"
# Lazy model references (Django app_label.ModelName) used as factory Meta.model
# strings, extracted to satisfy S1192.
_RITUAL_MODEL = "arxii.Ritual"
_CONDITION_TEMPLATE_MODEL = "arxii.ConditionTemplate"

logger = logging.getLogger(__name__)


class EffectTypeFactory(factory.django.DjangoModelFactory):
    """Factory for EffectType with power scaling."""

    class Meta:
        model = EffectType
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Effect Type {n}")
    description = factory.LazyAttribute(lambda o: f"Description for {o.name}.")
    base_power = 10
    base_anima_cost = 2
    has_power_scaling = True


class BinaryEffectTypeFactory(EffectTypeFactory):
    """Factory for EffectType without power scaling (binary effects)."""

    name = factory.Sequence(lambda n: f"Binary Effect {n}")
    base_power = None
    has_power_scaling = False


class TechniqueStyleFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueStyle."""

    class Meta:
        model = TechniqueStyle
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Technique Style {n}")
    description = factory.LazyAttribute(lambda o: f"Description for {o.name}.")
    cast_concealment = 0


class StyleCapabilityRequirementFactory(factory.django.DjangoModelFactory):
    """Factory for StyleCapabilityRequirement (#2700)."""

    class Meta:
        model = StyleCapabilityRequirement
        django_get_or_create = ("style", "capability")

    style = factory.SubFactory(TechniqueStyleFactory)
    capability = factory.SubFactory(_CAPABILITY_TYPE_FACTORY)
    minimum_value = 1


class RestrictionFactory(factory.django.DjangoModelFactory):
    """Factory for Restriction with optional allowed effect types."""

    class Meta:
        model = Restriction
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Restriction {n}")
    description = factory.LazyAttribute(lambda o: f"Description for {o.name}.")
    power_bonus = 10

    @factory.post_generation
    def allowed_effect_types(self, create: bool, extracted: Any, **kwargs):
        """Add allowed effect types to the restriction."""
        if not create:
            return
        if extracted:
            for effect_type in extracted:
                self.allowed_effect_types.add(effect_type)


class PriceFactory(RestrictionFactory):
    """A PRICE restriction a caster can take for their own hold (#4099)."""

    kind = RestrictionKind.PRICE
    name = factory.Sequence(lambda n: f"Price {n}")
    power_bonus = 4
    creation_point_cost = 1
    cast_narration = factory.LazyAttribute(lambda o: f"narration for {o.name}")


class AffinityFactory(factory.django.DjangoModelFactory):
    """Factory for Affinity model."""

    class Meta:
        model = Affinity
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Affinity{n}")
    description = factory.LazyAttribute(lambda o: f"The {o.name} affinity.")


def ensure_canonical_affinities() -> tuple[Affinity, Affinity, Affinity]:
    """Create the Celestial, Primal and Abyssal rows if absent and drop the getter cache.

    For tests that reach code using ``Affinity.objects.get_*_affinity()`` (a CG finalize's
    starting aura, the fall and redemption rites). Returns (celestial, primal, abyssal).
    """
    from world.magic.constants import (
        AFFINITY_ABYSSAL,
        AFFINITY_CELESTIAL,
        AFFINITY_PRIMAL,
    )

    rows = (
        AffinityFactory(name=AFFINITY_CELESTIAL),
        AffinityFactory(name=AFFINITY_PRIMAL),
        AffinityFactory(name=AFFINITY_ABYSSAL),
    )
    for row, coefficient in zip(rows, _CANONICAL_CORRUPTION_COEFFICIENTS, strict=True):
        if row.corruption_coefficient != coefficient:
            row.corruption_coefficient = coefficient
            row.save(update_fields=["corruption_coefficient"])
    Affinity.objects.clear_cache()
    return rows


#: Corruption tenths per cast tick for (Celestial, Primal, Abyssal), as production authors them.
_CANONICAL_CORRUPTION_COEFFICIENTS = (0, 0, 10)


def ensure_conversion_pairs() -> tuple[Affinity, Affinity, Affinity]:
    """Author the six Fall / Redemption conversion pairs between the canonical affinities.

    Creates the canonical rows if absent, then upserts each cross pair's
    ``AffinityInteraction`` with the production ``conversion_multiplier`` and
    ``conversion_type``. Returns (celestial, primal, abyssal).
    """
    celestial, primal, abyssal = ensure_canonical_affinities()
    for source, target, conversion_type, multiplier in (
        (celestial, primal, ConversionType.FALL, "1.20"),
        (celestial, abyssal, ConversionType.FALL, "1.50"),
        (primal, abyssal, ConversionType.FALL, "1.20"),
        (abyssal, primal, ConversionType.REDEMPTION, "0.70"),
        (primal, celestial, ConversionType.REDEMPTION, "0.70"),
        (abyssal, celestial, ConversionType.REDEMPTION, "0.50"),
    ):
        pair, _ = AffinityInteraction.objects.get_or_create(
            source_affinity=source,
            environment_affinity=target,
            defaults={
                "valence": ResonanceValence.OPPOSED,
                "kind": AffinityInteractionKind.REJECT,
                "aggressor": AffinityInteractionAggressor.ENVIRONMENT,
            },
        )
        pair.conversion_multiplier = Decimal(multiplier)
        pair.conversion_type = conversion_type
        pair.save(update_fields=["conversion_multiplier", "conversion_type"])
    AffinityInteraction.objects.clear_cache()
    return celestial, primal, abyssal


class AffinityInteractionFactory(factory.django.DjangoModelFactory):
    """Factory for AffinityInteraction directed-pair rows."""

    class Meta:
        model = AffinityInteraction

    source_affinity = factory.SubFactory(AffinityFactory)
    environment_affinity = factory.SubFactory(AffinityFactory)
    valence = ResonanceValence.ALIGNED
    kind = AffinityInteractionKind.AMPLIFY
    aggressor = AffinityInteractionAggressor.ENVIRONMENT
    place_condition = None
    fortified_condition = None
    harm_condition = None


class ResonanceFactory(factory.django.DjangoModelFactory):
    """Factory for Resonance model."""

    class Meta:
        model = Resonance
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Resonance{n}")
    description = factory.LazyAttribute(lambda o: f"The {o.name} resonance.")
    affinity = factory.SubFactory(AffinityFactory)
    opposite = None

    @factory.post_generation
    def properties(self, create: bool, extracted: list | None, **kwargs: object) -> None:
        if not create or not extracted:
            return
        self.properties.add(*extracted)


def primal_resonance(**kwargs: object) -> Resonance:
    """A Resonance on the canonical Primal affinity (test data only, #5231).

    Character creation takes one Primal feeling, so a creation test that needs a valid
    ``gift_resonance_weights`` pick builds its resonance here. ``ResonanceFactory`` gets
    or creates by name and drops ``affinity`` when the name already exists, so a name held
    under another affinity raises here instead of coming back as a non-Primal row.
    """
    from world.magic.constants import AFFINITY_PRIMAL

    primal = AffinityFactory(name=AFFINITY_PRIMAL)
    resonance = ResonanceFactory(affinity=primal, **kwargs)
    if resonance.affinity_id != primal.pk:
        msg = (
            f"Resonance {resonance.name!r} already exists under another affinity, "
            "so it is not a Primal resonance."
        )
        raise ValueError(msg)
    return resonance


class ResonanceTierFactory(factory.django.DjangoModelFactory):
    """Factory for ResonanceTier."""

    class Meta:
        model = "arxii.ResonanceTier"
        # Dedup on `name`, not `tier_level`: get_or_create on tier_level would
        # silently return the existing row for a duplicate-tier_level factory
        # call instead of hitting the DB unique constraint (the
        # django_get_or_create gotcha — see django_notes.md), which breaks
        # test_tier_level_unique. Matches ResonanceFactory's own dedup key.
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Tier {n}")
    tier_level = factory.Sequence(lambda n: n + 1)
    description = ""


class DistinctionResonanceGrantFactory(factory.django.DjangoModelFactory):
    """Factory for DistinctionResonanceGrant (#1834 currency-knob sidecar)."""

    class Meta:
        model = "arxii.DistinctionResonanceGrant"

    distinction = factory.SubFactory(_DISTINCTION_FACTORY)
    resonance = factory.SubFactory(ResonanceFactory)
    flat_amount_per_rank = 0
    earn_rate_bonus_per_rank = Decimal(0)


class DistinctionResonanceRankThresholdFactory(factory.django.DjangoModelFactory):
    """Factory for DistinctionResonanceRankThreshold (#2037 reverse sidecar)."""

    class Meta:
        model = "arxii.DistinctionResonanceRankThreshold"

    distinction = factory.SubFactory(_DISTINCTION_FACTORY)
    resonance = factory.SubFactory(ResonanceFactory)
    rank = 2
    lifetime_earned_threshold = 10


def _settle_where_standing(aura: CharacterAura) -> None:
    """Make each share of ``aura`` who the character is: settled equals its percent."""
    for share in aura.cached_shares:
        share.settled_percent = share.percent
        share.save()


def set_aura_split(aura: CharacterAura, *, celestial: str, primal: str, abyssal: str) -> None:
    """Set an aura's shares to a Celestial / Primal / Abyssal split (zero writes no row).

    The split is also who the character is: each share is settled where it stands.
    """
    from world.magic.services.aura import set_aura_shares
    from world.magic.types import AffinityShare

    rows = ensure_canonical_affinities()
    # A row with a settled share survives set_aura_shares, so unsettle before rewriting.
    for share in aura.cached_shares:
        share.settled_percent = Decimal(0)
        share.save()
    set_aura_shares(
        aura,
        [
            AffinityShare(affinity=row, percent=Decimal(percent))
            for row, percent in zip(rows, (celestial, primal, abyssal), strict=True)
            if Decimal(percent) > 0
        ],
    )
    _settle_where_standing(aura)


class CharacterAuraFactory(factory.django.DjangoModelFactory):
    """An aura with share rows.

    ``celestial`` / ``primal`` / ``abyssal`` are convenience percentages for the three
    canonical affinities (rows named Celestial / Primal / Abyssal, created if absent);
    a zero percent writes no row. Each share is settled where it stands, so the aura
    reads as who the character is (``settled_percent`` equals ``percent``). The three old
    columns of the same names still exist on the model until Task 7 drops them; the
    factory never writes them.
    """

    class Meta:
        model = CharacterAura

    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    celestial = Decimal("10.00")
    primal = Decimal("70.00")
    abyssal = Decimal("20.00")

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        from world.magic.constants import (
            AFFINITY_ABYSSAL,
            AFFINITY_CELESTIAL,
            AFFINITY_PRIMAL,
        )
        from world.magic.services.aura import set_aura_shares
        from world.magic.types import AffinityShare

        percents = {
            AFFINITY_CELESTIAL: Decimal(kwargs.pop("celestial")),
            AFFINITY_PRIMAL: Decimal(kwargs.pop("primal")),
            AFFINITY_ABYSSAL: Decimal(kwargs.pop("abyssal")),
        }
        aura = super()._create(model_class, *args, **kwargs)
        shares = [
            AffinityShare(affinity=AffinityFactory(name=name), percent=percent)
            for name, percent in percents.items()
            if percent > 0
        ]
        Affinity.objects.clear_cache()
        if shares:
            set_aura_shares(aura, shares)
            # The aura a test builds is who the character is: settled where it stands.
            _settle_where_standing(aura)
        return aura


class CharacterResonanceFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = CharacterResonance
        django_get_or_create = ("character_sheet", "resonance")

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    resonance = factory.SubFactory(ResonanceFactory)
    balance = 0
    lifetime_earned = 0
    flavor_text = ""

    class Params:
        with_balance = factory.Trait(balance=10, lifetime_earned=10)
        claimed_only = factory.Trait(balance=0, lifetime_earned=0)


# =============================================================================
# Phase 2: Gifts & Techniques Factories
# =============================================================================


class GiftFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Gift
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Gift {n}")
    description = factory.LazyAttribute(lambda o: f"The {o.name} gift.")
    kind = GiftKind.MAJOR


class TechniqueFactory(factory.django.DjangoModelFactory):
    """Factory for Technique - NOT using django_get_or_create (player-created content)."""

    class Meta:
        model = Technique

    name = factory.Sequence(lambda n: f"Technique {n}")
    gift = factory.SubFactory(GiftFactory)
    effect_type = factory.SubFactory(EffectTypeFactory)
    level = 1
    intensity = 1
    control = 1
    action_category = ActionCategory.PHYSICAL
    anima_cost = 2
    description = factory.LazyAttribute(lambda o: f"The {o.name} technique.")

    @factory.post_generation
    def restrictions(self, create: bool, extracted: Any, **kwargs):
        """Add restrictions to the technique."""
        if not create:
            return
        if extracted:
            for restriction in extracted:
                self.restrictions.add(restriction)

    @factory.post_generation
    def damage_profile(self, create: bool, extracted: Any, **kwargs):
        """Auto-seed a damage profile from EffectType.base_power when present.

        Omitted or ``damage_profile=True`` seeds it; ``False`` skips; any other
        value skips because the caller has attached their own profile.

        ``True`` used to skip as well (#3682), which meant six call sites reading
        ``TechniqueFactory(damage_profile=True)  # hostile`` got no damage profile
        at all. They stayed green only because ``is_technique_hostile`` was
        reading ``EffectType.base_power``; removing that shortcut (ADR-0281)
        exposed them. ``True`` now means what every one of them meant by it.
        """
        if not create:
            return
        if extracted is False:
            return
        if extracted is not None and extracted is not True:
            return
        if self.effect_type.base_power:
            TechniqueDamageProfileFactory(technique=self)


class UltimateTechniqueFactory(TechniqueFactory):
    """A Technique flagged as an ultimate (#4098)."""

    is_ultimate = True
    level = 6


class GiftUnlockFactory(factory.django.DjangoModelFactory):
    """Factory for GiftUnlock — authored XP-purchasable Minor Gift catalog (#1587, #2116).

    Defaults ``gift`` to a MINOR-kind Gift (GiftUnlock.clean() requires it).
    """

    class Meta:
        model = GiftUnlock

    gift = factory.SubFactory(GiftFactory, kind=GiftKind.MINOR)
    xp_cost = 10


class CharacterGiftUnlockFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterGiftUnlock — per-character XP-purchase receipt (#2116)."""

    class Meta:
        model = CharacterGiftUnlock

    character = factory.SubFactory(CharacterSheetFactory)
    unlock = factory.SubFactory(GiftUnlockFactory)
    xp_spent = 10
    teacher = None


class TechniqueTeachingOfferFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueTeachingOffer — teacher-side technique offer (#1587, #2116)."""

    class Meta:
        model = TechniqueTeachingOffer

    teacher = factory.SubFactory("world.roster.factories.RosterTenureFactory")
    technique = factory.SubFactory(TechniqueFactory)
    pitch = factory.Faker("paragraph")
    learn_ap_cost = 5
    gold_cost = 0
    banked_ap = 5


class TechniqueCapabilityGrantFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueCapabilityGrant."""

    class Meta:
        model = TechniqueCapabilityGrant

    technique = factory.SubFactory(TechniqueFactory)
    capability = factory.SubFactory(_CAPABILITY_TYPE_FACTORY)
    base_value = 5
    intensity_multiplier = Decimal("1.0")


class TechniqueCapabilityRequirementFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueCapabilityRequirement."""

    class Meta:
        model = TechniqueCapabilityRequirement

    technique = factory.SubFactory(TechniqueFactory)
    capability = factory.SubFactory(_CAPABILITY_TYPE_FACTORY)
    minimum_value = 1


class TechniqueFunctionTagFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueFunctionTag — fine-grained function labels (#2443)."""

    class Meta:
        model = TechniqueFunctionTag

    technique = factory.SubFactory(TechniqueFactory)
    function = TechniqueFunction.DAMAGE_BUFF_SELF


class TechniqueAppliedConditionFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueAppliedCondition — technique-to-condition through model."""

    class Meta:
        model = TechniqueAppliedCondition

    technique = factory.SubFactory(TechniqueFactory)
    condition = factory.SubFactory(_CONDITION_TEMPLATE_FACTORY)
    target_kind = "enemy"
    minimum_success_level = 1
    base_severity = 1
    severity_intensity_multiplier = Decimal(0)
    severity_per_extra_sl = 0
    base_duration_rounds = None
    duration_intensity_multiplier = Decimal(0)
    duration_per_extra_sl = 0
    stack_count = 1


class TechniqueRemovedConditionFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueRemovedCondition — dispel/cleanse payload row (#1585)."""

    class Meta:
        model = TechniqueRemovedCondition

    technique = factory.SubFactory(TechniqueFactory)
    condition = factory.SubFactory(_CONDITION_TEMPLATE_FACTORY)
    target_kind = "enemy"
    minimum_success_level = 1
    remove_all_stacks = True
    # Inert apply-only knobs held at defaults (enforced by clean()).
    base_severity = 1
    severity_intensity_multiplier = Decimal(0)
    severity_per_extra_sl = 0
    base_duration_rounds = None
    duration_intensity_multiplier = Decimal(0)
    duration_per_extra_sl = 0
    stack_count = 1


class TechniqueDamageProfileFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueDamageProfile — per-component damage scaling row."""

    class Meta:
        model = TechniqueDamageProfile

    technique = factory.SubFactory("world.magic.factories.TechniqueFactory", damage_profile=False)
    damage_type = None
    minimum_success_level = 1
    damage_size = ModifierSize.LARGE
    uses_equipped_weapon = False


class TechniqueMoraleEffectFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueMoraleEffect: the morale a technique removes (#4619)."""

    class Meta:
        model = TechniqueMoraleEffect

    technique = factory.SubFactory("world.magic.factories.TechniqueFactory")
    base_morale = 10


class TechniqueDraftFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueDraft: one in-progress draft per character sheet."""

    class Meta:
        model = TechniqueDraft

    character = factory.SubFactory(CharacterSheetFactory)


class TechniqueDraftMoraleEffectFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueDraftMoraleEffect (#4619)."""

    class Meta:
        model = TechniqueDraftMoraleEffect

    draft = factory.SubFactory(TechniqueDraftFactory)
    base_morale = 10


class TechniqueVariantFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueVariant rows (gift-technique specialization, #1578)."""

    class Meta:
        model = "arxii.TechniqueVariant"

    parent_technique = factory.SubFactory(TechniqueFactory, damage_profile=False)
    resonance = factory.SubFactory(ResonanceFactory)
    unlock_thread_level = 30
    name_override = ""
    intensity_delta = 0
    control_delta = 0
    discovery_achievement = None
    codex_entry = None


# --- Thread perks (#4458) ---


class ThreadPerkFactory(factory.django.DjangoModelFactory):
    """A thread perk that fits every thread kind: a placeholder name, level 10, worth 4.

    The name is a sequence, so each call makes a new row (no ``django_get_or_create``).
    """

    class Meta:
        model = "arxii.ThreadPerk"

    name = factory.Sequence(lambda n: f"perk-{n}")
    description = ""
    min_thread_level = 10
    value = 4


class ThreadPerkLimitFactory(factory.django.DjangoModelFactory):
    """A TARGET limit met half the time, which halves the perk's cost."""

    class Meta:
        model = "arxii.ThreadPerkLimit"

    perk = factory.SubFactory(ThreadPerkFactory)
    kind = FocusPickLimitKind.TARGET
    frequency_tenths = 5
    reduction = 0
    description = ""


class ThreadPerkHoldingFactory(factory.django.DjangoModelFactory):
    """A held perk on a thread. Pass ``refunded_at`` for a refunded one."""

    class Meta:
        model = "arxii.ThreadPerkHolding"

    thread = factory.SubFactory("world.magic.factories.ThreadFactory")
    perk = factory.SubFactory(ThreadPerkFactory)
    custom_name = ""
    custom_description = ""
    points_spent = 0
    refunded_at = None


class ThreadPerkDamageProfileFactory(factory.django.DjangoModelFactory):
    """An untyped damage profile on a perk's cast payload."""

    class Meta:
        model = "arxii.ThreadPerkDamageProfile"

    perk = factory.SubFactory(ThreadPerkFactory)
    damage_type = None
    minimum_success_level = 1
    damage_size = ModifierSize.LARGE


class ThreadPerkAppliedConditionFactory(factory.django.DjangoModelFactory):
    """A condition a perk applies to an enemy on a cast."""

    class Meta:
        model = "arxii.ThreadPerkAppliedCondition"

    perk = factory.SubFactory(ThreadPerkFactory)
    condition = factory.SubFactory(_CONDITION_TEMPLATE_FACTORY)
    target_kind = "enemy"
    minimum_success_level = 1
    base_severity = 1
    stack_count = 1


# --- Substances and Primum (#5125) ---


class SubstanceFactory(factory.django.DjangoModelFactory):
    """A substance with no room condition: a caster is only stronger where Primum is held."""

    class Meta:
        model = "arxii.Substance"
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Substance {n}")
    stat_key = ""
    direction = ""
    property = None


class SubstanceRelationFactory(factory.django.DjangoModelFactory):
    """A relation between two substances; ``save`` puts the pair in id order."""

    class Meta:
        model = "arxii.SubstanceRelation"

    substance_a = factory.SubFactory(SubstanceFactory)
    substance_b = factory.SubFactory(SubstanceFactory)
    kind = SubstanceRelationKind.RELATED


class PrimumStepFactory(factory.django.DjangoModelFactory):
    """One Primum step, keyed on its rank. Defaults rise with rank so the order holds."""

    class Meta:
        model = "arxii.PrimumStep"

    rank = factory.Sequence(lambda n: n + 1)
    name = factory.LazyAttribute(lambda o: f"Step {o.rank}")
    starts_at = factory.LazyAttribute(lambda o: o.rank * 10)
    points = factory.LazyAttribute(lambda o: o.rank * 2)
    item_quality = None

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """Update-or-create on rank so passed fields land on a row that already exists."""
        rank = kwargs.pop("rank")
        instance, _ = model_class.objects.update_or_create(rank=rank, defaults=kwargs)
        return instance


class SubstancePowerStepFactory(factory.django.DjangoModelFactory):
    """One point of the Primum power curve, keyed on the points it is reached at."""

    class Meta:
        model = "arxii.SubstancePowerStep"

    points_reached = factory.Sequence(lambda n: (n + 1) * 2)
    power = factory.LazyAttribute(lambda o: o.points_reached)

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """Update-or-create on points_reached so passed fields land on an existing row."""
        points_reached = kwargs.pop("points_reached")
        instance, _ = model_class.objects.update_or_create(
            points_reached=points_reached, defaults=kwargs
        )
        return instance


class HarvestOutcomeFactory(factory.django.DjangoModelFactory):
    """What one rolled outcome of a harvest yields."""

    class Meta:
        model = "arxii.HarvestOutcome"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    amount_taken = 5
    quantity = 1
    quality_tier = factory.SubFactory("world.items.factories.QualityTierFactory")


class PlacePrimumFactory(factory.django.DjangoModelFactory):
    """A lair's Primum of one substance: full, never refilling, stamped now."""

    class Meta:
        model = "arxii.PlacePrimum"

    room_profile = factory.SubFactory("evennia_extensions.factories.RoomProfileFactory")
    substance = factory.SubFactory(SubstanceFactory)
    capacity = 10
    stored_amount = 10
    refill_per_day = 0
    is_finite = False


class CreaturePrimumFactory(factory.django.DjangoModelFactory):
    """The Primum a kind of creature carries of one substance."""

    class Meta:
        model = "arxii.CreaturePrimum"

    creature_template = factory.SubFactory("world.combat.factories.CreatureTemplateFactory")
    substance = factory.SubFactory(SubstanceFactory)
    amount = 10


class PrimumConjuringFactory(factory.django.DjangoModelFactory):
    """A conjuring owned by a caster. Pass ``caster=None, scene=<Scene>`` for a scene's."""

    class Meta:
        model = "arxii.PrimumConjuring"

    room_profile = factory.SubFactory("evennia_extensions.factories.RoomProfileFactory")
    substance = factory.SubFactory(SubstanceFactory)
    amount_added = 10
    caster = factory.SubFactory(CharacterSheetFactory)
    scene = None


class PrimumSightingFactory(factory.django.DjangoModelFactory):
    """A character having perceived a substance's Primum in a place."""

    class Meta:
        model = "arxii.PrimumSighting"

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    room_profile = factory.SubFactory("evennia_extensions.factories.RoomProfileFactory")
    substance = factory.SubFactory(SubstanceFactory)


class ResonanceChargeStepFactory(factory.django.DjangoModelFactory):
    """One resonance charge step, keyed on its rank. Defaults rise with rank so the order holds."""

    class Meta:
        model = "arxii.ResonanceChargeStep"

    rank = factory.Sequence(lambda n: n + 1)
    name = factory.LazyAttribute(lambda o: f"Charge {o.rank}")
    starts_at = factory.LazyAttribute(lambda o: o.rank * 10)
    resist_difficulty_level = None
    kindled_strength = None
    added_share = 0
    failure_harm = None
    botch_harm = None

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """Update-or-create on rank so passed fields land on a row that already exists."""
        rank = kwargs.pop("rank")
        instance, _ = model_class.objects.update_or_create(rank=rank, defaults=kwargs)
        return instance


class ResonanceSightingFactory(factory.django.DjangoModelFactory):
    """A character having perceived a resonance's charge in a place (a resonance sighting)."""

    class Meta:
        model = "arxii.PrimumSighting"

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    room_profile = factory.SubFactory("evennia_extensions.factories.RoomProfileFactory")
    resonance = factory.SubFactory("world.magic.factories.ResonanceFactory")
    substance = None


class SceneConditionStageFactory(factory.django.DjangoModelFactory):
    """The stage a scene remembers for one character against one condition."""

    class Meta:
        model = "arxii.SceneConditionStage"

    scene = factory.SubFactory("world.scenes.factories.SceneFactory")
    character_sheet = factory.SubFactory(CharacterSheetFactory)
    condition = factory.SubFactory("world.conditions.factories.ConditionTemplateFactory")
    stage = PlaceStage.FIRST


def seed_resonance_charge_tuning() -> None:
    """Get-or-create the starter resonance charge steps (#3771).

    Rows that already exist keep their staff-edited values. Written from the constants'
    explicit values, never through a factory.
    """
    for rank, name, starts_at in STARTER_RESONANCE_CHARGE_STEPS:
        ResonanceChargeStep.objects.get_or_create(
            rank=rank, defaults={"name": name, "starts_at": starts_at}
        )


def seed_primum_tuning() -> None:
    """Get-or-create the starter Primum steps and power curve rows (#5125).

    Rows that already exist keep their staff-edited values. Written from the constants'
    explicit values, never through a factory.
    """
    for rank, name, starts_at, points in STARTER_PRIMUM_STEPS:
        PrimumStep.objects.get_or_create(
            rank=rank, defaults={"name": name, "starts_at": starts_at, "points": points}
        )
    for points_reached, power in STARTER_POWER_CURVE:
        SubstancePowerStep.objects.get_or_create(
            points_reached=points_reached, defaults={"power": power}
        )


# ---------------------------------------------------------------------------
# Passive action archetypes (#874)
#
# A passive IS a Technique declared in a CombatRoundAction's ``*_passive`` slot.
# ``_apply_passive_technique`` applies its authored ``TechniqueAppliedCondition``
# rows with NO roll (fixed scaling at ``intensity`` / each row's min SL) and grants
# ``combo_opening_probing`` to active opponents. These four factories author one of
# each archetype as integration-test content that doubles as future seed data
# (factories-as-seed-data): defend / buff / debuff / combo-opener. They REUSE the
# existing technique + condition factories rather than minting new model surface.
# ---------------------------------------------------------------------------


class DefendPassiveTechniqueFactory(TechniqueFactory):
    """A SELF defensive passive: raises the PC's incoming-damage resistance.

    Built around the REAL damage-mitigation wiring — ``ConditionResistanceModifier``
    rows on the applied ``ConditionTemplate``, which ``apply_damage_to_participant``
    reads via ``character.conditions.resistance_modifier(damage_type)`` to subtract
    from incoming damage. So declaring this passive measurably lowers an NPC attack's
    damage the same round (passives resolve before the focused/NPC actions).

    The resistance is all-types by default (``damage_type=None``). Tunables are
    passed through the ``defend_condition`` post-generation hook:
    ``DefendPassiveTechniqueFactory(defend_condition__resist_amount=30,
    defend_condition__damage_type=<DamageType>)``. Pass ``defend_condition=<template>``
    to attach the resistance to a pre-built ConditionTemplate.
    """

    action_category = ActionCategory.PHYSICAL
    intensity = 4
    combo_opening_probing = None

    @factory.post_generation
    def defend_condition(self, create: bool, extracted: Any, **kwargs):
        if not create:
            return
        from world.conditions.factories import (
            ConditionResistanceModifierFactory,
        )

        resist_amount = kwargs.get("resist_amount", 25)
        damage_type = kwargs.get("damage_type")
        # ConditionTemplateFactory auto-sequences a unique ``name`` when omitted.
        condition = extracted or ConditionTemplateFactory()
        # The damage-mitigation row the combat resolver actually honors.
        ConditionResistanceModifierFactory(
            condition=condition,
            stage=None,
            damage_type=damage_type,
            modifier_value=resist_amount,
        )
        TechniqueAppliedConditionFactory(
            technique=self,
            condition=condition,
            target_kind="self",
            base_severity=1,
            minimum_success_level=1,
        )


class BuffPassiveTechniqueFactory(TechniqueFactory):
    """A SELF/ALLY offensive passive: raises an offensive/trait modifier term.

    Applies a ``ConditionTemplate`` carrying a ``ConditionModifierEffect`` that adds
    to a ModifierTarget term (e.g. an offensive trait), so the buffed actor's later
    rolls run hotter. Tunables via the ``buff_condition`` hook:
    ``BuffPassiveTechniqueFactory(buff_condition__value=15,
    buff_condition__target_kind="ally")``.
    """

    action_category = ActionCategory.PHYSICAL
    intensity = 4
    combo_opening_probing = None

    @factory.post_generation
    def buff_condition(self, create: bool, extracted: Any, **kwargs):
        if not create:
            return
        from world.conditions.factories import (
            ConditionModifierEffectFactory,
        )

        value = kwargs.get("value", 10)
        target_kind = kwargs.get("target_kind", "self")
        condition = extracted or ConditionTemplateFactory()
        ConditionModifierEffectFactory(
            condition=condition,
            stage=None,
            value=value,
        )
        TechniqueAppliedConditionFactory(
            technique=self,
            condition=condition,
            target_kind=target_kind,
            base_severity=1,
            minimum_success_level=1,
        )


class DebuffPassiveTechniqueFactory(TechniqueFactory):
    """An ENEMY debuff passive: lowers an opponent's modifier term.

    Applies a ``ConditionTemplate`` carrying a NEGATIVE ``ConditionModifierEffect`` to
    every active enemy, dragging down the targeted term (offense/defense). Tune the
    magnitude via ``DebuffPassiveTechniqueFactory(debuff_condition__value=-15)``.
    """

    action_category = ActionCategory.PHYSICAL
    intensity = 4
    combo_opening_probing = None

    @factory.post_generation
    def debuff_condition(self, create: bool, extracted: Any, **kwargs):
        if not create:
            return
        from world.conditions.factories import (
            ConditionModifierEffectFactory,
        )

        value = kwargs.get("value", -10)
        condition = extracted or ConditionTemplateFactory()
        ConditionModifierEffectFactory(
            condition=condition,
            stage=None,
            value=value,
        )
        TechniqueAppliedConditionFactory(
            technique=self,
            condition=condition,
            target_kind="enemy",
            base_severity=1,
            minimum_success_level=1,
        )


class ComboOpeningPassiveTechniqueFactory(TechniqueFactory):
    """A combo-opening passive: feeds per-opponent probing (combo unlock fuel).

    Carries ``combo_opening_probing`` so ``_apply_passive_technique`` raises every
    active opponent's probing counter (which satisfies ``ComboDefinition`` probing
    gates). Optionally attaches a small ENEMY debuff via
    ``ComboOpeningPassiveTechniqueFactory(opener_debuff=True)``.
    """

    action_category = ActionCategory.PHYSICAL
    intensity = 4
    combo_opening_probing = 3

    @factory.post_generation
    def opener_debuff(self, create: bool, extracted: Any, **kwargs):
        if not create or not extracted:
            return
        from world.conditions.factories import (
            ConditionModifierEffectFactory,
        )

        condition = ConditionTemplateFactory()
        ConditionModifierEffectFactory(condition=condition, stage=None, value=-5)
        TechniqueAppliedConditionFactory(
            technique=self,
            condition=condition,
            target_kind="enemy",
            base_severity=1,
            minimum_success_level=1,
        )


class BraceTechniqueFactory(TechniqueFactory):
    """A SELF secondary-action resistance buff: the brace/steel counterplay pattern (#1580).

    Authors a technique that a player can declare in the passive (secondary-action) slot
    to apply a scene-length resistance buff — the active counterplay layered on top of
    the species GIFT-thread's passive RESISTANCE pull-effect.

    Built around the REAL damage-mitigation path: a ``ConditionResistanceModifier`` row
    (positive ``modifier_value``) on the applied ``ConditionTemplate``, which
    ``apply_damage_to_participant`` reads via
    ``character.conditions.resistance_modifier(damage_type)``. The condition uses
    ``UNTIL_END_OF_COMBAT`` (the closest available scene-length duration; a dedicated
    ``SCENE`` tier is tracked as a deferred follow-up).

    ``combo_opening_probing=None`` marks this technique secondary-action eligible
    (it grants no probing when used in the passive slot, so it does not open combos).

    Tunables are passed via the ``brace_condition`` post-generation hook:
    - ``resist_amount=<int>``  — positive modifier_value for the resistance buff
      (default: 25)
    - ``damage_type=<DamageType>`` — specific damage type scoped resistance, or
      ``None`` for all-types (default: None)

    Usage::

        BraceTechniqueFactory(gift=species_minor_gift, name="Fireborn Brace")
        BraceTechniqueFactory(
            gift=gift,
            name="Scaled Brace",
            brace_condition__resist_amount=40,
            brace_condition__damage_type=fire_damage_type,
        )

    Pass ``brace_condition=<template>`` to attach the resistance to a pre-built
    ``ConditionTemplate`` rather than creating a fresh one.
    """

    combo_opening_probing = None  # secondary-action eligible: no combo probing

    @factory.post_generation
    def brace_condition(self, create: bool, extracted: Any, **kwargs):
        if not create:
            return
        from world.conditions.constants import DurationType
        from world.conditions.factories import (
            ConditionResistanceModifierFactory,
        )

        resist_amount = kwargs.get("resist_amount", 25)
        damage_type = kwargs.get("damage_type")
        # Create a fresh ConditionTemplate with UNTIL_END_OF_COMBAT duration when
        # no pre-built template is supplied. Scene-length (SCENE) does not exist
        # today; UNTIL_END_OF_COMBAT is the correct reuse (deferred follow-up).
        condition = extracted or ConditionTemplateFactory(
            default_duration_type=DurationType.UNTIL_END_OF_COMBAT,
        )
        ConditionResistanceModifierFactory(
            condition=condition,
            stage=None,
            damage_type=damage_type,
            modifier_value=resist_amount,
        )
        TechniqueAppliedConditionFactory(
            technique=self,
            condition=condition,
            target_kind="self",
            base_severity=1,
            minimum_success_level=1,
        )


class IntensityTierFactory(factory.django.DjangoModelFactory):
    """Factory for IntensityTier - configurable power thresholds."""

    class Meta:
        model = IntensityTier

    name = factory.Sequence(lambda n: f"Tier {n}")
    threshold = factory.Sequence(lambda n: (n + 1) * 5)
    control_modifier = 0
    description = ""


class CharacterGiftFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = CharacterGift
        django_get_or_create = ("character", "gift")

    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    gift = factory.SubFactory(GiftFactory)


class PathGiftGrantFactory(factory.django.DjangoModelFactory):
    """Factory for PathGiftGrant — the (path x gift) CG-availability pool row."""

    class Meta:
        model = PathGiftGrant

    path = factory.SubFactory("world.classes.factories.PathFactory")
    gift = factory.SubFactory(GiftFactory)


class TraditionFactory(factory.django.DjangoModelFactory):
    """Factory for Tradition."""

    class Meta:
        model = Tradition
        django_get_or_create = ("name",)

    name = factory.Sequence(lambda n: f"Tradition {n}")
    description = factory.LazyAttribute(lambda o: f"Description of {o.name}.")
    is_active = True
    sort_order = 0


class TraditionGiftGrantFactory(factory.django.DjangoModelFactory):
    """Factory for TraditionGiftGrant - a Gift a Tradition favors (#4659)."""

    class Meta:
        model = TraditionGiftGrant

    tradition = factory.SubFactory(TraditionFactory)
    gift = factory.SubFactory(GiftFactory)


class CharacterTraditionFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterTradition."""

    class Meta:
        model = CharacterTradition
        django_get_or_create = ("character", "tradition")

    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    tradition = factory.SubFactory(TraditionFactory)


class CharacterTechniqueFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = CharacterTechnique
        django_get_or_create = ("character", "technique")

    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    technique = factory.SubFactory(TechniqueFactory)


class KnownUltimateFactory(factory.django.DjangoModelFactory):
    """Factory for KnownUltimate — a discovered ultimate receipt (#4098)."""

    class Meta:
        model = KnownUltimate

    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    technique = factory.SubFactory(UltimateTechniqueFactory)
    readied = False


class TechniqueManifestOptionFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueManifestOption: a being option by default (#4118)."""

    class Meta:
        model = TechniqueManifestOption

    technique = factory.SubFactory(TechniqueFactory)
    being = factory.SubFactory("world.worship.factories.WorshippedBeingFactory")
    archetype = None


class CharacterManifestationFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterManifestation (#4118)."""

    class Meta:
        model = CharacterManifestation

    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    option = factory.SubFactory(TechniqueManifestOptionFactory)
    technique = factory.SelfAttribute("option.technique")
    companion = None


# =============================================================================
# Phase 3: Anima Factories
# =============================================================================


class CharacterAnimaFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = CharacterAnima

    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    current = 10
    maximum = 10


# =============================================================================
# Phase 5: Motif Factories
# =============================================================================


class MotifFactory(factory.django.DjangoModelFactory):
    """Factory for Motif - character-level magical aesthetic."""

    class Meta:
        model = Motif

    character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    description = factory.Faker("paragraph")


class MotifResonanceFactory(factory.django.DjangoModelFactory):
    """Factory for MotifResonance - resonance attached to a motif."""

    class Meta:
        model = MotifResonance

    motif = factory.SubFactory(MotifFactory)
    resonance = factory.SubFactory(ResonanceFactory)
    is_from_gift = False


# =============================================================================
# Phase 6: Facet Factories
# =============================================================================


class FacetFactory(factory.django.DjangoModelFactory):
    """Factory for Facet model."""

    class Meta:
        model = Facet

    name = factory.Sequence(lambda n: f"Facet{n}")
    description = factory.LazyAttribute(lambda o: f"The {o.name} facet.")


class FacetEffectBonusFactory(factory.django.DjangoModelFactory):
    """A facet's bonus to a maneuver effect (#4815); the default target is kind-wide damage."""

    class Meta:
        model = FacetEffectBonus

    facet = factory.SubFactory(FacetFactory)
    target = factory.SubFactory(
        ModifierTargetFactory,
        category=factory.SubFactory(ModifierCategoryFactory, name=MANEUVER_EFFECT_CATEGORY_NAME),
        scope_effect_kind=ManeuverKind.DAMAGE,
    )
    amount_tenths = 1


class MotifResonanceAssociationFactory(factory.django.DjangoModelFactory):
    """Factory for MotifResonanceAssociation - facet linkage."""

    class Meta:
        model = MotifResonanceAssociation

    motif_resonance = factory.SubFactory(MotifResonanceFactory)
    facet = factory.SubFactory(FacetFactory)


class MotifResonanceStyleFactory(factory.django.DjangoModelFactory):
    """Factory for MotifResonanceStyle — per-character style binding (#546)."""

    class Meta:
        model = MotifResonanceStyle

    motif_resonance = factory.SubFactory(MotifResonanceFactory)
    style = factory.SubFactory("world.items.factories.StyleFactory")


class AudereThresholdFactory(factory.django.DjangoModelFactory):
    """Factory for AudereThreshold global configuration."""

    class Meta:
        model = AudereThreshold

    minimum_intensity_tier = factory.SubFactory(IntensityTierFactory)
    minimum_warp_stage = factory.SubFactory("world.conditions.factories.ConditionStageFactory")
    intensity_bonus = 20
    anima_pool_bonus = 30
    warp_multiplier = 2
    # The templates made under the seed names (wire_audere_power_multipliers or a test's
    # own ConditionTemplateFactory) when one ran first; None otherwise (#4739).
    audere_condition = factory.LazyFunction(lambda: _seed_named_template(AUDERE_SEED_TEMPLATE_NAME))
    audere_majora_condition = factory.LazyFunction(
        lambda: _seed_named_template(AUDERE_MAJORA_SEED_TEMPLATE_NAME)
    )


def _seed_named_template(name: str):
    from world.conditions.models import ConditionTemplate

    return ConditionTemplate.objects.filter(name=name).first()


def ensure_audere_designations(audere=None, majora=None) -> AudereThreshold:
    """The AudereThreshold row, made with factory defaults when absent, designating
    ``audere`` / ``majora`` where its fields are unset (#4739). For tests that hold an
    Audere template but never needed the threshold's gates."""
    threshold = AudereThreshold.objects.first()
    if threshold is None:
        # Unset arguments fall back to the factory's seed-named templates.
        threshold = AudereThresholdFactory()
    designate_audere_conditions(audere, majora)
    return threshold


def designate_audere_conditions(audere=None, majora=None) -> None:
    """Point the AudereThreshold's unset Audere / Audere Majora designations (#4739).

    For tests that make the threshold before the condition templates. A designation
    already set is never overwritten. A no-op when no threshold row exists: one made
    afterwards picks the seed-named templates up through AudereThresholdFactory.
    """
    threshold = AudereThreshold.objects.first()
    if threshold is None:
        return
    changed = []
    if audere is not None and threshold.audere_condition_id is None:
        threshold.audere_condition = audere
        changed.append("audere_condition")
    if majora is not None and threshold.audere_majora_condition_id is None:
        threshold.audere_majora_condition = majora
        changed.append("audere_majora_condition")
    if changed:
        threshold.save(update_fields=changed)


class PendingAudereOfferFactory(factory.django.DjangoModelFactory):
    """Factory for a pending Audere offer awaiting player response."""

    class Meta:
        model = PendingAudereOffer

    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    fired_intensity = 20
    soulfray_stage_order = 2


def wire_audere_power_multipliers(*, audere_delta: int = 100, majora_delta: int = 200):
    """Seed the Audere / Audere Majora power-multiplier conditions (#636).

    Idempotent — safe to call as both integration-test setUp and seed defaults
    (per factories-as-seed-data). Ensures the ``power_multiplier`` ModifierTarget
    exists, ensures both ConditionTemplates exist and are designated on an existing
    AudereThreshold (one made afterwards picks them up through AudereThresholdFactory;
    ``ensure_audere_designations`` makes one, #4739), and sets each condition's
    power-multiplier percent-delta. Audere yields ``+audere_delta%`` and Audere
    Majora ``+majora_delta%`` to derived power, applied multiplicatively to
    channeled intensity (so anima/mishap/Soulfray are untouched). Audere Majora's
    delta is the larger spike.

    Returns:
        (audere_condition, majora_condition) ConditionTemplate tuple.
    """
    target = PowerMultiplierTargetFactory()
    audere = ConditionTemplateFactory(name=AUDERE_SEED_TEMPLATE_NAME)
    majora = ConditionTemplateFactory(name=AUDERE_MAJORA_SEED_TEMPLATE_NAME)
    designate_audere_conditions(audere, majora)
    for condition, delta in ((audere, audere_delta), (majora, majora_delta)):
        ConditionModifierEffect.objects.update_or_create(
            condition=condition,
            modifier_target=target,
            defaults={"value": delta},
        )
    # No check botches while the character is in Audere or Audere Majora (#5424, ruling 46).
    from world.mechanics.constants import BOTCH_IMMUNITY_CATEGORY_NAME
    from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
    from world.mechanics.models import ModifierTarget

    no_botch = ModifierTargetFactory(
        category=ModifierCategoryFactory(name=BOTCH_IMMUNITY_CATEGORY_NAME),
        name="Audere: no botch on any check",
        scope_all_checks=True,
    )
    for condition in (audere, majora):
        ConditionModifierEffect.objects.update_or_create(
            condition=condition, modifier_target=no_botch, defaults={"value": 1}
        )
    ModifierTarget.clear_trait_cache()
    fatigue_immune_prop = FatigueCollapseImmunePropertyFactory()
    audere.properties.add(fatigue_immune_prop)
    majora.properties.add(fatigue_immune_prop)
    death_deferred_prop = DeathDeferredPropertyFactory()
    audere.properties.add(death_deferred_prop)
    majora.properties.add(death_deferred_prop)
    return audere, majora


# =============================================================================
# Scope #3: Soulfray Progression Factories
# =============================================================================


class SoulfrayConfigFactory(factory.django.DjangoModelFactory):
    """Factory for SoulfrayConfig global configuration."""

    class Meta:
        model = SoulfrayConfig

    deficit_scale = 5
    resilience_check_type = factory.SubFactory("world.checks.factories.CheckTypeFactory")
    base_check_difficulty_level = 1
    ritual_severity_cost_per_point = 8
    social_safety_bonus = 10
    # The template made under the seed name by SoulfrayTemplateFactory or
    # SoulfrayContentFactory, whichever ran first; None when neither has.
    condition = factory.LazyFunction(lambda: _seed_named_soulfray_template())


def ensure_soulfray_config() -> SoulfrayConfig:
    """The Soulfray config row, made with factory defaults when no test has made one yet.

    Call it after ``SoulfrayTemplateFactory``: a new row takes the template made under the
    seed name as its condition, and an existing row was already pointed at it.
    """
    return SoulfrayConfig.objects.first() or SoulfrayConfigFactory()


def _seed_named_soulfray_template():
    from world.conditions.models import ConditionTemplate

    return ConditionTemplate.objects.filter(name=SOULFRAY_SEED_TEMPLATE_NAME).first()


class MishapPoolTierFactory(factory.django.DjangoModelFactory):
    """Factory for MishapPoolTier deficit-to-pool mapping."""

    class Meta:
        model = MishapPoolTier

    min_deficit = 1
    max_deficit = None
    consequence_pool = factory.SubFactory("actions.factories.ConsequencePoolFactory")


class TechniqueOutcomeModifierFactory(factory.django.DjangoModelFactory):
    """Factory for TechniqueOutcomeModifier."""

    class Meta:
        model = TechniqueOutcomeModifier

    outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    modifier_value = 0


# =============================================================================
# Scope #5: Magical Alteration Factories
# =============================================================================


class MagicalAlterationTemplateFactory(factory.django.DjangoModelFactory):
    """Factory for MagicalAlterationTemplate."""

    class Meta:
        model = MagicalAlterationTemplate

    condition_template = factory.SubFactory(ConditionTemplateFactory)
    tier = AlterationTier.MARKED
    origin_affinity = factory.SubFactory(AffinityFactory)
    origin_resonance = factory.LazyAttribute(
        lambda o: ResonanceFactory(affinity=o.origin_affinity),
    )
    weakness_magnitude = 0
    resonance_bonus_magnitude = 0
    social_reactivity_magnitude = 0
    is_visible_at_rest = False
    is_library_entry = False


class PendingAlterationFactory(factory.django.DjangoModelFactory):
    """Factory for PendingAlteration."""

    class Meta:
        model = PendingAlteration

    character = factory.SubFactory(CharacterSheetFactory)
    status = PendingAlterationStatus.OPEN
    tier = AlterationTier.MARKED
    origin_affinity = factory.SubFactory(AffinityFactory)
    origin_resonance = factory.LazyAttribute(
        lambda o: ResonanceFactory(affinity=o.origin_affinity),
    )


class MagicalAlterationEventFactory(factory.django.DjangoModelFactory):
    """Factory for MagicalAlterationEvent."""

    class Meta:
        model = MagicalAlterationEvent

    character = factory.SubFactory(CharacterSheetFactory)
    alteration_template = factory.SubFactory(MagicalAlterationTemplateFactory)


# =============================================================================
# Resonance Pivot Spec A — Phase 3 Lookup Factories
# =============================================================================


class ThreadPullCostFactory(factory.django.DjangoModelFactory):
    """Factory for ThreadPullCost — per-tier pull cost lookup.

    ``target_kind=None`` creates the universal default row; pass a TargetKind
    value to create a kind-specific override row.
    """

    class Meta:
        model = ThreadPullCost
        django_get_or_create = ("tier", "target_kind")

    tier = 1
    target_kind = None
    resonance_cost = 1
    anima_per_thread = 1
    imbue_cost_multiplier = 1
    label = "soft"


class ThreadXPLockedLevelFactory(factory.django.DjangoModelFactory):
    """Factory for ThreadXPLockedLevel — XP-locked level boundaries."""

    class Meta:
        model = ThreadXPLockedLevel
        django_get_or_create = ("level",)

    level = 20
    xp_cost = 200


class ThreadPullEffectFactory(factory.django.DjangoModelFactory):
    """Factory for ThreadPullEffect — authored pull-effect templates.

    Defaults to a tier-0 FLAT_BONUS for a fresh resonance. Use traits
    (as_intensity_bump, as_vital_bonus, as_capability_grant,
    as_narrative_only) to switch payload shape.
    """

    class Meta:
        model = ThreadPullEffect

    target_kind = TargetKind.TRAIT
    resonance = factory.SubFactory(ResonanceFactory)
    tier = 0
    min_thread_level = 0
    effect_kind = EffectKind.FLAT_BONUS
    flat_bonus_amount = 1

    class Params:
        as_flat_bonus = factory.Trait(
            effect_kind=EffectKind.FLAT_BONUS,
            flat_bonus_amount=2,
        )
        as_intensity_bump = factory.Trait(
            effect_kind=EffectKind.INTENSITY_BUMP,
            intensity_bump_amount=1,
            flat_bonus_amount=None,
        )
        as_vital_bonus = factory.Trait(
            effect_kind=EffectKind.VITAL_BONUS,
            flat_bonus_amount=None,
            vital_bonus_amount=5,
            vital_target=VitalBonusTarget.MAX_HEALTH,
        )
        as_capability_grant = factory.Trait(
            effect_kind=EffectKind.CAPABILITY_GRANT,
            flat_bonus_amount=None,
            capability_grant=factory.SubFactory(
                _CAPABILITY_TYPE_FACTORY,
            ),
        )
        as_narrative_only = factory.Trait(
            effect_kind=EffectKind.NARRATIVE_ONLY,
            flat_bonus_amount=None,
            narrative_snippet="A whisper at the edge of hearing.",
        )


class ImbuingProseTemplateFactory(factory.django.DjangoModelFactory):
    """Factory for ImbuingProseTemplate — authored fallback prose templates."""

    class Meta:
        model = ImbuingProseTemplate

    resonance = factory.SubFactory(ResonanceFactory)
    target_kind = TargetKind.TRAIT
    prose = "default prose"


class RitualFactory(factory.django.DjangoModelFactory):
    """Factory for Ritual.

    Defaults to a SERVICE-kind ritual with a placeholder dotted path so the
    default factory build passes clean(). Override execution_kind / flow /
    service_function_path for other shapes.
    """

    class Meta:
        model = Ritual
        django_get_or_create = ("name",)
        # The post-generation hooks (``known_by`` here, the requirement rows on two
        # subclasses) only create other rows. Without this, factory_boy saves the
        # instance after them, and a get_or_create hit on a cached row writes its stale
        # fields over a staff edit (``test_edit_preserved_on_rerun``, #5280).
        skip_postgeneration_save = True

    name = factory.Sequence(lambda n: f"Ritual {n}")
    description = factory.Faker("paragraph")
    hedge_accessible = False
    glimpse_eligible = False
    narrative_prose = factory.Faker("paragraph")
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.magic.services.placeholder_ritual"
    flow = None

    @factory.post_generation
    def known_by(self, create: bool, extracted: object, **kwargs: object) -> None:
        """``known_by=<CharacterSheet>`` gives that character the ritual's knowledge row.

        A SCENE_ACTION ritual is a character's anima ritual only through this row (#5280):
        the ritual belongs to the character who knows it, not to the account that authored
        it. A sheet with no roster entry is given one.
        """
        if not create or extracted is None:
            return
        teach_ritual(self, extracted)


def teach_ritual(ritual: Ritual, character_sheet: CharacterSheet) -> CharacterRitualKnowledge:
    """Give ``character_sheet`` the knowledge row for ``ritual`` (#5280).

    A SCENE_ACTION ritual is a character's anima ritual only through this row: the ritual
    belongs to the character who knows it, not to the account that authored it. A sheet with
    no roster entry is given one.
    """
    entry = RosterEntry.objects.filter(character_sheet=character_sheet).first()
    if entry is None:
        entry = RosterEntryFactory(character_sheet=character_sheet)
    return CharacterRitualKnowledgeFactory(roster_entry=entry, ritual=ritual)


class ImbuingRitualFactory(RitualFactory):
    """Seed factory for the canonical 'Rite of Imbuing' ritual.

    CEREMONY-kind: PerformRitualAction creates a PendingRitualEffect;
    the ImbueThreadAction finisher consumes it and calls spend_resonance_for_imbuing.
    Uses django_get_or_create so repeated calls in tests return the same row.
    Spec A §4.3 lines 1270-1286.
    """

    class Meta:
        model = Ritual
        django_get_or_create = ("name",)

    name = "Rite of Imbuing"
    execution_kind = RitualExecutionKind.CEREMONY
    service_function_path = ""
    flow = None
    client_hosted = True


class WeavingCeremonyFactory(RitualFactory):
    """Seed factory for the 'Rite of Weaving' ceremony ritual.

    CEREMONY-kind: PerformRitualAction creates a PendingRitualEffect;
    WeaveThreadAction finisher consumes it and calls weave_thread.
    """

    class Meta:
        model = Ritual
        django_get_or_create = ("name",)

    name = "Rite of Weaving"
    execution_kind = RitualExecutionKind.CEREMONY
    service_function_path = ""
    flow = None


class RitualComponentRequirementFactory(factory.django.DjangoModelFactory):
    """Factory for RitualComponentRequirement."""

    class Meta:
        model = RitualComponentRequirement

    ritual = factory.SubFactory(RitualFactory)
    item_template = factory.SubFactory("world.items.factories.ItemTemplateFactory")
    quantity = 1
    min_quality_tier = None


class DriftCorrectionRiteFactory(RitualFactory):
    """Seed factory for the drift correction rite (#4733).

    A client-hosted SERVICE ritual carrying one target-resonance component requirement: the
    item the performer offers up must tie to the resonance they are converting toward.
    """

    class Meta:
        model = Ritual
        django_get_or_create = ("name",)

    name = "Rite of Drift Correction"
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.magic.services.drift_correction.perform_settling_rite"
    flow = None
    client_hosted = True

    @factory.post_generation
    def target_resonance_requirement(self, create, extracted, **kwargs):
        if not create:
            return
        if not self.requirements.filter(matches_target_resonance=True).exists():
            RitualComponentRequirement.objects.create(
                ritual=self, matches_target_resonance=True, quantity=1
            )


class ThreadRetuneRiteFactory(RitualFactory):
    """Test factory for the rite that moves a thread to another resonance (slice 6 of #4672).

    A SERVICE ritual found by its service path, carrying one target-resonance component
    requirement: the offering must tie to the resonance the thread moves to. Staff author the
    real row; the name here is a test stand-in.
    """

    class Meta:
        model = Ritual
        django_get_or_create = ("name",)

    name = "Rite of Retuning"
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.magic.services.thread_resonance.change_thread_resonance"
    flow = None

    @factory.post_generation
    def target_resonance_requirement(self, create, extracted, **kwargs):
        if not create:
            return
        if not self.requirements.filter(matches_target_resonance=True).exists():
            RitualComponentRequirement.objects.create(
                ritual=self, matches_target_resonance=True, quantity=1
            )


class RitualCheckConfigFactory(factory.django.DjangoModelFactory):
    """Factory for RitualCheckConfig.

    Requires a SCENE_ACTION ritual by default. The stat/skill/check_type mirrors the
    CharacterAnimaRitual factory pattern. Other ritual kinds may also use this factory.
    """

    class Meta:
        model = RitualCheckConfig

    ritual = factory.SubFactory(
        RitualFactory,
        execution_kind=RitualExecutionKind.SCENE_ACTION,
        service_function_path="",
        flow=None,
    )
    stat = factory.SubFactory(TraitFactory)
    skill = factory.SubFactory("world.skills.factories.SkillFactory")
    specialization = None
    primal_resonance = None
    outward_resonance = None
    check_type = factory.SubFactory("world.checks.factories.CheckTypeFactory")
    target_difficulty_level = 0


class AnimaRitualPerformanceFactory(factory.django.DjangoModelFactory):
    """Factory for AnimaRitualPerformance records.

    The ritual FK points to Ritual (execution_kind=SCENE_ACTION).
    Use RitualCheckConfigFactory(ritual=...) to build the full pair.
    """

    class Meta:
        model = AnimaRitualPerformance

    ritual = factory.SubFactory(
        RitualFactory,
        execution_kind=RitualExecutionKind.SCENE_ACTION,
        service_function_path="",
        flow=None,
    )
    target_character = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    was_successful = True
    anima_recovered = factory.LazyAttribute(lambda o: 5 if o.was_successful else None)


# =============================================================================
# Resonance Pivot Spec A — Phase 4 Thread Factories
# =============================================================================


class ThreadFactory(factory.django.DjangoModelFactory):
    """Factory for Thread.

    Defaults to TRAIT-kind (the simplest discriminator with no typeclass-registry
    coupling). Override target_kind + the matching target_* FK for other shapes.

    Convenience post-gen params (Phase 10, Spec A §2.4 cap-helper tests):
    - as_trait_thread=True  → keep TRAIT kind; use with _trait_value=<int>
    - _trait_value=<int>    → set CharacterTraitValue.value for (owner, target_trait)
    - as_technique_thread=True → switch to TECHNIQUE kind; use with _technique_level=<int>
    - _technique_level=<int>   → set target_technique.level (saved in place)
    - as_track_thread=True  → switch to RELATIONSHIP_TRACK kind; anchors to a fresh
                                 CharacterRelationship side (source=owner, #3957)
    - _invested_depth=<int>    → set invested_depth on that side (no reverse side is
                                 created, so pair_depth() == invested_depth + scene_depth);
                                 requires as_track_thread=True
    - as_capstone_thread=True  → switch to RELATIONSHIP_CAPSTONE kind; creates a
                                 RelationshipCapstone receipt on a fresh side (#3957)
    - _capstone_depth=<int>    → set invested_depth on the capstone's relationship side
                                 (anchor_cap reads target_capstone.relationship.pair_depth());
                                 requires as_capstone_thread=True
    - _path_stage=<int>        → add a CharacterPathHistory row for thread.owner with
                                 a Path of that stage (display only; no cap reads it)
    - _class_level=<int>       → give thread.owner a primary class level, which sets
                                 the level cap (level × 10) on every thread (#4585)
    - as_covenant_role_thread=True → switch to COVENANT_ROLE kind; creates a CovenantRole
                                 (or pass a CovenantRole to anchor on that role)

    NOTE: this factory intentionally does NOT call full_clean(). DB-level
    CheckConstraints catch shape errors at write time; clean() is opt-in via
    tests that exercise validation explicitly.
    """

    class Meta:
        model = Thread

    owner = factory.SubFactory(CharacterSheetFactory)
    resonance = factory.SubFactory(ResonanceFactory)
    target_kind = TargetKind.TRAIT
    target_trait = factory.SubFactory(TraitFactory)
    level = 0
    developed_points = 0

    @factory.post_generation  # type: ignore[misc]
    def as_trait_thread(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """No-op: TRAIT is already the default kind. Exists for test readability."""

    @factory.post_generation  # type: ignore[misc]
    def _trait_value(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """Set CharacterTraitValue.value for (owner.character, target_trait)."""
        if not create or extracted is None:
            return
        from world.traits.models import CharacterTraitValue

        CharacterTraitValue.objects.update_or_create(
            character=self.owner,
            trait=self.target_trait,
            defaults={"value": int(extracted)},  # type: ignore[arg-type]
        )

    @factory.post_generation  # type: ignore[misc]
    def as_technique_thread(
        self: Thread, create: bool, extracted: object, **kwargs: object
    ) -> None:
        """Switch to TECHNIQUE kind: create a Technique, clear target_trait."""
        if not create or not extracted:
            return
        tech = TechniqueFactory(level=1)
        Thread.objects.filter(pk=self.pk).update_with_reason(
            reason="issue #3817: intentional atomic write",
            target_kind=TargetKind.TECHNIQUE,
            target_technique=tech,
            target_trait=None,
        )
        self.target_kind = TargetKind.TECHNIQUE
        self.target_technique = tech
        self.target_trait = None  # type: ignore[assignment]

    @factory.post_generation  # type: ignore[misc]
    def _technique_level(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """Set target_technique.level (after as_technique_thread has run)."""
        if not create or extracted is None:
            return
        if self.target_technique is not None:
            self.target_technique.level = int(extracted)  # type: ignore[arg-type]
            self.target_technique.save(update_fields=["level"])

    @factory.post_generation  # type: ignore[misc]
    def as_track_thread(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """Switch to RELATIONSHIP_TRACK kind: anchor to a fresh CharacterRelationship
        side owned by this thread's owner (#3957)."""
        if not create or not extracted:
            return
        from world.relationships.factories import CharacterRelationshipFactory

        side = CharacterRelationshipFactory(source=self.owner)
        Thread.objects.filter(pk=self.pk).update_with_reason(
            reason="issue #3817: intentional atomic write",
            target_kind=TargetKind.RELATIONSHIP_TRACK,
            target_relationship=side,
            target_trait=None,
        )
        self.target_kind = TargetKind.RELATIONSHIP_TRACK
        self.target_relationship = side
        self.target_trait = None  # type: ignore[assignment]

    # Must be declared after as_track_thread so self.target_relationship is populated.
    @factory.post_generation  # type: ignore[misc]
    def _invested_depth(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """Set invested_depth on the side (#3957).

        No reverse side is created by ``as_track_thread``, so ``pair_depth()`` on the
        resulting side equals ``invested_depth + scene_depth`` (scene_depth stays 0
        unless set separately). Requires as_track_thread=True.
        """
        if not create or extracted is None:
            return
        if self.target_relationship is None:
            return
        side = self.target_relationship
        side.invested_depth = int(extracted)  # type: ignore[arg-type]
        side.save(update_fields=["invested_depth"])

    @factory.post_generation  # type: ignore[misc]
    def as_capstone_thread(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """Switch to RELATIONSHIP_CAPSTONE kind: create a RelationshipCapstone receipt
        on a fresh CharacterRelationship side owned by this thread's owner (#3957)."""
        if not create or not extracted:
            return
        from world.relationships.factories import (
            CharacterRelationshipFactory,
            RelationshipCapstoneFactory,
        )

        side = CharacterRelationshipFactory(source=self.owner)
        capstone = RelationshipCapstoneFactory(relationship=side)
        Thread.objects.filter(pk=self.pk).update_with_reason(
            reason="issue #3817: intentional atomic write",
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            target_capstone=capstone,
            target_trait=None,
        )
        self.target_kind = TargetKind.RELATIONSHIP_CAPSTONE
        self.target_capstone = capstone
        self.target_trait = None  # type: ignore[assignment]

    # Must be declared after as_capstone_thread so self.target_capstone is populated.
    @factory.post_generation  # type: ignore[misc]
    def _capstone_depth(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """Set invested_depth on the capstone's relationship side (#3957).

        RELATIONSHIP_CAPSTONE's anchor_cap reads
        ``target_capstone.relationship.pair_depth()`` — the capstone itself carries no
        cap value (it's a receipt). Requires as_capstone_thread=True.
        """
        if not create or extracted is None:
            return
        if self.target_capstone is None:
            return
        side = self.target_capstone.relationship
        side.invested_depth = int(extracted)  # type: ignore[arg-type]
        side.save(update_fields=["invested_depth"])

    @factory.post_generation  # type: ignore[misc]
    def _path_stage(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """Add a CharacterPathHistory row for thread.owner with a Path of the given stage."""
        if not create or extracted is None:
            return
        stage = int(extracted)  # type: ignore[arg-type]
        from world.classes.factories import PathFactory
        from world.progression.models.paths import CharacterPathHistory

        path = PathFactory(stage=stage)
        CharacterPathHistory.objects.create(character=self.owner, path=path)

    @factory.post_generation  # type: ignore[misc]
    def _class_level(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        """Give thread.owner a primary class level (sets the #4585 level cap)."""
        if not create or extracted is None:
            return
        from world.classes.factories import CharacterClassLevelFactory

        CharacterClassLevelFactory(
            character=self.owner,
            level=int(extracted),  # type: ignore[arg-type]
            is_primary=True,
        )

    @factory.post_generation  # type: ignore[misc]
    def as_covenant_role_thread(
        self: Thread, create: bool, extracted: object, **kwargs: object
    ) -> None:
        """Switch to COVENANT_ROLE kind on a fresh CovenantRole, or on the one passed.

        ``as_covenant_role_thread=True`` creates a role; passing a ``CovenantRole`` anchors
        the thread on it (a vow thread for a perk or specialty authored on that role).
        """
        if not create or not extracted:
            return
        from world.covenants.factories import CovenantRoleFactory
        from world.covenants.models import CovenantRole

        role = extracted if isinstance(extracted, CovenantRole) else CovenantRoleFactory()
        Thread.objects.filter(pk=self.pk).update_with_reason(
            reason="issue #3817: intentional atomic write",
            target_kind=TargetKind.COVENANT_ROLE,
            target_covenant_role=role,
            target_trait=None,
        )
        self.target_kind = TargetKind.COVENANT_ROLE
        self.target_covenant_role = role
        self.target_trait = None  # type: ignore[assignment]

    # Declared last: every thread holds a row for its resonance (#5123), sized to the
    # points the factory gave the thread so the rows' sum equals ``developed_points``.
    @factory.post_generation  # type: ignore[misc]
    def _resonance_row(self: Thread, create: bool, extracted: object, **kwargs: object) -> None:
        if not create:
            return
        ThreadResonance.objects.get_or_create(
            thread=self,
            resonance=self.resonance,
            defaults={"amount": self.developed_points},
        )


class ThreadResonanceFactory(factory.django.DjangoModelFactory):
    """Factory for ThreadResonance.

    ``ThreadFactory`` already writes the row for the thread's own resonance, so asking
    for that pair again updates its amount instead of failing on the unique constraint.
    """

    class Meta:
        model = ThreadResonance

    thread = factory.SubFactory(ThreadFactory)
    resonance = factory.SubFactory(ResonanceFactory)
    amount = 0

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        row, _ = model_class.objects.update_or_create(
            thread=kwargs.pop("thread"),
            resonance=kwargs.pop("resonance"),
            defaults=kwargs,
        )
        return row


class ThreadLevelUnlockFactory(factory.django.DjangoModelFactory):
    """Factory for ThreadLevelUnlock — per-thread level-unlock receipt."""

    class Meta:
        model = ThreadLevelUnlock

    thread = factory.SubFactory(ThreadFactory)
    unlocked_level = 20
    xp_spent = 200


# =============================================================================
# Glimpse guided flow factories (#2427)
# =============================================================================


class GlimpseTagFactory(factory.django.DjangoModelFactory):
    """Unit-test factory only — the real catalog is lore-repo content (#2427)."""

    class Meta:
        model = GlimpseTag
        django_get_or_create = ("slug",)

    axis = GlimpseTagAxis.TONE
    name = factory.Sequence(lambda n: f"Glimpse Tag {n}")
    slug = factory.Sequence(lambda n: f"glimpse-tag-{n}")
    description = "A test glimpse tag."
    example = "An example sentence."


class CharacterGlimpseTagFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = CharacterGlimpseTag

    aura = factory.SubFactory(CharacterAuraFactory)
    tag = factory.SubFactory(GlimpseTagFactory)


# =============================================================================
# Resonance Pivot Spec A — Phase 5 ThreadWeaving Factories
# =============================================================================


class ThreadWeavingUnlockFactory(factory.django.DjangoModelFactory):
    """Factory for ThreadWeavingUnlock — authored unlock catalog.

    Defaults to TRAIT-kind (the simplest discriminator with no typeclass-registry
    coupling). Override target_kind + the matching unlock_* field for other shapes.
    Pass ``unlock_trait=None`` explicitly when switching to another kind so the
    factory's default doesn't populate the wrong column.

    NOTE: this factory intentionally does NOT call full_clean(). DB-level
    CheckConstraints catch shape errors at write time; clean() is opt-in via
    tests that exercise validation explicitly.
    """

    class Meta:
        model = ThreadWeavingUnlock

    target_kind = TargetKind.TRAIT
    unlock_trait = factory.SubFactory(TraitFactory)
    xp_cost = 100


class CharacterThreadWeavingUnlockFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterThreadWeavingUnlock — per-character purchase record."""

    class Meta:
        model = CharacterThreadWeavingUnlock

    character = factory.SubFactory(CharacterSheetFactory)
    unlock = factory.SubFactory(ThreadWeavingUnlockFactory)
    xp_spent = 100
    teacher = None


class ThreadWeavingTeachingOfferFactory(factory.django.DjangoModelFactory):
    """Factory for ThreadWeavingTeachingOffer — teacher-side offer record."""

    class Meta:
        model = ThreadWeavingTeachingOffer

    teacher = factory.SubFactory("world.roster.factories.RosterTenureFactory")
    unlock = factory.SubFactory(ThreadWeavingUnlockFactory)
    pitch = factory.Faker("paragraph")
    gold_cost = 0
    banked_ap = 0


# =============================================================================
# Scope 6 §8 — Seed Content Factories
# =============================================================================


class AnimaConfigFactory(factory.django.DjangoModelFactory):
    """Factory for AnimaConfig singleton (spec §8.8).

    Uses django_get_or_create on pk=1 to mirror AnimaConfig.get_singleton().
    Repeated calls in the same test DB return the same row.
    """

    class Meta:
        model = AnimaConfig
        django_get_or_create = ("id",)

    id = 1
    daily_regen_percent = 1
    daily_regen_blocking_property_key = "blocks_anima_regen"


class _SoulfrayContentFactory:
    """Callable helper that seeds the 5-stage Soulfray condition per spec §8.1.

    Not a DjangoModelFactory — this is a composition helper. Callers invoke
    ``SoulfrayContentFactory()`` to get a ``SoulfrayContent`` dataclass holding:
      - template: the seeded ConditionTemplate (named SOULFRAY_SEED_TEMPLATE_NAME)
      - stages: list of 5 ConditionStage rows [Fraying, Tearing, Ripping,
                Sundering, Unravelling] in stage_order order
      - blocks_anima_regen: the seeded Property row (name="blocks_anima_regen")

    After stage creation, backfills
    ``template.passive_decay_max_severity = stages[1].severity_threshold - 1``
    (= 5, one below Tearing) so passive decay only operates at stage 1.

    Idempotent: uses get_or_create on template name and stage unique_together
    so running twice in one test class setup does not double-create rows.
    """

    # Stage spec per §8.1
    _STAGES = [
        {"stage_order": 1, "name": "Fraying", "severity_threshold": 1},
        {"stage_order": 2, "name": "Tearing", "severity_threshold": 6},
        {"stage_order": 3, "name": "Ripping", "severity_threshold": 16},
        {"stage_order": 4, "name": "Sundering", "severity_threshold": 36},
        {"stage_order": 5, "name": "Unravelling", "severity_threshold": 66},
    ]

    def __call__(self) -> SoulfrayContent:
        from world.conditions.models import ConditionCategory, ConditionStage, ConditionTemplate
        from world.mechanics.models import Property, PropertyCategory
        from world.seeds.sample_content import authored_or_sample

        # mechanics.Property/PropertyCategory are content-repo-owned (#2698) —
        # looked up rather than invented unless SEED_SAMPLE_CONTENT is on.
        # blocks_prop may come back None; the stage-wiring loop below already
        # tolerates a missing property (it just skips the .properties.add()).
        blocks_category = authored_or_sample(
            PropertyCategory,
            {"description": "Property tags describing condition mechanical effects."},
            name="Condition Effect",
        )
        blocks_prop = authored_or_sample(
            Property,
            {
                "description": "Blocks daily anima regeneration while this stage is active.",
                "category": blocks_category,
            },
            name="blocks_anima_regen",
        )

        # ``conditions.ConditionCategory``/``ConditionTemplate``/``ConditionStage``
        # are content-repo-owned (#2698) — looked up rather than invented unless
        # ``SEED_SAMPLE_CONTENT`` is on. Returns an empty SoulfrayContent
        # (template=None, stages=()) when Soulfray isn't authored; callers
        # (seed_magic_config's AudereThreshold wiring) skip accordingly. Reuses
        # the "Magical" category also used by the Hallowed Threshold reaction
        # conditions (world.seeds.game_content.magic) — both are magical
        # conditions arising from spellcasting/aura interactions.
        category = authored_or_sample(
            ConditionCategory,
            {
                "description": (
                    "Magical conditions arising from spellcasting and aura interactions."
                ),
                "display_order": 0,
            },
            name="Magical",
        )
        template = authored_or_sample(
            ConditionTemplate,
            {
                "category": category,
                "passive_decay_per_day": 1,
                "passive_decay_blocked_in_engagement": True,
            },
            name=SOULFRAY_SEED_TEMPLATE_NAME,
        )
        if template is None:
            return SoulfrayContent(template=None, stages=(), blocks_anima_regen=blocks_prop)

        # Soulfray is whichever template the config names (#4122): point an existing
        # config row at this one when it names nothing yet. A config made afterwards
        # picks the template up through SoulfrayConfigFactory's default.
        config = SoulfrayConfig.objects.first()
        if config is not None and config.condition_id is None:
            config.condition = template
            config.save(update_fields=["condition"])

        stages = []
        for spec in self._STAGES:
            stage = authored_or_sample(
                ConditionStage,
                {
                    "name": spec["name"],
                    "severity_threshold": spec["severity_threshold"],
                    "description": f"Soulfray {spec['name']} stage.",
                },
                condition=template,
                stage_order=spec["stage_order"],
            )
            if stage is not None:
                stages.append(stage)

        # Wire blocks_anima_regen onto stages 2–5 (Tearing onward, per §8.4). Skip
        # entirely when the Property isn't authored (SEED_SAMPLE_CONTENT off).
        if blocks_prop is not None:
            for stage in stages[1:]:
                stage.properties.add(blocks_prop)

        # Backfill passive_decay_max_severity = Tearing.severity_threshold - 1 = 5
        if len(stages) > 1:
            tearing_threshold = stages[1].severity_threshold
            if template.passive_decay_max_severity != tearing_threshold - 1:
                template.passive_decay_max_severity = tearing_threshold - 1
                template.save(update_fields=["passive_decay_max_severity"])

        return SoulfrayContent(
            template=template,
            stages=tuple(stages),
            blocks_anima_regen=blocks_prop,
        )


SoulfrayContentFactory = _SoulfrayContentFactory()


class ResonanceGainConfigFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.ResonanceGainConfig"
        django_get_or_create = ("pk",)

    pk = 1


class CorruptionConfigFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.CorruptionConfig"
        django_get_or_create = ("pk",)

    pk = 1


class PoseEndorsementFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.PoseEndorsement"

    endorser_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    endorsee_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    interaction = factory.SubFactory("world.scenes.factories.InteractionFactory")
    timestamp = factory.LazyAttribute(lambda o: o.interaction.timestamp)
    resonance = factory.SubFactory(ResonanceFactory)


class PoseResonanceReachFactory(factory.django.DjangoModelFactory):
    """The resonance a pose reached for (#5308)."""

    class Meta:
        model = "arxii.PoseResonanceReach"

    interaction = factory.SubFactory("world.scenes.factories.InteractionFactory")
    resonance = factory.SubFactory(ResonanceFactory)


class SceneEntryEndorsementFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.SceneEntryEndorsement"

    endorser_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    endorsee_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    scene = factory.SubFactory("world.scenes.factories.SceneFactory")
    resonance = factory.SubFactory(ResonanceFactory)
    granted_amount = 4


class StylePresentationEndorsementFactory(factory.django.DjangoModelFactory):
    """Factory for StylePresentationEndorsement (#1152).

    Use this for model-layer tests. For service-layer tests (which validate
    motif-alignment and awareness gates), drive ``create_style_presentation_endorsement``
    directly.
    """

    class Meta:
        model = "arxii.StylePresentationEndorsement"

    endorser_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    endorsee_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    scene = factory.SubFactory("world.scenes.factories.SceneFactory")
    resonance = factory.SubFactory(ResonanceFactory)
    granted_amount = 4


class PresentationEndorsementFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.PresentationEndorsement"

    endorser_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    endorsee_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    presentation = factory.SubFactory("world.items.factories.FashionPresentationFactory")
    weight = 1


class EntryFlourishRecordFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.EntryFlourishRecord"

    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    resonance = factory.SubFactory(ResonanceFactory)
    scene = None
    granted_amount = 10


class DramaticMomentTypeFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.DramaticMomentType"
        django_get_or_create = ("label",)

    label = factory.Sequence(lambda n: f"DramaticMomentType{n}")
    description = factory.Faker("sentence")
    resonance = factory.SubFactory(ResonanceFactory)
    resonance_amount = 15
    magnitude = "small"
    risk = "none"
    reach = None
    per_scene_cap = 1


class DramaticMomentTagFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.DramaticMomentTag"

    moment_type = factory.SubFactory(DramaticMomentTypeFactory)
    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    scene = None
    tagged_by = factory.SubFactory("evennia_extensions.factories.AccountFactory")
    interaction = None
    interaction_timestamp = None


THREAD_SURGE_NAME = "Thread Surge"


def ensure_thread_surge_content() -> object:
    """Idempotently seed the "Thread Surge" ConditionTemplate (#2840).

    A SCENE-duration, non-stackable, dispellable condition that serves as the
    lifecycle tracker for non-combat CAPABILITY_GRANT thread pulls. The
    condition itself carries no ConditionCapabilityEffect rows — the frozen
    per-pull values live on EphemeralPullCapabilityGrant sidecar rows FK'd to
    the condition instance.

    Self-contained: get-or-creates its own "Thread Surge" condition. Returns
    ``None`` when the template isn't authored in the content repo and
    ``SEED_SAMPLE_CONTENT`` is off (#2698) — ConditionTemplate is
    content-repo-owned. Callers must handle ``None``.
    """
    from world.conditions.constants import DurationType
    from world.conditions.models import ConditionCategory, ConditionTemplate
    from world.seeds.sample_content import authored_or_sample

    # ConditionCategory is content-repo-owned (#2698) — looked up rather than
    # invented unless SEED_SAMPLE_CONTENT is on.
    category = authored_or_sample(
        ConditionCategory,
        {
            "description": "Transient magical surges from thread pulls.",
            "alters_behavior": False,
            "display_order": 50,
        },
        name="Thread Surge",
    )
    return authored_or_sample(
        ConditionTemplate,
        {
            "category": category,
            "is_negative": False,
            "default_duration_type": DurationType.SCENE,
            "default_duration_value": 0,
            "can_be_dispelled": True,
            "observer_description": "",
        },
        name=THREAD_SURGE_NAME,
    )


def ensure_dramatic_entrance_content() -> object:
    """Idempotently seed the "Grand Entrance" DramaticMomentType (#2183).

    Framework-proving content for the technique-entrance suggestion bridge: a
    flagged, threshold-set DramaticMomentType so ``maybe_suggest_dramatic_moments``
    has something real to surface in a live game, not only under test factories.

    **Carries no resonance of its own (#2967).** It used to mint a "Fervor"
    Resonance (+ "Celestial" Affinity) by name and pin the moment type to it,
    which made the one authored moment type in the game un-awardable: the tag
    service refused any character who had not *claimed* Fervor, and nobody can
    claim an invented resonance. The resonance a moment grants is now resolved
    at tag time from the entrance technique's gift thread, falling back to the
    GM's explicit pick and then the character's anima-ritual resonance
    (``_resolve_moment_resonance`` in ``services/gain.py``), so the type's own
    ``resonance`` is only a last-resort override and is left null here.

    Does NOT use ``DramaticMomentTypeFactory`` — that factory's
    ``django_get_or_create = ("label",)`` drops every other kwarg on a pre-existing
    row (the standard FactoryBoy gotcha, see CLAUDE.md); ``get_or_create`` on the
    model directly instead, so a re-run preserves any staff tuning of the existing
    row rather than resetting it (catalog rows are preserved; only pk=1 tuning
    singletons get ``update_or_create`` resets — see CLAUDE.md).

    Returns the "Grand Entrance" DramaticMomentType, or ``None`` when it isn't
    authored in the content repo and ``SEED_SAMPLE_CONTENT`` is off (#2698) —
    DramaticMomentType is content-repo-owned.
    """
    from world.magic.models.dramatic_moment import DramaticMomentType
    from world.seeds.sample_content import authored_or_sample

    return authored_or_sample(
        DramaticMomentType,
        {
            "description": "A technique cast with such flair the room takes notice.",
            "resonance": None,
            "resonance_amount": 15,
            "per_scene_cap": 1,
            "suggest_on_technique_entrance": True,
            "suggestion_min_success_level": 3,
        },
        label="Grand Entrance",
    )


def with_corruption_at_stage(sheet: Any, resonance: Any, stage: int):
    """Test helper: set up a corrupted character at a given stage.

    Creates the per-resonance Corruption ConditionTemplate (or reuses one),
    creates 5 stages with default severity thresholds (50, 200, 500, 1000, 1500),
    sets corruption_current to the stage's threshold, and creates the
    ConditionInstance with the appropriate current_stage. Returns the instance.

    Uses ``sheet.character`` (ObjectDB) as the ConditionInstance target,
    consistent with the canonical sheet→character path on CharacterSheet.
    """
    from world.conditions.factories import (
        ConditionInstanceFactory,
        ConditionStageFactory,
        ConditionTemplateFactory,
    )

    template = ConditionTemplateFactory(
        name=f"Corrupted by {resonance.name}",
        corruption_resonance=resonance,
    )
    thresholds = [50, 200, 500, 1000, 1500]
    stage_rows = []
    for i, threshold in enumerate(thresholds, start=1):
        stage_rows.append(
            ConditionStageFactory(
                condition=template,
                stage_order=i,
                severity_threshold=threshold,
            )
        )

    target_stage_row = stage_rows[stage - 1]
    severity = target_stage_row.severity_threshold

    char_res, _ = CharacterResonance.objects.get_or_create(
        character_sheet=sheet,
        resonance=resonance,
    )
    char_res.corruption_current = severity
    char_res.corruption_lifetime = severity
    char_res.save()

    return ConditionInstanceFactory(
        target=sheet.character,
        condition=template,
        current_stage=target_stage_row,
        severity=severity,
    )


def wire_soulfray_aftermath(content: SoulfrayContent) -> None:
    """Create ConditionStageOnEntry rows for Soulfray aftermath per spec §8.3.

    Stage 3 (Ripping)   → soul_ache severity=1
    Stage 4 (Sundering) → soul_ache severity=1, arcane_tremor severity=1
    Stage 5 (Unravelling) → arcane_tremor severity=1, aura_bleed severity=2

    Requires the aftermath ConditionTemplates to already exist (created by
    SoulAcheTemplateFactory, ArcaneTremorTemplateFactory, AuraBleedTemplateFactory).
    Idempotent: get_or_create on the through-model's unique constraint.
    """
    from world.conditions.models import (
        ConditionStageOnEntry,
        ConditionTemplate,
    )

    soul_ache = ConditionTemplate.objects.get(name="soul_ache")
    arcane_tremor = ConditionTemplate.objects.get(name="arcane_tremor")
    aura_bleed = ConditionTemplate.objects.get(name="aura_bleed")

    ripping = content.stages[2]
    sundering = content.stages[3]
    unravelling = content.stages[4]

    # Stage 3 → soul_ache
    ConditionStageOnEntry.objects.get_or_create(
        stage=ripping, condition=soul_ache, defaults={"severity": 1}
    )

    # Stage 4 → soul_ache + arcane_tremor
    ConditionStageOnEntry.objects.get_or_create(
        stage=sundering, condition=soul_ache, defaults={"severity": 1}
    )
    ConditionStageOnEntry.objects.get_or_create(
        stage=sundering, condition=arcane_tremor, defaults={"severity": 1}
    )

    # Stage 5 → arcane_tremor + aura_bleed
    ConditionStageOnEntry.objects.get_or_create(
        stage=unravelling, condition=arcane_tremor, defaults={"severity": 1}
    )
    ConditionStageOnEntry.objects.get_or_create(
        stage=unravelling, condition=aura_bleed, defaults={"severity": 2}
    )


# =============================================================================
# Scope #7 Phase 9 — Reference Corruption content factories
# =============================================================================


def _make_magical_endurance_check_type() -> Any:
    """Return a 'Magical Endurance' CheckType — factory-owned, not the gated #709 seed (#2698).

    ``ensure_magic_check_types()`` is content-repo-gated (``authored_or_sample``) and
    may omit this key entirely when SEED_SAMPLE_CONTENT is off — a test factory must
    always produce a valid object regardless of that setting (test rows never reach
    the dev database). Uses ``CheckCategoryFactory``/``CheckTypeFactory``'s own
    ``get_or_create`` under the same names the real seed uses, so repeated calls
    within one test run share one row.
    """
    from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
    from world.magic.seeds_checks import (
        MAGIC_CHECK_CATEGORY_NAME,
        MAGICAL_ENDURANCE_CHECK_TYPE_NAME,
    )

    category = CheckCategoryFactory(name=MAGIC_CHECK_CATEGORY_NAME)
    return CheckTypeFactory(name=MAGICAL_ENDURANCE_CHECK_TYPE_NAME, category=category)


def _make_resist_corruption_check_type() -> Any:
    """Return a 'Resist Corruption' CheckType — factory-owned, not the gated #709 seed (#2698).

    Mirrors ``_make_magical_endurance_check_type``: the seed is content-repo-gated
    and may omit this key when SEED_SAMPLE_CONTENT is off, but a test factory must
    always produce a valid object. Uses ``get_or_create`` so repeated calls share one row.
    """
    from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
    from world.magic.seeds_checks import (
        MAGIC_CHECK_CATEGORY_NAME,
        RESIST_CORRUPTION_CHECK_TYPE_NAME,
    )

    category = CheckCategoryFactory(name=MAGIC_CHECK_CATEGORY_NAME)
    return CheckTypeFactory(name=RESIST_CORRUPTION_CHECK_TYPE_NAME, category=category)


class CorruptionConditionTemplateFactory(factory.django.DjangoModelFactory):
    """Factory for a per-resonance Corruption ConditionTemplate with 5 stages.

    Authors the full 5-stage shape per spec §6.2 / §6.3 / §11:
    - HOLD_OVERFLOW on all stages (resist check gates each advancement)
    - Primal DCs: 8, 12, 18, 22, 28
    - Abyssal DCs: 12, 18, 25, 30, 35  (harder to resist)
    - passive_decay_per_day: 2 (Primal) / 1 (Abyssal) — TUNING PLACEHOLDER
    - passive_decay_max_severity: None/0 (Primal, decays to zero) / 10 (Abyssal,
      only lowest stages decay) — TUNING PLACEHOLDER per §11
    - passive_decay_blocked_in_engagement: False — corruption decays during normal
      life per §11 ("not blocked by engagement")

    Tuning rationale (Spec B §11):
    - Primal: Low-tier Primal users should be able to clear corruption without a
      Sineater; rate 2/day fully clears faster. max_severity=None → decays to zero.
    - Abyssal: Abyssal users past tier 1 cannot rely on decay alone; rate 1/day
      with max_severity=10 means only the very lowest stages ever auto-decay.

    These values are PLACEHOLDERS for Phase 14 tuning via SoulTetherConfig.

    The affinity is read from the canonical Abyssal row against corruption_resonance.affinity.
    """

    class Meta:
        model = _CONDITION_TEMPLATE_MODEL
        django_get_or_create = ("corruption_resonance",)

    name = factory.LazyAttribute(lambda o: f"Corrupted by {o.corruption_resonance.name}")
    category = factory.SubFactory(_CONDITION_CATEGORY_FACTORY)
    description = factory.LazyAttribute(
        lambda o: f"Corruption from the {o.corruption_resonance.name} resonance."
    )
    # passive_decay_per_day and passive_decay_blocked_in_engagement are set in
    # post_generation once we know whether the resonance is Primal or Abyssal.
    passive_decay_per_day = 0  # overwritten in post_generation
    passive_decay_blocked_in_engagement = False
    corruption_resonance = factory.SubFactory(ResonanceFactory)

    @factory.post_generation  # type: ignore[misc]
    def stages(self, create: bool, extracted: object, **kwargs: object) -> None:
        """Author 5 ConditionStage rows with HOLD_OVERFLOW + resist params.

        Also sets affinity-aware passive decay tuning (Spec B §11).

        Idempotent: skips stage creation if stages already exist (handles
        the django_get_or_create case where the template row is reused).
        """
        if not create:
            return
        # If stages already exist (e.g. template was get_or_created), skip.
        if self.stages.exists():
            return
        from world.conditions.factories import ConditionStageFactory
        from world.conditions.types import AdvancementResistFailureKind

        thresholds = [50, 200, 500, 1000, 1500]
        is_abyssal = self.corruption_resonance.affinity_id == ensure_canonical_affinities()[2].pk
        difficulties = [1, 1, 2, 2, 2] if is_abyssal else [0, 1, 1, 1, 2]
        check_type = _make_resist_corruption_check_type()

        for i, (threshold, dc) in enumerate(zip(thresholds, difficulties, strict=True), start=1):
            ConditionStageFactory(
                condition=self,
                stage_order=i,
                severity_threshold=threshold,
                resist_check_type=check_type,
                resist_difficulty_level=dc,
                advancement_resist_failure_kind=AdvancementResistFailureKind.HOLD_OVERFLOW,
            )

        # Spec B §11 passive decay tuning — TUNING PLACEHOLDERS for Phase 14.
        #
        # Primal (e.g. Wild Hunt):
        #   decay_per_day=2, max_severity=None (decays all the way to zero).
        #   Low-tier Primal characters can clear corruption without a Sineater.
        #
        # Abyssal (e.g. Web of Spiders):
        #   decay_per_day=1, max_severity=10 (only the very lowest stages auto-decay).
        #   Abyssal-primary characters past tier 1 must rely on a Sineater's rescue.
        if is_abyssal:
            self.passive_decay_per_day = 1
            self.passive_decay_max_severity = 10  # decays only below this severity
        else:
            self.passive_decay_per_day = 2
            self.passive_decay_max_severity = None  # decays to zero
        self.save(update_fields=["passive_decay_per_day", "passive_decay_max_severity"])


class CorruptionTwistTemplateFactory(factory.django.DjangoModelFactory):
    """Factory for a CORRUPTION_TWIST MagicalAlterationTemplate.

    Requires an existing ConditionTemplate (created separately — the twist
    layers magic-specific metadata on top of a condition).  Defaults produce
    a stage-2 twist for the given resonance.
    """

    class Meta:
        model = MagicalAlterationTemplate

    condition_template = factory.SubFactory(_CONDITION_TEMPLATE_FACTORY)
    tier = AlterationTier.MARKED
    origin_affinity = factory.LazyAttribute(lambda o: o.resonance.affinity)
    origin_resonance = factory.SubFactory(ResonanceFactory)
    resonance = factory.LazyAttribute(lambda o: o.origin_resonance)
    stage_threshold = 2
    kind = AlterationKind.CORRUPTION_TWIST
    weakness_magnitude = 0
    resonance_bonus_magnitude = 0
    social_reactivity_magnitude = 0
    is_visible_at_rest = False
    is_library_entry = False

    class Params:
        # Convenience: build a twist wired to a specific resonance without
        # setting origin_affinity manually.
        for_resonance = factory.Trait(
            origin_resonance=factory.SubFactory(ResonanceFactory),
            resonance=factory.SelfAttribute("origin_resonance"),
            origin_affinity=factory.LazyAttribute(lambda o: o.origin_resonance.affinity),
        )


# =============================================================================
# Resonance Pivot Spec B — Soul Tether factories (Phase 3)
# =============================================================================


class SineatingFactory(factory.django.DjangoModelFactory):
    """Audit-row factory for a Sineating action (Spec B §7).

    ``units_accepted == 0`` means the Sineater declined. Default is a
    successful 5-unit Sineating.
    """

    class Meta:
        model = "arxii.Sineating"

    sinner_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    sineater_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    relationship = factory.SubFactory("world.relationships.factories.CharacterRelationshipFactory")
    scene = None
    resonance = factory.SubFactory(ResonanceFactory)
    units_offered = 5
    units_accepted = 5


class SineatingOutcomeAwardFactory(factory.django.DjangoModelFactory):
    """The share of full resonance a Sineating earns each party at one outcome tier (#5177)."""

    class Meta:
        model = "arxii.SineatingOutcomeAward"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    earned_share = Decimal("1.00")


def place_in_active_scene(*sheets: Any) -> Any:
    """Test helper: stand each sheet's character in one new room that has an active scene.

    Returns the scene. Sineating, the rescue and the stage-advance offer find the scene they
    happen in by where the two characters stand, so a test that needs one puts them here
    rather than patching the presence check.
    """
    from evennia.objects.models import ObjectDB

    from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
    from world.scenes.factories import SceneFactory
    from world.scenes.interaction_services import invalidate_active_scene_cache

    room = ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room")
    scene = SceneFactory(location=RoomProfileFactory(objectdb=room))
    # A rolled-back test's room can come back under the same pk with its old cached scene.
    invalidate_active_scene_cache(room)
    for sheet in sheets:
        # A sheet the test built earlier can hold a character instance the identity map no
        # longer serves, so stand the identity map's own instance in the room too.
        for character in (sheet.character, ObjectDB.objects.get(pk=sheet.pk)):
            character.location = room
    return scene


class MireHoldingFactory(factory.django.DjangoModelFactory):
    """A Sineater's holding for one Sinner (#5177). ``relationship`` is the Sineater's side."""

    class Meta:
        model = "arxii.MireHolding"

    relationship = factory.SubFactory("world.relationships.factories.CharacterRelationshipFactory")
    resonance = factory.SubFactory(ResonanceFactory)
    amount = 0


class SoulTetherRescueFactory(factory.django.DjangoModelFactory):
    """Audit-row factory for a stage-3+ rescue ritual (Spec B §9)."""

    class Meta:
        model = "arxii.SoulTetherRescue"

    sinner_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    sineater_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    relationship = factory.SubFactory("world.relationships.factories.CharacterRelationshipFactory")
    scene = None
    resonance = factory.SubFactory(ResonanceFactory)
    sinner_stage_at_start = 4
    sinner_stage_at_end = 3
    severity_reduced = 5
    sineater_strain_taken = 3
    check_outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")


#: Stage spec for Tether Strain per Spec B §6.3: (name, severity_threshold), in order.
_TETHER_STRAIN_STAGE_SPEC: list[tuple[str, int]] = [
    ("Bone-Tired", 5),
    ("Soul-Worn", 10),
    ("Heart-Cracked", 18),
    ("Shadow-Touched", 28),
    ("Half-Lost", 40),
]


class TetherStrainTemplateFactory(factory.django.DjangoModelFactory):
    """ConditionTemplate factory for Tether Strain (Spec B §6).

    Single template; ConditionInstances are lazily created per (sineater, resonance).
    Uses django_get_or_create so repeated calls in tests return the same row.

    Test-fixture / ``SEED_SAMPLE_CONTENT`` use only — the production call site
    (``wire_soul_tether_content``) looks the row up via ``authored_or_sample``
    instead of calling this factory unconditionally (#2698).
    """

    class Meta:
        model = _CONDITION_TEMPLATE_MODEL
        django_get_or_create = ("name",)

    name = "Tether Strain"
    category = factory.SubFactory(_CONDITION_CATEGORY_FACTORY)
    description = "The wear of carrying another soul's sins. Decays with rest."
    passive_decay_per_day = 1
    passive_decay_max_severity = None  # decays all the way to zero
    passive_decay_blocked_in_engagement = False

    @factory.post_generation  # type: ignore[misc]
    def stages(self, create: bool, extracted: object, **kwargs: object) -> None:
        """Wire 5 Tether Strain stages per Spec B §6.3 (idempotent)."""
        if not create:
            return
        if self.stages.exists():
            return
        wire_tether_strain_stages(self)


def wire_tether_strain_stages(template: object) -> list:
    """Author the 5 stages of Tether Strain per Spec B §6.3.

    Stage 1 - Bone-Tired (severity 5)
    Stage 2 - Soul-Worn (severity 10)
    Stage 3 - Heart-Cracked (severity 18)
    Stage 4 - Shadow-Touched (severity 28)
    Stage 5 - Half-Lost (severity 40)

    Specific stage effects (mishap chance, AP reduction, etc.) are authored in
    later tasks. Returns the list of created ConditionStage rows.
    Idempotent: skips stages that already exist.
    """
    from world.conditions.factories import ConditionStageFactory

    stages = []
    for i, (stage_name, threshold) in enumerate(_TETHER_STRAIN_STAGE_SPEC, start=1):
        stage_obj = ConditionStageFactory(
            condition=template,
            stage_order=i,
            name=stage_name,
            severity_threshold=threshold,
        )
        stages.append(stage_obj)
    return stages


class SoulTetherActiveTemplateFactory(factory.django.DjangoModelFactory):
    """Marker ConditionTemplate installed on Sinners when their first tether forms.

    No stages — pure marker. The two reactive subscribers (redirect handler
    and stage-advance prompt) are wired as TriggerDefinition rows and
    referenced by name in service code when installing Trigger instances.

    Uses django_get_or_create so repeated calls return the same row.
    """

    class Meta:
        model = _CONDITION_TEMPLATE_MODEL
        django_get_or_create = ("name",)

    name = "Soul Tether Active"
    category = factory.SubFactory(_CONDITION_CATEGORY_FACTORY)
    description = (
        "Marker condition installed on Sinners with an active Soul Tether. "
        "Carries the reactive subscriber triggers."
    )
    passive_decay_per_day = 0
    passive_decay_blocked_in_engagement = False

    # Test-fixture / SEED_SAMPLE_CONTENT use only — the production call site
    # (wire_soul_tether_content) looks the row up via authored_or_sample
    # instead of calling this factory unconditionally (#2698).


class AcceptSoulTetherRitualFactory(factory.django.DjangoModelFactory):
    """BILATERAL SESSION-dispatched Ritual for Soul Tether formation (Spec B §12, Slice B).

    Both participants must accept a RitualSession and declare their role
    (SINNER or SINEATER) before the session fires.  The service wrapper
    accept_soul_tether_via_session reads both participant_kwargs entries and
    delegates to accept_soul_tether with the canonical initiator/partner shape.

    Uses django_get_or_create so repeated calls return the same row.
    """

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "accept_soul_tether"
    description = (
        "A ritual that forms a Soul Tether bond between two willing souls — "
        "a Sinner (Abyssal-aligned) and a Sineater (Celestial- or Primal-aligned)."
    )
    narrative_prose = (
        "Two souls stand at the boundary between light and dark, each choosing to "
        "carry a part of the other. The Sineater opens themselves to carry the weight "
        "of the Sinner's corruption, and the bond is sealed."
    )
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.magic.services.soul_tether.accept_soul_tether_via_session"
    flow = None
    hedge_accessible = False
    glimpse_eligible = False
    participation_rule = ParticipationRule.BILATERAL
    min_participants = 2
    max_participants = 2
    input_schema = factory.LazyFunction(
        lambda: {
            "fields": [
                {
                    "name": "resonance_id",
                    "label": "Resonance",
                    "type": "resonance_picker",
                    "required": True,
                    "scope": "owned_by_caller",
                    "help": "The resonance that will channel the bond.",
                },
            ],
            "participant_fields": [
                {
                    "name": "soul_tether_role",
                    "label": "Your Role",
                    "type": "soul_tether_role_picker",
                    "required": True,
                    "help": "Choose SINNER (Abyssal-aligned) or SINEATER (Celestial/Primal).",
                },
            ],
        }
    )


class SoulTetherRescueRitualFactory(factory.django.DjangoModelFactory):
    """SERVICE-dispatched Ritual for Soul Tether rescue (Spec B §9).

    Used when a Sinner reaches corruption stage 3+ and the Sineater
    performs the ritual to pull them back from the brink.

    Uses django_get_or_create so repeated calls return the same row.
    """

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "soul_tether_rescue"
    description = (
        "A Sineater pulls their Sinner back from the brink of Subsumption. "
        "Requires the Sinner to be at corruption stage 3 or higher."
    )
    narrative_prose = (
        "The Sineater reaches through the bond between them, anchoring the Sinner's "
        "soul and drawing the worst of the corruption into themselves. It is costly, "
        "painful work — but it keeps the Sinner from being lost entirely."
    )
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.magic.services.soul_tether.perform_soul_tether_rescue"
    flow = None
    hedge_accessible = False
    glimpse_eligible = False


def _build_soul_tether_redirect_flow() -> object:
    """Build a FlowDefinition with one CALL_SERVICE_FUNCTION step for the redirect handler.

    The step calls ``soul_tether_redirect_handler`` with the event payload.
    Uses the flows system's ``CALL_SERVICE_FUNCTION`` action (FlowActionChoices).

    ``flows.FlowDefinition``/``FlowStepDefinition`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. Returns ``None`` when the FlowDefinition isn't authored.
    """
    from flows.consts import FlowActionChoices
    from flows.models import FlowDefinition, FlowStepDefinition
    from world.seeds.sample_content import authored_or_sample

    flow = authored_or_sample(FlowDefinition, {}, name="soul_tether_redirect")
    if flow is None:
        return None
    if not flow.steps.exists():
        authored_or_sample(
            FlowStepDefinition,
            {
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "parameters": {"payload": _PAYLOAD_PARAM},
            },
            flow=flow,
            variable_name="world.magic.services.soul_tether.soul_tether_redirect_handler",
            parent=None,
        )
    return flow


def _build_soul_tether_stage_advance_prompt_flow() -> object:
    """Build a FlowDefinition with one CALL_SERVICE_FUNCTION step for the stage-advance prompt.

    The step calls ``soul_tether_stage_advance_prompt`` with the event payload.

    ``flows.FlowDefinition``/``FlowStepDefinition`` are content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. Returns ``None`` when the FlowDefinition isn't authored.
    """
    from flows.consts import FlowActionChoices
    from flows.models import FlowDefinition, FlowStepDefinition
    from world.seeds.sample_content import authored_or_sample

    flow = authored_or_sample(FlowDefinition, {}, name="soul_tether_stage_advance_prompt")
    if flow is None:
        return None
    if not flow.steps.exists():
        authored_or_sample(
            FlowStepDefinition,
            {
                "action": FlowActionChoices.CALL_SERVICE_FUNCTION,
                "parameters": {"payload": _PAYLOAD_PARAM},
            },
            flow=flow,
            variable_name=("world.magic.services.soul_tether.soul_tether_stage_advance_prompt"),
            parent=None,
        )
    return flow


class SoulTetherRedirectTriggerDefinitionFactory(factory.django.DjangoModelFactory):
    """TriggerDefinition for the CORRUPTION_ACCRUING redirect handler (Spec B §5).

    Listens for ``corruption_accruing`` events and calls the redirect service
    to drain the Hollow before corruption mutation fires.
    Priority 100 — fires before default handlers.
    """

    class Meta:
        model = "arxii.TriggerDefinition"
        django_get_or_create = ("name",)

    name = "soul_tether_redirect"
    event_name = "corruption_accruing"
    flow_definition = factory.LazyFunction(_build_soul_tether_redirect_flow)
    priority = 100
    base_filter_condition = None  # all filtering happens in the service function


class SoulTetherStageAdvancePromptTriggerDefinitionFactory(factory.django.DjangoModelFactory):
    """TriggerDefinition for the stage-advance prompt handler (Spec B §8).

    Listens for ``condition_stage_advance_check_about_to_fire`` events and
    fires a PROMPT_PLAYER to the Sineater before the resist check resolves.
    Priority 100 — fires before default handlers.
    """

    class Meta:
        model = "arxii.TriggerDefinition"
        django_get_or_create = ("name",)

    name = "soul_tether_stage_advance_prompt"
    event_name = "condition_stage_advance_check_about_to_fire"
    flow_definition = factory.LazyFunction(_build_soul_tether_stage_advance_prompt_flow)
    priority = 100
    base_filter_condition = None


def wire_soul_tether_active_template(_template: object) -> tuple:
    """Look up the two TriggerDefinition rows for Soul Tether subscribers.

    Note: In this system, TriggerDefinitions are not M2M-linked to
    ConditionTemplate. They are installed as Trigger instances on characters
    when a ConditionInstance of SoulTetherActiveTemplate is applied (by
    ``accept_soul_tether`` service, via ``_install_soul_tether_triggers`` —
    which now tolerates either coming back ``None``, see that function's
    docstring). This function looks up the canonical TriggerDefinition rows
    so the service can reference them by name.

    ``flows.FlowDefinition``/``FlowStepDefinition``/``TriggerDefinition`` are
    all content-repo-owned (#2698) — looked up rather than invented unless
    ``SEED_SAMPLE_CONTENT`` is on. Either element of the returned tuple may be
    ``None`` when its FlowDefinition/TriggerDefinition isn't authored.

    Returns (redirect_trigger_def, stage_advance_trigger_def).
    """
    from flows.models import TriggerDefinition
    from world.seeds.sample_content import authored_or_sample

    redirect_def = None
    redirect_flow = _build_soul_tether_redirect_flow()
    if redirect_flow is not None:
        redirect_def = authored_or_sample(
            TriggerDefinition,
            {
                "event_name": "corruption_accruing",
                "flow_definition": redirect_flow,
                "priority": 100,
                "base_filter_condition": None,
            },
            name="soul_tether_redirect",
        )

    stage_advance_def = None
    stage_advance_flow = _build_soul_tether_stage_advance_prompt_flow()
    if stage_advance_flow is not None:
        stage_advance_def = authored_or_sample(
            TriggerDefinition,
            {
                "event_name": "condition_stage_advance_check_about_to_fire",
                "flow_definition": stage_advance_flow,
                "priority": 100,
                "base_filter_condition": None,
            },
            name="soul_tether_stage_advance_prompt",
        )

    return redirect_def, stage_advance_def


def wire_soul_tether_stat_definitions() -> None:
    """Idempotent seed for Soul Tether achievement stat definitions (Spec B §14.3).

    Creates StatDefinition rows for all 10 stats fired by Soul Tether services:
    - sineating.units_accepted: Units accepted in a Sineating (fired by perform_sineating)
    - sineating.units_declined: Sineating requests declined (fired by decline_sineating)
    - sineating.requests_made: Sineating requests initiated (fired by request_sineating)
    - rescue.performed: Soul Tether rescues performed (fired by perform_soul_tether_rescue)
    - rescue.stage5_save: Rescues from stage 5 Subsumption (fired by perform_soul_tether_rescue)
    - rescue.severity_reduced: Corruption severity reduced (fired by perform_soul_tether_rescue)
    - tether.formed: Soul Tethers formed (fired by accept_soul_tether)
    - sineater.succumbed / sineater.succumbed_amount / sineater.broken: fired on the Sinner
      when their Sineater succumbs at a settling rite and when that Sineater falls (#5177)

    ``achievements.StatDefinition`` is content-repo-owned (#2698) — each is
    looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is on. A
    missing stat is simply skipped: ``_increment_stat_safe`` (in
    ``world.magic.services.soul_tether``) already tolerates a missing
    ``StatDefinition`` for any of these keys.

    Safe to call multiple times.
    """
    from world.achievements.models import StatDefinition
    from world.seeds.sample_content import authored_or_sample

    stat_configs = [
        {
            "key": "sineating.units_accepted",
            "name": "Sins Eaten",
            "description": "Total units of corruption consumed by Sineating",
        },
        {
            "key": "sineating.units_declined",
            "name": "Sineating Requests Declined",
            "description": "Times a Sineating request was declined",
        },
        {
            "key": "sineating.requests_made",
            "name": "Sineating Requests Made",
            "description": "Times the Sinner requested to be Hollowed",
        },
        {
            "key": "rescue.performed",
            "name": "Soul Tether Rescues Performed",
            "description": "Times the Sineater rescued the Sinner from Corruption",
        },
        {
            "key": "rescue.stage5_save",
            "name": "Subsumption Saves",
            "description": "Times the Sineater rescued the Sinner from stage 5 Subsumption",
        },
        {
            "key": "rescue.severity_reduced",
            "name": "Corruption Severity Reduced",
            "description": "Total Corruption severity reduced through Soul Tether rescues",
        },
        {
            "key": "tether.formed",
            "name": "Soul Tethers Formed",
            "description": "Soul Tether bonds formed with other players",
        },
        {
            "key": "sineater.succumbed",
            "name": "Sineater Succumbed",
            "description": "Times a Sineater succumbed to the Mire they carried for this Sinner",
        },
        {
            "key": "sineater.succumbed_amount",
            "name": "Mire Succumbed To",
            "description": "Total Mire Sineaters succumbed to that they carried for this Sinner",
        },
        {
            "key": "sineater.broken",
            "name": "Sineater Broken",
            "description": "Times a Sineater this Sinner tempted fell to the Abyss",
        },
    ]

    for config in stat_configs:
        authored_or_sample(
            StatDefinition,
            {"name": config["name"], "description": config["description"]},
            key=config["key"],
        )


def wire_soul_tether_content() -> object:
    """Idempotent seed for all Spec B authored content.

    Creates (get_or_create):
    - Magic CheckTypes including "Magical Endurance" (required by rescue checks)
    - StatDefinition rows for all Soul Tether stats (Phase 12)
    - TetherStrainTemplate + 5 stages
    - SoulTetherActiveTemplate (marker condition)
    - SoulTetherRedirectTriggerDefinition + backing FlowDefinition
    - SoulTetherStageAdvancePromptTriggerDefinition + backing FlowDefinition
    - accept_soul_tether Ritual (SERVICE-dispatched) — content-repo-owned (#2698)
    - soul_tether_rescue Ritual (SERVICE-dispatched) — content-repo-owned (#2698)

    The two Ritual rows are looked up (or, under ``SEED_SAMPLE_CONTENT``,
    invented with the same shape ``AcceptSoulTetherRitualFactory`` /
    ``SoulTetherRescueRitualFactory`` author for tests) rather than created
    unconditionally, so a real deploy needs the content repo to author them.
    The two marker ``ConditionTemplate`` rows (Tether Strain / Soul Tether
    Active, + Tether Strain's 5 stages) are also content-repo-owned (#2698) —
    looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is on; when
    absent, ``strain_template``/``active_template`` come back ``None`` on the
    returned dataclass (the trigger definitions below don't read them, so
    they still seed). The two ``TriggerDefinition`` rows (+ their backing
    ``FlowDefinition``/``FlowStepDefinition``) are likewise content-repo-owned
    and may come back ``None`` on the returned dataclass — see
    ``wire_soul_tether_active_template()`` and
    ``world.magic.services.soul_tether._install_soul_tether_triggers()``,
    which now tolerates a missing definition rather than crashing tether
    formation. ``achievements.StatDefinition`` is ALSO content-repo-owned
    (#2698) — see ``wire_soul_tether_stat_definitions()``.

    Returns a ``SoulTetherContent`` dataclass with references to all created rows.
    Safe to call multiple times — does not create duplicates.
    """
    from dataclasses import dataclass

    from world.conditions.models import ConditionCategory, ConditionStage, ConditionTemplate
    from world.magic.seeds_checks import ensure_magic_check_types
    from world.seeds.sample_content import authored_or_sample

    ensure_magic_check_types()

    @dataclass(frozen=True)
    class SoulTetherContent:
        strain_template: object
        active_template: object
        redirect_trigger_def: object
        stage_advance_trigger_def: object
        accept_ritual: object
        rescue_ritual: object

    # Phase 12: Wire achievement stat definitions
    wire_soul_tether_stat_definitions()

    # conditions.ConditionCategory/ConditionTemplate/ConditionStage are
    # content-repo-owned (#2698) — looked up rather than invented unless
    # SEED_SAMPLE_CONTENT is on.
    soul_tether_category = authored_or_sample(
        ConditionCategory,
        {
            "description": "Markers and burdens carried by Soul Tether participants.",
        },
        name="Soul Tether",
    )
    strain_template = authored_or_sample(
        ConditionTemplate,
        {
            "category": soul_tether_category,
            "is_negative": False,
            "description": "The wear of carrying another soul's sins. Decays with rest.",
            "passive_decay_per_day": 1,
            "passive_decay_max_severity": None,
            "passive_decay_blocked_in_engagement": False,
        },
        name="Tether Strain",
    )
    if strain_template is not None and not strain_template.stages.exists():
        for i, (stage_name, threshold) in enumerate(_TETHER_STRAIN_STAGE_SPEC, start=1):
            authored_or_sample(
                ConditionStage,
                {"name": stage_name, "severity_threshold": threshold},
                condition=strain_template,
                stage_order=i,
            )

    active_template = authored_or_sample(
        ConditionTemplate,
        {
            "category": soul_tether_category,
            "is_negative": False,
            "description": (
                "Marker condition installed on Sinners with an active Soul Tether. "
                "Carries the reactive subscriber triggers."
            ),
            "passive_decay_per_day": 0,
            "passive_decay_blocked_in_engagement": False,
        },
        name="Soul Tether Active",
    )

    redirect_trigger_def, stage_advance_trigger_def = wire_soul_tether_active_template(
        active_template
    )

    accept_ritual = authored_or_sample(
        Ritual,
        {
            "description": (
                "A ritual that forms a Soul Tether bond between two willing souls — "
                "a Sinner (Abyssal-aligned) and a Sineater (Celestial- or Primal-aligned)."
            ),
            "narrative_prose": (
                "Two souls stand at the boundary between light and dark, each choosing to "
                "carry a part of the other. The Sineater opens themselves to carry the weight "
                "of the Sinner's corruption, and the bond is sealed."
            ),
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": (
                "world.magic.services.soul_tether.accept_soul_tether_via_session"
            ),
            "flow": None,
            "hedge_accessible": False,
            "glimpse_eligible": False,
            "participation_rule": ParticipationRule.BILATERAL,
            "min_participants": 2,
            "max_participants": 2,
            "input_schema": {
                "fields": [
                    {
                        "name": "resonance_id",
                        "label": "Resonance",
                        "type": "resonance_picker",
                        "required": True,
                        "scope": "owned_by_caller",
                        "help": "The resonance that will channel the bond.",
                    },
                ],
                "participant_fields": [
                    {
                        "name": "soul_tether_role",
                        "label": "Your Role",
                        "type": "soul_tether_role_picker",
                        "required": True,
                        "help": "Choose SINNER (Abyssal-aligned) or SINEATER (Celestial/Primal).",
                    },
                ],
            },
        },
        name="accept_soul_tether",
    )
    rescue_ritual = authored_or_sample(
        Ritual,
        {
            "description": (
                "A Sineater pulls their Sinner back from the brink of Subsumption. "
                "Requires the Sinner to be at corruption stage 3 or higher."
            ),
            "narrative_prose": (
                "The Sineater reaches through the bond between them, anchoring the Sinner's "
                "soul and drawing the worst of the corruption into themselves. It is costly, "
                "painful work — but it keeps the Sinner from being lost entirely."
            ),
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": "world.magic.services.soul_tether.perform_soul_tether_rescue",
            "flow": None,
            "hedge_accessible": False,
            "glimpse_eligible": False,
        },
        name="soul_tether_rescue",
    )

    return SoulTetherContent(
        strain_template=strain_template,
        active_template=active_template,
        redirect_trigger_def=redirect_trigger_def,
        stage_advance_trigger_def=stage_advance_trigger_def,
        accept_ritual=accept_ritual,
        rescue_ritual=rescue_ritual,
    )


def wire_covenant_lifecycle_rituals() -> object:
    """Idempotent seed for the covenant/org lifecycle Ritual rows (#2114).

    Without this, the fully-built formation/induction/banner-call/mentor-bond
    session machinery is unreachable — the Ritual rows that ``ritual draft``
    resolves by name exist only in test factories.

    Creates (get_or_create on name):
    - "Covenant Formation" Ritual — create_covenant_via_session (DURANCE/BATTLE)
    - "Covenant Induction" Ritual — induct_member_via_session
    - "Call the Banners" Ritual — rise_battle_covenant_via_session
    - "Mentor's Vow" Ritual — establish_mentor_bond_via_session
    - "Renew the Oath" Ritual — perform_covenant_rite (via ``wire_covenant_rite_content()``,
      NOT the bare ``RenewTheOathRitualFactory()`` — ``perform_covenant_rite`` reads
      ``session.ritual.covenant_rite``, a required OneToOne sidecar the bare Ritual
      factory does not create; ``wire_covenant_rite_content()`` is the existing,
      already-idempotent helper that creates the Ritual + CovenantRite sidecar +
      role/level-band stat packages together, and was — like every ritual here —
      previously called only from tests. Using the bare factory would seed a
      Ritual that crashes on fire.)
    - "Organization Induction" Ritual — induct_organization_member_via_session

    Also resets the ``MentorBondConfig`` singleton (pk=1) to its authored
    defaults via ``seed_mentor_bond_defaults()`` — that helper intentionally
    uses ``update_or_create`` (pre-launch authored tuning knobs, not
    player-editable content), unlike the Ritual rows above which preserve
    staff edits across re-runs.

    Every Ritual row here is content-repo-owned (#2698) — each is looked up
    (or, under ``SEED_SAMPLE_CONTENT``, invented with the same shape the
    corresponding ``*RitualFactory`` authors for tests) rather than created
    unconditionally. ``seed_mentor_bond_defaults()`` stays unconditional — its
    ``MentorBondConfig`` singleton is out of scope for #2698.

    Returns a ``CovenantLifecycleContent`` dataclass with references to all
    created rows (a Ritual field is ``None`` when its content isn't authored
    and sample content is off). Safe to call multiple times — does not
    create duplicates.
    """
    from dataclasses import dataclass

    from world.covenants.factories import seed_mentor_bond_defaults, wire_covenant_rite_content
    from world.seeds.sample_content import authored_or_sample

    @dataclass(frozen=True)
    class CovenantLifecycleContent:
        formation_ritual: object
        induction_ritual: object
        banner_call_ritual: object
        mentors_vow_ritual: object
        renew_the_oath_ritual: object
        covenant_rite: object
        org_induction_ritual: object
        mentor_bond_config: object

    formation = authored_or_sample(
        Ritual,
        {
            "description": "Bind multiple souls in a sworn magical covenant.",
            "narrative_prose": "Three or more swear an oath of magical bond...",
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": "world.covenants.services.create_covenant_via_session",
            "flow": None,
            "participation_rule": ParticipationRule.FORMATION,
            "input_schema": {
                "fields": [
                    {
                        "name": "name",
                        "type": "text",
                        "label": "Covenant name",
                        "required": True,
                    },
                    {
                        "name": "covenant_type",
                        "type": "select",
                        "options": [CovenantType.DURANCE.value, CovenantType.BATTLE.value],
                        "required": True,
                    },
                    {
                        "name": "battle_binding",
                        "type": "select",
                        "options": ["standing", "campaign"],
                        "depends_on": "covenant_type",
                        "show_if": {"covenant_type": CovenantType.BATTLE.value},
                        "required": False,
                    },
                    {"name": "sworn_objective", "type": "textarea", "required": True},
                    {
                        "name": "invitees",
                        "type": "character_search",
                        "multi": True,
                        "min": 1,
                        "required": True,
                    },
                ],
                "participant_fields": [
                    {
                        "name": "chosen_covenant_role",
                        "type": "covenant_role_picker",
                        "depends_on": "covenant_type",
                        "emits_reference": "COVENANT_ROLE",
                        "required": True,
                    },
                ],
            },
        },
        name="Covenant Formation",
    )
    induction = authored_or_sample(
        Ritual,
        {
            "description": "Welcome a new member into an existing covenant.",
            "narrative_prose": "An existing covenant inducts a new member...",
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": "world.covenants.services.induct_member_via_session",
            "draft_validator_path": "world.covenants.services.assert_initiator_can_induct",
            "flow": None,
            "participation_rule": ParticipationRule.INDUCTION,
            "input_schema": {
                "fields": [
                    {
                        "name": "target_covenant",
                        "type": "covenant_picker",
                        "filter": "initiator_active_memberships",
                        "required": True,
                    },
                    {
                        "name": "candidate",
                        "type": "character_search",
                        "multi": False,
                        "required": True,
                    },
                    {
                        "name": "standing",
                        "type": "select",
                        "options": ["core", "minor"],
                        "required": False,
                    },
                ],
                "participant_fields": [
                    {
                        "name": "chosen_covenant_role",
                        "type": "covenant_role_picker",
                        "depends_on": "session.target_covenant.covenant_type",
                        "applies_to": "candidate_only",
                        "emits_reference": "COVENANT_ROLE",
                        "required": True,
                    },
                ],
            },
        },
        name="Covenant Induction",
    )
    banner_call = authored_or_sample(
        Ritual,
        {
            "description": "Raise a dormant standing battle covenant back to war.",
            "narrative_prose": (
                "The banners are unfurled and the oath is sworn anew: war is declared "
                "and the covenant rises to defend its own."
            ),
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": "world.covenants.services.rise_battle_covenant_via_session",
            "flow": None,
            "participation_rule": ParticipationRule.FORMATION,
            "input_schema": {
                "fields": [
                    {
                        "name": "target_covenant",
                        "type": "covenant_picker",
                        "filter": "initiator_dormant_standing_battle_memberships",
                        "required": True,
                    },
                    {"name": "declaration", "type": "textarea", "required": True},
                    {
                        "name": "invitees",
                        "type": "character_search",
                        "multi": True,
                        "min": 1,
                        "required": True,
                    },
                ],
            },
        },
        name="Call the Banners",
    )
    mentors_vow = authored_or_sample(
        Ritual,
        {
            "description": (
                "A bilateral vow between two covenant members — one within the covenant's "
                "level band, one outside it — to bridge the gap between their paths."
            ),
            "narrative_prose": (
                "Two souls stand at the threshold: one a seasoned member of the covenant, "
                "one who walks a different road. They speak the Vow aloud before the "
                "covenant's power, binding themselves to each other's journey until the "
                "gap is bridged."
            ),
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": "world.covenants.services.establish_mentor_bond_via_session",
            "flow": None,
            "participation_rule": ParticipationRule.BILATERAL,
            "input_schema": {
                "fields": [
                    {
                        "name": "target_covenant",
                        "type": "covenant_picker",
                        "filter": "initiator_active_memberships",
                        "required": True,
                    },
                    {
                        "name": "partner",
                        "type": "character_search",
                        "multi": False,
                        "required": True,
                    },
                ],
                "participant_fields": [
                    {
                        "name": "role",
                        "type": "hidden",
                        "description": ("mentor or sidekick — set automatically by the ritual."),
                        "required": True,
                    },
                ],
            },
        },
        name="Mentor's Vow",
    )
    covenant_rite = wire_covenant_rite_content()
    org_induction = authored_or_sample(
        Ritual,
        {
            "description": "Formally induct a new member into a non-Covenant organization.",
            "narrative_prose": "A ranking member leads the rite that welcomes a new member in.",
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": (
                "world.societies.membership_services.induct_organization_member_via_session"
            ),
            "draft_validator_path": (
                "world.societies.membership_services.assert_initiator_can_lead_org_ritual"
            ),
            "flow": None,
            "participation_rule": ParticipationRule.BILATERAL,
            "min_participants": 2,
            "max_participants": 2,
            "input_schema": {"fields": [], "participant_fields": []},
        },
        name="Organization Induction",
    )
    mentor_bond_config = seed_mentor_bond_defaults()

    return CovenantLifecycleContent(
        formation_ritual=formation,
        induction_ritual=induction,
        banner_call_ritual=banner_call,
        mentors_vow_ritual=mentors_vow,
        renew_the_oath_ritual=covenant_rite.ritual if covenant_rite is not None else None,
        covenant_rite=covenant_rite,
        org_induction_ritual=org_induction,
        mentor_bond_config=mentor_bond_config,
    )


def wire_fall_redemption_content() -> object:
    """Idempotent seed for the Fall/Redemption Ritual + config (#1583).

    Without this, the Fall/Redemption conversion ceremony is unreachable —
    the Ritual row that ``ritual draft`` resolves by name does not exist.

    Creates (get_or_create on name):
    - ``FallRedemptionConfig`` singleton (pk=1) (non-conversion tuning; the six
      per-pair conversion multipliers are seeded by ``_seed_affinity_interactions``).
    - "Ritual of Falling" Ritual — SERVICE dispatch to
      ``world.magic.services.fall_redemption.perform_fall``.

    Also seeds example ``CompromiseActType`` and ``ResonanceConversion``
    rows against one authored Resonance per affinity, skipping gracefully when
    the content repo has authored none. It never mints one (#2967).

    Returns a simple namespace with the created objects.
    """
    from types import SimpleNamespace

    from world.magic.models import (
        Affinity,
        CompromiseActType,
        FallRedemptionConfig,
        ResonanceConversion,
    )
    from world.magic.seeds_resonance import reference_resonance
    from world.seeds.sample_content import authored_or_sample

    # Pure config: a pk=1 singleton of tuning multipliers, seeder-owned. It was
    # briefly gated behind SEED_SAMPLE_CONTENT while it sat in CONTENT_MODELS;
    # #2698 de-registered it (a "pk" natural key carries no content identity, so
    # its exported fixture could never load back), so it seeds unconditionally
    # again — a flag-off press must leave the game with Fall/Redemption tuning.
    config, _ = FallRedemptionConfig.objects.get_or_create(pk=1)

    # The Fall/Redemption ritual — content-repo-owned (#2698).
    fall_ritual = authored_or_sample(
        Ritual,
        {
            "description": (
                "The irreversible ceremony of Fall or Redemption — converting "
                "all resonance and threads to a new affinity. Falling grants "
                "power; Redemption is lossy."
            ),
            "narrative_prose": (
                "The character stands at the threshold of transformation. "
                "Every compromise, every drift, every choice has led here. "
                "The resonance shifts, threads realign, and the soul is "
                "remade in a new image."
            ),
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": "world.magic.services.fall_redemption.perform_fall",
            "flow": None,
            "hedge_accessible": False,
            "glimpse_eligible": False,
        },
        name="Ritual of Falling",
    )

    # Seed example CompromiseActType rows (self-contained — only if
    # the canonical Affinities exist, and only their own Resonances/
    # CompromiseActType/ResonanceConversion rows are content-repo-owned #2698)
    compromise_types = []
    try:
        celestial_affinity = Affinity.objects.get_celestial_affinity()
        primal_affinity = Affinity.objects.get_primal_affinity()
        abyssal_affinity = Affinity.objects.get_abyssal_affinity()
    except AffinityNotConfigured:
        celestial_affinity = primal_affinity = abyssal_affinity = None

    if celestial_affinity is not None:
        # One authored resonance per affinity to hang the examples off. This used
        # to name "Bene"/"Praedari"/"Dissolution" and authored_or_sample them into
        # existence -- two canonical names minted with whatever affinity this
        # function happened to assert (Praedari is Abyssal, not Primal) plus one
        # wholly invented (#2967). Following an existing example row keeps a
        # re-press from seeding a second set beside the first.
        cele_res = reference_resonance(
            CompromiseActType.objects.filter(target_resonance__affinity=celestial_affinity),
            resonance_field="target_resonance",
            affinity=celestial_affinity,
        )
        primal_res = reference_resonance(
            CompromiseActType.objects.filter(target_resonance__affinity=primal_affinity),
            resonance_field="target_resonance",
            affinity=primal_affinity,
        )
        abyssal_res = reference_resonance(
            CompromiseActType.objects.filter(target_resonance__affinity=abyssal_affinity),
            resonance_field="target_resonance",
            affinity=abyssal_affinity,
        )

        if cele_res is not None and primal_res is not None and abyssal_res is not None:
            # Example compromise act types
            for name, resonance, amount, is_cruelty in [
                ("Combat Kill", primal_res, 10, False),
                ("Pragmatic Choice", primal_res, 15, False),
                ("Torture", abyssal_res, 25, True),
                ("Malicious Harm", abyssal_res, 20, True),
            ]:
                act_type = authored_or_sample(
                    CompromiseActType,
                    {
                        "target_resonance": resonance,
                        "amount": amount,
                        "is_cruelty": is_cruelty,
                        "description": f"Grants {amount} {resonance.name} resonance.",
                    },
                    name=name,
                )
                if act_type is not None:
                    compromise_types.append(act_type)

            # Example ResonanceConversion mappings
            for source_res, target_affinity, target_res in [
                (cele_res, primal_affinity, primal_res),
                (cele_res, abyssal_affinity, abyssal_res),
                (primal_res, abyssal_affinity, abyssal_res),
                (primal_res, celestial_affinity, cele_res),
                (abyssal_res, primal_affinity, primal_res),
                (abyssal_res, celestial_affinity, cele_res),
            ]:
                authored_or_sample(
                    ResonanceConversion,
                    {"target_resonance": target_res},
                    source_resonance=source_res,
                    target_affinity=target_affinity,
                )

    return SimpleNamespace(
        config=config,
        fall_ritual=fall_ritual,
        compromise_types=compromise_types,
    )


def wire_ghost_tutor_content() -> object:
    """Idempotent seed for the ghost-tutor summoning Ritual (#2460).

    Without this, the summoning ritual that ``ritual draft`` resolves by
    name does not exist — a character with an orphaned tradition has no
    in-game way to summon a ghostly tutor.

    Creates (get_or_create on name):
    - "Summon Ghostly Tutor" Ritual — SERVICE dispatch to
      ``world.magic.services.ghost_tutor.summon_ghost_tutor``.

    Component requirements (the book/relic consumed on summoning) and
    site-property gating (Great Archive / Shroudwatch) are content-authorable;
    this seed creates a framework-proving placeholder with no components
    and no site gate. Staff add real components + site in admin.

    Returns the Ritual instance, or ``None`` when it isn't authored in the
    content repo and ``SEED_SAMPLE_CONTENT`` is off (#2698).
    """
    from world.magic.constants import RitualExecutionKind
    from world.magic.models import Ritual
    from world.seeds.sample_content import authored_or_sample

    return authored_or_sample(
        Ritual,
        {
            "description": (
                "Summon the ghostly tutor of an orphaned tradition. The tutor's "
                "knowledge becomes available through the Academy's training. "
                "PLACEHOLDER — real ritual prose is content-authorable."
            ),
            "narrative_prose": (
                "The summoner speaks the old words over the text, and the air "
                "thickens with the presence of one who walked this path before "
                "the Vanishing."
            ),
            "execution_kind": RitualExecutionKind.SERVICE,
            "service_function_path": "world.magic.services.ghost_tutor.summon_ghost_tutor",
            "flow": None,
            "hedge_accessible": False,
            "glimpse_eligible": False,
            "input_schema": {
                "fields": [
                    {
                        "name": "tradition_id",
                        "label": "Tradition",
                        "type": "number",
                        "required": True,
                    }
                ]
            },
        },
        name="Summon Ghostly Tutor",
    )


def _seed_corruption_twists_for_resonance(resonance: Any, twist_category: Any) -> None:
    """Seed CORRUPTION_TWIST MagicalAlterationTemplate rows for one resonance.

    Creates 2 twist templates per stage (2, 3, 4), each backed by an authored
    ConditionTemplate, skipping already-existing rows (twist factories create
    new rows each call, so the pre-check prevents duplication on re-runs).

    Args:
        resonance: The Resonance to hang twists off of.
        twist_category: The shared ConditionCategory for twist ConditionTemplates.
    """
    from world.conditions.constants import DurationType
    from world.conditions.models import ConditionTemplate
    from world.seeds.sample_content import authored_or_sample

    for stage in (2, 3, 4):
        existing = MagicalAlterationTemplate.objects.filter(
            kind=AlterationKind.CORRUPTION_TWIST,
            resonance=resonance,
            stage_threshold=stage,
        ).count()
        for i in range(max(0, 2 - existing)):
            twist_condition = authored_or_sample(
                ConditionTemplate,
                {
                    "category": twist_category,
                    "description": "Test condition",
                    "default_duration_type": DurationType.ROUNDS,
                    "default_duration_value": 3,
                    "max_stacks": 1,
                    "can_be_dispelled": True,
                },
                name=f"{resonance.name} Corruption Twist S{stage}-{i}",
            )
            if twist_condition is None:
                continue
            CorruptionTwistTemplateFactory(
                condition_template=twist_condition,
                origin_resonance=resonance,
                resonance=resonance,
                origin_affinity=resonance.affinity,
                stage_threshold=stage,
                kind=AlterationKind.CORRUPTION_TWIST,
            )


def author_reference_corruption_content() -> None:
    """Seed 1 Primal + 1 Abyssal reference Corruption content set.

    Picks one authored Primal and one authored Abyssal Resonance — whichever
    sorts first in each affinity — and for each:
    - one per-resonance Corruption ConditionTemplate with 5 stages
    - 6 CORRUPTION_TWIST MagicalAlterationTemplate rows (stages 2, 3, 4 × 2)

    Idempotent: safe to call repeatedly.  CorruptionConditionTemplateFactory
    uses django_get_or_create on corruption_resonance; twist factories create
    new rows each time, so the twist-exists check below prevents duplication.

    **Names no resonance (#2967).** This used to name "Wild Hunt" (Primal) and
    "Web of Spiders" (Abyssal) and ``authored_or_sample`` them into existence,
    so two invented resonances plus their "Corrupted by …" templates shipped
    back out of the next content export as if a human had authored them. The
    canonical set is the 24 Latin-ish resonances in the content repo; this seed
    now attaches its reference content to two of *those* and skips when the
    affinity has none authored.

    The per-resonance Corruption ``ConditionTemplate`` (+ its 5 stages) and
    the per-twist ``ConditionTemplate`` are ALSO content-repo-owned (#2698,
    ``conditions.ConditionTemplate``/``conditions.ConditionStage``) — each is
    looked up first and only invented under ``SEED_SAMPLE_CONTENT``, mirroring
    ``authored_or_sample`` but keyed through the existing factories (which
    author the full abyssal/primal-aware stage shape) rather than a bare
    ``.create()``. A missing corruption template skips only that template
    (the resonance's twists are independent decoration and still seed); a
    missing twist condition skips that one twist row (its
    ``MagicalAlterationTemplate`` — out of scope for #2698 — has nothing to
    attach to without it).
    """
    from world.conditions.models import ConditionCategory, ConditionTemplate
    from world.magic.seeds_resonance import reference_resonance
    from world.seeds.sample_content import authored_or_sample, sample_content_enabled

    primal_affinity = authored_or_sample(Affinity, {}, name="Primal")
    abyssal_affinity = authored_or_sample(Affinity, {}, name="Abyssal")
    if primal_affinity is None or abyssal_affinity is None:
        return
    # Follow whichever resonance already carries this affinity's reference
    # Corruption template, so a re-press after the catalog grew doesn't author a
    # second set beside the first.
    reference_resonances = [
        resonance
        for resonance in (
            reference_resonance(
                ConditionTemplate.objects.filter(corruption_resonance__affinity=affinity).exclude(
                    corruption_resonance=None
                ),
                resonance_field="corruption_resonance",
                affinity=affinity,
            )
            for affinity in (primal_affinity, abyssal_affinity)
        )
        if resonance is not None
    ]
    if not reference_resonances:
        logger.warning(
            "No authored Primal or Abyssal Resonance to hang reference Corruption "
            "content off. Author the canonical resonances in the content repo and "
            "re-press the Big Button (see #2967)."
        )
        return

    # Shared category for the per-twist ConditionTemplates (deterministic name so
    # the content repo has something stable to author against, unlike the bare
    # ConditionTemplateFactory()'s auto-sequenced "Condition N" default).
    twist_category = authored_or_sample(
        ConditionCategory,
        {"description": "Corruption twist alteration markers."},
        name="Corruption Twist",
    )

    for resonance in reference_resonances:
        # ConditionTemplate — looked up by corruption_resonance; only the
        # elaborate abyssal/primal-aware factory invention path is gated
        # (django_get_or_create on the factory means a lookup hit is free).
        if (
            sample_content_enabled()
            or ConditionTemplate.objects.filter(corruption_resonance=resonance).exists()
        ):
            CorruptionConditionTemplateFactory(corruption_resonance=resonance)
        else:
            logger.warning(
                "ConditionTemplate matching {'corruption_resonance': %r} is not in "
                "the content repo. Skipping. Author the row in the content repo and "
                "re-press the Big Button, or set ARXII_SEED_SAMPLE_CONTENT=1 to have "
                "the seeder invent a sample one (see #2698).",
                resonance.name,
            )

        # CORRUPTION_TWIST templates — 2 per stage 2/3/4
        if twist_category is not None:
            _seed_corruption_twists_for_resonance(resonance, twist_category)


class CharacterRitualKnowledgeFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterRitualKnowledge."""

    class Meta:
        model = CharacterRitualKnowledge
        django_get_or_create = ("roster_entry", "ritual")

    roster_entry = factory.SubFactory(RosterEntryFactory)
    ritual = factory.SubFactory(RitualFactory)
    learned_from = None


class RitualSessionFactory(factory.django.DjangoModelFactory):
    """Factory for RitualSession — transient coordination row for multi-participant rituals."""

    class Meta:
        model = "arxii.RitualSession"

    ritual = factory.SubFactory(RitualFactory)
    initiator = factory.SubFactory(CharacterSheetFactory)
    proposed_terms = ""
    session_kwargs = factory.LazyFunction(dict)
    expires_at = factory.LazyFunction(lambda: datetime.now(UTC) + timedelta(hours=1))


class RitualSessionParticipantFactory(factory.django.DjangoModelFactory):
    """Factory for RitualSessionParticipant."""

    class Meta:
        model = "arxii.RitualSessionParticipant"

    session = factory.SubFactory(RitualSessionFactory)
    character_sheet = factory.SubFactory(CharacterSheetFactory)
    state = "INVITED"
    participant_kwargs = factory.LazyFunction(dict)


class RitualSessionCovenantRefFactory(factory.django.DjangoModelFactory):
    """Reference of kind=COVENANT (session-level)."""

    class Meta:
        model = "arxii.RitualSessionReference"

    session = factory.SubFactory(RitualSessionFactory)
    participant = None
    kind = "COVENANT"
    ref_covenant = factory.SubFactory(CovenantFactory)
    ref_covenant_role = None


class RitualSessionCovenantRoleRefFactory(factory.django.DjangoModelFactory):
    """Reference of kind=COVENANT_ROLE (typically participant-level)."""

    class Meta:
        model = "arxii.RitualSessionReference"

    session = factory.SubFactory(RitualSessionFactory)
    participant = factory.SubFactory(RitualSessionParticipantFactory)
    kind = "COVENANT_ROLE"
    ref_covenant = None
    ref_covenant_role = factory.SubFactory(CovenantRoleFactory)


class CovenantFormationRitualFactory(factory.django.DjangoModelFactory):
    """Factory for the covenant formation ritual.

    Per project rule "no data migrations for game content": this factory is
    the single source for the formation ritual definition, used by tests and
    (eventually) by an authoring UI surfacing sane defaults. It is NOT
    seeded via Django data migrations.
    """

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "Covenant Formation"
    description = "Bind multiple souls in a sworn magical covenant."
    narrative_prose = "Three or more swear an oath of magical bond..."
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.covenants.services.create_covenant_via_session"
    flow = None
    participation_rule = ParticipationRule.FORMATION
    input_schema = factory.LazyFunction(
        lambda: {
            "fields": [
                {"name": "name", "type": "text", "label": "Covenant name", "required": True},
                {
                    "name": "covenant_type",
                    "type": "select",
                    "options": [CovenantType.DURANCE.value, CovenantType.BATTLE.value],
                    "required": True,
                },
                {
                    "name": "battle_binding",
                    "type": "select",
                    "options": ["standing", "campaign"],
                    "depends_on": "covenant_type",
                    "show_if": {"covenant_type": CovenantType.BATTLE.value},
                    "required": False,
                },
                {"name": "sworn_objective", "type": "textarea", "required": True},
                {
                    "name": "invitees",
                    "type": "character_search",
                    "multi": True,
                    "min": 1,
                    "required": True,
                },
            ],
            "participant_fields": [
                {
                    "name": "chosen_covenant_role",
                    "type": "covenant_role_picker",
                    "depends_on": "covenant_type",
                    "emits_reference": "COVENANT_ROLE",
                    "required": True,
                },
            ],
        }
    )


class CovenantInductionRitualFactory(factory.django.DjangoModelFactory):
    """Factory for the covenant induction ritual."""

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "Covenant Induction"
    description = "Welcome a new member into an existing covenant."
    narrative_prose = "An existing covenant inducts a new member..."
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.covenants.services.induct_member_via_session"
    draft_validator_path = "world.covenants.services.assert_initiator_can_induct"
    flow = None
    participation_rule = ParticipationRule.INDUCTION
    input_schema = factory.LazyFunction(
        lambda: {
            "fields": [
                {
                    "name": "target_covenant",
                    "type": "covenant_picker",
                    "filter": "initiator_active_memberships",
                    "required": True,
                },
                {
                    "name": "candidate",
                    "type": "character_search",
                    "multi": False,
                    "required": True,
                },
            ],
            "participant_fields": [
                {
                    "name": "chosen_covenant_role",
                    "type": "covenant_role_picker",
                    "depends_on": "session.target_covenant.covenant_type",
                    "applies_to": "candidate_only",
                    "emits_reference": "COVENANT_ROLE",
                    "required": True,
                },
            ],
        }
    )


class OrganizationInductionRitualFactory(factory.django.DjangoModelFactory):
    """Factory for the generic (non-Covenant) organization induction ritual (#1868).

    BILATERAL, not INDUCTION like Covenant Induction: generic org membership has no
    role to choose (join_organization assigns the base rank automatically), so there's
    no need for a candidate-carries-a-role-reference disambiguation trick — the sole
    non-initiator ACCEPTED participant is unambiguously the candidate.
    """

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "Organization Induction"
    description = "Formally induct a new member into a non-Covenant organization."
    narrative_prose = "A ranking member leads the rite that welcomes a new member in."
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = (
        "world.societies.membership_services.induct_organization_member_via_session"
    )
    draft_validator_path = (
        "world.societies.membership_services.assert_initiator_can_lead_org_ritual"
    )
    flow = None
    participation_rule = ParticipationRule.BILATERAL
    min_participants = 2
    max_participants = 2
    input_schema = factory.LazyFunction(lambda: {"fields": [], "participant_fields": []})


class RenewTheOathRitualFactory(factory.django.DjangoModelFactory):
    """Seed factory for the canonical 'Renew the Oath' covenant rite ritual.

    SERVICE-dispatched (invokes perform_covenant_rite). Multi-participant via
    FORMATION participation rule (≥2 accepts required). Uses django_get_or_create
    so repeated calls in tests and seed scripts return the same row.
    """

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "Renew the Oath"
    description = (
        "A covenant rite performed by engaged members in the heat of battle. "
        "By reaffirming their sacred oath together, participants renew the bond "
        "that grants them supernatural resolve."
    )
    narrative_prose = (
        "The members of the covenant gather, voices joined in the words they swore at "
        "formation. The oath-magic stirs between them, recognising the bond that was "
        "forged in blood and will. As the last word falls, a wave of clarity and "
        "purpose settles over each participant — Oathbound Resolve, the covenant's gift "
        "to those who honour its demands."
    )
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.covenants.services.perform_covenant_rite"
    flow = None
    participation_rule = ParticipationRule.FORMATION


class BattleCovenantRiseRitualFactory(factory.django.DjangoModelFactory):
    """Factory for the 'call the banners' battle-covenant rise ritual (Slice E)."""

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "Call the Banners"
    description = "Raise a dormant standing battle covenant back to war."
    narrative_prose = (
        "The banners are unfurled and the oath is sworn anew: war is declared "
        "and the covenant rises to defend its own."
    )
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.covenants.services.rise_battle_covenant_via_session"
    flow = None
    participation_rule = ParticipationRule.FORMATION
    input_schema = factory.LazyFunction(
        lambda: {
            "fields": [
                {
                    "name": "target_covenant",
                    "type": "covenant_picker",
                    "filter": "initiator_dormant_standing_battle_memberships",
                    "required": True,
                },
                {"name": "declaration", "type": "textarea", "required": True},
                {
                    "name": "invitees",
                    "type": "character_search",
                    "multi": True,
                    "min": 1,
                    "required": True,
                },
            ],
        }
    )


class MentorsVowRitualFactory(factory.django.DjangoModelFactory):
    """Seed factory for the Mentor's Vow bilateral ritual (#1165).

    SERVICE-dispatched; invokes establish_mentor_bond_via_session. Exactly two
    participants required (BILATERAL): the initiator (mentor) and one invitee
    (sidekick). Uses django_get_or_create so repeated calls in tests and seed
    scripts return the same row.
    """

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "Mentor's Vow"
    description = (
        "A bilateral vow between two covenant members — one within the covenant's "
        "level band, one outside it — to bridge the gap between their paths."
    )
    narrative_prose = (
        "Two souls stand at the threshold: one a seasoned member of the covenant, "
        "one who walks a different road. They speak the Vow aloud before the covenant's "
        "power, binding themselves to each other's journey until the gap is bridged."
    )
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.covenants.services.establish_mentor_bond_via_session"
    flow = None
    participation_rule = ParticipationRule.BILATERAL
    input_schema = factory.LazyFunction(
        lambda: {
            "fields": [
                {
                    "name": "target_covenant",
                    "type": "covenant_picker",
                    "filter": "initiator_active_memberships",
                    "required": True,
                },
                {
                    "name": "partner",
                    "type": "character_search",
                    "multi": False,
                    "required": True,
                },
            ],
            "participant_fields": [
                {
                    "name": "role",
                    "type": "hidden",
                    "description": "mentor or sidekick — set automatically by the ritual.",
                    "required": True,
                },
            ],
        }
    )


# =============================================================================
# Issue #526: Scar-gated MOVED trigger authored content
# =============================================================================


def _build_scar_escalation_flow(escalation_condition_name: str) -> object:
    """Build (or reuse) a FlowDefinition that applies a named escalation condition.

    One CALL_SERVICE_FUNCTION step calls
    ``world.conditions.services.apply_condition_by_name`` with the condition name.
    Idempotent: get_or_create on flow name; skips step creation if steps already exist.
    """
    from flows.consts import FlowActionChoices
    from flows.factories import FlowStepDefinitionFactory
    from flows.models import FlowDefinition

    flow_name = f"scar_escalation_{escalation_condition_name}"
    flow, _ = FlowDefinition.objects.get_or_create(name=flow_name)
    if not flow.steps.exists():
        FlowStepDefinitionFactory(
            flow=flow,
            action=FlowActionChoices.CALL_SERVICE_FUNCTION,
            variable_name="world.conditions.services.apply_condition_by_name",
            parameters={
                "payload": _PAYLOAD_PARAM,
                "condition_name": escalation_condition_name,
            },
        )
    return flow


def wire_scar_escalation_trigger(
    scar_template: object,
    escalation_template: object,
    *,
    hostile_affinity_name: str,
) -> object:
    """Link a MOVED TriggerDefinition to a scar ConditionTemplate.

    Creates (idempotent):
    - FlowDefinition: one CALL_SERVICE_FUNCTION step → apply_condition_by_name
    - TriggerDefinition: event_name=MOVED, filter on destination.dominant_affinity.name

    Adds the TriggerDefinition to ``scar_template.reactive_triggers`` (M2M add is idempotent).

    Args:
        scar_template: The scar ConditionTemplate that bears the trigger.
        escalation_template: The ConditionTemplate to apply on entry.
        hostile_affinity_name: Affinity name that triggers escalation
            (e.g. ``"Celestial"`` for an Abyssal scar — pair #4 in the 9-cell table).

    Returns:
        The TriggerDefinition that was created or retrieved.
    """
    from flows.constants import EventName
    from flows.models.triggers import TriggerDefinition

    escalation_name = escalation_template.name  # type: ignore[union-attr]
    flow = _build_scar_escalation_flow(escalation_name)

    trigger_name = f"scar_moved_{scar_template.name}_{hostile_affinity_name.lower()}"  # type: ignore[union-attr]
    filter_condition = {
        "path": "destination.dominant_affinity.name",
        "op": "==",
        "value": hostile_affinity_name,
    }
    trigger_def, _ = TriggerDefinition.objects.get_or_create(
        name=trigger_name,
        defaults={
            "event_name": EventName.MOVED,
            "flow_definition": flow,
            "base_filter_condition": filter_condition,
        },
    )

    scar_template.reactive_triggers.add(trigger_def)  # type: ignore[union-attr]
    return trigger_def


class TechniqueBudgetConfigFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = TechniqueBudgetConfig
        django_get_or_create = ("pk",)

    pk = 1


class AuraPowerConfigFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = AuraPowerConfig
        django_get_or_create = ("pk",)

    pk = 1
    affinity_alignment_bonus = 0
    resonance_standing_bonus = 0


class StandingCapBandFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = StandingCapBand
        django_get_or_create = ("min_level",)

    min_level = 1
    cap = 50
    mode = "HARD"
    diminish_pct = 0


class TechniqueTierBudgetFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = TechniqueTierBudget
        django_get_or_create = ("tier",)

    tier = 1
    power_budget = 20
    representative_level = 1
    label = factory.LazyAttribute(lambda o: f"Tier {o.tier}")


def ensure_audere_majora_threshold(
    *,
    boundary_level: int = 5,
    target_stage: int = PathStage.PUISSANT,
    requires_active_audere: bool = True,
) -> AudereMajoraThreshold:
    """Threshold row with PLACEHOLDER ceremony text (real text is DB-authored only).

    Idempotent: if a threshold at boundary_level already exists, returns it without
    creating new IntensityTier / ConditionStage rows as side-effects.
    """
    existing = AudereMajoraThreshold.objects.filter(boundary_level=boundary_level).first()
    if existing is not None:
        return existing

    from world.conditions.factories import ConditionStageFactory

    minimum_intensity_tier = IntensityTierFactory()
    minimum_warp_stage = ConditionStageFactory()
    return AudereMajoraThreshold.objects.create(
        boundary_level=boundary_level,
        target_stage=target_stage,
        minimum_intensity_tier=minimum_intensity_tier,
        minimum_warp_stage=minimum_warp_stage,
        requires_active_audere=requires_active_audere,
        vision_text="[PLACEHOLDER VISION — real text is authored in the DB]",
        manifestation_text="[PLACEHOLDER MANIFESTATION — real text is authored in the DB]",
        magnitude=RenownMagnitude.HIGH,
        risk=RenownRisk.HIGH,
        reach=RenownReach.REGIONAL,
        deed_title="",
    )


# =============================================================================
# Progression Dashboard (#536) — MagicProgressionMilestone factory
# =============================================================================


class MagicProgressionMilestoneFactory(factory.django.DjangoModelFactory):
    """Factory for MagicProgressionMilestone — authored stage/kind → CodexEntry join."""

    class Meta:
        model = MagicProgressionMilestone
        django_get_or_create = ("stage", "kind")

    stage = PathStage.POTENTIAL
    kind = MagicMilestoneKind.THREAD_WEAVING
    codex_entry = factory.SubFactory("world.codex.factories.CodexEntryFactory")
    sort_order = 0


def seed_magic_progression(prospect_paths: Any = None):
    """Idempotent seed for the magic progression dashboard.

    Authors the codex category/subject, 11 CodexEntry rows, 14
    MagicProgressionMilestone rows ((stage, kind) unique), and PathCodexGrant
    rows for every active Prospect path (or ``prospect_paths`` if given).

    Doubles as integration-test setUp and staff/new-player seed data; safe to
    call repeatedly. Both entry copy (name, summary, lore_content, is_public)
    AND milestone fields (route_name, sort_order, codex_entry) re-apply on
    re-seed via update_or_create (idmapper-safe; loaddata would not update).
    """
    from world.classes.models import Path, PathStage
    from world.codex.factories import (
        CodexCategoryFactory,
        CodexSubjectFactory,
        PathCodexGrantFactory,
    )
    from world.codex.models import CodexEntry
    from world.magic.constants import MagicMilestoneKind as K
    from world.magic.models import MagicProgressionMilestone

    category = CodexCategoryFactory(name="Magic")
    subject = CodexSubjectFactory(category=category, parent=None, name="The Mage's Journey")

    # entry_key -> (name, is_public, summary, lore_content)
    ENTRIES = {
        "resonance": (
            "Your Resonance",
            True,
            "Every mage carries a resonance — the signature of their magic."
            " Discovering yours is the first step.",
            "A resonance is the elemental and emotional signature"
            " that colours a mage's every working.",
        ),
        "threads": (
            "Weaving Threads",
            False,
            "Threads bind your magic to people, places, and ideas, deepening what you can affect.",
            "Thread-weaving is the craft of tying a working to a target"
            " so its power deepens over time.",
        ),
        "motif": (
            "Your Motif",
            True,
            "Your motif is the personal aesthetic your magic wears"
            " — how your power looks and feels.",
            "A motif is the through-line of a mage's self-expression,"
            " the consistent style of their workings.",
        ),
        "techniques": (
            "Developing Techniques",
            False,
            "Techniques are the shaped workings you develop and refine over a magical career.",
            "Where a starter technique is a first spark, a developed technique is a deliberate,"
            " honed working.",
        ),
        "anima": (
            "Anima Rituals",
            False,
            "Anima rituals let you spend your inner reserve to power deeper magic.",
            "Anima is the wellspring a mage draws on for ritual work,"
            " replenished through rest and meaning.",
        ),
        "second_gift": (
            "Awakening Another Gift",
            False,
            "As you grow, you can awaken an additional Gift — a new wellspring of power.",
            "A Gift is an innate channel for magic. Most mages awaken to one;"
            " the gifted few open more as they ascend.",
        ),
        "cross_potential": (
            "Crossing to Potential",
            False,
            "Crossing from Prospect to Potential is the first true threshold of a mage's path.",
            "When a Prospect has learned what magic is and can do, they become ready"
            " to cross into Potential. The crossing is marked by ceremony.",
        ),
        "cross_puissant": (
            "Crossing to Puissant",
            False,
            "Crossing the threshold to Puissant opens a more powerful Path.",
            "The crossing to Puissant is a major threshold, attended by ceremony,"
            " that opens a more powerful Path.",
        ),
        "cross_true": (
            "Crossing to True",
            False,
            "Crossing to True is a major ascension of a mage's path.",
            "The crossing to True is a major threshold, attended by ceremony.",
        ),
        "cross_grand": (
            "Crossing to Grand",
            False,
            "Crossing to Grand is among the rarest ascensions a mage achieves.",
            "The crossing to Grand is a major threshold, attended by ceremony.",
        ),
        "cross_transcendent": (
            "Crossing to Transcendent",
            False,
            "Crossing to Transcendent carries a mage beyond mortal limits.",
            "The crossing to Transcendent is the final threshold, attended by ceremony.",
        ),
    }

    # (stage, kind, entry_key, route_name, sort_order)
    MATRIX = [
        (PathStage.PROSPECT, K.RESONANCE_DISCOVERY, "resonance", "", 0),
        (PathStage.PROSPECT, K.THREAD_WEAVING, "threads", "/threads", 1),
        (PathStage.PROSPECT, K.MOTIF, "motif", "", 2),
        (PathStage.PROSPECT, K.TECHNIQUE_DEVELOPMENT, "techniques", "/techniques/build", 3),
        (PathStage.PROSPECT, K.ANIMA_RITUAL, "anima", "/rituals", 4),
        (PathStage.POTENTIAL, K.SECOND_GIFT, "second_gift", "", 0),
        (PathStage.POTENTIAL, K.STAGE_CROSSING, "cross_potential", _MAGIC_PROGRESSION_PATH, 1),
        (PathStage.PUISSANT, K.SECOND_GIFT, "second_gift", "", 0),
        (PathStage.PUISSANT, K.STAGE_CROSSING, "cross_puissant", _MAGIC_PROGRESSION_PATH, 1),
        (PathStage.TRUE, K.SECOND_GIFT, "second_gift", "", 0),
        (PathStage.TRUE, K.STAGE_CROSSING, "cross_true", _MAGIC_PROGRESSION_PATH, 1),
        (PathStage.GRAND, K.SECOND_GIFT, "second_gift", "", 0),
        (PathStage.GRAND, K.STAGE_CROSSING, "cross_grand", _MAGIC_PROGRESSION_PATH, 1),
        (
            PathStage.TRANSCENDENT,
            K.STAGE_CROSSING,
            "cross_transcendent",
            _MAGIC_PROGRESSION_PATH,
            0,
        ),
    ]

    entries = {}
    for key, (name, is_public, summary, lore) in ENTRIES.items():
        entry, _ = CodexEntry.objects.update_or_create(
            subject=subject,
            name=name,
            defaults={"summary": summary, "lore_content": lore, "is_public": is_public},
        )
        entries[key] = entry

    for stage, kind, entry_key, route, order in MATRIX:
        MagicProgressionMilestone.objects.update_or_create(
            stage=stage,
            kind=kind,
            defaults={
                "codex_entry": entries[entry_key],
                "route_name": route,
                "sort_order": order,
            },
        )

    gated_keys = [k for k, v in ENTRIES.items() if not v[1]]
    paths = prospect_paths
    if paths is None:
        paths = Path.objects.filter(stage=PathStage.PROSPECT, is_active=True)
    for path in paths:
        for key in gated_keys:
            PathCodexGrantFactory(path=path, entry=entries[key])


# =============================================================================
# Fury lever factories (Task 1 — #567)
# =============================================================================


class FuryTierFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.FuryTier"
        django_get_or_create = ("name",)

    name = "Unleashed"
    depth = 2
    control_surrendered = 4
    base_check_difficulty_level = 1
    berserk_severity = 0


class FuryConfigFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.FuryConfig"

    pk = 1

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """Update-or-create the singleton so passed fields (``berserk_condition=``) land.

        A plain ``django_get_or_create`` on ``pk`` silently dropped every non-lookup
        kwarg once the row existed (django_notes.md's get_or_create gotcha).
        """
        pk = kwargs.pop("pk")
        instance, _ = model_class.objects.update_or_create(pk=pk, defaults=kwargs)
        return instance


class FuryDegreeShareFactory(factory.django.DjangoModelFactory):
    """Percent of the Fury trade one outcome tier of the control roll buys (#4738)."""

    class Meta:
        model = "arxii.FuryDegreeShare"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    intensity_percent = 100


# =============================================================================
# Berserk condition factory (Task 7 — #567)
# =============================================================================

# Name the seeded uncontrolled-rage template is made under. Code finds Berserk through
# FuryConfig.berserk_condition (#4739); only seeds, factories and tests use this name.
BERSERK_SEED_TEMPLATE_NAME = "Berserk"


class _BerserkConditionTemplateFactory:
    """Callable helper that seeds the Berserk ConditionTemplate per #567 §Task 7.

    Not a DjangoModelFactory — this is a composition helper. Callers invoke
    ``BerserkConditionTemplateFactory()`` to get the seeded ConditionTemplate.

    The template:
      - name="Berserk", DurationType.ROUNDS, default_duration_value=3
        (mirrors FuryConfig.default_berserk_duration_rounds)
      - one ConditionStage (Uncontrolled Rage,
        stage_order=1, rounds_to_next=None → final/only stage)
      - can_be_dispelled=False (a condition the caster
        cannot readily shake; must ride out the fury)

    Idempotent: uses django_get_or_create on name + get_or_create on the stage.
    Designates the template on ``FuryConfig.berserk_condition`` (made with defaults
    when absent) unless a test already designated another one (#4739).
    """

    def __call__(self):
        from world.conditions.constants import DurationType
        from world.conditions.models import ConditionCategory, ConditionStage

        # Berserk is a behavior-altering condition: while raging, the character
        # is not in control of themselves, which blocks self-revert of an
        # alternate self (the #1111 slice-4 "revert blocked while raging"
        # invariant). alters_behavior=True drives CharacterSheet.in_control.
        category, _ = ConditionCategory.objects.get_or_create(
            name="Control",
            defaults={
                "description": (
                    "Conditions that change how a character behaves — compulsion, "
                    "charm, fear, rage — rather than only their capabilities or stats."
                ),
                "alters_behavior": True,
                "display_order": 20,
            },
        )

        template = ConditionTemplateFactory(
            name=BERSERK_SEED_TEMPLATE_NAME,
            category=category,
            description=(
                "The caster has lost control of their fury. They act on primal rage, "
                "unable to distinguish friend from foe."
            ),
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=3,
            can_be_dispelled=False,
        )

        ConditionStage.objects.get_or_create(
            condition=template,
            stage_order=1,
            defaults={
                "name": "Uncontrolled Rage",
                "description": (
                    "The caster is consumed by uncontrolled rage, lashing out at any "
                    "target within reach."
                ),
                "rounds_to_next": None,  # final (only) stage
                "severity_multiplier": Decimal("1.00"),
            },
        )

        from world.magic.models import FuryConfig

        config, _ = FuryConfig.objects.get_or_create(pk=1)
        if config.berserk_condition_id is None:
            config.berserk_condition = template
            config.save(update_fields=["berserk_condition"])

        return template


BerserkConditionTemplateFactory = _BerserkConditionTemplateFactory()


# =============================================================================
# Restore-to-Sense action template factory (Task 9 — #567)
# =============================================================================

# The name players read on the "talk a berserk ally down" social action (Calm; it was
# "Restore to Sense"), and the key the coded action finds its template by (#5381).
RESTORE_TO_SENSE_TEMPLATE_NAME = "Calm"
RESTORE_TO_SENSE_TEMPLATE_KEY = "restore_sense"
# How the action reads while its target has not answered: "... is trying to calm Hobb down."
RESTORE_TO_SENSE_ATTEMPT_PHRASE = "calm {target} down"


class _RestoreToSenseActionTemplateFactory:
    """Callable helper that seeds the Calm ("restore_sense") ActionTemplate per #567 §Task 9.

    Not a DjangoModelFactory — this is a composition helper. Call
    ``RestoreToSenseActionTemplateFactory(check_type=<CheckType>)`` to seed:
      - ActionTemplate(name="Calm", key="restore_sense", category="social",
          check_type=check_type)
      - ActionEnhancement(base_action_key="restore_sense", source_type=TECHNIQUE,
          technique=<Technique>)
      - RemoveConditionOnCheckConfig(enhancement=enh, check_type=check_type,
          condition=BerserkConditionTemplate)

    The ActionEnhancement source is an authored "Restore to Sense" Technique
    so the DB constraint (exactly one source FK non-null) is satisfied.  The
    enhancement is voluntary (is_involuntary=False) — RestoreSenseAction.dispatch_effects()
    queries by base_action_key and dispatches apply_effects explicitly (on both the
    registry/run() path and the scene consent path, #1172).

    Idempotent: uses get_or_create on ActionTemplate name, ActionEnhancement
    variant_name, and RemoveConditionOnCheckConfig(enhancement, condition).
    """

    def __call__(self, *, check_type: object = None) -> object:
        from actions.constants import EnhancementSourceType
        from actions.factories import ActionTemplateFactory
        from actions.models import ActionEnhancement
        from actions.models.effect_configs import RemoveConditionOnCheckConfig
        from world.checks.factories import CheckTypeFactory

        berserk = BerserkConditionTemplateFactory()

        if check_type is None:
            check_type = CheckTypeFactory(name="Restore to Sense Check")

        template = ActionTemplateFactory(
            name=RESTORE_TO_SENSE_TEMPLATE_NAME,
            key=RESTORE_TO_SENSE_TEMPLATE_KEY,
            attempt_phrase=RESTORE_TO_SENSE_ATTEMPT_PHRASE,
            check_type=check_type,
            category="social",
        )

        # Authored Technique that serves as the enhancement source.
        technique = TechniqueFactory(name="Restore to Sense Technique", damage_profile=False)

        enh, _ = ActionEnhancement.objects.get_or_create(
            base_action_key="restore_sense",
            variant_name="Restore to Sense",
            defaults={
                "is_involuntary": False,
                "source_type": EnhancementSourceType.TECHNIQUE,
                "technique": technique,
            },
        )

        RemoveConditionOnCheckConfig.objects.get_or_create(
            enhancement=enh,
            condition=berserk,
            defaults={
                "check_type": check_type,
                "resistance_check_type": None,
                "target_difficulty": None,
                "execution_order": 0,
            },
        )

        return template


RestoreToSenseActionTemplateFactory = _RestoreToSenseActionTemplateFactory()


class ThreadSurvivabilityTuningFactory(factory.django.DjangoModelFactory):
    """Factory for ThreadSurvivabilityTuning rows (#1175)."""

    class Meta:
        model = ThreadSurvivabilityTuning
        django_get_or_create = ("vital_target",)

    vital_target = VitalBonusTarget.DAMAGE_TAKEN_REDUCTION
    coefficient = 1
    cap = 20
    half_saturation = 8


# =============================================================================
# Ritual of the Durance (#1352)
# =============================================================================


class RitualOfTheDuranceFactory(factory.django.DjangoModelFactory):
    """Seed factory for the Ritual of the Durance.

    SERVICE-dispatched advancement ritual: an officiant (trainer) conducts a
    class-level advancement session for at least one inductee.  Uses
    INDUCTION participation rule so one officiating actor invites one or more
    inductees to accept the session.

    min_participants=2 (officiant + at least one inductee); max_participants
    left null (no upper bound authored at the ritual level).

    service_function_path points to the Task-4 target; the function does not
    yet exist but the STRING is set now so the model constraint is satisfied.

    Uses django_get_or_create so repeated calls return the same row.
    """

    class Meta:
        model = _RITUAL_MODEL
        django_get_or_create = ("name",)

    name = "Ritual of the Durance"
    description = (
        "A formal class-level advancement session conducted by a trained officiant. "
        "The inductee stands before the assembly, names themselves, and bears witness "
        "to the rite that marks their crossing to the next level of their class."
    )
    narrative_prose = (
        "The officiant raises their voice in the Durance call.  One steps forward — "
        "the inductee who has proven their readiness.  The assembly bears witness as "
        "the rite is spoken, and the inductee's level rises to meet the moment.  "
        "When the last words fall, those present know the crossing is complete."
    )
    execution_kind = RitualExecutionKind.SERVICE
    service_function_path = "world.progression.services.advancement.advance_class_level_via_session"
    flow = None
    hedge_accessible = False
    glimpse_eligible = False
    participation_rule = ParticipationRule.INDUCTION
    min_participants = 2
    max_participants = None

    @factory.post_generation
    def liturgy(self, create: bool, extracted: object, **kwargs: object) -> None:
        """Create the companion RitualLiturgy row after the Ritual is saved.

        Idempotency guard (#2121): ``RitualOfTheDuranceFactory`` uses
        ``django_get_or_create`` on ``name``, so a second call in the same DB
        state (e.g. a seed idempotency test calling the seeder twice) returns
        the SAME ritual row — but this ``post_generation`` hook still fires on
        every call. Without the existence check, it would try to insert a
        second ``RitualLiturgy`` for the same ritual and hit the OneToOne
        ``ritual`` unique constraint.
        """
        if not create:
            return
        if extracted is not None:
            return
        if RitualLiturgy.objects.filter(ritual=self).exists():
            return
        RitualLiturgyFactory(ritual=self)


class RitualLiturgyFactory(factory.django.DjangoModelFactory):
    """Factory for RitualLiturgy — the authored ceremonial words for a Ritual.

    Default opening_call is the public, non-spoiler induction call for the
    Ritual of the Durance.
    """

    class Meta:
        model = RitualLiturgy

    ritual = factory.SubFactory(RitualOfTheDuranceFactory)
    opening_call = "One stands before us in Durance. Speak thy name and testament."


class PortalAnchorKindFactory(factory.django.DjangoModelFactory):
    """Factory for PortalAnchorKind — a staff-authored travel-anchor medium (#2222)."""

    class Meta:
        model = PortalAnchorKind

    name = factory.Sequence(lambda n: f"Anchor Kind {n}")
    description = factory.LazyAttribute(lambda o: f"The {o.name} anchor kind.")
    arrival_verb = "steps out of"
    departure_verb = "steps into"


class PortalAnchorFactory(factory.django.DjangoModelFactory):
    """Factory for PortalAnchor — a concrete installed travel anchor (#2222)."""

    class Meta:
        model = PortalAnchor

    room_profile = factory.SubFactory("evennia_extensions.factories.RoomProfileFactory")
    kind = factory.SubFactory(PortalAnchorKindFactory)
    name = factory.Sequence(lambda n: f"a portal anchor {n}")
    is_network_open = True


# =============================================================================
# Prepared per-character Audere text (#4101)
# =============================================================================


class AudereMajoraThresholdFactory(factory.django.DjangoModelFactory):
    """Factory for AudereMajoraThreshold — a tier-crossing boundary config row."""

    class Meta:
        model = AudereMajoraThreshold

    boundary_level = factory.Sequence(lambda n: 100 + n)
    target_stage = PathStage.PUISSANT
    minimum_intensity_tier = factory.SubFactory(IntensityTierFactory)
    minimum_warp_stage = factory.SubFactory("world.conditions.factories.ConditionStageFactory")
    vision_text = "[PLACEHOLDER VISION — real text is authored in the DB]"
    manifestation_text = "[PLACEHOLDER MANIFESTATION — real text is authored in the DB]"
    deed_title = ""
    magnitude = RenownMagnitude.HIGH
    risk = RenownRisk.HIGH
    reach = RenownReach.REGIONAL


class AudereMajoraFaithVariantFactory(factory.django.DjangoModelFactory):
    """Factory for AudereMajoraFaithVariant — a faith-specific ceremony override (#2360)."""

    class Meta:
        model = AudereMajoraFaithVariant

    threshold = factory.SubFactory(AudereMajoraThresholdFactory)
    being = factory.SubFactory("world.worship.factories.WorshippedBeingFactory")
    vision_text = "[PLACEHOLDER PATRON VISION]"
    manifestation_text = "[PLACEHOLDER PATRON MANIFESTATION]"
    resonance_pool_cost = 10


class AudereMajoraCrossingFactory(factory.django.DjangoModelFactory):
    """Factory for AudereMajoraCrossing — the irreversible crossing receipt."""

    class Meta:
        model = AudereMajoraCrossing

    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    threshold = factory.SubFactory(AudereMajoraThresholdFactory)
    chosen_path = factory.SubFactory("world.classes.factories.PathFactory")
    level_before = factory.LazyAttribute(lambda o: o.threshold.boundary_level)
    level_after = factory.LazyAttribute(lambda o: o.threshold.boundary_level + 1)
    scene = None
    declaration_interaction = None


class CharacterCrossingTextFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterCrossingText — a character's own prepared crossing text."""

    class Meta:
        model = CharacterCrossingText

    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    vision_text = ""
    manifestation_text = ""
    deed_title = ""


class CharacterSurgeTextFactory(factory.django.DjangoModelFactory):
    """Factory for CharacterSurgeText — a character's own prepared surge line."""

    class Meta:
        model = CharacterSurgeText
        django_get_or_create = ("character_sheet",)

    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    surge_text = ""


class MagicActivitySkillFactory(factory.django.DjangoModelFactory):
    """Factory for MagicActivitySkill: one skill added to one magical activity (#4450).

    Not get-or-create: a test that builds the same (activity, skill) pair twice is
    probing the unique constraint.
    """

    class Meta:
        model = MagicActivitySkill

    activity = MagicActivity.ANIMA_RITUAL
    skill = factory.SubFactory("world.skills.factories.MagicSkillFactory")
    weight = Decimal("1.00")


def map_ritual_working_skill() -> MagicActivitySkill:
    """Map a Magic skill to ritual working, as staff do before sanctum rituals roll.

    ``ensure_ritual_check_configs`` takes a sanctum ritual config's skill from this
    mapping and names none itself (#4547), so a test that seeds those configs maps one
    first. Reuses an existing mapping.
    """
    existing = MagicActivitySkill.objects.filter(activity=MagicActivity.RITUAL_WORKING).first()
    return existing or MagicActivitySkillFactory(activity=MagicActivity.RITUAL_WORKING)


class DriftCorrectionConfigFactory(factory.django.DjangoModelFactory):
    """The drift correction config singleton, unauthored (rite and check type unset)."""

    class Meta:
        model = "arxii.DriftCorrectionConfig"
        django_get_or_create = ("pk",)

    pk = 1


class DriftCorrectionOutcomeShareFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.DriftCorrectionOutcomeShare"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    converted_share = Decimal("0.50")


class DriftConversionOfferFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.DriftConversionOffer"

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    scene = factory.SubFactory("world.scenes.factories.SceneFactory")


class DriftConversionCapFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.DriftConversionCap"

    offer = factory.SubFactory(DriftConversionOfferFactory)
    target_resonance = factory.SubFactory(ResonanceFactory)
    cap = 10


# =============================================================================
# Kindled resonances and the rite of settling (#5124)
# =============================================================================


class ResonanceGrantFactory(factory.django.DjangoModelFactory):
    """A staff-granted ResonanceGrant ledger row (no balance change; use ``grant_resonance``
    to move a balance)."""

    class Meta:
        model = "arxii.ResonanceGrant"

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    resonance = factory.SubFactory(ResonanceFactory)
    amount = 10
    source = "STAFF_GRANT"


class KindledStrengthTierFactory(factory.django.DjangoModelFactory):
    """One kindled strength row, keyed on its rank. Defaults give a modest, usable strength."""

    class Meta:
        model = "arxii.KindledStrengthTier"

    rank = factory.Sequence(lambda n: n + 1)
    name = factory.LazyAttribute(lambda o: f"Strength {o.rank}")
    min_bond_tier = 0
    min_severity = 0
    pull_levels = 0
    give_in_max_depth = 0
    give_in_bonus_percent = 0
    give_in_ease_tenths = 0
    dig_deep_scale_percent = 0
    earn_percent = 100

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        """Update-or-create on rank so passed fields land on a row that already exists.

        Migration 0413 seeds ranks 1 to 3, so on the Postgres tier the row is already there;
        a plain ``django_get_or_create`` would silently drop every non-lookup kwarg
        (django_notes.md's get_or_create gotcha).
        """
        rank = kwargs.pop("rank")
        instance, _ = model_class.objects.update_or_create(rank=rank, defaults=kwargs)
        return instance


def kindle_resonance(sheet, resonance, tier) -> None:
    """Make ``resonance`` kindled on ``sheet`` at the strength row ``tier``, wherever she is.

    Goes through a real own-feeling situation: the sheet holds the resonance, the resonance
    has a feeling, an authored ``own_feeling`` row kindles it from severity, and the
    character carries a condition with that feeling at the severity ``tier`` is reached at
    (the tier's ``min_severity``, set to its rank when it has none). No fight or scene is
    needed, so a test of giving in does not have to stage one.
    """
    from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
    from world.covenants.perks.constants import Situation
    from world.mechanics.factories import PropertyFactory

    if tier.min_severity == 0:
        tier.min_severity = tier.rank
        tier.save(update_fields=["min_severity"])
    CharacterResonanceFactory(character_sheet=sheet, resonance=resonance)
    sheet.__dict__.pop("cached_resonances", None)
    if resonance.feeling is None:
        resonance.feeling = PropertyFactory()
        resonance.save(update_fields=["feeling"])
    KindlingSituationFactory(resonance=resonance, situation=Situation.OWN_FEELING, strength=None)
    template = ConditionTemplateFactory()
    template.properties.add(resonance.feeling)
    ConditionInstanceFactory(target=sheet.character, condition=template, severity=tier.min_severity)


class KindlingConfigFactory(factory.django.DjangoModelFactory):
    """The kindling config singleton; passed fields (``harm_property=``) land on re-use."""

    class Meta:
        model = "arxii.KindlingConfig"

    pk = 1
    mood_fatigue_cost = 1

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        pk = kwargs.pop("pk")
        instance, _ = model_class.objects.update_or_create(pk=pk, defaults=kwargs)
        return instance


class KindledDeedAwardFactory(factory.django.DjangoModelFactory):
    """What a kindled deed earns at one roll result."""

    class Meta:
        model = "arxii.KindledDeedAward"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    amount = 10


class AnimaRitualResonanceAwardFactory(factory.django.DjangoModelFactory):
    """What an Anima ritual with a partner earns at one roll result."""

    class Meta:
        model = "arxii.AnimaRitualResonanceAward"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    amount = 10


class ResonanceCheckAwardFactory(factory.django.DjangoModelFactory):
    """What the bonus resonance check is worth at one roll result (#5308)."""

    class Meta:
        model = "arxii.ResonanceCheckAward"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    gain_bonus_percent = 0
    spend_worth_percent = 100


class LethalDamageAnimaAwardFactory(factory.django.DjangoModelFactory):
    """What anima blocks of lethal damage at one roll result (#5664)."""

    class Meta:
        model = "arxii.LethalDamageAnimaAward"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    percent_blocked = 50
    anima_per_ten_blocked = 1


class LessonOutcomeAwardFactory(factory.django.DjangoModelFactory):
    """Bonus development points a lesson's roll awards at one roll result (#4456)."""

    class Meta:
        model = "arxii.LessonOutcomeAward"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    bonus_development_points = 0


class ResonanceGainSourceStatFactory(factory.django.DjangoModelFactory):
    """The stat a kind of gain rolls when the act rolled none (#5308)."""

    class Meta:
        model = "arxii.ResonanceGainSourceStat"

    source = "POSE_ENDORSEMENT"
    stat = factory.SubFactory("world.traits.factories.StatTraitFactory")


class TrickleAccrualFactory(factory.django.DjangoModelFactory):
    """One waiting resonance trickle. Defaults to a room residence's; pass
    ``source="OUTFIT_TRICKLE", room_profile=None, outfit_item_facet=...`` for a worn piece's."""

    class Meta:
        model = "arxii.TrickleAccrual"

    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    resonance = factory.SubFactory(ResonanceFactory)
    amount = 1
    source = "ROOM_RESIDENCE"
    room_profile = factory.SubFactory("evennia_extensions.factories.RoomProfileFactory")


class RallyKindlingStrengthFactory(factory.django.DjangoModelFactory):
    """The strength a Rally kindles at one roll result."""

    class Meta:
        model = "arxii.RallyKindlingStrength"

    outcome_tier = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    strength = 1


class KindlingSituationFactory(factory.django.DjangoModelFactory):
    """A situation that kindles one resonance (pass ``resonance=None, for_affinity=...`` for
    an affinity-wide row). Defaults to the parameterless ``Situation.IN_MELEE``."""

    class Meta:
        model = "arxii.KindlingSituation"

    resonance = factory.SubFactory(ResonanceFactory)
    for_affinity = None
    situation = "in_melee"
    strength = 1
    is_active = True
    display_order = 0


class KindlingFactory(factory.django.DjangoModelFactory):
    """A stored kindling for a fight (pass ``encounter=None, scene=...`` for a scene's)."""

    class Meta:
        model = "arxii.Kindling"

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    resonance = factory.SubFactory(ResonanceFactory)
    strength = 1
    source = "RALLY"
    encounter = factory.SubFactory("world.combat.factories.CombatEncounterFactory")
    scene = None


class MoodDeclarationFactory(factory.django.DjangoModelFactory):
    """A declared mood and its reason (#5614). Pass ``mood=`` for a word with a condition."""

    class Meta:
        model = "arxii.MoodDeclaration"

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    mood = factory.SubFactory("world.character_sheets.factories.MoodOptionFactory")
    reason = "Something happened that she cannot let go."
    depth_added = 1
    scene = None


class SettlingRiteFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = "arxii.SettlingRite"

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    scene = None
    outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    share = Decimal("1.00")


class ReflectionFactory(factory.django.DjangoModelFactory):
    """A waiting reflection on an unsettling resonance, carried by a journal entry.

    Pass ``grant=<ResonanceGrant>, resonance=None`` to reflect on a deed; pass
    ``interaction=<Interaction>, journal_entry=None`` to be carried by a pose.
    """

    class Meta:
        model = "arxii.Reflection"

    character_sheet = factory.SubFactory(CharacterSheetFactory)
    choice = "DISOWN"
    grant = None
    resonance = factory.SubFactory(ResonanceFactory)
    interaction = None
    journal_entry = factory.SubFactory(
        "world.journals.factories.JournalEntryFactory",
        author=factory.SelfAttribute("..character_sheet"),
    )
    rite = None


def author_compulsion_condition(check_type: object, *, penalty: int = -3) -> object:
    """The Compulsion condition staff author, designated on the corruption configuration.

    A scene-duration condition with one check modifier on ``check_type`` of ``penalty`` per
    point of severity (it scales with severity), named on ``CorruptionConfig.compulsion_condition``
    (#5177). For tests and dev setups only: the live game's condition is authored in admin,
    and no seeder writes it. Returns the condition template.
    """
    from world.conditions.constants import DurationType
    from world.conditions.factories import (
        ConditionCategoryFactory,
        ConditionCheckModifierFactory,
        ConditionTemplateFactory,
    )
    from world.magic.services.corruption import get_corruption_config

    condition = ConditionTemplateFactory(
        name="Clouded by a Compulsion",
        category=ConditionCategoryFactory(self_shakeable=True),
        default_duration_type=DurationType.SCENE,
    )
    ConditionCheckModifierFactory(
        condition=condition,
        check_type=check_type,
        modifier_value=penalty,
        scales_with_severity=True,
    )
    cfg = get_corruption_config()
    cfg.compulsion_condition = condition
    cfg.save()
    return condition


class RecordedActFactory(factory.django.DjangoModelFactory):
    """An unmarked act a player character took (#5327). Pass ``marked_grant=<ResonanceGrant>``
    for a marked one. An act aimed at a person with a sheet passes ``target_sheet``, an
    ``act_phrase`` ("Struck") and a ``label`` that ends in the name the actor knows them by."""

    class Meta:
        model = "arxii.RecordedAct"

    character_sheet = factory.SubFactory(_CHARACTER_SHEET_FACTORY)
    label = factory.Sequence(lambda n: f"Did something {n}")
    act_phrase = ""
    outcome = factory.SubFactory("world.traits.factories.CheckOutcomeFactory")
    check_type = None
    target_sheet = None
    fatigue_category = ActionCategory.SOCIAL


class RecordedActSuggestionFactory(factory.django.DjangoModelFactory):
    """A resonance a situation suggested for a recorded act (#5327)."""

    class Meta:
        model = "arxii.RecordedActSuggestion"

    act = factory.SubFactory(RecordedActFactory)
    resonance = factory.SubFactory(ResonanceFactory)
    strength = factory.SubFactory(KindledStrengthTierFactory)
    reason = ""


class WeeklyMarkReturnFactory(factory.django.DjangoModelFactory):
    """One step of the weekly mark table (#5327), keyed on its threshold."""

    class Meta:
        model = "arxii.WeeklyMarkReturn"

    gained_at_least = 0
    percent_paid = 100

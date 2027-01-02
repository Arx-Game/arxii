"""Staff create the default rows the code reads with a button (#5607).

The owner's words, 2026-12-19: "I just don't want to spend a few hours doing data entry that
requires no taste nor discernment", and "I just want to be *very* sure that it never
overwrites existing data once we alter it".

The issue: "The button only ever creates rows. A row that exists is left exactly as it is,
even when its values differ from the defaults." "Pressing it again creates nothing." "Every
row created is credited to the superuser who pressed." "A staff account that is not a
superuser gets 403 and nothing is created."

Each test goes through the admin pages with a signed-in account, as staff would. The expected
rows are ``DEFAULT_ROWS``, the list the page and the writer both read, and the numbers the
issue's table gives, written out below so a wrong number in the list is caught.

#5609 adds two more kinds of write: filling a column that is blank and adding a many-to-many
link that is missing. The owner's words, 2026-12-19: "non-destructive associations of
populating a blank field or creating a relationship that doesn't exist, just not replacing any
populated FK". The issue: "It never changes a value that is filled in, never removes a link,
and never deletes a row." "A fill or link whose target row is missing is listed as blocked."
"After a press the page says how many rows it created, how many fields it filled and how many
links it added." "A second press must create, fill and link nothing." "Edit one created row's
name and one filled field. Press again, and check the edited values are untouched."

Two scenarios, each built once in ``setUpTestData``. ``BeforeAnyPress`` holds what staff
authored before any press, which the press finds and leaves: the three affinities, two
Abyssal resonances and six Primal ones, conditions, a Path staff wired themselves, a Gift
staff renamed, a Gift with a substance of its own, the Fury config, and a superuser; none of
it is a default row. ``AfterOnePress`` is that plus one press by the superuser, and each of
its tests varies one piece of the result. Both classes keep only primary keys and flush the
idmapper on the last line of ``setUpTestData``. This is a plain ``TestCase`` and not
``JourneyCase`` because ``JourneyCase`` is tagged ``postgres``, which keeps it off the
SQLite fast tier these tests are meant to run on.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.contrib.admin.models import ADDITION, CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.db import DatabaseError, models
from django.test import Client, TestCase, tag
from django.urls import reverse
from django.utils.html import escape
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionCategory, ActionTargetType
from actions.factories import ActionTemplateFactory
from actions.models import ActionEnhancement, ActionTemplate, ConsequencePool
from evennia_extensions.factories import RoomProfileFactory
from flows.models.triggers import TriggerDefinition
from web.admin.tuning import required_content as rc
from world.achievements.models import StatDefinition
from world.areas.positioning.constants import CONJURED_BARRIER_CHALLENGE_NAME
from world.character_creation.factories import (
    BeginningsFactory,
    CharacterDraftFactory,
    DistinctionOfferFactory,
)
from world.character_creation.models import (
    Beginnings,
    SchoolingLine,
    TraditionStateLine,
)
from world.character_creation.offers import schooling_training_points, visible_offers
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.services import staff_edit_sheet
from world.checks.constants import ModifierLane
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory, ConsequenceFactory
from world.checks.models import CheckType, Consequence
from world.checks.modifier_models import (
    LevelTier,
    ModifierLevelBaseline,
    ModifierSizeFraction,
    ModifierTaper,
)
from world.classes.factories import PathFactory
from world.classes.models import Path
from world.combat.factories import EscalationCurveFactory
from world.combat.models import (
    EscalationCurve,
    FleeConfig,
    ImpactGradeShare,
    MitigationByGap,
    OpponentTierTemplate,
    SurgeTuning,
)
from world.companions.factories_combat import COMPANION_DEFEAT_POOL_NAME
from world.conditions.constants import CompulsionWant, ControlLossFiresOn, DurationType
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCategoryFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import (
    CapabilityType,
    ConditionCheckModifier,
    ConditionTemplate,
    ControlLossTrigger,
    DamageType,
)
from world.consent.factories import SocialConsentCategoryFactory
from world.contributors.models import CreditedContent
from world.covenants.factories import (
    CombatStyleFactory,
    CombatStyleGearFactory,
    CovenantRoleFactory,
    CovenantRoleTechniqueSpecialtyFactory,
    VowSituationalPerkFactory,
    VowSituationalPerkRungFactory,
)
from world.covenants.models import (
    CombatStyle,
    CombatStyleGear,
    CovenantLevelThreshold,
    CovenantRole,
    CovenantRoleBonus,
    CovenantRoleTechniqueSpecialty,
    VowAddedEffectAppliedCondition,
    VowFocusPick,
    VowSituationalPerk,
    VowSituationalPerkRung,
)
from world.covenants.perks.constants import MOMENT_SITUATIONS, PerkBeneficiary, Situation
from world.distinctions.exceptions import DistinctionExclusionError
from world.distinctions.factories import (
    DistinctionCategoryFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
)
from world.distinctions.models import Distinction, DistinctionEffect, DistinctionTag
from world.distinctions.services import grant_distinction
from world.distinctions.types import DistinctionOrigin
from world.dreams.models import DreamPerilConfig
from world.fatigue.models import FatigueConfig
from world.game_clock.constants import TimePhase
from world.items.constants import EquipmentLayer, GearArchetype
from world.items.exceptions import NaturalWeaponNotRemovable
from world.items.models import ItemInstance, ItemTemplate
from world.items.services.natural_weapons import require_removable
from world.magic.constants import (
    AFFINITY_ABYSSAL,
    AFFINITY_CELESTIAL,
    AFFINITY_PRIMAL,
    GiftKind,
    RitualExecutionKind,
)
from world.magic.factories import (
    AffinityFactory,
    CharacterResonanceFactory,
    FuryConfigFactory,
    FuryDegreeShareFactory,
    GiftFactory,
    IntensityTierFactory,
    KindledStrengthTierFactory,
    KindlingSituationFactory,
    ResonanceChargeStepFactory,
    ResonanceFactory,
    RitualFactory,
    SoulfrayConfigFactory,
    SubstanceFactory,
    TechniqueStyleFactory,
    TraditionFactory,
)
from world.magic.models import (
    Affinity,
    AuraPowerConfig,
    CorruptionConfig,
    DriftConfig,
    DriftCorrectionConfig,
    DriftCorrectionOutcomeShare,
    FuryConfig,
    FuryDegreeShare,
    FuryTier,
    Gift,
    IntensityTier,
    KindledDeedAward,
    KindledStrengthTier,
    Kindling,
    KindlingConfig,
    KindlingSituation,
    LessonOutcomeAward,
    LethalDamageAnimaAward,
    Resonance,
    ResonanceChargeStep,
    ResonanceCheckAward,
    Ritual,
    RitualComponentRequirement,
    SineatingOutcomeAward,
    SoulfrayConfig,
    Substance,
    SubstanceRelation,
    TechniqueStyle,
    Tradition,
)
from world.magic.models.anima import AnimaCostMultiplier
from world.magic.models.appetites import AppetiteUpkeep
from world.magic.models.gifts import CharacterGift
from world.magic.models.modifier_level import CastOutcomeLevelShift, CastPowerLevel
from world.magic.models.soulfray import AnimaRitualBudgetAward
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.drift_correction import SETTLING_RITE_SERVICE_PATH
from world.magic.services.kindling_moments import kindle_situation
from world.magic.services.perks import perk_cost
from world.magic.services.thread_resonance import thread_resonance_ritual
from world.mechanics.constants import STAT_CATEGORY_NAME, ResolutionType
from world.mechanics.factories import (
    ApplicationFactory,
    ModifierCategoryFactory,
    ModifierTargetFactory,
    PropertyCategoryFactory,
    PropertyFactory,
)
from world.mechanics.level_terms import COVENANT_LEVEL_TARGETS
from world.mechanics.models import (
    ChallengeApproach,
    ChallengeTemplate,
    ModifierTarget,
    Property,
    PropertyCategory,
    PropertyDurability,
)
from world.missions.models import MissionTheme
from world.npc_services.models import (
    AnimaRitualOfferDetails,
    Functionary,
    NPCRole,
    NPCServiceOffer,
)
from world.quirks.models import QuirkConfig
from world.relationships.models import RelationshipTier
from world.scenes.factories import SceneFactory
from world.seeds.default_rows import (
    DEFAULT_ROWS,
    GROUP_NOTES,
    default_specs,
    missing_default_rows,
)
from world.seeds.default_rows.specs import ChangeSpec, FillSpec, LinkSpec, RowSpec
from world.seeds.default_rows.writer import _Press, press as press_list
from world.seeds.models import DefaultRowRecord
from world.skills.factories import SkillFactory
from world.skills.models import Skill
from world.societies.models import LegendLevelCalibration
from world.species.appetites import AppetiteKind, appetite_for
from world.species.factories import SpeciesFactory
from world.species.models import Species, SpeciesGiftGrant
from world.species.moon_provisioning import LEGACY_MOON_CONTROL_CHECK_NAME
from world.species.moon_sensitivity import is_moon_bound
from world.species.services import provision_species_gifts
from world.species.sun_constants import SUN_ALLERGY_SLUG, SUN_BANE_SLUG
from world.species.sun_exposure import felt_sun_exposure
from world.species.sun_sensitivity import SunSensitivity, sun_sensitivity_for, sun_severity
from world.standoffs.models import StandoffApproach, StandoffConfig, StandoffTerms
from world.stories.models import RiskCalibration
from world.traits.factories import CheckOutcomeFactory, StatTraitFactory
from world.traits.models import CheckOutcome, Trait, TraitCategory
from world.vitals.models import VitalsConsequenceConfig
from world.worship.constants import FavorAwardKind
from world.worship.models import DevotionConfig, FavorOutcomeAward

#: #5618's table: each clear moment with its resonance, strength and chance in percent.
MOMENT_ROWS = {
    "weakness_found": ("Medita", 2, None),
    "insight_in_fight": ("Medita", 2, None),
    "foe_sized_up": ("Medita", 1, None),
    "group_read": ("Medita", 2, None),
    "hidden_condition_found": ("Medita", 2, None),
    "masked_face_named": ("Medita", 2, None),
    "clue_found": ("Medita", 2, None),
    "secret_learned": ("Medita", 2, None),
    "great_display": ("Vola", 2, None),
    "extreme_botch": ("Vola", 2, None),
    "unlikely_critical": ("Vola", 2, 10),
    "magic_got_away": ("Vola", 2, None),
    "someone_sent_flying": ("Vola", 1, None),
    "vision_came": ("Vola", 2, None),
    "goal_roll": ("Civitas", 1, None),
    "goal_completed": ("Civitas", 2, None),
    "like_succeeded": ("Arderi", 1, None),
    "tried_again": ("Firma", 1, None),
    "dug_deep": ("Firma", 1, None),
}
PAGE = "admin_default_rows"
PANEL = "admin_ops_required_content"
#: What the press does to the authored world in ``BeforeAnyPress``, pinned so a spec added or
#: dropped by accident shows here. The fills are the columns the scenario leaves blank, the
#: links are the feelings on the conditions it holds, and the changed values are the colors
#: and affinity numbers it leaves as the game made them.
ROWS_MADE = 677
COLUMNS_FILLED = 11
LINKS_ADDED = 14
VALUES_CHANGED = 9
#: Some of the groups the scenario leaves waiting, each for a row staff have not written:
#: conditions, three Gifts, a resonance, four Paths, the Dismay condition, the Magic check
#: category and the charge steps.
BLOCKED_GROUPS = {
    "Feeling properties",
    "Gifts with -mancy names",
    "Feelings on resonances",
    "Path wiring",
    "Fury, Dismay and damage types",
    "Bonus rolls",
    "Charge steps",
}


def models_in_play() -> list[type[models.Model]]:
    """The model of every spec, and the table of every many-to-many link a spec adds."""
    found = [spec.model for spec in DEFAULT_ROWS]
    found += [
        spec.model._meta.get_field(spec.target.field).remote_field.through
        for spec in DEFAULT_ROWS
        if isinstance(spec, LinkSpec)
    ]
    return list(dict.fromkeys(found))


def snapshot() -> dict[type[models.Model], dict[object, dict[str, object]]]:
    """Every row of every model the list names, as the database holds it."""
    return {
        model: {row[model._meta.pk.attname]: row for row in model.objects.values()}
        for model in models_in_play()
    }


def row_of(spec: RowSpec | FillSpec | LinkSpec) -> models.Model:
    """The row a spec is about, under either of its natural keys."""
    found = spec.model.objects.filter(**spec.lookup).first()
    if found is None and isinstance(spec, RowSpec) and spec.or_lookup is not None:
        found = spec.model.objects.get(**spec.or_lookup)
    return found


def every_group() -> list[str]:
    """Every group the page offers a tick box for now."""
    return list(dict.fromkeys(row.spec.group for row in missing_default_rows()))


def different_value(model: type[models.Model], column: str, value: object) -> object:
    """A real value for ``column`` that is not ``value``, of the column's own kind."""
    field = model._meta.get_field(column)
    if value is None:
        # A nullable number column the default leaves blank: staff gave it a number.
        return 7
    if isinstance(value, bool):
        return not value
    if isinstance(value, int | Decimal):
        return value + 1
    if isinstance(value, str):
        return f"{value}*"[: field.max_length]
    if isinstance(value, dict):
        # A trigger's filter, or what a flow step is given.
        return {"path": "target", "op": "==", "value": "staff"}
    msg = f"No other value for {model.__name__}.{column}: {value!r}"
    raise AssertionError(msg)


#: Columns the database or the model's manager reads to find the row, so an edit to another
#: value would not save (the check constraints of a Gift, an enhancement, a ritual, an
#: item and a pick) or would hide the row (a skill's type).
NOT_EDITED = {
    (Gift, "kind"),
    (Skill, "trait_type"),
    (ActionEnhancement, "source_type"),
    (Ritual, "execution_kind"),
    (ItemTemplate, "gear_archetype"),
    (VowFocusPick, "target_kind"),
}


class BeforeAnyPress(TestCase):
    """What staff authored before the press, and a superuser. None of it is a default row."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # The button is about rows a database lacks, and the issue's counts start from these
        # tables empty, so take out the rows every test database starts with.
        for model in (
            AnimaCostMultiplier,
            CastOutcomeLevelShift,
            CastPowerLevel,
            FatigueConfig,
            ImpactGradeShare,
            LevelTier,
            MitigationByGap,
            ModifierLevelBaseline,
            ModifierSizeFraction,
            ModifierTaper,
            OpponentTierTemplate,
        ):
            model.objects.all().delete()
        abyssal = AffinityFactory(name=AFFINITY_ABYSSAL)
        cls.abyssal_pk = abyssal.pk
        celestial = AffinityFactory(name=AFFINITY_CELESTIAL)
        primal = AffinityFactory(name=AFFINITY_PRIMAL)
        cls.warden_pk = (
            get_user_model()
            .objects.create_user(username="warden", password="pw", is_staff=True, is_superuser=True)
            .pk
        )
        # Resonances: two Abyssal ones the kindling rows are made for, Fera with a feeling
        # staff chose, and Arderi and a Celestial one with none.
        mood = PropertyFactory(
            name="tempted by staff", category=PropertyCategoryFactory(name="Mood")
        )
        ResonanceFactory(name="Praedari", affinity=abyssal)
        ResonanceFactory(name="Saevus", affinity=abyssal)
        cls.fera_pk = ResonanceFactory(name="Fera", affinity=primal, feeling=mood).pk
        cls.arderi_pk = ResonanceFactory(name="Arderi", affinity=primal).pk
        # The press gives a resonance its color only where it still has the leftover one.
        cls.bene_pk = ResonanceFactory(name="Bene", affinity=celestial, color_hex="#123456").pk
        # Conditions the feelings link to. Frightened already has the fearful property and one
        # more of staff's own; Dismay and the rest are not written yet.
        fearful = PropertyFactory(name="fearful", category=PropertyCategoryFactory(name="Mood"))
        ring = PropertyFactory(name="mood ring", category=PropertyCategoryFactory(name="Mood"))
        frightened = ConditionTemplateFactory(name="Frightened")
        frightened.properties.add(fearful, ring)
        cls.frightened_pk = frightened.pk
        for name in ("Angry", "Berserk", "Smitten", "Bleeding"):
            ConditionTemplateFactory(name=name)
        # The room-condition categories the elemental properties go in, and a substance staff
        # made and a Gift they renamed that holds it.
        PropertyCategoryFactory(name="Elemental")
        light = SubstanceFactory(name="light")
        cls.light_pk = light.pk
        SubstanceFactory(name="shadow")
        cls.lightcraft_pk = GiftFactory(name="Lightcraft", substance=light).pk
        # Pyromancy has no substance; Necromancy has one of its own; Geomancy is not written.
        cls.pyromancy_pk = GiftFactory(name="Pyromancy").pk
        cls.necromancy_pk = GiftFactory(
            name="Necromancy", substance=SubstanceFactory(name="ash")
        ).pk
        # Paths: Steel has no arena and no stat; Voice has an arena staff chose and its one
        # stat, which is all a Prospect Path may hold.
        StatTraitFactory(name="stamina")
        StatTraitFactory(name="charm")
        presence = StatTraitFactory(name="presence")
        cls.steel_pk = PathFactory(name="Path of Steel", action_category=None).pk
        cls.voice_pk = PathFactory(
            name="Path of the Voice", action_category="mental", stats=[presence]
        ).pk
        # Berserk is Fury's to name; the Quirk config has no Dismay to point at.
        FuryConfigFactory()
        QuirkConfig.objects.create(pk=1)
        wound = ConsequencePool.objects.create(name="Physical wounds")
        death = ConsequencePool.objects.create(name="Physical deaths")
        cls.physical_pk = DamageTypeFactory(name="Physical", wound_pool=wound, death_pool=death).pk
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.get(pk=self.warden_pk))

    def press(self, *groups: str, follow: bool = False):
        """Press with ``groups`` ticked, or with every group on the page ticked."""
        ticked = {"group": list(groups) or every_group() or ["Check outcomes"]}
        return self.client.post(reverse(PAGE), ticked, follow=follow)

    @classmethod
    def press_once(cls) -> None:
        """Press for a whole class, from its ``setUpTestData``, with every group ticked."""
        client = Client()
        client.force_login(get_user_model().objects.get(pk=cls.warden_pk))
        pressed = client.post(reverse(PAGE), {"group": every_group()}, follow=True)
        cls.first_report = " ".join(str(m) for m in pressed.context["messages"])
        flush_cache()


class AfterOnePress(BeforeAnyPress):
    """The same, after the superuser pressed the button once."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.press_once()


class CreateTheMissingDefaultRows(BeforeAnyPress):
    def test_the_page_lists_every_write_and_one_press_makes_them_all(self) -> None:
        page = self.client.get(reverse(PAGE))

        listed = page.context["missing"]
        # The submit row's rules are in forms.css, which only a change form links (#3667).
        self.assertContains(page, "admin/css/forms.css")
        self.assertContains(page, "Check outcomes (7)")
        self.assertContains(page, "Fill blank")
        self.assertContains(page, "Add link")
        self.assertContains(page, "Colour: #8C8C8C to #f3680f")
        self.assertContains(page, GROUP_NOTES["Bonus rolls"])
        self.assertFalse(CheckOutcome.objects.exists())
        creatable = [row for row in listed if not row.blocked_by]
        self.assertEqual(page.context["creatable"], len(creatable))
        self.assertLessEqual(BLOCKED_GROUPS, {r.spec.group for r in listed if r.blocked_by})

        pressed = self.press(follow=True)

        self.assertContains(
            pressed,
            f"Created {ROWS_MADE} rows, filled {COLUMNS_FILLED} fields, "
            f"added {LINKS_ADDED} links and changed {VALUES_CHANGED} values",
        )
        self.assertEqual([row for row in missing_default_rows() if not row.blocked_by], [])

    def test_a_row_waiting_on_a_missing_affinity_is_listed_and_reported_not_created(self) -> None:
        # A resonance holds its affinity, so the resonances go first.
        Resonance.objects.all().delete()
        Affinity.objects.filter(name=AFFINITY_ABYSSAL).delete()

        page = self.client.get(reverse(PAGE))
        (waiting,) = [
            row for row in page.context["missing"] if row.spec.label == "place_charged (Abyssal)"
        ]
        self.assertEqual(waiting.blocked_by, "needs the affinity Abyssal row first")
        self.assertContains(page, "needs the affinity Abyssal row first")

        pressed = self.press(follow=True)

        self.assertContains(
            pressed,
            "Not done: Kindling situations, 1 waiting on a row that is missing. "
            "The first is place_charged (Abyssal), which needs the affinity Abyssal row first.",
        )
        self.assertFalse(KindlingSituation.objects.filter(situation="place_charged"))
        self.assertTrue(KindlingSituation.objects.filter(situation="thread_tie_in_danger"))

    def test_properties_waiting_on_a_missing_elemental_category_block_the_substances(self) -> None:
        PropertyCategory.objects.filter(name="Elemental").delete()

        page = self.client.get(reverse(PAGE))
        waiting = {row.spec.label: row.blocked_by for row in page.context["missing"]}
        self.assertEqual(
            waiting["fiery (property)"], "needs the property category Elemental row first"
        )
        # A substance waits on its property, which waits on the category, so it is blocked too.
        self.assertEqual(
            waiting["fire (heat exposure, rising)"], "needs the property fiery row first"
        )

        self.press()

        self.assertFalse(Substance.objects.filter(name__in=["fire", "ice", "venom"]))
        self.assertFalse(Property.objects.filter(name="fiery"))
        self.assertTrue(Substance.objects.filter(name="light"))

    def test_a_row_the_model_refuses_is_reported_and_the_rest_are_still_created(self) -> None:
        """A Fury share may not sit below a worse tier's: the new row is not written."""
        partial = CheckOutcomeFactory(name="Partial Success", success_level=0)
        FuryDegreeShareFactory(outcome_tier=partial, intensity_percent=120)

        pressed = self.press(follow=True)

        self.assertContains(pressed, "A better outcome must buy at least as much")
        self.assertFalse(FuryDegreeShare.objects.filter(outcome_tier__name="Success"))
        self.assertEqual(FuryDegreeShare.objects.get(outcome_tier=partial).intensity_percent, 120)
        self.assertTrue(KindledDeedAward.objects.filter(outcome_tier__name="Success"))

    @tag("regression")
    def test_a_press_that_creates_nothing_because_a_row_is_refused_says_so(self) -> None:
        """Regression for #5607: a press that made no row, with a row still refused, said
        "Every default row exists." beside its "Not created" line."""
        partial = CheckOutcomeFactory(name="Partial Success", success_level=0)
        FuryDegreeShareFactory(outcome_tier=partial, intensity_percent=120)
        self.press()

        again = self.press(follow=True)

        self.assertContains(again, "A better outcome must buy at least as much")
        self.assertContains(again, "Nothing was created, filled, linked or changed.")
        self.assertNotContains(again, "Every default row exists.")


class StaffPickTheGroups(BeforeAnyPress):
    """The issue: "Each group has a tick box, and all start unticked." """

    def test_only_the_ticked_group_is_made_and_no_tick_makes_nothing(self) -> None:
        page = self.client.get(reverse(PAGE))
        self.assertContains(page, 'type="checkbox" name="group"')
        self.assertNotContains(page, "checked")
        before = snapshot()

        nothing = self.client.post(reverse(PAGE), follow=True)

        self.assertContains(nothing, "Tick at least one group first. Nothing was done.")
        self.assertEqual(snapshot(), before)

        self.press("Check outcomes")

        after = snapshot()
        self.assertEqual({m for m in after if after[m] != before[m]}, {CheckOutcome})
        self.assertEqual(CheckOutcome.objects.count(), 7)

    def test_a_group_that_needs_rows_of_another_says_so_and_waits_for_it(self) -> None:
        page = self.client.get(reverse(PAGE))
        (awards,) = [g for g in page.context["groups"] if g.name == "Kindled deed awards"]
        self.assertEqual(awards.needs, ["Check outcomes"])

        alone = self.press("Kindled deed awards", follow=True)

        self.assertContains(
            alone, "needs the check outcome Partial Success row first, from the group"
        )
        self.assertFalse(KindledDeedAward.objects.exists())

        self.press("Kindled deed awards", "Check outcomes")
        self.assertEqual(KindledDeedAward.objects.count(), 3)


class TheTeacherOfTheAnimaRitual(BeforeAnyPress):
    """#5603: the role, offer, pool and outcomes the first anima ritual is learned through."""

    GROUP = "Anima ritual teacher"

    def test_her_offer_waits_until_every_outcome_of_the_lesson_can_be_made(self) -> None:
        self.press(self.GROUP)

        self.assertFalse(NPCServiceOffer.objects.filter(kind="anima_ritual"))

        self.press("Check outcomes", self.GROUP)

        pool = AnimaRitualOfferDetails.objects.get(offer__kind="anima_ritual").consequence_pool
        self.assertEqual(pool.entries.count(), 3)

    def test_staff_who_wrote_their_own_teacher_get_no_second_one(self) -> None:
        """#5603: "The rows are matched by offer kind"."""
        orrin = NPCRole.objects.create(name="Magister Orrin")
        NPCServiceOffer.objects.create(role=orrin, kind="anima_ritual", label="Learn your ritual")

        self.press()

        self.assertEqual(NPCServiceOffer.objects.get(kind="anima_ritual").role, orrin)
        self.assertFalse(NPCRole.objects.filter(name__startswith="PLACEHOLDER"))


class TheListedValuesOfRowsTheGameMade(BeforeAnyPress):
    """The issue's table "Values to change once, from a listed old value": each column that
    still holds the listed old value takes the new one, and any other value stays."""

    def setUp(self) -> None:
        super().setUp()
        for name in ("Magical", "Buff"):
            ConditionCategoryFactory(name=name)
        strain = ConditionTemplateFactory(
            name="Tether Strain", category=ConditionCategoryFactory(name="Category 15")
        )
        ConditionStageFactory(condition=strain, stage_order=1, rounds_to_next=2)
        ConditionStageFactory(condition=strain, stage_order=2, rounds_to_next=4)
        ConditionTemplateFactory(
            name="Oathbound Resolve", category=ConditionCategoryFactory(name="Category 17")
        )
        # Staff filed this one under a category of their own.
        ConditionTemplateFactory(
            name="Oathbound Grace", category=ConditionCategoryFactory(name="Mood")
        )
        SpeciesFactory(name="Elf")
        KindledStrengthTierFactory(rank=1)
        KindledStrengthTierFactory(rank=2, pull_levels=7)
        ResonanceChargeStepFactory(rank=1, name="<Charge Step 1>")
        ResonanceChargeStepFactory(rank=2, name="Staff named this")
        # #5664's anima numbers as the game made them, one of each kind changed by staff.
        for level, pool in ((1, 100), (2, 200), (6, 600), (11, 999)):
            ModifierLevelBaseline.objects.create(
                lane=ModifierLane.ANIMA_POOL, level=level, baseline=pool
            )
        tiers = {
            name: CheckOutcomeFactory(name=name, success_level=level)
            for name, level in (("Critical Success", 2), ("Success", 1), ("Partial Success", 0))
        }
        for name, budget in (("Critical Success", 10), ("Success", 6), ("Partial Success", 7)):
            AnimaRitualBudgetAward.objects.create(outcome_tier=tiers[name], budget=budget)
        SoulfrayConfigFactory(pk=1, ritual_severity_cost_per_point=1)
        config = DevotionConfig.objects.get_or_create(pk=1)[0]
        for name, amount in (("Success", 5), ("Partial Success", 3)):
            FavorOutcomeAward.objects.create(
                config=config,
                kind=FavorAwardKind.CHOSEN_ANIMA,
                outcome_tier=tiers[name],
                amount=amount,
            )

    def test_each_takes_the_new_value_unless_staff_chose_another(self) -> None:
        self.press(
            "Factory leftovers",
            "Kindled strengths",
            "Charge steps",
            "Eternal youth",
            "Anima pools",
            "Anima ritual percentages",
            follow=True,
        )

        self.assertEqual(
            list(
                ModifierLevelBaseline.objects.filter(lane=ModifierLane.ANIMA_POOL)
                .order_by("level")
                .values_list("level", "baseline")
            ),
            [(1, 100), (2, 150), (6, 1000), (11, 999)],
        )
        self.assertEqual(
            {row.outcome_tier.name: row.budget for row in AnimaRitualBudgetAward.objects.all()},
            {"Critical Success": 100, "Success": 50, "Partial Success": 7},
        )
        self.assertEqual(SoulfrayConfig.objects.get().ritual_severity_cost_per_point, 8)
        self.assertEqual(
            {
                row.outcome_tier.name: row.amount
                for row in FavorOutcomeAward.objects.filter(kind=FavorAwardKind.CHOSEN_ANIMA)
            },
            {"Success": 40, "Partial Success": 25},
        )

        strain = ConditionTemplate.objects.get(name="Tether Strain")
        self.assertEqual(strain.default_duration_type, DurationType.UNTIL_CURED)
        self.assertEqual(strain.category.name, "Magical")
        self.assertTrue(strain.is_negative)
        self.assertEqual(
            list(strain.stages.order_by("stage_order").values_list("rounds_to_next", flat=True)),
            [None, 4],
        )
        resolve = ConditionTemplate.objects.get(name="Oathbound Resolve")
        self.assertEqual((resolve.category.name, resolve.is_negative), ("Buff", False))
        self.assertEqual(
            ConditionTemplate.objects.get(name="Oathbound Grace").category.name, "Mood"
        )
        self.assertTrue(Species.objects.get(name="Elf").eternal_youth)
        self.assertEqual(
            list(
                KindledStrengthTier.objects.order_by("rank").values_list(
                    "min_severity", "pull_levels", "dig_deep_scale_percent", "cast_power"
                )
            ),
            [(1, 5, 10, 1), (2, 7, 25, 3)],
        )
        self.assertEqual(
            list(
                ResonanceChargeStep.objects.order_by("rank").values_list(
                    "resist_difficulty_level",
                    "kindled_strength__rank",
                    "added_share",
                    "failure_harm",
                    "botch_harm",
                    "name",
                )
            ),
            [
                (1, None, 0, 0, 1, "[PLACEHOLDER] charge step 1"),
                (2, 1, 5, 1, 2, "Staff named this"),
            ],
        )


class TheSettingsBuiltFeaturesLacked(BeforeAnyPress):
    """#5660's tables: what surges, Berserk, an unsettled aura and the two rites still needed.

    The scenario adds the checks and categories production holds, a Berserk in the category
    production has it in, the flee results on the leftover tiers, and the two intensity tiers
    that cost control.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        for name, category in (
            ("Rally", "Social"),
            ("Composure", "Social"),
            ("Parley", "Social"),
            ("Willpower", "Mental"),
            ("Concentration", "Mental"),
            ("flee", "Combat"),
            ("Escalation Pace", "Combat"),
            ("Technique Cast", "Magic"),
        ):
            CheckTypeFactory(name=name, category=CheckCategoryFactory(name=category))
        CheckCategoryFactory(name="Species")
        ConditionCategoryFactory(name="Madness", alters_behavior=True)
        berserk = ConditionTemplate.objects.get(name="Berserk")
        berserk.category = ConditionCategoryFactory(name="Emotional")
        berserk.save()
        for name, threshold, control in (("Minor", 5, 0), ("Moderate", 10, -2), ("Major", 15, -4)):
            IntensityTierFactory(name=name, threshold=threshold, control_modifier=control)
        for label, leftover, level in (
            ("Winded escape", "flee_partial", -1),
            ("Cornered", "flee_failure", -2),
            ("Stumbled badly", "flee_botch", -3),
        ):
            ConsequenceFactory(
                label=label,
                outcome_tier=CheckOutcomeFactory(name=leftover, success_level=level),
            )
        flush_cache()

    def test_a_kind_of_fight_with_a_curve_of_its_own_keeps_it(self) -> None:
        EscalationCurveFactory(name="Blood Feud", suggested_for="duel", intensity_step=7)

        self.press()
        self.press()

        duel = EscalationCurve.objects.get(suggested_for="duel")
        self.assertEqual((duel.name, duel.intensity_step), ("Blood Feud", 7))
        self.assertEqual(EscalationCurve.objects.count(), 5)

    def test_one_press_gives_each_the_values_the_issue_lists(self) -> None:
        page = self.client.get(reverse(PAGE))
        for group in ("Berserk", "Settling rite", "Intensity tiers", "Flee results"):
            self.assertContains(page, GROUP_NOTES[group])

        pressed = self.press(follow=True)

        self.assertContains(
            pressed, "Surges 27, Escalation curves 5, Berserk 13, Unsettled auras 3"
        )
        self.assertEqual(
            set(
                EscalationCurve.objects.values_list(
                    "suggested_for", "name", "intensity_step", "ceiling"
                )
            ),
            {
                ("boss", "Boss Fight", 2, 12),
                ("duel", "Duel", 1, 10),
                ("episode", "Episode Climax", 2, 16),
                ("chapter", "Chapter Climax", 3, 17),
                ("story", "Story Climax", 4, 20),
            },
        )
        surges = {
            tuning.trigger_kind: (
                tuning.check_type.name,
                tuning.potency_base,
                [
                    (band.intensity, band.control_change)
                    for band in tuning.bands.order_by("outcome__success_level")
                ],
            )
            for tuning in SurgeTuning.objects.all()
        }
        self.assertEqual(
            surges,
            {
                "rallied": ("Rally", 0, [(0, 0), (0, 0), (1, 0), (3, 0), (5, 0)]),
                "taunt_received": ("Composure", 0, [(1, -3), (1, -2), (2, -1), (3, 0), (5, 0)]),
                "ally_hurt": ("Willpower", 18, [(1, -3), (1, -2), (2, -1), (4, 0), (6, 0)]),
                "dug_deep": ("Willpower", 18, [(0, -2), (0, -1), (2, 0), (4, 0), (6, 0)]),
            },
        )
        wound = TriggerDefinition.objects.get(name="escalation_spike_on_damage")
        self.assertEqual(
            (wound.event_name, wound.flow_definition.steps.get().variable_name),
            ("damage_applied", "world.combat.escalation.ally_hurt_spike_handler"),
        )
        berserk = ConditionTemplate.objects.get(name="Berserk")
        self.assertEqual(berserk.category.name, "Madness")
        self.assertEqual(
            (berserk.compulsion.wants, berserk.compulsion.check_type.name),
            (CompulsionWant.ATTACK_OPPONENT, "Resist compulsion"),
        )
        self.assertEqual(berserk.compulsion.bands.count(), 5)
        self.assertEqual(berserk.compulsion.forbidden.count(), 4)
        self.assertEqual(
            set(
                ConditionCheckModifier.objects.filter(condition=berserk).values_list(
                    "check_type__name", "modifier_value", "scales_with_severity"
                )
            ),
            {("flee", -1, True), ("Parley", -1, True)},
        )
        drift = DriftConfig.objects.get()
        self.assertEqual(drift.focus_check_type.name, "Concentration")
        self.assertEqual(drift.conflict_condition.name, "Resonance Conflict")
        self.assertEqual(drift.conflict_condition.default_duration_type, DurationType.SCENE)
        settling = DriftCorrectionConfig.objects.get()
        self.assertEqual(
            (settling.rite.name, settling.check_type.name, settling.check_difficulty_level),
            ("PLACEHOLDER settling rite", "Willpower", 1),
        )
        self.assertEqual(
            list(
                DriftCorrectionOutcomeShare.objects.order_by(
                    "outcome_tier__success_level"
                ).values_list("converted_share", flat=True)
            ),
            [Decimal(share) for share in ("0.00", "0.25", "0.50", "0.75", "1.00")],
        )
        self.assertEqual(thread_resonance_ritual().name, "PLACEHOLDER retuning rite")
        self.assertEqual(
            set(
                RitualComponentRequirement.objects.values_list(
                    "ritual__name", "matches_target_resonance", "quantity"
                )
            ),
            {("PLACEHOLDER settling rite", True, 1), ("PLACEHOLDER retuning rite", True, 1)},
        )
        # The tier at 15 holds a value of staff's own, so it stays.
        self.assertEqual(
            list(IntensityTier.objects.values_list("threshold", "control_modifier")),
            [(5, 0), (10, 0), (15, -4)],
        )
        self.assertEqual(
            dict(
                Consequence.objects.filter(
                    label__in=["Winded escape", "Cornered", "Stumbled badly"]
                ).values_list("label", "outcome_tier__name")
            ),
            {
                "Winded escape": "Partial Success",
                "Cornered": "Failure",
                "Stumbled badly": "Critical Failure",
            },
        )

    def test_a_rite_staff_already_made_gets_no_second_one(self) -> None:
        theirs = RitualFactory(
            name="Rite of the Still Water",
            execution_kind=RitualExecutionKind.SERVICE,
            service_function_path=SETTLING_RITE_SERVICE_PATH,
            flow=None,
        )

        self.press(follow=True)

        self.assertEqual(
            Ritual.objects.get(service_function_path=SETTLING_RITE_SERVICE_PATH), theirs
        )
        self.assertEqual(DriftCorrectionConfig.objects.get().rite, theirs)


class TheSettingsElevenFeaturesStillLacked(BeforeAnyPress):
    """#5662's tables: sunlight and hunger, the moon, covenant levels, honored deeds, standoffs,
    conjured walls, NPCs' social actions, layered species, companion defeat, sizing up a foe
    and level in magic.

    The scenario adds what production holds and the rows point at. Each test presses once and
    then asks the game, through the function play calls, whether the feature now answers.
    """

    #: The lines of the Required content page these groups clear.
    CLEARED = frozenset(
        {
            "companion-defeat-pool",
            "conjured-barrier-challenge",
            "consider-bias-direction-modifier-target",
            "covenant-level-thresholds",
            "legend-level-calibration",
            "rite-of-honors",
            "level-power-config",
            "moon-control-loss-trigger",
            "npc-resist-checks",
            "standoff-approaches",
            "standoff-config",
            "standoff-terms",
        }
    )

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        for name, category in (
            ("Intimidation", "Social"),
            ("Persuasion", "Social"),
            ("Seduction", "Social"),
            ("Deceive", "Social"),
            ("Composure", "Social"),
            ("Taunt", "Social"),
            ("Insight", "Mental"),
            ("Athletics", "Exploration"),
            (LEGACY_MOON_CONTROL_CHECK_NAME, "Species"),
        ):
            CheckTypeFactory(name=name, category=CheckCategoryFactory(name=category))
        for name in ("intimidation", "persuasion", "charm", "deception"):
            CapabilityTypeFactory(name=name)
        for name in ("menace", "allure"):
            ModifierTargetFactory(name=name, category=ModifierCategoryFactory(name="roll_modifier"))
        ModifierCategoryFactory(name="check")
        ConditionCategoryFactory(name="Social")
        ApplicationFactory(
            name="Ascend",
            capability=CapabilityTypeFactory(name="traversal"),
            target_property=PropertyFactory(name="elevated"),
        )
        DistinctionCategoryFactory(slug="physical", name="Physical")
        SocialConsentCategoryFactory(key="antagonism", name="All Antagonism")
        general = SocialConsentCategoryFactory(key="general", name="General")
        for key, name in (("intimidate", "Intimidate"), ("flirt", "Flirt")):
            ActionTemplateFactory(
                key=key,
                name=name,
                category=ActionCategory.SOCIAL,
                target_type=ActionTargetType.SINGLE,
                consent_category=general,
            )
        human = SpeciesFactory(name="Human")
        vampire = SpeciesFactory(name="Vampire")
        SpeciesFactory(name="Dhampir", parent=vampire)
        SpeciesFactory(name="Lycan")
        SpeciesFactory(name="Nox'alfar")
        BeginningsFactory(name="Peerage of Ariwn")
        cls.human_pk = human.pk
        flush_cache()

    def unmet(self) -> set[str]:
        """The keys of ``CLEARED`` the Required content page still lists as missing."""
        snapshot = self.client.get(reverse(PANEL)).context["snapshot"]
        missing = [*snapshot.missing_required, *snapshot.missing_tuning]
        return self.CLEARED & {row.dependency.key for row in missing}

    def newcomer(self, species: str) -> CharacterSheet:
        """A character of ``species``, given what character creation gives at the end."""
        sheet = CharacterSheetFactory(species=Species.objects.get(name=species))
        ResonanceFactory(name="Vola")
        provision_species_gifts(sheet, resonances=[Resonance.objects.get(name="Vola")])
        return sheet

    def test_the_page_warns_first_and_the_required_content_lines_clear(self) -> None:
        page = self.client.get(reverse(PAGE))
        for group in (
            "Sunlight and hunger",
            "The Lycan's moon",
            "Covenant levels",
            "Honored deeds",
            "Standoffs",
            "Conjured walls",
            "NPC social actions",
            "Companion defeat",
            "Level in magic",
            "Layered species",
        ):
            self.assertContains(page, escape(GROUP_NOTES[group]))
        self.assertEqual(self.unmet(), self.CLEARED)

        self.press(follow=True)

        self.assertEqual(self.unmet(), set())

    def test_nobody_is_paid_for_both_sunlight_drawbacks(self) -> None:
        self.press()
        human = CharacterSheetFactory(species=Species.objects.get(pk=self.human_pk))
        grant_distinction(
            human, Distinction.objects.get(slug=SUN_BANE_SLUG), origin=DistinctionOrigin.GAMEPLAY
        )
        with self.assertRaises(DistinctionExclusionError):
            grant_distinction(
                human,
                Distinction.objects.get(slug=SUN_ALLERGY_SLUG),
                origin=DistinctionOrigin.GAMEPLAY,
            )

    def test_new_vampires_dhampirs_and_lycans_carry_what_their_kind_does(self) -> None:
        self.press()

        vampire, dhampir, lycan = map(self.newcomer, ("Vampire", "Dhampir", "Lycan"))

        self.assertEqual(sun_sensitivity_for(vampire), SunSensitivity.BANE)
        self.assertEqual(sun_sensitivity_for(dhampir), SunSensitivity.ALLERGY)
        self.assertEqual(sun_sensitivity_for(lycan), SunSensitivity.NONE)
        self.assertEqual(
            [appetite_for(sheet) for sheet in (vampire, dhampir, lycan)],
            [AppetiteKind.BLOOD, AppetiteKind.BLOOD, AppetiteKind.NONE],
        )
        self.assertEqual(
            [is_moon_bound(sheet) for sheet in (vampire, dhampir, lycan)], [False, False, True]
        )
        upkeep = AppetiteUpkeep.objects.get()
        self.assertEqual(
            (upkeep.distinction.slug, upkeep.period, upkeep.amount, upkeep.floor_percent),
            ("appetite-blood", "weekly", 1, 10),
        )
        trigger = ControlLossTrigger.objects.get(fires_on=ControlLossFiresOn.MOON_PULL)
        self.assertEqual(trigger.check_type.name, LEGACY_MOON_CONTROL_CHECK_NAME)
        self.assertEqual((trigger.min_moon_pull, trigger.exempt_from_level), (6, 6))
        self.assertEqual(
            [
                (band.applies.name if band.applies else "", band.forces_form)
                for band in trigger.bands.order_by("outcome__success_level")
            ],
            [("Berserk", True), ("Berserk", True), ("", False), ("", False), ("", False)],
        )

    def test_species_the_sun_harms_start_under_a_parasol_and_a_hood(self) -> None:
        self.press()

        kit = {
            ("Black Parasol", "left_hand", "base"),
            ("Black Hooded Cloak", "head", "outer"),
            ("Black Hooded Cloak", "shoulders", "outer"),
            ("Black Hooded Cloak", "back", "outer"),
        }
        for species, has_on in (
            ("Vampire", kit),
            ("Dhampir", kit),
            ("Nox'alfar", kit),
            ("Human", set()),
        ):
            sheet = self.newcomer(species)
            # Run again, as a staff change of species does: no second set.
            provision_species_gifts(sheet)
            worn = sheet.equipped_items.exclude(equipment_layer=EquipmentLayer.SKIN)
            with self.subTest(species=species):
                self.assertEqual(
                    sorted(
                        worn.values_list(
                            "item_instance__template__name", "body_region", "equipment_layer"
                        )
                    ),
                    sorted(has_on),
                )

    def test_a_vampire_who_was_noxalfar_has_the_bane_alone(self) -> None:
        """The bane and the allergy cannot be held together, and the bane is the worse."""
        self.press()
        sheet = CharacterSheetFactory(
            species=Species.objects.get(name="Vampire"),
            base_species=Species.objects.get(name="Nox'alfar"),
        )
        provision_species_gifts(sheet, resonances=[ResonanceFactory(name="Vola")])

        self.assertEqual(self.sun_cards(sheet), ["bane-sunlight"])
        # Only the card is dropped: what else a species gives with it still arrives.
        gift = SpeciesGiftGrant.objects.get(species__name="Nox'alfar").gift
        self.assertTrue(CharacterGift.objects.filter(character=sheet, gift=gift).exists())

    def test_staff_change_a_living_character_to_a_species_the_sun_harms(self) -> None:
        """The bane replaces the allergy and never the other way, with one set of items."""
        self.press()
        warden = get_user_model().objects.get(pk=self.warden_pk)
        for before, after, held in (
            ("Human", "Vampire", "bane-sunlight"),
            ("Nox'alfar", "Vampire", "bane-sunlight"),
            ("Vampire", "Nox'alfar", "bane-sunlight"),
        ):
            sheet = self.newcomer(before)
            CharacterResonanceFactory(
                character_sheet=sheet, resonance=Resonance.objects.get(name="Vola")
            )
            staff_edit_sheet(sheet, {"species": Species.objects.get(name=after)}, edited_by=warden)
            owned = ItemInstance.objects.filter(
                holder_character_sheet=sheet, template__name__startswith="Black "
            )
            with self.subTest(before=before, after=after):
                self.assertEqual(self.sun_cards(sheet), [held])
                self.assertEqual(
                    sorted(item.template.name for item in owned),
                    ["Black Hooded Cloak", "Black Parasol"],
                )

    def test_creation_offers_no_card_that_clashes_with_the_species_own(self) -> None:
        self.press()
        bane = DistinctionOfferFactory(distinction=Distinction.objects.get(slug="bane-sunlight"))
        for species, offered in (("Human", True), ("Nox'alfar", False)):
            draft = CharacterDraftFactory(selected_species=Species.objects.get(name=species))
            with self.subTest(species=species):
                self.assertEqual(bane.pk in visible_offers(draft), offered)

    def sun_cards(self, sheet: CharacterSheet) -> list[str]:
        return sorted(
            sheet.distinctions.filter(distinction__slug__endswith="-sunlight").values_list(
                "distinction__slug", flat=True
            )
        )

    def test_either_piece_stops_the_burn_and_the_two_stop_it_for_good(self) -> None:
        """#6272's table for noon in the open, where the sun burns from 6 and staying out adds
        at most 4."""
        self.press()
        field = RoomProfileFactory(is_outdoor=True).objectdb

        for species, bare, one, two in (("Vampire", 11, 3, 1), ("Dhampir", 7, 0, 0)):
            for has_on, severity in (
                ((), bare),
                (("Black Parasol",), one),
                (("Black Hooded Cloak",), one),
                (("Black Parasol", "Black Hooded Cloak"), two),
            ):
                sheet = self.newcomer(species)
                sheet.equipped_items.exclude(item_instance__template__name__in=has_on).delete()
                sheet.character.equipped_items.invalidate()
                with (
                    self.subTest(species=species, has_on=has_on),
                    patch("world.species.sun_exposure.get_ic_phase", return_value=TimePhase.DAY),
                ):
                    exposure = felt_sun_exposure(sheet.character, field)
                    self.assertEqual(sun_severity(sun_sensitivity_for(sheet), exposure), severity)

    def test_a_vampire_sits_on_the_species_they_were_and_a_dhampir_is_born_to_one(self) -> None:
        self.press()

        vampire, dhampir = (Species.objects.get(name=name) for name in ("Vampire", "Dhampir"))
        self.assertEqual((vampire.is_layered, vampire.base_from_parent), (True, False))
        self.assertEqual((dhampir.is_layered, dhampir.base_from_parent), (True, True))
        self.assertIsNone(dhampir.parent)
        peerage = Beginnings.objects.get(name="Peerage of Ariwn")
        self.assertEqual(
            list(peerage.get_allowed_base_species().values_list("pk", flat=True)), [self.human_pk]
        )

    def test_an_npc_may_act_on_a_player_who_resists_with_composure(self) -> None:
        self.press()

        aimed = ActionTemplate.objects.filter(
            category=ActionCategory.SOCIAL, target_type=ActionTargetType.SINGLE
        )
        self.assertEqual(
            set(aimed.values_list("name", "resist_check_type__name", "consent_category__key")),
            {
                ("Intimidate", "Composure", "general"),
                ("Flirt", "Composure", "general"),
                ("Settle", "Composure", "general"),
                ("Taunt", "Composure", "taunt"),
            },
        )

    def test_covenants_deeds_standoffs_and_walls_take_the_listed_numbers(self) -> None:
        self.press()

        self.assertEqual(
            list(CovenantLevelThreshold.objects.values_list("level", "required_legend")),
            [
                (1, 0),
                (2, 100),
                (3, 300),
                (4, 600),
                (5, 1000),
                (6, 1500),
                (7, 2100),
                (8, 2800),
                (9, 3600),
                (10, 4500),
            ],
        )
        honors = {
            row.level: (row.honor_hares_required, row.honor_value_added, row.deed_title_threshold)
            for row in LegendLevelCalibration.objects.all()
        }
        self.assertEqual(set(honors), set(range(31)))
        self.assertEqual(honors[0], (1, 10, 100))
        self.assertEqual(honors[1], (1, 10, 100))
        self.assertEqual(honors[10], (1, 100, 550))
        self.assertEqual(
            list(
                StandoffApproach.objects.values_list(
                    "check_type__name", "is_verbal", "damages_morale", "casts_technique"
                )
            ),
            [
                ("Intimidation", False, True, False),
                ("Persuasion", True, False, False),
                ("Seduction", True, False, False),
                ("Deceive", True, False, False),
                ("Intimidation", False, True, True),
            ],
        )
        self.assertEqual(
            list(StandoffTerms.objects.values_list("effect", "critical_effect")),
            [("pass", "turn"), ("flee", "")],
        )
        settings = StandoffConfig.load()
        self.assertEqual(
            (settings.read_check_type.name, settings.terms_check_type.name),
            ("Insight", "Persuasion"),
        )
        wall = ChallengeTemplate.objects.get(name=CONJURED_BARRIER_CHALLENGE_NAME)
        (climb,) = wall.approaches.all()
        self.assertEqual((climb.application.name, climb.check_type.name), ("Ascend", "Athletics"))
        (passed,) = wall.challenge_consequences.all()
        self.assertEqual(
            (passed.consequence.outcome_tier.name, passed.resolution_type),
            ("Success", ResolutionType.DESTROY),
        )

    def test_a_companion_beaten_at_lethal_stakes_draws_one_of_three_fates(self) -> None:
        self.press()

        pool = ConsequencePool.objects.get(name=COMPANION_DEFEAT_POOL_NAME)
        self.assertEqual(
            {(c.label, c.weight, c.character_loss) for c in pool.cached_consequences},
            {
                ("companion_recover", 2, False),
                ("companion_stay_incapacitated", 3, False),
                ("companion_die", 1, True),
            },
        )

    def test_every_name_a_player_reads_says_placeholder(self) -> None:
        self.press()

        shown = [
            *Gift.objects.filter(kind=GiftKind.MINOR).values_list("name", flat=True),
            *Distinction.objects.values_list("name", flat=True),
            *DistinctionTag.objects.values_list("name", flat=True),
            *StandoffApproach.objects.values_list("name", flat=True),
            *StandoffTerms.objects.values_list("name", flat=True),
            *ChallengeApproach.objects.values_list("display_name", flat=True),
        ]
        settings = StandoffConfig.load()
        shown += [settings.pass_condition.name, settings.turn_condition.name]
        self.assertEqual(len(shown), 6 + 3 + 3 + 5 + 2 + 1 + 2)
        self.assertEqual([name for name in shown if not name.startswith("PLACEHOLDER ")], [])


#: #5669's table of vow specialties, in tenths of a level: what production held, then what the
#: button leaves. A specialty the issue does not name stays.
SPECIALTIES_BEFORE = {
    "warden-vow": {"defense_buff": 10, "mobility": 5},
    "fulmination-vow": {"damage_buff_self": 10, "perception": 3},
    "ambuscade-vow": {"concealment": 10, "mobility": 5},
    "cynosure-vow": {"charm": 10, "distraction": 10},
    "sage-vow": {"perception": 10, "weaken": 3},
    "lifeward-vow": {"cleanse": 10, "barrier": 5},
    "pathfinder-vow": {"perception": 10, "concealment": 5},
}
SPECIALTIES_AFTER = {
    "warden-vow": {"defense_buff": 15, "mobility": 5, "barrier": 15},
    "fulmination-vow": {"damage_buff_self": 10, "perception": 13, "strike": 15},
    "ambuscade-vow": {"concealment": 13, "mobility": 5, "strike": 15},
    "cynosure-vow": {"charm": 15, "distraction": 10, "hold": 15, "weaken": 13},
    "sage-vow": {"perception": 15, "weaken": 13, "damage_buff_ally": 13},
    "lifeward-vow": {"cleanse": 15, "barrier": 13, "mend": 15},
    "pathfinder-vow": {"perception": 15, "concealment": 13},
    "front-line-vow": {"strike": 15, "damage_buff_self": 13},
}
#: #5669's table of perks: the magnitude production held and the one the button leaves.
PERK_MAGNITUDES = {
    "The Payload": ("fulmination-vow", 20, 10),
    "Over Before It Begins": ("ambuscade-vow", 40, 20),
    "From Inside the Smile": ("ambuscade-vow", 30, 20),
    "The Finisher": ("ambuscade-vow", 20, 10),
    "Backstab": ("ambuscade-vow", 1, 10),
    "Opportunist's Strike": ("ambuscade-vow", 1, 10),
    "Every Eye Finds Me": ("cynosure-vow", 10, 10),
}
#: #5669's table of picks as (vow, thread level, price): 4 points, or 2 with a limit.
PICKS = [
    ("ambuscade-vow", 10, 2),
    ("ambuscade-vow", 10, 4),
    ("ambuscade-vow", 20, 2),
    ("ambuscade-vow", 30, 2),
    ("cynosure-vow", 10, 4),
    ("cynosure-vow", 10, 4),
    ("cynosure-vow", 20, 2),
    ("cynosure-vow", 30, 2),
    ("front-line-vow", 10, 2),
    ("fulmination-vow", 10, 4),
    ("fulmination-vow", 10, 4),
    ("fulmination-vow", 30, 2),
    ("lifeward-vow", 10, 4),
    ("lifeward-vow", 20, 2),
    ("lifeward-vow", 20, 2),
    ("sage-vow", 10, 4),
    ("sage-vow", 10, 4),
    ("sage-vow", 30, 2),
    ("warden-vow", 10, 2),
    ("warden-vow", 10, 4),
    ("warden-vow", 20, 2),
]


class BeforeTheSettingsStaffTypedIn(BeforeAnyPress):
    """What #5669's groups change or point at, with the values production held: vows, fighting
    styles, Traditions, training and the small settings.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls._make_what_vows_point_at()
        cls._make_vows()
        cls._make_styles_and_traditions()
        cls._make_settings()
        flush_cache()

    @classmethod
    def _make_what_vows_point_at(cls) -> None:
        ConditionCategoryFactory(name="Reactive")
        for name in (
            "Halo",
            "Signed",
            "Shocked",
            "Cowed",
            "Despair",
            "Betrayed",
            "Doubt",
            "Craving",
            "Exposed",
            "Charmed",
            "Immobilized",
            "Slowed",
            "Guarded",
        ):
            ConditionTemplateFactory(name=name, is_negative=False)
        for name in ("in agony", "tempted"):
            PropertyFactory(name=name, category=PropertyCategoryFactory(name="Mood"))
        for name in ("Lightning", "Psychic"):
            DamageTypeFactory(name=name)
        for name in ("strength", "stamina"):
            ModifierTargetFactory(
                name=name, category=ModifierCategoryFactory(name=STAT_CATEGORY_NAME)
            )
        for name in ("blood", "lightning", "silk"):
            GiftFactory(name=f"Gift of {name}", substance=SubstanceFactory(name=name))
        GiftFactory(name="Gift of shadow", substance=Substance.objects.get(name="shadow"))

    @classmethod
    def _make_vows(cls) -> None:
        for slug, specialties in SPECIALTIES_BEFORE.items():
            vow = CovenantRoleFactory(slug=slug, name=slug.removesuffix("-vow").title())
            for function, tenths in specialties.items():
                CovenantRoleTechniqueSpecialtyFactory(
                    covenant_role=vow, function=function, multiplier_tenths=tenths
                )
        for name, (slug, magnitude, _new) in PERK_MAGNITUDES.items():
            VowSituationalPerkFactory(
                covenant_role=CovenantRole.objects.get(slug=slug),
                name=name,
                beneficiary=PerkBeneficiary.SELF,
                magnitude_tenths=magnitude,
            )
        payload = VowSituationalPerk.objects.get(name="The Payload")
        VowSituationalPerkRungFactory(
            perk=payload,
            rung_number=2,
            extra_situation=Situation.TARGET_FOCUSED_ELSEWHERE,
            magnitude_tenths=20,
        )

    @classmethod
    def _make_styles_and_traditions(cls) -> None:
        for name in ("strength", "agility", "intellect", "perception"):
            StatTraitFactory(name=name)
        for name in ("Umbral Web", "Masque", "Envalan", "La Chasse", "Unbound"):
            TraditionFactory(name=name)
        cls.dance_pk = CombatStyleFactory(name="The Deadly Dance", armor_share_tenths=3).pk
        for kind, number, share, stat, gear in (
            ("Barrier", 1, 4, "presence", (GearArchetype.ROBE, GearArchetype.SHIELD)),
            (
                "Evasion",
                2,
                4,
                "agility",
                (
                    GearArchetype.LIGHT_ARMOR,
                    GearArchetype.MEDIUM_ARMOR,
                    GearArchetype.MELEE_ONE_HAND,
                ),
            ),
        ):
            name = f"Placeholder {kind} Style {number}"
            style = CombatStyleFactory(
                name=name,
                skill=SkillFactory(name=name, category=TraitCategory.MAGIC),
                armor_share_tenths=share,
                hit_stat=Trait.objects.get(name=stat),
            )
            for archetype in gear:
                CombatStyleGearFactory(style=style, gear_archetype=archetype)

    @classmethod
    def _make_settings(cls) -> None:
        creation = ModifierCategoryFactory(name="character_creation")
        ModifierTargetFactory(name="magic_training_points", category=creation)
        for slug, cost in (("tradition-training", 1), ("orphaned-tradition", -5), ("unbound", -75)):
            DistinctionFactory(slug=slug, name=slug, cost_per_rank=cost)
        stat, check, roll = (
            ModifierCategoryFactory(name=name) for name in ("stat", "check", "roll_modifier")
        )
        DistinctionEffectFactory(
            distinction=DistinctionFactory(slug="center-of-attention"),
            target=ModifierTargetFactory(name="stealth", category=stat),
            value_per_rank=-20,
        )
        ModifierTargetFactory(name="stealth", category=check)
        ModifierTargetFactory(name="allure", category=ModifierCategoryFactory(name="gear_percent"))
        DistinctionEffectFactory(
            distinction=DistinctionFactory(slug="attractive"),
            target=ModifierTargetFactory(name="allure", category=roll),
            value_per_rank=2,
        )
        DistinctionCategoryFactory(slug="physical", name="Physical")
        SpeciesFactory(name="Vampire")
        CheckTypeFactory(name="Ceremony Rites", category=CheckCategoryFactory(name="Social"))
        VitalsConsequenceConfig.objects.create(
            pk=1,
            knockout_base_difficulty_level=1,
            death_base_difficulty_level=2,
            wound_base_difficulty_level=1,
            wake_base_difficulty_level=1,
        )
        FleeConfig.objects.create(
            pk=1, base_difficulty_level=1, check_type=CheckTypeFactory(name="Flee")
        )
        DreamPerilConfig.objects.create(pk=1, resist_difficulty_level=1)
        TechniqueStyleFactory(name="Susurration", cast_concealment=0)
        ModifierTargetFactory(
            name="evocation", category=stat, target_trait=SkillFactory(name="Incantation")
        )

    def style(self, number: str) -> CombatStyle:
        return CombatStyle.objects.get(skill__name=f"Placeholder {number}")

    def gear(self, style: CombatStyle) -> set[str]:
        return set(style.gear.values_list("gear_archetype", flat=True))


class RowsReadOrNamedBeforeThatPress(BeforeTheSettingsStaffTypedIn):
    """What a press leaves of rows the game already read or staff already named (#5669)."""

    def test_a_perk_and_a_card_read_before_the_press_show_it_at_once(self) -> None:
        strike = VowSituationalPerk.objects.get(name="Opportunist's Strike")
        training = Distinction.objects.get(slug="tradition-training")
        self.assertEqual((strike.cached_situations, training.cached_effects), ([], []))

        self.press()

        self.assertEqual(
            [row.situation for row in strike.cached_situations], [Situation.ENEMY_HELD_BY_ALLY]
        )
        self.assertEqual(
            [(effect.target.name, effect.value_per_rank) for effect in training.cached_effects],
            [("magic_training_points", 20)],
        )

    @tag("regression")
    def test_a_value_staff_already_have_in_a_row_of_their_own_is_reported(self) -> None:
        """Regression for #5669. The database refused the second row of one gear kind, and the
        whole press was lost."""
        style = self.style("Evasion Style 2")
        CombatStyleGearFactory(style=style, gear_archetype=GearArchetype.UNARMED)
        listed = ChangeSpec(
            group="Gear",
            label="Evasion Style 2: gear",
            model=CombatStyleGear,
            lookup={"style__name": style.name, "gear_archetype": GearArchetype.MELEE_ONE_HAND},
            old={"gear_archetype": GearArchetype.MELEE_ONE_HAND},
            new={"gear_archetype": GearArchetype.UNARMED},
        )

        done = press_list((listed,), ("Gear",))

        self.assertEqual([row.label for row in done.refused], ["Evasion Style 2: gear"])
        self.assertIn(GearArchetype.MELEE_ONE_HAND, self.gear(style))

    def test_a_starting_style_staff_named_is_still_the_listed_one(self) -> None:
        self.press()
        style = CombatStyle.objects.get(name="PLACEHOLDER lance, mitigation")
        style.name, style.armor_share_tenths = "Written by staff", 7
        style.save()
        before = CombatStyle.objects.count()

        self.press()

        style = CombatStyle.objects.get(pk=style.pk)
        self.assertEqual((style.name, style.armor_share_tenths), ("Written by staff", 7))
        self.assertEqual(CombatStyle.objects.count(), before)


class TheSettingsStaffStillTypedIn(BeforeTheSettingsStaffTypedIn):
    """#5669's tables after one press, compared with what the issue lists."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.press_once()

    def test_the_vows_take_the_listed_specialties_and_perks(self) -> None:
        held: dict[str, dict[str, int]] = {}
        for slug, function, tenths in CovenantRoleTechniqueSpecialty.objects.values_list(
            "covenant_role__slug", "function", "multiplier_tenths"
        ):
            held.setdefault(slug, {})[function] = tenths
        self.assertEqual(held, SPECIALTIES_AFTER)
        sage = CovenantRole.objects.get(slug="sage-vow")
        self.assertEqual((sage.reveals_weakness, sage.enhances_assessment), (True, True))
        self.assertEqual(
            dict(
                VowSituationalPerk.objects.filter(name__in=PERK_MAGNITUDES).values_list(
                    "name", "magnitude_tenths"
                )
            ),
            {name: new for name, (_vow, _old, new) in PERK_MAGNITUDES.items()},
        )
        step = VowSituationalPerkRung.objects.get(perk__name="The Payload")
        self.assertEqual(
            (step.extra_situation, step.magnitude_tenths),
            (Situation.ALLY_INTERCEPTED_FOR_ME, 30),
        )
        self.assertEqual(
            VowSituationalPerk.objects.get(name="Every Eye Finds Me").beneficiary,
            PerkBeneficiary.WHOLE_GROUP,
        )

    def test_each_vow_takes_its_listed_strengths(self) -> None:
        """#5967: a vow's defense is one size, on every combat row that is a defense."""
        held: dict[str, dict[str, int]] = {}
        for slug, target, size, per_level in CovenantRoleBonus.objects.values_list(
            "covenant_role__slug", "modifier_target__name", "size", "bonus_per_level"
        ):
            held.setdefault(slug, {})[target] = size
            self.assertEqual(per_level, 0)
            self.assertIn(target, COVENANT_LEVEL_TARGETS)
        large, full, great = 50, 100, 150
        listed = {
            "warden-vow": (great, large),
            "front-line-vow": (full, full),
            "ambuscade-vow": (large, full),
            "fulmination-vow": (large, full),
            "lifeward-vow": (full, large),
            "cynosure-vow": (large, large),
            "sage-vow": (large, large),
            "pathfinder-vow": (large, large),
        }
        expected = {
            slug: {
                **dict.fromkeys(("defense", "toughness", "barrier"), defense),
                **dict.fromkeys(("attack", "damage"), offense),
            }
            for slug, (defense, offense) in listed.items()
        }
        expected["lifeward-vow"]["healing"] = great
        self.assertEqual(held, expected)

    def test_the_front_line_vow_can_be_sworn_and_hits_harder_in_melee(self) -> None:
        vow = CovenantRole.objects.get(slug="front-line-vow")
        self.assertEqual(
            (vow.sword_weight, vow.shield_weight, vow.crown_weight, vow.speed_rank),
            (Decimal("0.7"), Decimal("0.2"), Decimal("0.1"), 6),
        )
        self.assertEqual(
            dict(vow.vow_stat_scalings.values_list("modifier_target__name", "bonus_per_level")),
            {"strength": 2, "stamina": 1},
        )
        melee = vow.situational_perks.get(situations__situation=Situation.IN_MELEE)
        self.assertEqual((melee.magnitude_tenths, melee.beneficiary), (10, PerkBeneficiary.SELF))
        self.assertEqual(
            [(rung.extra_situation, rung.magnitude_tenths) for rung in melee.cached_rungs],
            [(Situation.ENEMY_HELD_BY_ALLY, 20)],
        )

    def test_every_pick_has_its_level_its_price_and_one_row_of_its_own(self) -> None:
        picks = list(VowFocusPick.objects.select_related("target_covenant_role"))
        self.assertEqual(
            sorted(
                (pick.target_covenant_role.slug, pick.min_thread_level, perk_cost(pick))
                for pick in picks
            ),
            PICKS,
        )
        self.assertEqual(
            {
                pick.name: pick.situational_perks.count() + pick.added_effects.count()
                for pick in picks
            },
            {pick.name: 1 for pick in picks},
        )

    def test_the_marking_ward_signs_whoever_hits_the_ally_it_is_on(self) -> None:
        (laid,) = VowAddedEffectAppliedCondition.objects.filter(
            effect__covenant_role__slug="warden-vow", effect__function="barrier"
        )
        self.assertEqual(laid.target_kind, ConditionTargetKind.ALLY)
        self.assertEqual(laid.condition.retaliation_condition.name, "Signed")
        self.assertFalse(laid.condition.is_negative)

    def test_the_press_leaves_the_old_placeholder_styles_alone(self) -> None:
        """Staff delete them in admin (#5961), and the old links do not come back."""
        evasion = self.style("Evasion Style 2")
        self.assertEqual((evasion.armor_share_tenths, evasion.taught_by.count()), (4, 0))
        self.assertIsNone(CombatStyle.objects.get(pk=self.dance_pk).hit_stat)

    def test_a_tradition_favors_its_gifts_and_training_gives_skill_points(self) -> None:
        web = Tradition.objects.get(name="Umbral Web")
        self.assertEqual(
            [affinity.name for affinity in web.favored_affinities.all()], [AFFINITY_ABYSSAL]
        )
        self.assertEqual(
            set(web.gift_grants.values_list("gift__name", flat=True)),
            {"Gift of silk", "Gift of shadow"},
        )
        lines = list(SchoolingLine.objects.all())
        self.assertEqual(schooling_training_points(lines), {0: 0, 1: 20, 2: 40})
        self.assertEqual(
            {line.state: line.price for line in TraditionStateLine.objects.all()},
            {"living_masters": 0, "teachers_gone": -5, "self_taught": -75},
        )

    def test_a_new_vampire_has_fangs_that_cannot_be_taken_off(self) -> None:
        sheet = CharacterSheetFactory(species=Species.objects.get(name="Vampire"))
        provision_species_gifts(sheet, resonances=[Resonance.objects.get(name="Praedari")])

        fangs = ItemInstance.objects.get(
            holder_character_sheet=sheet, natural_weapon_gift__isnull=False
        )
        self.assertEqual(fangs.template.gear_archetype, GearArchetype.UNARMED)
        self.assertEqual(
            list(fangs.equipped_slots.values_list("body_region", "equipment_layer")),
            [("face", "skin")],
        )
        with self.assertRaises(NaturalWeaponNotRemovable):
            require_removable(fangs)

    def test_the_small_settings_take_the_listed_values(self) -> None:
        survival = VitalsConsequenceConfig.objects.get(pk=1)
        self.assertEqual(
            (
                survival.knockout_base_difficulty_level,
                survival.death_base_difficulty_level,
                survival.wound_base_difficulty_level,
                survival.wake_base_difficulty_level,
                FleeConfig.objects.get(pk=1).base_difficulty_level,
                DreamPerilConfig.objects.get(pk=1).resist_difficulty_level,
            ),
            (0, 1, 0, 0, 0, 0),
        )
        self.assertEqual(CheckType.objects.get(name="Ceremony Rites").category.name, "Faith")
        self.assertEqual(TechniqueStyle.objects.get(name="Susurration").cast_concealment, 2)
        self.assertEqual(
            {
                name: ConditionTemplate.objects.get(name=name).is_negative
                for name in ("Exposed", "Berserk", "Angry", "Guarded", "Halo")
            },
            {"Exposed": True, "Berserk": True, "Angry": True, "Guarded": False, "Halo": False},
        )
        self.assertEqual(
            set(
                DistinctionEffect.objects.filter(
                    distinction__slug__in=("center-of-attention", "attractive")
                ).values_list("target__category__name", "target__name", "value_per_rank")
            ),
            {("check", "stealth", -20), ("roll_modifier", "allure", 5)},
        )
        self.assertEqual(
            ModifierTarget.get_for_trait(Skill.objects.get(name="Incantation")).name, "incantation"
        )

    def test_every_new_name_a_player_reads_says_placeholder(self) -> None:
        shown = [
            CovenantRole.objects.get(slug="front-line-vow").name,
            *VowFocusPick.objects.values_list("name", flat=True),
            *RelationshipTier.objects.values_list("name", flat=True),
            # The parasol and the cloak have the names the owner gave them (#6272).
            *ItemTemplate.objects.exclude(name__startswith="Black ").values_list("name", flat=True),
            *ItemTemplate.objects.filter(name__startswith="Black ").values_list(
                "description", flat=True
            ),
            *TraditionStateLine.objects.values_list("entry_line", flat=True),
            *SchoolingLine.objects.values_list("name", flat=True),
            *SchoolingLine.objects.values_list("player_line", flat=True),
        ]
        for name, line in VowSituationalPerk.objects.exclude(name__in=PERK_MAGNITUDES).values_list(
            "name", "announce_template"
        ):
            shown += [name, line]
        self.assertEqual([text for text in shown if not text.startswith("PLACEHOLDER ")], [])


class ARowThatExistsIsNeverWrittenTo(BeforeAnyPress):
    def test_a_tier_staff_set_at_another_level_keeps_its_level_and_gets_its_awards(self) -> None:
        listed_before = len(missing_default_rows())
        success = CheckOutcomeFactory(
            name="Success", success_level=7, description="Dan's words", display_template="x"
        )
        physical = PropertyCategoryFactory(name="Physical", description="Dan's words")

        # Both rows are ones the press would have created, so the list is two shorter.
        self.assertEqual(len(missing_default_rows()), listed_before - 2)
        self.press()

        success.refresh_from_db()
        physical.refresh_from_db()
        self.assertEqual(
            (success.success_level, success.description, success.display_template),
            (7, "Dan's words", "x"),
        )
        self.assertEqual(physical.description, "Dan's words")
        self.assertIsNone(physical.written_by)
        self.assertEqual(CheckOutcome.objects.filter(name="Success").count(), 1)
        self.assertEqual(KindledDeedAward.objects.get(outcome_tier=success).amount, 4)

    def test_a_tier_spelled_in_another_case_counts_as_present_and_gets_its_awards(self) -> None:
        """The readers of the outcome names match them with the case ignored."""
        spectacular = CheckOutcomeFactory(name="Spectacular success", success_level=3)
        partial = CheckOutcomeFactory(name="partial success", success_level=0)

        self.press()

        names = CheckOutcome.objects.values_list("name", flat=True)
        self.assertEqual(len([n for n in names if n.casefold() == "spectacular success"]), 1)
        self.assertEqual(len([n for n in names if n.casefold() == "partial success"]), 1)
        spectacular.refresh_from_db()
        self.assertEqual(spectacular.name, "Spectacular success")
        self.assertEqual(KindledDeedAward.objects.get(outcome_tier=partial).amount, 2)

    def test_a_charged_place_row_for_another_affinity_does_not_hide_the_abyssal_one(self) -> None:
        """``place_kindles`` reads the row of the caster's affinity."""
        celestial = AffinityFactory(name="Celestial")
        KindlingSituationFactory(
            resonance=None, for_affinity=celestial, situation="place_charged", strength=3
        )

        self.press()

        abyssal = KindlingSituation.objects.get(
            situation="place_charged", for_affinity__name=AFFINITY_ABYSSAL
        )
        self.assertIsNone(abyssal.strength)
        other = KindlingSituation.objects.get(situation="place_charged", for_affinity=celestial)
        self.assertEqual(other.strength, 3)

    def test_a_press_that_fails_after_taking_over_a_bonus_row_gives_it_back_to_the_cache(
        self,
    ) -> None:
        """The Villainy skill takes over the unattached ``villainy`` bonus row; the press then
        fails and rolls the skill back, so the cached row must not still name that skill.
        The error is not the database's own."""
        stat = ModifierCategoryFactory(name=STAT_CATEGORY_NAME)
        bonus_pk = ModifierTargetFactory(name="villainy", category=stat, target_trait=None).pk
        link = _Press._link

        def fail_on_a_path(press, spec):
            if spec.model is Path:
                msg = "broken"
                raise LookupError(msg)
            return link(press, spec)

        with (
            patch.object(_Press, "_link", fail_on_a_path),
            self.assertRaises(LookupError),
        ):
            self.press()

        self.assertFalse(Skill.objects.filter(name="Villainy").exists())
        self.assertIsNone(ModifierTarget.objects.get(pk=bonus_pk).target_trait_id)

    def test_a_condition_and_a_pool_the_game_already_read_answer_with_what_the_press_added(
        self,
    ) -> None:
        """Both keep a list for as long as the server runs. A list read before the press would
        leave Shielded with no trigger, and Taunt with nothing to draw, until a restart."""
        shielded = ConditionTemplateFactory(name="Shielded")
        pool = ConsequencePool.objects.create(name="Social: Taunt")
        self.assertEqual(shielded.reactive_handler.reactive_trigger_definitions, [])
        self.assertEqual(pool.cached_consequences, [])

        with self.captureOnCommitCallbacks(execute=True):
            self.press()

        (trigger,) = shielded.reactive_handler.reactive_trigger_definitions
        self.assertEqual(trigger.flow_definition.name, "shielded_halve_damage")
        self.assertEqual(
            [draw.label for draw in pool.cached_consequences],
            ["The taunt falls flat", "It stings, but they shrug it off", "The words cut deep"],
        )

    def test_a_fury_config_that_production_lacks_is_created_naming_berserk(self) -> None:
        FuryConfig.objects.get(pk=1).delete()
        listed = [r for r in missing_default_rows() if r.spec.model is FuryConfig]
        self.assertEqual([(r.action, bool(r.blocked_by)) for r in listed], [("Create", False)])

        self.press()
        created = FuryConfig.objects.get(pk=1)
        self.assertEqual(created.berserk_condition.name, "Berserk")
        self.assertEqual(created.default_berserk_duration_rounds, 3)

        self.assertEqual([r for r in missing_default_rows() if r.spec.model is FuryConfig], [])

    def test_a_missing_fury_config_waits_while_there_is_no_berserk_condition(self) -> None:
        FuryConfig.objects.get(pk=1).delete()
        ConditionTemplate.objects.get(name="Berserk").delete()

        pressed = self.press(follow=True)

        self.assertContains(pressed, "needs the condition template Berserk row first")
        self.assertFalse(FuryConfig.objects.exists())

    def test_a_press_that_fails_part_way_leaves_the_cached_rows_as_the_table_has_them(self) -> None:
        """The rows the press filled before the failure read blank again, and the next press
        fills them (a stale filled copy would make it skip them and say they were done)."""
        link = _Press._link

        def fail_on_a_path(press, spec):
            if spec.model is Path:
                msg = "broken"
                raise DatabaseError(msg)
            return link(press, spec)

        # Arderi's feeling and Steel's arena are filled before the first Path link fails.
        with (
            patch.object(_Press, "_link", fail_on_a_path),
            self.assertRaises(DatabaseError),
        ):
            self.press()

        self.assertIsNone(Resonance.objects.get(pk=self.arderi_pk).feeling)
        self.assertIsNone(Path.objects.get(pk=self.steel_pk).action_category)

        self.press()

        self.assertEqual(Resonance.objects.get(pk=self.arderi_pk).feeling.name, "delighted")
        self.assertEqual(Path.objects.get(pk=self.steel_pk).action_category, "physical")
        self.assertEqual(
            list(Path.objects.get(pk=self.steel_pk).stats.values_list("name", flat=True)),
            ["stamina"],
        )

    def test_a_corruption_config_staff_made_is_left_and_no_second_is_made(self) -> None:
        CorruptionConfig.objects.create(pk=1, full_corruption_from_share=33)

        self.press()

        self.assertEqual(
            list(CorruptionConfig.objects.values_list("pk", "full_corruption_from_share")),
            [(1, 33)],
        )


class AfterThePress(AfterOnePress):
    def test_the_numbers_are_the_ones_the_issue_gives(self) -> None:
        def by_tier(model: type[models.Model], column: str) -> dict[str, object]:
            return {row.outcome_tier.name: getattr(row, column) for row in model.objects.all()}

        self.assertIn(
            f"Created {ROWS_MADE} rows, filled {COLUMNS_FILLED} fields, "
            f"added {LINKS_ADDED} links and changed {VALUES_CHANGED} values",
            self.first_report,
        )
        self.assertEqual(
            dict(CheckOutcome.objects.values_list("name", "success_level")),
            {
                "Critical Failure": -2,
                "Failure": -1,
                "Partial Success": 0,
                "Success": 1,
                "Critical Success": 2,
                "Spectacular Success": 3,
                "Inhumanly Successful": 4,
            },
        )
        self.assertEqual(
            {
                row.outcome_tier.name: (row.percent_blocked, row.anima_per_ten_blocked)
                for row in LethalDamageAnimaAward.objects.all()
            },
            {
                "Critical Success": (100, 2),
                "Success": (100, 5),
                "Partial Success": (100, 10),
                "Failure": (50, 10),
                "Critical Failure": (0, 0),
            },
        )
        self.assertEqual(
            by_tier(KindledDeedAward, "amount"),
            {"Partial Success": 2, "Success": 4, "Critical Success": 6},
        )
        self.assertEqual(
            by_tier(FuryDegreeShare, "intensity_percent"),
            {
                "Critical Failure": 0,
                "Failure": 0,
                "Partial Success": 50,
                "Success": 100,
                "Critical Success": 150,
            },
        )
        self.assertEqual(
            by_tier(SineatingOutcomeAward, "earned_share"),
            {
                "Critical Failure": Decimal("0.00"),
                "Failure": Decimal("0.25"),
                "Partial Success": Decimal("0.50"),
                "Success": Decimal("1.00"),
                "Critical Success": Decimal("1.50"),
            },
        )
        self.assertEqual(
            by_tier(LessonOutcomeAward, "bonus_development_points"),
            {
                "Critical Failure": 0,
                "Failure": 0,
                "Partial Success": 0,
                "Success": 12,
                "Critical Success": 20,
            },
        )
        resonance = {
            row.outcome_tier.name: (row.gain_bonus_percent, row.spend_worth_percent)
            for row in ResonanceCheckAward.objects.all()
        }
        self.assertEqual(resonance["Critical Success"], (50, 160))
        self.assertEqual(resonance["Success"], (25, 130))
        self.assertEqual(resonance["Failure"], (0, 100))
        self.assertEqual(ModifierTaper.objects.count(), 19)
        self.assertEqual(
            set(ModifierTaper.objects.values_list("ratio", "floor")),
            {(Decimal("0.8750"), Decimal("0.6667"))},
        )
        self.assertEqual(ModifierTaper.objects.filter(lane=ModifierLane.CHECK).count(), 7)
        self.assertEqual(
            dict(RiskCalibration.objects.values_list("risk", "legend_award")),
            {"low": 0, "moderate": 0, "high": 0, "extreme": 0},
        )
        self.assertEqual(
            set(OpponentTierTemplate.objects.values_list("tier", flat=True)),
            {"swarm", "mook", "elite", "boss", "hero_killer"},
        )
        mortal = CapabilityType.objects.filter(innate_level_tenths=10)
        self.assertEqual(mortal.count(), 6)
        # The issue's five, and the one the Path of Tomes utility grants (#5965).
        self.assertEqual(CapabilityType.objects.filter(innate_level_tenths=0).count(), 6)
        self.assertEqual(CorruptionConfig.objects.get().full_corruption_from_share, 60)
        self.assertEqual(CorruptionConfig.objects.get().pk, 1)
        self.assertEqual(AuraPowerConfig.objects.get(pk=1).affinity_edge_percent, 25)
        self.assertEqual(StatDefinition.objects.count(), 3)
        self.assertEqual(
            PropertyDurability.objects.get(property__name="Unreinforced Thing").default_level, 1
        )
        self.assertTrue(PropertyDurability.objects.filter(property__name="Conjured Barrier"))
        self.assertEqual(
            set(
                Property.objects.filter(
                    name__in=["Unreinforced Thing", "Conjured Barrier"]
                ).values_list("category__name", flat=True)
            ),
            {"Physical"},
        )
        self.assertEqual(
            Property.objects.get(name="opens_dreamside").category.name, "Condition Effect"
        )
        thread = KindlingSituation.objects.get(situation="thread_tie_in_danger")
        self.assertIsNone(thread.resonance)
        self.assertIsNone(thread.for_affinity)
        place = KindlingSituation.objects.get(situation="place_charged")
        self.assertEqual(place.for_affinity.name, AFFINITY_ABYSSAL)
        self.assertIsNone(place.strength)
        self.assertEqual(place.reason_text, "")

    def test_rows_are_credited_and_logged_under_whoever_pressed(self) -> None:
        additions = LogEntry.objects.filter(user_id=self.warden_pk, action_flag=ADDITION)
        self.assertEqual(additions.count(), ROWS_MADE)
        credited = 0
        for entry in additions:
            row = entry.get_edited_object()
            if isinstance(row, CreditedContent):
                self.assertEqual(row.written_by.name, "warden", str(row))
                credited += 1
        self.assertGreater(credited, 80)
        # A filled column and an added link are changes to a row staff made: the row keeps its
        # writer, and the log says what the press did.
        changes = LogEntry.objects.filter(user_id=self.warden_pk, action_flag=CHANGE)
        self.assertEqual(changes.count(), COLUMNS_FILLED + LINKS_ADDED + VALUES_CHANGED)
        self.assertEqual(Path.objects.get(pk=self.steel_pk).written_by, None)

    def test_a_second_press_does_nothing(self) -> None:
        before = snapshot()
        logged = LogEntry.objects.filter(user_id=self.warden_pk).count()

        again = self.press(follow=True)

        self.assertEqual(snapshot(), before)
        self.assertEqual(LogEntry.objects.filter(user_id=self.warden_pk).count(), logged)
        self.assertContains(again, "Nothing was created, filled, linked or changed.")
        self.assertNotContains(again, "Created ")
        self.assertEqual([row for row in missing_default_rows() if not row.blocked_by], [])

    def test_the_three_skills_and_their_styleable_bonus_rows(self) -> None:
        skills = {
            name: Skill.objects.get(name=name) for name in ("Villainy", "Heroism", "Reflection")
        }

        for name, skill in skills.items():
            self.assertEqual(skill.category, "magic", name)
            target = ModifierTarget.objects.get(target_trait=skill)
            self.assertTrue(target.is_styleable, name)
            self.assertEqual(target.written_by.name, "warden", name)
        self.assertEqual(
            {a.name: a.skill and a.skill.name for a in Affinity.objects.select_related("skill")},
            {"Abyssal": "Villainy", "Celestial": "Heroism", "Primal": "Reflection"},
        )
        # Only the bonus rows this press made are flagged: these three and the styles'.
        flagged = ModifierTarget.objects.filter(is_styleable=True)
        self.assertEqual(flagged.exclude(name__startswith="placeholder_").count(), 3)

    def test_the_feelings_substances_and_gifts_are_made_as_the_issue_lists_them(self) -> None:
        feelings = Property.objects.filter(category__name="Feelings")
        self.assertEqual(feelings.count(), 12)  # fearful was staff's own and stays in Mood
        self.assertEqual(Property.objects.get(name="fearful").category.name, "Mood")
        self.assertEqual(
            set(
                ConditionTemplate.objects.get(name="Smitten").properties.values_list(
                    "name", flat=True
                )
            ),
            {"enthralled", "delighted"},
        )
        self.assertEqual(
            set(
                ConditionTemplate.objects.get(name="Frightened").properties.values_list(
                    "name", flat=True
                )
            ),
            {"fearful", "mood ring", "harmful"},
        )
        fire = Substance.objects.get(name="fire")
        self.assertEqual(
            (fire.stat_key, fire.direction, fire.property.name), ("heat", "rising", "fiery")
        )
        venom = Substance.objects.get(name="venom")
        self.assertEqual(
            (venom.stat_key, venom.direction, venom.property.name), ("", "", "venomous")
        )
        self.assertEqual(Property.objects.get(name="fiery").category.name, "Elemental")
        pairs = {
            (r.substance_a.name, r.substance_b.name, r.kind)
            for r in SubstanceRelation.objects.select_related("substance_a", "substance_b")
        }
        self.assertEqual(len(pairs), 9)
        self.assertIn(("shadow", "light", "opposed"), pairs | {(b, a, k) for a, b, k in pairs})
        self.assertEqual(Gift.objects.get(name="Pyromancy").substance.name, "fire")
        umbra = Gift.objects.get(name="Umbramancy")
        self.assertEqual(
            (umbra.substance.name, umbra.kind, umbra.description), ("shadow", GiftKind.MAJOR, "")
        )
        self.assertFalse(Gift.objects.filter(name="Lucimancy"))

    def test_the_kindling_fury_damage_and_theme_rows(self) -> None:
        situations = KindlingSituation.objects.filter(situation="target_in_state_they_caused")
        self.assertEqual(
            set(situations.values_list("resonance__name", flat=True)), {"Praedari", "Saevus"}
        )
        self.assertEqual(set(situations.values_list("strength", flat=True)), {None})
        self.assertEqual(KindlingConfig.objects.get(pk=1).harm_property.name, "harmful")
        self.assertEqual(
            list(
                FuryTier.objects.values_list(
                    "name",
                    "depth",
                    "control_surrendered",
                    "base_check_difficulty_level",
                    "berserk_severity",
                )
            ),
            [
                ("PLACEHOLDER 1", 1, 3, 0, 0),
                ("PLACEHOLDER 2", 2, 6, 1, 0),
                ("PLACEHOLDER 3", 3, 10, 2, 1),
            ],
        )
        self.assertEqual(FuryConfig.objects.get(pk=1).berserk_condition.name, "Berserk")
        physical = DamageType.objects.get(name="Physical")
        for name in ("Water", "Blood", "Deathly"):
            made = DamageType.objects.get(name=name)
            self.assertEqual(
                (made.wound_pool_id, made.death_pool_id),
                (physical.wound_pool_id, physical.death_pool_id),
            )
        self.assertEqual(
            set(MissionTheme.objects.values_list("name", flat=True)),
            {
                "Oppression",
                "Captivity",
                "Revelry",
                "A crown at stake",
                "Hidden knowledge",
                "Deception",
            },
        )

    def test_the_anima_ritual_teacher_comes_with_its_lesson_and_no_npc_is_placed(self) -> None:
        """#5603: "Critical Failure and Failure each get one outcome with a tier 1 cosmetic Mage
        Scar. Critical Success gets one outcome with no effect... Every name reads PLACEHOLDER.
        No NPC is placed, so players see nothing. The rows are matched by offer kind, so
        renaming them never brings the placeholders back."
        """
        details = AnimaRitualOfferDetails.objects.get()
        offer = details.offer
        # What staff save in admin passes its own rules as the press left it.
        offer.full_clean()
        details.full_clean()
        self.assertEqual(offer.kind, "anima_ritual")
        outcomes = {
            entry.consequence.outcome_tier.name: list(
                entry.consequence.effects.values_list(
                    "effect_type", "condition_severity", "scar_is_cosmetic"
                )
            )
            for entry in details.consequence_pool.entries.all()
        }
        scar = [("magical_scars", 1, True)]
        self.assertEqual(
            outcomes, {"Critical Failure": scar, "Failure": scar, "Critical Success": []}
        )
        names = [offer.role.name, offer.label, details.consequence_pool.name]
        names += details.consequence_pool.entries.values_list("consequence__label", flat=True)
        for name in names:
            self.assertTrue(name.startswith("PLACEHOLDER"), name)
        self.assertFalse(Functionary.objects.exists())
        # All that is left for staff to do before she can teach is to place her.
        teacher = next(dep for dep in rc._declarations() if dep.key == "anima-ritual-teacher")
        self.assertEqual(
            teacher.probe.resolve(None).missing,
            ("No NPC who teaches the anima ritual stands in a published room",),
        )

        for row, column in (
            (offer.role, "name"),
            (offer, "label"),
            (details.consequence_pool, "name"),
        ):
            setattr(row, column, f"Staff {column}")
            row.save()
        self.press()

        self.assertEqual(NPCRole.objects.get(offers__kind="anima_ritual").name, "Staff name")
        self.assertEqual(NPCServiceOffer.objects.get(kind="anima_ritual").label, "Staff label")
        self.assertFalse(NPCRole.objects.filter(name__startswith="PLACEHOLDER"))
        self.assertFalse(ConsequencePool.objects.filter(name="PLACEHOLDER anima ritual lesson"))

    def test_a_teacher_staff_deleted_stays_deleted(self) -> None:
        """#5640: "A row the owner deletes stays deleted." Her offer went with her."""
        NPCRole.objects.get(offers__kind="anima_ritual").delete()

        self.press()

        self.assertFalse(NPCRole.objects.filter(name__startswith="PLACEHOLDER"))
        self.assertFalse(NPCServiceOffer.objects.filter(kind="anima_ritual"))
        self.assertFalse(AnimaRitualOfferDetails.objects.exists())

    def test_a_fill_or_link_waiting_on_a_missing_row_is_listed_blocked_and_skipped(self) -> None:
        page = self.client.get(reverse(PAGE))
        waiting = {
            row.spec.label: row.blocked_by for row in page.context["missing"] if row.blocked_by
        }

        self.assertEqual(
            waiting["Quirk config Dismay condition: Dismay"],
            "needs the condition template Dismay row first",
        )
        self.assertEqual(
            waiting["Geomancy works through stone"], "needs the gift Geomancy row first"
        )
        self.assertEqual(
            waiting["furious on Enraged"], "needs the condition template Enraged row first"
        )
        self.assertContains(page, "needs the condition template Dismay row first")
        self.assertIsNone(QuirkConfig.objects.get(pk=1).dismay_condition)

        self.press()
        self.assertFalse(Gift.objects.filter(name="Geomancy"))
        self.assertFalse(ConditionTemplate.objects.filter(name="Enraged"))
        self.assertFalse(
            Property.objects.get(name="furious").condition_templates.filter(name="Enraged")
        )

        # The row arrives; the next press does what waited.
        dismay = ConditionTemplateFactory(name="Dismay")
        self.press()
        self.assertEqual(QuirkConfig.objects.get(pk=1).dismay_condition, dismay)

    def test_a_fury_config_that_exists_is_not_rewritten(
        self,
    ) -> None:
        config = FuryConfig.objects.get(pk=1)
        self.assertEqual(config.berserk_condition.name, "Berserk")
        # Staff change a number and point Berserk at another condition: the press leaves both.
        config.default_berserk_duration_rounds = 9
        config.berserk_condition = ConditionTemplate.objects.get(name="Angry")
        config.save()

        self.press()

        config = FuryConfig.objects.get(pk=1)
        self.assertEqual(
            (config.default_berserk_duration_rounds, config.berserk_condition.name), (9, "Angry")
        )

    def test_a_filled_column_an_existing_link_and_a_renamed_row_stay_as_they_are(self) -> None:
        fera = Resonance.objects.get(pk=self.fera_pk)
        self.assertEqual(fera.feeling.name, "tempted by staff")
        self.assertEqual(Path.objects.get(pk=self.voice_pk).action_category, "mental")
        self.assertEqual(
            list(Path.objects.get(pk=self.voice_pk).stats.values_list("name", flat=True)),
            ["presence"],
        )
        self.assertEqual(Gift.objects.get(pk=self.necromancy_pk).substance.name, "ash")
        self.assertEqual(Gift.objects.get(pk=self.lightcraft_pk).name, "Lightcraft")
        self.assertEqual(Substance.objects.get(pk=self.light_pk).property, None)
        self.assertEqual(Resonance.objects.get(pk=self.arderi_pk).feeling.name, "delighted")
        self.assertEqual(
            list(Path.objects.get(pk=self.steel_pk).stats.values_list("name", flat=True)),
            ["stamina"],
        )
        self.assertEqual(Path.objects.get(pk=self.steel_pk).action_category, "physical")

    def test_what_staff_undo_after_the_press_stays_undone(self) -> None:
        """The issue: "A row the owner deletes stays deleted." Each write is done once, so a
        link they remove and a field they blank stay that way too."""
        frightened = ConditionTemplate.objects.get(pk=self.frightened_pk)
        frightened.properties.remove(Property.objects.get(name="harmful"))
        arderi = Resonance.objects.get(pk=self.arderi_pk)
        arderi.feeling = None
        arderi.save()
        MissionTheme.objects.get(name="Revelry").delete()

        again = self.press(follow=True)

        self.assertContains(again, "Nothing was created, filled, linked or changed.")
        names = list(frightened.properties.order_by("name").values_list("name", flat=True))
        self.assertEqual(names, ["fearful", "mood ring"])
        self.assertIsNone(Resonance.objects.get(pk=self.arderi_pk).feeling)
        self.assertFalse(MissionTheme.objects.filter(name="Revelry"))

    def test_a_renamed_row_is_found_by_its_record_or_by_an_earlier_press_in_the_log(self) -> None:
        """Presses before #5640 kept no records. The admin log says which row each one made and
        what it was called then, so a row renamed since is not made again."""
        skill = Skill.objects.get(name="Villainy")
        skill.name = "Cruelty"
        skill.save()
        MissionTheme.objects.get(name="Revelry").delete()
        for records in ("kept", "never kept"):
            with self.subTest(records=records):
                if records == "never kept":
                    DefaultRowRecord.objects.all().delete()

                self.press()

                self.assertFalse(Skill.objects.filter(name="Villainy"))
                self.assertFalse(MissionTheme.objects.filter(name="Revelry"))
                self.assertEqual(Affinity.objects.get(name="Abyssal").skill, skill)

    def test_a_row_staff_renamed_and_a_column_staff_changed_after_the_press_stay(self) -> None:
        """The issue's check: edit a created row's name and a filled field, press again."""
        umbra = Gift.objects.get(name="Umbramancy")
        umbra.name = "Dusk"
        umbra.save()
        tier = FuryTier.objects.get(depth=2)
        tier.name = "Ire"
        tier.save()
        steel = Path.objects.get(pk=self.steel_pk)
        steel.action_category = "social"
        steel.save()
        fera_like = Resonance.objects.get(pk=self.arderi_pk)
        fera_like.feeling = Property.objects.get(name="tempted by staff")
        fera_like.save()

        self.press()
        self.press()

        self.assertEqual(Gift.objects.filter(substance__name="shadow").count(), 1)
        self.assertEqual(Gift.objects.get(substance__name="shadow").name, "Dusk")
        self.assertFalse(Gift.objects.filter(name="Umbramancy"))
        self.assertEqual(
            list(FuryTier.objects.filter(depth=2).values_list("name", flat=True)), ["Ire"]
        )
        self.assertEqual(Path.objects.get(pk=self.steel_pk).action_category, "social")
        self.assertEqual(Resonance.objects.get(pk=self.arderi_pk).feeling.name, "tempted by staff")

    def test_a_listed_value_is_changed_once_and_set_back_by_staff_stays_back(self) -> None:
        """The issue: "It writes only while the field holds the old value and no record shows
        it was already changed. If the owner sets the field back to the old value later, the
        page leaves it alone." """
        arderi = Resonance.objects.get(pk=self.arderi_pk)
        self.assertEqual(arderi.color_hex, "#f3680f")
        self.assertEqual(Resonance.objects.get(pk=self.bene_pk).color_hex, "#123456")
        (line,) = LogEntry.objects.filter(
            action_flag=CHANGE, object_id=str(self.arderi_pk), change_message__contains="#8C8C8C"
        )
        self.assertIn("#f3680f", line.change_message)
        arderi.color_hex = "#8C8C8C"
        arderi.save()

        again = self.press(follow=True)

        self.assertContains(again, "Nothing was created, filled, linked or changed.")
        self.assertEqual(Resonance.objects.get(pk=self.arderi_pk).color_hex, "#8C8C8C")

    def test_every_listed_write_has_a_key_of_its_own_that_the_record_can_hold(self) -> None:
        """SQLite would store a longer key; the production database refuses it."""
        keys = [spec.key for spec in default_specs()]

        self.assertEqual(len(keys), len(set(keys)))
        self.assertLessEqual(
            max(map(len, keys)), DefaultRowRecord._meta.get_field("key").max_length
        )
        # The scenario has no Academy, so its lessons are the one group with nothing to list.
        self.assertEqual(
            set(GROUP_NOTES) - {spec.group for spec in default_specs()}, {"Academy lessons"}
        )

    def edit_every_row(self) -> None:
        """Give each row a real other value in every column its spec writes, and forget that a
        press made it, so the next press meets it as a row staff wrote."""
        # The best result of a tier table comes last in the list and is raised first, because no
        # worse one may pass it.
        for spec in reversed(default_specs()):
            if not isinstance(spec, RowSpec):
                continue
            row = row_of(spec)
            if row is None:
                continue  # it waits on a row the scenario does not hold
            keys = {name.split("__")[0] for name in spec.lookup}
            edits = {
                column: different_value(spec.model, column, getattr(row, column))
                for column in spec.fields
                if column not in keys and (spec.model, column) not in NOT_EDITED
            }
            for column, value in edits.items():
                setattr(row, column, value)
            row.save()
            row.refresh_from_db()
            for column, value in edits.items():
                self.assertEqual(getattr(row, column), value, f"{spec.label}: {column}")
        DefaultRowRecord.objects.all().delete()
        LogEntry.objects.all().delete()

    def delete_all_but_the_last(self) -> None:
        """Delete the row of every spec but the last of its model."""
        listed = [spec for spec in default_specs() if isinstance(spec, RowSpec)]
        made = [spec for spec in listed if row_of(spec) is not None]
        # What the others point at stays: a row in these tables is found, not rebuilt.
        targets = {relation.model for spec in listed for relation in spec.relations}
        last = {spec.model: spec for spec in made}
        for spec in made:
            if spec.model not in targets and last[spec.model] is not spec:
                # The last of a tier table is its best tier, whose edited share only goes up,
                # so no recreated worse tier is refused for sitting below it.
                row_of(spec).delete()

    def test_every_row_staff_edited_reads_back_unchanged_field_by_field(self) -> None:
        """The key safety test, over the whole list so a new group is covered by itself.

        Every row with columns gets a real other value, then every row but the last of its
        model is deleted so some of each group are missing and some edited. The press must
        recreate the missing ones and leave every edited one as staff left it. Only a column
        that was blank may differ afterwards, and only because a fill wrote it.
        """
        self.edit_every_row()
        self.delete_all_but_the_last()
        before = snapshot()

        self.press()

        after = snapshot()
        fillable = {
            (spec.model, spec.column) for spec in default_specs() if isinstance(spec, FillSpec)
        }
        for model, rows in before.items():
            for key, row in rows.items():
                for column, value in row.items():
                    held = after[model][key][column]
                    column_name = column.removesuffix("_id")
                    if value in (None, "") and (model, column_name) in fillable:
                        continue
                    self.assertEqual(held, value, f"{model.__name__} {key} {column} was changed")
        self.assertEqual([row for row in missing_default_rows() if not row.blocked_by], [])
        waiting = {row.spec.key for row in missing_default_rows()}
        for spec in default_specs():
            if isinstance(spec, RowSpec) and spec.key not in waiting:
                self.assertIsNotNone(row_of(spec), spec.label)


def moment_rows() -> models.QuerySet[KindlingSituation]:
    return KindlingSituation.objects.filter(situation__in=MOMENT_ROWS)


class TheClearMoments(BeforeAnyPress):
    """#5618: the press turns the clear moments on, and leaves what staff did with them."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # The resonances they kindle, beside the Arderi above.
        primal = Affinity.objects.get(name=AFFINITY_PRIMAL)
        for name in ("Medita", "Vola", "Civitas", "Firma"):
            ResonanceFactory(name=name, affinity=primal)
        flush_cache()

    def test_two_presses_make_one_valid_row_for_each_moment(self) -> None:
        self.press()
        self.press()

        rows = list(moment_rows().select_related("resonance"))
        self.assertEqual(len(rows), 19)
        self.assertEqual(
            {
                row.situation: (row.resonance.name, row.strength, row.threshold_percent)
                for row in rows
            },
            MOMENT_ROWS,
        )
        # A moment added to the code later needs a row on the button too.
        self.assertEqual(set(MOMENT_ROWS), MOMENT_SITUATIONS - {Situation.ROLL_AT_LONG_ODDS})
        for row in rows:
            with self.subTest(situation=row.situation):
                self.assertEqual((row.reason_text, row.is_active), ("", True))
                row.full_clean()

    def test_staff_read_which_moments_are_off_and_a_change_of_theirs_stands(self) -> None:
        def probe() -> rc.ProbeResult:
            (dependency,) = [d for d in rc._declarations() if d.key == "primal-moment-rows"]
            return dependency.probe.resolve(None)

        labels = {Situation(situation).label for situation in MOMENT_ROWS}
        self.assertEqual(set(probe().missing), labels)

        self.press()
        self.assertTrue(probe().present)
        row = moment_rows().get(situation=Situation.CLUE_FOUND)
        row.is_active = False
        row.strength = 3
        row.save()
        self.press()

        row.refresh_from_db()
        self.assertEqual((row.is_active, row.strength), (False, 3))
        self.assertEqual(probe().missing, (Situation.CLUE_FOUND.label,))
        self.assertContains(self.client.get(reverse(PANEL)), "No active kindling situation for:")

    def test_a_moment_staff_moved_and_switched_off_is_left_and_gets_no_second_row(self) -> None:
        theirs = KindlingSituationFactory(
            resonance=Resonance.objects.get(name="Fera"),
            situation=Situation.CLUE_FOUND,
            strength=3,
            is_active=False,
            reason_text="Staff words",
        )
        before = KindlingSituation.objects.filter(pk=theirs.pk).values().get()

        self.press()

        self.assertEqual(
            list(KindlingSituation.objects.filter(situation=Situation.CLUE_FOUND).values()),
            [before],
        )
        self.assertEqual(moment_rows().count(), 19)

    def test_a_moment_whose_resonance_is_not_written_waits_for_it(self) -> None:
        Resonance.objects.get(name="Firma").delete()

        page = self.client.get(reverse(PAGE))
        report = self.press(follow=True)

        waiting = {
            row.spec.label: row.blocked_by
            for row in page.context["missing"]
            if row.spec.group == "Moment kindling" and row.blocked_by
        }
        self.assertEqual(
            waiting,
            {
                "tried_again on Firma": "needs the resonance Firma row first",
                "dug_deep on Firma": "needs the resonance Firma row first",
            },
        )
        self.assertContains(report, "Not done: Moment kindling, 2 waiting")
        self.assertFalse(Resonance.objects.filter(name="Firma").exists())
        self.assertEqual(moment_rows().count(), 17)

    def test_a_moment_kindles_straight_after_the_press(self) -> None:
        for rank in (1, 2, 3):
            KindledStrengthTierFactory(rank=rank)
        medita = Resonance.objects.get(name="Medita")
        sheet = CharacterSheetFactory()
        room = RoomProfileFactory()
        sheet.character.location = room.objectdb
        SceneFactory(location=room)
        CharacterResonanceFactory(character_sheet=sheet, resonance=medita)
        # The server has already read that no moment reaches it.
        self.assertEqual(medita.cached_moment_rows, [])

        self.press()
        changes = kindle_situation([sheet], Situation.CLUE_FOUND)

        self.assertEqual([change.strength_after for change in changes], [2])
        self.assertEqual(
            list(Kindling.objects.values_list("resonance__name", "strength")), [("Medita", 2)]
        )


class OnlyASuperuserPresses(BeforeAnyPress):
    def test_a_clerk_gets_403_and_an_anonymous_visitor_is_sent_to_log_in(self) -> None:
        clerk = get_user_model().objects.create_user(
            username="clerk", password="pw", is_staff=True, is_superuser=False
        )
        before = snapshot()
        for who, expected in (("clerk", 403), ("anonymous", 302)):
            with self.subTest(who=who):
                if who == "clerk":
                    self.client.force_login(clerk)
                else:
                    self.client.logout()

                self.assertEqual(self.client.get(reverse(PAGE)).status_code, expected)
                self.assertEqual(self.press().status_code, expected)

                self.assertEqual(snapshot(), before)


class TheRequiredContentLine(BeforeAnyPress):
    def probe(self) -> rc.ProbeResult:
        (dependency,) = [d for d in rc._declarations() if d.key == "default-rows"]
        return dependency.probe.resolve(None)

    def test_it_names_each_missing_row_and_links_to_the_page(self) -> None:
        result = self.probe()

        self.assertFalse(result.present)
        # Fills and links waiting on content staff have not written are the page's to name.
        pressable = [row for row in missing_default_rows() if not row.blocked_by]
        self.assertIn(f"{len(pressable)} default row(s)", result.detail)
        self.assertLess(len(pressable), len(missing_default_rows()))
        self.assertIn("Check outcomes: 7", result.missing)
        self.assertEqual(result.admin_url, reverse(PAGE))

    def test_the_panel_staff_open_shows_the_line_until_the_press(self) -> None:
        before = self.client.get(reverse(PANEL))

        self.assertContains(
            before, f'<a href="{reverse(PAGE)}">Default rows the code reads</a>', html=True
        )
        missing = {row.dependency.key for row in before.context["snapshot"].missing_tuning}
        self.assertIn("default-rows", missing)

        self.press()
        after = self.client.get(reverse(PANEL))

        snapshot_after = after.context["snapshot"]
        self.assertNotIn("default-rows", {r.dependency.key for r in snapshot_after.missing_tuning})
        self.assertIn("default-rows", {r.dependency.key for r in snapshot_after.present_tuning})

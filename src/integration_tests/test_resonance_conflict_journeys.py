"""Journeys for Resonance Conflict from being unsettled (#4732, #5123).

Ysmay is settled at Celestial 80 / Abyssal 20: that is who she is. Her aura is her
lifetime resonance. With the stock numbers (a tolerance of 5 points past a settled share,
a step per 5 more, focus difficulty 10 + 2 per step), an Abyssal share of her own up to 25
percent leaves her settled and nothing happens; past it she is unsettled and each cast she
makes calls for a focus roll first. A failed roll lays "Resonance Conflict" on her, and its
authored -10 on her cast check reaches the very cast that failed. Worn, her Abyssal
alternate self changes nothing about who she is: the measure stays on her true aura.

Spies on the check engine read the focus roll's difficulty and the cast's modifier
breakdown, which no player-facing line carries; everything else is read off what she is
told and the condition she holds. The focus outcome is forced with
``force_check_outcome``, which the focus roll consumes because it is the cast's first
roll. Names are invented.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Self
from unittest.mock import patch

from django.test import tag
from django.urls import reverse
from rest_framework import status

from actions.constants import ActionBackend
from actions.errors import ActionDispatchError
from actions.factories import ActionTemplateFactory
from actions.models import ActionEnhancement
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.harness import JourneyCase
from integration_tests.test_acting_aura_journeys import _AShifter
from world.checks import services as check_services
from world.checks.factories import (
    CheckTypeFactory,
    CheckTypeTraitFactory,
    create_consent_tagged_social_action_templates,
)
from world.checks.test_helpers import force_check_outcome
from world.combat import services as combat_services
from world.combat.constants import (
    ActionCategory,
    ClashActionSlot,
    ClashStatus,
    PaceMode,
    ParticipantStatus,
)
from world.combat.factories import (
    ClashConfigFactory,
    ClashFactory,
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    StrainConfigFactory,
)
from world.combat.models import ClashContribution, ClashContributionDeclaration
from world.combat.services import resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionCheckModifierFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Affinity, AffinityInteraction
from world.magic.services.drift import get_drift_config
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckSystemSetupFactory,
    StatTraitFactory,
)
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

CONFLICT = "Resonance Conflict"
PENALTY = -10


class _Recorder:
    """Spies on the check engine: every focus roll, and every cast breakdown."""

    def __init__(self, *, focus_type, cast_type) -> None:
        self.focus_type = focus_type
        self.cast_type = cast_type
        self.focus_difficulties: list[int] = []
        self.cast_breakdowns: list = []

    def perform(self, character, check_type, target_difficulty=0, *args, **kwargs):
        if check_type == self.focus_type:
            self.focus_difficulties.append(target_difficulty)
        return self._real_perform(character, check_type, target_difficulty, *args, **kwargs)

    def collect(self, sheet, check_type, *args, **kwargs):
        breakdown = self._real_collect(sheet, check_type, *args, **kwargs)
        if check_type == self.cast_type:
            self.cast_breakdowns.append(breakdown)
        return breakdown

    def __enter__(self) -> Self:
        self._real_perform = check_services.perform_check_with_modifiers
        self._real_collect = check_services.collect_check_modifiers
        self._patches = [
            patch.object(check_services, "perform_check_with_modifiers", side_effect=self.perform),
            patch.object(check_services, "collect_check_modifiers", side_effect=self.collect),
            # The combat resolver reaches the aggregator through world.combat.services.
            patch.object(combat_services, "collect_check_modifiers", side_effect=self.collect),
        ]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc) -> None:
        for p in self._patches:
            p.stop()


def _labels(breakdown) -> dict[str, int]:
    """A modifier breakdown's contributions, by the label a player sees."""
    return {c.source_label: c.value for c in breakdown.contributions}


def _author_conflict(cast_check_type):
    """The config, focus check and conflict condition staff author for the contest."""
    focus_type = CheckTypeFactory(name="Keeping Focus")
    CheckTypeTraitFactory(check_type=focus_type, trait=StatTraitFactory(), weight=1)
    condition = ConditionTemplateFactory(
        name=CONFLICT,
        category=ConditionCategoryFactory(self_shakeable=True),
        default_duration_type=DurationType.SCENE,
    )
    ConditionCheckModifierFactory(
        condition=condition, check_type=cast_check_type, modifier_value=PENALTY
    )
    cfg = get_drift_config()
    cfg.focus_check_type = focus_type
    cfg.conflict_condition = condition
    cfg.save()
    return focus_type, condition


class _Drifting(_AShifter):
    """Ysmay, settled Celestial 80 / Abyssal 20, with her Abyssal alternate self, in a scene,
    casting on the web. Her lifetime resonance is the aura: 60 Celestial, 40 Abyssal puts her
    Abyssal share at 40 percent, 15 past her line and its tolerance."""

    celestial_lifetime = 60
    abyssal_lifetime = 40

    def setUp(self) -> None:
        super().setUp()
        AffinityInteraction.objects.clear_cache()
        self.outcomes = CheckSystemSetupFactory.create()
        from world.magic.factories import _make_resist_corruption_check_type

        _make_resist_corruption_check_type()
        self.ysmay, self.sheet, self.alt = self.make_shifter(
            "Ysmay", room=self.room, mask_affinity=self.abyssal
        )
        SceneFactory(room=self.room)
        CharacterAnimaFactory(character=self.sheet, current=30, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=50, max_health=50, base_max_health=50
        )

        self.cast_type = CheckTypeFactory()
        self.cast_stat = StatTraitFactory()
        CheckTypeTraitFactory(check_type=self.cast_type, trait=self.cast_stat, weight=1)
        gift = GiftFactory()
        gift.resonances.add(ResonanceFactory(affinity=self.celestial))
        self.technique = TechniqueFactory(
            name="Lantern Ward",
            gift=gift,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=self.cast_type),
        )
        grant_technique(self.sheet.primary_persona, self.technique)

        self.celestial_resonance = ResonanceFactory(affinity=self.celestial)
        self.abyssal_resonance = ResonanceFactory(affinity=self.abyssal)
        CharacterResonanceFactory(
            character_sheet=self.sheet,
            resonance=self.celestial_resonance,
            balance=self.celestial_lifetime,
            lifetime_earned=self.celestial_lifetime,
        )
        self.abyssal_row = CharacterResonanceFactory(
            character_sheet=self.sheet,
            resonance=self.abyssal_resonance,
            balance=self.abyssal_lifetime,
            lifetime_earned=self.abyssal_lifetime,
        )
        self.focus_type, self.condition = _author_conflict(self.cast_type)

    def cast(self, *, focus: str | None = None, **cast_kwargs) -> _Recorder:
        """Cast through the web seam, forcing the focus roll to ``focus`` when given."""
        self.ysmay.resonances.invalidate()
        with _Recorder(focus_type=self.focus_type, cast_type=self.cast_type) as rec:
            if focus is None:
                outcome = self.web(
                    self.ysmay, "cast_technique", technique_id=self.technique.pk, **cast_kwargs
                )
            else:
                with force_check_outcome(CheckOutcome.objects.get(name=focus)):
                    outcome = self.web(
                        self.ysmay,
                        "cast_technique",
                        technique_id=self.technique.pk,
                        **cast_kwargs,
                    )
        self.assertTrue(outcome.detail.success, outcome.detail.message)
        self.assertEqual(len(rec.cast_breakdowns), 1)
        return rec

    def conflict(self) -> ConditionInstance | None:
        return ConditionInstance.objects.filter(target=self.ysmay, condition=self.condition).first()


class AShareOnTheLineCallsForNothing(_Drifting):
    """25 of 100 is her settled 20 plus the tolerance of 5: settled."""

    celestial_lifetime = 75
    abyssal_lifetime = 25

    def test_no_focus_roll_and_no_conflict(self) -> None:
        rec = self.cast()
        self.assertEqual(rec.focus_difficulties, [])
        self.assertIsNone(self.conflict())


class AnUnsetConflictConditionRollsNothing(_Drifting):
    """Staff have not named the conflict condition yet: the Required content dashboard
    lists it, and an unsettled cast resolves with no focus roll."""

    def test_the_cast_resolves_without_a_focus_roll(self) -> None:
        cfg = get_drift_config()
        cfg.conflict_condition = None
        cfg.save()
        rec = self.cast()
        self.assertEqual(rec.focus_difficulties, [])
        self.assertIsNone(self.conflict())


class UnsettledPastTheLine(_Drifting):
    """40 percent Abyssal against a line of 20 and a tolerance of 5: 15 past, three steps,
    focus difficulty 28: level 1's 18 points plus three steps of 4 tenths of an 8-point level
    width (9.6, rounded to 10)."""

    def test_a_failed_focus_roll_penalises_the_same_cast(self) -> None:
        self.watch(self.ysmay)
        rec = self.cast(focus="Failure")

        self.assertEqual(rec.focus_difficulties, [28])
        self.assertTold(
            self.ysmay,
            f"Your {self.abyssal_resonance.name} has grown strong enough to make you unsettled",
        )
        self.assertTold(self.ysmay, f"You lose your focus as you work Lantern Ward: {CONFLICT}.")
        instance = self.conflict()
        self.assertIsNotNone(instance)
        self.assertEqual(instance.severity, 5)  # three steps + (1 - (-1))
        self.assertEqual(_labels(rec.cast_breakdowns[0]).get(CONFLICT), PENALTY)

    def test_a_kept_focus_applies_nothing(self) -> None:
        rec = self.cast(focus="Success")

        self.assertEqual(rec.focus_difficulties, [28])
        self.assertIsNone(self.conflict())
        self.assertNotIn(CONFLICT, _labels(rec.cast_breakdowns[0]))

    def test_a_worse_roll_costs_more(self) -> None:
        self.cast(focus="Partial Success")
        self.assertEqual(self.conflict().severity, 4)  # three steps + (1 - 0)

    def test_failing_again_advances_the_conflict_by_one(self) -> None:
        self.cast(focus="Failure")
        self.cast(focus="Failure")
        self.assertEqual(self.conflict().severity, 6)

    def test_succeeding_while_conflicted_changes_nothing(self) -> None:
        self.cast(focus="Failure")
        self.cast(focus="Success")
        self.assertEqual(self.conflict().severity, 5)


class TheAlternateSelfDoesNotChangeWhoSheIs(_Drifting):
    """The same 40 percent Abyssal reads the same in her Abyssal self: who she is does not
    change with the mask she wears, so her Celestial is no more unsettled than before."""

    def test_the_measure_stays_on_her_true_aura(self) -> None:
        self.assertEqual(self.cast(focus="Success").focus_difficulties, [28])
        self.shift(self.ysmay)
        self.assertEqual(self.cast(focus="Success").focus_difficulties, [28])


class NoAuraNoContest(ResonanceCacheIsolationMixin, JourneyCase):
    """A caster with no aura row and Abyssal on her books rolls nothing and errs nothing."""

    def test_a_cast_without_an_aura(self) -> None:
        Affinity.objects.clear_cache()
        _celestial, _primal, abyssal = ensure_canonical_affinities()
        CheckSystemSetupFactory.create()
        room = self.make_room("The Cellar")
        SceneFactory(room=room)
        hobb = self.make_player("Hobb", room=room)
        sheet = hobb.sheet_data
        CharacterAnimaFactory(character=sheet, current=30, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        cast_type = CheckTypeFactory()
        technique = TechniqueFactory(
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=cast_type),
        )
        grant_technique(sheet.primary_persona, technique)
        CharacterResonanceFactory(
            character_sheet=sheet,
            resonance=ResonanceFactory(affinity=abyssal),
            balance=500,
            lifetime_earned=500,
        )
        _focus_type, condition = _author_conflict(cast_type)
        self.watch(hobb)
        # A failure is forced for the first roll: had a focus roll been made, it would
        # have taken it and laid the conflict on her.
        with force_check_outcome(CheckOutcome.objects.get(name="Failure")):
            outcome = self.web(hobb, "cast_technique", technique_id=technique.pk)
        self.assertTrue(outcome.detail.success, outcome.detail.message)
        self.assertFalse(
            ConditionInstance.objects.filter(target=hobb, condition=condition).exists()
        )
        self.assertNotTold(hobb, "You lose your focus")


class _DriftingInCombat(_AShifter):
    """Ysmay, 40 Abyssal against 60 Celestial (three steps unsettled), in a combat round
    against Gristle."""

    def setUp(self) -> None:
        super().setUp()
        AffinityInteraction.objects.clear_cache()
        CheckSystemSetupFactory.create()
        self.ysmay, self.sheet, _alt = self.make_shifter(
            "Ysmay", room=self.room, mask_affinity=self.abyssal
        )
        self.cast_type = CheckTypeFactory()
        self.cast_stat = StatTraitFactory()
        CheckTypeTraitFactory(check_type=self.cast_type, trait=self.cast_stat, weight=1)
        self.technique = TechniqueFactory(
            name="Ember Lash",
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=self.cast_type),
            clash_capable=True,
        )
        CharacterTechniqueFactory(character=self.sheet, technique=self.technique)
        CharacterAnimaFactory(character=self.sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterResonanceFactory(
            character_sheet=self.sheet,
            resonance=ResonanceFactory(affinity=self.celestial),
            balance=60,
            lifetime_earned=60,
        )
        self.abyssal_resonance = ResonanceFactory(name="Ashfall", affinity=self.abyssal)
        CharacterResonanceFactory(
            character_sheet=self.sheet,
            resonance=self.abyssal_resonance,
            balance=40,
            lifetime_earned=40,
        )
        self.focus_type, self.condition = _author_conflict(self.cast_type)
        # A manual pace: the declaration never resolves the round by itself, and the
        # resolve below is the one a GM's resolve call makes.
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
            room=self.room,
            pace_mode=PaceMode.MANUAL,
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )
        self.opponent = CombatOpponentFactory(encounter=self.encounter, name="Gristle")


class ACombatCastRollsFocusOnce(_DriftingInCombat):
    """Ysmay declares a technique in a combat round from telnet; the round's resolution
    rolls her focus once, before her offense roll."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_the_round_rolls_focus_once_and_the_conflict_reaches_the_offense_roll(self) -> None:
        failure = CheckOutcome.objects.get(name="Failure")
        self.watch(self.ysmay)
        with (
            _Recorder(focus_type=self.focus_type, cast_type=self.cast_type) as rec,
            force_check_outcome(failure),
        ):
            told = self.telnet(self.ysmay, "cast Ember Lash at Gristle")
            self.encounter.refresh_from_db()
            self.assertEqual(self.encounter.round_number, 1, told)
            self.assertEqual(rec.focus_difficulties, [], "declaring rolls nothing")
            resolve_round(self.encounter)
        self.assertEqual(rec.focus_difficulties, [28], told)
        self.assertTold(self.ysmay, f"You lose your focus as you work Ember Lash: {CONFLICT}.")
        self.assertTrue(
            ConditionInstance.objects.filter(target=self.ysmay, condition=self.condition).exists()
        )
        self.assertEqual(len(rec.cast_breakdowns), 1)
        self.assertEqual(_labels(rec.cast_breakdowns[0]).get(CONFLICT), PENALTY)


class AClashContributionRollsFocus(_DriftingInCombat):
    """Ysmay commits Ember Lash to a clash against Gristle from telnet. When the round
    resolves, her contribution rolls her focus first; the conflict a failed roll lays
    on her is on that same contribution's roll."""

    def setUp(self) -> None:
        super().setUp()
        ClashConfigFactory()
        StrainConfigFactory()
        # The clash settles its round on an outcome tier the check charts do not carry.
        CheckOutcomeFactory(name="Clash Lost", success_level=-2)
        self.clash = ClashFactory(
            encounter=self.encounter,
            npc_opponent=self.opponent,
            status=ClashStatus.ACTIVE,
            started_round=1,
        )

    def test_the_conflict_reaches_the_contribution_roll(self) -> None:
        failure = CheckOutcome.objects.get(name="Failure")
        self.watch(self.ysmay)
        with (
            _Recorder(focus_type=self.focus_type, cast_type=self.cast_type) as rec,
            force_check_outcome(failure),
        ):
            told = self.telnet(self.ysmay, "clash Gristle with Ember Lash")
            self.assertEqual(rec.focus_difficulties, [], "committing rolls nothing")
            resolve_round(self.encounter)
        self.assertEqual(rec.focus_difficulties, [28], told)
        self.assertTold(self.ysmay, f"You lose your focus as you work Ember Lash: {CONFLICT}.")
        self.assertTrue(
            ClashContribution.objects.filter(
                clash_round__clash=self.clash, character=self.sheet
            ).exists()
        )
        self.assertEqual(len(rec.cast_breakdowns), 1)
        self.assertEqual(_labels(rec.cast_breakdowns[0]).get(CONFLICT), PENALTY)

    def test_an_effort_that_is_not_a_whole_number_is_refused_in_the_standard_words(self) -> None:
        told = self.telnet(self.ysmay, "clash Gristle with Ember Lash effort=lots")
        self.assertIn("'effort' must be a whole number of 0 or more.", told)
        self.assertFalse(ClashContributionDeclaration.objects.exists())

    @tag("regression")
    def test_an_effort_past_the_column_is_refused_on_telnet(self) -> None:
        """Regression for #5424. ``effort=99999`` overflowed the declaration's small-integer
        column and raised a raw database error; the standard refusal names the range."""
        told = self.telnet(self.ysmay, "clash Gristle with Ember Lash effort=99999")
        self.assertIn("'effort' must be a whole number from 0 to 32767.", told)
        self.assertFalse(ClashContributionDeclaration.objects.exists())

    @tag("regression")
    def test_an_effort_past_the_column_is_refused_on_the_web(self) -> None:
        """Regression for #5424. The web dispatch refuses the same number in the same words,
        before a declaration is written."""
        ref = ActionRef(
            backend=ActionBackend.COMBAT,
            clash_id=self.clash.pk,
            clash_action_slot=ClashActionSlot.FOCUSED,
        )
        kwargs = {"technique_id": self.technique.pk, "effort_level": 99999}

        with self.assertRaises(ActionDispatchError) as refused:
            dispatch_player_action(self.ysmay, ref, kwargs)

        self.assertEqual(
            refused.exception.user_message, "'effort' must be a whole number from 0 to 32767."
        )
        self.assertFalse(ClashContributionDeclaration.objects.exists())

    def test_the_highest_effort_the_column_holds_is_declared(self) -> None:
        told = self.telnet(self.ysmay, "clash Gristle with Ember Lash effort=32767")
        self.assertNotIn("must be a whole number", told)
        self.assertEqual(ClashContributionDeclaration.objects.get().effort_level, 32767)


class AnEnchantedFlirtRollsFocusToo(ResonanceCacheIsolationMixin, JourneyCase):
    """A technique-enhanced social action is a cast: Ysmay, settled 80 Celestial / 20
    Abyssal and holding 40 Abyssal against 60 Celestial, flirts with Hobb through a
    technique and rolls her focus at 28 when Hobb accepts."""

    def setUp(self) -> None:
        super().setUp()
        Affinity.objects.clear_cache()
        AffinityInteraction.objects.clear_cache()
        celestial, _primal, abyssal = ensure_canonical_affinities()
        CheckSystemSetupFactory.create()
        self.seed_social_engagement()
        self.parlor = self.make_room("The Parlor")
        self.scene = SceneFactory(room=self.parlor)
        flirt = next(
            t for t in create_consent_tagged_social_action_templates() if t.name == "Flirt"
        )
        self.ysmay = self.make_player("Ysmay", room=self.parlor)
        self.hobb = self.make_player("Hobb", room=self.parlor)
        sheet = self.ysmay.sheet_data
        CharacterAuraFactory(
            character=sheet,
            celestial=Decimal("80.00"),
            primal=Decimal("0.00"),
            abyssal=Decimal("20.00"),
        )
        self.technique = TechniqueFactory(
            name="Mesmerizing Gaze", intensity=3, control=8, anima_cost=2, gift=GiftFactory()
        )
        CharacterTechniqueFactory(character=sheet, technique=self.technique)
        CharacterAnimaFactory(character=sheet, current=30, maximum=30)
        ActionEnhancement.objects.create(
            base_action_key="flirt",
            variant_name="Enchanted Flirt",
            source_type="technique",
            technique=self.technique,
        )
        CharacterResonanceFactory(
            character_sheet=sheet,
            resonance=ResonanceFactory(affinity=celestial),
            balance=60,
            lifetime_earned=60,
        )
        CharacterResonanceFactory(
            character_sheet=sheet,
            resonance=ResonanceFactory(affinity=abyssal),
            balance=40,
            lifetime_earned=40,
        )
        self.focus_type, self.condition = _author_conflict(flirt.check_type)
        self.flirt_type = flirt.check_type

    def test_the_flirt_rolls_focus_once(self) -> None:
        created = self.api(self.account_of(self.ysmay)).post(
            reverse("sceneactionrequest-list"),
            {
                "scene": self.scene.pk,
                "initiator_persona": self.ysmay.sheet_data.primary_persona.pk,
                "target_persona": self.hobb.sheet_data.primary_persona.pk,
                "action_key": "flirt",
                "technique_id": self.technique.pk,
            },
            format="json",
            headers={"X-Character-ID": str(self.ysmay.pk)},
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED, created.data)
        failure = CheckOutcome.objects.get(name="Failure")
        self.watch(self.ysmay)
        with (
            _Recorder(focus_type=self.focus_type, cast_type=self.flirt_type) as rec,
            force_check_outcome(failure),
        ):
            accepted = self.api(self.account_of(self.hobb)).post(
                reverse("sceneactionrequest-respond", args=[created.data["id"]]),
                {"decision": "accept"},
                format="json",
                headers={"X-Character-ID": str(self.hobb.pk)},
            )
        self.assertEqual(accepted.status_code, status.HTTP_200_OK, accepted.data)
        self.assertEqual(rec.focus_difficulties, [28])
        self.assertTold(
            self.ysmay, f"You lose your focus as you work Mesmerizing Gaze: {CONFLICT}."
        )
        self.assertTrue(
            ConditionInstance.objects.filter(target=self.ysmay, condition=self.condition).exists()
        )

"""Severity is the struggle meter, and one Rally helps in a scene or a fight (#5353, #5354).

The maintainer's rulings (2026-11-30), which these journeys hold the build to:

    1. "Break Free: the roll's difficulty climbs with the condition's severity. Outcome rows
    staff author say what each result does to severity (free, ease by an amount, hold,
    worsen by an amount). Defaults reproduce today's behaviour."

    2. "Break Free against a condition that carries a Compulsion reads that Compulsion's own
    resist bands; other conditions use the general Break Free rows."

    3. "ONE Rally action ... whether it's used in a scene or in combat is just contextual and
    determines how often it can be used."

    5. "Graded resists: resisting a condition as it is laid on her sets how much of it lands
    (a great roll blocks it, a middling one lands it at lower severity, a bad one lands it
    full); holding back while feeding likewise grades how much of the feeding lands."

    6. "Severity is the struggle meter ... drawn as a bar on the condition card (web) and
    stated on telnet, moved down by Break Free results, Rally, treatments and other help by
    amounts staff author ... at zero she is free."

    7. "One bond measure: every kind of help reads relationship depth between helper and
    helped."

Ysmay is held by Honeyed Words, a charm at severity 5. Hobb is her friend. Every roll is
pinned to a named outcome, and the numbers come from the rows each journey authors.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import MovementConfig
from world.combat.services import resolve_round
from world.conditions.constants import BreakFreeMode, BreakFreeOutcome, TreatmentTargetKind
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionStruggleBandFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import (
    ApplicationResistAward,
    BreakFreeOutcomeAward,
    ConditionInstance,
    RallyOutcomeAward,
)
from world.conditions.services import apply_condition
from world.distinctions.factories import CharacterDistinctionFactory
from world.fatigue.services import _ensure_willpower_check_type
from world.magic.models import FeedingRestraintAward
from world.magic.models.anima import CharacterAnima
from world.magic.services.feeding import FeedMode
from world.relationships.factories import CharacterRelationshipFactory
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory
from world.species.factories import ensure_appetite_distinctions
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals


def outcome(name: str) -> CheckOutcome:
    return CheckOutcome.objects.get(name=name)


def severity_of(instance: ConditionInstance) -> int | None:
    """Her severity now, or None once she is free of it."""
    row = ConditionInstance.objects.filter(pk=instance.pk, resolved_at__isnull=True).first()
    return row.severity if row is not None else None


#: The lines of a staged hold's two stages (#5560).
HELD = "<held>"
HELD_FAST = "<held fast>"


class _HeldByACharm(JourneyCase):
    """Ysmay under Honeyed Words at severity 5; Hobb beside her in the Lantern."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.charm = ConditionTemplateFactory(
            name="Honeyed Words",
            category=ConditionCategoryFactory(name="Charm", alters_behavior=True),
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=CheckTypeFactory(name="Resolve"),
            break_free_difficulty_tenths=20,
        )
        self.hold = ConditionInstanceFactory(
            target=self.ysmay, condition=self.charm, severity=5, is_aware=True
        )
        self.watch(self.ysmay, self.hobb)

    def break_free_at(self, name: str) -> str:
        with force_check_outcome(outcome(name)):
            return self.telnet(self.ysmay, "breakfree")

    def staff_set_break_free(self, name: str, result: str, amount: int = 0) -> None:
        BreakFreeOutcomeAward.objects.update_or_create(
            outcome_tier=outcome(name), defaults={"result": result, "severity_amount": amount}
        )


class BreakingFreeReadsTheMeter(_HeldByACharm):
    def test_the_default_rows_play_as_before(self) -> None:
        """Rule 1, "Defaults reproduce today's behaviour": a success eases 1."""
        told = self.break_free_at("Success")

        self.assertIn("You push back against the effect, weakening its hold.", told)
        self.assertEqual(severity_of(self.hold), 4)

    def test_telnet_states_the_meter_after_each_struggle(self) -> None:
        """Rule 6: severity is "stated on telnet"."""
        told = self.break_free_at("Failure")

        self.assertIn("Honeyed Words holds you at severity 5.", told)

    def test_a_staff_row_that_eases_three_takes_three(self) -> None:
        self.staff_set_break_free("Success", BreakFreeOutcome.WEAKENED, 3)

        told = self.break_free_at("Success")

        self.assertIn("Honeyed Words holds you at severity 2.", told)
        self.assertEqual(severity_of(self.hold), 2)

    def test_easing_to_zero_frees_her(self) -> None:
        """Rule 6: "at zero she is free"."""
        self.staff_set_break_free("Success", BreakFreeOutcome.WEAKENED, 5)

        told = self.break_free_at("Success")

        self.assertIn("You push back until the effect lets go of you.", told)
        self.assertIsNone(severity_of(self.hold))

    def test_a_staff_row_that_worsens_adds_to_the_meter(self) -> None:
        self.staff_set_break_free("Failure", BreakFreeOutcome.STRENGTHENED, 2)

        told = self.break_free_at("Failure")

        self.assertEqual(severity_of(self.hold), 7)
        self.assertIn("Your attempt to break free only tightens the effect's grip!", told)

    def staged(self) -> None:
        """Give the hold two stages, the second from 7 points, and stand her in the first."""
        first = ConditionStageFactory(
            condition=self.charm, stage_order=1, severity_threshold=1, description=HELD
        )
        ConditionStageFactory(
            condition=self.charm, stage_order=2, severity_threshold=7, description=HELD_FAST
        )
        self.hold.current_stage = first
        self.hold.save(update_fields=["current_stage"])

    def test_a_hold_that_tightens_into_its_next_stage_tells_that_stages_line(self) -> None:
        """#5560: a failed struggle takes her from 5 to 7, into the second stage."""
        self.staged()
        self.staff_set_break_free("Failure", BreakFreeOutcome.STRENGTHENED, 2)

        with self.captureOnCommitCallbacks(execute=True):
            self.break_free_at("Failure")

        self.assertEqual(severity_of(self.hold), 7)
        self.assertEqual(self.mailbox(self.ysmay).lines.count(HELD_FAST), 1)

    def test_a_clash_lock_that_tightens_into_its_next_stage_tells_no_stage_line(self) -> None:
        """#5560: a clash lock's stages are the positions of its meter, which the struggle
        line already reports, so the same failed struggle tells her no stage line."""
        self.charm.is_clash_lock = True
        self.charm.clash_lock_strength = 12
        self.charm.save(update_fields=["is_clash_lock", "clash_lock_strength"])
        self.staged()
        self.staff_set_break_free("Failure", BreakFreeOutcome.STRENGTHENED, 2)

        with self.captureOnCommitCallbacks(execute=True):
            told = self.break_free_at("Failure")

        # She did move into the second stage. How far a lock's meter moves is its own rule.
        now = ConditionInstance.objects.get(pk=self.hold.pk)
        self.assertEqual(now.current_stage.stage_order, 2)
        self.assertIn("Your attempt to break free only tightens the effect's grip!", told)
        self.assertNotTold(self.ysmay, HELD_FAST)
        self.assertNotTold(self.ysmay, HELD)

    def test_the_difficulty_climbs_with_severity(self) -> None:
        """Rule 1: 10 tenths per point of severity at severity 5 is 50 tenths more, the same
        as authoring 50 more tenths of base difficulty."""
        with force_check_outcome(outcome("Failure")) as by_severity:
            self.charm.break_free_tenths_per_severity = 10
            self.charm.save(update_fields=["break_free_tenths_per_severity"])
            self.telnet(self.ysmay, "breakfree")
        self.hold.last_resist_attempt_at = None
        self.hold.save(update_fields=["last_resist_attempt_at"])
        with force_check_outcome(outcome("Failure")) as by_base:
            self.charm.break_free_tenths_per_severity = 0
            self.charm.break_free_difficulty_tenths = 20 + 50
            self.charm.save(
                update_fields=["break_free_tenths_per_severity", "break_free_difficulty_tenths"]
            )
            self.telnet(self.ysmay, "breakfree")

        self.assertEqual(by_severity.target_difficulty, by_base.target_difficulty)
        self.assertIsNotNone(by_base.target_difficulty)

    def test_the_condition_card_draws_the_meter_against_its_top_stage(self) -> None:
        """Rule 6: the web card's bar runs to the highest stage threshold (10 here)."""
        self.charm.has_progression = True
        self.charm.save(update_fields=["has_progression"])
        ConditionStageFactory(condition=self.charm, stage_order=1, severity_threshold=1)
        ConditionStageFactory(condition=self.charm, stage_order=2, severity_threshold=10)

        response = self.api(self.account_of(self.ysmay)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.ysmay.pk)
        )

        self.assertEqual(response.status_code, 200, response.content)
        card = next(row for row in response.json() if row["id"] == self.hold.pk)
        self.assertEqual((card["severity"], card["severity_scale"]), (5, 10))


class BreakingFreeOfACompulsion(_HeldByACharm):
    """Rule 2: a condition reads its own struggle rows (``ConditionStruggleBand``)."""

    def test_the_conditions_own_row_decides_and_the_general_row_does_not(self) -> None:
        ConditionStruggleBandFactory(
            condition=self.charm,
            outcome=outcome("Success"),
            break_free_result=BreakFreeOutcome.STRENGTHENED,
            break_free_severity=2,
        )
        self.staff_set_break_free("Success", BreakFreeOutcome.WEAKENED, 3)

        self.break_free_at("Success")

        self.assertEqual(severity_of(self.hold), 7)

    def test_a_band_that_names_no_break_free_result_falls_back_to_the_rows(self) -> None:
        ConditionStruggleBandFactory(condition=self.charm, outcome=outcome("Success"))
        self.staff_set_break_free("Success", BreakFreeOutcome.WEAKENED, 3)

        self.break_free_at("Success")

        self.assertEqual(severity_of(self.hold), 2)


class OneRallyOutsideAFight(_HeldByACharm):
    """Rule 3: outside a fight a Rally rolls at once, once a minute per hold."""

    def rally_at(self, name: str) -> str:
        with force_check_outcome(outcome(name)):
            return self.telnet(self.hobb, "rally Ysmay")

    def test_the_default_row_grants_her_next_break_free_five(self) -> None:
        told = self.rally_at("Success")

        self.assertIn("You rally Ysmay. Ysmay is readier to break free.", told)
        self.assertEqual(ConditionInstance.objects.get(pk=self.hold.pk).pending_rally_bonus, 5)

    def test_a_second_rally_within_the_minute_is_refused(self) -> None:
        self.rally_at("Success")

        told = self.rally_at("Success")

        self.assertRegex(
            told, r"That cannot be done now\. Rally is still on cooldown for (59|60) seconds\."
        )

    def test_a_rally_eases_by_its_row_and_by_the_bond(self) -> None:
        """Rules 6 and 7: an ease of 2 on the row, plus 1 per point of Hobb's depth (3) with
        her, takes 5 off severity 5, and she is free."""
        RallyOutcomeAward.objects.update_or_create(
            outcome_tier=outcome("Success"),
            defaults={"lands": True, "severity_ease": 2, "break_free_bonus": 0},
        )
        config = MovementConfig.objects.cached_singleton() or MovementConfig.objects.create(pk=1)
        config.rally_ease_per_depth = 1
        config.save()
        side = CharacterRelationshipFactory(
            source=self.hobb.sheet_data, target=self.ysmay.sheet_data, is_active=True
        )
        side.invested_depth = 3
        side.save()

        told = self.rally_at("Success")

        self.assertIn("Your voice cuts through, and Ysmay shakes Honeyed Words off!", told)
        self.assertIsNone(severity_of(self.hold))


class OneRallyInAFight(_HeldByACharm):
    """Rule 3: in a fight the same Rally is the round's action, once a round, and its row
    gives the Break Free bonus there too."""

    def setUp(self) -> None:
        super().setUp()
        self.fight = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.room
        )
        for player in (self.ysmay, self.hobb):
            CharacterVitals.objects.create(
                character_sheet=player.sheet_data, health=100, max_health=100, base_max_health=100
            )
            CombatParticipantFactory(
                encounter=self.fight,
                character_sheet=player.sheet_data,
                status=ParticipantStatus.ACTIVE,
            )
        CombatOpponentFactory(encounter=self.fight, name="Ash Wight")

    def test_the_scene_verb_declares_the_rally_and_the_round_grants_the_bonus(self) -> None:
        self.assertIn("You rally your ally.", self.telnet(self.hobb, "rally Ysmay"))

        with (
            self.captureOnCommitCallbacks(execute=True),
            force_every_check_outcome(outcome("Success")),
        ):
            resolve_round(self.fight)

        self.assertEqual(ConditionInstance.objects.get(pk=self.hold.pk).pending_rally_bonus, 5)
        self.assertTold(self.hobb, "Ysmay is readier to break free.")


class AGradedResistAsItIsLaid(JourneyCase):
    """Rule 5: the resist as a condition is laid on her sets how much of it lands."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.dread = ConditionTemplateFactory(
            name="Creeping Dread",
            resist_check_type=CheckTypeFactory(name="Nerve"),
            resist_difficulty_level=1,
        )

    def lay_at(self, name: str):
        with force_check_outcome(outcome(name)):
            return apply_condition(self.ysmay, self.dread, severity=4)

    def test_a_success_blocks_it_and_a_failure_lands_it_in_full(self) -> None:
        self.assertEqual(self.lay_at("Success").message, "resisted")
        self.assertEqual(self.lay_at("Failure").instance.severity, 4)

    def test_a_middling_roll_lands_it_at_the_share_staff_set(self) -> None:
        ApplicationResistAward.objects.update_or_create(
            outcome_tier=outcome("Partial Success"), defaults={"lands_percent": 50}
        )

        self.assertEqual(self.lay_at("Partial Success").instance.severity, 2)


class AGradedRestraintWhileFeeding(JourneyCase):
    """Rule 5: holding back while feeding grades how much of the feeding lands.

    Ysmay is ravenous (0 of 10 anima) and asks for a sip from a stranger holding 9. A sip
    takes 1. Staff set a middling restraint roll to slip half the way to everything: 1 plus
    half of the 8 left, 4, is 5.
    """

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        _ensure_willpower_check_type()
        self.room = self.make_room("The Alley")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        blood, _essence = ensure_appetite_distinctions()
        CharacterDistinctionFactory(character=self.ysmay.sheet_data, distinction=blood)
        CharacterAnima.objects.update_or_create(
            character=self.ysmay.sheet_data, defaults={"current": 0, "maximum": 10}
        )
        self.stranger = CharacterSheetFactory(character__location=self.room)
        CharacterAnima.objects.update_or_create(
            character=self.stranger, defaults={"current": 9, "maximum": 9}
        )

    def sip_at(self, name: str):
        with force_check_outcome(outcome(name)):
            return self.web(
                self.ysmay,
                "feed",
                target_character=self.stranger.character,
                amount_mode=FeedMode.SIP,
            )

    def test_a_success_holds_her_to_her_sip(self) -> None:
        result = self.sip_at("Success")

        self.assertEqual(result.detail.data["taken"], 1)
        self.assertFalse(result.detail.data["lost_control"])

    def test_a_middling_slip_takes_half_the_way_to_everything(self) -> None:
        FeedingRestraintAward.objects.update_or_create(
            outcome_tier=outcome("Partial Success"), defaults={"overrun_percent": 50}
        )

        result = self.sip_at("Partial Success")

        self.assertEqual(result.detail.data["taken"], 5)
        self.assertTrue(result.detail.data["lost_control"])
        self.assertEqual(CharacterAnima.objects.get(character=self.stranger).current, 4)


class TheBondHelpsATreatment(JourneyCase):
    """Rule 7: a treatment reads the helper's relationship depth with her patient.

    Staff give the poultice 2 per point of bond depth; Hobb's depth with Ysmay is 4, so his
    treatment roll carries +8.
    """

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Clinic")
        self.hobb = self.make_player("Hobb", room=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        SceneFactory(
            room=self.room,
            participants=[self.account_of(self.hobb), self.account_of(self.ysmay)],
        )
        fever = ConditionTemplateFactory(name="Marsh Fever")
        self.poultice = TreatmentTemplateFactory(
            name="Willow Poultice",
            target_condition=fever,
            target_kind=TreatmentTargetKind.PRIMARY,
            bonus_per_bond_depth=2,
        )
        ConditionInstanceFactory(target=self.ysmay, condition=fever, severity=5)
        side = CharacterRelationshipFactory(
            source=self.hobb.sheet_data, target=self.ysmay.sheet_data, is_active=True
        )
        side.invested_depth = 4
        side.save()

    def test_his_bond_adds_two_per_point_of_depth(self) -> None:
        self.telnet(self.hobb, "treat Ysmay=1")
        with force_check_outcome(outcome("Success")) as capture:
            self.telnet(self.ysmay, "accept")

        poultice_rolls = [
            call for call in capture.calls if call.check_type == self.poultice.check_type
        ]
        self.assertEqual([call.extra_modifiers for call in poultice_rolls], [8])

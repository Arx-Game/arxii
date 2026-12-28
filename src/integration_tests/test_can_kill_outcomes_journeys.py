"""A result that says "Can kill" deals a lethal hit, and the card says when it can (#5664).

The faces at the quarry, a dream and the last stage of being Surrounded. A lethal hit takes a
character to 0 health and then one ordinary blow of the level past 0, so the death check meets
it. A journey character has no session, which reads as a player who is away, so ``connect``
seats one wherever a death must be possible.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import override_settings, tag

from actions.constants import ActionCategory, GateRole, Pipeline, TargetKind
from actions.factories import (
    ActionTemplateFactory,
    ActionTemplateGateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_any_damage_can_kill_journeys import every_roll_fails
from integration_tests.test_lighting_and_wards_journeys import PITCH_DARK, light
from integration_tests.test_player_harm_never_kills_players_journeys import (
    _HarmsMixin,
    connect,
    held_item,
    seed_dying,
)
from integration_tests.test_the_wheel_journeys import _TheQuarryFace
from world.battles.constants import BattleParticipantStatus, BattleSideRole
from world.battles.resolution import resolve_battle_round
from world.battles.services import (
    add_place,
    add_side,
    add_unit,
    begin_battle_round,
    create_battle,
    enlist_participant,
)
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.levels import damage_range
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.conditions.constants import FoundationalCapability
from world.conditions.factories import ConditionInstanceFactory
from world.conditions.models import CapabilityType, ConditionInstance, ConditionTemplate
from world.conditions.services import apply_condition
from world.dreams.conditions import ensure_dream_conditions
from world.dreams.peril import get_dream_peril_config, resolve_dream_peril_collapse
from world.fatigue.services import resolve_fatigue_collapse
from world.fatigue.types import FatigueCollapseResult
from world.locations.models import LightingCapabilityEffect
from world.magic.models import CharacterAnima
from world.mechanics.models import ChallengeInstance, CharacterChallengeRecord
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.room_features.factories import TrapFactory
from world.traits.models import CheckOutcome
from world.vitals.constants import DERIVED_STATUS_INCAPACITATED, SLEEPING_CONDITION_NAME
from world.vitals.factories import (
    create_dream_peril_pool,
    ensure_surrounded_content,
    grant_dreamside_opening,
)
from world.vitals.models import CharacterVitals
from world.vitals.peril_designations import bleed_out_condition_id
from world.vitals.services import can_act, is_dead, tick_round_for_targets

#: The damage an unticked result deals in these journeys.
ROCKS = 50


def one_blow_of_level_one() -> int:
    """The damage at the middle of level 1's range, rounded half up (spec, call 15)."""
    low, high = damage_range(Decimal(1))
    return int((Decimal(low + high) / 2).quantize(Decimal(1), rounding="ROUND_HALF_UP"))


def set_health(character, health: int) -> None:
    CharacterVitals.objects.update_or_create(
        character_sheet=character.sheet_data,
        defaults={"health": health, "max_health": 100, "base_max_health": 100},
    )


def health_of(character) -> int:
    return CharacterVitals.objects.get(character_sheet=character.sheet_data).health


def is_bleeding_out(character) -> bool:
    return ConditionInstance.objects.filter(
        target_id=character.pk, condition_id=bleed_out_condition_id()
    ).exists()


def bleed_to_the_end(character) -> None:
    with every_roll_fails():
        for _ in range(8):
            tick_round_for_targets([character])


@override_settings(SEED_SAMPLE_CONTENT=True)
class _AtTheQuarry(_TheQuarryFace):
    def setUp(self) -> None:
        seed_dying()
        super().setUp()
        set_health(self.ysmay, 100)
        connect(self, self.ysmay)

    def rockfall(self, face_name: str, *, amount: int = ROCKS, label: str = "<Rocks>"):
        """A face whose Critical Failure deals ``amount`` to the climber and is not ticked."""
        approach, face = self.face(face_name, f"<Climb {face_name}>", lethal=False)
        row = face.template.consequences.get(label="<Hard Fall>")
        ConsequenceEffectFactory(
            consequence=row,
            effect_type=EffectType.DEAL_DAMAGE,
            damage_amount=amount,
            condition_template=None,
        )
        row.label = label
        row.save(update_fields=["label"])
        return approach, face

    def fall_from(self, approach, original, outcome: CheckOutcome | None = None) -> None:
        """Climb a fresh copy on the web with every roll ``outcome`` (Critical Failure)."""
        face = ChallengeInstance.objects.create(
            template=original.template,
            location=self.room,
            target_object=original.target_object,
            is_active=True,
            is_revealed=True,
        )
        with (
            self.captureOnCommitCallbacks(execute=True),
            force_every_check_outcome(outcome or self.botch),
        ):
            response = self.api(self.account_of(self.ysmay)).post(
                f"/api/actions/characters/{self.ysmay.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "challenge",
                        "challenge_instance_id": face.pk,
                        "approach_id": approach.pk,
                    },
                    "kwargs": {},
                },
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)


class ATickedResult(_AtTheQuarry):
    """The sheer face's Failure is ticked "Can kill" and deals no damage of its own.

    The seeded death pool has a row for Failure, so every roll of the climb is a Failure.
    """

    def setUp(self) -> None:
        super().setUp()
        row = self.sheer_face.template.consequences.get(label="<Slip>")
        row.character_loss = True
        row.save(update_fields=["character_loss"])

    def test_a_ticked_fall_takes_a_healthy_climber_past_0_and_rolls_the_death_check(self) -> None:
        anima = CharacterAnima.objects.get(character=self.ysmay.sheet_data)
        anima.current = 1
        anima.save(update_fields=["current"])

        self.fall_from(self.sheer_approach, self.sheer_face, self.failure)

        self.assertLess(health_of(self.ysmay), 0)
        self.assertGreaterEqual(health_of(self.ysmay), -one_blow_of_level_one())
        self.assertTrue(is_bleeding_out(self.ysmay))

    def test_the_bleed_out_it_starts_deals_no_second_hit(self) -> None:
        self.fall_from(self.sheer_approach, self.sheer_face, self.failure)
        health = health_of(self.ysmay)

        bleed_to_the_end(self.ysmay)

        self.assertTrue(is_dead(self.ysmay.sheet_data))
        self.assertEqual(health_of(self.ysmay), health)


class ALethalHitWhoseDeathCheckBotches(_AtTheQuarry):
    """The sheer face's Critical Failure is ticked; the seeded death pool has no row for it."""

    @tag("regression")
    def test_she_bleeds_out_as_on_a_failure(self) -> None:
        """Regression for #5664. A botched death check did nothing at all."""
        self.fall_from(self.sheer_approach, self.sheer_face)

        self.assertLess(health_of(self.ysmay), 0)
        self.assertTrue(is_bleeding_out(self.ysmay))


class AResultThatDealsItsOwnDamage(_AtTheQuarry):
    def test_the_card_warns_at_40_health_and_not_at_60(self) -> None:
        approach, _face = self.rockfall("<Scree>")

        set_health(self.ysmay, 40)
        self.assertTrue(self.listed_card(approach)["can_kill"])

        set_health(self.ysmay, 60)
        self.assertFalse(self.listed_card(approach)["can_kill"])

    def test_the_telnet_warning_follows_the_card(self) -> None:
        approach, face = self.rockfall("<Scree>")
        self.add_take_approach(approach, face)

        set_health(self.ysmay, 40)
        self.assertIn("can kill.", self.telnet(self.ysmay, "take_approach"))
        self.assertFalse(
            CharacterChallengeRecord.objects.filter(character=self.ysmay.sheet_data).exists()
        )

    def test_a_gate_that_could_kill_pauses_the_climb(self) -> None:
        approach, face = self.rockfall("<Scree>")
        main_pool = ConsequencePoolFactory(name="<gate main>")
        ConsequencePoolEntryFactory(
            pool=main_pool,
            consequence=ConsequenceFactory(outcome_tier=self.success, label="<Up>"),
        )
        gate_pool = ConsequencePoolFactory(name="<gate>")
        ConsequencePoolEntryFactory(
            pool=gate_pool,
            consequence=face.template.consequences.get(label="<Rocks>"),
        )
        template = ActionTemplateFactory(
            name="<Test the scree>",
            check_type=self.climbing,
            consequence_pool=main_pool,
            pipeline=Pipeline.GATED,
        )
        ActionTemplateGateFactory(
            action_template=template,
            gate_role=GateRole.ACTIVATION,
            check_type=self.climbing,
            consequence_pool=gate_pool,
        )
        approach.action_template = template
        approach.save(update_fields=["action_template"])

        set_health(self.ysmay, 40)
        self.fall_from(approach, face)

        self.assertEqual(health_of(self.ysmay), 40)

        set_health(self.ysmay, 60)
        self.fall_from(approach, face)

        self.assertLess(health_of(self.ysmay), 60)

    def test_the_wheel_is_the_same_at_both_health_values(self) -> None:
        """The room watches the wheel, so it never tells them the climber's health."""
        bram = self.make_player("Bram", room=self.room)
        self.watch(bram)
        approach, face = self.rockfall("<Scree>")
        row = face.template.consequences.get(label="<Clean Climb>")
        row.theater = True
        row.save(update_fields=["theater"])

        set_health(self.ysmay, 40)
        self.climb(approach, face, self.success)
        set_health(self.ysmay, 100)
        self.climb(approach, face, self.success)

        low, high = self.wheels_sent_to(bram)
        self.assertEqual(low["levels"], high["levels"])
        self.assertFalse(any(level["can_kill"] for level in low["levels"]))


@override_settings(SEED_SAMPLE_CONTENT=True)
class ATickedRowOnAHazard(_HarmsMixin, JourneyCase):
    """Hobb, unhurt, fails to disarm a snare whose Failure is ticked "Can kill"."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        self.room = self.make_room("The Lantern")
        self.profile = RoomProfileFactory(objectdb=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        set_health(self.hobb, 100)
        connect(self, self.hobb)

    def fail_against_a_snare(self, **placed: object) -> None:
        pool = ConsequencePoolFactory(name="<snare pool>")
        ConsequencePoolEntryFactory(
            pool=pool,
            consequence=ConsequenceFactory(
                label="<snare>",
                outcome_tier=CheckOutcome.objects.get(name="Failure"),
                character_loss=True,
            ),
        )
        TrapFactory(
            room_profile=self.profile,
            name="Snare",
            consequence_pool=pool,
            is_hidden=False,
            duration_rounds=3,
            **placed,
        )
        with self.every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.hobb, "trap disarm Snare")

    def test_one_another_player_conjured_never_kills_him(self) -> None:
        self.fail_against_a_snare(created_by_sheet=self.ysmay.sheet_data)

        self.assertLess(health_of(self.hobb), 0)
        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_one_nobody_conjured_can_kill_him(self) -> None:
        self.fail_against_a_snare()

        self.assertIsNone(self.bleeding_out_source(self.hobb))
        bleed_to_the_end(self.hobb)
        self.assertTrue(is_dead(self.hobb.sheet_data))


@override_settings(SEED_SAMPLE_CONTENT=True)
class APoisonedCup(JourneyCase):
    """Ysmay drinks, with no roll, a cup whose result is ticked "Can kill" and deals no damage."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Lantern"))
        set_health(self.ysmay, 100)
        connect(self, self.ysmay)

    def test_it_is_a_lethal_hit_and_a_death_check(self) -> None:
        pool = ConsequencePoolFactory(name="<cup>")
        ConsequencePoolEntryFactory(
            pool=pool, consequence=ConsequenceFactory(label="<Poison>", character_loss=True)
        )
        held_item(
            self.ysmay,
            "Cup",
            is_consumable=False,
            on_use_pool=pool,
            on_use_check_type=None,
        )

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.ysmay, "use Cup")

        self.assertIn("You use Cup", told)
        self.assertLess(health_of(self.ysmay), 0)
        self.assertTrue(is_bleeding_out(self.ysmay))


@override_settings(SEED_SAMPLE_CONTENT=True)
class APoisonedCupGivenToAnother(_HarmsMixin, JourneyCase):
    """Ysmay gives Hobb, with no roll, a cup whose ticked result deals no damage of its own."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        set_health(self.ysmay, 100)
        set_health(self.hobb, 100)
        connect(self, self.ysmay)
        connect(self, self.hobb)

    def test_it_hits_him_and_can_never_kill_him(self) -> None:
        pool = ConsequencePoolFactory(name="<cup>")
        ConsequencePoolEntryFactory(
            pool=pool, consequence=ConsequenceFactory(label="<Poison>", character_loss=True)
        )
        held_item(
            self.ysmay,
            "Cup",
            is_consumable=False,
            on_use_pool=pool,
            on_use_check_type=None,
            on_use_target_kind=TargetKind.CHARACTER,
        )

        with self.every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.ysmay, "use Cup on Hobb")

        self.assertIn("You use Cup", told)
        self.assertEqual(health_of(self.ysmay), 100)
        self.assertLess(health_of(self.hobb), 0)
        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)


@override_settings(SEED_SAMPLE_CONTENT=True)
class ATickedMissionRoute(JourneyCase):
    """Ysmay's mission climb ends a Failure in a fall ticked "Can kill"."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Quarry"))
        set_health(self.ysmay, 100)
        connect(self, self.ysmay)
        failure = CheckOutcome.objects.get(name="Failure")
        template = MissionTemplateFactory(name="The Quarry Climb")
        entry = MissionNodeFactory(template=template, key="entry", is_entry=True)
        option = MissionOptionFactory(
            node=entry,
            order=0,
            option_kind=OptionKind.CHECK,
            source_kind=OptionSource.AUTHORED,
            authored_check_type=CheckTypeFactory(name="<Climb>"),
            authored_ic_framing="[Climb the face]",
        )
        self.option_route_consequence = ConsequenceFactory(
            outcome_tier=failure, label="<The fall>", character_loss=True
        )
        MissionOptionRouteFactory(
            option=option,
            outcome_tier=failure,
            target_node=MissionNodeFactory(template=template, key="dest"),
            consequence=self.option_route_consequence,
        )
        self.instance = staff_assign_mission(template, self.ysmay)

    def test_damage_aimed_at_a_target_it_does_not_have_warns_at_40_and_not_at_60(self) -> None:
        row = self.option_route_consequence
        row.character_loss = False
        row.save(update_fields=["character_loss"])
        ConsequenceEffectFactory(
            consequence=row,
            effect_type=EffectType.DEAL_DAMAGE,
            target=EffectTarget.TARGET,
            damage_amount=ROCKS,
            condition_template=None,
        )

        set_health(self.ysmay, 40)
        self.assertTrue(self.card()["can_kill"])

        set_health(self.ysmay, 60)
        self.assertFalse(self.card()["can_kill"])

    def card(self) -> dict:
        response = self.api(self.account_of(self.ysmay)).get(
            f"/api/missions/journal/{self.instance.pk}/beat/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        (option,) = response.json()["options"]
        return option["check_card"]

    def test_it_is_a_lethal_hit_and_a_death_check(self) -> None:
        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.ysmay, f"mission resolve {self.instance.pk} option=1")

        self.assertLess(health_of(self.ysmay), 0)
        self.assertTrue(is_bleeding_out(self.ysmay))


@override_settings(SEED_SAMPLE_CONTENT=True)
class ADreamsPeril(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        ensure_dream_conditions()
        create_dream_peril_pool()
        config = get_dream_peril_config()
        config.resist_check_type = CheckTypeFactory(name="<Stability>")
        config.save(update_fields=["resist_check_type"])
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Dreamside"))
        set_health(self.ysmay, 100)

    def test_the_worst_result_is_a_lethal_hit_and_a_death_check(self) -> None:
        connect(self, self.ysmay)

        with every_roll_fails():
            result = resolve_dream_peril_collapse(self.ysmay.sheet_data)

        self.assertFalse(result.died)
        self.assertFalse(is_dead(self.ysmay.sheet_data))
        self.assertLess(health_of(self.ysmay), 0)
        self.assertTrue(is_bleeding_out(self.ysmay))
        self.assertIn("The dream wounds your body. You are dying.", result.message)

    def test_a_botch_is_as_bad_as_a_failure(self) -> None:
        connect(self, self.ysmay)
        botch = CheckOutcome.objects.get(name="Critical Failure")

        with force_every_check_outcome(botch):
            result = resolve_dream_peril_collapse(self.ysmay.sheet_data)

        self.assertLess(health_of(self.ysmay), 0)
        self.assertTrue(is_bleeding_out(self.ysmay))
        self.assertIn("Critical Failure", result.message)
        self.assertIn("The dream wounds your body. You are dying.", result.message)

    def knocked_out_in_her_sleep(self) -> FatigueCollapseResult:
        """Ysmay sleeps, the dream hits her, her death check passes and her knockout fails."""
        connect(self, self.ysmay)
        apply_condition(self.ysmay, ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME))
        grant_dreamside_opening(self.ysmay)
        failure = CheckOutcome.objects.get(name="Failure")
        success = CheckOutcome.objects.get(name="Success")

        # Endurance against fatigue, the dream resist, the wound, the death check, the knockout.
        with force_check_outcome(failure, failure, failure, success, failure):
            return resolve_fatigue_collapse(self.ysmay.sheet_data, ActionCategory.MENTAL)

    def test_a_dreamer_the_hit_knocks_out_has_collapsed(self) -> None:
        result = self.knocked_out_in_her_sleep()

        self.assertIn("The dream wounds your body. You are unconscious.", result.message)
        self.assertTrue(result.collapsed)
        self.assertFalse(result.powered_through)

    @tag("regression")
    def test_the_game_goes_on_for_a_sleeper_who_is_also_knocked_out(self) -> None:
        """Regression for #5664. Both awareness penalties together are more than the check
        ladder's top row, and ``can_act`` raised an error."""
        self.knocked_out_in_her_sleep()

        self.assertFalse(can_act(self.ysmay.sheet_data))
        self.assertIn(
            f"Condition: {DERIVED_STATUS_INCAPACITATED}",
            self.telnet(self.ysmay, "sheet/status"),
        )
        tick_round_for_targets([self.ysmay])

    def test_a_dark_room_on_top_of_both_never_stops_the_game(self) -> None:
        """A penalty from another source adds past the ladder's top row too."""
        self.knocked_out_in_her_sleep()
        awareness = CapabilityType.objects.get(name=FoundationalCapability.AWARENESS)
        LightingCapabilityEffect.objects.create(
            lighting=PITCH_DARK, capability=awareness, level_tenths=-10
        )
        light(self.ysmay.location, PITCH_DARK)

        self.assertFalse(can_act(self.ysmay.sheet_data))
        tick_round_for_targets([self.ysmay])

    def test_a_dreamer_whose_player_is_away_takes_no_hit(self) -> None:
        with every_roll_fails():
            resolve_dream_peril_collapse(self.ysmay.sheet_data)

        self.assertEqual(health_of(self.ysmay), 100)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SurroundedAtTheLastStage(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        self.content = ensure_surrounded_content()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Breach"))
        set_health(self.ysmay, 100)
        self.battle = create_battle(name="The Breach Falls")
        side = add_side(battle=self.battle, role=BattleSideRole.DEFENDER)
        place = add_place(battle=self.battle, name="The Breach")
        add_unit(battle=self.battle, side=side, name="Foes", descriptor="infantry")
        self.participant = enlist_participant(
            battle=self.battle, character_sheet=self.ysmay.sheet_data, side=side, place=place
        )
        ConditionInstanceFactory(
            target=self.ysmay,
            condition=self.content["condition"],
            current_stage=self.content["stages"][-1],
        )

    def overrun(self, outcome: str = "Failure") -> None:
        """A battle round ends with every roll at ``outcome``; her peril ticks without her."""
        self.battle.afk_peril_override = True
        self.battle.save(update_fields=["afk_peril_override"])
        battle_round = begin_battle_round(battle=self.battle)
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome)):
            resolve_battle_round(battle_round=battle_round)

    def is_surrounded(self) -> bool:
        return ConditionInstance.objects.filter(
            target_id=self.ysmay.pk, condition=self.content["condition"]
        ).exists()

    def status(self) -> str:
        self.participant.refresh_from_db()
        return self.participant.status

    def landed_words(self) -> str:
        """The outcome her first wheel stopped on, as she reads it."""
        [_args, wheel] = next(
            frame["roulette_result"]
            for _args, frame in self.mailbox(self.ysmay).calls
            if "roulette_result" in frame
        )
        level = next(x for x in wheel["levels"] if x["success_level"] == wheel["landed_level"])
        return level["outcomes"][wheel["landed_outcome_index"]]["label"]

    @tag("regression")
    def test_it_deals_a_lethal_hit_and_she_stays_surrounded(self) -> None:
        """Regression for #5994. The wheel said "They die." and she lived."""
        connect(self, self.ysmay)
        self.watch(self.ysmay)

        with self.captureOnCommitCallbacks(execute=True):
            self.overrun()

        self.assertLess(health_of(self.ysmay), 0)
        self.assertTrue(is_bleeding_out(self.ysmay))
        self.assertTrue(self.is_surrounded())
        self.assertEqual(self.status(), BattleParticipantStatus.ACTIVE)
        self.assertEqual(self.landed_words(), "Their strength gives out.")

        bleed_to_the_end(self.ysmay)
        self.assertTrue(is_dead(self.ysmay.sheet_data))

        self.overrun()
        self.assertEqual(self.status(), BattleParticipantStatus.INCAPACITATED)

    @tag("regression")
    def test_a_fighter_who_gets_away_is_not_told_that_she_is_down(self) -> None:
        """Regression for #5994. The wheel said "They stay down but live." and she fought on."""
        connect(self, self.ysmay)
        self.watch(self.ysmay)

        with self.captureOnCommitCallbacks(execute=True):
            self.overrun("Partial Success")

        self.assertEqual(self.landed_words(), "They only just pull through.")
        self.assertFalse(self.is_surrounded())
        self.assertEqual(self.status(), BattleParticipantStatus.ACTIVE)

    def test_a_fighter_whose_player_is_away_outlives_it(self) -> None:
        self.overrun()

        bleed_to_the_end(self.ysmay)

        self.assertFalse(is_dead(self.ysmay.sheet_data))

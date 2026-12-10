"""Journeys for who a check's wheel and line reach, and the name they carry (#5373).

A roll is public: whoever reads the line that reports a roll reads the wheel for it too, and
a check made for one character is named by its category, never by that character's sheet id.
"""

from __future__ import annotations

import re
from unittest.mock import patch

from django.test import override_settings, tag

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.types import WeightedConsequence
from integration_tests import test_standoff_ending_journeys as standoff_base
from integration_tests.harness import JourneyCase
from integration_tests.test_handling_your_things_journeys import held_item
from world.areas.services import get_room_profile
from world.checks.announce import announce_pool_roll
from world.checks.consequence_resolution import (
    select_consequence,
    select_consequence_from_result,
)
from world.checks.factories import CheckTypeFactory, ConsequenceFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.combat.constants import SurgeTriggerKind
from world.combat.surge_rolls import roll_line
from world.dreams.conditions import ensure_dream_conditions
from world.dreams.peril import get_dream_peril_config, resolve_dream_peril_collapse
from world.gm.constants import GMLevel
from world.gm.factories import (
    GMProfileFactory,
    SituationDifficultyGuideFactory,
    SituationKindFactory,
)
from world.magic.factories import SoulfrayConfigFactory
from world.magic.services.soulfray import _soulfray_reveal
from world.room_features.factories import TrapFactory
from world.room_features.trap_services import check_room_traps_on_entry
from world.scenes.action_constants import DifficultyChoice
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import InteractionFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import Interaction
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome, ResultChart
from world.vitals.factories import create_dream_peril_pool
from world.vitals.seeds import seed_survivability_content


class _Wheels(JourneyCase):
    """Reads the ``roulette_result`` frames a character was sent."""

    def wheels_sent_to(self, character) -> list[dict]:
        return [
            kwargs["roulette_result"][1]
            for _args, kwargs in self.mailbox(character).calls
            if "roulette_result" in kwargs
        ]


@tag("regression")
class AStandoffTermsWheelReachesTheRoom(standoff_base.StandoffEndingBase, _Wheels):
    """Ysmay names terms to the Roadside Toughs while Corin stands at the gate."""

    def test_the_wheel_for_her_terms_reaches_the_onlooker_as_well_as_her(self) -> None:
        """Regression for #5373. The wheel for a standoff's terms went to the roller alone."""
        self.say(self.success)
        self.assertEqual(len(self.wheels_sent_to(self.ysmay)), 1)
        onlooker = self.wheels_sent_to(self.corin)
        self.assertEqual(len(onlooker), 1)
        self.assertEqual(onlooker[0]["roller_name"], "Ysmay")


@tag("regression")
class StandoffTermsThatWinReadBeforeTheEnding(standoff_base.StandoffEndingBase):
    """Ysmay's terms settle the last group: her roll's row comes first, then the ending."""

    def test_the_terms_row_comes_before_the_ending_rows(self) -> None:
        """Regression for #5373. The ending rows were written before the terms roll's row."""
        self.say(self.success)

        rows = list(Interaction.objects.filter(scene=self.encounter.scene).order_by("pk"))
        contents = [row.content for row in rows]
        terms = next(i for i, text in enumerate(contents) if "names Spare Them" in text)
        silent = next(i for i, text in enumerate(contents) if "The field falls silent" in text)
        aftermath = next(i for i, text in enumerate(contents) if text.startswith("Aftermath"))
        self.assertLess(terms, silent, contents)
        self.assertLess(terms, aftermath, contents)
        self.assertEqual(len(ConsequenceOutcome.objects.filter(combat_interaction=rows[terms])), 1)


@tag("regression")
class AFightRollIsSeenWhereTheFightIsHeld(_Wheels):
    """Kell fights at the Arena while standing at the Gate; Hobb watches from the Arena."""

    def test_the_wheel_reaches_the_room_the_fights_row_reaches(self) -> None:
        """Regression for #5373. The wheel went to the roller's own room, the row to the
        fight's."""
        from django.contrib.contenttypes.models import ContentType

        from world.combat.factories import CombatEncounterFactory
        from world.combat.models import CombatEncounter
        from world.mechanics.constants import EngagementType
        from world.mechanics.factories import CharacterEngagementFactory

        CheckSystemSetupFactory.create()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        arena = self.make_room("The Arena")
        gate = self.make_room("The Gate")
        kell = self.make_player("Kell", room=gate)
        hobb = self.make_player("Hobb", room=arena)
        self.watch(kell, hobb)
        encounter = CombatEncounterFactory(room=arena)
        CharacterEngagementFactory(
            character=kell.sheet_data,
            engagement_type=EngagementType.COMBAT,
            source_content_type=ContentType.objects.get_for_model(CombatEncounter),
            source_id=encounter.pk,
        )
        failure = CheckOutcome.objects.get(name="Failure")
        deadly = ConsequenceFactory(outcome_tier=failure, label="<Fall>", character_loss=True)
        check = CheckTypeFactory(name="<Nerve>")
        pending = select_consequence_from_result(
            kell, make_check_result(-1, check_type=check), [deadly]
        )

        with self.captureOnCommitCallbacks(execute=True):
            announce_pool_roll(kell.sheet_data, check, ConsequencePoolFactory(), pending)

        (wheel,) = self.wheels_sent_to(hobb)
        self.assertEqual(wheel["roller_name"], "Kell")


@tag("regression")
class AnOwnedCheckIsNamedByItsCategory(_Wheels):
    """Kell rolls a check made for her character; Hobb is in the room and reads its name."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.room = self.make_room("The Lantern")
        self.kell = self.make_player("Kell", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.watch(self.kell, self.hobb)
        self.scene = SceneFactory(room=self.room, privacy_mode=ScenePrivacyMode.PUBLIC)
        for player in (self.kell, self.hobb):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(player))
        self.sheet = self.kell.sheet_data
        self.owned = CheckTypeFactory(
            name=f"Magic Check - sheet {self.sheet.pk}", owner_sheet=self.sheet
        )
        self.failure = CheckOutcome.objects.get(name="Failure")
        self.deadly = ConsequenceFactory(
            outcome_tier=self.failure, label="<Fall>", character_loss=True
        )

    def assert_named_by_category(self, text: str) -> None:
        self.assertIn(self.owned.category.name, text)
        self.assertNotIn(self.owned.name, text)

    def test_a_drawn_consequence_wheel_is_titled_by_the_category(self) -> None:
        """Regression for #5373. The wheel title named the check's own name, with the sheet id."""
        pose = InteractionFactory(persona=self.sheet.primary_persona, scene=self.scene)
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.failure):
            select_consequence(self.kell, self.owned, 0, [self.deadly], interaction=pose)
        (wheel,) = self.wheels_sent_to(self.hobb)
        self.assert_named_by_category(wheel["title"])
        self.assert_named_by_category(wheel["check_name"])

    def test_a_soulfray_stage_wheel_is_titled_by_the_category(self) -> None:
        """Regression for #5373. The Soulfray wheel named its check by its own name."""
        config = SoulfrayConfigFactory(resilience_check_type=self.owned)
        rows = [WeightedConsequence(self.deadly, 1, True)]
        result = make_check_result(-1, check_type=self.owned)
        reveal = _soulfray_reveal(
            soulfray_config=config, check_result=result, consequences=rows, selected=rows[0]
        )
        self.assert_named_by_category(reveal.title)

    def test_a_peril_roll_wheel_is_titled_by_the_category(self) -> None:
        """Regression for #5373. An acute-peril roll's wheel named its check by its own name."""
        result = make_check_result(-1, check_type=self.owned)
        pool = ConsequencePoolFactory()
        pending = select_consequence_from_result(self.kell, result, [self.deadly])
        with self.captureOnCommitCallbacks(execute=True):
            announce_pool_roll(self.sheet, self.owned, pool, pending)
        (wheel,) = self.wheels_sent_to(self.hobb)
        self.assert_named_by_category(wheel["title"])

    def test_a_surge_roll_line_names_the_category(self) -> None:
        """Regression for #5373. The surge roll line named the check by its own name."""
        line = roll_line(
            check_type=self.owned,
            trigger_kind=SurgeTriggerKind.TAUNT_RECEIVED,
            outcome=self.failure,
            amount=2,
            control_change=0,
            condition_name="",
        )
        self.assert_named_by_category(line)


@tag("regression")
class TheGmsWordsAreTheChartNames(JourneyCase):
    """Staff renamed the chart a GM's "Hard" stands for; every GM-facing line reads the name."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        hard = ResultChart.objects.get(rank_difference=-1)
        hard.name = "Tough"
        hard.save(update_fields=["name"])
        ResultChart.clear_cache()
        self.room = self.make_room("The Long Table")
        self.ravenna = self.make_player("Ravenna", room=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        GMProfileFactory(account=self.account_of(self.ravenna), level=GMLevel.SENIOR)
        self.check = CheckTypeFactory(name="Tracking")

    def test_the_telnet_guide_names_the_recommended_difficulty_by_the_chart(self) -> None:
        """Regression for #5373. The guide printed the picker's own label for the band."""
        kind = SituationKindFactory(name="Chase", minimum_gm_level=GMLevel.STARTING)
        SituationDifficultyGuideFactory(
            situation_kind=kind, recommended_difficulty=DifficultyChoice.HARD
        )
        told = self.telnet(self.ravenna, "stage situation find Chase")
        self.assertIn(": Tough.", told)
        self.assertNotIn(": Hard.", told)

    def test_an_edge_note_names_the_shifted_difficulty_by_the_chart(self) -> None:
        """Regression for #5373. The edge note printed the picker's own label for the band."""
        with patch("world.checks.services.random.randint", return_value=95):
            told = self.telnet(
                self.ravenna, "gm check Ysmay Tracking=daunting edge=a rope is rigged"
            )
        self.assertIn(" [Edge makes it Tough: a rope is rigged]", told)


# The line of Kell's failed <Nerve> roll: the check, its word and gap, who rolled and the result.
ROLL_LINE = re.compile(r"\[<Nerve>[^\]]*\] Kell: Failure\.")


def check_lines_pushed_to(mailbox) -> list[dict]:
    """The check lines of every feed row pushed to a watched object."""
    lines: list[dict] = []
    for _args, kwargs in mailbox.calls:
        if "interaction" in kwargs:
            lines.extend(kwargs["interaction"][1]["check_lines"])
    return lines


class _ARollThatCanKill(_Wheels):
    """Kell and Hobb are in the Lantern during a scene; a pool's Failure result can kill."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.room = self.make_room("The Lantern")
        self.kell = self.make_player("Kell", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.watch(self.kell, self.hobb)
        self.failure = CheckOutcome.objects.get(name="Failure")
        self.check = CheckTypeFactory(name="<Nerve>")
        self.pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(
            pool=self.pool,
            consequence=ConsequenceFactory(
                outcome_tier=self.failure, label="<The fall>", character_loss=True
            ),
        )

    def start_scene(self) -> None:
        scene = SceneFactory(room=self.room, privacy_mode=ScenePrivacyMode.PUBLIC)
        for player in (self.kell, self.hobb):
            SceneParticipationFactory(scene=scene, account=self.account_of(player))

    def assert_onlooker_saw_it(self) -> None:
        (wheel,) = self.wheels_sent_to(self.hobb)
        self.assertEqual(wheel["check_name"], "<Nerve>")
        (line,) = check_lines_pushed_to(self.mailbox(self.hobb))
        self.assertEqual(line["check_name"], "<Nerve>")
        self.assertEqual(line["roller_name"], "Kell")


@tag("regression")
class ADisarmedTrapIsSeenByEveryoneInTheRoom(_ARollThatCanKill):
    """Kell tries to disarm a trap whose failure can kill, with Hobb looking on."""

    def setUp(self) -> None:
        super().setUp()
        self.trap = TrapFactory(
            room_profile__objectdb=self.room,
            consequence_pool=self.pool,
            disarm_check_type=self.check,
            detect_check_type=self.check,
        )

    def disarm(self):
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.failure):
            return self.web(self.kell, "disarm_trap", trap_id=self.trap.pk)

    def test_the_wheel_and_the_line_reach_the_onlooker(self) -> None:
        """Regression for #5373. The wheel went to the roller alone and no line was stored."""
        self.start_scene()
        self.disarm()
        self.assert_onlooker_saw_it()

    def test_with_no_scene_the_roller_is_given_the_line_in_the_answer(self) -> None:
        """Regression for #5373. A disarm outside any scene told the roller no line."""
        told = self.disarm()
        self.assertRegex(told.detail.message, ROLL_LINE)
        self.assertEqual(len(self.wheels_sent_to(self.kell)), 1)


@tag("regression")
class AHiddenTrapSprungOnEntryIsSeenByEveryoneInTheRoom(_ARollThatCanKill):
    """Kell walks into a hidden trap whose failure can kill, with Hobb already there."""

    def test_the_wheel_and_the_line_reach_the_onlooker(self) -> None:
        """Regression for #5373. The wheel went to the roller alone and no line was stored."""
        self.start_scene()
        TrapFactory(
            room_profile__objectdb=self.room,
            consequence_pool=self.pool,
            detect_check_type=self.check,
        )
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.failure):
            check_room_traps_on_entry(self.kell, self.room)
        self.assert_onlooker_saw_it()


class _ADraughtThatCanKill(_ARollThatCanKill):
    """Kell holds a draught whose use rolls a check that can kill."""

    def setUp(self) -> None:
        super().setUp()
        held_item(
            self.kell,
            "Doubtful Draught",
            is_consumable=True,
            max_charges=1,
            charges=1,
            on_use_pool=self.pool,
            on_use_check_type=self.check,
            on_use_difficulty_level=1,
        )

    def drink(self) -> str:
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.failure):
            return self.telnet(self.kell, "use Doubtful Draught")


@tag("regression")
class AnItemUsedInARoomIsSeenByEveryoneThere(_ADraughtThatCanKill):
    """Kell drinks the draught with Hobb looking on."""

    def test_the_wheel_and_the_line_reach_the_onlooker(self) -> None:
        """Regression for #5373. The wheel went to the roller alone and no line was stored."""
        self.start_scene()
        self.drink()
        self.assert_onlooker_saw_it()

    def test_with_no_scene_the_web_answer_carries_the_roll_as_a_check_line(self) -> None:
        """Regression for #5373. The web answer held the roll's text, which the page cannot
        draw as a check line."""
        from world.items.models import ItemInstance

        item = ItemInstance.objects.get(template__name="Doubtful Draught")
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.failure):
            response = self.api(self.account_of(self.kell)).post(
                f"/api/items/inventory/{item.pk}/use/"
            )

        self.assertEqual(response.status_code, 200, response.content)
        line = response.json()["check_line"]
        self.assertEqual(line["check_name"], "<Nerve>")
        self.assertEqual(line["success_level_name"], "Failure")

    def test_with_no_scene_the_roller_is_told_the_line(self) -> None:
        """Regression for #5373. A draught drunk outside any scene told the roller no line."""
        self.assertRegex(self.drink(), ROLL_LINE)


@tag("regression")
class AnItemUsedInAnEphemeralSceneTellsTheRollerTheLineOnce(_ADraughtThatCanKill):
    """Kell drinks a draught in an ephemeral scene on a telnet client, with Hobb looking on."""

    def start_scene(self) -> None:
        profile = get_room_profile(self.room)
        profile.is_public = False
        profile.save(update_fields=["is_public"])
        SceneFactory(room=self.room, privacy_mode=ScenePrivacyMode.EPHEMERAL)

    def test_the_roller_reads_the_line_once(self) -> None:
        """Regression for #5373. The room's line and the roller's answer both held it."""
        self.start_scene()
        self.connect_telnet(self.kell)

        self.drink()

        self.assertEqual(len(ROLL_LINE.findall(self.said(self.kell))), 1)

    def test_the_web_answer_carries_no_second_copy(self) -> None:
        """Regression for #5373. The web answer held the line the room's frame already showed."""
        from world.items.models import ItemInstance

        self.start_scene()
        item = ItemInstance.objects.get(template__name="Doubtful Draught")
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.failure):
            response = self.api(self.account_of(self.kell)).post(
                f"/api/items/inventory/{item.pk}/use/"
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(response.json()["check_line"])


@override_settings(SEED_SAMPLE_CONTENT=True)
@tag("regression")
class ADreamersPerilRollIsTheirsAlone(_Wheels):
    """Ysmay collapses in a dream; the dream is hers alone and the roll's line comes back to her."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        seed_survivability_content()
        ensure_dream_conditions()
        create_dream_peril_pool()
        config = get_dream_peril_config()
        config.resist_check_type = CheckTypeFactory(name="<Stability>")
        config.save(update_fields=["resist_check_type"])
        self.room = self.make_room("The Dreamside")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.watch(self.ysmay, self.hobb)

    def test_the_message_carries_the_roll_line_and_the_wheel_is_hers_alone(self) -> None:
        """Regression for #5373. The collapse message carried no line for the dream roll."""
        success = CheckOutcome.objects.get(name="Success")
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(success):
            result = resolve_dream_peril_collapse(self.ysmay.sheet_data)

        self.assertRegex(result.message, r"^\[<Stability>[^\]]*\] You: Success\.\n")
        self.assertEqual(self.wheels_sent_to(self.hobb), [])

"""Journeys for how a check reads to the people who make it and watch it (#5373).

Ysmay rolls a catalog check in front of Hobb: she asks for the card, rolls, and Hobb's feed
carries one line with the check, its word, its gap and the result, and never her modifiers.
Ravenna, a GM, calls for the same check in a scene that runs a story beat, and each roller
reads the word and gap measured for them.

Expected words and gaps are worked out here from the issue's rules and the seeded tables, not
read back from the display code:

- A GM's word stands for one rank gap, and the check is measured from the level of the story
  beat the scene runs, or from level 1 when it runs none and no level is set (#5405). "Hard"
  stands for -1,
  so it asks the points of the level one above the measuring level, which is where the rank of
  that level starts.
- The seeded rank ladder: rank 0 below 18 points and rank N from 18 + 8 x (N - 1) points, up
  to rank 5, which is as far as these journeys reach. A character of level 1 brings 9 points
  of her own (half of level 1's 18 point baseline) and the check type has no traits.
- The seeded result charts are named by gap: Trivial (+5, +6), Easy (+3, +4), Normal (+1, +2),
  Hard (0, -1), Daunting (-2, -3, -4), Harrowing (-5, -6), Impossible (-7, -8).
- The gap shown is the roller's rank minus the difficulty's rank, as a whole number.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from rest_framework import status

from integration_tests.harness import JourneyCase, Mailbox
from world.checks.constants import ModifierSize
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckCall
from world.checks.test_helpers import force_check_outcome, seed_doubling_ladder
from world.classes.factories import CharacterClassLevelFactory
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.scenes.models import Scene
from world.seeds.checks import seed_check_resolution_tables
from world.stories.factories import BeatFactory, StoryFactory
from world.traits.models import CheckOutcome, ResultChart

# A roll of 95 lands in the Success band of the charts at gaps -2 and -1, slid or not.
ROLL_WELL = patch("world.checks.services.random.randint", return_value=95)

# What a level 1 character brings to a check that has no traits: half of level 1's baseline.
OWN_POINTS = 9

# The word each rank gap reads as, from the seeded result chart names.
WORD_AT_GAP = {
    6: "Trivial",
    5: "Trivial",
    4: "Easy",
    3: "Easy",
    2: "Normal",
    1: "Normal",
    0: "Hard",
    -1: "Hard",
    -2: "Daunting",
    -3: "Daunting",
    -4: "Daunting",
    -5: "Harrowing",
    -6: "Harrowing",
    -7: "Impossible",
    -8: "Impossible",
}

# The six words a GM picks from, each with the one rank gap it stands for.
GM_WORDS = {
    "trivial": ("Trivial", 5),
    "easy": ("Easy", 3),
    "normal": ("Normal", 1),
    "hard": ("Hard", -1),
    "daunting": ("Daunting", -3),
    "harrowing": ("Harrowing", -5),
}
HARD_GAP = GM_WORDS["hard"][1]

# Keys no payload a player receives may carry: the old point totals and grades.
FORBIDDEN_KEYS = frozenset({"resolved_difficulty", "modifier_total", "band", "band_label"})

SIZE_WORDS = frozenset(size.label for size in ModifierSize)


def rank_of(total: int) -> int:
    """The rank a total falls on in the seeded ladder, for ranks 0 to 5."""
    if total < 18:
        return 0
    return min(5, (total - 18) // 8 + 1)


def expected_gap(total: int, measuring_level: int, word_gap: int = HARD_GAP) -> int:
    """The roller's rank minus the rank of the difficulty a word sets at that level."""
    return rank_of(total) - (measuring_level - word_gap)


def keys_in(value: object) -> set[str]:
    """Every dictionary key anywhere inside ``value``."""
    if isinstance(value, dict):
        found = set(value)
        for inner in value.values():
            found |= keys_in(inner)
        return found
    if isinstance(value, (list, tuple)):
        found = set()
        for inner in value:
            found |= keys_in(inner)
        return found
    return set()


def live_lines(box: Mailbox) -> list[dict[str, Any]]:
    """The check lines of every interaction frame pushed to a watched object."""
    lines: list[dict[str, Any]] = []
    for _args, kwargs in box.calls:
        if "interaction" in kwargs:
            lines.extend(kwargs["interaction"][1]["check_lines"])
    return lines


class _TheTable(JourneyCase):
    """The check, a scene, and the helpers both journeys read the game through."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        self.check = CheckTypeFactory(name="<Test check>", description="<Test check text>")
        self.room = self.make_room("The Test Room")

    # -- arranging --------------------------------------------------------------

    def add_points(self, character: Any, tenths: int, name: str) -> None:
        """A condition worth ``tenths`` of a rank (8 points at level 1), on ``character``."""
        template = ConditionTemplateFactory(name=name)
        ConditionCheckModifierFactory(
            condition=template, check_type=self.check, check_category=None, modifier_value=tenths
        )
        ConditionInstanceFactory(target=character, condition=template)

    def start_scene(self, starter: Any) -> Scene:
        self.telnet(starter, "scene start")
        scene = Scene.objects.active_for_room(self.room).first()
        self.assertIsNotNone(scene)
        return scene

    # -- reading ----------------------------------------------------------------

    def get_json(self, account: Any, path: str, params: dict[str, Any] | None = None) -> Any:
        response = self.api(account).get(path, params or {})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()

    def feed_rows(self, account: Any, scene: Scene) -> list[dict[str, Any]]:
        data = self.get_json(account, "/api/interactions/", {"scene": scene.pk})
        return data["results"] if isinstance(data, dict) else data

    def feed_lines(self, account: Any, scene: Scene) -> list[dict[str, Any]]:
        return [line for row in self.feed_rows(account, scene) for line in row["check_lines"]]

    def card_for(self, character: Any, scene: Scene, word: str = "hard") -> dict[str, Any]:
        return self.get_json(
            self.account_of(character),
            "/api/checks/card/",
            {
                "check_type": self.check.pk,
                "difficulty": word,
                "character_id": character.sheet_data.pk,
                "scene": scene.pk,
            },
        )

    def assert_no_point_totals(self, payload: object, where: str) -> None:
        self.assertEqual(keys_in(payload) & FORBIDDEN_KEYS, set(), where)


class APlayerRollsACheckInAScene(_TheTable):
    """Ysmay carries a bonus; Hobb watches the scene."""

    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.ysmay_account = self.account_of(self.ysmay)
        self.hobb_account = self.account_of(self.hobb)
        self.add_points(self.ysmay, 5, "<Test condition>")
        self.scene = self.start_scene(self.ysmay)
        self.telnet(self.ysmay, "say Hello.")
        self.telnet(self.hobb, "say Hello.")
        self.hobb_box = self.mailbox(self.hobb)

    def roll(self) -> None:
        with ROLL_WELL:
            result = self.web(
                self.ysmay, "scene_self_check", check_type_ref=self.check.pk, difficulty="hard"
            )
        self.assertTrue(result.detail.success, result.detail.message)

    def test_the_card_the_roll_and_the_bystanders_line_agree(self) -> None:
        # Ysmay has 9 + 4 points: rank 0. Hard measured from her own level 1 asks the points
        # of level 2, which is where rank 2 starts, so her gap is -2: Daunting.
        gap = expected_gap(OWN_POINTS + 4, measuring_level=1)
        self.assertEqual(gap, -2)
        word = WORD_AT_GAP[gap]

        card = self.card_for(self.ysmay, self.scene)

        self.assertEqual(card["check_name"], "<Test check>")
        chart_names = set(ResultChart.objects.values_list("name", flat=True))
        self.assertIn(card["difficulty_word"], chart_names)
        self.assertEqual(card["difficulty_word"], word)
        self.assertEqual(card["rank_gap"], gap)
        self.assertIsInstance(card["rank_gap"], int)
        self.assertTrue(card["results"])
        self.assertEqual(sum(result["chance_percent"] for result in card["results"]), 100)
        self.assertEqual(
            [(line["label"], line["direction"]) for line in card["modifiers"]],
            [("<Test condition>", "bonus")],
        )
        self.assertIn(card["modifiers"][0]["size"], SIZE_WORDS)
        self.assert_no_point_totals(card, "the card")

        self.roll()

        success = CheckOutcome.objects.get(name="Success")
        expected_line = {
            "check_name": "<Test check>",
            "difficulty_word": word,
            "rank_gap": gap,
            "success_level": success.success_level,
            "success_level_name": "Success",
            "outcome_label": "",
            "can_kill": False,
            "is_critical": False,
        }

        live = live_lines(self.hobb_box)
        self.assertEqual(len(live), 1, live)
        pushed = {key: live[0][key] for key in expected_line}
        self.assertEqual(pushed, expected_line)
        self.assertEqual(live[0]["roller_persona_id"], self.ysmay.sheet_data.primary_persona.pk)
        self.assertNotIn("roller_sheet_id", live[0])

        read = self.feed_lines(self.hobb_account, self.scene)
        self.assertEqual(read, live)

        for call_args, kwargs in self.hobb_box.calls:
            self.assert_no_point_totals((call_args, kwargs), "what Hobb was sent")
        self.assert_no_point_totals(self.feed_rows(self.hobb_account, self.scene), "Hobb's feed")
        for line in (*live, *read):
            self.assertNotIn("modifiers", line)

    def test_her_own_list_names_sizes_and_theirs_names_nothing(self) -> None:
        self.roll()
        (line,) = live_lines(self.hobb_box)
        detail_path = f"/api/checks/consequence-outcomes/{line['outcome_id']}/"

        mine = self.get_json(self.ysmay_account, detail_path)

        self.assertEqual(
            [(row["label"], row["direction"]) for row in mine["modifiers"]],
            [("<Test condition>", "bonus")],
        )
        self.assertIn(mine["modifiers"][0]["size"], SIZE_WORDS)
        self.assertEqual(
            {"label", "size", "direction"}, set(mine["modifiers"][0]), mine["modifiers"][0]
        )
        self.assert_no_point_totals(mine, "Ysmay's own list")

        theirs = self.api(self.hobb_account).get(detail_path)
        self.assertIn(theirs.status_code, (status.HTTP_200_OK, status.HTTP_404_NOT_FOUND))
        if theirs.status_code == status.HTTP_200_OK:
            self.assertEqual(theirs.json()["modifiers"], [])
            self.assert_no_point_totals(theirs.json(), "Hobb's read of her roll")


class ATypedBonusGrowsWithHerLevel(_TheTable):
    """+5 on a condition is half a rank, at the level of whoever types ``check`` (ADR-6099)."""

    def test_the_same_condition_is_half_a_rank_at_every_level(self) -> None:
        seed_doubling_ladder()
        # A rank costs 20 points at level 1 and 160 at level 4. Nothing is above level 10, so a
        # rank there costs what the step from level 9 cost: 5120.
        for level, points in ((1, 10), (4, 80), (10, 2560)):
            roller = self.make_player(f"Level{level}", room=self.room)
            CharacterClassLevelFactory(character=roller.sheet_data, level=level, is_primary=True)
            self.add_points(roller, 5, f"<Blessing {level}>")
            with force_check_outcome(CheckOutcome.objects.get(name="Success")) as rolls:
                told = self.telnet(roller, "check <Test check>")
            with self.subTest(level=level):
                self.assertEqual([call.extra_modifiers for call in rolls.calls], [points], told)


class AGmCallsForACheckInAStoryScene(_TheTable):
    """Ravenna calls for the check from Ysmay, Hobb and Maren, whose totals sit on three ranks."""

    # Each roller's total on the check: her own 9 points and a condition on top of it.
    # 36 and 56 tenths of an 8-point rank are 29 and 45 points.
    TOTALS = {"Ysmay": OWN_POINTS, "Hobb": OWN_POINTS + 29, "Maren": OWN_POINTS + 45}

    def setUp(self) -> None:
        super().setUp()
        self.rollers = {
            name: self.make_player(name, room=self.room) for name in ("Ysmay", "Hobb", "Maren")
        }
        self.ravenna = self.make_player("Ravenna", room=self.room)
        self.add_points(self.rollers["Hobb"], 36, "<Test condition B>")
        self.add_points(self.rollers["Maren"], 56, "<Test condition C>")
        GMProfileFactory(account=self.account_of(self.ravenna), level=GMLevel.JUNIOR)
        self.scene = self.start_scene(self.rollers["Ysmay"])
        self.telnet(self.rollers["Ysmay"], "scene gm Ravenna")
        self.assertTrue(self.scene.is_gm(self.account_of(self.ravenna)))
        self.gm_account = self.account_of(self.ravenna)

    # -- arranging --------------------------------------------------------------

    def run_beat_at(self, level: int | None) -> None:
        """The scene runs a story beat written for ``level``, or no beat for None."""
        beat = None
        if level is not None:
            beat = BeatFactory(episode__chapter__story=StoryFactory(), target_level=level)
        self.scene.running_beat = beat
        self.scene.save(update_fields=["running_beat"])

    def preview(self, word: str = "hard") -> dict[str, Any]:
        return self.get_json(
            self.gm_account,
            "/api/checks/call-preview/",
            {
                "check_type": self.check.pk,
                "difficulty": word,
                "scene": self.scene.pk,
                "targets": [roller.sheet_data.pk for roller in self.rollers.values()],
            },
        )

    def previewed(self, word: str = "hard") -> dict[str, tuple[str, int]]:
        """Each roller's word and gap as the GM's preview lists them, by name."""
        by_sheet = {row["sheet_id"]: row for row in self.preview(word)["rollers"]}
        return {
            name: (
                by_sheet[roller.sheet_data.pk]["difficulty_word"],
                by_sheet[roller.sheet_data.pk]["rank_gap"],
            )
            for name, roller in self.rollers.items()
        }

    def expected(self, measuring_level: int) -> dict[str, tuple[str, int]]:
        """Each roller's word and gap, measured from ``measuring_level``."""
        gaps = {name: expected_gap(total, measuring_level) for name, total in self.TOTALS.items()}
        return {name: (WORD_AT_GAP[gap], gap) for name, gap in gaps.items()}

    # -- the journeys -----------------------------------------------------------

    def test_the_gm_picks_from_six_words_each_standing_for_one_gap(self) -> None:
        words = self.get_json(self.gm_account, "/api/checks/difficulty-words/")

        self.assertEqual({row["key"]: (row["word"], row["rank_gap"]) for row in words}, GM_WORDS)

    def test_each_roller_reads_the_word_the_gm_saw_before_and_after_rolling(self) -> None:
        self.run_beat_at(3)
        expected = self.expected(measuring_level=3)
        # Hard at story level 3 asks level 4's points. Ysmay (rank 0) is Daunting, Hobb
        # (rank 3) Hard and Maren (rank 5) Normal.
        self.assertEqual(
            expected,
            {"Ysmay": ("Daunting", -4), "Hobb": ("Hard", -1), "Maren": ("Normal", 1)},
        )

        preview = self.preview()
        self.assertEqual(preview["story_level"], 3)
        self.assertEqual(self.previewed(), expected)
        gaps = {name: gap for name, (_word, gap) in self.previewed().items()}
        self.assertGreater(gaps["Maren"], gaps["Hobb"])
        self.assertGreater(gaps["Hobb"], gaps["Ysmay"])
        self.assert_no_point_totals(preview, "the GM's preview")

        result = self.web(
            self.ravenna,
            "call_for_check",
            check_type_ref=self.check.pk,
            difficulty="hard",
            targets=[roller.pk for roller in self.rollers.values()],
        )
        self.assertTrue(result.detail.success, result.detail.message)
        call = CheckCall.objects.get(scene=self.scene)

        for name, roller in self.rollers.items():
            prompts = self.get_json(self.account_of(roller), "/api/checks/check-call-targets/")
            (prompt,) = [row for row in prompts if row["call_id"] == call.pk]
            card = prompt["check_card"]
            self.assertEqual((card["difficulty_word"], card["rank_gap"]), expected[name], name)
            self.assertEqual(card["check_name"], "<Test check>")
            self.assertEqual(sum(row["chance_percent"] for row in card["results"]), 100, name)
            self.assert_no_point_totals(prompt, f"{name}'s prompt")

        for roller in self.rollers.values():
            rolled = self.web(roller, "answer_check_call", call_id=call.pk)
            self.assertTrue(rolled.detail.success, rolled.detail.message)

        lines = {
            line["roller_persona_id"]: line for line in self.feed_lines(self.gm_account, self.scene)
        }
        for name, roller in self.rollers.items():
            line = lines[roller.sheet_data.primary_persona.pk]
            self.assertEqual(line["check_name"], "<Test check>", name)
            self.assertEqual((line["difficulty_word"], line["rank_gap"]), expected[name], name)
            self.assertNotIn("modifiers", line)
        self.assert_no_point_totals(list(lines.values()), "the roll lines")

    def test_the_same_word_reads_differently_when_the_story_level_changes(self) -> None:
        self.run_beat_at(3)
        at_three = self.previewed()
        self.run_beat_at(4)

        at_four = self.previewed()

        # Hard at story level 4 asks level 5's points: one rank more than at level 3.
        self.assertEqual(self.preview()["story_level"], 4)
        self.assertEqual(at_four, self.expected(measuring_level=4))
        self.assertEqual(
            at_four,
            {"Ysmay": ("Harrowing", -5), "Hobb": ("Daunting", -2), "Maren": ("Hard", 0)},
        )
        for name in self.rollers:
            self.assertEqual(at_four[name][1], at_three[name][1] - 1, name)
        for name, roller in self.rollers.items():
            card = self.card_for(roller, self.scene)
            self.assertEqual((card["difficulty_word"], card["rank_gap"]), at_four[name], name)

    def test_the_preview_lists_each_rollers_own_level_under_a_story_level(self) -> None:
        """Regression for #5373."""
        own_levels = {"Ysmay": 3, "Hobb": 1, "Maren": 8}
        for name, level in own_levels.items():
            CharacterClassLevelFactory(
                character=self.rollers[name].sheet_data, level=level, is_primary=True
            )
        self.run_beat_at(4)

        preview = self.preview()

        by_sheet = {row["sheet_id"]: row["level"] for row in preview["rollers"]}
        self.assertEqual(preview["story_level"], 4)
        self.assertEqual(
            {name: by_sheet[self.rollers[name].sheet_data.pk] for name in own_levels}, own_levels
        )

    def test_with_no_story_beat_each_roller_is_measured_from_level_one(self) -> None:
        self.run_beat_at(None)

        preview = self.preview()

        # The scene's level is 1, so Hard asks level 2's points: Ysmay (rank 0) is
        # Daunting, Hobb (rank 3) Normal and Maren (rank 5) Easy.
        self.assertEqual(preview["story_level"], 1)
        self.assertEqual({row["level"] for row in preview["rollers"]}, {1})
        self.assertEqual(self.previewed(), self.expected(measuring_level=1))
        self.assertEqual(
            self.previewed(),
            {"Ysmay": ("Daunting", -2), "Hobb": ("Normal", 1), "Maren": ("Easy", 3)},
        )
        for name, roller in self.rollers.items():
            card = self.card_for(roller, self.scene)
            self.assertEqual(
                (card["difficulty_word"], card["rank_gap"]), self.expected(1)[name], name
            )

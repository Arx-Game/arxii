"""Journeys for where a check's level comes from (#5405).

Ravenna, a Junior GM, gives a one-off scene a level and calls checks in it; Ysmay, who started
the scene and is not its GM, reads them.

Expected words, gaps and refusals come from the issue's rules, not from what the code prints:

- A scene's level is the running story beat's target level, else the level a GM set on the
  scene, else 1. The roller's own level never moves it.
- The six words are steps from that level, so a roller as strong as level 1 reads six different
  words in a level 1 scene, each the one that was picked.
- A Junior GM may set a level up to 5. Staff have no limit.
- The seeded ladder gives level N the points 18 + 8 x (N - 1) and rank N, for the low levels
  used here, and the result charts are named by gap.
"""

from __future__ import annotations

from typing import Any

from rest_framework import status

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps
from world.scenes.models import Scene
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.modifier_values import seed_modifier_value_tables
from world.stories.factories import BeatFactory, StoryFactory
from world.traits.models import ResultChart

# Level 1's strength is 18 points. A level 1 character brings 9 of her own to a check with no
# traits, so a condition adds the other 9.
TOP_UP_TO_LEVEL_ONE = 9

# The six words a GM picks from: each word's chart name and the one rank gap it stands for.
GM_WORDS = {
    "trivial": ("Trivial", 5),
    "easy": ("Easy", 3),
    "normal": ("Normal", 1),
    "hard": ("Hard", -1),
    "daunting": ("Daunting", -3),
    "harrowing": ("Harrowing", -5),
}


class ASceneHasALevel(JourneyCase):
    """Ysmay starts a scene and Ravenna, a Junior GM, runs it."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        seed_modifier_value_tables()
        ResultChart.clear_cache()
        seed_default_gm_level_caps()
        self.check = CheckTypeFactory(name="<Test check>", description="<Test check text>")
        self.room = self.make_room("The Test Room")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.ravenna = self.make_player("Ravenna", room=self.room)
        template = ConditionTemplateFactory(name="<Test condition>")
        ConditionCheckModifierFactory(
            condition=template,
            check_type=self.check,
            check_category=None,
            modifier_value=TOP_UP_TO_LEVEL_ONE,
        )
        ConditionInstanceFactory(target=self.ysmay, condition=template)
        self.gm_account = self.account_of(self.ravenna)
        GMProfileFactory(account=self.gm_account, level=GMLevel.JUNIOR)
        self.telnet(self.ysmay, "scene start")
        self.scene = Scene.objects.active_for_room(self.room).first()
        self.assertIsNotNone(self.scene)
        self.telnet(self.ysmay, "scene gm Ravenna")
        self.assertTrue(self.scene.is_gm(self.gm_account))

    # -- acting -----------------------------------------------------------------

    def set_level(self, account: Any, level: int | None) -> Any:
        return self.api(account).patch(
            f"/api/scenes/{self.scene.pk}/", {"level": level}, format="json"
        )

    def assert_level_set(self, account: Any, level: int) -> None:
        response = self.set_level(account, level)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.json()["level"], level)

    def read_called_check(self, word: str) -> tuple[str, int]:
        """Ravenna calls for the check at ``word``; Ysmay reads her prompt's word and gap."""
        result = self.web(
            self.ravenna,
            "call_for_check",
            check_type_ref=self.check.pk,
            difficulty=word,
            targets=[self.ysmay.pk],
        )
        self.assertTrue(result.detail.success, result.detail.message)
        response = self.api(self.account_of(self.ysmay)).get("/api/checks/check-call-targets/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) else data
        newest = max(rows, key=lambda row: row["call_id"])
        card = newest["check_card"]
        return card["difficulty_word"], card["rank_gap"]

    def call_preview(self) -> dict[str, Any]:
        response = self.api(self.gm_account).get(
            "/api/checks/call-preview/",
            {
                "check_type": self.check.pk,
                "difficulty": "normal",
                "scene": self.scene.pk,
                "targets": [self.ysmay.sheet_data.pk],
            },
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        return response.json()

    # -- the journeys -----------------------------------------------------------

    def test_a_level_one_roller_reads_six_different_words_in_a_level_one_scene(self) -> None:
        self.assert_level_set(self.gm_account, 1)

        read = {word: self.read_called_check(word) for word in GM_WORDS}

        self.assertEqual(read, GM_WORDS)
        self.assertEqual(len({shown for shown, _gap in read.values()}), len(GM_WORDS))

    def test_a_higher_scene_level_makes_the_same_word_harder(self) -> None:
        self.assert_level_set(self.gm_account, 3)

        # Two levels above hers, so every gap is two ranks lower.
        self.assertEqual(self.read_called_check("normal"), ("Hard", -1))
        self.assertEqual(self.read_called_check("trivial"), ("Easy", 3))
        self.assertEqual(self.call_preview()["story_level"], 3)

    def test_with_no_level_declared_the_level_is_one(self) -> None:
        self.assertEqual(self.read_called_check("normal"), GM_WORDS["normal"])
        self.assertEqual(self.call_preview()["story_level"], 1)

    def test_a_beats_level_wins_over_the_scenes(self) -> None:
        self.assert_level_set(self.gm_account, 2)
        beat = BeatFactory(episode__chapter__story=StoryFactory(), target_level=4)
        self.scene.running_beat = beat
        self.scene.save(update_fields=["running_beat"])

        self.assertEqual(self.call_preview()["story_level"], 4)
        self.assertEqual(self.read_called_check("normal"), ("Daunting", -2))
        detail = self.api(self.gm_account).get(f"/api/scenes/{self.scene.pk}/").json()
        self.assertEqual(
            (detail["level"], detail["beat_level"], detail["viewer_can_set_level"]),
            (2, 4, True),
        )

    def test_a_junior_gm_is_held_to_her_ranks_limit_and_staff_are_not(self) -> None:
        refused = self.set_level(self.gm_account, 8)

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertEqual(
            refused.json(), {"level": ["Level 8 is above the limit of 5 for this GM rank."]}
        )
        self.assert_level_set(self.gm_account, 5)
        self.assert_level_set(AccountFactory(is_staff=True), 20)

    def test_the_scenes_starter_who_is_not_a_gm_cannot_set_a_level(self) -> None:
        starter = self.account_of(self.ysmay)
        self.assert_level_set(self.gm_account, 2)

        refused = self.set_level(starter, 3)

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertEqual(refused.json(), {"level": ["Only a GM or staff can set a scene's level."]})
        detail = self.api(starter).get(f"/api/scenes/{self.scene.pk}/").json()
        self.assertFalse(detail["viewer_can_set_level"])
        self.assertIsNone(detail["level"])

    def test_the_same_limit_holds_on_a_story_beats_level(self) -> None:
        beat = BeatFactory(episode__chapter__story=StoryFactory(owners=[self.gm_account]))

        refused = self.api(self.gm_account).patch(
            f"/api/beats/{beat.pk}/", {"target_level": 8}, format="json"
        )

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.content)
        self.assertEqual(
            refused.json(),
            {"target_level": ["Level 8 is above the limit of 5 for this GM rank."]},
        )

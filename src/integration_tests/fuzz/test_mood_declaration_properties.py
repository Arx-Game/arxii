"""Fuzz: a declared mood adds levels up to the cap and charges for exactly those (#5614).

The owner's ruling 7 and the spec's calls 13 and 14, from the issue:

    7. "Player picks how deeply and costs more fatigue ... letting it stack as she feels more
    deeply, up to some defined cap."

    13. Each level of depth is one stack of the condition, and the cap is the condition's "Max
    stacks". A declaration that would pass the cap adds the levels that fit and charges for
    those. At the cap it is refused and costs nothing.

    14. Each level is charged separately through the game's fatigue function at medium effort.
    The total is exactly the levels added times what one level costs that character.

Over any run of declarations of depth 1 to 5, in either of two words that name the same
condition, the depth she carries equals the sum of the levels the declarations recorded, never
passes the cap, and the fatigue she has equals the levels added times what ``fatigue_cost_for``
gives one level. A declaration at the cap is refused and changes nothing.
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.constants import ActionCategory
from actions.errors import TARGET_UNAVAILABLE_MESSAGE, InputRefused
from evennia_extensions.factories import CharacterFactory, RoomFactory
from world.character_sheets.factories import CharacterSheetFactory, MoodOptionFactory
from world.character_sheets.models import CharacterSheet, MoodOption
from world.conditions.constants import DurationType, StackBehavior
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.services import get_condition_instance
from world.fatigue.constants import EffortLevel
from world.fatigue.services import fatigue_cost_for, get_or_create_fatigue_pool
from world.magic.factories import KindlingConfigFactory
from world.magic.models import MoodDeclaration
from world.magic.services.moods import declare_mood
from world.scenes.factories import SceneFactory

CAP = 4
LEVEL_COST = 3
WORDS = ("Seething", "Quiet Fury")

#: One step: which word she declares and how deep she asks to go.
declarations = st.tuples(st.integers(0, len(WORDS) - 1), st.integers(1, 5))
runs = st.lists(declarations, min_size=1, max_size=10)


class DeclaredMoodAddsLevelsUpToTheCap(HypothesisTestCase):
    """One character, one hidden scene-long condition capped at 4, two words naming it."""

    @classmethod
    def setUpTestData(cls) -> None:
        KindlingConfigFactory(mood_fatigue_cost=LEVEL_COST)
        condition = ConditionTemplateFactory(
            name="Feeling Seething",
            default_duration_type=DurationType.SCENE,
            max_stacks=CAP,
            stack_behavior=StackBehavior.INTENSITY,
            is_visible_to_others=False,
        )
        cls.word_ids = [
            MoodOptionFactory(
                name=name, condition=condition, fatigue_category=ActionCategory.MENTAL
            ).pk
            for name in WORDS
        ]
        cls.condition_id = condition.pk
        # A feeling needs a scene: she stands in a room where one is running.
        room = RoomFactory(db_key="The Lantern")
        SceneFactory(room=room, name="Supper at the Lantern")
        cls.sheet_id = CharacterSheetFactory(character=CharacterFactory(location=room)).pk
        flush_cache()

    def _fatigue(self, sheet: CharacterSheet) -> int:
        return get_or_create_fatigue_pool(sheet).get_current(ActionCategory.MENTAL)

    def _carried(self, sheet: CharacterSheet) -> int:
        instance = get_condition_instance(
            sheet.character, MoodOption.objects.get(pk=self.word_ids[0]).condition
        )
        return 0 if instance is None else instance.severity

    @settings(max_examples=40, deadline=None)
    @given(runs)
    def test_levels_never_pass_the_cap_and_each_level_is_charged_once(self, run) -> None:
        flush_cache()
        sheet = CharacterSheet.objects.get(pk=self.sheet_id)
        one_level = fatigue_cost_for(sheet, ActionCategory.MENTAL, LEVEL_COST, EffortLevel.MEDIUM)
        fatigue_before = self._fatigue(sheet)
        # The expected depth is worked out here from the rule alone (the levels asked for, up to
        # the cap), never read back from what the code under test wrote.
        expected = 0
        for index, depth in run:
            mood = MoodOption.objects.get(pk=self.word_ids[index])
            tired_before = self._fatigue(sheet)
            written_before = MoodDeclaration.objects.filter(character_sheet=sheet).count()
            if expected >= CAP:
                with self.assertRaises(InputRefused) as refused:
                    declare_mood(sheet, mood, reason="It keeps coming back.", depth=depth)
                self.assertEqual(refused.exception.user_message, TARGET_UNAVAILABLE_MESSAGE)
                self.assertEqual(self._carried(sheet), expected)
                self.assertEqual(self._fatigue(sheet), tired_before)
                self.assertEqual(
                    MoodDeclaration.objects.filter(character_sheet=sheet).count(), written_before
                )
                continue
            added = min(depth, CAP - expected)
            expected = min(CAP, expected + depth)
            declared = declare_mood(sheet, mood, reason="It keeps coming back.", depth=depth)
            self.assertEqual(declared.added, added)
            self.assertEqual(declared.carried, expected)
            self.assertEqual(declared.fatigue_charged, added * one_level)
            self.assertEqual(self._carried(sheet), expected)
            self.assertEqual(self._fatigue(sheet), tired_before + added * one_level)

        self.assertEqual(self._carried(sheet), expected)
        self.assertEqual(self._fatigue(sheet) - fatigue_before, expected * one_level)
        # A second check on the record: the rows add up to the same depth.
        recorded = sum(
            MoodDeclaration.objects.filter(character_sheet=sheet).values_list(
                "depth_added", flat=True
            )
        )
        self.assertEqual(recorded, expected)

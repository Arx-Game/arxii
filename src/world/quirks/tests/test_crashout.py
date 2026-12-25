"""Module tests for the crashout: what a failed roll about an entry costs (#5381 step 5).

The rules these read from, in the owner's words and the confirmed calls:

    25. "When a check tagged with a goal, a like or a struggle fails, the character takes
        extra fatigue. ... It is a flat 10 and not a share of capacity ... It lands in the
        social pool for a social check and in the mental pool for any other. The same
        failure adds a small amount of Dismay."
    26. "The player is told only the owner's line: 'You become more socially fatigued.
        <New state>.' No reason is given."
    28. "A roll ... fails when it is Failure or worse. A Partial Success neither earns nor
        costs."
    65. "A crashout adds 2. Hubris adds 10 more on a failed goal check."
    96. "A check is social when its category says so."

and the card rows: Easygoing "The penalty from a crashout is halved", Insufferably Smug
"Every crashout is three times as bad", together "percentages add, so the crashout is 25
fatigue", Melodramatic "gains Dismay twice as fast", Anger Issues "Any crashout gives the
character anger", Vainglorious "Any crashout applies the Embarrassed condition".

Every expected number below is worked from those sentences. A character here has 20
points of capacity in the social and the mental pool (a composure and a stability of 20,
10 capacity for each 10 points of the stat), so the zones are: under 41 percent Fresh,
under 61 Strained, under 81 Tired, under 100 Overexerted, then Exhausted.

The journeys (``integration_tests/test_tagged_check_journeys.py``) run on the PostgreSQL
tier only, so these are what proves the crashout on the SQLite tier. A condition here
leaves "Has progression" unticked, because applying a ticked one reads its first stage
with a PostgreSQL-only query; the journey applies a ticked one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

from django.test import TestCase

from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.conditions.factories import ConditionStageFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import DistinctionCrashoutCondition
from world.fatigue.models import FatiguePool
from world.fatigue.tests import setup_stat
from world.goals.factories import CharacterGoalFactory
from world.mechanics.constants import (
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
    CRASHOUT_CATEGORY_NAME,
    CRASHOUT_FATIGUE_PERCENT_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_condition_percent, grant_lever
from world.narrative.constants import NarrativeCategory
from world.narrative.models import NarrativeMessage, NarrativeMessageDelivery
from world.quirks.check_context import open_check_context, settle_check_context
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import SINGLETON_PK, QuirkConfig, TaggedCheck
from world.quirks.tests.roll_setup import hold, make_player, make_room
from world.quirks.types import CheckContext
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.models import Interaction
from world.traits.models import CharacterTraitValue, TraitCategory

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.conditions.models import ConditionTemplate

CRITICAL_FAILURE, FAILURE, PARTIAL, SUCCESS = -2, -1, 0, 1

GOAL_TITLE = "Win the summer tourney"
STRUGGLE_NAME = "Taking the bait"


class _Told:
    """What one character's ``msg`` was sent, for a character given one live session."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.frames: list[dict[str, Any]] = []

    def __call__(self, text: object = None, *args: Any, **kwargs: Any) -> None:
        del args, kwargs
        if isinstance(text, tuple):
            self.lines.append(str(text[0]))
            self.frames.append(dict(text[1]))
        elif text is not None:
            self.lines.append(str(text))


class CrashoutCase(TestCase):
    """Kathryn and a bystander in one room. Kathryn has a goal and a struggle."""

    def setUp(self) -> None:
        self.room = make_room("The Gilded Hall")
        self.kathryn = make_player("Kathryn", room=self.room)
        self.bystander = make_player("Bystander", room=self.room)
        self.sheet = self.kathryn.sheet_data
        setup_stat(self.kathryn, "composure", 20, TraitCategory.SOCIAL)
        setup_stat(self.kathryn, "stability", 20, TraitCategory.MENTAL)
        self.goal = CharacterGoalFactory(character=self.sheet, title=GOAL_TITLE, points=10)
        self.struggle = QuirkFactory(
            character=self.sheet, kind=QuirkKind.STRUGGLE, name=STRUGGLE_NAME
        )
        self.social_check = CheckTypeFactory(category=CheckCategoryFactory(is_social=True))
        self.other_check = CheckTypeFactory(category=CheckCategoryFactory())

    def crash(
        self,
        level: int = FAILURE,
        *,
        check_type: CheckType | None = None,
        about_goal: bool = False,
        about_quirk: bool = True,
        **settle: Any,
    ) -> TaggedCheck | None:
        """Roll about the struggle (and the goal when asked), land at ``level`` and settle,
        letting the lines a commit sends go out."""
        check_type = check_type or self.social_check
        context = CheckContext(
            goal=self.goal if about_goal else None,
            quirk=self.struggle if about_quirk else None,
        )
        with self.captureOnCommitCallbacks(execute=True):
            opened = open_check_context(self.sheet, context, check_type=check_type)
            return settle_check_context(
                opened, make_check_result(level, check_type=check_type), **settle
            )

    def set_stat(self, name: str, value: int) -> None:
        """Change one of Kathryn's stats, and with it that pool's capacity."""
        row = CharacterTraitValue.objects.get(character=self.sheet, trait__name=name)
        row.value = value
        row.save()

    def fatigue(self) -> tuple[int, int, int]:
        """Kathryn's (social, mental, physical) fatigue. A character with no row has none."""
        pool = FatiguePool.objects.filter(character_sheet=self.sheet).first()
        if pool is None:
            return (0, 0, 0)
        pool.refresh_from_db()
        return (pool.social_current, pool.mental_current, pool.physical_current)

    def severity(self, condition: ConditionTemplate) -> int | None:
        """The points Kathryn holds of ``condition``, or None when she has no instance."""
        return (
            ConditionInstance.objects.filter(target=self.kathryn, condition=condition)
            .values_list("severity", flat=True)
            .first()
        )

    def link_dismay(self, **fields: Any) -> ConditionTemplate:
        """The Dismay condition, linked on the settings row as staff link it."""
        dismay = ConditionTemplateFactory(name="Dismay")
        QuirkConfig.objects.create(pk=SINGLETON_PK, dismay_condition=dismay, **fields)
        return dismay

    def card(
        self, condition: ConditionTemplate, amount: int, *, needs_goal_tag: bool = False
    ) -> DistinctionCrashoutCondition:
        """A card Kathryn holds that builds ``condition`` on a crashout."""
        distinction = DistinctionFactory()
        CharacterDistinctionFactory(character=self.sheet, distinction=distinction)
        return DistinctionCrashoutCondition.objects.create(
            distinction=distinction,
            condition=condition,
            amount=amount,
            needs_goal_tag=needs_goal_tag,
        )

    def lines_stored_for(self, character: ObjectDB) -> list[str]:
        return list(
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet=character.sheet_data)
            .order_by("pk")
            .values_list("message__body", flat=True)
        )


class ThePoolAndTheFlatTen(CrashoutCase):
    def test_a_failed_social_check_adds_ten_to_the_social_pool(self) -> None:
        self.crash(check_type=self.social_check)

        assert self.fatigue() == (10, 0, 0)

    def test_any_other_failed_check_adds_ten_to_the_mental_pool(self) -> None:
        self.crash(check_type=self.other_check)

        assert self.fatigue() == (0, 10, 0)

    def test_a_critical_failure_is_a_failure(self) -> None:
        self.crash(CRITICAL_FAILURE)

        assert self.fatigue() == (10, 0, 0)

    def test_a_roll_about_a_goal_alone_crashes_out(self) -> None:
        self.crash(about_goal=True, about_quirk=False)

        assert self.fatigue() == (10, 0, 0)

    def test_the_ten_is_flat_whatever_the_capacity(self) -> None:
        """Rule 25: "a flat 10 and not a share of capacity"."""
        self.set_stat("composure", 90)

        self.crash()

        assert self.fatigue() == (10, 0, 0)

    def test_the_settings_row_holds_the_number(self) -> None:
        QuirkConfig.objects.create(pk=SINGLETON_PK, crashout_fatigue=4)

        self.crash()

        assert self.fatigue() == (4, 0, 0)


class NothingBelowAFailure(CrashoutCase):
    def setUp(self) -> None:
        super().setUp()
        self.dismay = self.link_dismay()
        self.angry = ConditionTemplateFactory(name="Angry")
        self.card(self.angry, 1)

    def assert_nothing_happened(self) -> None:
        assert self.fatigue() == (0, 0, 0)
        assert not ConditionInstance.objects.filter(target=self.kathryn).exists()
        # A success pays a reverie and tells the player so; no crashout line is sent.
        assert not NarrativeMessage.objects.exclude(body__startswith="You gain a reverie").exists()

    def test_a_partial_success_neither_earns_nor_costs(self) -> None:
        self.crash(PARTIAL, about_goal=True)

        self.assert_nothing_happened()

    def test_a_success_costs_nothing(self) -> None:
        self.crash(SUCCESS, about_goal=True)

        self.assert_nothing_happened()

    def test_a_failed_roll_with_no_tag_costs_nothing(self) -> None:
        """A reverie spent on a roll about nothing leaves a record and no crashout."""
        hold(self.sheet, 1)
        with self.captureOnCommitCallbacks(execute=True):
            opened = open_check_context(
                self.sheet, CheckContext(spend_reverie=True), check_type=self.social_check
            )
            settle_check_context(opened, make_check_result(FAILURE, check_type=self.social_check))

        self.assert_nothing_happened()


class TheCrashoutLever(CrashoutCase):
    def lever(self, percent: int) -> None:
        grant_lever(
            self.sheet, CRASHOUT_CATEGORY_NAME, CRASHOUT_FATIGUE_PERCENT_TARGET_NAME, percent
        )

    def test_easygoing_halves_it(self) -> None:
        self.lever(-50)

        self.crash()

        assert self.fatigue() == (5, 0, 0)

    def test_insufferably_smug_makes_it_three_times_as_bad(self) -> None:
        self.lever(200)

        self.crash()

        assert self.fatigue() == (30, 0, 0)

    def test_both_cards_add_their_percentages(self) -> None:
        """The spec's own figure: "percentages add, so the crashout is 25 fatigue"."""
        self.lever(-50)
        self.lever(200)

        self.crash()

        assert self.fatigue() == (25, 0, 0)

    def test_the_lever_moves_the_fatigue_and_not_the_dismay(self) -> None:
        dismay = self.link_dismay()
        self.lever(200)

        self.crash()

        assert self.fatigue() == (30, 0, 0)
        assert self.severity(dismay) == 2

    def test_a_lever_that_takes_all_of_it_adds_none_and_says_nothing(self) -> None:
        dismay = self.link_dismay()
        self.lever(-100)

        self.crash()

        assert self.fatigue() == (0, 0, 0)
        # The Dismay is its own cost and still lands.
        assert self.severity(dismay) == 2
        # The line says she is more fatigued, and she is not.
        assert self.lines_stored_for(self.kathryn) == []


class Dismay(CrashoutCase):
    def test_a_crashout_adds_two_points_of_the_linked_condition(self) -> None:
        dismay = self.link_dismay()

        self.crash()

        assert self.severity(dismay) == 2

    def test_each_crashout_adds_two_more(self) -> None:
        dismay = self.link_dismay()

        self.crash()
        self.crash()
        self.crash()

        assert self.severity(dismay) == 6

    def test_points_climb_the_stages_by_their_thresholds(self) -> None:
        """Alas at 10, Alack at 30 and Woe at 90 (the amendments to rulings 65 and 67)."""
        dismay = self.link_dismay()
        alas, _alack, _woe = (
            ConditionStageFactory(
                condition=dismay,
                stage_order=order,
                name=name,
                severity_threshold=threshold,
                rounds_to_next=None,
            )
            for order, name, threshold in ((1, "Alas", 10), (2, "Alack", 30), (3, "Woe", 90))
        )

        for _ in range(4):
            self.crash()
        instance = ConditionInstance.objects.get(target=self.kathryn, condition=dismay)
        assert (instance.severity, instance.current_stage) == (8, None)

        self.crash()

        instance.refresh_from_db()
        assert (instance.severity, instance.current_stage) == (10, alas)

    def test_a_first_crashout_lands_at_the_level_its_points_reach(self) -> None:
        """A first crashout's 2 points read the levels by their thresholds, as later gains do.

        With a silent first level at 1 point before Alas at 10, the first crashout lands
        at the silent level; the 2 points are below Alas.
        """
        dismay = self.link_dismay()
        silent, _alas, _alack, _woe = (
            ConditionStageFactory(
                condition=dismay,
                stage_order=order,
                name=name,
                severity_threshold=threshold,
                rounds_to_next=None,
            )
            for order, name, threshold in (
                (1, "Uneasy", 1),
                (2, "Alas", 10),
                (3, "Alack", 30),
                (4, "Woe", 90),
            )
        )

        self.crash()

        instance = ConditionInstance.objects.get(target=self.kathryn, condition=dismay)
        assert (instance.severity, instance.current_stage) == (2, silent)

    def test_a_first_crashout_past_a_threshold_lands_at_that_level(self) -> None:
        """Hubris's 10 and the crashout's 2 make 12 on a first failed goal check: Alas."""
        dismay = self.link_dismay()
        alas, _alack, _woe = (
            ConditionStageFactory(
                condition=dismay,
                stage_order=order,
                name=name,
                severity_threshold=threshold,
                rounds_to_next=None,
            )
            for order, name, threshold in ((1, "Alas", 10), (2, "Alack", 30), (3, "Woe", 90))
        )
        self.card(dismay, 10, needs_goal_tag=True)

        self.crash(about_goal=True)

        instance = ConditionInstance.objects.get(target=self.kathryn, condition=dismay)
        assert (instance.severity, instance.current_stage) == (12, alas)

    def test_with_no_condition_linked_the_dismay_is_skipped(self) -> None:
        """The owner has not written Dismay yet: the rest of the crashout still happens."""
        ConditionTemplateFactory(name="Dismay")

        self.crash()

        assert self.fatigue() == (10, 0, 0)
        assert not ConditionInstance.objects.filter(target=self.kathryn).exists()
        assert self.lines_stored_for(self.kathryn) == [
            "You become more socially fatigued. Strained."
        ]

    def test_the_settings_row_holds_the_number(self) -> None:
        dismay = self.link_dismay(crashout_dismay=3)

        self.crash()

        assert self.severity(dismay) == 3

    def test_melodramatic_gains_dismay_twice_as_fast(self) -> None:
        dismay = self.link_dismay()
        grant_condition_percent(self.sheet, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, dismay, 100)

        self.crash()
        assert self.severity(dismay) == 4

        self.crash()
        assert self.severity(dismay) == 8

    def test_a_character_who_gains_no_dismay_takes_the_rest(self) -> None:
        """A build rate of -100 means nothing lands; the crashout must not stop there."""
        dismay = self.link_dismay()
        angry = ConditionTemplateFactory(name="Angry")
        self.card(angry, 1)
        grant_condition_percent(self.sheet, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, dismay, -100)

        self.crash()

        assert self.severity(dismay) is None
        assert self.severity(angry) == 1
        assert self.fatigue() == (10, 0, 0)
        assert self.lines_stored_for(self.kathryn) == [
            "You become more socially fatigued. Strained."
        ]


class TheConditionsACardNames(CrashoutCase):
    def setUp(self) -> None:
        super().setUp()
        self.angry = ConditionTemplateFactory(name="Angry")
        self.embarrassed = ConditionTemplateFactory(name="Embarrassed")

    def test_a_card_applies_its_condition_on_any_crashout(self) -> None:
        """Anger Issues and Vainglorious: "Any crashout gives the character anger"."""
        self.card(self.angry, 1)
        self.card(self.embarrassed, 1)

        self.crash(about_goal=False)

        assert self.severity(self.angry) == 1
        assert self.severity(self.embarrassed) == 1

    def test_a_second_crashout_adds_to_the_condition_she_has(self) -> None:
        self.card(self.angry, 2)

        self.crash()
        self.crash()

        assert self.severity(self.angry) == 4
        assert ConditionInstance.objects.filter(target=self.kathryn).count() == 1

    def test_a_row_that_needs_a_goal_waits_for_a_roll_about_a_goal(self) -> None:
        self.card(self.angry, 5, needs_goal_tag=True)

        self.crash(about_goal=False)
        assert self.severity(self.angry) is None

        self.crash(about_goal=True)
        assert self.severity(self.angry) == 5

    def test_a_goal_alone_is_enough_for_a_row_that_needs_one(self) -> None:
        self.card(self.angry, 5, needs_goal_tag=True)

        self.crash(about_goal=True, about_quirk=False)

        assert self.severity(self.angry) == 5

    def test_hubris_adds_ten_more_dismay_on_a_failed_goal_check(self) -> None:
        """Rule 65: "A crashout adds 2. Hubris adds 10 more on a failed goal check"."""
        dismay = self.link_dismay()
        self.card(dismay, 10, needs_goal_tag=True)

        self.crash(about_goal=False)
        assert self.severity(dismay) == 2

        self.crash(about_goal=True)
        assert self.severity(dismay) == 2 + 12
        assert ConditionInstance.objects.filter(target=self.kathryn).count() == 1

    def test_a_cards_condition_builds_at_the_holders_rate(self) -> None:
        """Vainglorious: "embarrassment advances twice as fast"."""
        self.card(self.embarrassed, 3)
        grant_condition_percent(
            self.sheet, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, self.embarrassed, 100
        )

        self.crash()

        assert self.severity(self.embarrassed) == 6

    def test_a_card_she_does_not_hold_does_nothing(self) -> None:
        DistinctionCrashoutCondition.objects.create(
            distinction=DistinctionFactory(), condition=self.angry, amount=1
        )
        theirs = DistinctionFactory()
        CharacterDistinctionFactory(character=self.bystander.sheet_data, distinction=theirs)
        DistinctionCrashoutCondition.objects.create(
            distinction=theirs, condition=self.embarrassed, amount=1
        )

        self.crash()

        assert not ConditionInstance.objects.exists()

    def test_a_cover_story_grants_nothing(self) -> None:
        cover = DistinctionFactory()
        CharacterDistinctionFactory(character=self.sheet, distinction=cover, is_cover=True)
        DistinctionCrashoutCondition.objects.create(
            distinction=cover, condition=self.angry, amount=1
        )

        self.crash()

        assert self.severity(self.angry) is None


class TheLine(CrashoutCase):
    def listen(self, character: ObjectDB) -> _Told:
        """Give ``character`` one live session and record what its ``msg`` is sent."""
        told = _Told()
        sessions = patch.object(character.sessions, "all", return_value=[MagicMock()])
        sessions.start()
        self.addCleanup(sessions.stop)
        character.msg = told
        self.addCleanup(character.__dict__.pop, "msg", None)
        return told

    def test_a_social_crashout_says_socially_and_the_new_zone(self) -> None:
        """10 of 20 is 50 percent: Strained. The spec's own example line."""
        self.crash(check_type=self.social_check)

        assert self.lines_stored_for(self.kathryn) == [
            "You become more socially fatigued. Strained."
        ]

    def test_any_other_crashout_says_mentally(self) -> None:
        self.crash(check_type=self.other_check)

        assert self.lines_stored_for(self.kathryn) == [
            "You become more mentally fatigued. Strained."
        ]

    def test_the_zone_is_the_one_she_is_in_after_the_fatigue(self) -> None:
        """30 of 20 is past all of it: Exhausted. 5 of 20 is 25 percent: Fresh."""
        grant_lever(self.sheet, CRASHOUT_CATEGORY_NAME, CRASHOUT_FATIGUE_PERCENT_TARGET_NAME, 200)
        self.crash(check_type=self.social_check)
        grant_lever(self.sheet, CRASHOUT_CATEGORY_NAME, CRASHOUT_FATIGUE_PERCENT_TARGET_NAME, -250)
        self.crash(check_type=self.other_check)

        assert self.lines_stored_for(self.kathryn) == [
            "You become more socially fatigued. Exhausted.",
            "You become more mentally fatigued. Fresh.",
        ]

    def test_the_line_is_sent_when_the_zone_did_not_change(self) -> None:
        """A capacity of 90: 10 and then 20 are both under 41 percent."""
        self.set_stat("stability", 90)

        self.crash(check_type=self.other_check)
        self.crash(check_type=self.other_check)

        assert self.lines_stored_for(self.kathryn) == [
            "You become more mentally fatigued. Fresh.",
            "You become more mentally fatigued. Fresh.",
        ]

    def test_only_the_roller_is_sent_it(self) -> None:
        kathryn_told = self.listen(self.kathryn)
        bystander_told = self.listen(self.bystander)
        room_told = _Told()
        self.room.msg_contents = room_told
        self.addCleanup(self.room.__dict__.pop, "msg_contents", None)
        self.link_dismay()
        self.card(ConditionTemplateFactory(name="Angry"), 1)

        self.crash(about_goal=True)

        assert [line for line in kathryn_told.lines if "fatigued" in line] == [
            "|R[NARRATIVE]|n You become more socially fatigued. Strained."
        ]
        (frame,) = kathryn_told.frames
        assert frame == {"type": "narrative", "category": NarrativeCategory.SYSTEM}
        assert bystander_told.lines == []
        assert room_told.lines == []
        # The stored message is hers alone, for a player who was not connected.
        assert self.lines_stored_for(self.bystander) == []
        assert NarrativeMessageDelivery.objects.count() == 1

    def test_nothing_in_it_or_beside_it_names_the_entry_or_the_reason(self) -> None:
        self.crash(about_goal=True)

        message = NarrativeMessage.objects.get()
        assert message.body == "You become more socially fatigued. Strained."
        assert message.ooc_note == ""
        for word in (GOAL_TITLE, STRUGGLE_NAME, "goal", "struggle", "crashout", "roll"):
            assert word.lower() not in message.body.lower()

    def test_it_waits_for_the_roll_to_commit(self) -> None:
        opened = open_check_context(
            self.sheet, CheckContext(quirk=self.struggle), check_type=self.social_check
        )
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            settle_check_context(opened, make_check_result(FAILURE, check_type=self.social_check))

        assert not NarrativeMessage.objects.exists()
        for callback in callbacks:
            callback()
        assert NarrativeMessage.objects.exists()


class AnEphemeralScene(CrashoutCase):
    def test_the_crashout_still_runs_where_nothing_is_stored(self) -> None:
        """Call 89: no record is kept there. The roll still counts."""
        dismay = self.link_dismay()
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL)
        unstored = Interaction.unstored(
            persona=PersonaFactory(character_sheet=self.sheet), scene=scene, content=""
        )

        record = self.crash(about_goal=True, interaction=unstored)

        assert record is None
        assert not TaggedCheck.objects.exists()
        assert self.fatigue() == (10, 0, 0)
        assert self.severity(dismay) == 2
        assert self.lines_stored_for(self.kathryn) == [
            "You become more socially fatigued. Strained."
        ]

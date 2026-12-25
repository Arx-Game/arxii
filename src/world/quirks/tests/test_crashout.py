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

The amounts, the pools, the zones and Dismay's levels are the properties in
``integration_tests/fuzz/test_crashout_properties.py``. A condition here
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
from world.fatigue.tests import setup_stat
from world.goals.factories import CharacterGoalFactory
from world.mechanics.constants import (
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
)
from world.mechanics.test_helpers import grant_condition_percent
from world.narrative.constants import NarrativeCategory
from world.narrative.models import NarrativeMessage, NarrativeMessageDelivery
from world.quirks.check_context import open_check_context, settle_check_context
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import SINGLETON_PK, QuirkConfig, TaggedCheck
from world.quirks.tests.roll_setup import make_player, make_room
from world.quirks.types import CheckContext
from world.traits.models import TraitCategory

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.conditions.models import ConditionTemplate

FAILURE = -1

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


class Dismay(CrashoutCase):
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

    def test_melodramatic_gains_dismay_twice_as_fast(self) -> None:
        dismay = self.link_dismay()
        grant_condition_percent(self.sheet, CONDITION_INTENSITY_PERCENT_CATEGORY_NAME, dismay, 100)

        self.crash()
        assert self.severity(dismay) == 4

        self.crash()
        assert self.severity(dismay) == 8


class TheConditionsACardNames(CrashoutCase):
    def setUp(self) -> None:
        super().setUp()
        self.angry = ConditionTemplateFactory(name="Angry")
        self.embarrassed = ConditionTemplateFactory(name="Embarrassed")

    def test_a_second_crashout_adds_to_the_condition_she_has(self) -> None:
        self.card(self.angry, 2)

        self.crash()
        self.crash()

        assert self.severity(self.angry) == 4
        assert ConditionInstance.objects.filter(target=self.kathryn).count() == 1

    def test_a_goal_alone_is_enough_for_a_row_that_needs_one(self) -> None:
        self.card(self.angry, 5, needs_goal_tag=True)

        self.crash(about_goal=True, about_quirk=False)

        assert self.severity(self.angry) == 5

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

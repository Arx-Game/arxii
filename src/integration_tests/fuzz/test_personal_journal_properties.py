"""Fuzz: one journal for goals, likes and struggles, as properties (#5381).

The maintainer's rules, from the issue and his answers of 2026-12-06:

    38. "A character earns at most 3 [reveries] a week: one for the first roll tagged with a
        like that succeeds, one for the first roll tagged with a struggle that succeeds, and
        one for the first written progress on a goal."

    "What is important is players being able to write about them, and also add updates and
    notes about these little attempts."

    "a like entry could be something that players also journal about, because it could be
    detailing their ongoing struggle or about how their like develops."

and the build's own statement of what that means: a player writes the same kind of entry
about a like or a struggle as about a goal; there is one journal and one XP path; an entry
about a quirk shares the weekly cap with goal entries, adds no new reward and earns no
reverie; an entry is about at most one thing (a goal, or a quirk, or neither).

The weekly cap itself is #3004's: the first three entries a character logs in a game week
pay 1 XP each and a later one pays none. The oracle below is written from those sentences,
never read back from the code: it walks the week's entries in order, pays the first three
that are written, and counts a goal reverie for the first written entry that names a goal.
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.registry import get_action
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.goals.factories import CharacterGoalFactory
from world.goals.models import GoalJournal
from world.progression.models.rewards import ExperiencePointsData
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import QuirkJournalLink
from world.quirks.services import reveries_held
from world.stories.tests.played_by import play_as

#: #3004: entries paid in a game week, and what each pays.
PAID_ENTRIES_A_WEEK = 3
XP_FOR_A_PAID_ENTRY = 1

#: What an entry is about. ``BOTH`` asks for a goal and a like at once, which is refused.
GOAL, LIKE, STRUGGLE, NOTHING, BOTH = "goal", "like", "struggle", "nothing", "both"

entries = st.lists(st.sampled_from([GOAL, LIKE, STRUGGLE, NOTHING, BOTH]), max_size=8)


class OneJournalForGoalsLikesAndStruggles(HypothesisTestCase):
    @settings(max_examples=40, deadline=None)
    @given(entries=entries)
    def test_every_entry_is_about_one_thing_and_shares_the_weeks_xp(
        self, entries: list[str]
    ) -> None:
        account = AccountFactory()
        sheet = CharacterSheetFactory()
        play_as(account, sheet)
        goal = CharacterGoalFactory(character=sheet, ordinal=1)
        quirks = {
            LIKE: QuirkFactory(character=sheet, kind=QuirkKind.LIKE),
            STRUGGLE: QuirkFactory(character=sheet, kind=QuirkKind.STRUGGLE),
        }
        log = get_action("log_goal_progress")

        written = 0
        goal_entry_written = False
        for number, about in enumerate(entries):
            title = f"Entry {number}"
            result = log.run(
                actor=sheet.character,
                goal=goal if about in (GOAL, BOTH) else None,
                quirk=quirks[LIKE] if about == BOTH else quirks.get(about),
                title=title,
                content="What happened.",
            )
            journal = GoalJournal.objects.filter(character=sheet, title=title).first()

            if about == BOTH:
                # An entry is about at most one thing: nothing is written.
                assert not result.success
                assert journal is None
                continue

            assert result.success, result.message
            assert journal is not None
            link = QuirkJournalLink.objects.filter(journal=journal).first()
            # It is about what the player named and nothing else.
            assert journal.goal_id == (goal.pk if about == GOAL else None)
            assert (link.quirk_id if link else None) == (
                quirks[about].pk if about in quirks else None
            )
            # One cap for the week across every entry, whatever it is about.
            paid = XP_FOR_A_PAID_ENTRY if written < PAID_ENTRIES_A_WEEK else 0
            assert journal.xp_awarded == paid
            written += 1
            goal_entry_written = goal_entry_written or about == GOAL

        tracker = ExperiencePointsData.objects.filter(account=account).first()
        earned = tracker.total_earned if tracker else 0
        assert earned == XP_FOR_A_PAID_ENTRY * min(written, PAID_ENTRIES_A_WEEK)
        # Only written progress on a goal earns a reverie, and one a week (rule 38).
        assert reveries_held(sheet) == (1 if goal_entry_written else 0)
        # An entry never has two links, and no link stands without its entry.
        assert QuirkJournalLink.objects.count() == sum(
            1 for about in entries if about in (LIKE, STRUGGLE)
        )

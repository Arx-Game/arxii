"""A mission's ending reaches everyone on it, however it ends (#5686).

Wren and Ash share "First Lessons", which waits for a report to the Ritual Teacher once its
last step is taken. The step staff wrote has no roll. ``STEP`` is the text on it and
``ENDING`` the mission's closing text.
"""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import call, patch

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.missions.constants import (
    ConflictMode,
    ExternalAct,
    MissionStatus,
    OptionKind,
    OptionSource,
)
from world.missions.factories import (
    MissionDeedRecordFactory,
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.services.external_acts import notify_external_act
from world.missions.services.journal import journal_for
from world.missions.services.play import (
    abandon_mission,
    cast_group_vote,
    group_beat,
    resolve_beat_option,
    submit_group_pick,
)
from world.missions.services.run import share_mission, staff_assign_mission
from world.narrative.models import NarrativeMessageDelivery
from world.npc_services.factories import NPCRoleFactory

STEP = "Orrin shows her how to hold the cup."
ENDING = "The lesson is over. Orrin would like to hear how it went."
PING = call(mission_changed=((), {}))


class AMissionEnds(TestCase):
    def setUp(self) -> None:
        self.wren = CharacterSheetFactory().character
        self.ash = CharacterSheetFactory().character

    def last_step(self, **option):
        """A mission whose only step is ``option``, shared by Wren and Ash."""
        template = MissionTemplateFactory(
            name="First Lessons",
            epilogue=ENDING,
            report_to_role=NPCRoleFactory(name="Ritual Teacher"),
        )
        node = MissionNodeFactory(
            template=template, key="learn", is_entry=True, conflict_mode=ConflictMode.GROUP_VOTE
        )
        step = MissionOptionFactory(
            node=node,
            order=0,
            source_kind=OptionSource.AUTHORED,
            authored_ic_framing="Learn it.",
            **option,
        )
        MissionOptionRouteFactory(
            option=step, outcome_tier=None, target_node=None, outcome_text=STEP
        )
        run = staff_assign_mission(template, self.wren)
        share_mission(run, self.ash)
        return run, step

    def told(self, character) -> list[str]:
        return list(
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet=character.sheet_data)
            .order_by("pk")
            .values_list("message__body", flat=True)
        )

    def learn(self, run) -> None:
        """Wren weaves a thread, the act the last step waits for."""
        with self.captureOnCommitCallbacks(execute=True):
            notify_external_act(self.wren.sheet_data, ExternalAct.THREAD_WOVEN)
        run.refresh_from_db()
        self.assertEqual(run.status, MissionStatus.RESOLVED)

    @tag("regression")
    def test_an_open_page_is_told_when_an_outside_act_ends_the_mission(self) -> None:
        """Regression for #5686. The page kept its old journal for five minutes."""
        self.last_step(option_kind=OptionKind.EXTERNAL_ACT, required_act=ExternalAct.THREAD_WOVEN)

        with (
            patch.object(self.wren, "msg") as to_wren,
            patch.object(self.ash, "msg") as to_ash,
        ):
            with self.captureOnCommitCallbacks() as waiting:
                notify_external_act(self.wren.sheet_data, ExternalAct.THREAD_WOVEN)
            self.assertNotIn(PING, to_wren.call_args_list, "a refetch now reads the old journal")
            for callback in waiting:
                callback()

        for box in (to_wren, to_ash):
            self.assertEqual(box.call_args_list.count(PING), 1)

    def told_of(self, change: Callable[[], object]) -> object:
        """Make ``change``, which has to reach Wren's open pages, and return what it returns."""
        with patch.object(self.wren, "msg") as to_wren:
            with self.captureOnCommitCallbacks(execute=True):
                made = change()
        self.assertIn(PING, to_wren.call_args_list)
        return made

    @tag("regression")
    def test_an_open_page_is_told_whenever_the_mission_changes(self) -> None:
        """Regression for #5686. A mission an NPC gave was missing from the open journal."""
        template = MissionTemplateFactory(name="First Lessons")
        arrive = MissionNodeFactory(template=template, key="arrive", is_entry=True)
        learn = MissionNodeFactory(template=template, key="learn")
        greet = MissionOptionFactory(node=arrive, order=0, branch_target=learn)

        run = self.told_of(lambda: staff_assign_mission(template, self.wren))
        self.told_of(lambda: resolve_beat_option(run, self.wren, option_id=greet.pk))
        self.assertEqual(run.current_node, learn)
        self.told_of(lambda: share_mission(run, self.ash))
        self.told_of(lambda: abandon_mission(run, self.wren))

    @tag("regression")
    def test_an_outside_act_that_ends_the_mission_sends_the_closing_text(self) -> None:
        """Regression for #5686. The line held a placeholder for the step and no ending."""
        run, _step = self.last_step(
            option_kind=OptionKind.EXTERNAL_ACT, required_act=ExternalAct.THREAD_WOVEN
        )

        self.learn(run)

        self.assertEqual(self.told(self.wren), [STEP, ENDING])
        self.assertEqual(self.told(self.ash), [ENDING])

    @tag("regression")
    def test_a_member_who_did_not_vote_last_reads_the_ending(self) -> None:
        """Regression for #5686. Her card was refused: the mission was no longer active.

        Ash took the step in an earlier round. Wren takes it in the round that ends the
        mission, so its text is hers to read and Ash is not shown the old round's.
        """
        run, step = self.last_step(option_kind=OptionKind.BRANCH)
        MissionDeedRecordFactory(
            instance=run, actor=self.ash.sheet_data, node=step.node, option=step
        )
        for member in (self.wren, self.ash):
            submit_group_pick(run, member, option_id=step.pk)
        cast_group_vote(run, self.wren, option_id=step.pk)
        with self.captureOnCommitCallbacks(execute=True):
            cast_group_vote(run, self.ash, option_id=step.pk)

        wren_reads = group_beat(run, self.wren).resolved
        ash_reads = group_beat(run, self.ash).resolved

        self.assertTrue(wren_reads.is_terminal)
        self.assertEqual((wren_reads.story_text, wren_reads.epilogue), (STEP, ENDING))
        self.assertEqual(ash_reads.epilogue, ENDING)
        self.assertNotEqual(ash_reads.story_text, STEP)
        self.assertEqual(self.told(self.wren), [STEP, ENDING])
        self.assertEqual(self.told(self.ash), [ENDING])

    @tag("regression")
    def test_the_journal_keeps_the_closing_text_while_a_report_is_due(self) -> None:
        """Regression for #5686. The closing text was blank until the report was made."""
        run, _step = self.last_step(
            option_kind=OptionKind.EXTERNAL_ACT, required_act=ExternalAct.THREAD_WOVEN
        )

        self.learn(run)

        (entry,) = journal_for(self.wren)
        self.assertEqual((entry.status, entry.epilogue), (MissionStatus.RESOLVED, ENDING))

"""Telnet ``gm`` family and ``gm idle`` commands (#2004, #5350).

``gm`` reads each sub-verb through a form and reaches a thin action; no logic lives here.
``gm dashboard`` and ``gm claim`` are GM-gated in their actions; ``gm idle`` is staff-only
(``perm(Admin)``) and its own command.

``gm check``, ``gm award``, ``gm condition`` (#2118, #3431), ``gm dramatic`` (#3387),
``gm suggest`` (#2127), ``gm trap`` (#3002), ``gm summon`` (#3071) and ``gm npc`` (#3426,
``preset=`` #3427) reach the actions the web GM panel dispatches: ``InvokeCatalogCheckAction``,
``GMAwardAction``, ``GMApplyConditionAction``, ``GMRemoveConditionAction``,
``GMTriggerDramaticBeatAction``, ``SubmitCatalogSuggestionAction``, the trap actions,
``SummonPlayerAction`` and ``MintStoryNPCAction``. A character is one in the GM's own room, found
as a GM tool finds one (a masked character also by real name) when the GM holds the action's
standing; ``summon`` reaches a player anywhere.

``gm prompts`` and ``gm prompt send|dismiss|done|confirm|hold|override|answer <id>`` (#4101,
#4333, #4354) are the telnet face of the GM narration-prompt queue, and ``gm standoff
shake|steady <group>=<reason>`` is the GM morale control. A dramatic-moment row is labelled
with the ``moment confirm|dismiss <id>`` verbs that resolve it (#4101 final review, B7).
"""

from __future__ import annotations

from actions.definitions.dramatic_moments import DismissGMPromptAction
from actions.definitions.gm_adjudication import (
    FindCatalogChecksAction,
    GMApplyConditionAction,
    GMAwardAction,
    GMRemoveConditionAction,
    InvokeCatalogCheckAction,
    SummonPlayerAction,
)
from actions.definitions.gm_catalog import SubmitCatalogSuggestionAction
from actions.definitions.gm_combat import GMTriggerDramaticBeatAction
from actions.definitions.gm_dashboard import (
    GMDashboardAction,
    ListGMPromptsAction,
    SendGMPromptDefaultsAction,
)
from actions.definitions.gm_npcs import MintStoryNPCAction
from actions.definitions.gm_standoff import (
    GMStandoffConfirmAction,
    GMStandoffHoldAction,
    GMStandoffOverrideAction,
    GMStandoffShakeAction,
    GMStandoffSteadyAction,
)
from actions.definitions.gm_stories import ClaimGroupStoryRequestAction
from actions.definitions.gm_tables import ListIdleTablesAction
from actions.definitions.traps import ArmTrapAction, GmDisarmTrapAction, ListRoomTrapsAction
from actions.definitions.worship import AnswerBeingPromptAction
from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.syntax.forms import Form

_AWARD = (
    "<character> [dev=<dev>] [stat=<stat>] [hare=<hare>] [technique=<technique>] [reason=<reason>]"
)
_CHECK = "<character> for <check>=<difficulty> [edge=<edge_reason>] [setback=<setback_reason>]"


class CmdGMDashboard(ArxCommand):
    """Show the GM dashboard: tables, sessions, stories needing attention (#2004).

    Usage:
      gm dashboard
      gm claim <request id>
      gm check find [<term>]                    (requires Senior GM+)
      gm check <character> for <check>=<difficulty> [edge=<reason>] [setback=<reason>]
        (requires Senior GM+; use 'stage situation' for consequential checks)
      gm award <character> xp=<amount> [reason=<text>]
      gm award <character> dev=<trait> amount=<n> [reason=<text>]
      gm award <character> hare=<organization> reason=<text>
      gm award <character> stat=<trait>
      gm award <character> technique=<name>
      gm condition <character> condition=<name> [severity=<n>] [duration=<n>] [note=<text>]
      gm condition remove <character> condition=<name> reason=<text>
      gm dramatic <character> reason=<text>     (requires Senior GM+)
      gm suggest <kind>=<text>
      gm trap list
      gm trap arm <id>
      gm trap disarm <id>
      gm summon <character>
      gm npc name=<name> [description=<text>] [preset=<name>]  (requires Junior GM+)
      gm prompts
      gm prompt send <id>
      gm prompt dismiss <id>
      gm prompt done <id>
      gm prompt confirm <id>                    (standoff: they attack)
      gm prompt hold <id>                       (standoff: test again after the next action)
      gm prompt override <id>=<reason>          (standoff: they stay in the standoff)
      gm prompt answer <id>                     (a stewarded being: list what you can send)
      gm prompt answer <id> answer=<answer id>  (send one of the being's answers)
      gm prompt answer <id> text=<words> [clue=<clue id>]
                                                (your own words, Success and above)
      gm prompt answer <id> miracle=<miracle id>  (a rite in your scene: perform a miracle)
      gm prompt answer <id> answer=<answer id> text=<words>
                                                (a rite in your scene: edit its text)
      gm standoff shake <group>=<reason>        (one morale state down)
      gm standoff steady <group>=<reason>       (one morale state up)

    Each of these has its own help: gm table, gm trust, gm idle, gm shade, gm ransom,
    gm grant item, gm grant distinction and gm technique.
    """

    key = "gm"
    aliases = ("gmdashboard",)
    locks = "cmd:all()"
    help_category = "GM"
    action = GMDashboardAction()
    forms = (
        Form("", GMDashboardAction),
        Form("", GMDashboardAction, sub_verb="dashboard"),
        Form("<request_id>", ClaimGroupStoryRequestAction, sub_verb="claim"),
        Form("find <query>", FindCatalogChecksAction, sub_verb="check"),
        Form("", FindCatalogChecksAction, sub_verb="check"),
        Form(_CHECK, InvokeCatalogCheckAction, sub_verb="check"),
        Form(_AWARD, GMAwardAction, sub_verb="award"),
        Form(
            "remove <character> [condition=<condition>] [reason=<reason>]",
            GMRemoveConditionAction,
            sub_verb="condition",
        ),
        Form(
            "<character> [condition=<condition_ref>] [note=<note>]",
            GMApplyConditionAction,
            sub_verb="condition",
        ),
        Form("<character> [reason=<reason>]", GMTriggerDramaticBeatAction, sub_verb="dramatic"),
        Form("<proposal_kind>=<proposal_text>", SubmitCatalogSuggestionAction, sub_verb="suggest"),
        Form("list", ListRoomTrapsAction, sub_verb="trap"),
        Form("arm <trap_id>", ArmTrapAction, sub_verb="trap"),
        Form("disarm <trap_id>", GmDisarmTrapAction, sub_verb="trap"),
        Form("<character>", SummonPlayerAction, sub_verb="summon"),
        Form(
            "[name=<name>] [description=<description>] [preset=<preset>]",
            MintStoryNPCAction,
            sub_verb="npc",
        ),
        Form("", ListGMPromptsAction, sub_verb="prompts"),
        Form("send <prompt_id>", SendGMPromptDefaultsAction, sub_verb="prompt"),
        Form("dismiss <prompt_id>", DismissGMPromptAction, sub_verb="prompt"),
        Form("done <prompt_id>", DismissGMPromptAction, sub_verb="prompt"),
        Form("confirm <prompt_id>", GMStandoffConfirmAction, sub_verb="prompt"),
        Form("hold <prompt_id>", GMStandoffHoldAction, sub_verb="prompt"),
        Form("override <prompt_id>=<reason>", GMStandoffOverrideAction, sub_verb="prompt"),
        Form("answer <prompt_id> [text=<text>]", AnswerBeingPromptAction, sub_verb="prompt"),
        Form("shake <group>=<reason>", GMStandoffShakeAction, sub_verb="standoff"),
        Form("steady <group>=<reason>", GMStandoffSteadyAction, sub_verb="standoff"),
    )

    def _execute(self) -> None:
        words = (self.args or "").split(maxsplit=1)
        if words and words[0].lower() not in {form.sub_verb for form in self.forms}:
            self._refuse_unreachable_subcommand(words[0].lower())
        super()._execute()

    def _refuse_unreachable_subcommand(self, first: str) -> None:
        """Refuse a ``gm <verb>`` that names a command this caller's lock hides.

        ``gm idle`` is its own command, locked to staff. For anyone else the parser
        drops it and the line lands here as the dashboard with the word ``idle``;
        that must read as the refusal an unknown command gets, never as the
        dashboard's usage line (#5406). Every sibling is judged by its own lock, so
        no verb is named here.
        """
        for cmd in self.cmdset.commands if self.cmdset is not None else ():
            words = cmd.key.split()
            names_this_verb = words[:1] == [self.key] and words[1:2] == [first]
            if names_this_verb and not cmd.access(self.caller, "cmd"):
                msg = f"Command '{self.key} {first}' is not available."
                raise CommandError(msg)


class CmdGMIdle(ArxCommand):
    """List idle GM tables (staff-only, #2004)."""

    key = "gm idle"
    aliases = ()
    locks = "cmd:perm(Admin)"
    help_category = "Staff"
    action = ListIdleTablesAction()
    forms = (Form("", ListIdleTablesAction),)

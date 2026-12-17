"""GM combat-encounter lifecycle telnet namespace (#1494, create #3388, #5350).

A thin command face for the encounter actions in ``actions.definitions.gm_combat``: each
sub-verb is a form that reaches its action. No business logic lives here.
"""

from __future__ import annotations

from actions.definitions.duels import ProposeLethalDuelAction
from actions.definitions.gm_combat import (
    AddEncounterParticipantAction,
    AddOpponentAction,
    BeginEncounterRoundAction,
    CreateEncounterAction,
    EndEncounterAction,
    PauseEncounterAction,
    PreviewOpponentDefaultsAction,
    RemoveEncounterParticipantAction,
    RemoveOpponentAction,
    ResolveEncounterRoundAction,
    SetEncounterCurveAction,
    SetEncounterPaceAction,
    SetEncounterRiskAction,
    SetEncounterStakesAction,
    SetEncounterTimerAction,
    SpawnCreatureAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdEncounter(ArxCommand):
    """Manage an active combat encounter in your current room.

    ``add`` and ``duel`` take the opponent's tier, threat pool and level as options typed
    anywhere in the line (``tier=boss pool=3 level=4``); ``add`` puts the position before an
    equals sign (``encounter add tier=boss pool=3 Gate=Gorehorn``). All sub-commands are
    gated by the encounter's scene GM or staff status in the backing action layer.
    """

    key = "encounter"
    aliases = ()
    locks = "cmd:all()"
    forms = (
        Form("<pace_mode>", CreateEncounterAction, sub_verb="create"),
        Form("<pace_mode>", CreateEncounterAction, sub_verb="start"),
        Form("", BeginEncounterRoundAction, sub_verb="begin"),
        Form("", ResolveEncounterRoundAction, sub_verb="resolve"),
        Form("<position>=<name>", AddOpponentAction, sub_verb="add"),
        Form("<name>", AddOpponentAction, sub_verb="add"),
        Form("<persona>", AddOpponentAction, sub_verb="addnamed"),
        Form("<template> [at <position>]", SpawnCreatureAction, sub_verb="spawn"),
        Form("<tier>", PreviewOpponentDefaultsAction, sub_verb="default"),
        Form("<character>", AddEncounterParticipantAction, sub_verb="addpc"),
        Form("<participant>", RemoveEncounterParticipantAction, sub_verb="removepc"),
        Form("<opponent>", RemoveOpponentAction, sub_verb="removenpc"),
        Form("", PauseEncounterAction, sub_verb="pause"),
        Form("", EndEncounterAction, sub_verb="end"),
        Form("<stakes_level>", SetEncounterStakesAction, sub_verb="stakes"),
        Form("<risk_level>", SetEncounterRiskAction, sub_verb="risk"),
        Form("<pace_mode>", SetEncounterPaceAction, sub_verb="pace"),
        Form("<pace_timer_minutes>", SetEncounterTimerAction, sub_verb="timer"),
        Form("<escalation_curve>", SetEncounterCurveAction, sub_verb="curve"),
        Form("<character>=<opponent>", ProposeLethalDuelAction, sub_verb="duel"),
    )

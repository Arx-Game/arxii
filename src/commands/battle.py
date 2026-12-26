"""Telnet battle namespace command (#1592, #2010, #5350).

One ``battle`` command reads a leading subverb against the battle lifecycle actions' inputs.
``battle create`` keeps its own command because the battle's name is free text that comes
before its ``map=`` and ``risk=`` words. The actions hold all the logic.
"""

from __future__ import annotations

from actions.definitions.battles import (
    BattleStatusAction,
    BeginBattleRoundAction,
    BrowseBattleCatalogAction,
    ChallengeChampionDuelAction,
    ConcludeBattleAction,
    CreateBattleAction,
    DeclareBattleActionAction,
    EnlistBattleParticipantAction,
    JoinPlaceEncounterAction,
    ListPlaceEncountersAction,
    OpenPlaceEncounterAction,
    ResolveBattleRoundAction,
    SpawnBattleUnitsAction,
    StageBattleMapAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdBattle(ArxCommand):
    """Take part in a large battle.

    'battle' by itself shows your battle status.

    To act in a round, use 'declare' with a target and 'with <technique>'. The technique must be
    one you know. 'strike' takes the name of an enemy unit. 'support' and 'rescue' take the name
    of a character. A rescue frees a Surrounded ally and earns no victory points.

    'rout' pushes an active enemy unit toward breaking. 'rally' targets a unit on your own side,
    even one that has already routed. 'repel' and 'hold' target a front. 'breach' and 'fortify'
    target a wall, gate or battlement at a front, typed 'place <name> fortification <kind>'.

    'set_environment' casts battlefield weather. The technique decides the kind of weather. With
    no target it covers the whole battle, and 'place <name>' limits it to one front.

    'strike side' attacks every active enemy unit, and 'strike place <name>' attacks every enemy
    unit at one front. 'declare move <place>' moves you to another front. 'declare move
    withdraw' takes you out of the battle. 'declare move <unit> to <place>' orders a unit to
    move. 'declare reposition <place> <dx> <dy>' moves a vehicle you command that far, up to its
    speed.

    Some of these need a command rank in your side's covenant, with your role engaged. 'strike
    side' and weather over the whole battle need the supreme rank. 'strike place', 'repel',
    'hold' and ordering a unit need the supreme or a subordinate rank.

    'duel <front> vs <boss name> pool=<threat pool>' opens a lethal Champion duel at a front.
    You need an engaged Champion role in your side's covenant. Leave out the threat pool to see
    which ones there are.

    'join <front>' joins an open fight at the front where you are stationed. 'encounters' lists
    the fronts with an open fight, with the status and number of fighters for each.

    A GM needs junior trust or higher for the rest. 'encounter open <front>' opens a fight at a
    front. 'create' makes a new battle and ties it to the scene in your room, so 'round',
    'resolve' and 'conclude' work there. 'stage' copies a battle map onto your battle, and the
    '/replace' switch replaces a map that is already there when that is safe. 'spawn' adds units
    to a side, and 'enlist' adds a player character to a side. 'maps' and 'units' search the
    maps and unit types by name. 'stage', 'spawn' and 'enlist' act on the newest battle you
    created that is not yet resolved, wherever you are.
    """

    key = "battle"
    locks = "cmd:all()"
    forms = (
        Form("", BattleStatusAction),
        Form("<aim> with <technique>", DeclareBattleActionAction, sub_verb="declare"),
        Form("<place> vs <boss> [pool=<pool>]", ChallengeChampionDuelAction, sub_verb="duel"),
        Form("<place>", JoinPlaceEncounterAction, sub_verb="join"),
        Form("", ListPlaceEncountersAction, sub_verb="encounters"),
        Form("", BeginBattleRoundAction, sub_verb="round"),
        Form("", ResolveBattleRoundAction, sub_verb="resolve"),
        Form("", ConcludeBattleAction, sub_verb="conclude"),
        Form("open <place>", OpenPlaceEncounterAction, sub_verb="encounter"),
        Form("<blueprint>", StageBattleMapAction, sub_verb="stage"),
        Form("<template> [at <place>]", SpawnBattleUnitsAction, sub_verb="spawn"),
        Form("<character>=<side> [,<place>]", EnlistBattleParticipantAction, sub_verb="enlist"),
        Form("", BrowseBattleCatalogAction, sub_verb="maps"),
        Form("<term>", BrowseBattleCatalogAction, sub_verb="maps"),
        Form("", BrowseBattleCatalogAction, sub_verb="units"),
        Form("<term>", BrowseBattleCatalogAction, sub_verb="units"),
    )


class CmdBattleCreate(ArxCommand):
    """Create a battle (GM).

    You can set up a battle map at the same time with 'map='. The new battle is tied to the
    scene in your room, so 'battle round', 'battle resolve' and 'battle conclude' work there
    right away.
    """

    key = "battle create"
    locks = "cmd:all()"
    action = CreateBattleAction()
    forms = (Form("<name> [risk=<risk_level>] [map=<map>]", CreateBattleAction),)

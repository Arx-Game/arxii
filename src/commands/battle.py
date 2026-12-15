"""Telnet battle namespace command (#1592, #2010, #5350).

One ``battle`` command reads a leading subverb against the battle lifecycle actions' inputs.
``battle create`` keeps its own command because the battle's name is free text that comes
before its ``map=`` and ``risk=`` options. The actions hold all the logic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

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
from commands.parsing import parse_kv_and_flags
from commands.syntax.forms import Form

if TYPE_CHECKING:
    from typing import Any

_CREATE_USAGE = "Usage: battle create <name> [risk=<level>] [map=<blueprint>]"


class CmdBattle(ArxCommand):
    """Manage your participation in a large-scale battle.

    Bare ``battle`` shows your current battle status. Supply a unit name for
    ``strike`` (matched within the active battle) or a character name for
    ``support``/``rescue``, plus the technique you know to cast with
    ``with <technique>``. ``rescue`` clears a Surrounded ally's peril instead
    of awarding victory points. ``strike side`` declares an army-wide SIDE-scope
    strike against the opposing side (command-hierarchy fan-out across every
    active enemy unit) instead of a single unit; requires an engaged SUPREME
    command_tier on your own side's covenant. ``strike place <name>`` is the
    same fan-out narrowed to one front (``BattlePlace``) - requires an engaged
    SUBORDINATE or SUPREME command_tier. ``rout`` targets an enemy unit
    (ACTIVE only) to push it toward breaking. ``rally`` targets a unit on
    *your own* side, including one that's already ROUTED, which is the whole
    point of rallying it. ``repel``/``hold`` are PLACE-scope only, aimed at a
    front (``BattlePlace``) rather than a single unit or an entire side.
    ``breach``/``fortify`` target a specific ``Fortification`` at a front by
    kind (``wall``/``gate``/``battlement``) - ``place <name> fortification
    <kind>`` - since a front may carry more than one structure and a
    Fortification has no name of its own.
    ``set_environment`` casts battlefield weather (#1715) - the technique
    itself carries the weather type, so no separate weather argument is
    needed; with no target it casts at BATTLE scope (whole-battle-wide,
    requires an engaged SUPREME command_tier), or ``place <name>`` narrows it
    to a PLACE-scope local exception at that front only.
    ``duel <front> vs <boss name>`` opens a lethal Champion duel bound to that
    front; requires an engaged Champion role for your side's covenant.
    ``declare move <place>`` repositions yourself to a different front;
    ``declare move <unit> to <place>`` is a commander's order (requires an
    engaged SUBORDINATE or SUPREME command_tier, same as ``repel``/``hold``);
    ``declare move withdraw`` leaves the battle entirely. ``declare
    reposition <place> <dx> <dy>`` moves a vehicle you command by the given
    delta, clamped to its SPEED capability (#1714).
    ``encounter open <front>`` (#2008, GM-gated) opens a general party
    encounter at that front for anyone stationed there to join; ``join
    <front>`` joins an open front encounter you're stationed at; ``encounters``
    lists every front with an open encounter, its status, and participant
    count.

    The staging subverbs (#2010) turn a JUNIOR-GM catalog pick into a live
    Battle: ``create`` makes a new Battle (optionally staging a named
    ``BattleMapBlueprint`` at creation time via ``map=``) and binds its Scene
    to your current room (#2010 Task 4), so ``battle round``/``resolve``/
    ``conclude`` (which resolve "the active battle in this room") can act on
    it right away; ``stage`` clones a named blueprint's fronts onto your
    current staged battle (``/replace`` tears down and re-stages an existing
    map, when safe to do so); ``spawn`` mints one or more
    ``BattleUnitTemplate`` copies onto a side, optionally at a named front;
    ``enlist`` adds a player character to a side (and optionally a front).
    ``maps``/``units`` browse the two catalogs by name (both search both
    catalogs, and a term matching only one shows only that section). ``create``/
    ``stage``/``spawn``/``enlist``/``maps``/``units`` act on **your own
    most-recently-created, unresolved battle**, the one ``create`` just made
    you the GM of, addressed by id, not by room.
    """

    key = "battle"
    locks = "cmd:all()"
    forms = (
        Form("", BattleStatusAction),
        Form("<aim> with <technique>", DeclareBattleActionAction, sub_verb="declare"),
        Form("<place> vs <boss>", ChallengeChampionDuelAction, sub_verb="duel"),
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


class CmdBattleCreate(ArxCommand):  # noqa: COMMAND_FORMS - the name is free text before key=value options
    """Create a battle (GM): ``battle create <name> [risk=<level>] [map=<blueprint>]``.

    Makes a new Battle, optionally staging a named blueprint at creation time with ``map=``,
    and binds its Scene to your current room so ``battle round``, ``resolve`` and
    ``conclude`` act on it right away.
    """

    key = "battle create"
    locks = "cmd:all()"
    action = CreateBattleAction()

    def func(self) -> None:
        tokens = (self.args or "").split()
        split_at = next(
            (i for i, token in enumerate(tokens) if "=" in token and not token.startswith("=")),
            len(tokens),
        )
        name = " ".join(tokens[:split_at]).strip()
        if not name:
            self.msg(_CREATE_USAGE)
            return
        options, _flags = parse_kv_and_flags(
            " ".join(tokens[split_at:]), multiword_keys=frozenset({"map"}), known_flags=frozenset()
        )
        kwargs: dict[str, Any] = {"name": name}
        if options.get("risk"):
            kwargs["risk_level"] = options["risk"]
        if options.get("map"):
            kwargs["map"] = options["map"]
        result = self.action.run(self.caller, **kwargs)
        if result.message:
            self.msg(result.message)

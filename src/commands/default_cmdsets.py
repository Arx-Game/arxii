"""
Command sets

All commands in the game must be grouped in a cmdset.  A given command
can be part of any number of cmdsets and cmdsets can be added/removed
and merged onto entities at runtime.

To create new commands to populate the cmdset, see
`commands/command.py`.

This module wraps the default command sets of Evennia; overloads them
to add/remove commands from the default lineup. You can create your
own cmdsets by inheriting from them or directly from `evennia.CmdSet`.

"""

from evennia import default_cmds

from commands.account.account_info import CmdAccount, CmdRoster
from commands.account.character_switching import CmdCharacters, CmdIC
from commands.account.prompt_reply import CmdPromptReply
from commands.account.reboot import CmdReboot
from commands.account.sheet import CmdSheet
from commands.account.staff_contact import CmdPetition
from commands.acts import CmdActs
from commands.agriculture import CmdHarvest
from commands.allegiance import CmdRetain, CmdSendAway, CmdSettle
from commands.alterations import CmdMageScar
from commands.assets import CmdIntroduce
from commands.battle import CmdBattle, CmdBattleCreate
from commands.boards import CmdBoard, CmdBoardPost
from commands.canon_review import CmdCanonReview
from commands.captivity import CmdDemandRansom
from commands.carry import CmdCarry, CmdSetDown  # #2852
from commands.ceremonies import CmdCeremony
from commands.channels import CmdChannel, CmdPub
from commands.combat import CmdClashCommit, CmdDeclareTechnique
from commands.combat_maneuvers import CmdCombat, CmdStrike
from commands.comfort import CmdComfort
from commands.companion import CmdCompanion
from commands.conditions import (
    CmdBreakFree,
    CmdBreathe,
    CmdNudge,
    CmdRally,
    CmdTreatCondition,
    CmdWounds,
)
from commands.consent import (
    CmdAccept,
    CmdDeceive,
    CmdDecline,
    CmdDrain,
    CmdEntrance,
    CmdFeed,
    CmdFlirt,
    CmdIntimidate,
    CmdPerform,
    CmdPersuade,
    CmdRestoreSense,
    CmdSeduce,
    CmdTaunt,
)
from commands.consent_preferences import CmdConsent
from commands.consider import CmdConsider
from commands.conversion import CmdConversion
from commands.covenant import CmdCovenant
from commands.crafting import CmdCraft
from commands.crafting_station import CmdLabStation
from commands.crown import CmdCrown  # #4061
from commands.currency import CmdDeposit, CmdSecure, CmdSteal
from commands.deeds import CmdDeed
from commands.defenses import CmdDefense
from commands.directions import CmdDirections  # #6062
from commands.domains import CmdDomain
from commands.door import (
    CmdAllowForcing,
    CmdBreak,
    CmdForbidForcing,
    CmdKnock,
    CmdLock,
    CmdPick,
    CmdUnlock,
    CmdVisit,
)
from commands.doorman import CmdDoorman  # #2989
from commands.dramatic_moments import CmdMoment
from commands.dreams import CmdSleep  # #2290
from commands.drift_correction import CmdAura  # #4733, #5123
from commands.duels import CmdDuel
from commands.durance import CmdDurance
from commands.encounter import CmdEncounter
from commands.endorse import CmdEndorse, CmdPoses
from commands.evennia_overrides.builder import (
    CmdDesc,
    CmdDig,
    CmdLink,
    CmdName,
    CmdOpen,
    CmdSetAttribute,
    CmdSetHome,
    CmdUnlink,
)
from commands.evennia_overrides.client_settings import CmdNick, CmdOption
from commands.evennia_overrides.communication import (
    CmdEmit,
    CmdMutter,
    CmdOOC,
    CmdPage,
    CmdPemit,
    CmdPose,
    CmdSay,
    CmdTabletalk,
    CmdWhisper,
)
from commands.evennia_overrides.help import CmdHelp, CmdSetHelp
from commands.evennia_overrides.items import (
    CmdPut,
    CmdRemove,
    CmdUndress,
    CmdUse,
    CmdWear,
    CmdWithdraw,
)
from commands.evennia_overrides.moderation import CmdBan, CmdBoot, CmdUnban
from commands.evennia_overrides.movement import CmdDrop, CmdGet, CmdGive, CmdHome
from commands.evennia_overrides.perception import CmdGlance, CmdInventory, CmdLook
from commands.evennia_overrides.system import CmdAccounts, CmdNoMatch
from commands.events import CmdEvent
from commands.expulsion import CmdExpel  # #2989
from commands.fashion import CmdFashionReview, CmdJudgePresentation
from commands.fatigue import CmdRest
from commands.fighting_style import CmdFightingStyle  # #6214
from commands.follow import CmdDitch, CmdFollow, CmdUnfollow  # #6004
from commands.form import CmdForm
from commands.functionary import CmdFunctionary
from commands.gemit import CmdGemit
from commands.gift_learning import CmdLearn
from commands.gift_substance import CmdConjure
from commands.gm_ops import CmdGMDashboard, CmdGMIdle
from commands.gm_props import CmdStage
from commands.gm_tables import CmdGMTable
from commands.gmtrust import CmdGMTrust
from commands.goals import CmdGoal  # #1350 — goal authoring namespace.
from commands.grant_distinction import CmdGrantDistinction
from commands.grant_item import CmdGrantItem
from commands.guard import CmdGuard  # #2178
from commands.hazard import CmdEndure, CmdRetreat  # #2846 gap close
from commands.hire import CmdHire
from commands.imbue import CmdImbue
from commands.investigation import CmdSearch  # #1866
from commands.journals import CmdJournal
from commands.keepsakes import CmdKeepsake
from commands.kindled_resonances import CmdKindledResonances  # #5124
from commands.language import CmdSpeak, CmdTrainLanguage  # #2993
from commands.locations import CmdRoom
from commands.manifest import CmdManifest
from commands.market import CmdMarket
from commands.missions import CmdMission
from commands.missives import CmdMissive  # #3289
from commands.mood import CmdFeel  # #2994
from commands.motif import CmdMotif
from commands.network import CmdNetwork  # #2820
from commands.organizations import CmdAppeal, CmdOrg
from commands.outfit import CmdOutfit  # #1866
from commands.pacts import CmdPact
from commands.persona import CmdPersona
from commands.places import CmdPlaces  # #1866
from commands.portals import CmdPortalAnchor  # #2222
from commands.positions import CmdPosition  # #2005
from commands.presence import CmdAfk, CmdHide, CmdUnhide
from commands.primum import CmdExtract
from commands.progression import CmdProgressionUnlock, CmdTraining
from commands.progression_rewards import CmdKudos, CmdNominate, CmdRandomScene
from commands.projects import CmdProject
from commands.quirks import CmdLike, CmdQuirk, CmdStruggle  # #5381: likes and struggles.
from commands.react import CmdReact
from commands.reflection import CmdReflect  # #5124
from commands.relationships import CmdRelationship
from commands.repair import CmdRepair  # #5350
from commands.resonance import CmdResonance
from commands.retire import CmdRetire  # #2287
from commands.ritual import CmdRitual
from commands.sanctum import CmdSanctum
from commands.scene import CmdScene
from commands.scene_checks import CmdCallCheck, CmdCheck  # #3295
from commands.seance import CmdSeance
from commands.select import CmdSelect
from commands.servant import CmdServant  # #2989
from commands.set_off import CmdSetOff  # #4154
from commands.setsituation import CmdSetSituation
from commands.setstage import CmdSetStage
from commands.ships import CmdShip
from commands.showcase import CmdCover, CmdReveal, CmdShowcase  # #2907/#2965/#2985
from commands.social.accusations import CmdAccuse, CmdFrame
from commands.social.blocking import (
    CmdBlock,
    CmdBlockList,
    CmdMute,
    CmdShareBlock,
    CmdUnblock,
    CmdUnmute,
)
from commands.social.entrance_flourish import CmdEnter, CmdFlourish
from commands.social.evidence import CmdEvidence
from commands.social.friends import CmdFriend, CmdFriends, CmdUnfriend
from commands.social.gossip import CmdGossip
from commands.social.grievance import CmdGrievance
from commands.social.soul_tether import CmdSineater, CmdTether
from commands.social.tidings import CmdTidings
from commands.speaker_queue import CmdLine  # #2356
from commands.species_gm import CmdMakeShade  # #2862 gap close
from commands.sphinx import CmdSphinx  # #2640
from commands.standoff import CmdStandoff
from commands.stealth import CmdSneak, CmdUnsneak
from commands.story import CmdStory
from commands.story_rooms import (  # #2450
    CmdCloseSceneRoom,
    CmdJoinRoom,
    CmdLeaveRoom,
    CmdSceneRoom,
)
from commands.study import CmdStudy  # #5423
from commands.tavern_games import CmdGame  # #3292
from commands.technique import CmdTechnique
from commands.threads import CmdThreads
from commands.training import CmdTrain  # #2739
from commands.traps import CmdDisarm  # #3011
from commands.turf import CmdTurf  # #2862 gap close
from commands.vault import CmdVault
from commands.voyages import CmdVoyage  # #1855
from commands.wake import CmdWake  # #2287
from commands.weather import CmdTime
from commands.weave import CmdWeaveThread
from commands.wedding import CmdWedding
from commands.where import CmdWhere
from commands.who import CmdWho
from commands.windows import CmdCloseWindow, CmdOpenWindow
from commands.worship import CmdInvoke, CmdPledge, CmdPray, CmdSacrifice, CmdVision


class CharacterCmdSet(default_cmds.CharacterCmdSet):
    """
    The `CharacterCmdSet` contains general in-game commands like `look`,
    `get`, etc available on in-game Character objects. It is merged with
    the `AccountCmdSet` when an Account puppets a Character.
    """

    key = "DefaultCharacter"

    def at_cmdset_creation(self) -> None:
        """
        Populates the cmdset
        """
        super().at_cmdset_creation()
        # Replace Evennia's basic interaction commands with flow-based versions.
        for cmdname in (
            "look",
            "get",
            "drop",
            "give",
            "home",
            "inventory",
            "say",
            "whisper",
            "pose",
            "emote",
            "dig",
            "open",
            "link",
            "unlink",
            # #4329: Evennia's desc and setdesc write the desc Attribute, which
            # nothing renders. `remove` matches the key exactly, and Evennia keys
            # desc as "@desc"; our CmdDesc replaces it below. setdesc (any player,
            # their own character) goes: a character's description is its sheet's.
            "@desc",
            "setdesc",
            # #4338: @name, @sethome and @set wrote only Evennia's stores (the key,
            # `home`, Attributes) while look, where and the sheet read ours; the
            # overrides below go through the owning services. @spawn and @copy
            # made objects without the display data and room profile Arx reads,
            # and nobody uses them, so they go.
            "@name",
            "@sethome",
            "@set",
            "@spawn",
            "@copy",
            # #3657 tranche 12: Evennia's @accounts carries an @account alias, and
            # a merge treats any shared key or alias as the same command, so it
            # swallowed the player's `account` (account cmdset, lower priority).
            # CmdAccounts below is the same listing without the alias.
            "@accounts",
            # #5699: the account's `nick` serves a character too; this copy outranked it.
            "nick",
        ):
            self.remove(cmdname)

        # Each command is a thin telnet shell; register them by iterating a
        # tuple so this method stays well under ruff's statement ceiling
        # (PLR0915) as the command roster grows.
        command_classes = (
            CmdLook,
            CmdGlance,
            # #3856 — Evennia's CMD_NOMATCH system command, so an unmatched
            # command name reaches the web client typed ``error`` (a red note)
            # instead of an untyped line it cannot place. Same wording as
            # Evennia's own fallback, suggestions included.
            CmdNoMatch,
            CmdAccounts,
            # #5679: Evennia's, taught to reach the web client.
            CmdBan,
            CmdUnban,
            CmdBoot,
            # #5346: Evennia's sethelp, staff-only and able to add an entry only.
            CmdSetHelp,
            CmdHelp,
            CmdGet,
            CmdDrop,
            CmdGive,
            CmdWear,
            CmdRemove,
            CmdUndress,
            CmdPut,
            CmdWithdraw,
            CmdUse,
            # #1909 — physical-currency interplay: deposit/steal/secure containers.
            CmdDeposit,
            CmdSteal,
            CmdSecure,
            CmdHome,
            CmdInventory,
            CmdSay,
            # #4337 — OOC speech to the room; replaces Evennia's unpuppeting `ooc`.
            CmdOOC,
            CmdWhisper,
            CmdPose,
            CmdEmit,
            CmdPemit,
            CmdMutter,
            CmdTabletalk,
            CmdLock,
            CmdUnlock,
            CmdPick,
            CmdBreak,
            CmdAllowForcing,
            CmdForbidForcing,
            CmdKnock,
            CmdVisit,
            CmdRepair,
            CmdOpenWindow,
            CmdCloseWindow,
            CmdRitual,
            # #1700 — Durance status/intent/convene telnet namespace.
            CmdDurance,
            # #1349 — telnet face of the mission play services (resolve/abandon/group pick+vote).
            CmdMission,
            # #1497 — sanctum lifecycle telnet namespace (install/homecoming/purging/
            # weave/dissolve/absorb/sever).
            CmdSanctum,
            # #1918 — companion lifecycle telnet namespace (bind/fight/deploy/release).
            CmdCompanion,
            # #4341 - the technique picker: what a manifesting technique brings.
            CmdManifest,
            # #2030 — motif style-binding namespace (bindstyle/unbindstyle/list).
            CmdMotif,
            # #2739 — technique training sessions (bare = list meters).
            CmdTrain,
            # #2993 — sticky spoken-language switch + weekly language training.
            CmdSpeak,
            CmdTrainLanguage,
            # #2994 — sticky declared internal mood (silent; feel <state> / feel to clear).
            CmdFeel,
            # #2183 — dramatic-moment suggestion inbox (suggestions/confirm/dismiss).
            CmdMoment,
            CmdWeaveThread,
            CmdImbue,
            # #1490 — telnet face of ResolveAlterationAction; list/resolve Mage Scars.
            CmdMageScar,
            CmdEnter,
            CmdFlourish,
            # #4733, #5124 - the aura, its waiting reflections and the rite of settling.
            CmdAura,
            CmdThreads,
            CmdActs,
            CmdEndorse,
            CmdPoses,
            CmdReact,
            CmdJudgePresentation,
            CmdFashionReview,
            CmdIntimidate,
            CmdTaunt,
            CmdAccept,
            CmdDecline,
            CmdPersuade,
            CmdDeceive,
            CmdFlirt,
            CmdDrain,
            CmdFeed,
            CmdSeduce,
            CmdPerform,
            CmdEntrance,
            CmdRestoreSense,
            CmdSettle,
            CmdSendAway,
            CmdRetain,
            CmdTreatCondition,
            CmdWounds,
            # #2706 — break-free from behavior-altering conditions.
            CmdBreakFree,
            CmdBreathe,
            CmdNudge,
            CmdRally,
            # #1487 - telnet consent preference management namespace.
            CmdConsent,
            CmdDig,
            CmdOpen,
            CmdLink,
            CmdUnlink,
            CmdDesc,
            CmdName,
            CmdSetHome,
            CmdSetAttribute,
            # #1278 — block/mute social controls (the telnet face of the persona menu).
            CmdBlock,
            CmdUnblock,
            CmdShareBlock,
            CmdMute,
            CmdUnmute,
            CmdBlockList,
            # Soul Tether lifecycle commands (#1343)
            CmdTether,
            CmdSineater,
            # #1429 — the telnet face of the secret-victim grievance prompt.
            CmdGrievance,
            # #1825 — manufacture a false scandal against a consenting target,
            # or doctor real evidence into a frame job at a Workshop of Iniquity.
            CmdAccuse,
            CmdFrame,
            CmdEvidence,
            # #1450 — the pull/browse face of the public-reaction tidings feed.
            CmdTidings,
            # #1572 — work the rumor mill at a social hub (plant/seek/suppress gossip).
            CmdGossip,
            # #1727 — the OOC friends list (add/remove/list) + watch-list.
            CmdFriend,
            CmdUnfriend,
            CmdFriends,
            # #1463 — public presence/navigation: who's about, in coloured area paths.
            CmdWhere,
            # #1463 — self-presence toggles: transient away + persistent quiet/hidden mode.
            CmdAfk,
            CmdHide,
            CmdUnhide,
            # #3288 — mundane stealth stance: IC concealment, OOC presence disclosed.
            CmdSneak,
            CmdUnsneak,
            # #1491 — telnet face of RestAction; spend AP to become Well-Rested.
            CmdRest,
            CmdSelect,
            # #2287 — telnet face of WakeAction; attempt to wake from unconsciousness.
            CmdWake,
            # #2852 — telnet faces of CarryBodyAction/SetDownBodyAction.
            CmdCarry,
            CmdSetDown,
            # #2846 gap close — telnet answers to the hazard prompt.
            CmdEndure,
            CmdRetreat,
            # #2862 gap close — telnet face of the turf war.
            CmdTurf,
            CmdCrown,
            # #2862 gap close — GM tool that makes Shades reachable at all.
            CmdMakeShade,
            # #2290 — telnet face of SleepAction; voluntarily sleep to enter the dream realm.
            CmdSleep,
            # #2287 — telnet face of RetireCharacterAction; lay a dead character to rest.
            CmdRetire,
            # #2237 — telnet face of CollectFoodAction; harvest a field's food.
            CmdHarvest,
            # #1866 — telnet face of SearchAction; search for clues in a room.
            CmdSearch,
            # #3011 — telnet face of DisarmTrapAction; disarm a visible trap.
            CmdDisarm,
            # #5423 — study a person or a thing; `identify` and `sense` are its aliases.
            CmdStudy,
            # #1450 — the staff push face: hand-authored gemits scoped by reach.
            CmdGemit,
            # #2003 — staff canon-review queue (perm(Admin)).
            CmdCanonReview,
            # #2004 — GM dashboard + idle-tables listing.
            CmdGMDashboard,
            CmdGMIdle,
            # #3295 — scene check invocation: player self-checks + GM calls.
            CmdCheck,
            CmdCallCheck,
            # #1505 — basic telnet parity for GM-table admin (web is the primary surface).
            CmdGMTable,
            # #1496 — staff/GM technique authoring workbench (perm(Builder)).
            CmdTechnique,
            # Unified scene-adaptive cast (#1351)
            CmdDeclareTechnique,
            # Clash contribution (#1451)
            CmdClashCommit,
            # Shared combat verbs: combat <subverb> (#1453, #1452)
            CmdCombat,
            CmdStrike,
            # Standoff before a fight: standoff <subverb> (#4145)
            CmdStandoff,
            # PC-vs-PC duel lifecycle: duel <subverb> (#1492)
            CmdDuel,
            # Scene lifecycle telnet command (#1445)
            CmdScene,
            # Deed spread / deed story telnet namespace (#1503)
            CmdDeed,
            # #1493 — NPC-service hire/commission interaction loop.
            CmdHire,
            # #1766 — list/place/remove room Functionaries (place/remove staff-only).
            CmdFunctionary,
            # #1494/#1495 — GM encounter and story lifecycle telnet namespaces.
            CmdEncounter,
            CmdStory,
            # #2000 — GM trust-ladder: view/promote a GM's level (staff-gated).
            CmdGMTrust,
            # #1574 — project status + money donation (project/donate, +project).
            CmdProject,
            # #1500 — staff: demand a crowdfundable ransom for a held captive.
            CmdDemandRansom,
            # #707 — staff: ad-hoc narrative item grant (no shop/merchant system exists).
            CmdGrantItem,
            # #2037 — GM: award/rank-up a catalog Distinction (post-CG acquisition).
            CmdGrantDistinction,
            # #2628 — player/GM sheet-update request namespace.
            # #1470 — owner-gated room editor (name/description/public-private).
            CmdRoom,
            # #2178 — NPC guard assignment (assign/unassign/list).
            CmdGuard,
            # #2989 — servant assignment + pampering ambience (meal/bath).
            CmdServant,
            # #2989 — doorman assignment (arrival announcement).
            CmdDoorman,
            # #2989 — unresistable expulsion (show out + bar re-entry).
            CmdExpel,
            # #2820 — org tasking + spy networks (board/issue/assign/accept/
            # post/collect/sweep/clear/suppress/flip/plant).
            CmdNetwork,
            # #1498 — staff set-the-stage: apply a position blueprint to the room.
            CmdSetStage,
            # #2450 — GM story rooms: spin up/close a temp scene room; join/leave a
            # granted story or scene room.
            CmdSceneRoom,
            CmdCloseSceneRoom,
            CmdJoinRoom,
            CmdLeaveRoom,
            # #1895 — staff set-situation: instantiate a SituationTemplate into the room.
            CmdSetSituation,
            # #1514 — in-room comfort/weather readout (the mechanical surface).
            CmdComfort,
            # #2716 — narrative /consider threat readout.
            CmdConsider,
            # #1522 — IC time + local weather readout (`time`/`weather`).
            CmdTime,
            # #1111 — form shift/revert telnet namespace for alternate selves.
            CmdForm,
            # #1347 — list faces and switch the active persona.
            CmdPersona,
            # #2295 — voluntary asset introduction (co-ownership).
            CmdIntroduce,
            # Training allocation and unlock purchase telnet surfaces.
            CmdTraining,
            CmdProgressionUnlock,
            # #2116 — gift/technique/thread-weaving acquisition namespace.
            CmdLearn,
            # #1350 — journal authoring namespace: write/respond/edit subverbs + list hub.
            CmdJournal,
            # #1350 — goal authoring namespace.
            CmdGoal,
            # #5381: likes and struggles (``quirk``, ``like``, ``struggle``).
            CmdQuirk,
            CmdLike,
            CmdStruggle,
            # #1485 — relationship-building namespace: impression/develop/capstone/
            # redistribute write verbs + list/show read surfaces.
            CmdRelationship,
            # #1499 — event lifecycle + invitee RSVP namespace: create/schedule/start/
            # complete/cancel/invite/rsvp verbs + list/show read surfaces.
            CmdEvent,
            # #2289 — ceremony rites: funeral/blessing/sermon open, offering,
            # speech, finish/abandon + the show read surface.
            CmdCeremony,
            # #3779 — freeform prayer, and the staff-only vision that may answer one.
            CmdPray,
            CmdVision,
            # #4333 — which beings a character can call on before a check, and how hard.
            CmdInvoke,
            # #4333 slice 2 — pledges to a being, and sacrifices at its shrine or temple.
            CmdPledge,
            CmdSacrifice,
            CmdKeepsake,
            # #3289 — IC missives.
            CmdMissive,
            # #1511 — organization membership lifecycle.
            CmdOrg,
            # #3293 — appeals to organizations.
            CmdAppeal,
            # #1348 — progression-reward telnet commands: kudos/nominate/rscene.
            CmdKudos,
            CmdNominate,
            CmdRandomScene,
            # #1346 — covenant membership lifecycle telnet namespace.
            CmdCovenant,
            # #3286 — player-postable bulletin boards.
            CmdBoard,
            CmdBoardPost,
            # #2239 — in-play domain management + office delegation.
            CmdDomain,
            # #2999 — org pacts + betrothal telnet namespace.
            CmdPact,
            # #1592 — battle system: GM lifecycle + player declare namespace.
            CmdBattle,
            CmdBattleCreate,
            # #1866 — facet/style attach/detach telnet namespace.
            CmdCraft,
            # #1866 — outfit CRUD + wear/undress/present telnet namespace.
            CmdOutfit,
            # #2907 — the persistent fashion-showcase toggle.
            CmdShowcase,
            # #2965 — dramatic reveal of a concealed worn piece or marking.
            CmdReveal,
            # #2985 — the inverse: tuck a revealed piece/marking back away.
            CmdCover,
            # #1866 — places join/leave telnet namespace.
            CmdPlaces,
            # #2356 — speaker queue (getinline) telnet namespace.
            CmdLine,
            # #2005 — tactical position graph: list/take/move telnet namespace.
            CmdPosition,
            # #6062 - the way to a public room or somebody in one.
            CmdDirections,
            # #6004 - go along with someone from room to room.
            CmdFollow,
            CmdUnfollow,
            CmdDitch,
            CmdVoyage,
            # #2222 — portal anchor install/dissolve namespace.
            CmdPortalAnchor,
            # #1234 — Lab crafting station install/upgrade/repair namespace.
            CmdLabStation,
            # #2177 — exit/room defense (bars/ward/alarm) install/upgrade/fund namespace.
            CmdDefense,
            # #2503 — GM improv stage-prop namespace (create a prop / tag a property).
            CmdStage,
            # #5018 - conjure a gift's substance with no technique.
            CmdConjure,
            # #4154 - set off a volatile object (a pool of oil) as the round's action.
            CmdSetOff,
            # #5125 - extract Primum from a lair or a slain creature (not field-food harvest).
            CmdExtract,
            CmdMarket,
            # #3292 - tavern games: coin-stakes dice gambling open/join/roll/leave.
            CmdGame,
            # #1832 — ship commission/upgrade/repair/status namespace.
            CmdShip,
            # #2179 — vault access-list management namespace.
            CmdVault,
            # #2032 — spendable resonance balances + grant history (bare/history subverbs).
            CmdResonance,
            # #5124 - which resonances are kindled, how strongly, and why.
            CmdKindledResonances,
            # #5124 - what you can reflect on, for pose/reflect and journal/reflect.
            CmdReflect,
            # #2640 — the Sphinx of Black Quartz's vow-suitability verdict.
            CmdSphinx,
            # #6214 - choose a fighting style.
            CmdFightingStyle,
        )
        # One batched add, not one add() per command: Evennia's CmdSet.add()
        # runs commands.count() (an __eq__ set-intersection against every
        # command already in the set) and then rebuilds list(set(commands))
        # on EVERY call, so adding ~230 commands one at a time cost ~470ms per
        # cmdset instantiation - paid on every object creation (at_first_save)
        # and every cmdset rebuild. Passing the list does the dedup pass once
        # (~10ms). Same replace-on-duplicate semantics: later entries win.
        self.add([command_cls() for command_cls in command_classes])


class AccountCmdSet(default_cmds.AccountCmdSet):
    """
    This is the cmdset available to the Account at all times. It is
    combined with the `CharacterCmdSet` when the Account puppets a
    Character. It holds game-account-specific commands, channel
    commands, etc.
    """

    key = "DefaultAccount"

    def at_cmdset_creation(self) -> None:
        """
        Populates the cmdset
        """
        super().at_cmdset_creation()
        # charcreate/chardelete (#3996): Evennia's stock character mint bypasses
        # sheets, rosters and the slot ledger. Characters are made on the web.
        # ooc (#4337): Evennia's unpuppets into its stock account screen, and nobody
        # steps out of character on purpose any more (login always puppets,
        # ADR-0294). `ooc` is now OOC speech to the room, CharacterCmdSet's CmdOOC.
        # A session can still be left with no character (a retirement, a refused
        # puppet), and there Evennia's account `look` still draws its stock screen.
        # @channel (#3299): Evennia's stock channel command (aliases @chan, @channels)
        # speaks on ChannelDB rows; player channels are world.channels models now.
        # Removing by key drops its aliases with it. The bridge commands (irc2chan,
        # ircstatus, rss2chan, grapevine2chan, discord2chan, alias discord) relay those
        # same ChannelDB rows to outside services, so they go too.
        for cmdname in (
            "ic",
            "characters",
            "account",
            "page",
            "charcreate",
            "chardelete",
            "ooc",
            "@channel",
            "irc2chan",
            "ircstatus",
            "rss2chan",
            "grapevine2chan",
            "discord2chan",
            # #5699: Evennia's who (alias doing) lists accounts. CmdWho below lists
            # characters, for a player with one in play and for a player with none.
            "who",
            # #5699: the overrides below hold a nick and a screen size to a limit.
            "nick",
            "option",
        ):
            self.remove(cmdname)

        self.add(CmdIC())
        self.add(CmdCharacters())
        # #2393 — seance manifestation-offer inbox: offers/accept/decline,
        # account-scoped (reaches a retired honoree with no active puppet).
        self.add(CmdSeance())
        # #2361 — public-conversion offer inbox: offers/accept/decline,
        # account-scoped (mirrors CmdSeance; only the PC-officiated route
        # mints an offer, the self-officiated solo route needs none).
        self.add(CmdConversion())
        # #2358 — wedding consent-offer inbox: offers/accept/decline,
        # account-scoped (mirrors CmdSeance exactly).
        self.add(CmdWedding())
        self.add(CmdAccount())
        self.add(CmdSheet())
        self.add(CmdPage())
        # #1463 — online roster: who's online, by active persona, coarse idle.
        self.add(CmdWho())
        self.add(CmdNick())
        self.add(CmdHelp())
        self.add(CmdOption())
        self.add(CmdPromptReply())
        # #2122 — own-status-only roster check (browsing stays web-first).
        self.add(CmdRoster())
        # #2288 — staff-contact pointer (filing stays web-first).
        self.add(CmdPetition())
        # #4001 — staff full reboot of both daemons; distinct from Evennia's
        # @shutdown (stays down) and @reload/@restart (Server only).
        self.add(CmdReboot())
        # #3299 - player channels (world.channels), replacing Evennia's @channel. Keys
        # channel/chan/channels only: no @channel alias (stale nicks pointed at it).
        self.add(CmdChannel())
        self.add(CmdPub())


class UnloggedinCmdSet(default_cmds.UnloggedinCmdSet):
    """
    Command set available to the Session before being logged in.  This
    holds commands like creating a new account, logging in, etc.
    """

    key = "DefaultUnloggedin"

    def at_cmdset_creation(self) -> None:
        """
        Populates the cmdset
        """
        super().at_cmdset_creation()
        #
        # any commands you add below will overload the default ones.
        #


class SessionCmdSet(default_cmds.SessionCmdSet):
    """
    This cmdset is made available on Session level once logged in. It
    is empty by default.
    """

    key = "DefaultSession"

    def at_cmdset_creation(self) -> None:
        """
        This is the only method defined in a cmdset, called during
        its creation. It should populate the set with command instances.

        As and example we just add the empty base `Command` object.
        It prints some info.
        """
        super().at_cmdset_creation()
        #
        # any commands you add below will overload the default ones.
        #

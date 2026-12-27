"""Combat maneuver telnet command: the ``combat <subverb>`` namespace (#1453, #1452, #5350).

A single command routes the non-cast/non-clash combat verbs (flee, cover, interpose, succor,
join, leave, ready, combo, revert, yield) through the shared ``dispatch_player_action`` seam,
the same path the web uses. The verbs live under the ``combat`` namespace rather than as bare
top-level keys because broad one-word keys (``join``/``leave``/``ready``/``cover``/``revert``)
collide with room exits, channels, and aliases. Each verb is a form of the command (its
``sub_verb``); the shared parser reads the line, so every name is found and refused the way the
rest of the game's are.
"""

from __future__ import annotations

from actions.definitions.combat_maneuvers import (
    AwaitOpeningAction,
    ChargeAction,
    CoverAction,
    DemoralizeAction,
    DigDeepAction,
    DisengageAction,
    DodgePlanAction,
    EngageAction,
    FleeAction,
    InterposeAction,
    JoinEncounterAction,
    JoustAction,
    LeaveEncounterAction,
    MarkAction,
    ParleyAction,
    ReadyAction,
    RevertComboAction,
    StrikeAction,
    StrikeThingAction,
    SuccorAction,
    UpgradeComboAction,
    UseItemManeuverAction,
)
from actions.definitions.combat_status import CombatCombosAction, CombatStatusAction
from actions.definitions.conditions import RallyAction
from actions.definitions.dodge_settings import DodgeSettingsAction
from actions.definitions.duels import YieldAction
from actions.definitions.round_pull import PullForTheRoundAction
from actions.definitions.social import TauntAction
from commands.combat import _CombatCommandMixin
from commands.command import DispatchCommand
from commands.syntax.forms import Form

# subverbs that declare the round's focused action (#4802), so a compulsion may warn.
_DECLARING_SUBVERBS = frozenset(
    {
        "flee",
        "cover",
        "interpose",
        "succor",
        "use",
        "rally",
        "demoralize",
        "taunt",
        "parley",
        "charge",
        "await",
        "joust",
    }
)
_STRIKE_SUBVERB = "strike"

_STRIKE_PATTERN = "<opponent> [with <weapon>] [using <technique>]"
_STRIKE_THING_PATTERN = "<thing> [with <weapon>]"


class CmdCombat(_CombatCommandMixin, DispatchCommand):
    """Guard an ally, strike, dodge or take another combat action. To cast a technique, use 'cast'.

    'combat' by itself shows your combat status and what you have declared this round.

    'interpose' guards an ally, or any ally if you name none. You can add a protective technique
    you know. If the technique redirects damage, say where it goes with 'into': an enemy's name,
    an object's name or 'away', which is the default. The '/soulfray' switch keeps the guard up
    after your anima runs out, at the cost of Soulfray. On 'await' and 'strike ... using', the
    same switch accepts the Soulfray risk of the cast.

    'rally' inspires an ally and improves their next action. Name one of their resonances after
    '=' to kindle it for the fight. 'digdeep' raises your intensity once a round if your resolve
    holds. It costs fatigue unless an ally's rally made it free. If you name a kindled
    resonance, the surge is larger. 'taunt' mocks or provokes someone. In a fight it draws a
    foe's attention to you or rattles another fighter's nerve.

    'dodge' sets where you land if you dodge this round. 'dodge here' stays in place, and 'dodge
    off' turns off magic in your defense. 'dodgewith' picks the technique you dodge with in this
    fight, where 'default' means your saved one. 'dodgedefault' saves one for every fight.
    'autopull' pulls threads for your defense when you are attacked. When it asks about
    Soulfray, answer 'accept dodgesoulfray' or 'decline dodgesoulfray'.

    'pull' pulls threads for the round without another action. They may have different
    resonances, and you can name the one that pays after a colon. They boost everything they
    relate to until your next turn.

    'strike' attacks with a weapon you have equipped, or with your bare hands if you name none.
    The '/thrown' switch throws a weapon that can be thrown, and 'using' casts a weapon
    technique with the blow. 'await' waits, then strikes the first enemy that comes within reach
    or attacks you. 'joust' is a mounted attack with a lance, in duels only. 'engage' locks an
    opponent into a foil duel with you, and 'disengage' breaks it off.

    'join' joins the fight in your room. 'leave' leaves an open fight between rounds. 'ready'
    marks your declared action as ready, or takes the mark off. 'combos' lists the combos
    forming this round and which parts are filled. 'combo' adds your declared action to one, and
    'revert' undoes that. 'yield' concedes a duel. If the other player is away, it ends the duel
    with no winner.
    """

    key = "combat"
    locks = "cmd:all()"
    forms = (
        Form("", CombatStatusAction),
        Form("", CombatCombosAction, sub_verb="combos"),
        Form("", FleeAction, sub_verb="flee"),
        Form("<ally>", CoverAction, sub_verb="cover"),
        Form(
            "<ally> [with <technique>] [into <destination>]",
            InterposeAction,
            sub_verb="interpose",
        ),
        Form("[with <technique>] [into <destination>]", InterposeAction, sub_verb="interpose"),
        Form("<ally>", SuccorAction, sub_verb="succor"),
        Form("<item> [on <who>]", UseItemManeuverAction, sub_verb="use"),
        Form("<ally>[=<resonance>]", RallyAction, sub_verb="rally"),
        Form("", DigDeepAction, sub_verb="digdeep"),
        Form("<resonance>", DigDeepAction, sub_verb="digdeep"),
        Form("<opponent>", DemoralizeAction, sub_verb="demoralize"),
        Form("<who>", TauntAction, sub_verb="taunt"),
        Form("<opponent>", ParleyAction, sub_verb="parley"),
        Form("<opponent>", MarkAction, sub_verb="mark"),
        Form("", DodgePlanAction, sub_verb="dodge"),
        Form("<place>", DodgePlanAction, sub_verb="dodge"),
        Form("<technique>", DodgeSettingsAction, sub_verb="dodgewith"),
        Form("<default_technique>", DodgeSettingsAction, sub_verb="dodgedefault"),
        # ``off`` first: a tier that is neither is refused by the tier form, which comes last.
        Form("<autopull>", DodgeSettingsAction, sub_verb="autopull"),
        Form("<tier>", DodgeSettingsAction, sub_verb="autopull"),
        Form("<tier>=<pull>", PullForTheRoundAction, sub_verb="pull"),
        Form("<opponent> with <technique>", ChargeAction, sub_verb="charge"),
        Form(_STRIKE_PATTERN, StrikeAction, sub_verb=_STRIKE_SUBVERB),
        Form(_STRIKE_THING_PATTERN, StrikeThingAction, sub_verb=_STRIKE_SUBVERB),
        Form("with <technique>", JoustAction, sub_verb="joust"),
        Form("<technique>", JoustAction, sub_verb="joust"),
        Form("<technique>", AwaitOpeningAction, sub_verb="await"),
        Form("<opponent>", EngageAction, sub_verb="engage"),
        Form("", DisengageAction, sub_verb="disengage"),
        Form("", JoinEncounterAction, sub_verb="join"),
        Form("", LeaveEncounterAction, sub_verb="leave"),
        Form("", ReadyAction, sub_verb="ready"),
        Form("<combo>", UpgradeComboAction, sub_verb="combo"),
        Form("", RevertComboAction, sub_verb="revert"),
        Form("", YieldAction, sub_verb="yield"),
    )

    def _declares_a_round_action(self) -> bool:
        """Only the subverbs that declare a round action can go against a compulsion."""
        words = (self.args or "").split(maxsplit=1)
        return bool(words) and words[0].lower() in _DECLARING_SUBVERBS


class CmdStrike(CmdCombat):
    """Strike an opponent without using a technique.

    This is the same as 'combat strike'. You roll to hit with the skill for your weapon's kind,
    then roll damage if the blow lands. It is your action for the round.

    To attack with your bare hands, name no weapon. To use one of your equipped weapons, add
    'with <weapon>'. 'strike/thrown' throws a weapon made for throwing. 'using <technique>'
    casts a weapon technique with the blow, and you pay its anima cost whether you hit or miss.
    """

    key = "strike"
    locks = "cmd:all()"
    forms = (
        Form(_STRIKE_PATTERN, StrikeAction),
        Form(_STRIKE_THING_PATTERN, StrikeThingAction),
    )

    def _declares_a_round_action(self) -> bool:
        """A strike is the round's one action."""
        return False

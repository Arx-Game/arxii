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
    """Guard an ally, strike, dodge, or take another combat action. A cast has its own command.

    ``combat`` on its own shows your combat status and what you have declared this round.

    ``interpose`` guards an ally, or any ally when none is named, optionally carrying a known
    protective technique; a REDIRECT technique's saved damage destination (an enemy's name, an
    object's name, or ``away``, the default) is declared with ``into``. The ``/soulfray``
    switch keeps the guard up past zero anima at the cost of Soulfray, and on ``await`` and
    ``strike ... using`` it accepts the Soulfray risk of the cast.

    ``rally`` inspires an ally, bolstering their next action; naming one of their resonances
    after ``=`` kindles it for the fight. ``digdeep`` raises your intensity once a round if your
    resolve holds. It costs fatigue unless an ally's rally made it free, and a kindled resonance
    you name makes the surge larger. ``taunt`` mocks or provokes someone: in a fight it draws a
    foe's attention to you or rattles another fighter's nerve.

    ``dodge`` sets where you land if you dodge this round (``here`` dodges in place, ``off``
    turns magic off in defense). ``dodgewith`` picks the technique that answers your dodges
    this fight (``default`` is your saved one), ``dodgedefault`` saves one for every fight, and
    ``autopull`` pulls threads for defense when attacked (answer the Soulfray check-in:
    accept/decline dodgesoulfray). ``pull`` pulls threads (of any resonances; name the payer
    after a colon) for the round on their own; they boost every use they relate to until your
    next turn.

    ``strike`` attacks with an equipped weapon, or bare hands when no weapon is named; the
    ``/thrown`` switch throws a throwable weapon, and ``using`` casts a weapon technique into
    the blow. ``await`` waits for an opening: strike first at the first enemy to come within
    reach or attack you. ``joust`` is a mounted, lance-armed opposed pass (duels only).
    ``engage`` challenges an opponent to a foil duel (an engagement lock) and ``disengage``
    breaks it. ``join`` joins the fight in your room, ``leave`` leaves an open encounter
    between rounds, ``ready`` toggles your declared action as ready, ``combos`` lists the
    combos taking shape this round slot by slot, ``combo`` chains your declared action into
    one, ``revert`` undoes a combo upgrade, and ``yield`` concedes a duel, or ends it with no
    winner while the other player is away.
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
    """Strike an opponent with no technique (#4858).

    The same action as ``combat strike``: a hit roll on the strike skill for the weapon's
    kind, then a damage roll if it lands. It is your action for the round. Name no weapon to
    attack with your bare hands, ``with <weapon>`` for one of your equipped weapons, and the
    ``/thrown`` switch throws a weapon made for throwing. ``using <technique>`` casts a weapon
    technique into the blow; it costs its anima on this attack, hit or miss.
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

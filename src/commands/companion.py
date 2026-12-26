"""Companion telnet command — the ``companion <subverb>`` namespace (#1918, #5350).

Reads the companion lifecycle verbs against the actions' inputs and sends them through
``dispatch_player_action``, the same REGISTRY seam the web uses. No game logic lives here.

The verbs live under the ``companion`` namespace because several (bind, release) would collide
with existing bare keys.
"""

from __future__ import annotations

from actions.definitions.companions import (
    BindCompanionAction,
    CompanionEmoteAction,
    CompanionFightAction,
    DeployCompanionAction,
    DismountCompanionAction,
    ListCompanionsAction,
    MountCompanionAction,
    OrderCompanionAttackAction,
    OrderCompanionDefendAction,
    OrderCompanionHoldAction,
    PromoteSummonAction,
    ReleaseCompanionAction,
)
from commands.command import DispatchCommand
from commands.syntax.forms import Form


class CmdCompanion(DispatchCommand):
    """Manage your companions: bind them, release them, send them to fight, give them orders and
    ride them.

    For 'bind' and 'promote', give the gift, archetype and name as words. Each value runs up to
    the next word, so a name may contain spaces. For 'order', type the companion's name and then
    what it should do.

    'companion emote' poses as one of your companions who is in your room. The room sees the
    companion act, but blocks, mutes and consent still apply to you as the author.

    'companion promote' binds a living opponent in your room as your companion. It works on a
    summoned creature during a fight, or on a charmed enemy with no name while the one who
    charmed it is still there.
    """

    key = "companion"
    locks = "cmd:all()"
    action = ListCompanionsAction()
    forms = (
        Form("", ListCompanionsAction),
        Form("", ListCompanionsAction, sub_verb="status"),
        Form("", ListCompanionsAction, sub_verb="list"),
        Form(
            "[archetype=<archetype>] [gift=<gift>] [name=<name>]",
            BindCompanionAction,
            sub_verb="bind",
        ),
        Form("<companion>", ReleaseCompanionAction, sub_verb="release"),
        Form("<companion>", CompanionFightAction, sub_verb="fight"),
        Form("<companion>", DeployCompanionAction, sub_verb="deploy"),
        Form(
            "<companion> attack <target> [with <ability>]",
            OrderCompanionAttackAction,
            sub_verb="order",
        ),
        Form("<companion> hold", OrderCompanionHoldAction, sub_verb="order"),
        Form("<companion> defend <ally>", OrderCompanionDefendAction, sub_verb="order"),
        Form("<companion>", MountCompanionAction, sub_verb="mount"),
        Form("", DismountCompanionAction, sub_verb="dismount"),
        Form("<companion>=<text>", CompanionEmoteAction, sub_verb="emote"),
        Form(
            "<npc> [archetype=<archetype>] [gift=<gift>] [name=<name>]",
            PromoteSummonAction,
            sub_verb="promote",
        ),
    )

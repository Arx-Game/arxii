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
    """Manage your bonded companions: bind, release, fight, deploy, order, mount (#1918,
    #1921, #1843).

    Bind and promote take their gift, archetype and name as words; each value runs up to the
    next word, so a name may hold spaces. Order names the companion, then what it is told to
    do; a companion of several words needs nothing between its name and the verb.
    ``emote`` poses as a bonded companion who is in your room (#3294): the room is shown
    the companion as the actor, and authorship (block, mute, consent) stays on your own
    persona. ``promote`` binds a live opponent in your room by name (#4091 Decision 19): an
    in-fight summon, or a charmed nameless enemy while its charmer remains present.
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

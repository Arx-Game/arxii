"""Duel-lifecycle telnet command — the ``duel <subverb>`` namespace (#1492).

A single command routes the PC-vs-PC duel-lifecycle verbs (challenge, accept,
decline, withdraw, risk) through the shared ``dispatch_player_action`` seam — the
same REGISTRY path the web uses, reaching the existing duel Actions in
``actions/definitions/duels.py``. No new game logic lives here; the command only
parses telnet text and dispatches.

The verbs live under the ``duel`` namespace rather than as bare top-level keys
because ``accept`` / ``decline`` collide with ``CmdAccept`` / ``CmdDeny`` (consent
and offer responses). Mirrors ``CmdRitual`` (subverb routing) and ``CmdCombat``
(the namespaced status-hub pattern). ``yield`` (concede an active duel) stays on
``combat yield`` (#1453); the status hub points to it.
"""

from __future__ import annotations

from actions.definitions.duels import (
    AcceptChallengeAction,
    AcknowledgeRiskAction,
    ChallengeAction,
    DeclineChallengeAction,
    DuelStatusAction,
    WithdrawChallengeAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form


class CmdDuel(ArxCommand):
    """Issue or answer a PC-vs-PC duel challenge.

    The optional challenge number selects a specific pending challenge when you have more
    than one; without it the command acts on your single pending challenge. Bare ``duel``
    shows your pending challenges and duel state. To concede an active duel, use
    ``combat yield``.
    """

    key = "duel"
    locks = "cmd:all()"
    action = ChallengeAction()
    forms = (
        Form("", DuelStatusAction),
        Form("<target>", ChallengeAction, sub_verb="challenge"),
        Form("<challenge_id>", AcceptChallengeAction, sub_verb="accept"),
        Form("", AcceptChallengeAction, sub_verb="accept"),
        Form("<challenge_id>", DeclineChallengeAction, sub_verb="decline"),
        Form("", DeclineChallengeAction, sub_verb="decline"),
        Form("<challenge_id>", WithdrawChallengeAction, sub_verb="withdraw"),
        Form("", WithdrawChallengeAction, sub_verb="withdraw"),
        Form("", AcknowledgeRiskAction, sub_verb="risk"),
    )

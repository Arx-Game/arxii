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

from typing import TYPE_CHECKING, Any

from actions.definitions.duels import (
    AcceptChallengeAction,
    AcknowledgeRiskAction,
    ChallengeAction,
    DeclineChallengeAction,
    WithdrawChallengeAction,
)
from commands.command import ArxCommand
from commands.syntax.forms import Form

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.scenes.models import Persona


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
        Form("<target>", ChallengeAction, sub_verb="challenge"),
        Form("<challenge_id>", AcceptChallengeAction, sub_verb="accept"),
        Form("", AcceptChallengeAction, sub_verb="accept"),
        Form("<challenge_id>", DeclineChallengeAction, sub_verb="decline"),
        Form("", DeclineChallengeAction, sub_verb="decline"),
        Form("<challenge_id>", WithdrawChallengeAction, sub_verb="withdraw"),
        Form("", WithdrawChallengeAction, sub_verb="withdraw"),
        Form("", AcknowledgeRiskAction, sub_verb="risk"),
    )

    def func(self) -> None:
        """Bare ``duel`` shows the status hub; every other line is read through the forms."""
        if not (self.args or "").strip():
            self._show_status_hub()
            return
        super().func()

    def _incoming_challenge(self) -> Any:
        """Return the caller's single PENDING incoming challenge, or None."""
        from actions.definitions.duels import _pending_challenge_for_challenged  # noqa: PLC0415

        return _pending_challenge_for_challenged(self.caller)

    def _outgoing_challenge(self) -> Any:
        """Return the caller's single PENDING outgoing challenge, or None."""
        from actions.definitions.duels import _pending_challenge_for_challenger  # noqa: PLC0415

        return _pending_challenge_for_challenger(self.caller)

    def _active_duel(self) -> Any:
        """Return the caller's active DUEL CombatParticipant, or None."""
        from actions.definitions.duels import _active_duel_participant  # noqa: PLC0415

        return _active_duel_participant(self.caller)

    def _duellist_name(self, sheet: CharacterSheet, face: Persona | None) -> str:
        """The face the challenge was made with, as the caller sees it (#5403).

        A row with no stored face reads the face worn now.
        """
        if face is None:
            return sheet.character.get_display_name(self.caller)
        from world.scenes.persona_display import resolve_display_for_viewer  # noqa: PLC0415

        name, _ = resolve_display_for_viewer(face, viewer_sheet=self.caller.character_sheet)
        return name

    def _show_status_hub(self) -> None:
        """Print the caller's pending challenges and current duel state."""
        lines = [
            "|wDuel actions|n: challenge <name>, accept [id], decline [id], withdraw [id], risk"
        ]
        incoming = self._incoming_challenge()
        outgoing = self._outgoing_challenge()
        participant = self._active_duel()
        if incoming is not None:
            # A GM's lethal challenge has no PC challenger.
            challenger = (
                incoming.opponent_name
                if incoming.challenger_sheet is None
                else self._duellist_name(incoming.challenger_sheet, incoming.challenger_persona)
            )
            lines.append(
                f"Pending challenge from {challenger} (#{incoming.pk}) — "
                "duel accept / duel decline."
            )
        if outgoing is not None:
            challenged = self._duellist_name(outgoing.challenged_sheet, outgoing.challenged_persona)
            lines.append(f"You have challenged {challenged} (#{outgoing.pk}) — duel withdraw.")
        if participant is not None:
            if participant.encounter.is_lethal:
                lines.append(
                    "You are in a lethal duel; duel risk to acknowledge the risk, "
                    "combat yield to concede."
                )
            else:
                lines.append("You are in a duel; combat yield to concede.")
        if incoming is None and outgoing is None and participant is None:
            lines.append("You have no pending duel challenges.")
        self.msg("\n".join(lines))

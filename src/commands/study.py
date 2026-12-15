"""Telnet face of ``StudyAction`` and ``StudyItemAction`` (#5423).

``study`` reads its line through its forms. ``identify`` and ``sense`` are aliases that ask a
named question: ``identify <name>[=<guess>]`` studies for identity, ``sense <name>`` for mood.
They keep their own reading of the line, which presets the question.

Forms:

- ``study <name>``: a general study, listing what can be found on them.
- ``study <name> for <thing>``: ``identity``, ``mood``, ``threat``, ``credits``,
  ``enchantment``, a number from the look's or a general study's list, or the name of a worn
  piece an enchantment is on.
- ``study <name> with <technique>``: cast a sight technique first.
- ``study <name>'s <item>`` and ``study <item>``: study a thing.
- ``study <opponent> for threat``: read an opponent of the fight you are in.
- ``study/discreet ...``: harder for the target to notice; ``study/tell ...``: tell them of a
  compulsion found.
"""

from __future__ import annotations

from typing import Any

from actions.constants import ActionBackend
from actions.definitions.study import StudyAction, StudyItemAction
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef, ActionResult
from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.syntax.forms import Form
from world.forms.constants import StudyKind

_IDENTIFY_WHOM = "Usage: identify <name>[=<guess>]"
_SENSE_WHOM = "Usage: sense <name>"

# The verbs this command answers to.
_STUDY_VERB = "study"
_IDENTIFY_VERB = "identify"
_SENSE_VERB = "sense"


class CmdStudy(ArxCommand):
    """Look closely at someone or something to find what is hidden.

    You get one good look at a person or a thing in a scene: every study reads that one
    look. Studying someone for their identity, or for something worked on them, may be
    noticed; /discreet makes that harder.

    identify <name>[=<guess>] and sense <name> ask a named question.
    """

    key = _STUDY_VERB
    aliases = [_IDENTIFY_VERB, _SENSE_VERB]
    locks = "cmd:all()"
    help_category = "General"
    action = StudyAction()
    forms = (
        Form("<owner>'s <item>", StudyItemAction),
        Form("<opponent> for threat", StudyAction),
        Form("<target> [with <sight>] [for <purpose>]", StudyAction),
        Form("<item> [for <purpose>]", StudyItemAction),
    )

    def _execute(self) -> None:
        if (self.cmdname or _STUDY_VERB).lower() == _STUDY_VERB:
            super()._execute()
            return
        # Through the dispatcher the web uses, so a study takes its turn in a scene round
        # (``costs_turn``) on telnet too (#5350).
        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key=self.action.key)
        result = dispatch_player_action(
            self.caller, ref, self.resolve_action_args(), from_telnet=True
        ).detail
        if isinstance(result, ActionResult) and result.message:
            self.send_result(result.message, failed=not result.success)

    def resolve_action_args(self) -> dict[str, Any]:
        """The kwargs of ``identify`` and ``sense``, which preset the question."""
        if (self.cmdname or _STUDY_VERB).lower() == _IDENTIFY_VERB:
            return self._identify_args()
        target = self.search_or_raise(self.require_args(_SENSE_WHOM))
        return {"target": target, "purpose": StudyKind.MOOD}

    def _identify_args(self) -> dict[str, Any]:
        args = self.require_args(_IDENTIFY_WHOM)
        target_name, _sep, guess = args.partition("=")
        if not target_name.strip():
            raise CommandError(_IDENTIFY_WHOM)
        kwargs: dict[str, Any] = {
            "target": self.search_or_raise(target_name.strip()),
            "purpose": StudyKind.IDENTITY,
        }
        if guess.strip():
            kwargs["guess"] = guess.strip()
        return kwargs

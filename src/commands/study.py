"""Telnet face of ``StudyAction`` and ``StudyItemAction`` (#5423).

Parses the line, hands kwargs to the action, and messages the result to the caller only.
``identify`` and ``sense`` are aliases that ask a named question: ``identify <name>[=<guess>]``
studies for identity, ``sense <name>`` for mood.

Forms:

- ``study <name>``: a general study, listing what can be found on them.
- ``study <name> for <thing>``: ``identity``, ``mood``, ``threat``, ``credits``,
  ``enchantment``, a number from the look's or a general study's list, or the name of a worn
  piece an enchantment is on.
- ``study <name> with <technique>``: cast a sight technique first.
- ``study <name>'s <item>`` and ``study <item>``: study a thing.
- ``study/discreet ...``: harder for the target to notice; ``study/tell ...``: tell them of a
  compulsion found.
"""

from __future__ import annotations

from typing import Any

from actions.constants import ActionBackend
from actions.definitions.study import StudyAction, StudyItemAction
from actions.player_interface import dispatch_player_action
from actions.prerequisites import resolve_actor_sheet
from actions.types import ActionRef, ActionResult
from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.utils.argsplit import split_possessive
from world.forms.constants import StudyKind

_STUDY_WHOM = "Usage: study <name> [for <thing>] [with <sight>]"
_IDENTIFY_WHOM = "Usage: identify <name>[=<guess>]"
_SENSE_WHOM = "Usage: sense <name>"
_NO_SUCH_TECHNIQUE = "You know no sight technique called '{name}'."
_NO_SUCH_ITEM = "You don't see '{name}' on them."

# The verbs this command answers to, and the kwargs it sends.
_STUDY_VERB = "study"
_IDENTIFY_VERB = "identify"
_SENSE_VERB = "sense"
_DISCREET_SWITCH = "discreet"
_TELL_SWITCH = "tell"
_ITEM_KWARG = "item"

# ``<name> with <technique>`` and ``<name> for <thing>``, in either order.
_WITH_WORD = "with"
_FOR_WORD = "for"


def _study_clauses(text: str) -> tuple[str, str, str]:
    """Split ``<name> [with <technique>] [for <thing>]`` into its three parts.

    Each keyword counts the first time it appears after the name's first word; a part
    not given is empty.
    """
    words = text.split()
    marks: dict[str, int] = {}
    for index, word in enumerate(words[1:], start=1):
        key = word.lower()
        if key in (_WITH_WORD, _FOR_WORD) and key not in marks:
            marks[key] = index

    def clause(key: str) -> str:
        if key not in marks:
            return ""
        later = [index for index in marks.values() if index > marks[key]]
        return " ".join(words[marks[key] + 1 : min(later, default=len(words))])

    cut = min(marks.values(), default=len(words))
    return " ".join(words[:cut]), clause(_WITH_WORD), clause(_FOR_WORD)


class CmdStudy(ArxCommand):
    """Look closely at someone or something to find what is hidden.

    Usage:
      study <name>
      study <name> for <identity|mood|threat|number|worn piece>
      study <name> with <sight>
      study <name>'s <item>
      study <item> [for <credits|enchantment>]
      study/discreet <name> ...
      study/tell <name> for <number>
      identify <name>[=<guess>]
      sense <name>

    You get one good look at a person or a thing in a scene: every study reads that one
    look. Studying someone for their identity, or for something worked on them, may be
    noticed; /discreet makes that harder.
    """

    key = _STUDY_VERB
    aliases = [_IDENTIFY_VERB, _SENSE_VERB]
    locks = "cmd:all()"
    help_category = "General"
    action = StudyAction()
    takes_switches = True

    def _execute(self) -> None:
        kwargs = self.resolve_action_args()
        action = StudyItemAction() if _ITEM_KWARG in kwargs else self.action
        # Through the dispatcher the web uses, so a study takes its turn in a scene round
        # (``costs_turn``) on telnet too (#5350).
        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key=action.key)
        result = dispatch_player_action(self.caller, ref, kwargs, from_telnet=True).detail
        if isinstance(result, ActionResult) and result.message:
            self.send_result(result.message, failed=not result.success)

    def resolve_action_args(self) -> dict[str, Any]:
        verb = (self.cmdname or _STUDY_VERB).lower()
        if verb == _IDENTIFY_VERB:
            return self._identify_args()
        if verb == _SENSE_VERB:
            target = self.search_or_raise(self.require_args(_SENSE_WHOM))
            return {"target": target, "purpose": StudyKind.MOOD}

        text = self.require_args(_STUDY_WHOM)
        kwargs: dict[str, Any] = {
            "discreet": _DISCREET_SWITCH in self.switches,
            "tell": _TELL_SWITCH in self.switches,
        }
        name, technique, purpose = _study_clauses(text)
        if technique:
            kwargs["technique_id"] = self._technique_id(technique)
        if not name:
            raise CommandError(_STUDY_WHOM)
        if purpose.lower() == StudyKind.THREAT:
            kwargs["purpose"] = StudyKind.THREAT
            opponent_id = self._opponent(name)
            if opponent_id is not None:
                return {**kwargs, "opponent_id": opponent_id}
            return {**kwargs, "target": self.search_or_raise(name)}
        kwargs["purpose"] = purpose.lower() if purpose.lower() in _NAMED else purpose

        if possessive := split_possessive(name):
            owner_name, item_name = possessive
            owner = self.search_or_raise(owner_name)
            return {**kwargs, "item": self._worn_item(owner, item_name)}
        found = self.search_or_raise(name)
        if resolve_actor_sheet(found) is None and _item_of(found) is not None:
            return {**kwargs, "item": found}
        return {**kwargs, "target": found}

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

    def _technique_id(self, name: str) -> int:
        from world.magic.services.sight_reading import known_sight_techniques  # noqa: PLC0415

        sheet = resolve_actor_sheet(self.caller)
        sights = known_sight_techniques(sheet) if sheet is not None else []
        wanted = name.lower()
        match = next((s for s in sights if s.name.lower() == wanted), None) or next(
            (s for s in sights if s.name.lower().startswith(wanted)), None
        )
        if match is None:
            raise CommandError(_NO_SUCH_TECHNIQUE.format(name=name))
        return match.technique_id

    def _worn_item(self, owner: Any, name: str) -> Any:
        from world.items.services.appearance import visible_worn_items_for  # noqa: PLC0415

        wanted = name.lower()
        for worn in visible_worn_items_for(owner, self.caller):
            if wanted in worn.item_instance.display_name.lower():
                return worn.item_instance
        raise CommandError(_NO_SUCH_ITEM.format(name=name))

    def _opponent(self, name: str) -> int | None:
        """The fight's opponent of this name here, or None: then a person present is read."""
        from world.combat.models import CombatEncounter, CombatOpponent  # noqa: PLC0415

        room = self.caller.location
        encounter = (
            CombatEncounter.objects.filter(room=room)
            .exclude(status="completed")
            .order_by("-created_at")
            .first()
            if room is not None
            else None
        )
        if encounter is None:
            return None
        opponent = CombatOpponent.objects.filter(encounter=encounter, name__iexact=name).first()
        return opponent.pk if opponent is not None else None


_NAMED = {str(kind) for kind in (StudyKind.IDENTITY, StudyKind.MOOD, StudyKind.CREDITS)} | {
    str(StudyKind.ENCHANTMENT)
}


def _item_of(obj: Any) -> Any:
    from world.items.models import ItemInstance  # noqa: PLC0415

    try:
        return obj.item_instance
    except (AttributeError, ItemInstance.DoesNotExist):
        return None

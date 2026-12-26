"""Telnet consent flow (#1337).

Targeted social actions are an inherently two-party protocol: the initiator opens a PENDING
``SceneActionRequest`` (the request actions in ``actions/definitions/social_requests.py``);
the target accepts or denies via ``CmdAccept``/``CmdDecline``. Telnet and the web call the same
service functions (``create_action_request`` / ``respond_to_action_request``).

The web viewset resolves ``scene`` / ``initiator_persona`` / ``target_persona`` from explicit
ids in the POST payload (the web client already picked which face it is acting as). A request
action derives the same three objects from the actor's location and a typed target: the scene
is the location's active scene, the initiator the face she presents now, the target the face
named.
"""

from __future__ import annotations

from typing import Any, ClassVar

from django.core.exceptions import ValidationError

from actions.definitions.conditions import CalmSelfAction
from actions.definitions.social import TauntAction
from actions.definitions.social_requests import (
    DeceiveRequestAction,
    DrainRequestAction,
    EntranceRequestAction,
    FeedRequestAction,
    FlirtRequestAction,
    IntimidateRequestAction,
    PerformRequestAction,
    PersuadeRequestAction,
    RestoreSenseRequestAction,
    SeduceRequestAction,
    TauntRequestAction,
)
from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.offer_registry import find_handler, format_pending_listing, get_all_pending
from commands.syntax.forms import Form
from world.conditions.exceptions import TreatmentError
from world.magic.exceptions import MagicError
from world.scenes.action_constants import ActionRequestStatus, ConsentDecision
from world.scenes.action_models import SceneActionRequest
from world.scenes.action_services import request_refusal_text, respond_to_action_request
from world.scenes.block_services import closed_waiting_ids

# What every verb that opens a consent request takes after the name: what the act is for
# (``aim=<words>``, the tail of the sentence the target reads on their prompt: ``seduce Aldric
# aim=into leaving with her`` reads "... is trying to seduce Aldric into leaving with her."), a
# call on a being's favor (``invoke=<being> line=<words>``, rolled when the target accepts), and
# a thread pull. Text clauses end at the next ``name=`` word, so every clause is a name.
REQUEST_LINE = "<target> [aim=<aim>] [invoke=<invoke>] [line=<line>] [pull=<pull>] [burn=<burn>]"


class CmdIntimidate(ArxCommand):
    """Attempt to intimidate another character (they must accept or deny)."""

    key = "intimidate"
    locks = "cmd:all()"
    action = IntimidateRequestAction()
    forms = (Form(REQUEST_LINE, IntimidateRequestAction),)


class CmdTaunt(ArxCommand):
    """Mock or provoke someone.

    In a fight, draw a foe's attention to you or rattle another fighter's nerve.

    Outside a fight they must accept or deny. In a fight it is the round's declared action.
    """

    key = "taunt"
    locks = "cmd:all()"
    action = TauntRequestAction()
    forms = (
        # A person is a request, or the fight's taunt when a fight is in it; a foe is no room
        # object, so the fight's own roster names it.
        Form(REQUEST_LINE, TauntRequestAction),
        Form("<who>", TauntAction),
    )


class CmdPersuade(ArxCommand):
    """Attempt to persuade another character (they must accept or deny)."""

    key = "persuade"
    locks = "cmd:all()"
    action = PersuadeRequestAction()
    forms = (Form(REQUEST_LINE, PersuadeRequestAction),)


class CmdDeceive(ArxCommand):
    """Attempt to deceive another character (they must accept or deny)."""

    key = "deceive"
    locks = "cmd:all()"
    action = DeceiveRequestAction()
    forms = (Form(REQUEST_LINE, DeceiveRequestAction),)


class CmdFlirt(ArxCommand):
    """Flirt with another character (they must accept or deny)."""

    key = "flirt"
    locks = "cmd:all()"
    action = FlirtRequestAction()
    forms = (Form(REQUEST_LINE, FlirtRequestAction),)


class CmdSeduce(ArxCommand):
    """Seduce another character (they must accept or deny)."""

    key = "seduce"
    locks = "cmd:all()"
    action = SeduceRequestAction()
    forms = (Form(REQUEST_LINE, SeduceRequestAction),)


class CmdPerform(ArxCommand):
    """Captivate another character through music, oration, or storytelling.

    They must accept or deny.
    """

    key = "perform"
    locks = "cmd:all()"
    action = PerformRequestAction()
    forms = (Form(REQUEST_LINE, PerformRequestAction),)


class CmdEntrance(ArxCommand):
    """Command another character's attention through sheer force of personality.

    They must accept or deny.
    """

    key = "enthrall"
    locks = "cmd:all()"
    action = EntranceRequestAction()
    forms = (Form(REQUEST_LINE, EntranceRequestAction),)


class CmdRestoreSense(ArxCommand):
    """Calm another character, or calm yourself.

    Name a character to try to talk them down from a rage or a feeling. That
    character must accept or deny the attempt.

    To calm yourself, type 'calm' by itself. You roll to lower the deepest rage or
    feeling you have.
    """

    # The word a player types is the action's name, Calm (owner ruling 2026-12-06; it was
    # ``restore_sense``). The action's registry key is unchanged.
    key = "calm"
    locks = "cmd:all()"
    action = RestoreSenseRequestAction()
    forms = (
        Form("", CalmSelfAction),
        Form(REQUEST_LINE, RestoreSenseRequestAction),
    )


_NO_PENDING_MSG = "You have no pending action to respond to."

# Difficulty-grade switches a defender may attach on ACCEPT (`accept/hard 5`) to shift the
# plausibility band of the action against them. The token equals the DifficultyChoice value.
_DIFFICULTY_SWITCHES = frozenset({"trivial", "easy", "normal", "hard", "daunting", "harrowing"})
# Switches that mean "also blacklist the actor" on DENY (`deny/blacklist`).
_BLACKLIST_SWITCHES = frozenset({"blacklist", "block"})


class _RespondCommand(ArxCommand):
    """Base for telnet commands that answer a pending consent request.

    Subclasses set ``decision`` (a ``ConsentDecision`` value). Resolves the
    caller's pending ``SceneActionRequest`` — by id when ``self.args`` is a
    digit, else the most-recent PENDING request targeting any face of the caller's
    character — then forwards the decision to ``respond_to_action_request``, the
    SAME service the consent viewset calls. All consent + resolution logic stays
    in the service; this is a thin shell.

    A defender may attach a difficulty-grade switch on accept (``accept/hard``) to
    shift how plausible the action is against them, or a ``deny/blacklist`` switch to
    also bar that actor from the action's category in future (#1698).

    Usage:
        <key>[/<difficulty>|/blacklist] [request_id]
    """

    decision: ClassVar[str] = ""
    locks = "cmd:all()"
    takes_switches = True
    action = None

    def _execute(self) -> None:
        request = self._resolve_pending_request()
        if request is None:
            self.msg(_NO_PENDING_MSG)
            return
        switches = self.switches
        difficulty = next((sw for sw in switches if sw in _DIFFICULTY_SWITCHES), None)
        blacklist_actor = self.decision == ConsentDecision.DENY and bool(
            _BLACKLIST_SWITCHES & set(switches)
        )
        try:
            respond_to_action_request(
                action_request=request,
                decision=self.decision,
                difficulty=difficulty,
                blacklist_actor=blacklist_actor,
            )
        except (MagicError, ValidationError, ValueError, TreatmentError) as err:
            raise CommandError(request_refusal_text(err)) from err
        verb = "accept" if self.decision == ConsentDecision.ACCEPT else "deny"
        message = f"You {verb} the action against you."
        if blacklist_actor:
            message += " They can no longer target you with actions of this kind."
        self.msg(message)

    def _resolve_pending_request(self) -> SceneActionRequest | None:
        """Most-recent PENDING request targeting the caller (or by id arg).

        The latest PENDING ``SceneActionRequest`` aimed at any face of the caller's
        character, as on the web: a request stays answerable after its target puts on or
        takes off a mask. When ``self.args`` is a digit, looks up by pk (still constrained
        to the caller as target). Returns None when nothing matches.
        """
        sheet = self.caller.character_sheet
        if sheet is None:
            return None
        qs = SceneActionRequest.objects.filter(
            target_persona__character_sheet=sheet, status=ActionRequestStatus.PENDING
        )
        args = self.args.strip() if self.args else ""
        if args.isdigit():
            return qs.filter(pk=int(args)).first()
        # A request from a sender since blocked or muted is not offered (#5846).
        waiting = list(qs.order_by("-id").select_related("initiator_persona", "target_persona"))
        hidden = closed_waiting_ids(
            (row.pk, row.initiator_persona, row.target_persona) for row in waiting
        )
        return next((row for row in waiting if row.pk not in hidden), None)


class _PromptResponseCommand(_RespondCommand):
    """Base for ``accept`` and ``decline``: answer a registered offer or a consent request.

    A leading keyword (or bare, with an offer pending) goes to the registered offer
    handlers; a numeric id (or bare, with no offer pending) answers the pending consent
    request through ``_RespondCommand``.
    """

    def _execute(self) -> None:
        args = (self.args or "").strip()
        first = args.partition(" ")[0]
        if not first.isdigit() and (first or self._has_registry_pending()):
            self.msg(self._dispatch_registry(args))
        else:
            super()._execute()

    def _has_registry_pending(self) -> bool:
        sheet = self.caller.character_sheet
        if sheet is None:
            return False
        return bool(get_all_pending(sheet))

    def _dispatch_registry(self, args: str) -> str:
        sheet = self.caller.character_sheet
        keyword, _, rest = args.partition(" ")
        if not keyword:
            return format_pending_listing(get_all_pending(sheet) if sheet is not None else [])
        handler = find_handler(keyword)
        if handler is None:
            msg = f"There is no kind of offer called '{keyword}'."
            raise CommandError(msg)
        if sheet is None:
            msg = "You need a character sheet for that."
            raise CommandError(msg)
        offer = handler.pending_for(sheet)
        if offer is None:
            msg = f"You have no pending {handler.label} offer."
            raise CommandError(msg)
        return self._answer(handler, offer, rest.strip())

    def _answer(self, handler: Any, offer: Any, rest: str) -> str:
        """The handler's reply once the offer is answered."""
        raise NotImplementedError


class CmdAccept(_PromptResponseCommand):  # noqa: COMMAND_FORMS - the offer keyword names a handler registered by another module, and each handler reads the rest of the line itself
    """Accept an offer, or agree to an action someone aimed at you.

    The game tells you what to type when it has an offer for you.

    Usage:
        accept                   - list offers. With none, accept the newest action on you
        accept <keyword> [args]  - accept an offer of that kind
        accept [request_id]      - agree to the social action with that number
    """

    key = "accept"
    decision = ConsentDecision.ACCEPT

    def _answer(self, handler: Any, offer: Any, rest: str) -> str:
        return handler.accept(offer, self.caller, rest)


class CmdDecline(_PromptResponseCommand):  # noqa: COMMAND_FORMS - the offer keyword names a handler registered by another module, and each handler reads the rest of the line itself
    """Decline an offer, or refuse an action someone aimed at you.

    Usage:
        decline                   - list offers. With none, refuse the newest action on you
        decline <keyword>         - decline the offer of that kind
        decline [request_id]      - refuse the social action with that number
        decline/blacklist [id]    - refuse it and stop that character from using that kind on you
    """

    key = "decline"
    aliases = ["deny"]
    decision = ConsentDecision.DENY

    def _answer(self, handler: Any, offer: Any, rest: str) -> str:
        return handler.decline(offer, self.caller)


class CmdFeed(ArxCommand):
    """Drink blood from a living target (Appetite: Blood).

    A player character is asked first. You feed on any other target at once, and 'mode' sets how
    much you take: sip, drink or gorge.
    """

    key = "feed"
    locks = "cmd:all()"
    action = FeedRequestAction()
    forms = (
        Form("<target>=<mode>", FeedRequestAction),
        Form(REQUEST_LINE, FeedRequestAction),
    )


class CmdDrain(ArxCommand):
    """Drain living essence by touch or glamour (Appetite: Essence).

    A player character is asked first. You drain any other target at once, and 'mode' sets how
    much you take: sip, drink or gorge.
    """

    key = "drain"
    locks = "cmd:all()"
    action = DrainRequestAction()
    forms = (
        Form("<target>=<mode>", DrainRequestAction),
        Form(REQUEST_LINE, DrainRequestAction),
    )

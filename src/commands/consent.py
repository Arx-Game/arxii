"""Telnet consent flow — thin shells over the consent service (#1337).

Targeted social actions are an inherently two-party protocol: the initiator
opens a PENDING ``SceneActionRequest`` (this base); the target accepts/denies
via ``CmdAccept``/``CmdDeny`` (Task 6). Telnet calls the SAME service functions
the web viewset calls (``create_action_request`` / ``respond_to_action_request``)
— convergence at the service seam, not ``action.run()``.

Convergence is at the **service seam**, not the resolution. The web viewset
resolves ``scene`` / ``initiator_persona`` / ``target_persona`` from explicit
ids in the POST payload (the web client already picked which face it is acting
as). Telnet has no payload, so it *derives* the same three objects from the
caller's location and a typed target name — scene via the location's active
scene, personas via ``active_persona_for_sheet`` (the caller's currently
presented face). The two paths therefore differ in how they obtain the
arguments, but hand the identical
``create_action_request(scene, initiator_persona, target_persona, action_key)``
call to the shared service — which owns all consent logic.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist, ValidationError as DjangoValidationError

from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.offer_registry import find_handler, format_pending_listing, get_all_pending
from commands.parsing import parse_choice
from commands.pull_parsing import PullParsingMixin
from commands.utils.invocation import invocation_choice_for, split_invocation
from world.conditions.exceptions import TreatmentError
from world.scenes.action_constants import ActionRequestStatus, ConsentDecision
from world.scenes.action_models import SceneActionRequest
from world.scenes.action_services import (
    ResistOnlyError,
    create_action_request,
    respond_to_action_request,
)
from world.scenes.interaction_services import get_active_scene
from world.scenes.pending_actions import own_attempt_line
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from world.scenes.models import Persona, Scene


class ConsentRequestCommand(PullParsingMixin, ArxCommand):
    """Base for telnet commands that open a consent request.

    Subclasses set ``action_key`` (the registry action key, e.g. "intimidate").
    Resolves the caller's active scene + persona and the named target's persona,
    then calls ``create_action_request`` — the same service the consent viewset
    calls. All consent logic stays in the service; this is a thin shell.

    Optionally accepts a thread-pull declaration (#1919):
        <key> <character> [pull=<thread>[,…] [tier=<1-3>]]

    The ``pull=`` / ``tier=`` tokens are stripped from the raw
    args before target-name resolution (same as ``cast``'s approach). The
    ``beseech=`` token is extracted but discarded — it is a combat-only mechanic
    (#1718) and has no effect on social actions.

    A trailing ``/invoke <being>[=<line>]`` calls on that being's favor before
    the action's check (#4333); the invocation rolls when the target accepts.

    ``aim=<text>`` says what the action is for (#5381), the tail of the sentence the
    target reads on their prompt: ``seduce Aldric aim=into leaving with her`` reads
    "... is trying to seduce Aldric into leaving with her." Its text runs to the next
    ``pull=`` / ``tier=`` token, the ``/invoke`` clause or the end of the line.

    A telnet request is sent with no pose, so the room reads nothing until its result.

    Usage:
        <key> <character> [aim=<what for>] [pull=<thread>[,…] [tier=<1-3>]]
            [/invoke <being>[=<line>]]
    """

    action_key: ClassVar[str] = ""
    locks = "cmd:all()"
    action = None

    # ``aim=`` and its text, up to the next pull keyword or the end of the line.
    _AIM_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"(?:^|\s)aim=(?P<aim>(?:(?!\s+(?:pull|resonance|tier|beseech)=).)*)"
        r"(?=\s+(?:pull|resonance|tier|beseech)=|$)",
        re.IGNORECASE | re.DOTALL,
    )

    @classmethod
    def _extract_aim(cls, raw: str) -> tuple[str, str]:
        """Split ``raw`` into (the rest, the aim's text); the aim is blank when none is typed."""
        match = cls._AIM_RE.search(raw)
        if match is None:
            return raw, ""
        rest = f"{raw[: match.start()]} {raw[match.end() :]}"
        return " ".join(rest.split()), match.group("aim").strip()

    def _execute(self) -> None:
        # DjangoValidationError converted to CommandError so the base try/except
        # surfaces it cleanly — mirrors how the web viewset handles it.
        scene, initiator_persona = self._resolve_scene_and_initiator()
        # #1919: Extract pull keywords BEFORE resolving the target name so
        # pull= / tier= / beseech= tokens don't contaminate the
        # target-name search. beseech= is discarded (combat-only mechanic).
        raw = (self.args or "").strip()
        # #4333: a trailing '/invoke <being>[=<line>]' calls on a being's favor.
        raw, being_name, invoke_line = split_invocation(raw)
        invoke = invocation_choice_for(self.caller, being_name, invoke_line)
        # #5381: 'aim=<what for>' comes out before the pull keywords, whose own values
        # run greedily and would swallow it.
        raw, aim = self._extract_aim(raw)
        raw, pull_thread_str, pull_tier, _beseech = self._extract_pull_keywords(raw)
        # Re-set self.args so _resolve_target_persona searches the cleaned remainder.
        self.args = raw
        target_persona = self._resolve_target_persona()
        cast_pull = self._resolve_cast_pull(pull_thread_str, pull_tier, beseech_bonus=0)
        try:
            request = create_action_request(
                scene=scene,
                initiator_persona=initiator_persona,
                target_persona=target_persona,
                action_key=self.action_key,
                pull=cast_pull,
                invoke=invoke,
                aim=aim,
            )
        except DjangoValidationError as err:
            msg = "; ".join(err.messages)
            raise CommandError(msg) from err
        self.msg(f"{self._opening_line(request)} Awaiting their response (request #{request.pk}).")

    def _opening_line(self, request: SceneActionRequest) -> str:
        """What the caller is told they are trying, in the action's own phrase (#5381).

        "You try to calm Hobb down." A request with no action template (none is seeded
        for the action) has no phrase and reads by the typed word.
        """
        if request.action_template_id is None:
            return f"You try to {self.key} {request.target_persona.name}."
        return own_attempt_line(request)

    def _resolve_scene_and_initiator(self) -> tuple[Scene, Persona]:
        """Resolve (active Scene, initiator Persona) for the caller.

        The scene is the active scene at the caller's location; the persona is
        the face the caller is currently presenting (``active_persona_for_sheet``).
        The web viewset instead takes these from explicit payload ids; telnet
        derives them. Raises ``CommandError`` on either miss so the command
        surfaces a clean message.
        """
        scene = get_active_scene(self.caller.location)
        if scene is None:
            msg = "You are not in an active scene."
            raise CommandError(msg)

        initiator_persona = self._persona_for(self.caller, "You have no character identity.")
        return scene, initiator_persona

    def _resolve_target_persona(self) -> Persona:
        """Resolve the target persona from ``self.args`` (a character name).

        Searches near the caller for the named character, then takes their
        active persona. Raises ``CommandError`` on a missing name or sheet.
        """
        # The word the player typed, never the action's registry key (``calm`` is typed
        # for ``restore_sense``).
        name = self.require_args(f"Whom do you want to {self.key or 'target'}?")
        target = self.search_or_raise(name)
        return self._persona_for(target, f"{target} has no character identity.")

    def _persona_for(self, character: object, missing_msg: str) -> Persona:
        """Active persona for ``character``; ``CommandError(missing_msg)`` on miss."""
        sheet = character.character_sheet
        if sheet is None:
            raise CommandError(missing_msg)
        try:
            return active_persona_for_sheet(sheet)
        except ObjectDoesNotExist as exc:
            raise CommandError(missing_msg) from exc


class CmdIntimidate(ConsentRequestCommand):
    """Attempt to intimidate another character (they must accept or deny).

    Usage:
        intimidate <character> [aim=<what for>]
    """

    key = "intimidate"
    action_key = "intimidate"


class CmdTaunt(ConsentRequestCommand):
    """Mock or provoke someone.

    In a fight, draw a foe's attention to you or rattle another fighter's nerve.

    Outside a fight they must accept or deny. In a fight it is the round's declared action.

    Usage:
        taunt <name> [aim=<what for>]
    """

    key = "taunt"
    action_key = "taunt"

    def _execute(self) -> None:
        from actions.definitions.social import (  # noqa: PLC0415
            taunt_is_a_fight_move,
            taunt_taker_is_fighting,
        )
        from actions.registry import get_action  # noqa: PLC0415

        raw, _being, _line = split_invocation((self.args or "").strip())
        raw, _aim = self._extract_aim(raw)
        raw, *_pull = self._extract_pull_keywords(raw)
        name = raw.strip()
        if not name:
            msg = "Whom do you want to taunt?"
            raise CommandError(msg)
        if taunt_taker_is_fighting(self.caller):
            # A foe in a fight is no room object to search for: `combat taunt` names a foe
            # or an ally by the fight's own roster, so the typed word hands over to it.
            self.caller.execute_cmd(f"combat taunt {name}", session=self.session)
            return
        target = self.search_or_raise(name)
        if not taunt_is_a_fight_move(self.caller, target):
            super()._execute()
            return
        # A fight's taunt is declared, not asked for: the one action does it.
        result = get_action(self.action_key).run(actor=self.caller, target=target)
        if result.message:
            self.send_result(result.message, failed=not result.success)


class CmdPersuade(ConsentRequestCommand):
    """Attempt to persuade another character (they must accept or deny).

    Usage:
        persuade <character> [aim=<what for>]
    """

    key = "persuade"
    action_key = "persuade"


class CmdDeceive(ConsentRequestCommand):
    """Attempt to deceive another character (they must accept or deny).

    Usage:
        deceive <character> [aim=<what for>]
    """

    key = "deceive"
    action_key = "deceive"


class CmdFlirt(ConsentRequestCommand):
    """Flirt with another character (they must accept or deny).

    Usage:
        flirt <character> [aim=<what for>]
    """

    key = "flirt"
    action_key = "flirt"


class CmdSeduce(ConsentRequestCommand):
    """Seduce another character (they must accept or deny).

    Usage:
        seduce <character> [aim=<what for>]
    """

    key = "seduce"
    action_key = "seduce"


class CmdPerform(ConsentRequestCommand):
    """Captivate another character through music, oration, or storytelling.

    They must accept or deny.

    Usage:
        perform <character>
    """

    key = "perform"
    action_key = "perform"


class CmdEntrance(ConsentRequestCommand):
    """Command another character's attention through sheer force of personality.

    They must accept or deny.

    Usage:
        enthrall <character>
    """

    key = "enthrall"
    action_key = "entrance"


class CmdRestoreSense(ConsentRequestCommand):
    """Calm a berserk ally: talk them down through force of personality and connection.

    They must accept or deny.

    Usage:
        calm <character> [aim=<what for>]
    """

    # The word a player types is the action's name, Calm (owner ruling 2026-12-06; it was
    # ``restore_sense``). The action's registry key is unchanged.
    key = "calm"
    action_key = "restore_sense"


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
    digit, else the most-recent PENDING request targeting the caller's active
    persona — then forwards the decision to ``respond_to_action_request``, the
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
        except (ResistOnlyError, TreatmentError) as err:
            raise CommandError(err.user_message) from err
        verb = "accept" if self.decision == ConsentDecision.ACCEPT else "deny"
        message = f"You {verb} the action against you."
        if blacklist_actor:
            message += " They can no longer target you with actions of this kind."
        self.msg(message)

    def _resolve_pending_request(self) -> SceneActionRequest | None:
        """Most-recent PENDING request targeting the caller (or by id arg).

        Resolves the caller's active persona, then the latest PENDING
        ``SceneActionRequest`` whose ``target_persona`` is that persona. When
        ``self.args`` is a digit, looks up by pk (still constrained to the
        caller as target). Returns None when nothing matches.
        """
        sheet = self.caller.character_sheet
        if sheet is None:
            return None
        try:
            persona = active_persona_for_sheet(sheet)
        except ObjectDoesNotExist:
            return None
        qs = SceneActionRequest.objects.filter(
            target_persona=persona, status=ActionRequestStatus.PENDING
        )
        args = self.args.strip() if self.args else ""
        if args.isdigit():
            return qs.filter(pk=int(args)).first()
        return qs.order_by("-id").first()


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
            msg = f"No registered offer type '{keyword}'."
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


class CmdAccept(_PromptResponseCommand):
    """Accept a pending game prompt, or consent to a pending action against you.

    The game will tell you what to type when a prompt is available.

    Usage:
        accept                   - list pending offers, or check for consent requests
        accept <keyword> [args]  - accept via a registered offer handler
        accept [request_id]      - consent to a pending social action (numeric id)
    """

    key = "accept"
    decision = ConsentDecision.ACCEPT

    def _answer(self, handler: Any, offer: Any, rest: str) -> str:
        return handler.accept(offer, self.caller, rest)


class CmdDecline(_PromptResponseCommand):
    """Decline a pending game prompt, or deny a pending action targeting you.

    Usage:
        decline                   - list pending offers, or check for consent requests
        decline <keyword>         - decline the offer of that type
        decline [request_id]      - deny a pending social action (numeric id)
        decline/blacklist [id]    - deny it and bar that actor from actions of its kind
    """

    key = "decline"
    aliases = ["deny"]
    decision = ConsentDecision.DENY

    def _answer(self, handler: Any, offer: Any, rest: str) -> str:
        return handler.decline(offer, self.caller)


class _FeedingCommand(ConsentRequestCommand):
    """Base for the feeding verbs (#2853): consent flow for PCs, direct for NPCs.

    Usage:
        <key> <character> [aim=<what for>]  - PC target: opens a consent request (DRINK)
        <key> <character> = <mode>          - NPC target only: sip / drink / gorge

    An NPC target skips consent entirely (wide open at the consent layer, priced at the
    justice layer) and dispatches the registry action directly with the chosen amount
    mode. The test is ``answers_for_itself``: a player character waits for consent even
    while offline, and so does a story NPC a staff account plays (#5439). A story NPC a GM
    or Guide plays is fed on at once (ADR-4418).
    """

    _MODES: ClassVar[dict[str, str]] = {"sip": "SIP", "drink": "DRINK", "gorge": "GORGE"}
    _DEFAULT_MODE: ClassVar[str] = "DRINK"

    def _execute(self) -> None:
        # The aim comes out first: its ``aim=`` would otherwise be read as the mode's ``=``.
        raw, aim = self._extract_aim((self.args or "").strip())
        mode = None
        if "=" in raw:
            raw, _, mode_token = raw.partition("=")
            mode = self._MODES[parse_choice("mode", mode_token, list(self._MODES))]
            self.args = raw.strip()
        from world.roster.services.activity import answers_for_itself  # noqa: PLC0415

        name = self.require_args(f"Whom do you want to {self.action_key}?")
        target = self.search_or_raise(name)
        target_sheet = target.character_sheet
        # A sheetless target is a PC only while puppeted (the pre-#4091 test).
        if target_sheet is None:
            target_is_pc = target.db_account is not None
        else:
            target_is_pc = answers_for_itself(target_sheet)
        if not target_is_pc:
            self._feed_npc(target, mode or self._DEFAULT_MODE)
            return
        if mode is not None and mode != self._DEFAULT_MODE:
            self.msg("|x(Feeding depth on a player character resolves through the scene.)|n")
        self.args = f"{name} aim={aim}" if aim else name
        super()._execute()

    def _feed_npc(self, target: object, mode: str) -> None:
        from actions.registry import get_action  # noqa: PLC0415

        action = get_action(self.action_key)
        result = action.run(self.caller, target_character=target, amount_mode=mode)
        self.msg(result.message or ("Done." if result.success else "Nothing happens."))


class CmdFeed(_FeedingCommand):
    """Drink blood from a living target (Appetite: Blood).

    Usage:
      feed <character> [aim=<what for>]  - open a consent request (players)
      feed <character> = <mode>    - NPCs only: sip / drink / gorge
    """

    key = "feed"
    action_key = "feed"


class CmdDrain(_FeedingCommand):
    """Drain living essence by touch or glamour (Appetite: Essence).

    Usage:
      drain <character> [aim=<what for>]  - open a consent request (players)
      drain <character> = <mode>   - NPCs only: sip / drink / gorge
    """

    key = "drain"
    action_key = "drain"

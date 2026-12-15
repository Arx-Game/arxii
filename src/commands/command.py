"""Commands — thin telnet compatibility layer that delegates to Actions."""

from __future__ import annotations

from collections.abc import Sequence
import re
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.commands.command import Command

from actions.base import Action
from actions.constants import READY_FOR_ROUND_LINE, ActionBackend
from actions.errors import ActionDispatchError, InputRefused
from actions.player_interface import dispatch_player_action
from actions.result_extraction import extract_dispatch_message_data
from actions.types import ActionRef, ActionResult
from commands.consts import HelpFileViewMode
from commands.descriptors import CommandDescriptor
from commands.exceptions import CommandError
from commands.frontend_types import FrontendDescriptor
from commands.syntax.forms import Form, parse_line
from commands.syntax.usage import description_without_usage, usage_lines
from world.mechanics.types import ChallengeResolutionResult

if TYPE_CHECKING:
    from actions.types import DispatchResult


def parse_greedy_kwargs(args: str, *, greedy_key: str | None = None) -> dict[str, str]:
    """Parse ``key=value`` tokens, left to right.

    When *greedy_key* is set and encountered, its value greedily consumes the
    rest of the line (so free text with spaces works). All other values are
    single whitespace-delimited tokens. Tokens that contain no ``=`` are
    silently skipped (positional leftovers).
    """
    out: dict[str, str] = {}
    tokens = args.split()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if "=" not in token:
            index += 1
            continue
        key, _, value = token.partition("=")
        if greedy_key is not None and key == greedy_key:
            out[greedy_key] = " ".join([value, *tokens[index + 1 :]]).strip()
            break
        out[key] = value
        index += 1
    return out


# ``/one/two`` straight after the command name. Evennia's default ``arg_regex`` only
# matches a command followed by a space, a ``/`` or nothing, so a ``/`` here always
# opens switches and never begins the text of a ``say``.
_SWITCHES = re.compile(r"^/(?P<switches>[^\s=]+)(?P<rest>.*)$", re.DOTALL)


def split_switches(args: str) -> tuple[list[str], str]:
    """Split ``/finish/all Heron Plate`` into ``(["finish", "all"], " Heron Plate")``.

    Switches come back lower-cased. The rest keeps its leading space, the shape
    ``args`` has when no switch was typed, so a command reads both the same way.
    Input with no switch comes back unchanged. A switch ends at whitespace or at
    ``=``: ``ceremony/sermon=The Tide`` is the switch ``sermon`` and the rest
    ``=The Tide`` (#3657 tranche 16: the switch had swallowed ``=The``, lower-cased,
    so a rite with no honoree and a named being was an unknown subverb).
    """
    match = _SWITCHES.match(args)
    if match is None:
        return [], args
    switches = [switch.lower() for switch in match["switches"].split("/") if switch]
    if not switches:
        return [], args
    return switches, match["rest"]


def action_ref(action: type[Action]) -> ActionRef:
    """The dispatch reference for a form's action.

    An action that declares a round (``round_declaration`` overridden) goes through the
    scene-adaptive backend, which defers it to a declaration inside a round. Every other
    action runs at once through the registry.
    """
    adaptive = action.round_declaration is not Action.round_declaration
    backend = ActionBackend.SCENE_ADAPTIVE if adaptive else ActionBackend.REGISTRY
    return ActionRef(backend=backend, registry_key=action.key)


class ArxCommand(Command):
    """Base command class for Arx II.

    Commands are a thin telnet compatibility layer. They parse text input
    and delegate to :class:`Action` instances. The web path bypasses
    commands entirely and calls ``action.run()`` directly.

    Subclasses set ``action`` and override ``resolve_action_args()`` to
    translate telnet text into keyword arguments for the action.
    """

    # The action this command delegates to. Set by subclass.
    action: Action | None = None
    # What kind of line this command's result is, for the web client's feed
    # (#3856): "look", "item", or None for a plain line. Sent as the ``type``
    # option on the ``text`` frame by ``send_result``; the client's
    # ``classifyText`` sorts by it. Errors are typed by ``func`` regardless.
    feed_kind: str | None = None

    # Help text
    title = ""
    description = ""
    base_ascii_template = "{title}\n\n{syntax}\n\n{description}"

    # Values populated by Evennia's cmdhandler
    caller: Any = None
    cmdname: str | None = None
    raw_cmdname: str | None = None
    args: str | None = None
    cmdset: Any = None
    cmdset_providers: Any = None
    session: Any = None
    account: Any = None
    raw_string: str | None = None
    obj: Any | None = None
    # Where this command's inputs sit in the typed line (#5350). With forms, ``func()`` reads
    # the line through ``commands.syntax.forms.parse_line`` and dispatches the action the
    # rule picks, and help prints the usage lines generated from them. Flags are switches, so
    # a command with forms takes switches whether or not it sets ``takes_switches``.
    forms: ClassVar[tuple[Form, ...]] = ()
    # A command that reads ``self.switches`` sets this. Every other command gets its
    # typed line untouched: dropping an unread switch would turn ``retire/x`` into a
    # bare ``retire``, and ``CMD_NOMATCH`` receives the whole unmatched line as ``args``.
    takes_switches: ClassVar[bool] = False
    # Set by ``parse()``; the empty default covers a command built and run by hand.
    switches: Sequence[str] = ()

    def parse(self) -> None:
        """Split typed switches off the arguments: ``market/finish 12``.

        Evennia's base ``Command.parse`` does nothing; only its ``MuxCommand`` reads
        switches. Without this, ``self.switches`` was never set on a typed command and
        ``/finish`` stayed at the front of ``self.args``.
        """
        if self.takes_switches or self.forms:
            self.switches, self.args = split_switches(self.args or "")

    def msg(self, *args: object, **kwargs: Any) -> None:
        """Send a message to the caller.

        Keywords pass straight through to Evennia's ``msg``: structured frames
        (``command_error={...}``) and plain options (``type="look"``, #3856)
        alike, so the annotation is ``Any`` rather than the dict-only ``Kwargs``.
        """
        self.caller.msg(*args, **kwargs)

    def resolve_action_args(self) -> dict[str, Any]:
        """Parse telnet text into kwargs for ``action.run()``.

        Override in subclasses that need to resolve targets or parse text
        from the command arguments.

        Returns:
            Keyword arguments to pass to the action.

        Raises:
            CommandError: If the input cannot be parsed.
        """
        return {}

    def require_args(self, empty_msg: str) -> str:
        """Return stripped ``self.args``; raise ``CommandError`` if blank."""
        args = (self.args or "").strip()
        if not args:
            raise CommandError(empty_msg)
        return args

    def search_or_raise(
        self,
        name: str,
        *,
        location: object | None = None,
        not_found_msg: str | None = None,
        global_search: bool = False,
    ) -> Any:
        """Search for ``name`` near the caller; raise ``CommandError`` if not found.

        Args:
            name: The text to search for.
            location: Restrict search to this object's contents
                (default: caller's room).
            not_found_msg: Override the default
                ``"Could not find '<name>'."`` message.
            global_search: Search the whole game, not just near the caller (the
                verbs that name someone who need not be present).
        """
        # Quiet: Evennia's own search would tell the player "Could not find ..." and
        # then the raised error would say it again (#3657 tranche 8). One match is
        # the target; none, and several, are this command's own error.
        # The flag rides along only when asked for, so every local lookup's call shape
        # (which the kept unit tests pin) is unchanged.
        reach = {"global_search": True} if global_search else {}
        matches = self.caller.search(name, location=location, quiet=True, **reach)
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise CommandError(not_found_msg or f"Could not find '{name}'.")
        # Several: the numbered list Evennia's own search words (numbered within each
        # display name, which is what its `2-lantern` narrowing reads), raised as this
        # command's error so the web client can place it; an untyped line is lost there.
        lines = [f"More than one match for '{name}' (please narrow target):"]
        seen: dict[str, int] = {}
        for match in matches:
            label = match.get_display_name(self.caller)
            seen[label] = seen.get(label, 0) + 1
            lines.append(f" {seen[label]}-{label}")
        raise CommandError("\n".join(lines))

    def resolve_by_name_or_id(
        self,
        model: type[Any],
        value: str,
        *,
        field: str = "name",
        not_found_msg: str | None = None,
        **extra_filters: Any,
    ) -> Any:
        """Resolve a model instance by name (iexact) or pk (numeric fallback).

        Tries iexact name match first; falls back to pk when value is purely
        numeric. extra_filters scope the queryset (e.g. owner=sheet).
        Raises CommandError if no instance is found.
        """
        qs = model.objects.filter(**extra_filters)
        if value.isdigit():
            instance = qs.filter(pk=int(value)).first()
        else:
            instance = qs.filter(**{f"{field}__iexact": value}).first()
        if instance is None:
            raise CommandError(not_found_msg or f"Could not find '{value}'.")
        return instance

    def parse_two_args(
        self,
        connector: str,
        *,
        empty_msg: str,
        usage_msg: str,
        text: str | None = None,
    ) -> tuple[str, str]:
        """Parse ``"a <connector> b"`` from ``self.args``.

        Returns:
            ``(a, b)`` as stripped strings.

        Raises:
            CommandError: If args are blank (with ``empty_msg``) or do not
                match the expected ``a <connector> b`` shape (with
                ``usage_msg``).
        """
        # ``text`` is for commands that take a subverb first (``org invite <a>
        # in <b>``): ``self.args`` still carries the subverb, so parsing it
        # searched for a character named "invite Hobb" (#3657 tranche 2).
        args = self.require_args(empty_msg) if text is None else text.strip()
        if not args:
            raise CommandError(empty_msg)
        match = re.match(
            rf"^(.+?)\s+{re.escape(connector)}\s+(.+)$",
            args,
            flags=re.IGNORECASE,
        )
        if not match:
            raise CommandError(usage_msg)
        return match.group(1).strip(), match.group(2).strip()

    def func(self) -> None:
        """Execute the command; surface ``CommandError`` as a player message."""
        try:
            self._execute()
        except CommandError as err:
            # Typed ``error`` (#3856) so the web client renders it as a red note
            # in the column instead of an untyped line it cannot place; the
            # structured ``command_error`` frame stays for the toast path.
            self.msg((str(err), {"type": "error"}))
            self.msg(command_error={"error": str(err), "command": self.raw_string or ""})

    def _execute(self) -> None:
        """Run the command.

        Default: resolve args and run ``self.action``. Override in ``action=None``
        subclasses; raise :class:`~commands.exceptions.CommandError` for errors.
        """
        if self.forms:
            self._run_forms()
            return
        if self.action is None:
            msg = "This command is not available."
            raise CommandError(msg)
        kwargs = self.resolve_action_args()
        result = self.action.run(actor=self.caller, **kwargs)
        if result.message:
            self.send_result(result.message, failed=not result.success)

    def parse_forms(self) -> tuple[ActionRef, dict[str, Any]]:
        """The dispatch reference and resolved kwargs the typed line reaches, by the forms.

        Raises:
            CommandError: With the refusal line, when the line matches no form or its
                inputs are refused.
        """
        try:
            parsed = parse_line(self.caller, self, self.args or "", self.switches)
        except InputRefused as refused:
            raise CommandError(refused.user_message) from refused
        return action_ref(parsed.action), parsed.kwargs

    def _run_forms(self) -> None:
        """Parse the line against the forms, dispatch it and report the result."""
        ref, kwargs = self.parse_forms()
        try:
            result = dispatch_player_action(self.caller, ref, kwargs, from_telnet=True)
        except ActionDispatchError as err:
            raise CommandError(err.user_message) from err
        self._report_form_result(result)

    def _report_form_result(self, result: DispatchResult) -> None:
        """Send what a dispatched form action did. A failed result is typed as an error."""
        if result.deferred:
            self.msg(READY_FOR_ROUND_LINE)
        elif isinstance(result.detail, ActionResult):
            if result.detail.message:
                self.send_result(result.detail.message, failed=not result.detail.success)
        elif isinstance(result.detail, ChallengeResolutionResult):
            message, _ = extract_dispatch_message_data(result.detail)
            if message:
                self.msg(message)

    def send_result(self, message: str, *, failed: bool = False) -> None:
        """Send a result line, typed by ``feed_kind`` when the command declares one.

        The option rides in Evennia's tuple form, ``(text, {"type": kind})``: the
        session handler turns that dict into the ``text`` frame's kwargs, which
        is where the web client reads ``kwargs.type`` (#3856). A sibling keyword
        (``msg(text, type=kind)``) is NOT the same thing: the handler emits every
        top-level keyword as its own command, so it leaves as a separate frame
        the client cannot attach to the line. Evennia's own arrival and departure
        announcements use this tuple form (``{"type": "move"}``). Telnet ignores
        it. A command with no kind sends the plain line it always did.

        A failed result is typed ``error`` whatever the command's kind, the same
        as a ``CommandError``: "Could not find 'x'." must read identically whether
        the target is absent (a ``CommandError``) or concealed (a failed look
        result), or the note's styling would tell a looker that something hidden
        is there. Every "Pose what?"-style refusal lands in the same place too.
        """
        if failed:
            self.msg((message, {"type": "error"}))
        elif self.feed_kind is None:
            self.msg(message)
        else:
            self.msg((message, {"type": self.feed_kind}))

    def get_help(
        self,
        caller: Any,
        cmdset: Any,
        mode: HelpFileViewMode = HelpFileViewMode.TEXT,
    ) -> str:
        """Return help text for this command."""
        title = self.title or self.key
        if self.forms:
            # The usage is generated from the forms, so a hand-written ``Usage:`` block in the
            # docstring is left out; the rest of the description is kept as written.
            return self.base_ascii_template.format(
                title=title,
                syntax="\n".join(usage_lines(type(self))),
                description=description_without_usage(self.description or self.__doc__),
            )
        description = self.description or (self.__doc__ or "").strip()
        return self.base_ascii_template.format(
            title=title,
            syntax=self.key,
            description=description,
        )

    def to_payload(self, context: str | None = None) -> dict[str, Any]:
        """Serialize command metadata for the frontend.

        Builds a payload from the action's metadata when available.
        """
        aliases = sorted(self.aliases) if self.aliases else []
        descriptors: list[FrontendDescriptor] = []

        if self.action is not None:
            descriptors.append(
                FrontendDescriptor(
                    action=self.action.key,
                    prompt=self.key,
                    params_schema={},
                    icon=self.action.icon,
                ),
            )

        descriptor = CommandDescriptor(
            key=self.key,
            aliases=aliases,
            dispatchers=[],
            descriptors=descriptors,
        )
        return descriptor.to_dict()


class DispatchCommand(ArxCommand):
    """Telnet base for commands that route through the player-action dispatcher.

    Unlike :class:`ArxCommand` (which calls ``action.run()`` directly — the
    REGISTRY path), this builds an :class:`~actions.types.ActionRef` and calls
    ``dispatch_player_action()``, the same seam the web frontend uses. That lets
    a telnet command ride the CHALLENGE/COMBAT backends (round-gated
    declarations) with no per-domain refactor. Subclasses override
    :meth:`resolve_action_ref` and :meth:`resolve_action_args`.
    """

    def resolve_action_ref(self) -> ActionRef:
        """Build the typed dispatch reference. Override in subclasses."""
        raise NotImplementedError

    def func(self) -> None:
        """Execute the command by routing through the player-action dispatcher."""
        try:
            if self.forms:
                self._run_forms()
                return
            ref = self.resolve_action_ref()
            kwargs = self.resolve_action_args()
            result = dispatch_player_action(self.caller, ref, kwargs, from_telnet=True)
        except ActionDispatchError as err:
            self.msg(err.user_message)
            return
        except CommandError as err:
            self.msg(str(err))
            self.msg(
                command_error={"error": str(err), "command": self.raw_string or ""},
            )
            return
        self._report_dispatch_result(result)

    def _report_dispatch_result(self, result: DispatchResult) -> None:
        """Send a user-facing confirmation for the dispatched action."""
        if result.deferred:
            self.msg(READY_FOR_ROUND_LINE)
            return
        if isinstance(result.detail, (ActionResult, ChallengeResolutionResult)):
            message, _ = extract_dispatch_message_data(result.detail)
            if message:
                self.msg(message)

"""The journey harness (#3657): drive the game the way a player does.

A journey test proves a story a player or staff member lives through, on the
seams they reach it by: a typed line through the real command handler, a web
action through ``dispatch_player_action``, a REST call through ``api_as``.
It asserts what the game told the player, not only what the database holds
(the ``running-tests`` rule: never assume player omniscience).

Why this exists: before it, every telnet "e2e" test built a ``Cmd`` by hand,
set ``caller.msg = MagicMock()`` and called ``.func()``. That skips the command
handler (cmdset membership, the switch split, ``parse``), which is how an
``ArxCommand`` that never parsed its ``/switches`` stayed green on ``main``
(#4352). ``JourneyCase.telnet`` goes through ``execute_cmd`` instead, so the
line a player types is the line the test types.

Journeys are PostgreSQL-only by construction (ruled 2026-10-15): they cross
the partitioned ``Interaction`` table and the materialized views the SQLite
tier does not build. ``@tag("postgres")`` on the base class is inherited.

    class ASayJourney(JourneyCase):
        def test_a_greeting_reaches_the_room(self):
            room = self.make_room("The Lantern")
            ysmay = self.make_player("Ysmay", room=room)
            hobb = self.make_player("Hobb", room=room)
            self.watch(hobb)
            told = self.telnet(ysmay, 'say Good evening.')
            self.assertIn('You say "Good evening."', told)
            self.assertTold(hobb, 'Ysmay says "Good evening."')

A journey that drives the admin extends ``AdminJourneyCase``: staff are signed in,
and ``change_post(url)`` gives the page's form as a browser would post it untouched.
``untouched_post`` and ``untouched_fields`` build the same post for a page or a
formset the test fetched itself; ``sign_in_staff`` signs staff in on any journey.
``form_fields``, ``new_row_fields`` and ``template_fields`` read the same post out of a page's
HTML, for a staff page that is not one of Django's own change forms
(``integration_tests.builder_pages``).
``shown_rows`` and ``assertNotShownRow`` read the interaction rows pushed to a browser.
"""

from __future__ import annotations

from html.parser import HTMLParser
import re
import sys
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, create_autospec, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, tag
from twisted.python.failure import Failure

from actions.constants import ActionBackend
from actions.types import ActionRef
from commands.tests.message_capture import message_text
from evennia_extensions.factories import CharacterFactory, RoomFactory
from web.api.test_helpers import ApiClientMixin
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.seeds.modifier_values import seed_anima_cost_multipliers

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.forms import BoundField
    from django.test.client import _MonkeyPatchedWSGIResponse
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from actions.types import DispatchResult


class Mailbox:
    """Everything ``msg`` sent to one object, as text and as the raw calls.

    Stands in for the object's ``msg`` for the life of the test (an instance
    attribute shadows the typeclass method; ``JourneyCase`` removes it again).
    ``lines`` holds the text of each call, whatever shape it came in: a bare
    string or Evennia's ``(text, {"type": kind})`` tuple. ``calls`` keeps the
    keyword frames too (``command_error={...}``), for a test that asserts one.
    """

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, text: object = None, *args: Any, **kwargs: Any) -> None:
        self.calls.append(((text, *args), kwargs))
        if text is not None:
            self.lines.append(message_text(text))

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def rows(self) -> list[str]:
        """The ``content`` of each interaction row pushed to the object's browser
        (``msg(interaction=...)``), which carries no plain text of its own."""
        return [
            kwargs["interaction"][1]["content"]
            for _args, kwargs in self.calls
            if "interaction" in kwargs
        ]


def untouched_fields(bound_fields: Iterable[BoundField]) -> dict[str, str | list[str]]:
    """What a browser posts for these bound fields untouched; unchecked boxes are left out."""
    data: dict[str, str | list[str]] = {}
    for bound in bound_fields:
        value = bound.value()
        if isinstance(value, bool):
            if value:
                data[bound.html_name] = "on"
        elif isinstance(value, (list, tuple)):
            data[bound.html_name] = [str(item) for item in value]
        else:
            data[bound.html_name] = "" if value is None else str(value)
    return data


def untouched_post(page: _MonkeyPatchedWSGIResponse) -> dict[str, str | list[str]]:
    """What a browser posts for an admin form page with nothing edited.

    ``page`` is the test client's response for an admin add or change page: the main
    form, then each inline formset's management form and its rows.
    """
    data = untouched_fields(page.context["adminform"].form)
    for inline in page.context["inline_admin_formsets"]:
        formset = inline.formset
        data.update(untouched_fields(formset.management_form))
        for form in formset.forms:
            data.update(untouched_fields(form))
    return data


class _FormFields(HTMLParser):
    """Collects what a browser would post from one form, and what the page's "+ Add" buttons
    would clone out of its ``<template>``s. Read through the functions below."""

    def __init__(self, form_id: str | None) -> None:
        super().__init__()
        self.form_id = form_id
        self.found = False
        self.inside = False
        self.templates = 0
        self.fields: dict[str, list[str]] = {}
        self.blank_rows: dict[str, list[str]] = {}
        self._select: dict[str, str] | None = None
        self._options: list[str] = []
        self._first_option: str | None = None
        self._textarea: str | None = None

    def _is_wanted(self, attr: dict[str, str]) -> bool:
        if self.form_id is not None:
            return attr.get("id") == self.form_id
        return attr.get("method", "").lower() == "post" and "action" not in attr

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {key: value or "" for key, value in attrs}
        if tag == "form":
            self.inside = self._is_wanted(attr)
            self.found = self.found or self.inside
        elif tag == "template":
            self.templates += 1
        elif (self.inside or self.templates) and "form" not in attr and "disabled" not in attr:
            self._start_field(tag, attr)

    @property
    def _posted(self) -> dict[str, list[str]]:
        return self.blank_rows if self.templates else self.fields

    def _start_field(self, tag: str, attr: dict[str, str]) -> None:
        name = attr.get("name", "")
        if tag == "option" and self._select is not None:
            value = attr.get("value", "")
            if self._first_option is None:
                self._first_option = value
            if "selected" in attr:
                self._options.append(value)
        elif not name:
            return
        elif tag == "input":
            self._input(name, attr)
        elif tag == "select":
            self._select, self._options, self._first_option = attr, [], None
        elif tag == "textarea":
            self._textarea = name
            self._posted.setdefault(name, []).append("")

    def _input(self, name: str, attr: dict[str, str]) -> None:
        kind = attr.get("type", "text")
        if kind in ("checkbox", "radio"):
            if "checked" in attr:
                self._posted.setdefault(name, []).append(attr.get("value") or "on")
        elif kind not in ("submit", "button", "reset", "image", "file"):
            self._posted.setdefault(name, []).append(attr.get("value", ""))

    def handle_data(self, data: str) -> None:
        if self._textarea is not None:
            self._posted[self._textarea][-1] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self.inside = False
        elif tag == "template":
            self.templates -= 1
        elif tag == "select" and self._select is not None:
            chosen = self._options
            if not chosen and "multiple" not in self._select and self._first_option is not None:
                chosen = [self._first_option]
            if chosen:
                self._posted.setdefault(self._select["name"], []).extend(chosen)
            self._select = None
        elif tag == "textarea" and self._textarea is not None:
            # HTML drops one newline right after the opening tag; Django always writes one.
            values = self._posted[self._textarea]
            values[-1] = values[-1].removeprefix("\n")
            self._textarea = None


def form_fields(html: str, form_id: str | None = None) -> dict[str, list[str]]:
    """What a browser posts from one form of a rendered page with nothing edited.

    The form is the one with ``form_id``, or with none given the page's own form: the one
    that posts back to the page it is on. A field in a ``<template>``, a disabled field and
    a field that names another form (``form="..."``) are left out, as a browser does.
    """
    parser = _FormFields(form_id)
    parser.feed(html)
    if not parser.found:
        msg = f"the page has no form {form_id!r}" if form_id else "the page has no form of its own"
        raise AssertionError(msg)
    return parser.fields


def new_row_fields(html: str, prefix: str, index: int) -> dict[str, list[str]]:
    """What the row a page's "+ Add" button clones for the formset ``prefix`` would post."""
    parser = _FormFields(None)
    parser.feed(html)
    blank = f"{prefix}-__prefix__-"
    row = {
        f"{prefix}-{index}-{name.removeprefix(blank)}": list(values)
        for name, values in parser.blank_rows.items()
        if name.startswith(blank)
    }
    if not row:
        msg = f"the page has no blank row to add for {prefix!r}"
        raise AssertionError(msg)
    return row


def template_fields(html: str, template_id: str, *swaps: tuple[str, str]) -> dict[str, list[str]]:
    """What the fields a page's script clones from its ``<template id=template_id>`` would post.

    ``swaps`` are the script's own placeholder replacements, applied in order. Raises for a
    template the page does not draw, or one with no fields.
    """
    found = re.search(rf'<template id="{re.escape(template_id)}">(.*?)</template>', html, re.DOTALL)
    if not found:
        msg = f"the page has no template {template_id!r}"
        raise AssertionError(msg)
    body = found.group(1)
    for placeholder, value in swaps:
        body = body.replace(placeholder, value)
    parser = _FormFields(None)
    parser.feed(f"<template>{body}</template>")
    if not parser.blank_rows:
        msg = f"the template {template_id!r} has no fields"
        raise AssertionError(msg)
    return parser.blank_rows


@tag("postgres")
class JourneyCase(ApiClientMixin, TestCase):
    """Base class for journey tests. See the module docstring for the shape.

    The REST seam, ``api_as(character)`` and ``api(account)``, comes from ``ApiClientMixin``.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # A cast's anima cost is its base times the multiplier at the gap of intensity over
        # control (#5424), so every journey plays under the game's seeded table. Seeded once
        # for the class; a subclass that defines its own ``setUpTestData`` calls ``super()``.
        seed_anima_cost_multipliers()

    def setUp(self) -> None:
        super().setUp()
        self._mailboxes: dict[int, Mailbox] = {}
        self._account_sessions: dict[int, list[MagicMock]] = {}

    # No tearDown of its own: the rooms and characters a journey builds are
    # rolled back with the test, and the test runner empties Evennia's
    # identity map after every test, forced (``core.testing``), so the
    # character that typed a line (the handler sets ``ndb.last_cmd`` on it)
    # cannot be handed to the next test as a dead ``DEFAULT_HOME`` (#4360).

    def sign_in_staff(self, username: str = "warden") -> None:
        """Create a staff superuser and sign the test client in as them."""
        staff = get_user_model().objects.create_user(
            username=username,
            password="pw",  # noqa: S106 - a throwaway password for a test account
            is_staff=True,
            is_superuser=True,
        )
        self.client.force_login(staff)

    # -- building the world ---------------------------------------------------

    @staticmethod
    def make_room(name: str = "A Quiet Room") -> ObjectDB:
        """A room of the game's own Room typeclass."""
        return RoomFactory(db_key=name)

    @staticmethod
    def make_player(name: str, *, room: ObjectDB) -> ObjectDB:
        """A played character standing in ``room``: a sheet, a roster entry, an
        open tenure, and the tenure's account on the character, the way a
        logged-in puppet has one. ``character.db_account`` is the account."""
        character = CharacterFactory(db_key=name, location=room)
        CharacterSheetFactory(character=character)
        entry = RosterEntryFactory(character_sheet__character=character)
        tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
        character.db_account = tenure.player_data.account
        character.save()
        # Login and ``@ic`` leave the puppet as the account's durable selection, which is
        # how a web read learns who the account is on (#3412, #4413).
        set_selected_entry(tenure.player_data, entry)
        return character

    @staticmethod
    def account_of(character: ObjectDB) -> AccountDB:
        """The account playing ``character`` (set by ``make_player``)."""
        return character.db_account

    def seed_social_engagement(self) -> None:
        """Seed the kudos category an accepted scene action awards, and reset its memo.

        The Postgres tier seeds ``social_engagement`` (``world/progression/seeds.py``);
        the SQLite fast tier does not. ``_get_social_engagement_category`` memoizes the
        row at module level, so the memo is cleared now and again after the test.
        """
        from world.progression.seeds import (  # noqa: PLC0415
            seed_social_engagement_kudos_category,
        )
        from world.scenes import action_services  # noqa: PLC0415

        seed_social_engagement_kudos_category()
        action_services._SOCIAL_ENGAGEMENT_CATEGORY = None  # noqa: SLF001
        self.addCleanup(setattr, action_services, "_SOCIAL_ENGAGEMENT_CATEGORY", None)

    def only_task(self, task_key: str) -> None:
        """Switch off every scheduled task but one, so a tick (``run_due_tasks``) runs that one."""
        from world.game_clock.models import ScheduledTaskRecord  # noqa: PLC0415
        from world.game_clock.task_registry import (  # noqa: PLC0415
            clear_registry,
            get_registered_tasks,
        )
        from world.game_clock.tasks import register_all_tasks  # noqa: PLC0415

        clear_registry()
        self.addCleanup(clear_registry)
        register_all_tasks()
        for task in get_registered_tasks():
            ScheduledTaskRecord.objects.create(
                task_key=task.task_key, enabled=task.task_key == task_key
            )

    # -- what the game told whom ----------------------------------------------

    def watch(self, *objects: ObjectDB) -> None:
        """Record every ``msg`` these objects receive from now on.

        ``telnet`` watches its caller on its own; call this for the onlookers
        whose lines the journey asserts (the other characters in the room).
        """
        for obj in objects:
            if obj.pk in self._mailboxes:
                continue
            box = Mailbox()
            obj.msg = box
            self._mailboxes[obj.pk] = box
            self.addCleanup(self._unwatch, obj)

    @staticmethod
    def _unwatch(obj: ObjectDB) -> None:
        # Idmapper shares the instance across tests in a class; drop the shadow.
        if "msg" in obj.__dict__:
            del obj.msg

    def mailbox(self, obj: ObjectDB) -> Mailbox:
        """The recorder for ``obj`` (watching it first if needed)."""
        self.watch(obj)
        return self._mailboxes[obj.pk]

    def said(self, obj: ObjectDB) -> str:
        """Everything the game has told ``obj`` so far in this test."""
        return self.mailbox(obj).text

    def shown_rows(self, obj: ObjectDB, needle: str) -> list[str]:
        """The interaction rows pushed to ``obj``'s browser that contain ``needle``."""
        return [row for row in self.mailbox(obj).rows if needle in row]

    def assertTold(self, obj: ObjectDB, needle: str) -> None:  # noqa: N802 - unittest style
        """``obj`` was told a line containing ``needle``."""
        told = self.said(obj)
        if needle not in told:
            self.fail(f"{obj.key} was never told {needle!r}. Told:\n{told}")

    def assertShownRow(self, obj: ObjectDB, needle: str) -> None:  # noqa: N802
        """``obj``'s browser was pushed an interaction row containing ``needle``.

        A line the web reads as a pushed row reaches telnet as text only on a
        telnet session (``send_text_to_non_web``); a journey character has no
        session, so the row is what it was shown.
        """
        rows = self.mailbox(obj).rows
        if not any(needle in row for row in rows):
            self.fail(f"{obj.key} was never pushed a row with {needle!r}. Rows:\n{rows}")

    def assertNotShownRow(self, obj: ObjectDB, needle: str) -> None:  # noqa: N802
        """``obj``'s browser was pushed no interaction row containing ``needle``."""
        rows = self.shown_rows(obj, needle)
        if rows:
            self.fail(f"{obj.key} was pushed a row with {needle!r}. Rows:\n{rows}")

    def connect_telnet(self, character: ObjectDB) -> None:
        """Give ``character`` one bare telnet session, as a telnet player has.

        A journey character has no session, so a line the game sends only to
        non-web sessions (``non_web_sessions``) never reaches it. With this, such
        a line lands in ``said`` beside everything else the character was told.
        """
        session = MagicMock(protocol_key="telnet")
        sessions_patch = patch.object(character.sessions, "all", return_value=[session])
        sessions_patch.start()
        self.addCleanup(sessions_patch.stop)

    def connect_session(self, account: AccountDB, protocol_key: str = "websocket") -> MagicMock:
        """Give ``account`` one more session of ``protocol_key``, puppeting nothing.

        For what the game pushes to an account's sessions rather than to a
        character (``account.sessions.all()``): channel lines and frames. A
        ``"websocket"`` session is a browser tab, ``"telnet"`` a MUD client. Read
        what it was sent with ``session_frames``. ``AccountSessionHandler.all`` is
        patched on the class and answers by the handler's account pk, so it holds
        whichever Python instance of the account the game reaches, and an account
        and a character sharing a pk never collide the way ``watch`` would.
        """
        from evennia.accounts.accounts import AccountSessionHandler  # noqa: PLC0415
        from evennia.server.serversession import ServerSession  # noqa: PLC0415

        if not self._account_sessions:
            sessions_by_account = self._account_sessions

            def all_sessions(handler: AccountSessionHandler) -> list[ServerSession]:
                return list(sessions_by_account.get(handler.account.pk, []))

            sessions_patch = patch.object(
                AccountSessionHandler, "all", autospec=True, side_effect=all_sessions
            )
            sessions_patch.start()
            self.addCleanup(sessions_patch.stop)
        session = create_autospec(ServerSession, instance=True)
        session.protocol_key = protocol_key
        session.protocol_flags = {"ENCODING": "utf-8"}
        session.puppet = None  # signed in, puppeting nothing
        self._account_sessions.setdefault(account.pk, []).append(session)
        return session

    @staticmethod
    def session_frames(session: MagicMock, kind: str) -> list[tuple[list[Any], dict[str, Any]]]:
        """What ``session`` was sent under message type ``kind`` (``"text"``,
        ``"channel_message"``, ...), in order, as ``(args, kwargs)`` in the form the
        Server puts on the wire (``ServerSessionHandler.clean_senddata``), which is
        what the Portal hands the client."""
        from evennia.server.sessionhandler import ServerSessionHandler  # noqa: PLC0415

        wire = ServerSessionHandler()
        frames = []
        for call in session.msg.call_args_list:
            cleaned = wire.clean_senddata(session, dict(call.kwargs))
            if kind in cleaned:
                args, kwargs = cleaned[kind]
                frames.append((list(args), dict(kwargs)))
        return frames

    def assertNotTold(self, obj: ObjectDB, needle: str) -> None:  # noqa: N802
        """``obj`` was told nothing containing ``needle``."""
        told = self.said(obj)
        if needle in told:
            self.fail(f"{obj.key} was told {needle!r}. Told:\n{told}")

    # -- the seams a player reaches the game by -------------------------------

    def telnet(self, character: ObjectDB, line: str) -> str:
        """Type ``line`` as ``character`` through the real command handler.

        Returns the text the game sent ``character`` during this one command;
        ``said`` keeps the whole conversation. Cmdset membership, the alias
        match, ``parse`` and the switch split are all on the path, so a line
        that would fail a player fails here. A command that raises fails the
        test with its own exception: the handler would log the traceback and
        tell the player "there was an error", which a test must never pass.
        """
        box = self.mailbox(character)
        start = len(box.lines)
        trapped: list[BaseException] = []

        def record_error(*_args: object, **_kwargs: object) -> None:
            # Called inside the handler's ``except`` block, so the exception is live.
            exc = sys.exc_info()[1]
            if exc is not None:
                trapped.append(exc)

        with patch("evennia.commands.cmdhandler._msg_err", record_error):
            deferred = character.execute_cmd(line)
        if trapped:
            raise trapped[0]
        # The handler is a Twisted inlineCallbacks generator. With no reactor it
        # runs to the end synchronously; a failure of the handler itself lands
        # on the Deferred instead of propagating, so it is raised here.
        failures: list[Failure] = []
        deferred.addErrback(failures.append)
        if failures:
            failures[0].raiseException()
        if not deferred.called:
            self.fail(f"{line!r} did not finish synchronously (the handler yielded a wait)")
        return "\n".join(box.lines[start:])

    @staticmethod
    def web(character: ObjectDB, key: str, **kwargs: Any) -> DispatchResult:
        """Run the keyed registry action as the web client does, through
        ``dispatch_player_action`` (the seam every web action converges on)."""
        from actions.player_interface import dispatch_player_action  # noqa: PLC0415

        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key=key)
        return dispatch_player_action(character, ref, dict(kwargs))


class ComesAndGoes(JourneyCase):
    """How a player arrives at and leaves the game, through the hooks the Server runs."""

    def setUp(self) -> None:
        super().setUp()
        self.windows: dict[int, list[MagicMock]] = {}

    def arrive(self, character: ObjectDB) -> MagicMock:
        """One more connection enters the world as ``character``: a browser tab or a client."""
        session = self.connect_session(character.db_account)
        windows = self.windows.setdefault(character.pk, [])
        if not windows:
            patcher = patch.object(character.sessions, "all", side_effect=lambda: list(windows))
            patcher.start()
            self.addCleanup(patcher.stop)
        character.at_pre_puppet(character.db_account, session=session)
        windows.append(session)
        with self.captureOnCommitCallbacks(execute=True):
            character.at_post_puppet()
        return session

    def leave(self, character: ObjectDB) -> None:
        """The oldest of ``character``'s connections drops, while it is still the account's:
        the Server takes it off the account afterwards."""
        session = self.windows[character.pk].pop(0)
        with self.captureOnCommitCallbacks(execute=True):
            character.at_post_unpuppet(character.db_account, session=session)
        self._account_sessions[character.db_account.pk].remove(session)


class AdminJourneyCase(JourneyCase):
    """A journey with staff signed in to the admin."""

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff()

    def change_post(self, url: str) -> dict[str, str | list[str]]:
        """The admin form at ``url`` as a browser would post it with nothing edited."""
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)  # noqa: PT009 - unittest style
        return untouched_post(page)

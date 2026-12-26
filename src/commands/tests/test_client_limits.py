"""``nick``, ``option`` and ``who`` check what they are given (#5699).

Each line is typed through Evennia's command handler. An account with no character in play is
its own caller, the shape a player has before their first character is approved.
"""

from __future__ import annotations

from time import perf_counter, time
from types import SimpleNamespace
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase, tag
from evennia.typeclasses.attributes import NickHandler as EvenniaNickHandler

from evennia_extensions.factories import AccountFactory, CharacterFactory, RoomProfileFactory
from evennia_extensions.nicks import (
    MAX_MARKERS,
    MAX_NICKS,
    MAX_PATTERN_LENGTH,
    MAX_REPLACEMENT_LENGTH,
)
from server.conf.screen_size import HEIGHT_RANGE, WIDTH_RANGE
from server.conf.serversession import ServerSession
from world.character_sheets.factories import CharacterSheetFactory


def _typed(caller, line: str, *, session: ServerSession | None = None) -> str:
    """Type ``line`` as ``caller`` and return what the game said back."""
    with patch.object(caller, "msg") as msg:
        caller.execute_cmd(line, session=session)
    said = [call.args[0] if call.args else call.kwargs.get("text") for call in msg.call_args_list]
    return "\n".join(line[0] if isinstance(line, tuple) else str(line) for line in said if line)


@tag("regression")
class NickTests(TestCase):
    """What ``nick`` saves, and what a saved nick does to a typed line."""

    def setUp(self) -> None:
        self.ysmay = CharacterFactory(db_key="Ysmay", location=RoomProfileFactory().objectdb)
        self.ysmay.db_account = AccountFactory()
        self.ysmay.save()
        CharacterSheetFactory(character=self.ysmay)

    def _becomes(self, line: str) -> str:
        return self.ysmay.nicks.nickreplace(line, categories=("inputline",))

    def test_the_nicks_in_the_help_work(self) -> None:
        """Regression for #5699. The examples ``help nick`` gives still do what it says."""
        for line in (
            "nick hi = say Hello, I'm Sarah!",
            "nick build $1 $2 = create/drop $1;$2",
            "nick tell $1 $2=page $1=$2",
            "nick tm?$1=page tallman=$1",
        ):
            self.assertIn("mapped to", _typed(self.ysmay, line))
        self.assertEqual(self._becomes("hi"), "say Hello, I'm Sarah!")
        self.assertEqual(self._becomes("build a chair\n"), "create/drop a;chair")
        self.assertEqual(self._becomes("Tell Hobb  meet me at noon"), "page Hobb=meet me at noon")
        self.assertEqual(self._becomes("tm:hello"), "page tallman=hello")
        self.assertEqual(self._becomes("hippo"), "hippo")

    def test_a_brace_in_a_replacement_stays_a_brace(self) -> None:
        """Regression for #5699. A replacement is text: only its $-markers are filled in."""
        _typed(self.ysmay, "nick wave $1 = pose waves {slowly:>3} to $1 {{now}}.")
        self.assertEqual(self._becomes("wave Hobb"), "pose waves {slowly:>3} to Hobb {{now}}.")

    def test_a_nick_past_a_limit_is_refused_and_says_the_limit(self) -> None:
        """Regression for #5699."""
        markers = " ".join(f"${number}" for number in range(1, MAX_MARKERS + 2))
        for line, limit in (
            (f"nick {'a' * (MAX_PATTERN_LENGTH + 1)} = look", str(MAX_PATTERN_LENGTH)),
            (f"nick hum = say {'a' * MAX_REPLACEMENT_LENGTH}", "1,000"),
            (f"nick go {markers} = say {markers}", str(MAX_MARKERS)),
            (f"nick go $1 = say {'$1 ' * (MAX_MARKERS + 1)}", str(MAX_MARKERS)),
            ("nick go $1 $1 = say $1", "$1"),
        ):
            with self.subTest(line=line[:40]):
                self.assertIn(limit, _typed(self.ysmay, line))
                self.assertEqual(self.ysmay.nicks.all(), [])

    def test_a_full_list_takes_no_new_nick_but_still_takes_a_change(self) -> None:
        """Regression for #5699."""
        for number in range(MAX_NICKS):
            self.ysmay.nicks.add(f"go{number}", "look")
        self.assertIn(str(MAX_NICKS), _typed(self.ysmay, "nick onemore = look"))
        self.assertEqual(self._becomes("onemore"), "onemore")
        self.assertIn("updated", _typed(self.ysmay, "nick go1 = inventory"))
        self.assertEqual(self._becomes("go1"), "inventory")

    def test_a_saved_nick_past_a_limit_is_not_used(self) -> None:
        """Regression for #5699. A nick saved before the limits meets the same check."""
        markers = " ".join(f"${number}" for number in range(1, MAX_MARKERS + 2))
        words = " ".join("a" * (MAX_MARKERS + 1))
        EvenniaNickHandler.add(self.ysmay.nicks, f"go {markers}", f"say {markers}")
        self.assertEqual(self._becomes(f"go {words}"), f"go {words}")

    def test_the_largest_nicks_are_fast(self) -> None:
        """Regression for #5699. The largest nicks and the longest line.

        A line is tried on every nick of the character and of its account until one matches,
        so each shape is tried as often as two full lists where none does.
        """
        longest = settings.MAX_CHAR_LIMIT
        room = MAX_PATTERN_LENGTH - len("$1b00")
        for name, pattern, line in (
            ("letters", "$1" + "a" * room, "a" * longest),
            ("spaces", "$1 ", " " * longest),
            ("line ends", "$1", "\n" * (longest - 1) + "a"),
            ("words", "$1 $2 $3 $4 $5 $6 $7 $8 $9 $10 ", "a " * (longest // 2)),
            ("star", "*" + "a" * (room - 2) + "$1", "a" * longest),
            ("wildcards", ("$1" + "? " * (MAX_MARKERS - 1)).ljust(room, "a"), "a " * 3000),
        ):
            with self.subTest(name):
                replacement = " ".join(f"${n}" for n in range(1, 11)) if name == "words" else "$1"
                self.ysmay.nicks.clear()
                self.ysmay.nicks.add(f"{pattern}b00", replacement)
                started = perf_counter()
                for _ in range(2 * MAX_NICKS):
                    self.assertEqual(self._becomes(line), line)
                self.assertLess(perf_counter() - started, 2)


@tag("regression")
class ScreenSizeTests(TestCase):
    """A screen size stays within the range help and tables can be drawn in."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.session = ServerSession()
        handler = SimpleNamespace(
            session_portal_sync=lambda _session: None,
            session_portal_partial_sync=lambda _data: None,
        )
        self.session.init_session("telnet", "127.0.0.1", handler)
        self.session.protocol_flags.update(SCREENWIDTH={0: 78}, SCREENHEIGHT={0: 24})
        self.session.account = self.account
        self.session.logged_in = True

    def _size(self) -> tuple[int, int]:
        return self.session.get_client_size()

    def test_option_keeps_the_size_in_range(self) -> None:
        """Regression for #5699."""
        for name, typed, kept in (
            ("SCREENWIDTH", 120, 120),
            ("screenwidth", WIDTH_RANGE[1] + 1, WIDTH_RANGE[1]),
            ("SCREENWIDTH", 0, WIDTH_RANGE[0]),
            ("SCREENHEIGHT", HEIGHT_RANGE[1] + 1, HEIGHT_RANGE[1]),
        ):
            with self.subTest(name=name, typed=typed):
                said = _typed(self.account, f"option/save {name} = {typed}", session=self.session)
                flag = name.upper()
                self.assertEqual(self.session.protocol_flags[flag], {0: kept})
                self.assertEqual(self.account.db._saved_protocol_flags[flag], {0: kept})
                self.assertIn(str(kept), said)

    def test_a_client_that_reports_its_own_size_is_kept_in_range(self) -> None:
        """Regression for #5699."""
        from evennia.server.sessionhandler import _INPUT_FUNCS

        for name in ("client_options", "hello", "supports_set"):
            with self.subTest(name):
                _INPUT_FUNCS[name](
                    self.session, screenwidth=WIDTH_RANGE[1] + 1, SCREENHEIGHT=HEIGHT_RANGE[1] + 1
                )
                self.assertEqual(self._size(), (WIDTH_RANGE[1], HEIGHT_RANGE[1]))
                self.session.protocol_flags.update(SCREENWIDTH={0: 78}, SCREENHEIGHT={0: 24})

    def test_a_size_that_is_no_number_leaves_the_other_options_alone(self) -> None:
        """Regression for #5699. It raised, and the options sent with it were lost."""
        from evennia.server.sessionhandler import _INPUT_FUNCS

        _INPUT_FUNCS["client_options"](self.session, screenwidth="wide", nocolor=True)
        self.assertEqual(self._size(), (78, 24))
        self.assertTrue(self.session.protocol_flags["NOCOLOR"])

    def test_a_size_saved_or_sent_by_the_portal_is_kept_in_range(self) -> None:
        """Regression for #5699. The saved options of a login, and a telnet window's size."""
        big = {"SCREENWIDTH": {0: WIDTH_RANGE[1] + 1}, "SCREENHEIGHT": {0: HEIGHT_RANGE[1] + 1}}
        self.session.update_flags(**big)
        self.assertEqual(self._size(), (WIDTH_RANGE[1], HEIGHT_RANGE[1]))
        self.session.load_sync_data({"protocol_flags": big})
        self.assertEqual(self._size(), (WIDTH_RANGE[1], HEIGHT_RANGE[1]))


@tag("regression")
class WhoWithNoCharacterTests(TestCase):
    """An account with no character in play reads the list every player reads."""

    def test_who_lists_characters_and_not_accounts(self) -> None:
        """Regression for #5699."""
        reader = AccountFactory(username="reader")
        player = AccountFactory(username="hobbsplayer")
        sheet = CharacterSheetFactory()
        playing = SimpleNamespace(
            puppet=sheet.character,
            account=player,
            logged_in=True,
            cmd_last_visible=time() - 30 * 60,
            conn_time=time() - 3000,
            get_account=lambda: player,
            get_puppet=lambda: sheet.character,
        )
        with patch("evennia.SESSION_HANDLER") as handler:
            handler.get_sessions.return_value = [playing]
            handler.account_count.return_value = 1
            who = _typed(reader, "who")
            doing = _typed(reader, "doing")
        self.assertIn(f"{sheet.primary_persona.display_ic()}|n  |x(idle)|n", who)
        self.assertNotIn("hobbsplayer", who + doing)

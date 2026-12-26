"""The bans staff keep with ``ban``, and the one check every way in asks (#5679).

The list is in ``ServerConfig`` under ``server_bans``, in the shape Evennia gave it. ``ban`` and
``unban`` (``commands/evennia_overrides/moderation.py``) write it through ``add_ban`` and
``remove_ban``. ``is_banned`` is asked on every signed-in web request, so the list is kept in
memory and read again after each of those writes. The web, the game websocket and telnet all
ask inside the Server process, so they share the one copy. A write that goes around the two
functions, from a Django shell or on the admin page for server settings, is seen after the next
``ban`` or ``unban``, or a reload.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from threading import Lock
import time
from typing import TYPE_CHECKING

from evennia.server.models import ServerConfig

from core.testing import register_test_cache_flusher

if TYPE_CHECKING:
    from collections.abc import Iterable

BAN_LIST_KEY = "server_bans"

#: What a banned player reads at every way in. It names neither the reason nor whether an
#: account name or an address was banned.
REFUSED_LINE = "This account is not allowed to sign in."


@dataclass(frozen=True)
class Bans:
    """Some of the stored bans, in the two forms they are asked in."""

    names: frozenset[str]
    addresses: tuple[re.Pattern[str], ...]

    @classmethod
    def from_rows(cls, rows: Iterable[tuple]) -> Bans:
        """Read rows as Evennia stores them: name, address, pattern, date and reason."""
        names: set[str] = set()
        addresses: list[re.Pattern[str]] = []
        for name, _address, address_pattern, *_note in rows:
            if address_pattern:
                addresses.append(address_pattern)
            else:
                # A ban made before #5679 can hold the start of its reason: "ban thomas : two:
                # reasons" was stored as "thomas : two". No account name holds a colon.
                names.add(name.partition(":")[0].strip())
        # "ban : reason" names nobody, and a request with no name must not match it.
        return cls(frozenset(names - {""}), tuple(addresses))

    def cover(self, username: str, address: str | tuple | list | None) -> bool:
        """Whether one of these bans is on this account name or on this address.

        An address is matched whole: Evennia's own check matched the start, so a ban on
        ``203.0.113.7`` also refused ``203.0.113.77``.
        """
        if username.lower().strip() in self.names:
            return True
        if isinstance(address, (tuple, list)):
            address = address[0]
        return bool(address) and any(pattern.fullmatch(address) for pattern in self.addresses)


class _BanList:
    """The list in memory. The lock stops a slow first read from replacing a newer one."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._bans: Bans | None = None

    def bans(self) -> Bans:
        with self._lock:
            if self._bans is None:
                self._bans = self._read()
            return self._bans

    def read_again(self) -> None:
        with self._lock:
            self._bans = self._read()

    def forget(self) -> None:
        with self._lock:
            self._bans = None

    @staticmethod
    def _read() -> Bans:
        return Bans.from_rows(stored_bans())


def stored_bans() -> list[tuple]:
    """The rows in the database, oldest first, as ``unban`` numbers them."""
    return ServerConfig.objects.conf(BAN_LIST_KEY) or []


_ban_list = _BanList()
register_test_cache_flusher(_ban_list.forget)


def is_banned(username: str, address: str | tuple | list | None) -> bool:
    """Whether staff banned this account name, or the address it is coming from."""
    return _ban_list.bans().cover(username, address)


def add_ban(target: str, reason: str, *, by_address: bool) -> Bans:
    """Store a ban on an account name, or on an address pattern, and return that one ban.

    The row has the shape Evennia's ``ban`` gives it, which the list of bans prints.
    """
    pattern = ""
    if by_address:
        pattern = re.compile(target.replace(".", r"\.").replace("*", "[0-9]{1,3}"))
    name, address = ("", target) if by_address else (target.lower(), "")
    row = (name, address, pattern, time.ctime(), reason)
    ServerConfig.objects.conf(BAN_LIST_KEY, [*stored_bans(), row])
    _ban_list.read_again()
    return Bans.from_rows([row])


def remove_ban(row: tuple) -> None:
    """Take one row off the list as it is now, which can have changed since it was shown."""
    ServerConfig.objects.conf(BAN_LIST_KEY, [kept for kept in stored_bans() if kept != row])
    _ban_list.read_again()

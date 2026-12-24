"""The bans staff keep with ``ban``, and the one check every way in asks (#5679).

Evennia stores the list in ``ServerConfig`` under ``server_bans``. ``ban`` and ``unban`` are
its only writers (``commands/evennia_overrides/moderation.py``). ``is_banned`` is asked on
every signed-in web request, so the list is kept in memory and read again when one of those
commands writes it. The web, the game websocket and telnet all ask inside the Server process,
so they share the one copy. A write from another process, such as a Django shell, is seen
after the next ``ban`` or ``unban``, or a reload.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from threading import Lock

from evennia.server.models import ServerConfig

from core.testing import register_test_cache_flusher

BAN_LIST_KEY = "server_bans"

#: What a banned player reads at every way in. It names neither the reason nor whether an
#: account name or an address was banned.
REFUSED_LINE = "This account is not allowed to sign in."


@dataclass(frozen=True)
class _Bans:
    """The stored list in the two forms it is asked in."""

    names: frozenset[str]
    addresses: tuple[re.Pattern[str], ...]


class _BanList:
    """The list in memory. The lock stops a slow first read from replacing a newer one."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._bans: _Bans | None = None

    def bans(self) -> _Bans:
        with self._lock:
            if self._bans is None:
                self._bans = self._read()
            return self._bans

    def read_again(self) -> bool:
        with self._lock:
            before, self._bans = self._bans, self._read()
            return self._bans != before

    def forget(self) -> None:
        with self._lock:
            self._bans = None

    @staticmethod
    def _read() -> _Bans:
        names: set[str] = set()
        addresses: list[re.Pattern[str]] = []
        rows = ServerConfig.objects.conf(BAN_LIST_KEY) or []
        for name, _address, address_pattern, *_note in rows:
            if address_pattern:
                addresses.append(address_pattern)
            else:
                # A ban made before #5679 can hold the start of its reason: "ban thomas : two:
                # reasons" was stored as "thomas : two". No account name holds a colon.
                names.add(name.partition(":")[0].strip())
        # "ban : reason" names nobody, and a request with no name must not match it.
        return _Bans(frozenset(names - {""}), tuple(addresses))


_ban_list = _BanList()
register_test_cache_flusher(_ban_list.forget)


def is_banned(username: str, address: str | tuple | list | None) -> bool:
    """Whether staff banned this account name, or the address it is coming from.

    An address is matched whole: Evennia's own check matched the start, so a ban on
    ``203.0.113.7`` also refused ``203.0.113.77``.
    """
    bans = _ban_list.bans()
    if username.lower().strip() in bans.names:
        return True
    if isinstance(address, (tuple, list)):
        address = address[0]
    return bool(address) and any(pattern.fullmatch(address) for pattern in bans.addresses)


def reread_bans() -> bool:
    """Take up what ``ban`` or ``unban`` just wrote. True when the list is not what it was."""
    return _ban_list.read_again()

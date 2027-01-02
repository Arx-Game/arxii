"""A typed name matches a stored one whatever its accents: "elodie" is Élodie (#6285).

``plain`` is the comparison for names in hand. ``plain_iexact`` and ``plain_icontains`` are the
same comparison as database lookups, and work wherever a field lookup is written (a filter, a
``lookup_expr``, a ``search_fields`` entry). Where both an Elodie and an Élodie could answer,
``called`` and ``rows_called`` prefer the one spelled as typed.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
import re
import string
from typing import Any
import unicodedata

from django.core.exceptions import EmptyResultSet
from django.db.models import CharField, Lookup, QuerySet
from django.db.models.lookups import IRegex

#: No name column is longer, so a longer typed text names nobody.
_LONGEST_NAME = 255

#: A Latin letter and the marks on it, once the two are taken apart.
_ACCENTS = re.compile(r"([a-z])[\u0300-\u036f]+")


def plain(name: str) -> str:
    """``name`` in lower case, its Latin letters without accents. A composed name keeps its length.

    The marks of other scripts stay: in them a mark makes another letter, as in Cyrillic й.
    """
    parts = _ACCENTS.sub(r"\1", unicodedata.normalize("NFD", name.lower()))
    return unicodedata.normalize("NFC", parts)


#: How a typed name is compared: as it is written first, then without accents.
SPELLINGS: tuple[Callable[[str], str], ...] = (str.lower, plain)
#: The same two, as database lookups.
NAME_LOOKUPS = ("iexact", "plain_iexact")


def _accented_forms() -> dict[str, str]:
    """Every Latin letter and the accented forms of it, in both cases."""
    forms: dict[str, str] = defaultdict(str)
    for code in (*range(0x00C0, 0x0250), *range(0x1E00, 0x1F00)):
        letter = plain(chr(code))
        if letter in string.ascii_lowercase:
            forms[letter] += chr(code)
    return dict(forms)


_ACCENTED = _accented_forms()


def _pattern(typed: str) -> str:
    """A regular expression for ``typed`` in which each letter accepts its accented forms."""
    return "".join(
        f"[{ch}{_ACCENTED[ch]}]" if ch in _ACCENTED else re.escape(ch) for ch in plain(typed)
    )


class _PlainLookup(Lookup):
    """``arxii_plain_name`` on both sides, the expression the name indexes are built on.

    The function is in ``world/scenes/sql/plain_names_forward.sql``. SQLite, the fast test
    tier, has no such function and matches a regular expression instead.
    """

    sql: str
    regex: str

    def _typed(self) -> str:
        if len(self.rhs) > _LONGEST_NAME:
            raise EmptyResultSet
        return unicodedata.normalize("NFC", self.rhs)

    def as_sql(self, compiler: Any, connection: Any) -> tuple[str, Any]:
        typed = self._typed()
        lhs, params = self.process_lhs(compiler, connection)
        return self.sql.format(lhs), [*params, self.as_param(typed, connection)]

    def as_param(self, typed: str, _connection: Any) -> str:
        return typed

    def as_sqlite(self, compiler: Any, connection: Any) -> tuple[str, Any]:
        pattern = self.regex.format(_pattern(self._typed()))
        return IRegex(self.lhs, pattern).as_sql(compiler, connection)


@CharField.register_lookup
class PlainIExact(_PlainLookup):
    lookup_name = "plain_iexact"
    sql = "arxii_plain_name({}) = arxii_plain_name(%s)"
    regex = r"\A{}\Z"


@CharField.register_lookup
class PlainIContains(_PlainLookup):
    lookup_name = "plain_icontains"
    sql = "arxii_plain_name({}) LIKE arxii_plain_name(%s)"
    regex = "{}"

    def as_param(self, typed: str, connection: Any) -> str:
        return f"%{connection.ops.prep_for_like_query(typed)}%"


def rows_called(queryset: QuerySet, name_field: str, typed: str) -> QuerySet:
    """The rows whose ``name_field`` is ``typed``: as spelled, else whatever the accents."""
    spelled = queryset.filter(**{f"{name_field}__iexact": typed})
    if spelled.exists():
        return spelled
    return queryset.filter(**{f"{name_field}__plain_iexact": typed})


def called[T](rows: Iterable[T], typed: str, names_of: Callable[[T], Iterable[str]]) -> list[T]:
    """The ``rows`` one of whose names is ``typed``: as spelled, else whatever the accents."""
    rows = list(rows)
    for spelling in SPELLINGS:
        wanted = spelling(typed.strip())
        found = [row for row in rows if wanted in map(spelling, names_of(row))]
        if found:
            return found
    return []

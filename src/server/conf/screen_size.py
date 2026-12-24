"""The range a client's screen size is kept in (#5699).

``help``, tables and paged text draw to the width a client reports, so one number from a client
decides how much text the Server builds. Three places take that number: ``ServerSession``
(the options an account saved, and what the Portal sends, a telnet window's own size included),
the ``client_options`` input, and the ``option`` command.
"""

from __future__ import annotations

from collections.abc import Mapping

WIDTH_RANGE = (20, 500)
HEIGHT_RANGE = (5, 500)
_RANGES = {"SCREENWIDTH": WIDTH_RANGE, "SCREENHEIGHT": HEIGHT_RANGE}
SIZE_OPTIONS = frozenset(_RANGES)


def size_in_range(name: str, size: object) -> object:
    """``size`` moved into the range for the option ``name``.

    An option that is no screen size, and a size that is no number, come back unchanged:
    the ``option`` command tells the player about those.
    """
    limits = _RANGES.get(name.upper())
    if limits is None:
        return size
    try:
        return min(max(int(size), limits[0]), limits[1])  # ty: ignore[invalid-argument-type]
    except (TypeError, ValueError, OverflowError):
        return size


def flags_in_range(flags: Mapping[str, object]) -> dict[str, object]:
    """A copy of protocol flags with each window's size in range."""
    return {
        name: {window: size_in_range(name, size) for window, size in value.items()}
        if name in _RANGES and isinstance(value, Mapping)
        else value
        for name, value in flags.items()
    }

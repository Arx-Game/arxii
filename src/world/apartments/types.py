"""Data types for apartment rooms."""

from typing import NamedTuple


class ResidentRoomControls(NamedTuple):
    """What a resident may change about their own apartment room, from inside it."""

    exit_id: int
    allows_forcing: bool
    has_own_text: bool

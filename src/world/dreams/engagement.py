"""Dream engagement gate — prevents voluntary wake during dream danger (#2290).

A dreaming character is "dream-engaged" when there is an active SceneRound
(DECLARING or RESOLVING) whose room is the character's dream room. A sleeper who
is not on the dream side (#5381: no condition opens it for her) is in no dream,
so a round in her room's dream space never holds her asleep.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


def is_dream_engaged(character_sheet: CharacterSheet | None) -> bool:
    """True when an active scene round exists in the character's dream room.

    The round is looked for in the character's *perceived* dream room, which
    is the host's while dreamwalking (#3003) — a walker caught in the host's
    peril cannot wake out of it just because their own dream room is quiet.

    Only a character who perceives the dream side can be engaged there (#5381): a
    plain sleeper wakes freely whatever is happening in the dream of her room.

    Args:
        character_sheet: The character's sheet.

    Returns:
        True if the character is dream-engaged (cannot voluntarily wake).
    """
    if character_sheet is None:
        return False
    from world.dreams.services import dreamspace_for  # noqa: PLC0415
    from world.vitals.services import perceives_dreamside  # noqa: PLC0415

    if not perceives_dreamside(character_sheet):
        return False

    dream_room = dreamspace_for(character_sheet)
    if dream_room is None:
        return False
    from world.scenes.models import SceneRound  # noqa: PLC0415

    # SceneRound.room is a RoomProfile (#2608), which shares ObjectDB's pk — so
    # the dream room's own pk is the profile id, no lookup needed.
    return SceneRound.objects.filter(
        room_id=dream_room.pk,
        status__in=["DECLARING", "RESOLVING"],
    ).exists()

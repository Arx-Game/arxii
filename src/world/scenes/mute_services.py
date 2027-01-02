"""Mute resolution + toggle (#1278) — the lighter sibling of Block.

One-way, and about one character: a mute only changes what the *muter* sees, never bans
interaction or locks the sheet, and the muted player is never aware. The muter picks IC, OOC, or
both. Fully reversible.

A mute never reaches the player's other characters. Hiding those too would show the muter which
characters share a player (ADR-6074).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from world.scenes.constants import PersonaType
from world.scenes.models import Mute

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import PlayerData
    from world.scenes.models import Persona


def muted_persona_ids_for_viewer(*, viewer_account: Any) -> set[int]:
    """Persona ids the viewer has IC-muted — skipped from their scene feed (#1278).

    One query. Empty for an anonymous viewer. One-way: only the muter's own view changes.
    """
    if viewer_account is None or not viewer_account.is_authenticated:
        return set()
    return set(
        Mute.objects.filter(owner__account=viewer_account, mute_ic=True).values_list(
            "muted_persona_id", flat=True
        )
    )


def ooc_muted_persona_ids_for_viewer(*, viewer_account: Any) -> set[int]:
    """Persona ids the viewer has OOC-muted — their OOC messages are skipped (#2087).

    One query. Empty for an anonymous viewer. One-way: only the muter's own view changes.
    """
    if viewer_account is None or not viewer_account.is_authenticated:
        return set()
    return set(
        Mute.objects.filter(owner__account=viewer_account, mute_ooc=True).values_list(
            "muted_persona_id", flat=True
        )
    )


def ic_muter_account_ids(*, persona: Persona) -> set[int]:
    """Account ids that have IC-muted this very face, ``persona`` (#5373).

    The speaker-side twin of ``muted_persona_ids_for_viewer``, for a live push that must leave
    out every viewer whose feed skips this face. Read from ``Persona.cached_mutes``, so a
    repeated line makes no query. Only a mute naming the face counts, as for the OOC twin below.
    """
    return {mute.owner_id for mute in persona.cached_mutes if mute.mute_ic}


def listeners_told_nothing_by(persona: Persona, listeners: Iterable[ObjectDB]) -> set[int]:
    """The pks of ``listeners`` who read no words of ``persona``: blocked apart, or IC-muting it.

    For a line of text, which a telnet player reads as it comes. The web gets the muted row as a
    frame without its words instead (``interaction_services._send_to_objects``).
    """
    from world.scenes.block_services import listeners_kept_from  # noqa: PLC0415

    listeners = list(listeners)
    muters = ic_muter_account_ids(persona=persona)
    return listeners_kept_from(persona, listeners) | {
        obj.pk for obj in listeners if obj.db_account_id in muters
    }


def account_ids_hiding_ic_rows(persona: Persona) -> set[int]:
    """The accounts whose feed hides ``persona``'s in-character rows: those that blocked it (or
    were blocked by it) and those that IC-muted it. For a live push that no feed filter
    reaches: the wheel, and a private line carrying this persona's player's words."""
    from world.scenes.block_services import account_ids_hiding_persona  # noqa: PLC0415

    return account_ids_hiding_persona(persona) | ic_muter_account_ids(persona=persona)


def ooc_muter_account_ids(*, persona: Persona) -> set[int]:
    """Account ids that have OOC-muted this very face, ``persona`` (#4337).

    The speaker-side twin of ``ooc_muted_persona_ids_for_viewer``: a room-wide OOC line asks
    once who to leave out rather than once per listener. One query.

    Only a mute naming the face being worn counts. A room line has an audience, so leaving a
    listener out is observable: the others answer a line the muter never saw. Following the
    mute to another face would make that silence a tell linking the two.
    """
    return set(
        Mute.objects.filter(muted_persona=persona, mute_ooc=True).values_list(
            "owner__account_id", flat=True
        )
    )


def set_mute(*, owner: Any, muted_persona: Persona, ic: bool = True, ooc: bool = True) -> Mute:
    """Mute ``muted_persona`` for ``owner`` (a PlayerData), or update its scope (#1278)."""
    mute, _ = Mute.objects.update_or_create(
        owner=owner, muted_persona=muted_persona, defaults={"mute_ic": ic, "mute_ooc": ooc}
    )
    return mute


def unmute(*, owner: Any, muted_persona: Persona) -> None:
    """Remove a mute (#1278) — fully reversible, no trace."""
    Mute.objects.filter(owner=owner, muted_persona=muted_persona).delete()


def muted_face_ids_for(viewer_player: PlayerData) -> set[int]:
    """The faces this viewer has muted, whatever the scope: for a row signed by a face."""
    return set(Mute.objects.filter(owner=viewer_player).values_list("muted_persona_id", flat=True))


def muted_sheet_ids_for(viewer_player: PlayerData) -> set[int]:
    """The characters this viewer has muted, whatever the scope: for a row a character signs.

    Journals, channels and mail carry the character's own name. Only a mute on the PRIMARY
    persona counts there: hiding a character because one of its masks is muted would tell the
    muter who wears the mask.
    """
    return set(
        Mute.objects.filter(
            owner=viewer_player, muted_persona__persona_type=PersonaType.PRIMARY
        ).values_list("muted_persona__character_sheet_id", flat=True)
    )


def muter_player_ids_of(sheet_id: int) -> set[int]:
    """The players who have muted this character: the speaker-side twin of
    ``muted_sheet_ids_for``, one query (#3299)."""
    return set(
        Mute.objects.filter(
            muted_persona__character_sheet_id=sheet_id,
            muted_persona__persona_type=PersonaType.PRIMARY,
        ).values_list("owner_id", flat=True)
    )

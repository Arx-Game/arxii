"""The scene's cast list (#4418): who is in the scene to be played, and who plays each.

Derived, with no table of its own. Two kinds of row:

- ``npc``: a story NPC (``world.roster.services.activity.is_story_npc``) standing in
  the scene's room, minus the voices of the crowds listed below.
- ``crowd``: the opponents of the scene's encounters that are not COMPLETED, grouped
  by the voice they pose as (``CombatOpponent.voice_persona``), else by threat pool
  for mooks, else one row each (a swarm is one row with a body count).

"Played by" is the borrower of the entry's ACTIVE or OFFERED loan for this scene,
else of any ACTIVE loan, else the tenure holder, shown by a GM or Staff character
name, a Guide's display name, or a role label: never an account name, never a
player character's name. "Cast" alone means a technique cast (``cast_services``); this is the
cast list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Q

from world.combat.constants import OpponentStatus, OpponentTier
from world.conditions.thumbnail_services import persona_face_url
from world.roster.constants import NPCLoanStatus
from world.scenes.constants import PlayedByRole, RoundStatus

if TYPE_CHECKING:
    from collections.abc import Iterable

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatOpponent
    from world.roster.models import NPCLoan, RosterEntry
    from world.scenes.models import Persona, Scene

FALLBACK_PLAYER_NAME = "Staff"
GUIDE_LABEL = "Guide"
GM_LABEL = "GM"


@dataclass(frozen=True)
class CastListEntry:
    """One row of a scene's cast list: a named NPC or a crowd."""

    kind: Literal["npc", "crowd"]
    name: str
    roster_entry_id: int | None
    persona_id: int | None
    thumbnail_url: str
    played_by: str
    played_by_role: str | None
    loan_id: int | None
    loan_status: str | None
    tier: str | None
    count: int | None
    description: str
    opponent_ids: list[int]


@dataclass(frozen=True)
class ShownPlayer:
    """How an account is shown as who plays an NPC: a name, and the role it plays in."""

    name: str
    role: str | None


# How an entry nobody holds or borrows is shown.
_NOBODY = ShownPlayer(name="", role=None)


@dataclass(frozen=True)
class _Player:
    """Who plays an entry: how they are shown, and the loan that put them there, if any."""

    shown: ShownPlayer
    loan: NPCLoan | None


def player_names(account_ids: Iterable[int]) -> dict[int, str]:
    """How each account is shown as who plays an NPC (see ``shown_players``)."""
    return {account_id: shown.name for account_id, shown in shown_players(account_ids).items()}


def shown_players(account_ids: Iterable[int]) -> dict[int, ShownPlayer]:
    """How each account is shown as who plays an NPC, and in what role, in four queries.

    The name is never an account name, and never one of the account's player
    characters (that would tie the account to a PC): a GM or Staff OOC character's
    name first, else the Guide's ``display_name``, else the role's label: "Guide",
    "GM", or "Staff". The role (``PlayedByRole``) is the account's standing, staff
    first, then GM, then Guide; None for an account with none of them.
    """
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from web.api.character_type import TYPECLASS_TO_CHARACTER_TYPE  # noqa: PLC0415
    from world.gm.models import GMProfile, GuideProfile  # noqa: PLC0415
    from world.roster.models import RosterTenure  # noqa: PLC0415

    ids = set(account_ids)
    if not ids:
        return {}
    ooc_names: dict[int, str] = {}
    for account_id, name in (
        RosterTenure.objects.filter(
            player_data__account_id__in=ids,
            end_date__isnull=True,
            roster_entry__character_sheet__character__db_typeclass_path__in=list(
                TYPECLASS_TO_CHARACTER_TYPE
            ),
        )
        .order_by("pk")
        .values_list("player_data__account_id", "roster_entry__character_sheet__character__db_key")
    ):
        ooc_names.setdefault(account_id, name)
    guide_names = dict(
        GuideProfile.objects.filter(account_id__in=ids).values_list("account_id", "display_name")
    )
    gm_ids = set(GMProfile.objects.filter(account_id__in=ids).values_list("account_id", flat=True))
    staff_ids = set(
        AccountDB.objects.filter(pk__in=ids, is_staff=True).values_list("pk", flat=True)
    )
    return {
        account_id: ShownPlayer(
            name=_shown_name(account_id, ooc_names, guide_names, gm_ids),
            role=_role(account_id, staff_ids, gm_ids, set(guide_names)),
        )
        for account_id in ids
    }


def _shown_name(
    account_id: int, ooc_names: dict[int, str], guide_names: dict[int, str], gm_ids: set[int]
) -> str:
    if account_id in ooc_names:
        return ooc_names[account_id]
    if guide_names.get(account_id):
        return guide_names[account_id]
    if account_id in guide_names:
        return GUIDE_LABEL
    if account_id in gm_ids:
        return GM_LABEL
    return FALLBACK_PLAYER_NAME


def _role(
    account_id: int, staff_ids: set[int], gm_ids: set[int], guide_ids: set[int]
) -> PlayedByRole | None:
    if account_id in staff_ids:
        return PlayedByRole.STAFF
    if account_id in gm_ids:
        return PlayedByRole.GM
    if account_id in guide_ids:
        return PlayedByRole.GUIDE
    return None


def _loans_by_entry(scene: Scene, entry_ids: set[int]) -> dict[int, NPCLoan]:
    """The loan that decides who plays each entry: this scene's, else any ACTIVE one.

    ACTIVE wins over OFFERED; a loan for this scene wins over one made elsewhere.
    """
    from world.roster.models import NPCLoan  # noqa: PLC0415

    if not entry_ids:
        return {}
    loans = NPCLoan.objects.filter(roster_entry_id__in=entry_ids).filter(
        status__in=(NPCLoanStatus.ACTIVE, NPCLoanStatus.OFFERED)
    )
    best: dict[int, tuple[int, NPCLoan]] = {}
    for loan in loans.order_by("pk"):
        is_scene_loan = loan.scene_id == scene.pk
        if not is_scene_loan and loan.status != NPCLoanStatus.ACTIVE:
            continue
        rank = (2 if is_scene_loan else 0) + (1 if loan.status == NPCLoanStatus.ACTIVE else 0)
        current = best.get(loan.roster_entry_id)
        if current is None or rank >= current[0]:
            best[loan.roster_entry_id] = (rank, loan)
    return {entry_id: loan for entry_id, (_rank, loan) in best.items()}


def _players(scene: Scene, entries: list[RosterEntry]) -> dict[int, _Player]:
    """Who plays each of ``entries``, keyed by entry id."""
    from world.roster.models import RosterTenure  # noqa: PLC0415

    loans = _loans_by_entry(scene, {entry.pk for entry in entries})
    # Each entry's holder, read in one query (newest open tenure wins, as
    # ``current_tenure`` reads it).
    holder_ids: dict[int, int | None] = dict.fromkeys((entry.pk for entry in entries), None)
    open_tenures = (
        RosterTenure.objects.filter(roster_entry_id__in=list(holder_ids), end_date__isnull=True)
        .exclude(player_data__isnull=True)
        .values_list("roster_entry_id", "player_data__account_id")
        .order_by("pk")
    )
    holder_ids.update(open_tenures)
    account_ids = {loan.borrower_id for loan in loans.values()}
    account_ids |= {account_id for account_id in holder_ids.values() if account_id is not None}
    shown = shown_players(account_ids)
    players: dict[int, _Player] = {}
    for entry in entries:
        loan = loans.get(entry.pk)
        if loan is not None:
            players[entry.pk] = _Player(shown=shown[loan.borrower_id], loan=loan)
            continue
        holder_id = holder_ids[entry.pk]
        players[entry.pk] = _Player(
            shown=shown[holder_id] if holder_id is not None else _NOBODY, loan=None
        )
    return players


def sheet_description(sheet: CharacterSheet) -> str:
    """What the character handler shows, read only off rows the caller selected.

    The handler's own read get_or_creates a display row, which a GET must not do.
    The order is the handler's: a disguise overlay, the permanent description,
    then the sheet's free text. The cast list and the NPC roster both read it.
    """
    try:
        text = sheet.character.display_data.get_display_description()
    except ObjectDoesNotExist:
        text = ""
    return text or sheet.additional_desc or ""


def _room_npc_entries(scene: Scene, voice_persona_ids: set[int]) -> list[RosterEntry]:
    """Story NPCs in the scene's room, by name, minus the voices of listed crowds.

    One lent or offered for this scene is listed off the grid too, where it goes when its
    player logs out (#6006): its row is how the GM takes it back.

    A voice whose crowd is no longer in the fight (its encounters finished, its
    bodies all down) is an ordinary story NPC again and is listed here.
    """
    from web.api.character_type import TYPECLASS_TO_CHARACTER_TYPE  # noqa: PLC0415
    from world.roster.models import NPCLoan, RosterEntry  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415

    room = scene.room
    if room is None:
        return []
    lent_here = NPCLoan.objects.filter(
        scene=scene, status__in=(NPCLoanStatus.ACTIVE, NPCLoanStatus.OFFERED)
    )
    return list(
        RosterEntry.objects.filter(
            Q(character_sheet__character__db_location=room)
            | Q(
                character_sheet__character__db_location__isnull=True,
                pk__in=lent_here.values("roster_entry_id"),
            ),
            roster__roster_type=RosterType.NPC,
        )
        .exclude(
            character_sheet__character__db_typeclass_path__in=list(TYPECLASS_TO_CHARACTER_TYPE)
        )
        .exclude(story_npc_settings__is_template=True)
        .exclude(character_sheet__personas__id__in=list(voice_persona_ids))
        .select_related("roster", "character_sheet__character__display_data")
        .order_by("character_sheet__character__db_key")
        .distinct()
    )


def _crowd_opponents(scene: Scene) -> list[CombatOpponent]:
    """Opponents still in the fight in the scene's unfinished encounters.

    Persona-backed opponents are notable NPCs, not crowd bodies, so they are left
    out: when standing in the room they are listed as NPCs.
    """
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    return list(
        CombatOpponent.objects.filter(
            encounter__scene=scene,
            persona__isnull=True,
            status=OpponentStatus.ACTIVE,
        )
        .exclude(encounter__status=RoundStatus.COMPLETED)
        .select_related(
            "threat_pool",
            "voice_persona__character_sheet__character__display_data",
            "voice_persona__character_sheet__roster_entry__roster",
            # ``persona_face_url`` asks which alternate self a voice wears (#4889).
            "voice_persona__character_sheet__active_alternate_self__alternate_self",
            "voice_persona__character_sheet__form_state__active_fake_overlay",
        )
        .order_by("pk")
    )


def _group_key(opponent: CombatOpponent) -> tuple[str, int, int | None]:
    if opponent.voice_persona_id is not None:
        return ("voice", opponent.voice_persona_id, None)
    if opponent.tier == OpponentTier.MOOK and opponent.threat_pool_id is not None:
        return ("pool", opponent.encounter_id, opponent.threat_pool_id)
    return ("row", opponent.pk, None)


def _bodies(opponent: CombatOpponent) -> int:
    if opponent.tier == OpponentTier.SWARM:
        return opponent.swarm_count or 0
    return 1


def _group_opponents(opponents: list[CombatOpponent]) -> list[list[CombatOpponent]]:
    """Opponents grouped into crowds, in the order each crowd's first row was made."""
    groups: dict[tuple, list[CombatOpponent]] = {}
    for opponent in opponents:
        groups.setdefault(_group_key(opponent), []).append(opponent)
    return list(groups.values())


def _unvoiced_crowd(rows: list[CombatOpponent]) -> CastListEntry:
    first = rows[0]
    pooled = first.tier == OpponentTier.MOOK and first.threat_pool_id is not None
    # A crowd the GM named all at once (``describe_crowd``) shows that name; mooks a
    # pool spawned carry numbered names, so they read as the pool.
    collective = len(rows) > 1 and len({row.name for row in rows}) == 1
    if pooled and collective:
        name = first.name
        description = first.description or first.threat_pool.description
    elif pooled:
        name = first.threat_pool.name
        description = first.threat_pool.description or first.description
    else:
        name = first.name
        description = first.description
    return CastListEntry(
        kind="crowd",
        name=name,
        roster_entry_id=None,
        persona_id=None,
        thumbnail_url="",
        played_by="",
        played_by_role=None,
        loan_id=None,
        loan_status=None,
        tier=first.tier,
        count=sum(_bodies(row) for row in rows),
        opponent_ids=[row.pk for row in rows],
        description=description,
    )


def _voiced_crowd(rows: list[CombatOpponent], player: _Player | None) -> CastListEntry:
    first = rows[0]
    voice: Persona = first.voice_persona
    entry = voice.character_sheet.roster_entry
    loan = player.loan if player is not None else None
    return CastListEntry(
        kind="crowd",
        name=voice.name,
        roster_entry_id=entry.pk if entry is not None else None,
        persona_id=voice.pk,
        thumbnail_url=persona_face_url(voice),
        played_by=player.shown.name if player is not None else "",
        played_by_role=player.shown.role if player is not None else None,
        loan_id=loan.pk if loan is not None else None,
        loan_status=loan.status if loan is not None else None,
        tier=first.tier,
        count=sum(_bodies(row) for row in rows),
        opponent_ids=[row.pk for row in rows],
        description=sheet_description(voice.character_sheet) or first.description,
    )


def scene_cast_list(scene: Scene) -> list[CastListEntry]:
    """The scene's named story NPCs (by name), then its crowds (in the order made)."""
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    crowds = _group_opponents(_crowd_opponents(scene))
    voice_ids = {rows[0].voice_persona_id for rows in crowds if rows[0].voice_persona_id}
    npc_entries = _room_npc_entries(scene, voice_ids)
    voice_entries = [
        rows[0].voice_persona.character_sheet.roster_entry
        for rows in crowds
        if rows[0].voice_persona_id is not None
    ]
    players = _players(scene, npc_entries + [entry for entry in voice_entries if entry])
    personas = {
        persona.character_sheet_id: persona
        for persona in Persona.objects.filter(
            character_sheet_id__in=[entry.character_sheet_id for entry in npc_entries],
            persona_type=PersonaType.PRIMARY,
        ).select_related(
            "character_sheet__active_alternate_self__alternate_self",
            "character_sheet__form_state__active_fake_overlay",
        )
    }

    cast_list: list[CastListEntry] = []
    for entry in npc_entries:
        character = entry.character_sheet.character
        persona = personas.get(entry.character_sheet_id)
        player = players[entry.pk]
        cast_list.append(
            CastListEntry(
                kind="npc",
                name=character.db_key,
                roster_entry_id=entry.pk,
                persona_id=persona.pk if persona is not None else None,
                thumbnail_url=persona_face_url(persona) if persona is not None else "",
                played_by=player.shown.name,
                played_by_role=player.shown.role,
                loan_id=player.loan.pk if player.loan is not None else None,
                loan_status=player.loan.status if player.loan is not None else None,
                tier=None,
                count=None,
                opponent_ids=[],
                description=sheet_description(entry.character_sheet),
            )
        )
    for rows in crowds:
        voice = rows[0].voice_persona
        if voice is None:
            cast_list.append(_unvoiced_crowd(rows))
            continue
        entry = voice.character_sheet.roster_entry
        cast_list.append(_voiced_crowd(rows, players.get(entry.pk) if entry else None))
    return cast_list

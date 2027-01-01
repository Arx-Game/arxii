"""A Lineage pick is held for the application that made it (#6162).

The one place the rule lives. A pick is a named slot, a place in a slot pool, a house
opening or a land. An application's hold is live while its application is not approved,
denied or withdrawn and one of three things is true: its account is staff, staff have it
(submitted or in review), or its player was active within ``HOLD_IDLE_DAYS`` days. The week
keeps running while revisions are requested, because the next step is the player's.

When two live applications share a pick (one came back after a week away to find it taken,
or both had it on the day this shipped), the older application keeps it and the other has
lost it. "Lost" is computed here on every read and never stored; the pick column is never
cleared by the system. The finalize-time guards stay as the last guard.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from world.character_creation.constants import ApplicationStatus
from world.character_creation.models import CharacterDraft
from world.character_creation.types import HeldPicks
from world.roster.services.kinship import POSITION_CLAIMED_MESSAGE
from world.societies.houses.almanach import claim_grants
from world.societies.houses.creator import HOUSE_BEING_DEFINED_MESSAGE, claimable_titles
from world.societies.houses.models import Title
from world.societies.houses.services import HousesServiceError
from world.societies.vacancy_services import OPENING_FILLED_MESSAGE

if TYPE_CHECKING:
    from django.contrib.auth.base_user import AbstractBaseUser
    from django.contrib.auth.models import AnonymousUser

    from world.roster.models import KinSlotPool, Kinsperson
    from world.societies.models import Vacancy

#: Days without activity after which a player's hold ends.
HOLD_IDLE_DAYS = 7

_ENDED = (ApplicationStatus.APPROVED, ApplicationStatus.DENIED, ApplicationStatus.WITHDRAWN)
_WITH_STAFF = (ApplicationStatus.SUBMITTED, ApplicationStatus.IN_REVIEW)

# The pick columns ``held_by_others`` reads, in one query. A pick made through an opening
# also holds the slot or pool place behind it, and only a counted opening is held itself.
_PICK_COLUMNS = (
    "pk",
    "created_at",
    "claimed_kin_slot_id",
    "claimed_kin_pool_id",
    "selected_vacancy_id",
    "selected_vacancy__count_remaining",
    "selected_vacancy__kin_node_id",
    "selected_vacancy__kin_pool_id",
    "claimed_title_id",
    "family_id",
)
_HAS_A_PICK = (
    Q(claimed_kin_slot__isnull=False)
    | Q(claimed_kin_pool__isnull=False)
    | Q(selected_vacancy__isnull=False)
    | Q(claimed_title__isnull=False)
)


@dataclass(frozen=True)
class _Picks:
    """One application's picks, as the hold counts them."""

    slots: frozenset[int]
    pools: frozenset[int]
    vacancies: frozenset[int]
    titles: frozenset[int]


_NO_PICKS = _Picks(frozenset(), frozenset(), frozenset(), frozenset())


def _picks_of(row: Any) -> _Picks:
    """The picks one ``_PICK_COLUMNS`` row holds."""
    # A standing opening (no count) is never held itself.
    counted = (
        row.selected_vacancy_id is not None and row.selected_vacancy__count_remaining is not None
    )
    # A land counts only while its house is in use: a player who joins a family has left
    # the house (``CharacterDraft.house_claim_in_use``), and holds the land again on leaving
    # the family if nobody took it.
    land = row.claimed_title_id if row.family_id is None else None
    return _Picks(
        slots=frozenset(
            pk for pk in (row.claimed_kin_slot_id, row.selected_vacancy__kin_node_id) if pk
        ),
        pools=frozenset(
            pk for pk in (row.claimed_kin_pool_id, row.selected_vacancy__kin_pool_id) if pk
        ),
        vacancies=frozenset({row.selected_vacancy_id}) if counted else frozenset(),
        titles=frozenset({land}) if land else frozenset(),
    )


def live_drafts() -> QuerySet[CharacterDraft]:
    """Every application whose hold is live today."""
    today = timezone.localdate()
    return CharacterDraft.objects.exclude(application__status__in=_ENDED).filter(
        Q(account__is_staff=True)
        | Q(application__status__in=_WITH_STAFF)
        | Q(last_active_on__gte=today - timedelta(days=HOLD_IDLE_DAYS))
    )


def held_by_others(draft: CharacterDraft | None) -> HeldPicks:
    """The picks live applications other than ``draft`` hold against it.

    ``None`` is a viewer with no application: every live pick is held. Where ``draft`` is
    live and shares a pick with a younger live application, ``draft`` keeps it: a slot or
    land the younger one picked is not held here, and its place in a shared pool or
    counted opening is counted apart (see ``HeldPicks``).
    """
    rows = list(live_drafts().filter(_HAS_A_PICK).values_list(*_PICK_COLUMNS, named=True))
    viewer = next((row for row in rows if draft is not None and row.pk == draft.pk), None)
    if viewer is None and draft is not None and _has_a_pick(draft):
        # Approval marks the application approved before it finalizes the character, and
        # that takes the draft out of the live set. It keeps what it held as a live one.
        being_approved = CharacterDraft.objects.filter(
            pk=draft.pk, application__status=ApplicationStatus.APPROVED
        )
        viewer = being_approved.values_list(*_PICK_COLUMNS, named=True).first()
    viewer_picks = _picks_of(viewer) if viewer is not None else _NO_PICKS
    slot_ids: set[int] = set()
    pool_counts: Counter[int] = Counter()
    pool_behind: Counter[int] = Counter()
    vacancy_counts: Counter[int] = Counter()
    vacancy_behind: Counter[int] = Counter()
    direct_title_ids: set[int] = set()
    for row in rows:
        if viewer is not None and row.pk == viewer.pk:
            continue
        viewer_is_older = viewer is not None and (viewer.created_at, viewer.pk) < (
            row.created_at,
            row.pk,
        )
        kept = viewer_picks if viewer_is_older else _NO_PICKS
        picks = _picks_of(row)
        slot_ids |= picks.slots - kept.slots
        pool_counts.update(picks.pools - kept.pools)
        pool_behind.update(picks.pools & kept.pools)
        vacancy_counts.update(picks.vacancies - kept.vacancies)
        vacancy_behind.update(picks.vacancies & kept.vacancies)
        direct_title_ids |= picks.titles - kept.titles
    return HeldPicks(
        slot_ids=frozenset(slot_ids),
        pool_counts=dict(pool_counts),
        pool_behind=dict(pool_behind),
        vacancy_counts=dict(vacancy_counts),
        vacancy_behind=dict(vacancy_behind),
        title_ids=frozenset(_with_grants(direct_title_ids, rows)),
        direct_title_ids=frozenset(direct_title_ids),
    )


def _has_a_pick(draft: CharacterDraft) -> bool:
    return bool(
        draft.claimed_kin_slot_id
        or draft.claimed_kin_pool_id
        or draft.selected_vacancy_id
        or draft.claimed_title_id
    )


def _with_grants(direct_title_ids: set[int], rows: list[Any]) -> set[int]:
    """The held lands with what each one's claim would seat the house on.

    A barony a live application picked directly stays with that application, so it is
    never taken by another application's county.
    """
    picked_directly = frozenset(pk for row in rows for pk in _picks_of(row).titles)
    held = set(direct_title_ids)
    titles = Title.objects.select_related("realm", "seat_domain__area").in_bulk(direct_title_ids)
    # One grant read per land another live application has picked: bounded by how many
    # applications are defining a house right now (a handful), and it reuses the one grant
    # rule rather than a second copy of it.
    for title in titles.values():
        try:
            grants = claim_grants(title, withheld=picked_directly)
        except HousesServiceError:
            # No longer the top of its chain: the pick is gone, and it holds only itself.
            continue
        held.update(grant.pk for grant in grants)
    return held


def _slot_gone(held: HeldPicks, slot: Kinsperson) -> bool:
    return slot.pk in held.slot_ids or not slot.is_appable or slot.sheet_id is not None


def unavailable_picks(
    held: HeldPicks,
    *,
    claimed_kin_slot: Kinsperson | None = None,
    claimed_kin_pool: KinSlotPool | None = None,
    selected_vacancy: Vacancy | None = None,
    claimed_title: Title | None = None,
) -> dict[str, str]:
    """The line for each given pick that is held by another application or plainly gone.

    Keyed by the draft's column name. A plainly gone pick (owner call 15: a slot closed or
    filled, a pool or opening with no place left, a land with a house or no longer offered)
    reads the same way as a held one. Shared by the Lineage stage and the draft serializer.
    """
    errors: dict[str, str] = {}
    if claimed_kin_slot is not None and _slot_gone(held, claimed_kin_slot):
        errors["claimed_kin_slot"] = POSITION_CLAIMED_MESSAGE
    if claimed_kin_pool is not None and held.pool_room(claimed_kin_pool) == 0:
        errors["claimed_kin_pool"] = POSITION_CLAIMED_MESSAGE
    if selected_vacancy is not None:
        node, pool = selected_vacancy.kin_node, selected_vacancy.kin_pool
        if not held.vacancy_open(selected_vacancy):
            errors["selected_vacancy"] = OPENING_FILLED_MESSAGE
        elif (node is not None and _slot_gone(held, node)) or (
            pool is not None and held.pool_room(pool) == 0
        ):
            errors["selected_vacancy"] = POSITION_CLAIMED_MESSAGE
    if claimed_title is not None and (
        claimed_title.pk in held.title_ids
        or claimed_title not in claimable_titles(realm=claimed_title.realm)
    ):
        errors["claimed_title"] = HOUSE_BEING_DEFINED_MESSAGE
    return errors


def lost_pick_errors(draft: CharacterDraft) -> list[str]:
    """The lines for the picks ``draft`` has lost, for the Lineage stage (#6162)."""
    if not _has_a_pick(draft):
        return []
    held = held_by_others(draft)
    # As in ``_picks_of``: the land counts only while no family is joined.
    land = draft.claimed_title if draft.family_id is None else None
    if land is not None and land.pk not in held.title_ids and draft.defined_house() is not None:
        # A filed house asks about its own land (``_get_defined_house_errors``, #5773), so a
        # land that is plainly gone is reported once, in that check's words.
        land = None
    lines = unavailable_picks(
        held,
        claimed_kin_slot=draft.claimed_kin_slot,
        claimed_kin_pool=draft.claimed_kin_pool,
        selected_vacancy=draft.selected_vacancy,
        claimed_title=land,
    ).values()
    return list(dict.fromkeys(lines))


def record_activity(draft: CharacterDraft) -> None:
    """The player opened or saved ``draft`` today: at most one write a day.

    Skipped while the draft has lost a pick, so a player back from a week away whose
    place was taken stays not live, and keeps reading the loss, until they pick again.
    """
    today = timezone.localdate()
    if draft.last_active_on == today or lost_pick_errors(draft):
        return
    draft.last_active_on = today
    draft.save(update_fields=["last_active_on"])


def draft_for_account(account: AbstractBaseUser | AnonymousUser) -> CharacterDraft | None:
    """The viewer's application, for reads that only have a request; one per account."""
    if not account.is_authenticated:
        return None
    return CharacterDraft.objects.filter(account=account).first()


def held_against(account: AbstractBaseUser | AnonymousUser) -> HeldPicks:
    """What other live applications hold against the one ``account`` is writing."""
    return held_by_others(draft_for_account(account))

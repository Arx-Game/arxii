"""Vacancies: staff-marked openings a character enters a family through (#3648).

``reachable_vacancies`` is the CG offer; ``take_vacancy`` is the counted, locked
claim finalize makes. Kin/path rules live in ``character_creation.validators``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import Q, QuerySet

from world.societies.houses.services import HousesServiceError
from world.societies.models import Vacancy

if TYPE_CHECKING:
    from world.character_creation.models import CharacterDraft

#: Read when an opening has no room left: at finalize here, and while an application is
#: written (``character_creation.holds``, #6162).
OPENING_FILLED_MESSAGE = "That opening has been filled."


class VacancyExhaustedError(HousesServiceError):
    """The vacancy closed between the pick and finalize (or was deactivated)."""


def _open_filter() -> Q:
    return Q(is_active=True) & (Q(count_remaining__isnull=True) | Q(count_remaining__gt=0))


def reachable_vacancies(draft: CharacterDraft, *, require_open: bool = True) -> QuerySet[Vacancy]:
    """Open vacancies this draft may take: realm and Upbringing gate.

    Open also means not held by another live application (#6162): a counted opening
    with no place left once their picks are counted, or a kin opening whose slot is
    held or whose pool has no place left, is left out.

    ``require_open=False`` (``character_creation.validators``, #3648) drops both
    availability filters while keeping every other gate, so the Lineage stage can
    still tell a vacancy it may not take from one that closed. A closed or held
    opening the draft already picked is reported by ``holds.lost_pick_errors``
    (#6162); ``take_vacancy``'s ``VacancyExhaustedError`` stays as finalize's last
    guard.
    """
    from world.character_creation.holds import held_by_others  # noqa: PLC0415

    upbringing = draft.selected_origin_template
    if upbringing is None:
        return Vacancy.objects.none()
    queryset = Vacancy.objects.filter(
        Q(allowed_upbringings__isnull=True) | Q(allowed_upbringings=upbringing)
    )
    if require_open:
        queryset = queryset.filter(_open_filter())
        held = held_by_others(draft)
        if held.slot_ids or held.pool_counts or held.vacancy_counts:
            # One read of the openings other applications' picks touch, judged by
            # ``HeldPicks``' own rules so the arithmetic lives in one place.
            touched = Vacancy.objects.filter(
                Q(pk__in=held.vacancy_counts)
                | Q(kin_pool_id__in=held.pool_counts)
                | Q(kin_node_id__in=held.slot_ids)
            ).select_related("kin_pool")
            queryset = queryset.exclude(
                pk__in=[
                    vacancy.pk
                    for vacancy in touched
                    if not held.vacancy_open(vacancy)
                    or vacancy.kin_node_id in held.slot_ids
                    or (vacancy.kin_pool is not None and held.pool_room(vacancy.kin_pool) == 0)
                ]
            )
    realm = draft.selected_area.realm if draft.selected_area else None
    if realm is not None:
        queryset = queryset.filter(
            Q(organization__family__origin_realm__isnull=True)
            | Q(organization__family__origin_realm=realm)
        )
    return (
        queryset.select_related("organization__family", "rank", "kin_pool", "kin_node")
        .prefetch_related(
            # Plain-string prefetches on this fresh per-request queryset, same
            # convention as ``roster.services.kinship.open_slots_for`` - the
            # nested ``KinSlotPoolSerializer``/``KinSlotSerializer`` read these
            # M2Ms, so a kin-basis row would otherwise cost one extra query
            # each for ``allowed_genders`` (and ``parents``, on a pool).
            "kin_pool__allowed_genders",  # noqa: PREFETCH_STRING
            "kin_pool__parents",  # noqa: PREFETCH_STRING
            "kin_node__allowed_genders",  # noqa: PREFETCH_STRING
        )
        .distinct()
        .order_by("organization__name", "sort_order", "name")
    )


def take_vacancy(vacancy_id: int) -> Vacancy:
    """Lock and claim one opening; caller holds ``transaction.atomic()``."""
    locked = Vacancy.objects.select_for_update().get(pk=vacancy_id)
    if not locked.is_open:
        msg = f"vacancy {vacancy_id} is closed"
        raise VacancyExhaustedError(msg, user_message=OPENING_FILLED_MESSAGE)
    if locked.count_remaining is not None:
        locked.count_remaining -= 1
        locked.save(update_fields=["count_remaining"])
    return locked

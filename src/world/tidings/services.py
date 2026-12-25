"""Public-reaction tidings feed (#1450) — the pull/browse vector of the public-reaction center.

Aggregates two domains that already track public awareness into one recency-ordered feed:

- **Deeds** — ``LegendEntry`` rows the scoping societies are aware of (``societies_aware``, the
  renown spread system).
- **Scandals** — ``Secret`` rows exposed to the scoping societies (``societies_exposed``, the
  reputation bridge, #1429).

There is **no feed model**: both sources own their own awareness M2M, so this service just queries
and merges them (per the contextual-centers principle — each center reads its own domains' data).
Two scopes share one core:

- ``public_feed_for(persona)`` — the viewer scope (web feed + telnet ``tidings``): the societies a
  persona hears tidings through.
- ``hub_feed_for_room(room)`` — the **civic-hub scope** (#1450 final slice): the local societies
  the #1464 ancestor walk resolves at a room — what the notice board carries, what the crier calls.

Items carry a ``category`` when the row's archetypes name a scandal category (the authored
"X Scandal" rows, #1806) — the player-legible type rendered as "A Treacherous Scandal: …".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist

from world.game_clock.services import format_ic_month_day
from world.secrets.models import Secret
from world.societies.models import LegendEntry, OrganizationMembership, SocietyReputation
from world.tidings.constants import FeedItemKind

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.scenes.models import Persona

_DEFAULT_LIMIT = 30
_CATEGORY_SUFFIX = "Scandal"


@dataclass(frozen=True)
class PublicFeedItem:
    """One row of the public feed: a deed or a scandal the scoping societies are aware of."""

    kind: str
    headline: str
    subject: str
    occurred_at: datetime
    category: str | None = None

    @property
    def label(self) -> str:
        """What a reader is shown the row is: its category, else its kind's words (#5796)."""
        return self.category or FeedItemKind(self.kind).label


# Which way a stature shift reads in the public feed.
_STATURE_RISES = "rises"
_STATURE_FALLS = "falls"
_STATURE_HOLDS = "holds"


def _stature_direction(delta: int) -> str:
    """Which way a stature shift reads in the feed."""
    if delta > 0:
        return _STATURE_RISES
    if delta < 0:
        return _STATURE_FALLS
    return _STATURE_HOLDS


def _viewer_society_ids(persona: Persona) -> set[int]:
    """Societies a persona hears public tidings through: its reputations + its orgs' societies.

    Union of the societies the persona has standing with (``SocietyReputation``) and the societies
    of the organizations it belongs to (``OrganizationMembership`` → ``Organization.society``).
    Standalone orgs (no society) contribute nothing.
    """
    society_ids = set(
        SocietyReputation.objects.filter(persona=persona).values_list("society_id", flat=True)
    )
    society_ids.update(
        OrganizationMembership.objects.active()
        .filter(persona=persona)
        .exclude(organization__society__isnull=True)
        .values_list("organization__society_id", flat=True)
    )
    return society_ids


def _category_for(archetypes: Iterable) -> str | None:
    """The first authored scandal-category name among the row's archetypes, or None."""
    for archetype in archetypes:
        if archetype.name.endswith(_CATEGORY_SUFFIX):
            return archetype.name
    return None


def _deed_item(entry: LegendEntry) -> PublicFeedItem:
    return PublicFeedItem(
        kind=FeedItemKind.DEED,
        headline=entry.title,
        subject=entry.persona.name,
        occurred_at=entry.updated_at,
        category=_category_for(entry.archetypes.all()),
    )


def _scandal_item(secret: Secret) -> PublicFeedItem:
    return PublicFeedItem(
        kind=FeedItemKind.SCANDAL,
        headline=secret.content,
        subject=secret.subject_name,  # the face the scandal is about (#5403)
        occurred_at=secret.updated_date,
        category=_category_for(secret.archetypes.all()),
    )


def public_feed_for_societies(
    society_ids: Iterable[int], *, limit: int = _DEFAULT_LIMIT
) -> list[PublicFeedItem]:
    """The core read: recent deeds + scandals known to ``society_ids``, newest first.

    Each source is capped at ``limit`` before the merge, so the merged feed never
    exceeds ``limit`` rows. Empty scope → empty feed.
    """
    society_ids = set(society_ids)
    if not society_ids:
        return []
    deeds = (
        LegendEntry.objects.filter(is_active=True, societies_aware__id__in=society_ids)
        .select_related("persona")
        .prefetch_related("archetypes")  # noqa: PREFETCH_STRING
        .order_by("-updated_at")
        .distinct()[:limit]
    )
    scandals = (
        Secret.objects.filter(societies_exposed__id__in=society_ids)
        .select_related("subject_persona", "subject_sheet")
        .prefetch_related("archetypes")  # noqa: PREFETCH_STRING
        .order_by("-updated_date")
        .distinct()[:limit]
    )
    pardons = _pardon_items(society_ids, limit=limit)
    repricings = _band_change_items(limit=limit)
    menaces = _menace_items(limit=limit)
    verdicts = _verdict_items(society_ids, limit=limit)
    items = (
        [_deed_item(entry) for entry in deeds]
        + [_scandal_item(secret) for secret in scandals]
        + pardons
        + repricings
        + menaces
        + verdicts
    )
    items.sort(key=lambda item: item.occurred_at, reverse=True)
    return items[:limit]


def _menace_items(*, limit: int) -> list[PublicFeedItem]:
    """Predator ladder steps + Affliction signs (#3093) — the region's dread.

    The whole point of the slow ladder is that everyone SEES it: every stage
    transition and every week of looming signs is public news.
    """
    from world.predators.models import AfflictionSign, MenaceEvent  # noqa: PLC0415

    events = MenaceEvent.objects.select_related("band").order_by("-created_at")[:limit]
    items = [
        PublicFeedItem(
            kind=FeedItemKind.MENACE,
            headline=event.headline,
            subject=event.band.name,
            occurred_at=event.created_at,
            category=event.get_stage_display(),
        )
        for event in events
    ]
    signs = AfflictionSign.objects.filter(converted_at__isnull=True).select_related(
        "domain", "crisis_type"
    )[:limit]
    items.extend(
        PublicFeedItem(
            kind=FeedItemKind.MENACE,
            headline=(
                f"PLACEHOLDER Ill omens in {sign.domain.name}: signs of {sign.crisis_type.name}."
            ),
            subject=sign.domain.name,
            occurred_at=sign.created_at,
            category=None,
        )
        for sign in signs
    )
    return items


def _band_change_items(*, limit: int) -> list[PublicFeedItem]:
    """Band repricings are realm news (#3091): every society hears who rose or fell."""
    from world.societies.houses.constants import StatureShiftCause  # noqa: PLC0415
    from world.societies.houses.models import StatureShift  # noqa: PLC0415

    rows = (
        StatureShift.objects.filter(cause=StatureShiftCause.BAND_CHANGE)
        .select_related("organization__stature__band")
        .order_by("-created_at")[:limit]
    )
    items = []
    for row in rows:
        try:
            band = row.organization.stature.band
        except ObjectDoesNotExist:
            band = None
        band_note = f" — now held {band.name}" if band is not None else ""
        items.append(
            PublicFeedItem(
                kind=FeedItemKind.STATURE,
                headline=f"The standing of {row.organization.name} is repriced{band_note}",
                subject=row.organization.name,
                occurred_at=row.created_at,
                category=row.get_cause_display(),
            )
        )
    return items


def _pardon_items(society_ids: set[int], *, limit: int) -> list[PublicFeedItem]:
    """A lord's pardons (#1826) — public acts, surfaced to the enforcing scope."""
    from world.justice.models import PardonGrant  # noqa: PLC0415

    grants = (
        PardonGrant.objects.filter(society_id__in=society_ids)
        .select_related("target_persona", "granter_persona", "area")
        .order_by("-created_date")[:limit]
    )
    return [
        PublicFeedItem(
            kind=FeedItemKind.PARDON,
            headline=(
                f"{grant.granter_persona.name} pardons {grant.target_persona.name} "
                f"in {grant.area.name}"
            ),
            subject=grant.target_persona.name,
            occurred_at=grant.created_date,
            category=None,
        )
        for grant in grants
    ]


def _verdict_items(society_ids: set[int], *, limit: int) -> list[PublicFeedItem]:
    """Sentenced verdicts (#2378 Task 5) — public acts, surfaced to the enforcing scope.

    Neutral procedural wording ONLY: the headline names the sentence kind (a
    fixed, non-narrative label — "Imprisonment", "Public Humiliation", …), never
    what a humiliation sentence specifically consisted of. There is no such
    narrative data on ``JusticeCase`` to leak; Dan authors any real humiliation
    copy personally, outside this mechanical feed row.
    """
    from world.justice.constants import CaseStatus, SentenceKind, Verdict  # noqa: PLC0415
    from world.justice.models import JusticeCase  # noqa: PLC0415

    cases = (
        JusticeCase.objects.filter(society_id__in=society_ids, status=CaseStatus.TRIED)
        .exclude(verdict=Verdict.ACQUITTED)
        .select_related("persona")
        .order_by("-resolved_at")[:limit]
    )
    return [
        PublicFeedItem(
            kind=FeedItemKind.VERDICT,
            headline=(
                f"PLACEHOLDER: {case.persona.name} sentenced "
                # JusticeCase.sentence_kind carries no `choices=` (unlike
                # SentenceLadderRung's), so get_FOO_display() doesn't exist —
                # the TextChoices member's own .label is the display string.
                f"({SentenceKind(case.sentence_kind).label})"
            ),
            subject=case.persona.name,
            occurred_at=case.resolved_at,
            category=None,
        )
        for case in cases
    ]


def public_feed_for(persona: Persona, *, limit: int = _DEFAULT_LIMIT) -> list[PublicFeedItem]:
    """Recent public events the persona's societies are aware of, newest first (viewer scope)."""
    return public_feed_for_societies(_viewer_society_ids(persona), limit=limit)


def hub_feed_for_room(
    room: ObjectDB | None, *, limit: int = _DEFAULT_LIMIT
) -> list[PublicFeedItem]:
    """The civic-hub scope (#1450): the local slice of awareness at ``room``.

    Resolves the room's local societies via the #1464 ancestor walk
    (``societies_for_area``) — a pure reader; whether the room actually carries a
    Notice Board / Town Crier feature is the *caller's* gate (the echo, the
    ``tidings local`` verb, and the room-state ``hub`` block all check it).
    """
    if room is None:
        return []
    from world.areas.services import get_room_profile, societies_for_area  # noqa: PLC0415

    profile = get_room_profile(room)
    societies = societies_for_area(profile.area)
    items = public_feed_for_societies([society.pk for society in societies], limit=limit)
    birthdays = _birthday_items(limit=limit)
    if not birthdays:
        return items
    merged = items + birthdays
    merged.sort(key=lambda item: item.occurred_at, reverse=True)
    return merged[:limit]


# Upcoming-birthday window for the Town Crier digest (#2756): 3 IC weeks = 1 RL
# week at the 3:1 clock ratio. PLACEHOLDER tuning.
_BIRTHDAY_WINDOW_IC_DAYS = 21


def _birthday_items(*, limit: int) -> list[PublicFeedItem]:
    """Upcoming birthdays of active, living characters (#2756).

    A crier-scope-only source (birthdays are civic notables, not
    society-gossip rows): Active-roster shelf + ALIVE + non-dormant sheets
    whose celebrated (month, day) falls within the next 3 IC weeks. Merge-on-
    read like every other tidings source — no model, no cron.
    """
    from datetime import timedelta  # noqa: PLC0415

    from django.db.models import Q  # noqa: PLC0415

    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.character_sheets.types import ActivityState, LifecycleState  # noqa: PLC0415
    from world.game_clock.services import get_ic_now  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415

    ic_now = get_ic_now()
    if ic_now is None:
        return []

    day_filter = Q()
    for offset in range(_BIRTHDAY_WINDOW_IC_DAYS):
        day = ic_now + timedelta(days=offset)
        day_filter |= Q(birthday_month=day.month, birthday_day=day.day)

    sheets = CharacterSheet.objects.filter(
        day_filter,
        lifecycle_state=LifecycleState.ALIVE,
        activity_state=ActivityState.ACTIVE,
        roster_entry__roster__roster_type=RosterType.ACTIVE,
    ).select_related("character")[:limit]

    return [
        PublicFeedItem(
            kind=FeedItemKind.BIRTHDAY,
            headline=(
                f"Upcoming: {sheet.character.db_key}'s birthday, "
                f"{format_ic_month_day(sheet.birthday_month, sheet.birthday_day)}"
            ),
            subject=sheet.character.db_key,
            occurred_at=ic_now,
            category=None,
        )
        for sheet in sheets
    ]


def house_feed_for(organization, *, limit: int = _DEFAULT_LIMIT) -> list[PublicFeedItem]:
    """The house feed (#1884): what the household hears about its own people.

    Replaces Arx 1's org informs with a pull feed. Scope is the org's active
    members' personas: their deeds (regardless of which societies know yet —
    the household always hears of its own) and revealed scandals about their
    characters. No feed model — same query-and-merge as the public feed.
    """
    member_persona_ids = (
        OrganizationMembership.objects.active()
        .filter(organization=organization)
        .values("persona_id")
    )
    deeds = (
        LegendEntry.objects.filter(persona_id__in=member_persona_ids, is_active=True)
        .select_related("persona")
        .prefetch_related("archetypes")  # noqa: PREFETCH_STRING — no to_attr on SharedMemoryModel
        .order_by("-updated_at")[:limit]
    )
    sheet_ids = (
        OrganizationMembership.objects.active()
        .filter(organization=organization)
        .values("persona__character_sheet_id")
    )
    scandals = (
        Secret.objects.filter(subject_sheet_id__in=sheet_ids, societies_exposed__isnull=False)
        .select_related("subject_sheet__character")
        .prefetch_related("archetypes")  # noqa: PREFETCH_STRING — no to_attr on SharedMemoryModel
        .order_by("-updated_date")
        .distinct()[:limit]
    )
    crises = _open_crisis_items(organization, limit=limit)
    proclamations = _proclamation_items(organization, limit=limit)
    stature_shifts = _stature_shift_items(organization, limit=limit)
    items = (
        [_deed_item(entry) for entry in deeds]
        + [_scandal_item(secret) for secret in scandals]
        + crises
        + proclamations
        + stature_shifts
    )
    items.sort(key=lambda item: item.occurred_at, reverse=True)
    return items[:limit]


def _stature_shift_items(organization, *, limit: int) -> list[PublicFeedItem]:
    """Recent stature movements the household would talk about (#3091).

    Weekly bookkeeping causes (convergence/recompute) stay off the feed;
    deaths, pacts, whispers, crises and band changes are news.
    """
    from world.societies.houses.constants import StatureShiftCause  # noqa: PLC0415
    from world.societies.houses.models import StatureShift  # noqa: PLC0415

    quiet = (StatureShiftCause.CONVERGENCE, StatureShiftCause.RECOMPUTE)
    rows = (
        StatureShift.objects.filter(organization=organization)
        .exclude(cause__in=quiet)
        .select_related("subject_kinsperson", "subject_persona")
        .order_by("-created_at")[:limit]
    )
    items = []
    for row in rows:
        subject = ""
        if row.subject_kinsperson is not None:
            subject = row.subject_kinsperson.display_name
        elif row.subject_persona is not None:
            subject = row.subject_persona.name
        delta = row.delta_perceived or row.delta_true
        direction = _stature_direction(delta)
        items.append(
            PublicFeedItem(
                kind=FeedItemKind.STATURE,
                headline=f"{organization.name}'s standing {direction}: {row.get_cause_display()}",
                subject=subject or organization.name,
                occurred_at=row.created_at,
                category=row.get_cause_display(),
            )
        )
    return items


def _proclamation_items(organization, *, limit: int) -> list[PublicFeedItem]:
    """Recent proclamations by the household or in its name (#2842).

    The headline is stance + speaker — pure mechanical fields. The prose is
    carried as the item subject line for display, NEVER interpreted.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.societies.models import OrganizationMembership, Proclamation  # noqa: PLC0415

    member_persona_ids = (
        OrganizationMembership.objects.active()
        .filter(organization=organization)
        .values("persona_id")
    )
    rows = (
        Proclamation.objects.filter(Q(org=organization) | Q(issuer_id__in=member_persona_ids))
        .select_related("issuer", "stance", "org")
        .order_by("-issued_at")[:limit]
    )
    return [
        PublicFeedItem(
            kind=FeedItemKind.PROCLAMATION,
            headline=(
                f"{row.issuer.name} proclaims {row.stance.name}"
                + (f" for {row.org.name}" if row.org_id else "")
            ),
            subject=row.issuer.name,
            occurred_at=row.issued_at,
            category=row.stance.name,
        )
        for row in rows
    ]


def _open_crisis_items(organization, *, limit: int) -> list[PublicFeedItem]:
    """Open SURFACED crises on the org's domains or the org itself (#2238, #2837).

    A still-covert generated crisis never reaches the public feed — spy
    sweeps (CrisisIntel) are the only early sight of it.
    """
    from django.db.models import Q  # noqa: PLC0415
    from django.utils import timezone  # noqa: PLC0415

    from world.societies.houses.models import DomainCrisis  # noqa: PLC0415

    crises = (
        DomainCrisis.objects.filter(
            Q(domain__owner_org=organization) | Q(org=organization),
            resolved_at__isnull=True,
        )
        .filter(Q(surfaces_at__isnull=True) | Q(surfaces_at__lte=timezone.now()))
        .select_related("domain", "org", "crisis_type")
        .order_by("-opened_at")[:limit]
    )
    return [
        PublicFeedItem(
            kind=FeedItemKind.CRISIS,
            headline=(
                f"{crisis.crisis_type.name if crisis.crisis_type else 'Crisis'} "
                f"in {crisis.target_label}"
            ),
            subject=crisis.target_label,
            occurred_at=crisis.opened_at,
            category=crisis.get_severity_display(),
        )
        for crisis in crises
    ]

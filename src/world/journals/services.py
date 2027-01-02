"""Service functions for the journal system."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import BooleanField, Case, Count, Prefetch, Q, Value, When
from django.utils import timezone
from evennia.accounts.models import AccountDB

from world.achievements.models import StatDefinition
from world.achievements.services import increment_stat
from world.character_sheets.types import PosthumousJournalDisposition, RetortConsent
from world.game_clock.services import get_ic_now
from world.journals.constants import (
    CONDEMN_GIVEN_XP,
    CONDEMN_RECEIVED_XP,
    JOURNAL_POST_XP,
    PRAISE_GIVEN_XP,
    PRAISE_RECEIVED_XP,
    RETORT_GIVEN_XP,
    RETORT_RECEIVED_XP,
    JournalKind,
    PosthumousOverride,
    ResponseType,
)
from world.journals.models import JournalBequestGrant, JournalEntry, JournalTag, WeeklyJournalXP
from world.journals.types import JournalError, JournalSettings
from world.progression.services.awards import award_xp
from world.roster.selectors import sheets_played_by_players

if TYPE_CHECKING:
    from datetime import datetime

    from django.db.models import QuerySet

    from evennia_extensions.models import PlayerData
    from world.character_sheets.models import CharacterSheet
    from world.estates.models import EstateSettlement
    from world.scenes.models import Persona


def player_for_sheet(sheet: CharacterSheet) -> PlayerData | None:
    """The PlayerData currently playing this character sheet, or None (#2996).

    Mirrors ``world.scenes.block_services._sheet_player``'s walk (this app's own copy — no
    cross-app dependency on ``world.scenes`` for the resolution itself); reused by
    ``world.journals.views`` for the mute-filtered author's-view read path, so this one stays
    unprefixed rather than following the private-per-module convention the block/mute service
    pair uses for their own persona-keyed sibling.
    """
    from django.core.exceptions import ObjectDoesNotExist

    try:
        roster_entry = sheet.roster_entry
    except ObjectDoesNotExist:
        return None
    if roster_entry is None:
        return None
    current = roster_entry.current_tenure
    return current.player_data if current is not None else None


def _paying_account(sheet: CharacterSheet) -> AccountDB | None:
    """The account playing ``sheet`` right now, or None between players (#4132).

    Not ``sheet.character.db_account``: Evennia clears that when the last session unpuppets,
    so a player posting from the web without a puppet would earn no XP.
    """
    player = player_for_sheet(sheet)
    return player.account if player is not None else None


def exclude_blocked_and_muted_authors(
    queryset: QuerySet[JournalEntry], *, viewer_account: Any
) -> QuerySet[JournalEntry]:
    """Exclude blocked/muted authors' entries from a journal feed queryset (#2996 Decision 2).

    ``viewer_account`` is typed loosely (mirrors ``block_services.hidden_persona_ids_for_viewer``)
    because DRF's ``request.user`` is ``AbstractBaseUser | AnonymousUser``, not this project's
    ``AccountDB`` — the ``is_authenticated``/``player_data`` duck-typing below works for either.

    An account-level Block hides journals **both directions** — mirrors
    ``block_services.blocked_player_ids_for``'s symmetric contract (partner ids regardless of
    who blocked whom), so calling this for either side of a block excludes the other's entries.
    A Mute is **one-way** and about one character: it drops the entries of the characters *this*
    viewer muted, and never those of the same player's others (ADR-6074).

    Batched (the Task 1/2 idiom), not per-row: one ``.exclude()`` against the author's *current*
    player, found by ``roster.selectors.sheets_played_by_players`` (mirrors
    ``block_services.hidden_persona_ids_for_viewer``'s account-level branch). Fail-open — no
    filtering — for an anonymous viewer or one with no ``PlayerData`` yet, matching every other
    #2996 seam's policy.
    """
    if viewer_account is None or not viewer_account.is_authenticated:
        return queryset
    try:
        viewer_player = viewer_account.player_data
    except AttributeError:
        return queryset

    from world.scenes.block_services import blocked_player_ids_for
    from world.scenes.mute_services import muted_sheet_ids_for

    if muted_ids := muted_sheet_ids_for(viewer_player):
        queryset = queryset.exclude(author_id__in=muted_ids)
    if blocked_ids := blocked_player_ids_for(viewer_player):
        queryset = queryset.exclude(author__in=sheets_played_by_players(blocked_ids))
    return queryset


def visible_entries_q(*, viewer_sheet: CharacterSheet | None, is_staff: bool) -> Q:
    """The one visibility rule (#3941 Decision 1) as a ``Q`` for list-style reads.

    Public, or revealed at settlement, or the viewer's own, or (staff) everything. The
    bequest read is a separate path (``JournalEntryFilter.filter_deceased``) and stays so.
    """
    if is_staff:
        return Q()
    q = Q(is_public=True) | Q(revealed_at__isnull=False)
    if viewer_sheet is not None:
        q |= Q(author_id=viewer_sheet.pk)
    return q


def entries_readable_by(
    queryset: QuerySet[JournalEntry], *, viewer_sheet: CharacterSheet | None, viewer_account: Any
) -> QuerySet[JournalEntry]:
    """``queryset`` cut to what this reader may list: visible, and by nobody blocked or muted."""
    is_staff = viewer_account is not None and viewer_account.is_staff
    visible = queryset.filter(visible_entries_q(viewer_sheet=viewer_sheet, is_staff=is_staff))
    return exclude_blocked_and_muted_authors(visible, viewer_account=viewer_account)


def can_retort(*, viewer_sheet: CharacterSheet | None, author: CharacterSheet) -> bool:
    """Whether ``viewer_sheet`` may Retort or Condemn ``author``'s entries (ADR-0307).

    True when the author's ``retort_consent`` is ANYONE, or the two hold mutual hostile
    labels (#3957) — see ``annotate_can_retort`` below for the same rule written as SQL
    for a whole page of rows at once.
    """
    if viewer_sheet is None or viewer_sheet.pk == author.pk:
        return False
    if author.retort_consent == RetortConsent.ANYONE:
        return True
    from world.relationships.services import mutual_hostile

    # A journal is written under the character's own name, so their own faces are read.
    return mutual_hostile(
        viewer_sheet,
        author,
        a_face=viewer_sheet.primary_persona,
        b_face=author.primary_persona,
    )


def annotate_can_retort(
    queryset: QuerySet[JournalEntry], viewer_sheet: CharacterSheet | None
) -> QuerySet[JournalEntry]:
    """``can_retort`` as a ``viewer_can_retort`` annotation, for list-style reads (#3941).

    The query-shaped twin of ``can_retort`` above, which stays the single source of the
    predicate's MEANING: change the rule there and change it here in the same breath (
    ``world.journals.tests.test_views.CanRetortAnnotationTests`` asserts the two agree).
    A feed serializing the predicate per row would otherwise run one EXISTS per entry;
    this folds all of them into the list query itself, so the query count no longer grows
    with the page size. The rivalry leg reads mutual hostile labels (#3957) via
    ``mutual_hostile_expression``.
    """
    if viewer_sheet is None:
        return queryset.annotate(viewer_can_retort=Value(False, output_field=BooleanField()))

    from world.relationships.services import mutual_hostile_expression

    return queryset.annotate(
        viewer_can_retort=Case(
            When(author_id=viewer_sheet.pk, then=Value(False)),
            When(author__retort_consent=RetortConsent.ANYONE, then=Value(True)),
            default=mutual_hostile_expression(viewer_sheet, "author_id"),
            output_field=BooleanField(),
        )
    )


def set_retort_consent(*, sheet: CharacterSheet, consent: str) -> CharacterSheet:
    """Set who may Retort or Condemn this character's entries (#3941)."""
    if consent not in RetortConsent.values:
        raise JournalError(JournalError.INVALID_CONSENT)
    sheet.retort_consent = consent
    sheet.save(update_fields=["retort_consent"])
    return sheet


def mark_journals_visited(*, sheet: CharacterSheet, at: datetime) -> None:
    """Record that this character opened the stream at ``at`` (#3941)."""
    sheet.journals_visited_at = at
    sheet.save(update_fields=["journals_visited_at"])


def journal_settings(*, sheet: CharacterSheet) -> JournalSettings:
    """The owner's preferences and this week's writing count, for the page header/desk."""
    tracker = WeeklyJournalXP.objects.filter(character_sheet=sheet).first()
    from world.game_clock.week_services import get_current_game_week

    posts = 0
    if tracker is not None and not tracker.needs_reset(get_current_game_week()):
        posts = tracker.posts_this_week
    return JournalSettings(
        posthumous_journal_disposition=sheet.posthumous_journal_disposition,
        retort_consent=sheet.retort_consent,
        posts_this_week=posts,
        rewarded_posts_per_week=len(JOURNAL_POST_XP),
    )


def _get_or_reset_weekly_tracker(
    character_sheet: CharacterSheet,
) -> WeeklyJournalXP:
    """Get weekly XP tracker, resetting if the game week has changed."""
    from world.game_clock.week_services import get_current_game_week

    current_week = get_current_game_week()
    tracker, created = WeeklyJournalXP.objects.select_for_update().get_or_create(
        character_sheet=character_sheet,
        defaults={"game_week": current_week},
    )
    if not created and tracker.needs_reset(current_week):
        tracker.reset_week(current_week)
    return tracker


def _emit_stats(character_sheet: CharacterSheet, *stat_keys: str) -> None:
    """Increment achievement stats by key, skipping any that don't exist yet."""
    stats = StatDefinition.objects.filter(key__in=stat_keys)
    for stat in stats:
        increment_stat(character_sheet, stat)


def create_journal_entry(  # noqa: PLR0913 - explicit content/visibility/tag/override kwargs
    *,
    author: CharacterSheet,
    title: str,
    body: str,
    is_public: bool,
    tags: list[str] | None = None,
    posthumous_override: str = PosthumousOverride.INHERIT,
    award_weekly_xp: bool = True,
    kind: str = JournalKind.ENTRY,
    about: Persona | None = None,
) -> JournalEntry:
    """
    Create a journal entry, optionally awarding weekly XP.

    Args:
        author: The character writing the entry.
        title: Entry title.
        body: Entry body text.
        is_public: Whether the entry is publicly visible.
        tags: Optional list of tag names to attach.
        posthumous_override: Per-entry disposition override (#3287); INHERIT by default.
        award_weekly_xp: #3466 — when False, skip the weekly-post-count XP award
            (and its tracker write) entirely. An honoring journal written as
            part of the Rite of Honors is not the author's own weekly post and
            must not consume their post-count XP.
        about: The face this entry is about, if any (#3941, #5403).

    Returns:
        The created JournalEntry.
    """
    with transaction.atomic():
        # Peek, don't read: a plain dict lookup never triggers the ``introductions``
        # cached property's query. Only an already-warm cache needs the append below -
        # a cold one reloads fresh (entry included) whenever something next reads it.
        cached_introductions = author.__dict__.get("introductions")
        entry = JournalEntry.objects.create(
            author=author,
            title=title,
            body=body,
            is_public=is_public,
            posthumous_override=posthumous_override,
            kind=kind,
            about_id=about.character_sheet_id if about else None,
            about_persona=about,
            ic_timestamp=get_ic_now(),
        )
        if cached_introductions is not None and kind != JournalKind.ENTRY:
            author.introductions = [*cached_introductions, entry]

        # One tag for spellings that differ in case or outer spaces; blank ones are dropped.
        names = dict.fromkeys(tag.strip().lower() for tag in tags or ())
        names.pop("", None)
        if names:
            JournalTag.objects.bulk_create([JournalTag(entry=entry, name=name) for name in names])

        if award_weekly_xp:
            tracker = _get_or_reset_weekly_tracker(author)
            tracker.posts_this_week += 1
            tracker.save(update_fields=["posts_this_week"])

            # Award XP based on post count this week (0-indexed)
            post_index = tracker.posts_this_week - 1
            if post_index < len(JOURNAL_POST_XP):
                xp_amount = JOURNAL_POST_XP[post_index]
                account = _paying_account(author)
                if account is not None:
                    award_xp(
                        account=account,
                        amount=xp_amount,
                        description=f"Journal post: {title}",
                        character=author,
                    )

        stat_keys = ["journals.total_written"]
        if is_public:
            stat_keys.append("journals.total_public")
        _emit_stats(author, *stat_keys)

    return entry


def _award_response_xp(  # noqa: PLR0913 - the character is a required attribution, not an option
    tracker: WeeklyJournalXP,
    flag_field: str,
    account: AccountDB | None,
    amount: int,
    description: str,
    character: CharacterSheet,
) -> None:
    """Award response XP if not already awarded this week (nothing when no one plays it)."""
    if account is not None and not getattr(tracker, flag_field):
        setattr(tracker, flag_field, True)
        tracker.save(update_fields=[flag_field])
        award_xp(account=account, amount=amount, description=description, character=character)


def create_journal_response(
    *,
    author: CharacterSheet,
    parent: JournalEntry,
    response_type: ResponseType,
    title: str,
    body: str,
) -> JournalEntry:
    """
    Create a praise or retort response to a journal entry.

    Responses are always public. Cannot respond to private entries
    or to your own entries.

    Args:
        author: The character writing the response.
        parent: The journal entry being responded to.
        response_type: One of ResponseType choices.
        title: Response title.
        body: Response body text.

    Returns:
        The created JournalEntry response.

    Raises:
        ValueError: If the parent is private or authored by the same
            character.
    """
    if not parent.is_public:
        raise JournalError(JournalError.PRIVATE_PARENT)

    if parent.author_id == author.pk:
        raise JournalError(JournalError.SELF_RESPONSE)

    if response_type in (ResponseType.RETORT, ResponseType.CONDEMN) and not can_retort(
        viewer_sheet=author, author=parent.author
    ):
        # ADR-0307: neutral, same message as a block — a refusal never says why.
        raise JournalError(JournalError.UNAVAILABLE)

    # #2996 Decision 2 — an account-level block between the responder and the parent's author
    # rejects the response with the shared neutral UNAVAILABLE message (never names blocking;
    # "closed to you" already has many innocent causes here). Fail-open when either side has no
    # current player (can't prove a block, so don't manufacture one).
    from world.scenes.block_services import account_block_active

    author_player = player_for_sheet(author)
    parent_author_player = player_for_sheet(parent.author)
    if (
        author_player is not None
        and parent_author_player is not None
        and account_block_active(player_a=author_player, player_b=parent_author_player)
    ):
        raise JournalError(JournalError.UNAVAILABLE)

    with transaction.atomic():
        entry = JournalEntry.objects.create(
            author=author,
            title=title,
            body=body,
            is_public=True,
            parent=parent,
            response_type=response_type,
            ic_timestamp=get_ic_now(),
        )

        author_tracker = _get_or_reset_weekly_tracker(author)
        receiver_tracker = _get_or_reset_weekly_tracker(parent.author)

        author_account = _paying_account(author)
        receiver_account = _paying_account(parent.author)

        if response_type == ResponseType.PRAISE:
            _award_response_xp(
                author_tracker,
                "praised_this_week",
                author_account,
                PRAISE_GIVEN_XP,
                f"Praised: {parent.title}",
                author,
            )
            _award_response_xp(
                receiver_tracker,
                "was_praised_this_week",
                receiver_account,
                PRAISE_RECEIVED_XP,
                f"Received praise on: {parent.title}",
                parent.author,
            )
            _emit_stats(author, "journals.praises_given")
            _emit_stats(parent.author, "journals.praises_received")
        elif response_type == ResponseType.RETORT:
            _award_response_xp(
                author_tracker,
                "retorted_this_week",
                author_account,
                RETORT_GIVEN_XP,
                f"Retorted: {parent.title}",
                author,
            )
            _award_response_xp(
                receiver_tracker,
                "was_retorted_this_week",
                receiver_account,
                RETORT_RECEIVED_XP,
                f"Received retort on: {parent.title}",
                parent.author,
            )
            _emit_stats(author, "journals.retorts_given")
            _emit_stats(parent.author, "journals.retorts_received")
        else:
            # CONDEMN shares retort's weekly flags and stats (Decision 13): it is the
            # same weekly antagonism budget, not a separate one.
            _award_response_xp(
                author_tracker,
                "retorted_this_week",
                author_account,
                CONDEMN_GIVEN_XP,
                f"Condemned: {parent.title}",
                author,
            )
            _award_response_xp(
                receiver_tracker,
                "was_retorted_this_week",
                receiver_account,
                CONDEMN_RECEIVED_XP,
                f"Received condemnation on: {parent.title}",
                parent.author,
            )
            _emit_stats(author, "journals.retorts_given")
            _emit_stats(parent.author, "journals.retorts_received")

    return entry


def edit_journal_entry(  # noqa: PLR0913 - explicit content/metadata kwargs, mirrors create
    *,
    entry: JournalEntry,
    title: str | None = None,
    body: str | None = None,
    posthumous_override: str | None = None,
    about: Persona | None = None,
    clear_about: bool = False,
) -> JournalEntry:
    """
    Edit an existing journal entry. Sets edited_at timestamp for title/body edits.

    ``posthumous_override`` (#3287) and ``about``/``clear_about`` (#3941) are metadata,
    not editorial content — changing them alone never stamps ``edited_at``.

    Raises:
        ValueError: If the entry is a response (praise/retort).
    """
    if entry.response_type:
        raise JournalError(JournalError.EDIT_RESPONSE)

    update_fields: list[str] = []
    if title is not None:
        entry.title = title
        update_fields.append("title")
    if body is not None:
        entry.body = body
        update_fields.append("body")
    if title is not None or body is not None:
        entry.edited_at = timezone.now()
        update_fields.append("edited_at")
    if posthumous_override is not None:
        entry.posthumous_override = posthumous_override
        update_fields.append("posthumous_override")
    if clear_about or about is not None:
        entry.about_id = None if clear_about else about.character_sheet_id
        entry.about_persona = None if clear_about else about
        entry.about_face_name = "" if clear_about else about.name
        update_fields.extend(["about", "about_persona", "about_face_name"])
    if update_fields:
        entry.save(update_fields=update_fields)
    return entry


def set_sheet_posthumous_disposition(*, sheet: CharacterSheet, disposition: str) -> CharacterSheet:
    """Set a character's sheet-level default posthumous journal disposition (#3287)."""
    sheet.posthumous_journal_disposition = disposition
    sheet.save(update_fields=["posthumous_journal_disposition"])
    return sheet


def reveal_journals_for_settlement(sheet: CharacterSheet, settlement: EstateSettlement) -> int:
    """Stamp ``revealed_at``/``revealed_by_settlement`` on the sheet's REVEAL-effective
    private entries (#3287 Decision 2). Called from ``estates.services.execute_settlement`` —
    the shipped, timer-backed death pipeline — never from any other path.

    - Never mutates ``is_public``; authorship history stays true.
    - Idempotent: only entries with ``revealed_at__isnull=True`` are considered, so a re-run
      never re-stamps (settlement itself is already first-door-wins idempotent, but this
      guard is cheap insurance).
    - SEAL-effective entries are excluded entirely, never touched.

    Returns the number of entries revealed.
    """
    candidates = JournalEntry.objects.filter(
        author=sheet, is_public=False, revealed_at__isnull=True
    ).select_related("author")
    now = timezone.now()
    revealed_count = 0
    for entry in candidates:
        if entry.effective_posthumous_disposition() != PosthumousOverride.REVEAL:
            continue
        entry.revealed_at = now
        entry.revealed_by_settlement = settlement
        entry.save(update_fields=["revealed_at", "revealed_by_settlement"])
        revealed_count += 1
    return revealed_count


def grant_journal_bequest(
    *,
    recipient_sheet: CharacterSheet,
    deceased_sheet: CharacterSheet,
    settlement: EstateSettlement,
) -> JournalBequestGrant:
    """Grant read access to a deceased sheet's non-sealed private entries (#3287 Decision 3).

    Called from ``estates.services.execute_settlement`` when the deceased's will carries a
    ``BequestKind.WRITINGS`` line. Idempotent per (recipient, deceased) pair via
    ``get_or_create`` backed by the model's unique constraint — a settlement re-run never
    mints a duplicate (first-door-wins already guards against that at the caller too).
    """
    grant, _created = JournalBequestGrant.objects.get_or_create(
        recipient_sheet=recipient_sheet,
        deceased_sheet=deceased_sheet,
        defaults={"created_by_settlement": settlement},
    )
    return grant


def sealed_effective_q() -> Q:
    """A ``Q`` matching ``JournalEntry`` rows whose EFFECTIVE posthumous disposition is SEAL.

    SEAL always wins (#3287 Decision 3) — used to exclude sealed entries from a bequest
    recipient's read of a deceased's corpus, regardless of the sheet-level default.
    """
    return Q(posthumous_override=PosthumousOverride.SEAL) | Q(
        posthumous_override=PosthumousOverride.INHERIT,
        author__posthumous_journal_disposition=PosthumousJournalDisposition.SEAL,
    )


def has_journal_bequest_grant(*, recipient_sheet: CharacterSheet, deceased_sheet_id: int) -> bool:
    """Whether ``recipient_sheet`` holds a bequest grant over ``deceased_sheet_id``'s writings."""
    return JournalBequestGrant.objects.filter(
        recipient_sheet=recipient_sheet, deceased_sheet_id=deceased_sheet_id
    ).exists()


def entry_visible_via_bequest(entry: JournalEntry, viewer_sheet: CharacterSheet | None) -> bool:
    """Whether ``viewer_sheet`` may read ``entry`` under a bequest grant (retrieve path).

    SEAL beats a grant — checked first so a sealed entry never needs the grant query.
    """
    if viewer_sheet is None:
        return False
    if entry.effective_posthumous_disposition() == PosthumousOverride.SEAL:
        return False
    return has_journal_bequest_grant(
        recipient_sheet=viewer_sheet, deceased_sheet_id=entry.author_id
    )


def base_entries_queryset() -> QuerySet[JournalEntry]:
    """The annotated/prefetched base queryset every list-style journal read builds on.

    Extracted from ``JournalEntryViewSet._get_base_queryset`` (#3287) so
    ``JournalEntryFilter.filter_deceased`` gets the same tag prefetch + response_count
    annotation the serializer needs, without ``world.journals.filters`` importing
    ``world.journals.views`` (would create a filters.py <-> views.py import cycle).
    """
    return (
        JournalEntry.objects.select_related("author__character", "about_persona")
        .prefetch_related(
            Prefetch("tags", queryset=JournalTag.objects.all(), to_attr="cached_tags"),
        )
        .annotate(response_count=Count("responses"))
        .order_by("-created_at")
        .distinct()
    )

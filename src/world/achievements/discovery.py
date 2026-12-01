"""Shared discovery-announcement helpers for the achievements system.

Two entry points:

``announce_achievement`` — sends one NarrativeMessage for an achievement ceremony:
gamewide (all active player sheets) when ``is_first`` else personal (earners only).
The caller supplies both message bodies; the discoverer is never named in the
first-ever body.

``announce_access_change`` — notifies a character about techniques/capabilities
gained or lost from any source, then fires first-ever discovery for each gained item
that carries a non-null ``discovery_achievement`` FK.  Capability handling is
identical regardless of source — never branch on covenant (spec Decision 11).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.achievements.constants import AccessChangeSource
from world.achievements.services import can_earn_achievements, grant_achievement

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet


def announce_achievement(
    earners,
    *,
    is_first,
    first_body,
    personal_body,
    category,
):
    """Send the gamewide-vs-personal achievement ceremony message.

    First-ever (``is_first``): gamewide to every active player character sheet,
    using ``first_body`` (which must NOT name the discoverer). Otherwise:
    personal, to ``earners``, using ``personal_body``.
    """
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    if is_first:
        from world.roster.selectors import active_player_character_sheets  # noqa: PLC0415

        recipients = active_player_character_sheets()
        body = first_body
    else:
        recipients = list(earners)
        body = personal_body
    send_narrative_message(recipients=recipients, body=body, category=category, sender_account=None)


def _names(items):
    """Return a comma-separated display string of item names."""
    return ", ".join(i.name for i in items)


def announce_access_change(character_sheet, *, gained, lost, source):
    """Tell the player about techniques/capabilities gained/lost from any source,
    and fire first-ever Discovery for each gained item that is discoverable.

    ``gained``/``lost``: content instances (Techniques and/or CapabilityTypes),
    mixed, from any mechanism. Capability handling is identical regardless of
    source — never branch on covenant (spec Decision 11).
    """
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    lead = AccessChangeSource(source).label
    parts = []
    if gained:
        parts.append(f"Through {lead}, you can now use: {_names(gained)}.")
    if lost:
        parts.append(f"You can no longer use: {_names(lost)}.")
    if parts:
        send_narrative_message(
            recipients=[character_sheet],
            body=" ".join(parts),
            category=NarrativeCategory.ABILITY,
            sender_account=None,
        )
    fire_first_discoveries(character_sheet, gained)


def fire_first_discoveries(
    character_sheet: CharacterSheet,
    gained: list[object],
    *,
    first_body: str | None = None,
    personal_body: str | None = None,
) -> None:
    """Fire the discovery ceremony for each discoverable item in ``gained`` (ADR-0016).

    The second half of ``announce_access_change``, callable alone by a seam that
    tells the player about the gain itself (the Audere ultimate reveal, #4098).
    ``first_body`` and ``personal_body`` are format strings holding ``{name}``;
    when given they replace the default ceremony bodies.
    """
    # Same current-tenure, non-staff gate as the grant_achievement chokepoint (#3024).
    if not can_earn_achievements(character_sheet):
        return

    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415

    excluded_ids = _cg_catalog_exclusions(gained)

    for item in gained:
        # Only DiscoverableContent subclasses carry discovery_achievement;
        # CapabilityType grants never do.
        from world.achievements.models import DiscoverableContent  # noqa: PLC0415

        ach = item.discovery_achievement if isinstance(item, DiscoverableContent) else None
        if ach is None or (type(item), item.pk) in excluded_ids:
            continue
        from world.achievements.models import CharacterAchievement  # noqa: PLC0415

        if CharacterAchievement.objects.filter(
            achievement=ach, character_sheet=character_sheet
        ).exists():
            continue
        is_first = not CharacterAchievement.objects.filter(achievement=ach).exists()
        grant_achievement(ach, [character_sheet])
        name = item.name
        announce_achievement(
            [character_sheet],
            is_first=is_first,
            first_body=(
                first_body.format(name=name)
                if first_body is not None
                else f"For the first time in recorded history, a character has manifested {name}."
            ),
            personal_body=(
                personal_body.format(name=name)
                if personal_body is not None
                else f"You have manifested {name}."
            ),
            category=NarrativeCategory.ABILITY,
        )


def _cg_catalog_exclusions(gained):
    """(type, pk) pairs for ``gained`` items reachable through a CG catalog table.

    Common knowledge — nearly every character reaches this content automatically at
    character creation, so it never fires the discovery ceremony regardless of the
    route (CG grant, research, teaching) or timing used to reach it (#2899). Keyed by
    (type, pk) rather than bare pk so a CodexEntry and a Technique that happen to share
    a numeric pk (different tables, independent auto-increment) can't collide.
    """
    from world.codex.models import CodexEntry  # noqa: PLC0415
    from world.magic.models import Technique  # noqa: PLC0415

    codex_ids = [item.pk for item in gained if isinstance(item, CodexEntry)]
    technique_ids = [item.pk for item in gained if isinstance(item, Technique)]
    excluded = set()
    if codex_ids:
        excluded |= {(CodexEntry, pk) for pk in _cg_catalog_codex_entry_ids(codex_ids)}
    if technique_ids:
        excluded |= {(Technique, pk) for pk in _cg_catalog_technique_ids(technique_ids)}
    return excluded


def is_cg_catalog_content(item) -> bool:
    """True when ``item`` is common knowledge a character gets at creation (#4501).

    The public face of ``_cg_catalog_exclusions`` for a single codex entry or technique:
    callers that tell the player about a gain (the "this opens a technique" notice) skip
    it for the same content the discovery ceremony skips, so creation stays quiet.
    """
    return (type(item), item.pk) in _cg_catalog_exclusions([item])


def _cg_catalog_codex_entry_ids(entry_ids):
    """Entries granted by a Beginning/Tradition/Path/Distinction/Species/Resonance."""
    from django.db.models import Q  # noqa: PLC0415

    from world.codex.models import CodexEntry  # noqa: PLC0415

    return set(
        CodexEntry.objects.filter(pk__in=entry_ids)
        .filter(
            Q(beginnings_grants__isnull=False)
            | Q(tradition_grants__isnull=False)
            | Q(path_grants__isnull=False)
            | Q(distinction_grants__isnull=False)
            | Q(species__isnull=False)
            | Q(resonances__isnull=False)
        )
        .values_list("pk", flat=True)
        .distinct()
    )


def _cg_catalog_technique_ids(technique_ids):
    """Techniques in a Path's starter pool or a Tradition's special-technique set."""
    from django.db.models import Q  # noqa: PLC0415

    from world.magic.models import Technique  # noqa: PLC0415

    return set(
        Technique.objects.filter(pk__in=technique_ids)
        .filter(
            Q(granted_by_path_gifts__isnull=False) | Q(granted_by_tradition_gifts__isnull=False)
        )
        .values_list("pk", flat=True)
        .distinct()
    )

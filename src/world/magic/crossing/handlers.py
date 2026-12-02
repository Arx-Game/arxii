"""Concrete crossing-ceremony handlers (ADR-0094, #1987).

Each handler is registered against a ``TargetKind`` in ``world.magic.apps.ready()``.

- ``GiftCrossingHandler`` (GIFT) and ``CovenantRoleCrossingHandler``
  (COVENANT_ROLE) wrap the existing variant-discovery logic verbatim — no
  behavior change. They use ``AbstractSpecializedVariant`` (ADR-0055).
- ``TechniqueCrossingHandler`` (TECHNIQUE) executes a ceremony beat at the first
  crossing, so the crossing isn't silent.
- TRAIT, FACET, RELATIONSHIP_TRACK, RELATIONSHIP_CAPSTONE, MANTLE and SANCTUM use the
  ``_CrossingBeatHandler`` base: one narrative-only beat for the highest crossing a
  thread passed (ADR-0094: every kind gets a beat). Previously the base also opened a
  choice offer and auto-resolved skipped crossings; the options that offer held are
  thread perks now (``world.magic.services.perks``), bought with the points the thread's
  level earns, so a crossing offers nothing to resolve.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from world.magic.constants import TargetKind
from world.magic.crossing.ceremony import CeremonyNarrative, execute_ceremony_beat
from world.magic.services.threads import is_thread_crossing_level

if TYPE_CHECKING:
    from collections.abc import Iterable

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Thread
    from world.magic.specialization.models import AbstractSpecializedVariant
    from world.relationships.models import RelationshipLabel

logger = logging.getLogger(__name__)

#: The first PathStage crossing, as a thread level (#5091).
_FIRST_CROSSING_LEVEL = 30


def _crossed_levels(starting_level: int, new_level: int) -> list[int]:
    """Crossing levels a thread passed going from ``starting_level`` to ``new_level``.

    Crossings are thread levels 30, 60, 110, 160, 210 (``is_thread_crossing_level``,
    the Path crossings times ten), so 29 -> 30 crosses 30 and 0 -> 3 crosses nothing.
    """
    return [
        level
        for level in range(starting_level + 1, new_level + 1)
        if is_thread_crossing_level(level)
    ]


# ---------------------------------------------------------------------------
# Variant-discovery handlers (GIFT, COVENANT_ROLE) — wrap existing logic
# ---------------------------------------------------------------------------


def _parents_for(thread: Thread) -> Iterable:
    """Return the parent entities whose variants should be searched.

    Moved verbatim from ``world.covenants.discovery._parents_for``.

    - COVENANT_ROLE: the thread's ``target_covenant_role``.
    - GIFT: each ``Technique`` of the thread's ``target_gift``.
    """
    if thread.target_kind == TargetKind.COVENANT_ROLE:
        if thread.target_covenant_role_id is not None:
            return [thread.target_covenant_role]
        return []
    if thread.target_kind == TargetKind.GIFT:
        if thread.target_gift_id is not None:
            # The gift's own techniques AND its ancestors' (#2891) — a thread on
            # a child gift is the only thread its holder has, so variants on the
            # inherited techniques must be discoverable from it. Reads the
            # derived list rather than ``gift.techniques.all()`` per project
            # cached-property rule.
            return thread.target_gift.inherited_techniques
        return []
    if thread.target_kind == TargetKind.ORGANIZATION:
        if thread.target_organization_id is not None:
            org = thread.target_organization
            handler = org.gift_grants_handler
            # Only gifts whose supported-resonance set contains the thread's
            # resonance contribute techniques (so variants are only discovered
            # for techniques the member actually received).
            return handler.acquired_techniques_for(thread.resonance)
        return []
    return []


def _variant_model_for(target_kind: str) -> type[AbstractSpecializedVariant] | None:
    """Return the variant model class for a Thread target_kind, or None.

    Moved verbatim from ``world.covenants.discovery._variant_model_for``.
    """
    if target_kind == TargetKind.COVENANT_ROLE:
        from world.covenants.models import CovenantRole  # noqa: PLC0415

        return CovenantRole
    if target_kind == TargetKind.GIFT:
        from world.magic.specialization.models import TechniqueVariant  # noqa: PLC0415

        return TechniqueVariant
    if target_kind == TargetKind.ORGANIZATION:
        from world.magic.specialization.models import TechniqueVariant  # noqa: PLC0415

        return TechniqueVariant
    return None


class _VariantDiscoveryHandler:
    """Shared base for handlers that discover ``AbstractSpecializedVariant`` rows.

    GIFT, ORGANIZATION, and COVENANT_ROLE all use the same execute logic —
    they differ only in ``target_kind`` (which drives ``_parents_for`` and
    ``_variant_model_for``).
    """

    target_kind: str = ""

    def execute(self, *, thread: Thread, starting_level: int, new_level: int) -> None:
        if new_level <= starting_level:
            return

        variant_model = _variant_model_for(thread.target_kind)
        if variant_model is None:
            return

        sheet: CharacterSheet = thread.owner
        for parent in _parents_for(thread):
            newly = variant_model.newly_crossed_variants(
                parent,
                resonance_id=thread.resonance_id,
                starting_level=starting_level,
                new_level=new_level,
            )
            for variant in newly:
                _execute_variant_beat(sheet, variant)


class GiftCrossingHandler(_VariantDiscoveryHandler):
    """GIFT thread crossing handler — discovers technique variants.

    Wraps the existing variant-discovery logic for GIFT threads (ADR-0055,
    #1578). No behavior change from the original ``fire_variant_discoveries``.
    """

    target_kind = TargetKind.GIFT


class OrganizationCrossingHandler(_VariantDiscoveryHandler):
    """ORGANIZATION thread crossing handler — discovers technique variants.

    Mirrors ``GiftCrossingHandler``: the org's acquired gifts carry techniques,
    and ``TechniqueVariant`` rows specialize them by resonance at crossings.
    """

    target_kind = TargetKind.ORGANIZATION


class CovenantRoleCrossingHandler(_VariantDiscoveryHandler):
    """COVENANT_ROLE thread crossing handler — discovers sub-role variants.

    Wraps the existing variant-discovery logic for COVENANT_ROLE threads
    (#1277, #1578). No behavior change.
    """

    target_kind = TargetKind.COVENANT_ROLE


def _execute_variant_beat(
    sheet: CharacterSheet,
    variant: AbstractSpecializedVariant,
) -> None:
    """Run the grant/unlock/notify beat for a single newly-crossed variant.

    Wraps the old ``_fire_one`` from ``world.covenants.discovery``, delegating
    the ceremony beat to the shared ``execute_ceremony_beat`` helper. The
    category routing (COVENANT vs VISIONS) is preserved.
    """
    from world.covenants.models import CovenantRole  # noqa: PLC0415
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415

    if isinstance(variant, CovenantRole):
        category = NarrativeCategory.COVENANT
    else:
        category = NarrativeCategory.VISIONS

    _first_recipients, first_body = variant.discovery_narrative(is_first=True)
    _personal_recipients, personal_body = variant.discovery_narrative(is_first=False)

    narrative = CeremonyNarrative(
        first_body=first_body,
        personal_body=personal_body,
        category=category,
    )

    execute_ceremony_beat(
        sheet=sheet,
        narrative=narrative,
        achievement=variant.discovery_achievement,
        codex_entry=variant.codex_entry,
    )


# ---------------------------------------------------------------------------
# TECHNIQUE handler — ceremony beat
# ---------------------------------------------------------------------------


class TechniqueCrossingHandler:
    """TECHNIQUE thread crossing handler.

    Fires a narrative-only beat at the first crossing (level 30) so the player
    notices the depth milestone. A thread perk can be authored for a lower level,
    so a perk may already have been bought before this fires, and the beat does not
    claim otherwise. The discovery beat of a perk fires when it is bought
    (``perk.discovery_achievement`` via ``execute_ceremony_beat``). Higher crossings
    produce no beat.

    A technique's perks are additive, not discovered variants, so this handler does NOT
    use ``AbstractSpecializedVariant``.
    """

    target_kind = TargetKind.TECHNIQUE

    def execute(self, *, thread: Thread, starting_level: int, new_level: int) -> None:
        if new_level <= starting_level:
            return

        # Only fire at the first crossing (thread level 30) — the depth-milestone beat.
        # Higher crossings don't need a beat; a perk's discovery fires when it is bought.
        if _FIRST_CROSSING_LEVEL not in _crossed_levels(starting_level, new_level):
            return

        sheet: CharacterSheet = thread.owner
        execute_ceremony_beat(
            sheet=sheet,
            narrative=CeremonyNarrative(
                personal_body="Your technique thread has crossed the first threshold.",
            ),
        )


# ---------------------------------------------------------------------------
# Stub handlers — log a debug no-op, replaced with real logic in subissues
# ---------------------------------------------------------------------------


class _StubCrossingHandler:
    """Base for stub handlers that log a debug no-op at crossings.

    Each concrete subclass is registered for a ``TargetKind`` that doesn't yet
    have a real ceremony. The stub makes the dispatch explicit: the registry
    reaches it, it just doesn't do anything yet. Replaced with real logic in
    the subissue noted on each subclass.
    """

    target_kind: str = ""
    _subissue: str = ""

    def execute(self, *, thread: Thread, starting_level: int, new_level: int) -> None:
        if new_level <= starting_level:
            return
        logger.debug(
            "No crossing ceremony implemented for %s (levels %d→%d); see %s",
            thread.target_kind,
            starting_level,
            new_level,
            self._subissue,
        )


class _CrossingBeatHandler:
    """Shared base for the kinds whose crossing is a narrative beat and nothing more.

    Fires one narrative-only beat for the highest crossing a thread passed. Concrete
    subclasses differ only in ``target_kind``.
    """

    target_kind: str = ""

    def execute(self, *, thread: Thread, starting_level: int, new_level: int) -> None:
        if new_level <= starting_level:
            return

        # Shown crossing levels in (starting_level, new_level] (#4585).
        crossing_levels = _crossed_levels(starting_level, new_level)
        if not crossing_levels:
            return

        highest = max(crossing_levels)

        execute_ceremony_beat(
            sheet=thread.owner,
            narrative=CeremonyNarrative(
                personal_body=_compose_crossing_message(thread, highest),
            ),
        )


class TraitCrossingHandler(_CrossingBeatHandler):
    """TRAIT thread crossing handler: a narrative beat at the highest crossing passed."""

    target_kind = TargetKind.TRAIT


# What reading a thread's anchor label touches, so listing the labels costs no query per thread.
THREAD_LABEL_RELATED = (
    "resonance",
    "target_trait",
    "target_facet",
    "target_gift",
    "target_technique",
    "target_mantle",
    "target_relationship__target__character",
    "target_relationship__target_companion",
    "target_capstone__relationship__target__character",
    "target_capstone__relationship__target_companion",
    "target_sanctum_details__feature_instance__room_profile__objectdb",
)


def open_labels_by_relationship_id(
    threads: Iterable[Thread],
) -> dict[int, RelationshipLabel]:
    """Batch-fetch each RELATIONSHIP_TRACK thread's earliest open label in ONE query.

    Built once per request by a caller that lists more than one thread
    (``CmdThreads._list_threads``) and passed into
    ``anchor_label_for``. This replaced a ``prefetch_related(
    "target_relationship__labels__type")`` on the feeding queryset (#3957
    review round 2, N1): a bare-string prefetch writes
    ``_prefetched_objects_cache["labels"]`` onto the ``CharacterRelationship``
    instance, which is idmapper-shared and outlives the request — every other
    reader of ``side.labels.all()`` in the process (``world/relationships/
    reads.py``, ``character_sheets/serializers.py``, ``commands/
    relationships.py``, ``commands/account/sheet_sections.py``) would then
    serve whatever got cached here until a label change elsewhere refreshed
    the instance. A plain batched query has no such cache and cannot leak.

    The query itself now lives in ``relationships.reads.labels_by_relationship_id``,
    which the telnet readers named above share (#3957 final review). It returns rows in
    ``RelationshipLabel.Meta.ordering``'s ``since`` order, so the FIRST open row per
    relationship is ``open_labels().first()``'s "earliest open label" tie-break.
    """
    from world.relationships.reads import labels_by_relationship_id  # noqa: PLC0415

    relationship_ids = {
        t.target_relationship_id
        for t in threads
        if t.target_kind == TargetKind.RELATIONSHIP_TRACK and t.target_relationship_id is not None
    }
    return {
        relationship_id: labels[0]
        for relationship_id, labels in labels_by_relationship_id(
            relationship_ids, open_only=True
        ).items()
    }


# The generic word an anchor reads as when it has no specific name to show.
_ANCHOR_FALLBACK = {
    TargetKind.TRAIT: "trait",  # noqa: STRING_LITERAL
    TargetKind.FACET: "facet",  # noqa: STRING_LITERAL
    TargetKind.RELATIONSHIP_TRACK: "relationship",  # noqa: STRING_LITERAL
    TargetKind.RELATIONSHIP_CAPSTONE: "capstone",  # noqa: STRING_LITERAL
    TargetKind.MANTLE: "mantle",  # noqa: STRING_LITERAL
    TargetKind.SANCTUM: "sanctum",  # noqa: STRING_LITERAL
}

# Anchor kinds whose label is simply the ``name`` of the thread's target row.
_NAMED_ANCHOR_ATTR = {
    TargetKind.TRAIT: "target_trait",  # noqa: STRING_LITERAL
    TargetKind.FACET: "target_facet",  # noqa: STRING_LITERAL
    TargetKind.GIFT: "target_gift",  # noqa: STRING_LITERAL
    TargetKind.TECHNIQUE: "target_technique",  # noqa: STRING_LITERAL
    TargetKind.MANTLE: "target_mantle",  # noqa: STRING_LITERAL
}


def _named_anchor_label(thread: Thread) -> str | None:
    """Return the target row's name for a trait/facet/gift/technique/mantle anchor."""
    attr = _NAMED_ANCHOR_ATTR.get(thread.target_kind)
    target = getattr(thread, attr) if attr is not None else None
    return target.name if target is not None else None


def _capstone_anchor_label(thread: Thread) -> str | None:
    """Return the label for a relationship-capstone anchor, if it still exists."""
    cap = thread.target_capstone
    if cap is None:
        return None
    return f"capstone '{cap.title}' with {cap.relationship.target_name}"


def _sanctum_anchor_label(thread: Thread) -> str | None:
    """Return the label for a sanctum anchor, if its details still exist."""
    sanctum = thread.target_sanctum_details
    if sanctum is None:
        return None
    room = sanctum.feature_instance.room_profile.objectdb
    return f"sanctum in {room.db_key}"


def _relationship_track_label_for(
    thread: Thread,
    open_label_by_relationship_id: dict[int, RelationshipLabel] | None,
) -> str | None:
    """Return a label for a relationship-track anchor, if it still exists."""
    side = thread.target_relationship
    if side is None:
        return None
    if open_label_by_relationship_id is not None:
        label = open_label_by_relationship_id.get(side.pk)
    else:
        label = side.open_labels().first()
    label_desc = label.type.name if label is not None else "unlabeled"
    return f"bond with {side.target_name} ({label_desc})"


def anchor_label_for(
    thread: Thread,
    open_label_by_relationship_id: dict[int, RelationshipLabel] | None = None,
) -> str:
    """Return a human-readable label for the thread's anchor entity.

    Used by ``_compose_crossing_message`` and ``CmdThreads._list_offers`` so
    the crossing announcement references the right anchor (partner name for
    relationship threads, trait/facet name for those kinds) instead of a
    generic placeholder.

    ``open_label_by_relationship_id``, when given, is a pre-built batch lookup
    from ``open_labels_by_relationship_id`` — the caller listing several
    threads builds it once and passes it in, avoiding a query per thread.
    When omitted (a single-thread caller, e.g. ``_compose_crossing_message``,
    called once per crossing event — never in a loop), this queries directly;
    building a one-row batch for a single thread would be pointless.
    """
    kind = thread.target_kind
    named = _named_anchor_label(thread)
    if named is not None:
        return named
    if kind == TargetKind.RELATIONSHIP_TRACK:
        label = _relationship_track_label_for(thread, open_label_by_relationship_id)
        return label or _ANCHOR_FALLBACK[kind]
    if kind == TargetKind.RELATIONSHIP_CAPSTONE:
        capstone_label = _capstone_anchor_label(thread)
        if capstone_label is not None:
            return capstone_label
    if kind == TargetKind.SANCTUM:
        sanctum_label = _sanctum_anchor_label(thread)
        if sanctum_label is not None:
            return sanctum_label
    return _ANCHOR_FALLBACK.get(kind, "thread")  # noqa: STRING_LITERAL


def thread_display_name(
    thread: Thread,
    open_label_by_relationship_id: dict[int, RelationshipLabel] | None = None,
) -> str:
    """The name a player calls the thread by: its own name, else its anchor's (#5123).

    A Gift thread is minted with no name, so it reads as its Gift's name.
    """
    return thread.name.strip() or anchor_label_for(thread, open_label_by_relationship_id)


def _compose_crossing_message(thread: Thread, crossing_level: int) -> str:
    """Build a resonance-flavored crossing announcement."""
    resonance_name = thread.resonance.name if thread.resonance else "your resonance"
    anchor_label = anchor_label_for(thread)
    return (
        f"Your {resonance_name}-resonant {anchor_label} thread "
        f"has crossed a threshold (level {crossing_level}). "
        f"Use 'threads perks <thread>' to see the perks it can hold."
    )


class FacetCrossingHandler(_CrossingBeatHandler):
    """FACET thread crossing handler: a narrative beat at the highest crossing passed."""

    target_kind = TargetKind.FACET


class RelationshipTrackCrossingHandler(_CrossingBeatHandler):
    """RELATIONSHIP_TRACK thread crossing: a narrative beat at the highest crossing passed."""

    target_kind = TargetKind.RELATIONSHIP_TRACK


class RelationshipCapstoneCrossingHandler(_CrossingBeatHandler):
    """RELATIONSHIP_CAPSTONE thread crossing: a narrative beat at the highest crossing passed.

    Coordinates with Soul Tether (Spec B): the ceremony is a personalization
    layer only. It does not touch ``hollow_current``, ``hollow_max``, or any
    Soul Tether service. The Hollow continues to function normally.
    """

    target_kind = TargetKind.RELATIONSHIP_CAPSTONE


class MantleCrossingHandler(_CrossingBeatHandler):
    """MANTLE thread crossing: a narrative beat at the highest crossing passed."""

    target_kind = TargetKind.MANTLE


class SanctumCrossingHandler(_CrossingBeatHandler):
    """SANCTUM thread crossing: a narrative beat at the highest crossing passed."""

    target_kind = TargetKind.SANCTUM

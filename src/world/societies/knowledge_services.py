"""Per-persona deed knowledge (#902).

Four vectors decide which deeds a persona knows of:

- **Doer** — it's their deed (implicit, ``LegendEntry.persona``).
- **Witnessed** — on the scene list when the deed was created (mission-born
  deeds grant the party instead; bystanders in the final room keep the
  assumption of ignorance).
- **Heard the tale told** — on the scene list at a successful telling.
- **Common knowledge** — total legend ≥ ``COMMON_KNOWLEDGE_MULTIPLIER`` ×
  base (computed, never stored).

Plus the existing society-awareness channel (``LegendEntry.societies_aware``
∩ the persona's org memberships), which stays as the NPC/social-fabric
vector. ``known_deed_ids`` is the single union gate consumed by the spread
picker and the foreign renown card.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db.models import F, QuerySet, Sum
from django.db.models.functions import Coalesce

from world.societies.constants import COMMON_KNOWLEDGE_MULTIPLIER, DeedKnowledgeSource
from world.societies.models import LegendEntry, OrganizationMembership, PersonaDeedKnowledge

if TYPE_CHECKING:
    from world.scenes.models import Persona, Scene


def grant_deed_knowledge(
    *,
    deed: LegendEntry,
    personas: list[Persona],
    source: str,
    room=None,
) -> int:
    """Idempotently grant knowledge of ``deed`` to ``personas``.

    The deed's own persona is skipped (the doer needs no row). Existing rows
    win (first vector to arrive keeps its provenance). Returns the number of
    rows created.

    ``room`` is where the word landed (the scene's location); when given,
    crime-tagged deeds mint pursuit heat there for the deed's persona (#1765).
    Callers with no single meaningful location (e.g. mission-party grants,
    whose criminal consequences ride the report flow instead) omit it.
    """
    candidate_ids = {p.pk for p in personas if p.pk != deed.persona_id}
    if not candidate_ids:
        return 0
    # Pre-filter known pairs for an honest count (bulk_create with
    # ignore_conflicts returns the full input list either way); keep
    # ignore_conflicts as the concurrent-grant race guard.
    existing = set(
        PersonaDeedKnowledge.objects.filter(deed=deed, persona_id__in=candidate_ids).values_list(
            "persona_id", flat=True
        )
    )
    rows = [
        PersonaDeedKnowledge(persona_id=pk, deed=deed, source=source)
        for pk in candidate_ids - existing
    ]
    if not rows:
        return 0
    created = PersonaDeedKnowledge.objects.bulk_create(rows, ignore_conflicts=True)
    if room is not None and created:
        # #1765 — word of a crime reaching new ears is what mints pursuit heat.
        # Lazy import: justice (specific) imports societies (general), never the
        # reverse at module level.
        from world.justice.services import accrue_for_deed_knowledge  # noqa: PLC0415

        accrue_for_deed_knowledge(deed=deed, room=room, new_knower_count=len(created))
    return len(created)


def knows_deed(*, persona: Persona, deed: LegendEntry) -> bool:
    """Whether ``persona`` knows of ``deed`` (#3466).

    The read half of ``grant_deed_knowledge``. Honoring an existing deed requires
    knowledge; establishing a new one requires presence (``scene_witness_personas``).
    """
    return PersonaDeedKnowledge.objects.filter(persona=persona, deed=deed).exists()


def scene_witness_personas(scene: Scene) -> list[Persona]:
    """Everyone "on the scene list" as personas (generous by design, #902).

    Union of: the distinct personas that wrote an interaction in the scene (the face
    actually worn) and the active face of each participating account's character who
    stands in the scene's room and has not posed (silent watchers, dropped connections;
    #981 lists them under the face they present, never an alt's primary). A
    participation row is per account and an account can play several characters, so
    only the characters in the room count (#5288). An ephemeral scene stores no
    interactions, so its witnesses are the faces of the played characters in its room,
    the same fallback ``took_part_personas`` uses for scene end.
    """
    from world.scenes.models import Interaction, Persona  # noqa: PLC0415
    from world.scenes.participation import keeps_a_log  # noqa: PLC0415

    if not keeps_a_log(scene):
        return scene.persona_handler.took_part_personas()
    interacted = list(
        Persona.objects.filter(pk__in=Interaction.objects.filter(scene=scene).values("persona_id"))
    )
    covered_sheet_ids = {persona.character_sheet_id for persona in interacted}
    silent = [
        persona
        for persona in scene.persona_handler.active_participant_personas()
        if persona.character_sheet_id not in covered_sheet_ids
    ]
    return interacted + silent


def known_deed_ids(persona: Persona) -> QuerySet:
    """Id-queryset of every active deed ``persona`` knows of (#902 union).

    Society awareness ∪ doer ∪ knowledge rows ∪ common knowledge. Shaped as
    a values("pk") union for cheap ``pk__in`` composition (mirrors the
    interaction-feed pattern).
    """
    society_ids = (
        OrganizationMembership.objects.active()
        .filter(persona=persona)
        .values_list("organization__society_id", flat=True)
    )
    base = LegendEntry.objects.filter(is_active=True)
    return (
        base.filter(societies_aware__in=society_ids)
        .values("pk")
        .union(
            base.filter(persona=persona).values("pk"),
            base.filter(knowledge_rows__persona=persona).values("pk"),
            base.annotate(spread_total=Coalesce(Sum("spreads__value_added"), 0))
            .filter(
                base_value__gt=0,
                spread_total__gte=(COMMON_KNOWLEDGE_MULTIPLIER - 1) * F("base_value"),
            )
            .values("pk"),
        )
    )


__all__ = [
    "DeedKnowledgeSource",
    "grant_deed_knowledge",
    "known_deed_ids",
    "knows_deed",
    "scene_witness_personas",
]

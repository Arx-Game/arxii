"""What a viewer reads of a person's magic, by eye and by magical sight (#5403).

A character is always read as presented now: the persona being worn, with any kit disguise
on it. Nothing here rolls, writes or uses a sight up. The look calls these:

- ``scar_oddity_lines``: the Mage Scar lines the naked eye reads, for the Oddities heading.
- ``scar_eye_lines``: each scar's filled eye line, for the observed-conditions list.
- ``read_with_sight``: what the viewer's sights add to one look.
- ``known_sight_techniques`` and ``active_sight_names``: the "Look with" buttons and the
  status chips.

**The eye.** A scar reads its condition's ``observer_description``. It reads nothing when it
marks no body or its condition is not visible to others. A persona's or kit's stated way of
hiding hides it at any tier, as does the strongest concealment; clothing over its spot hides
it unless the scar shows through (``is_visible_at_rest``, or a tier at or above
``SCAR_SHOWS_THROUGH_CLOTHING_TIER``). A reveal finds what a face hides, never what only
clothing covers.

**Whose text.** A character's own spot and sight text for a scar (``CharacterScarLook``)
stand in for the scar's (``worn_scar_spot``, ``worn_scar_sight_text``).

**A sight.** A grant reads when the best sight giving it did not fail. A sight no cast
applied counts as ``SIGHT_UNCAST_SUCCESS_LEVEL``. Aura, scar detail and perks then read
whole; true nature draws hidden details by the success level (``sight_reveal``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache, partial
from typing import TYPE_CHECKING

from world.conditions.line_filler import fill_persona_line
from world.conditions.services import active_condition_instances_by_sheet
from world.conditions.sight import active_sight, cast_sights
from world.conditions.types import ActiveSight, SightGrant, sight_grants
from world.forms.models import ConcealmentLevel, HiddenFeature
from world.forms.services.appearance import FaceRead, worn_overlay
from world.forms.services.looks import glance_reveal, sight_reveal
from world.forms.types import NOTHING_REVEALED, AppearanceReveal, OddityLine
from world.items.services.appearance import covered_regions
from world.magic.constants import SCAR_SHOWS_THROUGH_CLOTHING_TIER, SIGHT_UNCAST_SUCCESS_LEVEL
from world.magic.models.alterations import MagicalAlterationTemplate
from world.magic.models.techniques import (
    ConditionTargetKind,
    TechniqueAppliedCondition,
)
from world.magic.services.alterations import (
    mage_scars_by_condition,
    scar_looks_of,
    worn_scar_sight_text,
    worn_scar_spot,
)
from world.magic.services.drift import aura_in_words
from world.magic.services.perks import persona_pronouns, shown_perk_text
from world.magic.types.sight import SightRead, SightScarLine, SightTechnique
from world.scenes.models import Persona
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.character_sheets.types import PronounsData
    from world.conditions.models import ConditionInstance


def scar_detail_key(scar_template_id: int) -> str:
    """The detail key of one Mage Scar, as an ``AppearanceReveal`` names it."""
    return f"scar:{scar_template_id}"


def corruption_detail_key(condition_template_id: int) -> str:
    """The detail key of one corruption condition's look, as an ``AppearanceReveal`` names it."""
    return f"corruption:{condition_template_id}"


def face_conceals_fully(sheet: CharacterSheet, persona: Persona | None = None) -> bool:
    """Whether the kit worn over the face looked at is the strongest concealment.

    The one test the face's body marks (Mage Scars and the look of corruption) share.
    """
    overlay = worn_overlay(sheet, persona)
    return overlay is not None and overlay.concealment_level == ConcealmentLevel.FULL


@dataclass(frozen=True)
class _Mark:
    """One Mage Scar a character bears, as the face worn now presents it."""

    key: str
    condition_id: int
    eye_line: str
    sight_line: str
    marks_body: bool
    seen_unaided: bool  # marks the body and its condition is visible to others
    hidden: bool  # the persona or kit says how, or the strongest concealment is worn
    covered: bool  # clothing covers its spot and the scar does not show through

    def kept_from(self, reveal: AppearanceReveal) -> bool:
        """Whether a hiding or clothing keeps this scar from a viewer with ``reveal``."""
        if not self.marks_body:
            return False
        if self.hidden:
            return not reveal.shows(self.key)
        return self.covered and not reveal.everything

    def oddity(self, reveal: AppearanceReveal) -> OddityLine | None:
        """The line the eye reads, or None."""
        if not self.seen_unaided or not self.eye_line or self.kept_from(reveal):
            return None
        return OddityLine(self.key, self.eye_line, revealed=self.hidden or self.covered)


def _filled(text: str, name: str, read_pronouns: Callable[[], PronounsData]) -> str:
    """``text`` filled for the persona; as typed when it cannot be filled or has no slot."""
    if "{" not in text and "}" not in text:
        return text.strip()
    line = fill_persona_line(text, name, read_pronouns())
    return text.strip() if line is None else line


def _presented_persona(sheet: CharacterSheet) -> Persona | None:
    try:
        return active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return None


def _scars_of(
    wanted: set[int], templates: Mapping[int, MagicalAlterationTemplate] | None
) -> Mapping[int, MagicalAlterationTemplate]:
    """The Mage Scar of each condition in ``wanted``, read unless the caller passed them."""
    if templates is None:
        return mage_scars_by_condition(wanted)
    return {key: value for key, value in templates.items() if key in wanted}


def _said_hidden(
    persona: Persona,
    scar_ids: set[int],
    read_hidden: Callable[[], Sequence[HiddenFeature]] | None,
) -> set[int]:
    """The scars among ``scar_ids`` that the face's box says how it hides."""
    if read_hidden is not None:
        return {row.scar_template_id for row in read_hidden()} & scar_ids
    return set(
        HiddenFeature.objects.filter(
            box__persona=persona, scar_template_id__in=scar_ids
        ).values_list("scar_template_id", flat=True)
    )


def read_marks(  # noqa: PLR0913 - keyword-only reads a caller already made
    sheet: CharacterSheet,
    persona: Persona | None = None,
    *,
    read_pronouns: Callable[[], PronounsData] | None = None,
    active: Sequence[ConditionInstance] | None = None,
    templates: Mapping[int, MagicalAlterationTemplate] | None = None,
    read_hidden: Callable[[], Sequence[HiddenFeature]] | None = None,
) -> list[_Mark]:
    """The Mage Scars and corruption marks ``sheet`` bears, oldest first.

    ``persona`` is the face read; without one it is the face worn now. ``read_pronouns``
    gives the pronouns the face goes by; they are asked for only when a line has a slot.
    ``active`` is the sheet's active conditions, and ``templates`` the Mage Scar of each of
    them that is one (by condition template id), and ``read_hidden`` the rows the face's box
    says how it hides, from a caller that has read them.
    """
    if active is None:
        active = active_condition_instances_by_sheet([sheet.pk])
    instances = sorted((i for i in active if i.resolved_at is None), key=lambda i: i.pk)
    if not instances:
        return []
    wanted = {i.condition_id for i in instances}
    templates = _scars_of(wanted, templates)
    if persona is None and templates:
        persona = _presented_persona(sheet)
    if not templates or persona is None:
        return []

    scar_ids = {t.pk for t in templates.values()}
    said_hidden = _said_hidden(persona, scar_ids, read_hidden)
    concealed = face_conceals_fully(sheet, persona)
    looks = scar_looks_of(sheet)
    spots = {
        condition_id: worn_scar_spot(looks.get(template.pk), template)
        for condition_id, template in templates.items()
    }
    covered = covered_regions(sheet.character) if any(spots.values()) else set()
    # Asked at most once, and only if some line has a slot to fill.
    pronouns = cache(read_pronouns or partial(persona_pronouns, persona))

    marks = []
    for instance in instances:
        template = templates.get(instance.condition_id)
        if template is None:
            continue
        condition = instance.condition
        marks.append(
            _Mark(
                key=scar_detail_key(template.pk),
                condition_id=instance.condition_id,
                eye_line=_filled(condition.observer_description, persona.name, pronouns),
                sight_line=_filled(
                    worn_scar_sight_text(looks.get(template.pk), condition),
                    persona.name,
                    pronouns,
                ),
                marks_body=template.marks_body,
                seen_unaided=template.marks_body and condition.is_visible_to_others,
                hidden=template.marks_body and (concealed or template.pk in said_hidden),
                covered=(
                    spots[instance.condition_id] in covered
                    and not template.is_visible_at_rest
                    and template.tier < SCAR_SHOWS_THROUGH_CLOTHING_TIER
                ),
            )
        )
    return marks


def scar_oddity_lines(
    sheet: CharacterSheet,
    *,
    reveal: AppearanceReveal = NOTHING_REVEALED,
    face: FaceRead | None = None,
) -> list[OddityLine]:
    """The Mage Scar lines the eye of a viewer with ``reveal`` reads of ``sheet``.

    ``revealed`` marks a line only that viewer's reveal shows. The owner and staff pass a
    reveal with ``everything``; a scar that marks no body still reads nothing to them.
    ``face`` is the face worn now, from a caller that has read it.
    """
    marks = face.scar_marks if face is not None else read_marks(sheet)
    lines = (mark.oddity(reveal) for mark in marks)
    return [line for line in lines if line is not None]


def scar_eye_lines(sheet: CharacterSheet) -> dict[int, str]:
    """The eye line of each Mage Scar ``sheet`` bears, filled for the face worn now.

    Keyed by the scar's condition template id. Cover is not applied here.
    """
    return {mark.condition_id: mark.eye_line for mark in read_marks(sheet)}


def mage_scar_ids(condition_ids: Iterable[int]) -> dict[int, int]:
    """The Mage Scar id of each condition template here that is a scar, in one query."""
    return dict(
        MagicalAlterationTemplate.objects.filter(
            condition_template_id__in=set(condition_ids)
        ).values_list("condition_template_id", "pk")
    )


def any_condition_sight_hides(
    instances: Iterable[ConditionInstance], scars: Mapping[int, int]
) -> bool:
    """Whether any of ``instances`` is a Mage Scar or a corruption condition.

    These are the only conditions a persona, clothing or a kit can keep from sight, so the
    callers of ``scars_the_eye_reads`` ask this before they work out who is looking.
    """
    return any(
        instance.condition_id in scars or instance.condition.corruption_resonance_id is not None
        for instance in instances
    )


def scars_the_eye_reads(
    instances: list[ConditionInstance],
    *,
    viewer_sheet: CharacterSheet | None,
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a PC's or an NPC's game object
    scars: Mapping[int, int] | None = None,
) -> tuple[list[ConditionInstance], dict[int, str]]:
    """``instances`` less the Mage Scars the viewer's eye does not read, and the lines read.

    The one rule for a list of ``target``'s conditions shown to somebody else: the cover
    rule of a look's Oddities, where clothing, a persona or a kit can keep a scar from
    sight until an earlier look turned it up. The lines are each read scar's eye line by
    condition template id. ``scars`` is ``mage_scar_ids`` for these conditions, from a
    caller that asked once for many targets.
    """
    if scars is None:
        scars = mage_scar_ids(instance.condition_id for instance in instances)
    if not any_condition_sight_hides(instances, scars):
        return instances, {}
    sheet = target.character_sheet
    if sheet is None:
        return instances, {}
    reveal = glance_reveal(viewer_sheet, sheet) if viewer_sheet is not None else NOTHING_REVEALED
    read = {line.key: line.text for line in scar_oddity_lines(sheet, reveal=reveal)}
    unseen = corruption_kept_from(sheet, reveal)
    kept: list[ConditionInstance] = []
    lines: dict[int, str] = {}
    for instance in instances:
        if instance.condition_id in unseen:
            continue
        scar_id = scars.get(instance.condition_id)
        if scar_id is None:
            kept.append(instance)
            continue
        line = read.get(scar_detail_key(scar_id))
        if line is not None:
            kept.append(instance)
            lines[instance.condition_id] = line
    return kept, lines


def visible_corruption_ids(
    sheet: CharacterSheet, active: Sequence[ConditionInstance] | None = None
) -> list[int]:
    """The template ids of the corruption conditions ``sheet`` bears that others can see.

    ``active`` is the sheet's active conditions, from a caller that has read them.
    """
    if active is None:
        active = active_condition_instances_by_sheet([sheet.pk])
    return [
        instance.condition_id
        for instance in active
        if instance.resolved_at is None
        and instance.condition.corruption_resonance_id is not None
        and instance.condition.is_visible_to_others
    ]


def _corruption_hidden_ids(
    sheet: CharacterSheet,
    persona: Persona | None,
    active: Sequence[ConditionInstance] | None = None,
    read_hidden: Callable[[], Sequence[HiddenFeature]] | None = None,
) -> list[int]:
    """The corruption conditions others can see on ``sheet`` that the face hides.

    The strongest kit concealment hides them all; otherwise the face's persona hides each one
    its box says how it hides. ``persona`` is the face looked at; without one it is the face
    worn now. ``read_hidden`` gives that face's rows, from a caller that reads them once.
    """
    ids = visible_corruption_ids(sheet, active)
    if not ids or face_conceals_fully(sheet, persona):
        return ids
    face = persona or _presented_persona(sheet)
    if face is None:
        return []
    if read_hidden is not None:
        said = {row.corruption_condition_id for row in read_hidden()}
    else:
        said = set(
            HiddenFeature.objects.filter(
                box__persona=face, corruption_condition_id__in=ids
            ).values_list("corruption_condition_id", flat=True)
        )
    return [condition_id for condition_id in ids if condition_id in said]


def corruption_kept_from(
    sheet: CharacterSheet,
    reveal: AppearanceReveal,
    *,
    persona: Persona | None = None,
    active: Sequence[ConditionInstance] | None = None,
    read_hidden: Callable[[], Sequence[HiddenFeature]] | None = None,
) -> frozenset[int]:
    """The corruption conditions a viewer with ``reveal`` is kept from reading on ``sheet``.

    How corruption looks on the body is part of the face, so a persona that says how it hides
    one, or the strongest concealment, hides it as it hides a Mage Scar, until a look turns it
    up. Only the look is hidden: a trigger the corruption sets off is an event, not part of
    how she looks.
    """
    if reveal.everything:
        return frozenset()
    return frozenset(
        condition_id
        for condition_id in _corruption_hidden_ids(sheet, persona, active, read_hidden)
        if not reveal.shows(corruption_detail_key(condition_id))
    )


def revealable_corruption_keys(
    sheet: CharacterSheet,
    *,
    persona: Persona | None = None,
    active: Sequence[ConditionInstance] | None = None,
    read_hidden: Callable[[], Sequence[HiddenFeature]] | None = None,
) -> frozenset[str]:
    """The keys of the corruption looks a look could still turn up: those the face hides."""
    return frozenset(
        corruption_detail_key(i)
        for i in _corruption_hidden_ids(sheet, persona, active, read_hidden)
    )


def revealable_scar_keys(
    sheet: CharacterSheet,
    *,
    persona: Persona | None = None,
    marks: list[_Mark] | None = None,
) -> frozenset[str]:
    """The keys of the scars a look could still turn up: those the face hides.

    ``persona`` is the face looked at; without one it is the face worn now. ``marks`` are
    that face's marks, from a caller that has read them.

    Server side only: sending the keys to a viewer would say that something is hidden.
    """
    return frozenset(
        mark.key
        for mark in (read_marks(sheet, persona) if marks is None else marks)
        if mark.hidden and mark.seen_unaided and mark.eye_line
    )


def _level(instance: ConditionInstance) -> int:
    level = instance.cast_success_level
    return SIGHT_UNCAST_SUCCESS_LEVEL if level is None else level


def _source(sight: ActiveSight, grant: SightGrant) -> ConditionInstance | None:
    """The best sight up that reads ``grant``, or None when none does or its cast failed."""
    giving = [i for i in sight.instances if grant in sight_grants(i.condition)]
    best = max(giving, key=lambda i: (_level(i), -i.pk), default=None)
    if best is None or _level(best) < 0:
        return None
    return best


def reads_perks(sight: ActiveSight) -> bool:
    """Whether a sight up reads the perks a persona shows."""
    return _source(sight, SightGrant.PERKS) is not None


def _reveal(sight: ActiveSight, viewer_sheet: CharacterSheet, face: FaceRead) -> AppearanceReveal:
    source = _source(sight, SightGrant.TRUE_NATURE)
    if source is None:
        return glance_reveal(viewer_sheet, face.sheet, face=face)
    return sight_reveal(
        viewer_sheet,
        face.sheet,
        success_level=_level(source),
        draw_seed=source.pk,
        face=face,
    )


def read_with_sight(
    viewer_sheet: CharacterSheet,
    target_sheet: CharacterSheet,
    *,
    sight: ActiveSight | None = None,
    face: FaceRead | None = None,
) -> SightRead | None:
    """What the sights up on the viewer add to a look at ``target_sheet``; None with none up.

    Pass ``sight`` when ``active_sight`` was already read, and ``face`` to share one reading
    of the target's face with the rest of the look. The caller has established that
    the viewer can see the target, and calls ``consume_sight`` after it has rendered, and
    only for a look the player chose at a character. A viewer with no cast sight up who
    also makes a look roll calls this after the roll, so ``reveal`` includes it.
    """
    if sight is None:
        sight = active_sight(viewer_sheet)
    if not sight:
        return None
    face = face or FaceRead(target_sheet)
    reveal = _reveal(sight, viewer_sheet, face)

    aura = ""
    if _source(sight, SightGrant.AURA) is not None:
        words = aura_in_words(target_sheet.aura_or_none)
        aura = f"{words}." if words else ""

    scars: list[SightScarLine] = []
    if _source(sight, SightGrant.SCAR_DETAIL) is not None:
        scars = [
            SightScarLine(eye_line=mark.eye_line, sight_line=mark.sight_line)
            for mark in face.scar_marks
            if not mark.kept_from(reveal) and (mark.eye_line or mark.sight_line)
        ]

    perks = []
    persona = face.persona
    if reads_perks(sight) and persona is not None:
        perks = shown_perk_text(persona, persona.name, pronouns=face.pronouns).sight_lines

    return SightRead(
        reveal=reveal,
        replaces_roll=bool(cast_sights(sight)),
        aura=aura,
        scars=scars,
        perks=perks,
    )


def self_sight_rows() -> list[TechniqueAppliedCondition]:
    """Every authored row by which a technique puts a sight on its caster, from the catalog
    kept whole in the identity map (#5403)."""
    return [
        row
        for row in TechniqueAppliedCondition.objects.cached_all("condition")
        if row.target_kind == ConditionTargetKind.SELF and sight_grants(row.condition)
    ]


def known_sight_techniques(sheet: CharacterSheet) -> list[SightTechnique]:
    """The techniques ``sheet`` knows that put a sight on the caster, by name."""
    # The character's techniques and the authored applied conditions are both cached, so
    # asking again costs nothing (#5403).
    known_rows = sheet.cached_techniques
    known_ids = {row.technique_id for row in known_rows}
    technique_ids = {row.technique_id for row in self_sight_rows() if row.technique_id in known_ids}
    if not technique_ids:
        return []
    known = [row for row in known_rows if row.technique_id in technique_ids]
    return sorted(
        (SightTechnique(technique_id=row.technique_id, name=row.display_name) for row in known),
        key=lambda sight: (sight.name.lower(), sight.technique_id),
    )


def active_sight_names(sheet: CharacterSheet) -> list[str]:
    """The names of the sights up on ``sheet`` now."""
    return sorted(instance.condition.name for instance in active_sight(sheet).instances)

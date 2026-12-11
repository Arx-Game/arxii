"""Filter compilation + group delivery for AmbientEmoteLine (#2471 v2).

compile_line_filter translates an AmbientEmoteLine's AmbientEmoteCondition rows into the
Trigger system's own filter-DSL shape — condition matching lives here (declaratively) and
in the DSL evaluator, not duplicated as bespoke Python branching.

deliver_ambient_group is what a derived Flow's CALL_SERVICE_FUNCTION step calls once its
Trigger's filter has ALREADY matched (see core_management.grid_import._install_ambient_triggers
for how the Trigger/Flow pair gets derived and installed). This function never re-decides
whether a condition holds — it only picks among an already-matched group's own lines,
subject to cooldown and a fire-chance roll, then delivers.
"""

from __future__ import annotations

import random
import re
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone

from world.conditions.line_filler import unknown_keyword_problem
from world.narrative.constants import (
    ConditionConnector,
    ConditionType,
    NarrativeCategory,
)
from world.narrative.line_cooldowns import ambient_emote_line_key, scar_bearer_key, scar_line_key
from world.narrative.models import AmbientEmoteCondition, AmbientEmoteLine
from world.narrative.types import EntryText

if TYPE_CHECKING:
    from collections.abc import Hashable

    from evennia.objects.models import ObjectDB

    from typeclasses.rooms import Room
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import MagicalAlterationTemplate

#: Where a species condition reads from: the species the face presents, never the real one
#: (#5403). The room's bystanders receive the line.
SPECIES_FILTER_PATH = "character.item_data.shown_species.name"

#: The template slots that say who the arriver is: her name, and her deeds (which point at her).
#: Pronoun slots do not identify her. Whether a line identifies her is read from the template's
#: slots, never from the rendered text.
NAME_SLOT = "{name}"
DEEDS_SLOT = "{deeds}"
IDENTIFYING_SLOTS = (NAME_SLOT, DEEDS_SLOT)

#: The refusal for an entry line holding any word in braces but the two slots (#5422).
ENTRY_LINE_SLOT_PROBLEM = unknown_keyword_problem(slot.strip("{}") for slot in IDENTIFYING_SLOTS)
_SLOTS_PATTERN = re.compile("|".join(re.escape(slot) for slot in IDENTIFYING_SLOTS))


def entry_line_problem(text: str) -> str:
    """Why this entry-line text cannot be saved, or "" when it can (#5422).

    An entry line fills only ``{name}`` and ``{deeds}``. Any other brace, such as ``{they}``
    or ``{name.key}``, would reach the room raw, so it is refused when the line is saved.
    """
    rest = _SLOTS_PATTERN.sub("", text)
    if "{" in rest or "}" in rest:
        return ENTRY_LINE_SLOT_PROBLEM
    return ""


def _compile_condition_leaf(condition: AmbientEmoteCondition) -> dict:
    if condition.condition_type == ConditionType.SPECIES:
        return {
            "path": SPECIES_FILTER_PATH,
            "op": "==",
            "value": condition.species.name,
        }
    if condition.condition_type == ConditionType.RESONANCE_MIN:
        return {
            "path": "character",
            "op": "has_resonance_at_least",
            "value": {"resonance": condition.resonance.name, "minimum": condition.minimum_value},
        }
    if condition.condition_type == ConditionType.DISTINCTION:
        return {
            "path": "character",
            "op": "has_public_distinction",
            "value": condition.distinction.slug,
        }
    if condition.condition_type == ConditionType.RENOWN_MIN:
        return {
            "path": "character",
            "op": "fame_tier_at_least",
            "value": {
                "min_tier": condition.min_fame_tier,
                "perceiving_society": (
                    condition.perceiving_society.name if condition.perceiving_society_id else None
                ),
            },
        }
    if condition.condition_type == ConditionType.LEGEND_DEED:
        return {
            "path": "character",
            "op": "has_legend_deeds",
            "value": None,  # no parameter — the op is a presence check
        }
    msg = f"Unknown condition_type: {condition.condition_type}"
    raise ValueError(msg)


def describe_condition(condition: AmbientEmoteCondition) -> str:
    """One human-readable line describing a condition leaf (#3477 authoring UI).

    Mirrors ``_compile_condition_leaf``'s per-type branching but produces display text
    instead of a DSL leaf — the world-builder room-detail payload's ``label`` field.
    """
    if condition.condition_type == ConditionType.SPECIES:
        return f"Species: {condition.species.name}"
    if condition.condition_type == ConditionType.RESONANCE_MIN:
        return f"{condition.resonance.name} >= {condition.minimum_value}"
    if condition.condition_type == ConditionType.DISTINCTION:
        return f"Distinction: {condition.distinction.name}"
    if condition.condition_type == ConditionType.RENOWN_MIN:
        suffix = (
            f" (as seen by {condition.perceiving_society.name})"
            if condition.perceiving_society_id
            else ""
        )
        return f"Fame >= {condition.get_min_fame_tier_display()}{suffix}"
    if condition.condition_type == ConditionType.LEGEND_DEED:
        return "Has common-knowledge deeds"
    return condition.get_condition_type_display()


def compile_line_filter(line: AmbientEmoteLine) -> dict | None:
    """Compile a line's conditions into a DSL filter dict, or None (always matches) for zero."""
    conditions = list(
        line.conditions.select_related("species", "resonance", "distinction", "perceiving_society")
    )
    if not conditions:
        return None
    leaves = [_compile_condition_leaf(condition) for condition in conditions]
    if len(leaves) == 1:
        return leaves[0]
    connector = "and" if line.condition_connector == ConditionConnector.AND else "or"
    return {connector: leaves}


def _has_renown_condition(line: AmbientEmoteLine) -> bool:
    """True when the line's category should be RENOWN (fame-tier or legend-deed gated)."""
    return line.conditions.filter(
        condition_type__in=[ConditionType.RENOWN_MIN, ConditionType.LEGEND_DEED]
    ).exists()


def _format_deed_list(titles: list[str]) -> str:
    """Join deed titles into a natural-language fragment for the {deeds} placeholder.

    - 0 titles: "" (the line won't have fired — LEGEND_DEED gate ensures >= 1)
    - 1 title: the title itself
    - 2 titles: "X and Y"
    - 3+ titles: "X, Y, and Z" (Oxford comma; handler caps at 3)
    """
    if not titles:
        return ""
    if len(titles) == 1:
        return titles[0]
    if len(titles) == 2:  # noqa: PLR2004
        return f"{titles[0]} and {titles[1]}"
    return f"{', '.join(titles[:-1])}, and {titles[-1]}"


def _render_body(body: str, character: object) -> str | None:
    """Substitute {name}/{deeds} placeholders from the entering persona's deeds.

    Static lines (no placeholders) pass through unchanged — zero overhead for
    existing #2471 lines. A line whose slot cannot be filled (no sheet, no persona, or
    ``{deeds}`` for a persona with no deeds) renders as None and is not sent (#5422): the
    owner's rule is that nothing is sent in place of a line whose conditions are not met.
    """
    if not _line_identifies_arriver(body):
        return body
    sheet = character.character_sheet
    if sheet is None:
        return None
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        persona = active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        return None
    if persona is None:
        return None
    rendered = body.replace(NAME_SLOT, persona.display_ic())
    if DEEDS_SLOT in body:
        deeds = persona.legend_murmur.deed_titles
        if not deeds:
            return None
        rendered = rendered.replace(DEEDS_SLOT, _format_deed_list(deeds))
    return rendered


def _line_identifies_arriver(body: str) -> bool:
    """Whether a line's template uses a slot that says who the arriver is (name or deeds)."""
    return any(slot in body for slot in IDENTIFYING_SLOTS)


def _bystander_sheets(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the arriver, any typeclass with a sheet
    room: object,
) -> list[CharacterSheet]:
    """The sheets of every other character in the room: who reads a bystander line."""
    sheets = []
    for obj in room.contents:
        if obj.pk == character.pk:
            continue
        sheet = obj.character_sheet
        if sheet is not None:
            sheets.append(sheet)
    return sheets


# The arriver is a Character typeclass instance; is_sneaking takes the ObjectDB base.
def _deliver_text(
    text: EntryText,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    bystander_sheets: list[CharacterSheet],
) -> bool:
    """Send the text's two voices; True when either was sent to anyone."""
    from world.narrative.services import send_narrative_message  # noqa: PLC0415
    from world.stealth.services import is_sneaking  # noqa: PLC0415

    # Arrivals announce but a sneaking arrival's identity stays hidden (ADR-0228, #3288), so a
    # line that identifies her (name or deeds) is not delivered to the room. A line that does
    # not still fires. The arriver's own line is addressed to her and is unaffected.
    if _line_identifies_arriver(text.bystander_body) and is_sneaking(character):
        bystander_body = None
    else:
        bystander_body = _render_body(text.bystander_body, character)
    arriver_body = _render_body(text.arriver_body, character)
    sent = False
    if bystander_body and bystander_sheets:
        sent = True
        send_narrative_message(
            recipients=bystander_sheets,
            body=bystander_body,
            category=text.category,
            ooc_note=f"{text.ooc_source} (bystander register).",
        )
    if arriver_body:
        arriver_sheet = character.character_sheet
        if arriver_sheet is not None:
            sent = True
            send_narrative_message(
                recipients=[arriver_sheet],
                body=arriver_body,
                category=text.category,
                ooc_note=f"{text.ooc_source} (arriver register).",
            )
    return sent


def send_entry_text(
    text: EntryText,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the arriver, any typeclass with a sheet
    room: Room,
    *,
    wait_keys: list[Hashable],
) -> bool:
    """Deliver one entry line for an arrival, then start its waits in the room.

    The one delivery path for every entry line: a room or area line, and a Mage Scar's
    text (#5422). Sneaking and an unfilled slot are handled in ``_deliver_text``. When
    something was sent, each of ``wait_keys`` starts a wait of ``text.cooldown_minutes`` in
    the room's ``line_cooldowns``; a line that sent nothing starts no wait.
    """
    sent = _deliver_text(text, character, _bystander_sheets(character, room))
    if sent:
        now = timezone.now()
        for key in wait_keys:
            room.line_cooldowns.start(key, now, text.cooldown_minutes)
    return sent


def _pick_and_roll(lines: list[AmbientEmoteLine]) -> AmbientEmoteLine | None:
    """Pick one line by weight and roll its chance to fire; None when the roll fails."""
    from world.checks.outcome_utils import select_weighted  # noqa: PLC0415

    line = select_weighted(lines)
    if random.randint(1, 100) > line.fire_chance:  # noqa: S311 # NOSONAR game RNG
        return None
    return line


def deliver_ambient_group(*, payload: object, line_ids: list[int]) -> bool:
    """Pick + deliver one line from an already-matched condition group (#2471 v2).

    Called by a derived Flow's CALL_SERVICE_FUNCTION step once its Trigger's filter has
    already matched — this function never re-decides whether the condition holds, only
    which line (among ``line_ids``) fires, subject to the line's cooldown in this room
    (``Room.line_cooldowns``) and a fire-chance roll. Returns True when a line fired (for
    tests); False on any quiet exit.
    """
    character = payload.character
    room = payload.destination
    if character is None or room is None:
        return False
    if character.character_sheet is None:
        return False

    now = timezone.now()
    fireable = [
        line
        for line in AmbientEmoteLine.objects.filter(pk__in=line_ids, is_active=True)
        if not room.line_cooldowns.is_waiting(ambient_emote_line_key(line.pk), now)
    ]
    if not fireable:
        return False
    line = _pick_and_roll(fireable)
    if line is None:
        return False
    text = EntryText(
        bystander_body=line.bystander_body,
        arriver_body=line.arriver_body,
        category=(
            NarrativeCategory.RENOWN
            if _has_renown_condition(line)
            else NarrativeCategory.ATMOSPHERE
        ),
        cooldown_minutes=line.cooldown_minutes,
        ooc_source="Ambient room reaction (#2471)",
    )
    return send_entry_text(text, character, room, wait_keys=[ambient_emote_line_key(line.pk)])


def deliver_scar_lines(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the arriver, any typeclass with a sheet
    room: Room,
) -> bool:
    """Send one of the arriver's Mage Scar entry lines into ``room`` (#5422, PR #5505).

    Called on every arrival (``Character.at_post_move``). A scar's line is text on the scar
    (``MagicalAlterationTemplate.entry_line`` and ``own_entry_line``), read from her active,
    unsuppressed scar conditions, which her condition handler already holds. Nothing is sent
    unless another character with a sheet is in the room. Her scars are tried in random order
    until one line is sent, and one line at most per arrival: the bearer waits in the room
    (``scar_bearer_key``) as well as the scar (``scar_line_key``), both for
    ``SCAR_ENTRY_LINE_WAIT_MINUTES``. Delivery is the room lines' own,
    ``send_entry_text``. Returns True when a line was sent.
    """
    from world.magic.constants import SCAR_ENTRY_LINE_WAIT_MINUTES  # noqa: PLC0415

    if character.character_sheet is None or not _bystander_sheets(character, room):
        return False
    cooldowns = room.line_cooldowns
    now = timezone.now()
    if cooldowns.is_waiting(scar_bearer_key(character.pk), now):
        return False
    ready = [
        scar
        for scar in _scars_with_entry_lines(character)
        if not cooldowns.is_waiting(scar_line_key(scar.pk), now)
    ]
    if not ready:
        return False
    # A line that sends nothing (a naming line while she sneaks, {deeds} with no deeds) starts
    # no wait and does not use up the arrival, so the next scar's line is tried.
    random.shuffle(ready)  # NOSONAR game RNG
    for scar in ready:
        text = EntryText(
            bystander_body=scar.entry_line,
            arriver_body=scar.own_entry_line,
            category=NarrativeCategory.ATMOSPHERE,
            cooldown_minutes=SCAR_ENTRY_LINE_WAIT_MINUTES,
            ooc_source=(
                f"Mage Scar entry line, scar '{scar.condition_template.name}' (#{scar.pk}), "
                f"borne by {character.key} (#{character.pk}), #5422"
            ),
        )
        if send_entry_text(
            text,
            character,
            room,
            wait_keys=[scar_line_key(scar.pk), scar_bearer_key(character.pk)],
        ):
            return True
    return False


def _scars_with_entry_lines(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the arriver, any typeclass with a sheet
) -> list[MagicalAlterationTemplate]:
    """Her active, unsuppressed Mage Scars that carry an entry line, from cached rows."""
    scars = []
    for instance in character.conditions.active():
        try:
            scar = instance.condition.magical_alteration
        except ObjectDoesNotExist:
            continue
        if scar.entry_line:
            scars.append(scar)
    return scars

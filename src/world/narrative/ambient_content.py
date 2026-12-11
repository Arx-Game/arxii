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
    EntryLineParent,
    NarrativeCategory,
)
from world.narrative.line_cooldowns import line_key, scar_bearer_key
from world.narrative.models import AmbientEmoteCondition, AmbientEmoteLine

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from flows.models import Trigger
    from typeclasses.rooms import Room
    from world.character_sheets.models import CharacterSheet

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
def _deliver_line(
    line: AmbientEmoteLine,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM
    bystander_sheets: list[CharacterSheet],
    *,
    ooc_source: str,
) -> bool:
    """Send the line's two voices; True when either was sent to anyone."""
    from world.narrative.services import send_narrative_message  # noqa: PLC0415
    from world.stealth.services import is_sneaking  # noqa: PLC0415

    category = (
        NarrativeCategory.RENOWN if _has_renown_condition(line) else NarrativeCategory.ATMOSPHERE
    )
    # Arrivals announce but a sneaking arrival's identity stays hidden (ADR-0228, #3288), so a
    # line that identifies her (name or deeds) is not delivered to the room. A line that does
    # not still fires. The arriver's own line is addressed to her and is unaffected.
    if _line_identifies_arriver(line.bystander_body) and is_sneaking(character):
        bystander_body = None
    else:
        bystander_body = _render_body(line.bystander_body, character)
    arriver_body = _render_body(line.arriver_body, character)
    sent = False
    if bystander_body and bystander_sheets:
        sent = True
        send_narrative_message(
            recipients=bystander_sheets,
            body=bystander_body,
            category=category,
            ooc_note=f"{ooc_source} (bystander register).",
        )
    if arriver_body:
        arriver_sheet = character.character_sheet
        if arriver_sheet is not None:
            sent = True
            send_narrative_message(
                recipients=[arriver_sheet],
                body=arriver_body,
                category=category,
                ooc_note=f"{ooc_source} (arriver register).",
            )
    return sent


def _scar_condition_is_active(trigger: Trigger) -> bool:
    """Whether the bearer's scar condition behind this trigger is active and not suppressed.

    The trigger handler loads ``source_condition`` with its triggers, so this reads no rows.
    """
    from world.conditions.handlers import is_active_at  # noqa: PLC0415

    instance = trigger.source_condition
    if instance is None or instance.resolved_at is not None:
        return False
    return is_active_at(instance, timezone.now())


def _pick_and_roll(lines: list[AmbientEmoteLine]) -> AmbientEmoteLine | None:
    """Pick one line by weight and roll its chance to fire; None when the roll fails."""
    from world.checks.outcome_utils import select_weighted  # noqa: PLC0415

    line = select_weighted(lines)
    if random.randint(1, 100) > line.fire_chance:  # noqa: S311 # NOSONAR game RNG
        return None
    return line


def _deliver_scar_group(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the bearer, any typeclass with a sheet
    room: Room,
    line_ids: list[int],
    trigger: Trigger,
) -> bool:
    """Deliver one of a Mage Scar's entry lines for its bearer's arrival (#5422).

    Three things differ from a room line. Nothing is sent unless the bearer's scar condition
    is active, nor unless another character is in the room to read it. Besides the line's own
    wait in this room, the bearer waits too (``scar_bearer_key``), so her several scars send
    one line per arrival between them; both waits live in the room's ``line_cooldowns``.
    """
    if not _scar_condition_is_active(trigger):
        return False
    bystanders = _bystander_sheets(character, room)
    if not bystanders:
        return False
    cooldowns = room.line_cooldowns
    now = timezone.now()
    if cooldowns.is_waiting(scar_bearer_key(character.pk), now):
        return False
    lines = [
        line
        for line in AmbientEmoteLine.objects.filter(
            pk__in=line_ids, parent_type=EntryLineParent.SCAR, is_active=True
        ).select_related("scar__condition_template")
        if not cooldowns.is_waiting(line_key(line.pk), now)
    ]
    if not lines:
        return False
    line = _pick_and_roll(lines)
    if line is None:
        return False
    scar = line.scar
    sent = _deliver_line(
        line,
        character,
        bystanders,
        ooc_source=(
            f"Mage Scar entry line #{line.pk}, scar '{scar.condition_template.name}' "
            f"(#{scar.pk}), borne by {character.key} (#{character.pk}), #5422"
        ),
    )
    # A line silenced by sneaking or an unfilled slot sent nothing, so it starts no wait.
    if not sent:
        return False
    cooldowns.start(line_key(line.pk), now, line.cooldown_minutes)
    cooldowns.start(scar_bearer_key(character.pk), now, line.cooldown_minutes)
    return True


def deliver_ambient_group(
    *, payload: object, line_ids: list[int], trigger: Trigger | None = None
) -> bool:
    """Pick + deliver one line from an already-matched condition group (#2471 v2).

    Called by a derived Flow's CALL_SERVICE_FUNCTION step once its Trigger's filter has
    already matched — this function never re-decides whether the condition holds, only
    which line (among ``line_ids``) fires, subject to the line's cooldown in this room
    (``Room.line_cooldowns``) and a fire-chance roll.
    A Mage Scar's group passes its ``trigger`` too (#5422), and goes through
    ``_deliver_scar_group``. Returns True when a line fired (for tests); False on any quiet
    exit.
    """
    character = payload.character
    room = payload.destination
    if character is None or room is None:
        return False
    if character.character_sheet is None:
        return False
    if trigger is not None:
        return _deliver_scar_group(character, room, line_ids, trigger)

    cooldowns = room.line_cooldowns
    now = timezone.now()
    fireable = [
        line
        for line in AmbientEmoteLine.objects.filter(pk__in=line_ids, is_active=True)
        if not cooldowns.is_waiting(line_key(line.pk), now)
    ]
    if not fireable:
        return False
    line = _pick_and_roll(fireable)
    if line is None:
        return False

    sent = _deliver_line(
        line,
        character,
        _bystander_sheets(character, room),
        ooc_source="Ambient room reaction (#2471)",
    )
    # The wait is the line's own in this room (``line_cooldowns``), started only when it
    # sent something: an area line waits in each of its rooms apart.
    if not sent:
        return False
    cooldowns.start(line_key(line.pk), now, line.cooldown_minutes)
    return True

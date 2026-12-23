"""Telling the people who are there about a roll made against a consequence pool.

``announce_pool_roll`` is the one place a pool roll is stored, told and spun for a reader: a
character in a fight gets one Narrator outcome line in the fight's scene, one in a room with
an active scene gets one outcome line written for their persona, and either row carries the
roll recorded against it, so the roll's check line and its wheel reach whoever the row
reaches. ``roll_and_announce`` rolls, selects and announces in one call.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import transaction

from world.checks.consequence_resolution import (
    select_consequence,
    select_consequence_from_result,
    selected_consequence_row,
)
from world.checks.services import perform_check
from world.checks.text import result_text
from world.checks.theater import deliver_wheel

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from actions.types import WeightedConsequence
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType, Consequence
    from world.checks.types import CheckResult, ExtraTraitTerm, PendingResolution
    from world.combat.models import CombatEncounter
    from world.scenes.models import Interaction, Persona


@dataclass(frozen=True)
class AnnouncedRoll:
    """What announcing a roll produced: its text line, the row that stores it, and whether
    the line was already sent to the room.

    ``interaction`` is None when no row was written (no fight, no scene, or an ephemeral scene
    that keeps no row). ``delivered`` is True when the line went to the room's telnet sessions
    and its web frame without a row (an ephemeral scene), so the roller already reads it there.
    With neither a row nor ``delivered`` the caller returns ``line`` to the roller in its own
    response, since nobody else reads it.
    """

    line: str
    interaction: Interaction | None
    delivered: bool = False


def unread_roll_line(announced: AnnouncedRoll | None) -> str:
    """The roll's line when nothing sent it to the roller, else an empty string.

    A roll made in a fight or a scene is read in that row, and one made in an ephemeral scene
    was sent to the room as it was rolled. One made anywhere else has no row, so its caller
    returns the line to the roller in its own response.
    """
    if announced is None or announced.interaction is not None or announced.delivered:
        return ""
    return announced.line


def announce_pool_roll(
    character_sheet: CharacterSheet,
    check_type: CheckType,
    pool: ConsequencePool,
    pending: PendingResolution,
) -> AnnouncedRoll:
    """Tell everyone who sees a pool roll its result, store it, and spin the wheel.

    A character in a fight gets one Narrator outcome line in the fight's scene; one in a
    room with an active scene gets one outcome line written for the character's persona.
    Either line carries the roll's text, the roll is recorded against it before it is
    pushed, and the wheel reaches whoever the line reaches. With neither a fight nor a
    scene the wheel reaches the character alone and nothing is stored.
    """
    from world.combat.spectacle import encounter_for_character  # noqa: PLC0415
    from world.mechanics.reactions import ephemeral_scene_in  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    character = character_sheet.character
    check_result = pending.check_result
    selected = pending.selected_consequence
    persona = active_persona_for_sheet(character_sheet)
    who = str(persona.name) if persona is not None else str(character.key)
    consequence = selected_consequence_row(pending)
    label = consequence.label if consequence is not None else ""
    if label == check_result.outcome_name:
        label = ""
    line = result_text(check_result, who=who, outcome_label=label)

    encounter = encounter_for_character(character)
    # The wheel reaches the room its row reaches: the fight's room, wherever she stands.
    location = encounter.room if encounter is not None else character.location
    delivered = False
    if encounter is not None:
        interaction = _write_fight_line(
            encounter, character_sheet, check_type, pool, consequence, check_result, line
        )
    else:
        interaction, delivered = _write_scene_line(
            character_sheet, persona, check_type, pool, consequence, check_result, line
        )
    deliver_wheel(
        title=check_type.public_name,
        check_result=check_result,
        rows=pending.rows,
        selected=selected,
        landed_outcome=check_result.outcome,
        hidden_ids=pending.hidden_ids,
        roller=character,
        interaction=interaction,
        location=location,
        to_room=interaction is None and ephemeral_scene_in(character.location) is not None,
    )
    return AnnouncedRoll(line=line, interaction=interaction, delivered=delivered)


def roll_and_announce(  # noqa: PLR0913 - mirrors select_consequence, plus the pool it rolls
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever rolled, any puppet
    check_type: CheckType,
    target_difficulty: int,
    consequences: Sequence[Consequence | WeightedConsequence],
    *,
    pool: ConsequencePool,
    extra_modifiers: int = 0,
    extra_traits: Sequence[ExtraTraitTerm] = (),
    harm_pool: Sequence[Consequence | WeightedConsequence] | None = None,
) -> tuple[PendingResolution, AnnouncedRoll | None]:
    """Roll ``check_type``, select the consequence and announce the roll to whoever is there.

    The announcement is ``announce_pool_roll``'s. A character with no sheet (an NPC puppet)
    has no persona to write a row for, so the draw goes to them alone through
    ``select_consequence`` and the announcement is None. Does not apply the consequence.
    """
    sheet = character.character_sheet
    if sheet is None:
        pending = select_consequence(
            character,
            check_type,
            target_difficulty,
            consequences,
            extra_modifiers,
            extra_traits=extra_traits,
            harm_pool=harm_pool,
        )
        return pending, None
    check_result = perform_check(
        character, check_type, target_difficulty, extra_modifiers, extra_traits=extra_traits
    )
    pending = select_consequence_from_result(
        character, check_result, consequences, harm_pool=harm_pool
    )
    return pending, announce_pool_roll(sheet, check_type, pool, pending)


def _write_fight_line(  # noqa: PLR0913 - one argument per part of the stored roll
    encounter: CombatEncounter,
    character_sheet: CharacterSheet,
    check_type: CheckType,
    pool: ConsequencePool,
    consequence: Consequence | None,
    check_result: CheckResult,
    line: str,
) -> Interaction | None:
    """The Narrator outcome line for a pool roll made in a fight, with the roll recorded."""
    from actions.definitions.scene_checks import roll_recorder  # noqa: PLC0415
    from world.combat.interaction_services import broadcast_action_outcome  # noqa: PLC0415

    return broadcast_action_outcome(
        encounter=encounter,
        narration=line,
        on_created=roll_recorder(
            character_sheet,
            check_result,
            pool=pool,
            selected_consequence=consequence,
            check_type=check_type,
        ),
    )


def _write_scene_line(  # noqa: PLR0913 - one argument per part of the stored roll
    character_sheet: CharacterSheet,
    persona: Persona | None,
    check_type: CheckType,
    pool: ConsequencePool,
    consequence: Consequence | None,
    check_result: CheckResult,
    line: str,
) -> tuple[Interaction | None, bool]:
    """The outcome line for a pool roll made in a room with an active scene, and whether the
    line was sent to the room without a row.

    Everyone in the room who is not on the web, the character included, is sent the line
    on commit. An ephemeral scene keeps no row, so its room is sent the line the same way with
    no Interaction, and the second value is True. The row is None when there is no room, no
    active scene, no persona or no row.
    """
    from actions.definitions.scene_checks import roll_recorder  # noqa: PLC0415
    from world.magic.services.kindling_moments import kindle_room_roll  # noqa: PLC0415
    from world.mechanics.reactions import tell_room_non_web  # noqa: PLC0415
    from world.scenes.constants import InteractionMode  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        get_active_scene,
        record_interaction,
        send_outcome_text_to_non_web,
    )

    character = character_sheet.character
    room = character.location
    if room is None or persona is None:
        return None, False
    scene = get_active_scene(room)
    if scene is None:
        return None, False
    interaction = record_interaction(
        character=character,
        content=line,
        mode=InteractionMode.OUTCOME,
        scene=scene,
        persona=persona,
        on_created=roll_recorder(
            character_sheet,
            check_result,
            pool=pool,
            selected_consequence=consequence,
            check_type=check_type,
        ),
    )
    if interaction is None:
        tell_room_non_web(room, [line])
        kindle_room_roll(room, check_result)
        return None, True
    transaction.on_commit(lambda: send_outcome_text_to_non_web(interaction, location=room))
    return interaction, False

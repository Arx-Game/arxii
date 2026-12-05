"""What look and glance show of a character: the parts, the details box and the text (#5403).

``read_details`` is the one composition of the details box and the Oddities heading.
``CharacterLookParts`` is everything one look or glance shows; ``format_character_look``
writes it out for telnet, and ``LookAction`` sends the same parts to the web as data.

Players write some of these lines. They are only ever joined into the text, never used as a
format string and never sent through ``msg_contents``, so nothing in them runs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from world.forms.types import OddityLine

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.forms.types import AppearanceReveal, BoxLine
    from world.magic.types.perks import PerkSightLine
    from world.magic.types.sight import SightScarLine

BOX_HEADING = "Physical characteristics"
ODDITIES_HEADING = "Oddities"
DESCRIPTION_HEADING = "Description, written by the player"
HEALTH_LABEL = "Health:"
UNHURT = "unhurt"
AURA_HEADING = "Aura"
SCARS_HEADING = "Mage scars"
PERKS_HEADING = "Perks"
SIGHT_TEXT_LABEL = "Sight text:"

#: The key of an Oddities line a shown perk adds. It names no revealable detail.
_PERK_LINE_KEY = "perk"


@dataclass(frozen=True)
class CharacterLookParts:
    """Everything one look or glance at a character shows one viewer.

    A glance fills ``name``, ``box``, ``oddities`` and ``health`` alone. ``aura``, ``scars``
    and ``perks`` are what a magical sight added to this one look.
    """

    name: str
    box: list[BoxLine]
    oddities: list[OddityLine]
    health: str
    description: str = ""
    description_written: bool = False
    status: str = ""
    allegiance: str = ""
    wearing: str = ""
    markings: str = ""
    extras: list[str] = field(default_factory=list)
    aura: str = ""
    scars: list[SightScarLine] = field(default_factory=list)
    perks: list[PerkSightLine] = field(default_factory=list)


def read_details(
    sheet: CharacterSheet, *, reveal: AppearanceReveal
) -> tuple[list[BoxLine], list[OddityLine]]:
    """The details box and the Oddities lines a viewer with ``reveal`` reads of ``sheet``.

    Oddities are, in order: body parts the shown species lacks, Mage Scars the eye reads,
    and the eye lines of perks switched on for the persona worn. The strongest concealment
    hides the perk lines, as it hides the rest of the body.
    """
    from world.forms.models import ConcealmentLevel  # noqa: PLC0415
    from world.forms.services.appearance import resolve_appearance  # noqa: PLC0415
    from world.magic.services.perks import persona_pronouns, shown_perk_text  # noqa: PLC0415
    from world.magic.services.sight_reading import scar_oddity_lines  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        persona = active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        persona = None
    appearance = resolve_appearance(sheet, reveal=reveal, persona=persona)
    oddities = [*appearance.oddities, *scar_oddity_lines(sheet, reveal=reveal)]

    state = sheet.form_state_or_none
    concealed = (
        state is not None
        and state.active_fake_overlay is not None
        and state.active_fake_overlay.concealment_level == ConcealmentLevel.FULL
    )
    if persona is not None and not concealed:
        perks = shown_perk_text(persona, persona.name, persona_pronouns(persona))
        oddities.extend(OddityLine(_PERK_LINE_KEY, line) for line in perks.look_lines)
    return appearance.box, oddities


def _box_line(line: BoxLine) -> str:
    """``Species: Human (Infernal)``: the shown value, then the real one a viewer revealed."""
    words = [line.value] if line.value else []
    if line.real:
        words.append(f"({line.real})")
    return f"{line.label}: {' '.join(words)}"


def _heading(text: str) -> str:
    return f"|w{text}|n"


def _sight_text(line: str) -> str:
    return f"{SIGHT_TEXT_LABEL} {line}"


def _sight_sections(parts: CharacterLookParts) -> list[str]:
    lines: list[str] = []
    if parts.aura:
        lines += [_heading(AURA_HEADING), parts.aura]
    if parts.scars:
        lines.append(_heading(SCARS_HEADING))
        for scar in parts.scars:
            if scar.eye_line:
                lines.append(scar.eye_line)
            if scar.sight_line:
                lines.append(_sight_text(scar.sight_line))
    if parts.perks:
        lines.append(_heading(PERKS_HEADING))
        for perk in parts.perks:
            lines.append(perk.staff_name)
            if perk.line:
                lines.append(_sight_text(perk.line))
    return lines


def _details_sections(parts: CharacterLookParts) -> list[str]:
    lines = [_heading(BOX_HEADING), *(_box_line(line) for line in parts.box)]
    if parts.oddities:
        lines.append(_heading(ODDITIES_HEADING))
        lines.extend(f"({odd.text})" if odd.revealed else odd.text for odd in parts.oddities)
    return lines


def format_character_look(parts: CharacterLookParts) -> str:
    """The telnet text of a look or a glance. An empty part is left out."""
    lines = [parts.name, *_sight_sections(parts), *_details_sections(parts)]
    if parts.description:
        if parts.description_written:
            lines.append(_heading(DESCRIPTION_HEADING))
        lines.append(parts.description)
    lines.append(f"{_heading(HEALTH_LABEL)} {parts.health}")
    lines += [parts.status, parts.allegiance, parts.wearing, parts.markings, *parts.extras]
    return "\n".join(line for line in lines if line)

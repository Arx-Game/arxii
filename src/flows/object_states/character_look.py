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

from evennia.utils.utils import iter_to_str

from world.forms.types import OddityLine

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.forms.services.appearance import FaceRead
    from world.forms.types import AppearanceReveal, BoxLine
    from world.magic.types.aura_picture import AuraReading
    from world.magic.types.perks import PerkSightLine
    from world.magic.types.sight import SightScarLine

BOX_HEADING = "Physical characteristics"
ODDITIES_HEADING = "Oddities"
DESCRIPTION_HEADING = "Description, written by the player"
HEALTH_LABEL = "Health:"
MARKINGS_LABEL = "Markings:"
UNHURT = "unhurt"
AURA_HEADING = "Aura"
SCARS_HEADING = "Mage Scars"
PERKS_HEADING = "Perks"
SIGHT_TEXT_LABEL = "Sight text:"

#: The key of an Oddities line a shown perk adds. It names no revealable detail.
_PERK_LINE_KEY = "perk"


@dataclass(frozen=True)
class CharacterLookParts:
    """Everything one look or glance at a character shows one viewer.

    A glance fills ``name``, ``box``, ``oddities`` and ``health`` alone. ``aura``, ``scars``
    and ``perks`` are what a magical sight added to this one look. ``findings`` are the
    category lines of hidden things a sense caught, in the order a study numbers them (#5423).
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
    markings: list[OddityLine] = field(default_factory=list)
    extras: list[str] = field(default_factory=list)
    aura: AuraReading | None = None
    scars: list[SightScarLine] = field(default_factory=list)
    perks: list[PerkSightLine] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)


def read_details(
    sheet: CharacterSheet, *, reveal: AppearanceReveal, face: FaceRead | None = None
) -> tuple[list[BoxLine], list[OddityLine]]:
    """The details box and the Oddities lines a viewer with ``reveal`` reads of ``sheet``.

    Oddities are, in order: body parts the shown species lacks, Mage Scars the eye reads,
    and the eye lines of perks switched on for the persona worn. The strongest concealment
    hides the perk lines, as it hides the rest of the body. ``face`` is the face worn now,
    from a caller that has read it.
    """
    from world.forms.models import ConcealmentLevel  # noqa: PLC0415
    from world.forms.services.appearance import FaceRead  # noqa: PLC0415
    from world.magic.services.perks import shown_perk_text  # noqa: PLC0415
    from world.magic.services.sight_reading import scar_oddity_lines  # noqa: PLC0415

    face = face or FaceRead(sheet)
    persona = face.persona
    appearance = face.appearance(reveal)
    oddities = [*appearance.oddities, *scar_oddity_lines(sheet, reveal=reveal, face=face)]

    state = sheet.form_state_or_none
    concealed = (
        state is not None
        and state.active_fake_overlay is not None
        and state.active_fake_overlay.concealment_level == ConcealmentLevel.FULL
    )
    if persona is not None and not concealed:
        perks = shown_perk_text(persona, persona.name, pronouns=face.pronouns)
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
    if parts.aura is not None:
        lines += _aura_section(parts.aura)
    if parts.scars:
        lines += _scar_section(parts.scars)
    if parts.perks:
        lines += _perk_section(parts.perks)
    # Numbered, so telnet can name one: ``study <name> for <n>`` (#5423).
    lines += [f"{number}. {text}" for number, text in enumerate(parts.findings, start=1)]
    return lines


def _aura_section(aura: AuraReading) -> list[str]:
    """The affinities, each resonance and the Soulfray stage, then what she feels (#5642)."""
    from world.magic.services.aura_picture import picture_lines  # noqa: PLC0415

    pictured = picture_lines(aura.picture) if aura.picture is not None else []
    return [_heading(AURA_HEADING), aura.words, *pictured, *aura.feelings]


def _scar_section(scars: list[SightScarLine]) -> list[str]:
    lines = [_heading(SCARS_HEADING)]
    for scar in scars:
        if scar.eye_line:
            lines.append(scar.eye_line)
        if scar.sight_line:
            lines.append(_sight_text(scar.sight_line))
    return lines


def _perk_section(perks: list[PerkSightLine]) -> list[str]:
    lines = [_heading(PERKS_HEADING)]
    for perk in perks:
        lines.append(perk.staff_name)
        if perk.line:
            lines.append(_sight_text(perk.line))
    return lines


def _details_sections(parts: CharacterLookParts) -> list[str]:
    lines = [_heading(BOX_HEADING), *(_box_line(line) for line in parts.box)]
    if parts.oddities:
        lines.append(_heading(ODDITIES_HEADING))
        lines.extend(_seen(odd) for odd in parts.oddities)
    return lines


def _seen(line: OddityLine) -> str:
    """A line as telnet draws it: in parentheses when only this viewer's reveal shows it."""
    return f"({line.text})" if line.revealed else line.text


def markings_line(markings: list[OddityLine]) -> str:
    """The telnet Markings line; empty when there is none, so a look leaves it out."""
    if not markings:
        return ""
    joined = iter_to_str([_seen(marking) for marking in markings], endsep=", and")
    return f"{_heading(MARKINGS_LABEL)} {joined}."


def format_character_look(parts: CharacterLookParts, *, name_suffix: str = "") -> str:
    """The telnet text of a look or a glance. An empty part is left out."""
    lines = [f"{parts.name}{name_suffix}", *_sight_sections(parts), *_details_sections(parts)]
    if parts.description:
        if parts.description_written:
            lines.append(_heading(DESCRIPTION_HEADING))
        lines.append(parts.description)
    lines.append(f"{_heading(HEALTH_LABEL)} {parts.health}")
    lines += [parts.status, parts.allegiance, parts.wearing, markings_line(parts.markings)]
    lines += parts.extras
    return "\n".join(line for line in lines if line)

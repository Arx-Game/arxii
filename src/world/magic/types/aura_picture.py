"""The picture of an aura: its colours, what glows in it and what Soulfray tore (#5642)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict


@dataclass(frozen=True)
class AuraColor:
    """One resonance in the picture.

    ``percent`` is the part of the whole aura it covers, 0 to 100. ``strength`` is the rank of
    its kindled strength and ``strength_name`` the word staff wrote for that rank: 0 and blank
    when it is not kindled, and always in the calm picture.
    """

    name: str
    affinity_name: str
    color_hex: str
    percent: float
    strength: int = 0
    strength_name: str = ""


@dataclass(frozen=True)
class AuraPicture:
    """An aura as the web draws it and telnet lists it, the largest colour first.

    ``strengths`` is the highest strength rank there is. ``soulfray_stage`` counts from 1, out
    of ``soulfray_stages``; it is 0 without Soulfray, and always in the calm picture. Neither
    the reason a player wrote for a feeling nor what kindled a resonance is ever here.
    """

    colors: tuple[AuraColor, ...]
    strengths: int = 0
    soulfray_stage: int = 0
    soulfray_stages: int = 0
    soulfray_name: str = ""


class AuraColorData(TypedDict):
    """An ``AuraColor`` as the web reads it."""

    name: str
    affinity_name: str
    color_hex: str
    percent: float
    strength: int
    strength_name: str


class AuraPictureData(TypedDict):
    """An ``AuraPicture`` as the web reads it, the same in the look, the sheet and the
    owner's aura."""

    colors: list[AuraColorData]
    strengths: int
    soulfray_stage: int
    soulfray_stages: int
    soulfray_name: str


@dataclass(frozen=True)
class AuraReading:
    """What aura sight reads of one character in one look (#5403, #5617, #5642).

    ``words`` says how much of the aura is each affinity. ``feelings`` say what the character
    feels and how deeply, and are empty in a look at oneself. ``picture`` is None for a
    character with no resonance in the aura.
    """

    words: str = ""
    feelings: tuple[str, ...] = ()
    picture: AuraPicture | None = None

"""Works out the picture of an aura, the one place that does (#5642).

``aura_picture`` serves the look, the character's own sheet and the calm sheet everyone else
reads. ``picture_from`` is the arithmetic under it, which the sheet of a character still in
creation calls with the amounts the draft will start with.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from world.magic.types.aura_picture import (
    AuraColor,
    AuraColorData,
    AuraPicture,
    AuraPictureData,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from decimal import Decimal

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import KindledStrengthTier, Resonance

#: The name the game gives the damage magic does to the one who casts it.
SOULFRAY_LABEL = "Soulfray"


def aura_picture(sheet: CharacterSheet, *, live: bool) -> AuraPicture | None:
    """The picture of ``sheet``'s aura, or None when there is no resonance to draw.

    ``live`` adds what is kindled now and how far Soulfray has gone. Only a look that aura
    sight read and the character's own player may ask for it; every other reader gets the calm
    picture, which holds neither.
    """
    aura = sheet.aura_or_none
    if aura is None:
        return None
    percents = {share.affinity_id: share.percent for share in aura.cached_shares}
    earned = [(row.resonance, row.lifetime_earned) for row in sheet.cached_resonances]
    if not live:
        return picture_from(percents, earned)

    from world.magic.models import KindledStrengthTier  # noqa: PLC0415
    from world.magic.services.kindling import kindled_resonances_now  # noqa: PLC0415

    kindled = {
        row.resonance.pk: row.tier for row in kindled_resonances_now(sheet) if row.tier is not None
    }
    strengths = max((tier.rank for tier in KindledStrengthTier.objects.cached_all()), default=0)
    stage, stages, stage_name = _soulfray_progress(sheet)
    return picture_from(
        percents,
        earned,
        kindled=kindled,
        strengths=strengths,
        soulfray_stage=stage,
        soulfray_stages=stages,
        soulfray_name=stage_name,
    )


def picture_from(  # noqa: PLR0913 - the calm facts, then each live one by name
    affinity_percents: Mapping[int, Decimal],
    earned: Iterable[tuple[Resonance, int]],
    *,
    kindled: Mapping[int, KindledStrengthTier] | None = None,
    strengths: int = 0,
    soulfray_stage: int = 0,
    soulfray_stages: int = 0,
    soulfray_name: str = "",
) -> AuraPicture | None:
    """The picture for these affinity shares (affinity id to percent) and earned amounts.

    Each affinity's share is split among its resonances by how much each has earned, evenly
    when none of them has earned anything. An affinity with no resonance draws nothing and the
    rest grow to fill the picture. A resonance that covers nothing is left out unless it is
    kindled.
    """
    kindled = kindled or {}
    by_affinity: dict[int, list[tuple[Resonance, int]]] = defaultdict(list)
    for resonance, amount in earned:
        by_affinity[resonance.affinity_id].append((resonance, amount))

    parts: list[tuple[Resonance, float]] = []
    for affinity_id, rows in by_affinity.items():
        share = float(affinity_percents.get(affinity_id, 0))
        total = sum(amount for _resonance, amount in rows)
        for resonance, amount in rows:
            part = amount / total if total else 1 / len(rows)
            parts.append((resonance, share * part))
    whole = sum(part for _resonance, part in parts)

    colors = [
        AuraColor(
            name=resonance.name,
            affinity_name=resonance.affinity.name,
            color_hex=resonance.color_hex,
            percent=round(part * 100 / whole, 2) if whole else 0.0,
            strength=kindled[resonance.pk].rank if resonance.pk in kindled else 0,
            strength_name=kindled[resonance.pk].name if resonance.pk in kindled else "",
        )
        for resonance, part in parts
        if part > 0 or resonance.pk in kindled
    ]
    if not colors:
        return None
    colors.sort(key=lambda color: (-color.percent, color.name))
    return AuraPicture(
        colors=tuple(colors),
        strengths=strengths,
        soulfray_stage=soulfray_stage,
        soulfray_stages=soulfray_stages,
        soulfray_name=soulfray_name,
    )


def picture_data(picture: AuraPicture | None) -> AuraPictureData | None:
    """The picture as every payload sends it."""
    if picture is None:
        return None
    return AuraPictureData(
        colors=[
            AuraColorData(
                name=color.name,
                affinity_name=color.affinity_name,
                color_hex=color.color_hex,
                percent=color.percent,
                strength=color.strength,
                strength_name=color.strength_name,
            )
            for color in picture.colors
        ],
        strengths=picture.strengths,
        soulfray_stage=picture.soulfray_stage,
        soulfray_stages=picture.soulfray_stages,
        soulfray_name=picture.soulfray_name,
    )


def _soulfray_progress(sheet: CharacterSheet) -> tuple[int, int, str]:
    """Which Soulfray stage the character is in, counted from 1, how many there are, and the
    stage's name. ``(0, 0, "")`` without Soulfray, or before it has reached a stage."""
    from world.conditions.models import ConditionStage  # noqa: PLC0415
    from world.magic.services.soulfray import soulfray_condition_id  # noqa: PLC0415

    condition_id = soulfray_condition_id()
    if condition_id is None:
        return 0, 0, ""
    current = next(
        (
            row.current_stage
            for row in sheet.character.conditions.current()
            if row.condition_id == condition_id and row.current_stage_id is not None
        ),
        None,
    )
    if current is None:
        return 0, 0, ""
    ladder = sorted(
        (row for row in ConditionStage.objects.cached_all() if row.condition_id == condition_id),
        key=lambda row: row.stage_order,
    )
    return ladder.index(current) + 1, len(ladder), current.name


def resonance_line(name: str, affinity_name: str, state: str) -> str:
    """One resonance as telnet lists it: ``Fury (Primal) - Blazing``. ``state`` is the
    strength word staff wrote, whatever case they typed it in, and blank says nothing."""
    head = f"|w{name}|n ({affinity_name})"
    return f"{head} - {state[:1].upper()}{state[1:]}" if state else head


def picture_lines(picture: AuraPicture) -> list[str]:
    """The picture in words, for telnet: each resonance, then the Soulfray stage."""
    lines = [
        resonance_line(color.name, color.affinity_name, color.strength_name)
        for color in picture.colors
    ]
    if picture.soulfray_stage:
        lines.append(
            f"{SOULFRAY_LABEL}: {picture.soulfray_name} "
            f"{picture.soulfray_stage}/{picture.soulfray_stages}."
        )
    return lines

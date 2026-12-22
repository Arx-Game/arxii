"""The effect lines a thread perk shows beside its name (#4458).

A perk's effects live in rows on other pages: its condition template (check modifiers,
resistance modifiers, capability effects and modifier effects) and the vow rows that name it
(situational bonuses, added effects, stat scalings). ``perk_effect_lines`` reads them for many
perks at once and writes each as one plain-words line, so the list and the character sheet
cost the same queries however many perks they show.
"""

from __future__ import annotations

from collections import defaultdict

from world.conditions.models import (
    ConditionCapabilityEffect,
    ConditionCheckModifier,
    ConditionModifierEffect,
    ConditionResistanceModifier,
)
from world.magic.models.perks import ThreadPerk
from world.mechanics.terms import term_label


def _flat_line(label: str, value: int) -> str:
    """A flat authored value as ``<label> +N`` or ``<label> -N``."""
    return f"{label} {value:+d}"


def _check_lines(template_ids: set[int]) -> list[tuple[int, str]]:
    rows = (
        ConditionCheckModifier.objects.filter(condition_id__in=template_ids)
        .select_related("check_type", "check_category")
        .order_by("pk")
    )
    found = []
    for row in rows:
        if row.modifier_value:
            label = f"{(row.check_type or row.check_category).name} checks"
            found.append(
                (
                    row.condition_id,
                    label if row.scales_with_severity else _flat_line(label, row.modifier_value),
                )
            )
    return found


def _resistance_lines(template_ids: set[int]) -> list[tuple[int, str]]:
    rows = (
        ConditionResistanceModifier.objects.filter(condition_id__in=template_ids)
        .select_related("damage_type")
        .order_by("pk")
    )
    found = []
    for row in rows:
        if row.modifier_value:
            label = f"{row.damage_type.name if row.damage_type else 'Damage'} resistance"
            found.append(
                (
                    row.condition_id,
                    label if row.scales_with_severity else _flat_line(label, row.modifier_value),
                )
            )
    return found


def _capability_lines(template_ids: set[int]) -> list[tuple[int, str]]:
    rows = (
        ConditionCapabilityEffect.objects.filter(condition_id__in=template_ids)
        .select_related("capability")
        .order_by("pk")
    )
    found = []
    for row in rows:
        if row.level_tenths < 0:
            found.append((row.condition_id, f"{row.capability.name} {row.level_tenths / 10:+.1f}"))
        elif row.level_tenths > 0:
            found.append((row.condition_id, row.capability.name))
    return found


def _modifier_lines(template_ids: set[int]) -> list[tuple[int, str]]:
    rows = (
        ConditionModifierEffect.objects.filter(condition_id__in=template_ids)
        .select_related("modifier_target")
        .order_by("pk")
    )
    found = []
    for row in rows:
        if row.value:
            # Staff's own words for the target when they wrote any (#5654).
            target = row.modifier_target
            label = target.player_words.strip() or term_label(target.name)
            sized = row.has_amount_input or row.scales_with_severity
            found.append((row.condition_id, label if sized else _flat_line(label, row.value)))
    return found


def condition_effect_lines(template_ids: set[int]) -> dict[int, list[str]]:
    """One line per condition-level effect row, keyed by condition template id.

    Only rows on the template itself count; a row on one of the condition's stages depends on
    the stage the holder reaches. A flat authored value prints as ``+N`` or ``-N``; a row whose
    amount is derived from an input or scales with severity prints its label alone, because no
    one number is what a holder gets. A row of 0 adds nothing and is left out. Order: check
    modifiers, resistance modifiers, capability effects, modifier effects.
    """
    lines: dict[int, list[str]] = defaultdict(list)
    if not template_ids:
        return lines
    for read in (_check_lines, _resistance_lines, _capability_lines, _modifier_lines):
        for template_id, line in read(template_ids):
            lines[template_id].append(line)
    return lines


def perk_effect_lines(perk_ids: set[int]) -> dict[int, list[str]]:
    """Each perk's effect lines in plain words, keyed by perk id; a perk with none is absent.

    In order per perk: the rows of its condition template, then the situational bonuses, added
    effects and stat scalings that name it as their focus pick
    (``world.covenants.focus_picks.pick_effect_lines``, the one writer of those lines). A fixed
    number of queries however many perks are asked about, and none for an empty set.
    """
    # The covenants package imports world.magic.services.perks at module level, so the import
    # the other way waits until the call.
    from world.covenants.focus_picks import pick_effect_lines  # noqa: PLC0415

    if not perk_ids:
        return {}
    templates = dict(
        ThreadPerk.objects.filter(pk__in=perk_ids, condition_template__isnull=False).values_list(
            "pk", "condition_template_id"
        )
    )
    by_template = condition_effect_lines(set(templates.values()))
    by_pick = pick_effect_lines(perk_ids)
    result: dict[int, list[str]] = {}
    for perk_id in perk_ids:
        template_id = templates.get(perk_id)
        found = [
            *(by_template[template_id] if template_id is not None else []),
            *by_pick.get(perk_id, []),
        ]
        if found:
            result[perk_id] = found
    return result

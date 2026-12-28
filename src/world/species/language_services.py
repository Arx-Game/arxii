"""Speech comprehension services (#2993): garbling + fluency resolution.

Two fluency reads (#4090): ``fluency_value`` is trained fluency, the only one the speak
gate, the speaker's band, teaching and self-study read. ``comprehension_value`` is what a
LISTENER understands: trained fluency plus active-condition bonuses, so a condition grants
understanding and never speech.

Deterministic garble (seed_key) is what lets live delivery, WS push, and
scene-log reads all agree on which words leaked - and lets a player who later
learns the language re-read old logs in the clear (live recompute; see the
#2993 ADR for the deliberate divergence from ADR-0170 snapshotting).
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING
import zlib

from world.species.language_constants import BAND_KEEP_RATIO, Fluency, fluency_band
from world.species.types import ConditionFluencyBonus

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import CapabilityType
    from world.species.models import Language

_COMPREHENSION_ORDER = [Fluency.NONE, Fluency.BROKEN, Fluency.CONVERSATIONAL, Fluency.FLUENT]


def garble_text(text: str, keep_ratio: float, *, seed_key: str | None = None) -> str:
    """Word-survival garble. seed_key=None -> SystemRandom (mutter's behavior)."""
    words = text.split()
    if not words or keep_ratio <= 0.0:
        return "..."
    if keep_ratio >= 1.0:
        return text
    if seed_key is None:
        rng: random.Random = random.SystemRandom()  # NOSONAR game RNG, not crypto
    else:
        rng = random.Random(zlib.crc32(seed_key.encode()))  # noqa: S311 # NOSONAR game RNG, not crypto
    kept_flags = [rng.random() < keep_ratio for _ in words]  # NOSONAR game RNG, not crypto
    if not any(kept_flags):
        kept_flags[rng.randrange(len(words))] = True  # NOSONAR game RNG, not crypto
    parts: list[str] = []
    for word, kept in zip(words, kept_flags, strict=True):
        if kept:
            parts.append(word)
        elif not parts or parts[-1] != "...":
            parts.append("...")
    return " ".join(parts)


def speech_seed(language_id: int, text: str) -> str:
    """Stable seed so every channel (live, WS, log) garbles identically."""
    return f"{language_id}:{text}"


def fluency_value(sheet: CharacterSheet, language: Language) -> int:
    """The sheet's 1-100 fluency in language (0 = none/no trait link)."""
    if language.trait_id is None:
        return 0
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415

    row = CharacterTraitValue.objects.filter(character=sheet, trait_id=language.trait_id).first()
    return row.value if row else 0


def trained_languages(sheet_id: int) -> QuerySet[Language]:
    """The languages a character has trained any fluency in, by name.

    What a condition lends (``condition_language_bonuses``) is not among them.
    """
    from world.species.models import Language  # noqa: PLC0415
    from world.traits.services import trained_traits  # noqa: PLC0415

    return Language.objects.filter(trait__in=trained_traits(sheet_id)).order_by("name")


def comprehension_value(sheet: CharacterSheet, language: Language) -> int:
    """Listener-side fluency: trained plus active-condition bonuses, floored at 0 (#4090).

    The single-sheet entry point to ``comprehension_values``; see there for the rule.
    """
    return comprehension_values([sheet.pk], language)[sheet.pk]


def comprehension_values(
    sheet_ids: Iterable[int],
    language: Language,
    *,
    trained_by_sheet: dict[int, int] | None = None,
) -> dict[int, int]:
    """Listener-side fluency for many sheets at once, keyed by sheet pk (#4090).

    Trained fluency plus active-condition bonuses, floored at 0. Only the LISTENER reads
    this. The speak gate, the speaker's own band, teaching and self-study keep reading
    ``fluency_value`` (trained), so a condition grants understanding and never speech.
    Only active conditions count (``CharacterModifier`` rows from distinctions or
    equipment do not), through the one ``ModifierTarget`` that
    ``ModifierTarget.get_for_trait`` returns for the language's trait.

    This is the ONE comprehension rule (Controller ruling F2) -- live delivery and the
    scene-log reread both compute through here, never a parallel re-derivation.
    ``trained_by_sheet``, when given, is used as the trained-fluency read instead of
    querying ``CharacterTraitValue`` again -- the reread passes its own page-batched
    ``_fluency_map`` so the two callers share the formula without a duplicate query;
    every id this function needs must already be a key in it (0 when absent, same as
    the self-queried default).

    At most three queries however many sheets: one trained-fluency read (skipped
    entirely when ``trained_by_sheet`` is supplied), then the pure batched condition
    read (``condition_modifier_totals_by_sheet``, which never tears down an expired
    condition). A live say computes every listener's value with one call. Every
    requested id is in the result (0 when it has no fluency row or no sheet).
    """
    ids = set(sheet_ids)
    if not ids:
        return {}
    if language.trait_id is None:
        return dict.fromkeys(ids, 0)
    from world.conditions.services import condition_modifier_totals_by_sheet  # noqa: PLC0415
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415

    if trained_by_sheet is None:
        from world.traits.models import CharacterTraitValue  # noqa: PLC0415

        trained_by_sheet = dict(
            CharacterTraitValue.objects.filter(
                character_id__in=ids, trait_id=language.trait_id
            ).values_list("character_id", "value")
        )
    target = ModifierTarget.get_for_trait(language.trait)
    bonuses = condition_modifier_totals_by_sheet(ids, target) if target is not None else {}
    return {pk: max(0, trained_by_sheet.get(pk, 0) + bonuses.get(pk, 0)) for pk in ids}


def condition_language_bonuses(sheet: CharacterSheet) -> dict[int, ConditionFluencyBonus]:
    """Every language an active condition on *sheet* changes, keyed by Language pk (#4090).

    Backs the sheet's temporary rows. Two queries: the active conditions (the same pure
    read ``comprehension_value`` uses, so an expired in-game-time condition is skipped and
    never torn down), then the language-trait effects on their templates and current
    stages. Only the target ``ModifierTarget.get_for_trait`` picks for a language counts,
    matching ``comprehension_value``. Languages whose contributions sum to 0 are left out;
    ``sources`` lists each contributing condition's name once, in the order read.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.conditions.models import ConditionModifierEffect  # noqa: PLC0415
    from world.conditions.services import (  # noqa: PLC0415
        active_condition_instances_by_sheet,
        scaled_condition_effect_value,
    )
    from world.mechanics.models import ModifierTarget  # noqa: PLC0415
    from world.traits.models import TraitType  # noqa: PLC0415

    instances = active_condition_instances_by_sheet([sheet.pk])
    if not instances:
        return {}
    condition_ids = {instance.condition_id for instance in instances}
    stage_ids = {instance.current_stage_id for instance in instances if instance.current_stage_id}
    effects = [
        effect
        for effect in ConditionModifierEffect.objects.filter(
            Q(condition_id__in=condition_ids) | Q(stage_id__in=stage_ids),
            modifier_target__target_trait__trait_type=TraitType.LANGUAGE,
            modifier_target__target_trait__language__isnull=False,
        ).select_related("modifier_target__target_trait__language")
        if ModifierTarget.get_for_trait(effect.modifier_target.target_trait)
        == effect.modifier_target
    ]
    totals: dict[int, int] = {}
    sources: dict[int, list[str]] = {}
    for instance in instances:
        for effect in effects:
            on_condition = effect.condition_id == instance.condition_id
            on_stage = effect.stage_id is not None and effect.stage_id == instance.current_stage_id
            if not (on_condition or on_stage):
                continue
            value = scaled_condition_effect_value(effect, instance)
            if value == 0:
                continue
            language_id = effect.modifier_target.target_trait.language.pk
            totals[language_id] = totals.get(language_id, 0) + value
            names = sources.setdefault(language_id, [])
            if instance.condition.name not in names:
                names.append(instance.condition.name)
    return {
        language_id: ConditionFluencyBonus(
            language_id=language_id, total=total, sources=tuple(sources[language_id])
        )
        for language_id, total in totals.items()
        if total != 0
    }


def effective_band(speaker_band: Fluency, listener_band: Fluency) -> Fluency:
    """min(speaker, listener) - a broken speaker is hard for everyone."""
    s = _COMPREHENSION_ORDER.index(speaker_band)
    lo = _COMPREHENSION_ORDER.index(listener_band)
    return _COMPREHENSION_ORDER[min(s, lo)]


def lowest_band(*bands: Fluency | None) -> Fluency | None:
    """The least of the bands, where None (no way to follow at all) is below every band."""
    if any(band is None for band in bands):
        return None
    return min((band for band in bands if band is not None), key=_COMPREHENSION_ORDER.index)


def highest_band(bands: Iterable[Fluency | None]) -> Fluency | None:
    """The best of the bands, where None (no way to follow at all) is below every band."""
    kept = [band for band in bands if band is not None]
    return max(kept, key=_COMPREHENSION_ORDER.index) if kept else None


def _following_capabilities() -> list[CapabilityType]:
    """Hearing and every capability an ``Application`` marks as following speech.

    Empty when there is no hearing row: nothing can lower hearing then, so everyone follows
    fully (the unseeded reading of a foundational capability).
    """
    from world.conditions.constants import FoundationalCapability  # noqa: PLC0415
    from world.conditions.models import CapabilityType  # noqa: PLC0415
    from world.mechanics.constants import WayOfPerceiving  # noqa: PLC0415
    from world.mechanics.models import Application  # noqa: PLC0415

    # Both catalogs are kept whole in memory, so a repeat say costs no query here.
    hearing = next(
        (
            row
            for row in CapabilityType.objects.cached_all()
            if row.name == FoundationalCapability.HEARING
        ),
        None,
    )
    if hearing is None:
        return []
    followers = [
        row
        for row in Application.objects.cached_all()
        if row.way_of_perceiving == WayOfPerceiving.FOLLOWS_SPEECH
    ]
    return [hearing, *(row.capability for row in followers)]


def _band_of(sheet: CharacterSheet, capabilities: list[CapabilityType]) -> Fluency | None:
    from decimal import Decimal  # noqa: PLC0415

    from world.conditions.services import get_effective_capability_level  # noqa: PLC0415
    from world.species.models import SpeechFollowingBand  # noqa: PLC0415

    level = max(
        (get_effective_capability_level(sheet, capability) for capability in capabilities),
        default=Decimal(0),
    )
    if level <= 0:
        return None
    tenths = level * 10
    covering = [
        row for row in SpeechFollowingBand.objects.cached_all() if row.up_to_level_tenths >= tenths
    ]
    if not covering:
        return Fluency.FLUENT
    return Fluency(min(covering, key=lambda row: row.up_to_level_tenths).band)


def speech_band_for(sheet: CharacterSheet) -> Fluency | None:
    """How well ``sheet``'s character follows what is said, by her best way of following speech.

    The best effective level among hearing and every capability an ``Application`` marks as
    following speech (lip reading, mind reading), read through ``SpeechFollowingBand``: the
    smallest row at or above her level gives the band, a level above every row gives
    ``Fluency.FLUENT``, and a level of 0 gives None (no way at all, the line reads ``"..."``).
    A compensating capability that a condition nullifies reads 0, so she drops back to her
    hearing alone. With no hearing row nothing can lower hearing, so she follows fully.
    """
    capabilities = _following_capabilities()
    return _band_of(sheet, capabilities) if capabilities else Fluency.FLUENT


def speech_bands(sheets: Iterable[CharacterSheet]) -> dict[int, Fluency | None]:
    """``speech_band_for`` for every sheet in ``sheets``, worked out once for a room (#5350).

    Keyed by sheet pk (which is the character's object pk). Empty when there is no hearing
    row, so ``.get(pk, Fluency.FLUENT)`` is the whole reading of a listener. The caller
    passes the sheets it holds (``listener_sheets`` for the objects in a room), so nothing
    is read here once those are in memory (#5557).
    """
    capabilities = _following_capabilities()
    if not capabilities:
        return {}
    return {sheet.pk: _band_of(sheet, capabilities) for sheet in sheets}


def listener_sheets(listeners: Iterable[ObjectDB]) -> list[CharacterSheet]:
    """The sheet of each of ``listeners`` that has one: an exit or a lantern has none.

    Read off the object (``character_sheet``), which keeps its sheet, or the lack of one,
    after the first read.
    """
    return [sheet for obj in listeners if (sheet := obj.character_sheet) is not None]


def render_speech(
    text: str,
    *,
    language: Language | None,
    speaker_band: Fluency,
    listener_value: int,
    speech_band: Fluency | None = Fluency.FLUENT,
) -> str:
    """The text as a listener with listener_value fluency comprehends it.

    ``speech_band`` is how well she follows speech at all (``speech_band_for``): the band used
    is the lowest of the speaker's, her language band and her own, and None reads ``"..."``.
    A universal language (or none) needs no fluency, so only the speaker's band and hers apply.
    """
    if language is None or language.is_universal:
        language_band = Fluency.FLUENT
        seed_id = language.pk if language is not None else 0
    else:
        language_band = fluency_band(listener_value)
        seed_id = language.pk
    band = lowest_band(effective_band(speaker_band, language_band), speech_band)
    if band is None:
        return "..."
    if band == Fluency.FLUENT:
        return text
    return garble_text(text, BAND_KEEP_RATIO[band], seed_key=speech_seed(seed_id, text))

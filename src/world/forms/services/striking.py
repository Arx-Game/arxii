"""Striking features (#5283): a feature that is alluring, menacing or majestic.

A striking feature is not a row of its own. It is a ``CharacterModifier`` on the
``allure``, ``menace`` or ``majesty`` target whose ``ModifierSource`` names the feature
it sits on (a ``FormTrait`` such as eye color, or a ``FormMarking`` such as a scar).
The three targets are the ones crafters already work into items and the ones the
Attractive card already adds to, so a feature, a garment and a card all push on the
same number, and nothing is authored to stand for a quality (owner ruling 2026-11-21).

``add_striking_feature`` is the single write seam. Character creation calls it at
finalize, once for each row the draft holds (``DraftStrikingFeature``). Nothing adds or
removes one after creation yet.

The bonus is flat: it is not scaled by a distinction that amplifies other sources of
the same target, and it does not use the rank size table, the way an achievement's
bonus does not (``get_modifier_breakdown`` adds recognized non-distinction sources as
flat addends).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q

from world.forms.constants import STRIKING_FEATURE_VALUE, StrikingQuality
from world.forms.types import StrikingFeatureLine
from world.mechanics.models import CharacterModifier, ModifierSource, ModifierTarget

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.forms.models import FormMarking, FormTrait

#: The category the three targets are authored in. A database that also holds a target
#: of the same name in another category reads this one.
_QUALITY_CATEGORY_NAME = "roll_modifier"


class StrikingFeatureError(ValueError):
    """Raised when a striking feature cannot be added.

    Carries a fixed ``user_message`` so a caller can show a safe string.
    """

    user_message = "That striking feature can't be added."


class StrikingFeatureNeedsOneFeatureError(StrikingFeatureError):
    """A striking feature sits on a trait or on a marking, never both and never neither."""

    user_message = "A striking feature sits on one feature."


class StrikingQualityUnavailableError(StrikingFeatureError):
    """The quality's modifier target is missing from this database."""

    user_message = "That quality is not available."


class StrikingFeatureNotOwnError(StrikingFeatureError):
    """The marking is on another character's body."""

    user_message = "That marking is not this character's."


class StrikingFeatureHeldError(StrikingFeatureError):
    """The character already has this quality on this feature."""

    user_message = "This feature already has that quality."


def quality_targets() -> dict[StrikingQuality, ModifierTarget]:
    """The qualities this database can offer, each with the target it adds to (#5283).

    A target is found by its name without regard to case, because staff capitalise
    authored names (production holds "Majesty" beside "allure" and "menace"). A
    quality whose target is missing or inactive is left out, so it is not offered.
    One query for all three.
    """
    wanted = Q()
    for quality in StrikingQuality:
        wanted |= Q(name__iexact=quality.value)
    rows = sorted(
        ModifierTarget.objects.filter(wanted, is_active=True).select_related("category"),
        key=lambda target: (target.category.name != _QUALITY_CATEGORY_NAME, target.pk),
    )
    found: dict[str, ModifierTarget] = {}
    for target in rows:
        found.setdefault(target.name.lower(), target)
    return {quality: found[quality.value] for quality in StrikingQuality if quality.value in found}


def quality_for_target(target: ModifierTarget) -> StrikingQuality | None:
    """The quality whose target ``target`` is by name, or None."""
    name = target.name.lower()
    return StrikingQuality(name) if name in StrikingQuality.values else None


def feature_source(
    *, trait: FormTrait | None = None, marking: FormMarking | None = None
) -> ModifierSource:
    """The one ``ModifierSource`` that names a feature, created if missing (#5283).

    A trait's source is shared by every character with a striking feature on that
    trait; a marking's source belongs to the one character whose marking it is. The
    two partial unique constraints on ``ModifierSource`` keep each to one row.
    """
    if (trait is None) == (marking is None):
        raise StrikingFeatureNeedsOneFeatureError
    if trait is not None:
        source, _ = ModifierSource.objects.get_or_create(feature_trait=trait)
    else:
        source, _ = ModifierSource.objects.get_or_create(feature_marking=marking)
    return source


@transaction.atomic
def add_striking_feature(
    sheet: CharacterSheet,
    *,
    quality: StrikingQuality | str,
    trait: FormTrait | None = None,
    marking: FormMarking | None = None,
) -> CharacterModifier:
    """Give ``sheet`` a striking feature: one modifier on the quality's target (#5283).

    Refuses a quality the character already has on that feature. "One modifier per
    character, target and feature" cannot be a database constraint, because the
    feature is on the source's table, so the check runs under a lock on the sheet's
    row. Refuses a marking on another character's body: the modifier's character and
    the marking's are two statements of one fact, and a mismatch would hide one
    character's bonus under another's clothes.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    quality = StrikingQuality(quality)
    target = quality_targets().get(quality)
    if target is None:
        raise StrikingQualityUnavailableError
    if marking is not None and marking.form.character_id != sheet.pk:
        raise StrikingFeatureNotOwnError
    source = feature_source(trait=trait, marking=marking)
    # The lock serializes two writers adding the same quality to the same feature.
    CharacterSheet.objects.select_for_update().filter(pk=sheet.pk).first()
    if CharacterModifier.objects.filter(character=sheet, source=source, target=target).exists():
        raise StrikingFeatureHeldError
    return CharacterModifier.objects.create(
        character=sheet,
        target=target,
        value=STRIKING_FEATURE_VALUE,
        source=source,
    )


def marking_feature_label(name: str, region_display: str) -> str:
    """A marking as the sheet's Striking features block names it: "Burn scar (face)".

    A marking's name alone does not say where it is; the block reads beside hair and
    eyes, so it carries the region. The in-game sheet and the waiting sheet both name
    a marking through this.
    """
    return f"{name} ({region_display.lower()})"


def striking_feature_lines(features: list[tuple[str, str]]) -> list[StrikingFeatureLine]:
    """Fold ``(feature name, quality)`` pairs into one line per feature (#5283).

    A feature's qualities read in the order the page offers them (Alluring, Menacing,
    Majestic) and the features read by name. The sheet and the waiting sheet both
    build their "Striking features" block through this.
    """
    order = {quality.value: index for index, quality in enumerate(StrikingQuality)}
    by_feature: dict[str, set[str]] = {}
    for feature, quality in features:
        by_feature.setdefault(feature, set()).add(StrikingQuality(quality).value)
    return [
        StrikingFeatureLine(
            feature=feature,
            qualities=[
                StrikingQuality(value).label
                for value in sorted(by_feature[feature], key=order.__getitem__)
            ],
        )
        for feature in sorted(by_feature, key=str.lower)
    ]


def striking_features(
    sheet: CharacterSheet, *, visible_only: bool = False, lasting_only: bool = False
) -> list[StrikingFeatureLine]:
    """The character's striking features, one line per feature (#5283).

    Reads the modifiers whose source names a feature. One query. ``visible_only`` leaves
    out a marking the worn layers cover, which is what a person looking at the character
    can see; the owner and staff read every one. ``lasting_only`` reads nothing worn, so it
    leaves out every marking and every trait with a spot on the body: only what is worn now
    says whether one shows (#5403).
    """
    from world.mechanics.services import visible_feature_modifiers  # noqa: PLC0415

    rows = list(
        CharacterModifier.objects.filter(character=sheet)
        .filter(Q(source__feature_trait__isnull=False) | Q(source__feature_marking__isnull=False))
        .select_related("target", "source__feature_trait", "source__feature_marking")
    )
    if lasting_only:
        rows = [
            row
            for row in rows
            if row.source.feature_marking_id is None and not row.source.feature_trait.body_region
        ]
    elif visible_only:
        rows = visible_feature_modifiers(sheet, rows)
    pairs: list[tuple[str, str]] = []
    for row in rows:
        quality = quality_for_target(row.target)
        if quality is None:
            continue
        marking = row.source.feature_marking if row.source.feature_marking_id else None
        label = (
            marking_feature_label(marking.name, marking.get_body_region_display())
            if marking is not None
            else row.source.source_display
        )
        pairs.append((label, quality.value))
    return striking_feature_lines(pairs)

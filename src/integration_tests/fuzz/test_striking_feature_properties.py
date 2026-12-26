"""Fuzz: striking features add up, and only the ones that show count (#5697).

The rules, from ``docs/systems/forms.md`` ("Striking features") and ADR-5283:

- A striking feature is one modifier of 2 on the allure, menace or majesty target, whose
  source names the feature. "One feature can hold each quality once."
- The targets are found "by name without regard to case ... among the active ones, preferring
  the ``roll_modifier`` category; a quality whose target is missing is not offered" and
  "a row naming both or neither kind of feature" is refused.
- "A covered marking gives nothing ... A trait has no covering rule."
- The sheet lists "one line per feature, the qualities in the page's order", and names a
  marking with its place: "Burn scar (face)".
- "A trait's source is shared by every character with a striking feature on that trait."
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.character_sheets.factories import CharacterSheetFactory
from world.forms.constants import MarkingKind, StrikingQuality
from world.forms.factories import FormTraitFactory
from world.forms.models import CharacterForm, CharacterFormState, FormType
from world.forms.services.markings import grant_marking, remove_marking
from world.forms.services.striking import (
    StrikingFeatureHeldError,
    StrikingFeatureNeedsOneFeatureError,
    StrikingFeatureNotOwnError,
    StrikingQualityUnavailableError,
    add_striking_feature,
    quality_targets,
    striking_features,
)
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.mechanics.constants import SOURCE_TYPE_FEATURE
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import CharacterModifier, ModifierSource, ModifierTarget
from world.mechanics.services import get_modifier_total

PAGE_ORDER = ["Alluring", "Menacing", "Majestic"]
TARGET_NAMES = {"Alluring": "allure", "Menacing": "menace", "Majestic": "majesty"}
QUALITIES = {label: StrikingQuality(name) for label, name in TARGET_NAMES.items()}

# Each feature: how the sheet names it, and where clothing could cover it.
EYES, TAIL, SCAR, BRAND = "Eye Color", "Tail", "Burn scar (face)", "a brand (torso)"
PLACES = {SCAR: BodyRegion.FACE, BRAND: BodyRegion.TORSO}

adds = st.lists(
    st.tuples(st.sampled_from([EYES, TAIL, SCAR, BRAND]), st.sampled_from(PAGE_ORDER)), max_size=8
)


def _wear(sheet, region: str) -> None:
    template = ItemTemplateFactory(is_revealing=False)
    slot = {"body_region": region, "equipment_layer": EquipmentLayer.BASE}
    TemplateSlotFactory(template=template, **slot)
    garment = ItemInstanceFactory(template=template, holder_character_sheet=sheet)
    EquippedItemFactory(character=sheet, item_instance=garment, **slot)
    sheet.character.equipped_items.invalidate()


class StrikingFeaturesAddUp(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        adds=adds,
        clothed=st.sets(st.sampled_from([BodyRegion.FACE, BodyRegion.TORSO, BodyRegion.LEFT_LEG])),
    )
    @example(adds=[], clothed=set())
    @example(adds=[(EYES, "Alluring"), (EYES, "Menacing"), (EYES, "Alluring")], clothed=set())
    # Added out of the page's order.
    @example(adds=[(EYES, "Menacing"), (EYES, "Alluring"), (SCAR, "Majestic")], clothed=set())
    @example(adds=[(SCAR, "Menacing"), (BRAND, "Menacing")], clothed={BodyRegion.FACE})
    @example(adds=[(SCAR, "Menacing")], clothed={BodyRegion.TORSO, BodyRegion.LEFT_LEG})
    def test_each_one_that_shows_is_two_on_its_quality(
        self, adds: list[tuple[str, str]], clothed: set[str]
    ) -> None:
        flush_test_caches()
        roll = ModifierCategoryFactory(name="roll_modifier")
        targets = {
            label: ModifierTargetFactory(name=name, category=roll)
            for label, name in TARGET_NAMES.items()
        }
        sheet, other = CharacterSheetFactory(), CharacterSheetFactory()
        scar = grant_marking(
            sheet, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Burn scar"
        )
        brand = grant_marking(
            sheet, body_region=BodyRegion.TORSO, kind=MarkingKind.BRAND, name="a brand"
        )
        # Marked twice, she still has the one true body.
        body = CharacterForm.objects.get(character=sheet)
        self.assertEqual((body.form_type, scar.form, brand.form), (FormType.TRUE, body, body))
        states = CharacterFormState.objects.filter(character=sheet)
        self.assertEqual([state.active_form for state in states], [body])
        features = {
            EYES: {"trait": FormTraitFactory(name="eye_color", display_name="Eye Color")},
            TAIL: {"trait": FormTraitFactory(name="tail", display_name="Tail")},
            SCAR: {"marking": scar},
            BRAND: {"marking": brand},
        }

        held: set[tuple[str, str]] = set()
        for feature, quality in adds:
            if (feature, quality) in held:
                with self.assertRaises(StrikingFeatureHeldError):
                    add_striking_feature(sheet, quality=QUALITIES[quality], **features[feature])
            else:
                add_striking_feature(sheet, quality=QUALITIES[quality], **features[feature])
            held.add((feature, quality))
        self.assertEqual(CharacterModifier.objects.filter(character=sheet).count(), len(held))
        sources = ModifierSource.objects.all()
        self.assertEqual(
            [source.source_type for source in sources],
            [SOURCE_TYPE_FEATURE] * len({name for name, _ in held}),
        )

        for region in clothed:
            _wear(sheet, region)
        self._check(sheet, targets, held, clothed)

        # A stranger with the same eyes has their own bonus, from the same source.
        add_striking_feature(other, quality=StrikingQuality.ALLURING, **features[EYES])
        self.assertEqual(get_modifier_total(other, targets["Alluring"]), 2)
        self.assertEqual(
            ModifierSource.objects.filter(feature_trait=features[EYES]["trait"]).count(), 1
        )
        self._check(sheet, targets, held, clothed)

        # When the scar goes, what it gave goes too.
        scar_pk = scar.pk
        remove_marking(scar)
        left = {row for row in held if row[0] != SCAR}
        self._check(sheet, targets, left, clothed)
        self.assertEqual(CharacterModifier.objects.filter(character=sheet).count(), len(left))
        self.assertFalse(ModifierSource.objects.filter(feature_marking=scar_pk).exists())

    def _check(
        self,
        sheet,
        targets: dict[str, ModifierTarget],
        held: set[tuple[str, str]],
        clothed: set[str],
    ) -> None:
        for quality, target in targets.items():
            showing = [
                feature
                for feature, its_quality in held
                if its_quality == quality and PLACES.get(feature) not in clothed
            ]
            self.assertEqual(get_modifier_total(sheet, target), 2 * len(showing), quality)
        lines = [(line.feature, line.qualities) for line in striking_features(sheet)]
        self.assertEqual(
            lines,
            [
                (feature, [quality for quality in PAGE_ORDER if (feature, quality) in held])
                for feature in sorted({name for name, _ in held}, key=str.lower)
            ],
        )

    def test_a_feature_is_one_trait_or_one_marking_of_her_own(self) -> None:
        ModifierTargetFactory(name="allure", category=ModifierCategoryFactory(name="roll_modifier"))
        sheet = CharacterSheetFactory()
        eyes = FormTraitFactory(name="eye_color")
        hers, theirs = (
            grant_marking(
                owner, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="Burn scar"
            )
            for owner in (sheet, CharacterSheetFactory())
        )
        for named, refusal in (
            ({}, StrikingFeatureNeedsOneFeatureError),
            ({"trait": eyes, "marking": hers}, StrikingFeatureNeedsOneFeatureError),
            ({"marking": theirs}, StrikingFeatureNotOwnError),
        ):
            with self.assertRaises(refusal):
                add_striking_feature(sheet, quality=StrikingQuality.ALLURING, **named)
        self.assertFalse(CharacterModifier.objects.filter(character=sheet).exists())


spellings = st.sampled_from([str.lower, str.title, str.upper])


class AQualityIsOfferedWhileItsTargetExists(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        rows=st.lists(
            st.tuples(
                st.sampled_from(PAGE_ORDER),
                st.sampled_from(["aaa", "roll_modifier"]),
                spellings,
                st.booleans(),
            ),
            max_size=5,
            unique_by=lambda row: row[:2],
        )
    )
    @example(rows=[("Majestic", "roll_modifier", str.title, True)])
    @example(rows=[(quality, "roll_modifier", str.title, True) for quality in reversed(PAGE_ORDER)])
    @example(rows=[("Menacing", "roll_modifier", str.lower, False)])
    @example(
        rows=[("Alluring", "aaa", str.lower, True), ("Alluring", "roll_modifier", str.lower, True)]
    )
    def test_the_active_target_of_that_name_is_found(self, rows: list[tuple]) -> None:
        flush_test_caches()
        found: dict[str, dict[str, ModifierTarget]] = {}
        for quality, category, spell, active in rows:
            target = ModifierTargetFactory(
                name=spell(TARGET_NAMES[quality]),
                category=ModifierCategoryFactory(name=category),
                is_active=active,
            )
            if active:
                found.setdefault(quality, {})[category] = target

        offered = quality_targets()

        self.assertEqual([q.label for q in offered], [q for q in PAGE_ORDER if q in found])
        for quality, by_category in found.items():
            preferred = by_category.get("roll_modifier") or by_category["aaa"]
            self.assertEqual(offered[QUALITIES[quality]], preferred)
        sheet, eyes = CharacterSheetFactory(), FormTraitFactory()
        for quality in set(PAGE_ORDER) - set(found):
            with self.assertRaises(StrikingQualityUnavailableError):
                add_striking_feature(sheet, quality=QUALITIES[quality], trait=eyes)

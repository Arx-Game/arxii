"""Properties of the one-time look roll (#5403).

The rules, from the spec and its calls:

- "Look should be a one-time roll if there's anything to reveal": a viewer gets one roll
  against a face, and repeating the look does not roll again.
- A failed roll gives no extra details and tells nobody anything.
- The best result shows everything; staff set the chance for each other outcome.
- A glance never rolls and shows what an earlier look found (call 89).
- When a look sees through, a target who notices learns the persona the viewer wears, never
  the character behind it (call 86).
- Putting on a kit disguise gives each viewer one new roll; editing a worn one gives none
  (call 75).
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.forms.factories import CharacterFormStateFactory
from world.forms.models import (
    CharacterForm,
    DetailsBox,
    DisguiseKind,
    FormType,
    LookOutcomeAward,
    LookResult,
)
from world.forms.services.appearance import revealable_detail_keys
from world.forms.services.looks import NOTICED_LINE, glance_reveal, look_reveal
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.services.usage import use_item
from world.scenes.models import Interaction
from world.scenes.services import create_mask
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder

LEVELS = (-2, -1, 0, 1, 2)

levels = st.sampled_from(LEVELS)
chances = st.integers(min_value=0, max_value=100)


class OneRollPerFace(HypothesisTestCase):
    def _build(self, chance: int):
        flush_test_caches()
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        outcomes = {
            level: CheckOutcomeFactory(name=f"<look {level}>", success_level=level)
            for level in LEVELS
        }
        # Every outcome has a row, failures too: a failure shows nothing all the same.
        for outcome in outcomes.values():
            LookOutcomeAward.objects.create(outcome_tier=outcome, detail_chance_percent=chance)
        viewer = CharacterSheetFactory()
        target = CharacterSheetFactory(matured_years=47, withered_years=0)
        create_mask(viewer, name="Heron Mask")
        create_mask(target, name="Stag Mask")
        return viewer, target, outcomes

    @settings(max_examples=25, deadline=None)
    @given(first=levels, later=st.lists(levels, min_size=1, max_size=3), chance=chances)
    def test_a_repeated_look_tells_what_the_first_told(self, first, later, chance) -> None:
        viewer, target, outcomes = self._build(chance)
        revealable = revealable_detail_keys(target)
        self.assertTrue(revealable)

        reveals = []
        for level in (first, *later):
            with force_every_check_outcome(outcomes[level]):
                reveals.append(look_reveal(viewer, target))

        found = reveals[0]
        for reveal in reveals[1:]:
            self.assertEqual(reveal, found)
        self.assertEqual(glance_reveal(viewer, target), found)
        self.assertEqual(LookResult.objects.count(), 1)
        self.assertFalse(found.everything)
        self.assertLessEqual(found.keys, revealable)
        if first <= 0 or chance == 0:
            self.assertEqual(found.keys, frozenset())
        elif chance == 100:
            self.assertEqual(found.keys, revealable)

        noticed = [
            row.content
            for row in Interaction.objects.all()
            if row.content.endswith(NOTICED_LINE.format(name=""))
        ]
        # The target reads at most one line, only for a look that saw through.
        if not found.keys:
            self.assertEqual(noticed, [])
        else:
            self.assertEqual(noticed, [NOTICED_LINE.format(name="Heron Mask")])

    @settings(max_examples=25, deadline=None)
    @given(level=st.sampled_from((1, 2)), chance=chances, more=chances)
    def test_a_higher_chance_only_adds_details(self, level, chance, more) -> None:
        low, high = sorted((chance, more))
        viewer, target, outcomes = self._build(low)
        with force_every_check_outcome(outcomes[level]):
            before = look_reveal(viewer, target)

        award = LookOutcomeAward.objects.get(outcome_tier=outcomes[level])
        award.detail_chance_percent = high
        award.save()

        self.assertLessEqual(before.keys, glance_reveal(viewer, target).keys)

    @settings(max_examples=3, deadline=None)
    @given(level=levels)
    def test_a_kit_put_on_gives_one_new_roll(self, level) -> None:
        viewer, target, outcomes = self._build(100)
        CharacterFormStateFactory(character=target)
        template = ItemTemplateFactory(is_consumable=False)
        template.disguise_kit_effects.create(disguise_kind=DisguiseKind.MUNDANE)
        kit = ItemInstanceFactory(template=template, holder_character_sheet=target)

        def rolls_on_a_look() -> int:
            with force_every_check_outcome(outcomes[level]) as capture:
                look_reveal(viewer, target)
            return len(capture.calls)

        use_item(item_instance=kit, user=target.character)
        self.assertTrue(rolls_on_a_look())
        self.assertEqual(rolls_on_a_look(), 0)

        # Editing the worn disguise gives nobody a new roll.
        form = CharacterForm.objects.get(character=target, form_type=FormType.DISGUISE)
        DetailsBox.objects.create(disguise_form=form, shown_age=23)
        self.assertEqual(rolls_on_a_look(), 0)

        use_item(item_instance=kit, user=target.character)
        self.assertTrue(rolls_on_a_look())

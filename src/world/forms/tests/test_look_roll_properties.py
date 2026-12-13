"""Properties of the one-time look roll (#5403, #5423).

The rules, from the spec and its calls:

- "Look should be a one-time roll if there's anything to reveal": a viewer gets one roll
  against a face, and repeating the look does not roll again.
- A failed roll gives no extra details and tells nobody anything.
- The best result shows everything; staff set the chance for each other outcome, a Partial
  Success included.
- A glance never rolls and shows what an earlier look found (call 89).
- When a look sees through, a target who notices, which takes a success, learns the persona
  the viewer wears, never the character behind it (call 86).
- Putting on a kit disguise gives each viewer one new roll; editing a worn one, or using the
  kit already worn, gives none (call 75).
- Look and notice rolls record no Legend and spend no once-only bonus (call 87).
"""

from __future__ import annotations

from django.test import TestCase, tag
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.testing import flush_test_caches
from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.services import perform_check_with_modifiers
from world.checks.test_helpers import force_every_check_outcome
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.forms.factories import CharacterFormStateFactory
from world.forms.models import (
    DisguiseKind,
    LookOutcomeAward,
    LookResult,
)
from world.forms.services.appearance import FaceRead
from world.forms.services.details_editor import edit_details
from world.forms.services.looks import NOTICED_LINE, glance_reveal
from world.forms.services.study import read_look
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.services.usage import use_item
from world.roster.factories import RosterTenureFactory
from world.scenes.block_services import create_block
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.scenes.models import Interaction
from world.scenes.mute_services import set_mute
from world.scenes.services import create_mask
from world.societies.constants import RenownRisk
from world.societies.models import LegendContribution
from world.stories.factories import BeatFactory
from world.stories.models import StakeContractActivation
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder

LEVELS = (-2, -1, 0, 1, 2)
#: All the details of the target ``_build`` makes, worked by hand. The mask claims
#: nothing, and the character has an age (47) but no species, gender, height, body
#: part, marking or Mage Scar. So the age is the only thing there is to see through to.
ALL_DETAILS = frozenset({"age"})

levels = st.sampled_from(LEVELS)


def look_reveal(viewer, target):
    """What a look the player chose shows of ``target``: the look's one roll (#5423)."""
    return read_look(viewer, FaceRead(target)).reveal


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
        self.assertLessEqual(found.keys, ALL_DETAILS)
        if first < 0 or chance == 0:
            self.assertEqual(found.keys, frozenset())
        elif chance == 100:
            self.assertEqual(found.keys, ALL_DETAILS)

        noticed = [
            row.content
            for row in Interaction.objects.all()
            if row.content.endswith(NOTICED_LINE.format(name=""))
        ]
        # The target reads at most one line, only for a look that saw through, and only when
        # the notice roll (forced to the same outcome here) succeeds.
        if found.keys and first > 0:
            self.assertEqual(noticed, [NOTICED_LINE.format(name="Heron Mask")])
        else:
            self.assertEqual(noticed, [])

    @settings(max_examples=25, deadline=None)
    @given(level=st.sampled_from((0, 1, 2)), chance=chances, more=chances)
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

        # The kit is worn as the mask worn when it goes on.
        create_mask(target, name="<Mask>")
        use_item(item_instance=kit, user=target.character)
        self.assertTrue(rolls_on_a_look())
        self.assertEqual(rolls_on_a_look(), 0)

        # Using the kit already worn puts nothing new on.
        use_item(item_instance=kit, user=target.character)
        self.assertEqual(rolls_on_a_look(), 0)

        # Editing the worn disguise gives nobody a new roll.
        edit_details(target, persona_id=None, claims={"age": 23})
        self.assertEqual(rolls_on_a_look(), 0)

        other = ItemInstanceFactory(template=template, holder_character_sheet=target)
        use_item(item_instance=other, user=target.character)
        self.assertTrue(rolls_on_a_look())

    @settings(max_examples=len(LEVELS), deadline=None)
    @given(level=levels)
    def test_the_rolls_record_no_legend_and_spend_no_bonus(self, level) -> None:
        viewer, target, outcomes = self._build(100)
        profile = RoomProfileFactory()
        room = profile.objectdb
        for sheet in (viewer, target):
            sheet.character.location = room
        beat = BeatFactory()
        SceneFactory(location=profile, running_beat=beat)
        invalidate_active_scene_cache(room)
        StakeContractActivation.objects.create(
            beat=beat,
            party_average_level=1,
            declared_risk=RenownRisk.EXTREME,
            effective_risk=RenownRisk.EXTREME,
            is_ready=True,
        )
        perception = CheckType.objects.get(name=PERCEPTION_CHECK_TYPE_NAME)
        template = ConditionTemplateFactory(default_duration_type=DurationType.UNTIL_USED)
        ConditionCheckModifierFactory(condition=template, check_type=perception, modifier_value=10)
        bonuses = [
            ConditionInstanceFactory(
                target=sheet.character, condition=template, rounds_remaining=None
            )
            for sheet in (viewer, target)
        ]
        held = ConditionInstance.objects.filter(pk__in=[bonus.pk for bonus in bonuses])

        with force_every_check_outcome(outcomes[level]) as capture:
            look_reveal(viewer, target)

        # The viewer's look, and the target's notice roll when the look saw through.
        self.assertEqual(len(capture.calls), 2 if level >= 0 else 1)
        self.assertEqual(LegendContribution.objects.count(), 0)
        self.assertEqual(held.count(), 2)

        # The same bonus and contract do count on an ordinary roll.
        with force_every_check_outcome(outcomes[level]):
            perform_check_with_modifiers(viewer.character, perception)
        self.assertEqual(LegendContribution.objects.count(), 1)
        self.assertEqual(held.count(), 1)


@tag("regression")
class NoticeNamesNoHiddenLookerTests(TestCase):
    """Regression for #5403.

    The "looking at you very closely" line named a looker the target had blocked or
    IC-muted.
    """

    def setUp(self) -> None:
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        self.success = CheckOutcomeFactory(name="<look success>", success_level=1)
        LookOutcomeAward.objects.create(outcome_tier=self.success, detail_chance_percent=100)
        self.viewer, self.viewer_tenure = self._played()
        self.target, self.target_tenure = self._played()
        self.viewer_mask = create_mask(self.viewer, name="Heron Mask")
        self.target_mask = create_mask(self.target, name="Stag Mask")

    def _played(self):
        sheet = CharacterSheetFactory(matured_years=47, withered_years=0)
        tenure = RosterTenureFactory(roster_entry__character_sheet__character=sheet.character)
        return sheet, tenure

    def _notices_after_a_look(self) -> list[str]:
        with force_every_check_outcome(self.success):
            self.assertTrue(look_reveal(self.viewer, self.target).keys)
        return [
            row.content
            for row in Interaction.objects.all()
            if row.content.endswith(NOTICED_LINE.format(name=""))
        ]

    def test_a_target_who_hid_nobody_is_told(self) -> None:
        self.assertEqual(self._notices_after_a_look(), [NOTICED_LINE.format(name="Heron Mask")])

    def test_a_target_who_blocked_the_looker_is_not_told(self) -> None:
        create_block(
            blocker_account=self.target_tenure.player_data.account,
            blocker_persona=self.target_mask,
            blocked_persona=self.viewer_mask,
            reason="<why>",
        )
        self.assertEqual(self._notices_after_a_look(), [])

    def test_a_target_who_ic_muted_the_looker_is_not_told(self) -> None:
        set_mute(
            owner=self.target_tenure.player_data,
            muted_persona=self.viewer_mask,
            ic=True,
            ooc=False,
        )
        self.assertEqual(self._notices_after_a_look(), [])

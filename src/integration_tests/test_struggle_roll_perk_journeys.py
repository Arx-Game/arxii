"""Journeys for a vow perk reaching the struggle rolls (#5353, #5354).

The issue: "Send every roll through perform_check_with_modifiers with a situation context, so
covenant perks reach it." The struggle rolls are Break Free, a friend's Rally, the resist as a
condition is laid on her, a pact's resist and feeding restraint.

Ysmay holds an engaged vow whose role carries one check-bonus perk with no situation, so it
answers every roll its check type allows. Its check type is the hold's break-free check (or the
resist check), so a roll on any other check never hears it. When it answers she is told its
line, which is how a player learns her vow reached the roll.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.constants import BreakFreeMode
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CovenantFactory,
    CovenantRoleFactory,
    VowSituationalPerkFactory,
    engage_vow_with_thread,
)
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.traits.models import CheckOutcome

VOW_ANSWERS = "vow steadies the struggle!"


class AVowPerkReachesTheStruggleRolls(JourneyCase):
    """Ysmay's vow answers her Break Free, Hobb's answers his Rally, and hers her resist."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.struggle_check = CheckTypeFactory(name="Hold fast")
        self.watch(self.ysmay, self.hobb)

    def vow_on(self, character, check_type) -> None:
        """An engaged vow whose perk answers ``check_type`` rolls by ``character``."""
        role = CovenantRoleFactory(covenant_type=CovenantType.DURANCE)
        engage_vow_with_thread(
            character.sheet_data,
            role,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE),
            thread_level=30,
        )
        VowSituationalPerkFactory(
            covenant_role=role,
            beneficiary=PerkBeneficiary.SELF,
            effect_kind=PerkEffectKind.CHECK_BONUS,
            magnitude_tenths=10,
            check_type=check_type,
            announce_template="{holder}'s vow steadies the struggle!",
        )

    def hold_on_ysmay(self):
        template = ConditionTemplateFactory(
            category=ConditionCategoryFactory(name="Charm", alters_behavior=True),
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=self.struggle_check,
            break_free_difficulty_tenths=20,
        )
        return ConditionInstanceFactory(target=self.ysmay, condition=template, is_aware=True)

    def type_at_success(self, character, line: str) -> None:
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            self.telnet(character, line)

    def test_her_vow_answers_her_break_free(self) -> None:
        self.hold_on_ysmay()
        self.vow_on(self.ysmay, self.struggle_check)

        self.type_at_success(self.ysmay, "breakfree")

        self.assertTold(self.ysmay, VOW_ANSWERS)

    def test_a_vow_on_another_check_stays_silent(self) -> None:
        self.hold_on_ysmay()
        self.vow_on(self.ysmay, CheckTypeFactory(name="Never rolled here"))

        self.type_at_success(self.ysmay, "breakfree")

        self.assertNotTold(self.ysmay, VOW_ANSWERS)

    def test_his_vow_answers_his_rally(self) -> None:
        """The Rally roll is Hobb's, so his vow answers it, not hers."""
        self.hold_on_ysmay()
        self.vow_on(self.hobb, self.struggle_check)

        self.type_at_success(self.hobb, "rally Ysmay")

        self.assertTold(self.hobb, VOW_ANSWERS)

    def test_her_vow_answers_the_resist_as_a_condition_is_laid(self) -> None:
        template = ConditionTemplateFactory(
            category=ConditionCategoryFactory(name="Dread"),
            resist_check_type=self.struggle_check,
            resist_difficulty_level=1,
        )
        self.vow_on(self.ysmay, self.struggle_check)

        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            apply_condition(self.ysmay, template)

        self.assertTold(self.ysmay, VOW_ANSWERS)

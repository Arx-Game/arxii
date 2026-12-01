"""The Abyss wants to be used: a Compulsion that burns part of her reach into a cast (#5347).

Ysmay carries 200 Ruin corruption, the second stage, where corruption lays a Compulsion on her.
The maintainer's rules, from the issue:

    19. "if they have the second stage of the "room is fucking with you" condition, then
    failures burn the abyss into the cast even if they didn't intend it"

    18. She feels the nudge "Only when a condition is on them that they can shake off ...
    Without the condition, no nudge."

    20. "A compulsion means your character is being driven to do a thing."

Hand-worked numbers (the technique channels 20 intensity, so a burn's ceiling is half of it, 10;
the Compulsion's Failure band forces 60 percent of that reach):

* A failed resist forces floor(10 x 60 / 100) = 6 points of Ruin into the cast. The strain roll
  reaches all of them (Critical Success reaches 100 percent), so she is told it burned 6.
* A Success band forces nothing, and Break Free ends the condition for the rest of the scene.
* A character who carries both Berserk (it wants an attack) and a Compulsion that wants a
  resonance worked in, the stronger of the two, is charged by the round lock only for Berserk:
  her Mend rolls at Berserk's base difficulty of 36, as it does with no other Compulsion on her.
"""

from __future__ import annotations

from integration_tests.test_losing_control_journeys import _CompelledMira
from integration_tests.test_resonance_strain_journeys import _BurningResonance
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.constants import BreakFreeMode, CompulsionResult, CompulsionWant
from world.conditions.factories import (
    CompulsionFactory,
    CompulsionResistBandFactory,
    ConditionInstanceFactory,
    ConditionStruggleBandFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition, get_condition_instance, remove_condition
from world.covenants.perks.constants import Situation
from world.magic.factories import (
    CharacterResonanceFactory,
    KindlingSituationFactory,
    ResonanceFactory,
    author_compulsion_condition,
    with_corruption_at_stage,
)
from world.magic.tests.test_kindling import _tiers
from world.mechanics.factories import PropertyFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.traits.factories import StatTraitFactory
from world.traits.models import CheckOutcome

FAILED_TO_RESIST = "You fail to resist. Ruin floods into your cast."


class _ACompelledCaster(_BurningResonance):
    """Ruin cares about dread. Staff authored a Compulsion that wants Ruin worked into her
    magic, with a Failure band that forces 60 percent of her reach, and made it shakeable."""

    def setUp(self) -> None:
        super().setUp()
        _tiers()
        invalidate_active_scene_cache(self.lantern)
        self.resist_check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=self.resist_check, trait=StatTraitFactory(), weight=1)
        self.compulsion_condition = author_compulsion_condition(self.resist_check, penalty=-3)
        self.compulsion_condition.break_free_mode = BreakFreeMode.SELF_INITIATED
        self.compulsion_condition.break_free_check_type = self.resist_check
        self.compulsion_condition.save(update_fields=["break_free_mode", "break_free_check_type"])
        self.compulsion = CompulsionFactory(
            condition=self.compulsion_condition,
            wants=CompulsionWant.WORK_RESONANCE,
            check_type=self.resist_check,
            base_difficulty_level=1,
            difficulty_per_severity_tenths=0,
        )
        CompulsionResistBandFactory(
            compulsion=self.compulsion,
            outcome=CheckOutcome.objects.get(name="Failure"),
            result=CompulsionResult.COMPULSION_ACTS,
        )
        ConditionStruggleBandFactory(
            condition=self.compulsion_condition,
            outcome=CheckOutcome.objects.get(name="Failure"),
            forced_burn_percent=60,
        )
        feeling = PropertyFactory()
        self.ruin = ResonanceFactory(name="Ruin", affinity=self.abyssal)
        self.ruin.feeling = feeling
        self.ruin.save()
        KindlingSituationFactory(resonance=self.ruin, situation=Situation.OWN_FEELING, strength=1)
        self.dread = ConditionTemplateFactory(name="Dread")
        self.dread.properties.add(feeling)

    def compelled_caster(self, name: str):
        """A Primal caster at corruption's Compulsion stage, with Dread in the room.

        Returns ``(character, thread)``.
        """
        character = self.caster(name, aura="primal")
        sheet = character.sheet_data
        CharacterResonanceFactory(
            character_sheet=sheet, resonance=self.ruin, balance=10, lifetime_earned=10
        )
        with_corruption_at_stage(sheet, self.ruin, stage=2)
        ConditionInstanceFactory(target=character, condition=self.dread)
        character.conditions.invalidate()
        thread = self.thread_for(character, ResonanceFactory(affinity=self.primal))
        return character, thread

    def compulsion_on(self, character):
        return get_condition_instance(character, self.compulsion_condition)

    def cast_with_pull(self, character, thread, *outcomes: str) -> str:
        """Cast with a pull and no burn of her own, the strain check and any roll before it
        forced to ``outcomes`` in order. Returns what she was told by then."""
        forced = [CheckOutcome.objects.get(name=name) for name in outcomes]
        with force_check_outcome(*forced), self.captureOnCommitCallbacks(execute=True):
            self.telnet(character, f"cast {self.technique.name} pull={thread.name}")
        return self.said(character)


class ACompulsionBurnsHerReach(_ACompelledCaster):
    """Verification 6: at the second stage a failed band burns its share of her reach."""

    def test_a_failed_band_burns_its_share_on_the_first_cast_after_it_lands(self) -> None:
        ysmay, thread = self.compelled_caster("Ysmay")
        self.assertIsNone(self.compulsion_on(ysmay))

        # Corruption lays the Compulsion on her next pose, with Dread here.
        self.telnet(ysmay, "pose steadies herself.")
        self.assertIsNotNone(self.compulsion_on(ysmay))

        # The cast's first roll is the Compulsion's resist (a Failure), then the strain check.
        told = self.cast_with_pull(ysmay, thread, "Failure", "Critical Success")

        self.assertIn(FAILED_TO_RESIST, told)
        # Ruin was burned into the cast: 6 points gone, and it earned corruption like any burn.
        self.assertEqual(self.balance(ysmay, self.ruin), 10 - 6)
        self.assertGreater(self.corruption(ysmay, self.ruin), 200)

    def test_a_resist_the_band_does_not_punish_burns_nothing(self) -> None:
        ysmay, thread = self.compelled_caster("Ysmay")
        self.telnet(ysmay, "pose steadies herself.")

        told = self.cast_with_pull(ysmay, thread, "Critical Success", "Critical Success")

        self.assertNotIn(FAILED_TO_RESIST, told)
        self.assertEqual(self.balance(ysmay, self.ruin), 10)

    def test_without_a_pulled_thread_nothing_is_forced(self) -> None:
        """A compelled burn rides a pulled thread, like every burn (call 49)."""
        ysmay, _thread = self.compelled_caster("Ysmay")
        self.telnet(ysmay, "pose steadies herself.")

        with (
            force_check_outcome(CheckOutcome.objects.get(name="Failure")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.telnet(ysmay, f"cast {self.technique.name}")

        self.assertNotTold(ysmay, FAILED_TO_RESIST)
        self.assertEqual(self.balance(ysmay, self.ruin), 10)


class BreakFreeKeepsItOffForTheScene(_ACompelledCaster):
    """Rule 18: she can shake the condition off, and once she has it stays off for the scene."""

    def test_after_break_free_the_condition_is_not_laid_again_and_nothing_is_forced(self) -> None:
        ysmay, thread = self.compelled_caster("Ysmay")
        self.telnet(ysmay, "pose steadies herself.")
        self.assertIsNotNone(self.compulsion_on(ysmay))

        with force_check_outcome(CheckOutcome.objects.get(name="Critical Success")):
            told = self.telnet(ysmay, f"breakfree {self.compulsion_condition.name}")

        self.assertIn("You shatter the effect gripping your mind!", told)
        self.assertIsNone(self.compulsion_on(ysmay))

        # Poses and casts later in the same scene do not lay it again.
        self.telnet(ysmay, "pose breathes out.")
        self.assertIsNone(self.compulsion_on(ysmay))
        told = self.cast_with_pull(ysmay, thread, "Failure", "Critical Success")
        self.assertNotIn(FAILED_TO_RESIST, told)
        self.assertEqual(self.balance(ysmay, self.ruin), 10)


class ACompulsionThatWantsAResonanceDoesNotLockHerRound(_CompelledMira):
    """Review Focus 1: Berserk wants an attack and a stronger Compulsion wants a resonance
    worked in. The round lock charges a heal against Berserk only."""

    def test_a_heal_is_charged_against_berserk_not_the_stronger_resonance_compulsion(self) -> None:
        fever = ConditionTemplateFactory(name="Hungry for Ruin", category=self.berserk.category)
        CompulsionFactory(
            condition=fever,
            wants=CompulsionWant.WORK_RESONANCE,
            check_type=self.berserk.compulsion.check_type,
            base_difficulty_level=1,
            difficulty_per_severity_tenths=0,
        )
        apply_condition(self.mira, fever, severity=5, duration_rounds=3)
        self.assertGreater(
            get_condition_instance(self.mira, fever).severity,
            get_condition_instance(self.mira, self.berserk).severity,
        )
        told = self.telnet(self.mira, "cast Mend")
        self.assertNotIn("Could not", told)

        with force_check_outcome(self.success):
            self.resolve()

        self.assertRoomRow("Mira tries to use Mend against Berserk. [Resist compulsion")
        self.assertRoomRow("] Mira: Success.")
        self.assertNoRoomRow("against Hungry for Ruin")
        self.assertEqual(self.declared().focused_action, self.mend)


class ACompulsionThatWantsAResonanceIsReadInTheFight(_CompelledMira):
    """The declare panel's read of the Compulsion names the resonance it presses and the resist
    outcomes that burn part of her reach, through the participant payload the web client reads."""

    def test_the_card_names_the_resonance_and_the_bands_that_force_a_burn(self) -> None:
        from rest_framework.test import APIRequestFactory

        from world.combat.serializers import ParticipantSerializer

        ruin = ResonanceFactory(name="Ruin")
        fever = ConditionTemplateFactory(name="Hungry for Ruin", category=self.berserk.category)
        compulsion = CompulsionFactory(
            condition=fever,
            wants=CompulsionWant.WORK_RESONANCE,
            resonance=ruin,
            check_type=self.berserk.compulsion.check_type,
            base_difficulty_level=1,
            difficulty_per_severity_tenths=0,
        )
        CompulsionResistBandFactory(
            compulsion=compulsion,
            outcome=self.failure,
            result=CompulsionResult.COMPULSION_ACTS,
        )
        ConditionStruggleBandFactory(condition=fever, outcome=self.failure, forced_burn_percent=60)
        # Berserk wants an attack and would be the card shown, so it is lifted first.
        remove_condition(self.mira, self.berserk)
        apply_condition(self.mira, fever, severity=2, duration_rounds=3)
        request = APIRequestFactory().get("/")
        request.user = self.account_of(self.mira)

        card = ParticipantSerializer(self.seat, context={"request": request}).get_compulsion(
            self.seat
        )

        self.assertEqual(card["condition_name"], "Hungry for Ruin")
        self.assertEqual(card["wants"], CompulsionWant.WORK_RESONANCE)
        self.assertEqual(card["resonance_name"], "Ruin")
        self.assertEqual(
            card["forced_burn_bands"],
            [{"outcome_name": self.failure.name, "forced_burn_percent": 60}],
        )

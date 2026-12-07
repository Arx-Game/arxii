"""Every point of fight damage lands in a wound a heal can partly mend (#5436).

One scenario, built once: Garrick, a guard with 80 health, stands in a fight that has just
reached round 1 (a bandit's arrow and a thrown knife, an ogre's club, a cut). Each test moves
the fight to a round, lands the hits the walkthrough names and reads the wounds back. A hit is
landed the way every damage source lands it, through ``process_damage_consequences`` after the
health is taken; the heal side (the wound picker and the cast) is covered by the later journeys
of this issue, so here the healable amount is read from ``healable_left`` and tried with
``mend_wound``.

The expected numbers come from the approved spec, not from the code: 12 + 9 in round 1 is one
minor wound of 21; a minor wound is healable up to 75 percent of its size from the round after
it landed (15 of 21), 70 percent two rounds later (14) and 60 percent four rounds later (12),
because the share starts falling at the end of the round after the wound landed.
"""

from __future__ import annotations

from django.test import override_settings
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.combat.models import CombatEncounter
from world.scenes.constants import RoundStatus
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import WoundKind
from world.vitals.models import CharacterVitals, Wound
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import mend_wound, process_damage_consequences
from world.vitals.wounds import choose_mend_wound, healable_left, is_open, record_minor_damage

MAX_HEALTH = 80


@override_settings(SEED_SAMPLE_CONTENT=True)
class FightWoundsScenario(SeededLevelLadderMixin, JourneyCase):
    """Garrick in a fight at round 1; each test varies the round and the hits."""

    encounter_pk: int
    garrick_pk: int
    failure_pk: int
    success_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_survivability_content()
        room = cls.make_room("The Gatehouse")
        garrick = cls.make_player("Garrick", room=room)
        CharacterVitals.objects.create(
            character_sheet=garrick.sheet_data,
            health=MAX_HEALTH,
            max_health=MAX_HEALTH,
            base_max_health=MAX_HEALTH,
        )
        encounter = CombatEncounterFactory(room=room, status=RoundStatus.RESOLVING, round_number=1)
        CombatParticipantFactory(encounter=encounter, character_sheet=garrick.sheet_data)
        cls.encounter_pk = encounter.pk
        cls.garrick_pk = garrick.sheet_data.pk
        cls.failure_pk = CheckOutcomeFactory(name="Failure", success_level=-1).pk
        cls.success_pk = CheckOutcomeFactory(name="Success", success_level=1).pk
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    # -- reading the scenario back ---------------------------------------------------

    def garrick(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.garrick_pk)

    def encounter(self) -> CombatEncounter:
        return CombatEncounter.objects.get(pk=self.encounter_pk)

    def in_round(self, number: int, *, status: str = RoundStatus.RESOLVING) -> None:
        fight = self.encounter()
        fight.round_number = number
        fight.status = status
        fight.save(update_fields=["round_number", "status"])

    def hit(self, amount: int, *, outcome_pk: int | None = None) -> None:
        """Garrick takes ``amount``: health first, then the consequences, as every source does."""
        vitals = CharacterVitals.objects.get(character_sheet=self.garrick())
        vitals.health = MAX_HEALTH - amount
        vitals.save(update_fields=["health"])
        if outcome_pk is None:
            process_damage_consequences(self.garrick(), amount, None)
            return
        from world.traits.models import CheckOutcome

        with force_check_outcome(CheckOutcome.objects.get(pk=outcome_pk)):
            process_damage_consequences(self.garrick(), amount, None)

    def wounds(self, kind: str) -> list[Wound]:
        return list(Wound.objects.filter(character_sheet=self.garrick(), kind=kind))

    def minor_wound(self) -> Wound:
        [wound] = self.wounds(WoundKind.MINOR)
        return wound

    def mended_with_a_huge_heal(self, wound: Wound) -> int:
        vitals = CharacterVitals.objects.get(character_sheet=self.garrick())
        vitals.health = 1
        vitals.save(update_fields=["health"])
        return mend_wound(CharacterSheetFactory(), self.garrick(), wound, amount=500)

    # -- journeys -------------------------------------------------------------------

    def test_two_small_hits_make_one_minor_wound_and_a_big_one_a_major_wound(self) -> None:
        self.hit(12)
        self.hit(9)
        minor = self.minor_wound()
        self.assertEqual((minor.damage_taken, minor.created_round), (21, 1))
        self.assertIsNone(minor.condition_instance)

        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        [major] = self.wounds(WoundKind.MAJOR)
        self.assertEqual((major.damage_taken, major.created_round), (45, 2))
        self.assertIsNotNone(major.condition_instance)
        self.assertEqual(self.minor_wound().damage_taken, 21)

    def test_a_second_big_hit_is_its_own_wound(self) -> None:
        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        self.hit(41, outcome_pk=self.failure_pk)

        sizes = sorted(wound.damage_taken for wound in self.wounds(WoundKind.MAJOR))
        self.assertEqual(sizes, [41, 45])

    def test_a_minor_wound_heals_up_to_its_share_and_the_share_falls_each_round(self) -> None:
        self.hit(12)
        self.hit(9)

        self.in_round(2)
        self.assertEqual(healable_left(self.minor_wound()), 15)
        self.in_round(3)
        self.assertEqual(healable_left(self.minor_wound()), 14)
        self.in_round(5)
        self.assertEqual(healable_left(self.minor_wound()), 12)
        self.assertEqual(self.mended_with_a_huge_heal(self.minor_wound()), 12)

    def test_a_minor_wound_cannot_be_healed_in_the_round_it_fills(self) -> None:
        self.in_round(3)
        self.hit(8)
        filling = self.minor_wound()

        self.assertFalse(is_open(filling))
        self.assertIsNone(choose_mend_wound(self.garrick(), filling))

        self.in_round(4)
        self.assertTrue(is_open(self.minor_wound()))

    def test_a_big_hit_that_passes_its_wound_check_is_still_a_major_wound(self) -> None:
        self.in_round(2)
        self.hit(45, outcome_pk=self.success_pk)

        [major] = self.wounds(WoundKind.MAJOR)
        self.assertEqual(major.damage_taken, 45)
        self.assertIsNone(major.condition_instance)
        self.assertEqual(major.created_round, 2)

    def test_damage_before_round_one_lands_in_round_one(self) -> None:
        self.in_round(0)
        self.hit(7)

        self.assertEqual(self.minor_wound().created_round, 1)

    def test_a_heal_mends_the_wound_with_the_most_left_unless_one_is_named(self) -> None:
        self.hit(12)
        self.hit(9)
        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        self.in_round(3)
        [major] = self.wounds(WoundKind.MAJOR)
        minor = self.minor_wound()

        self.assertEqual(choose_mend_wound(self.garrick(), None), major)
        self.assertEqual(choose_mend_wound(self.garrick(), minor), minor)

    def test_a_named_wound_that_belongs_to_someone_else_falls_back_to_the_best(self) -> None:
        self.hit(12)
        self.hit(9)
        self.in_round(2)
        other = Wound.objects.create(
            character_sheet=CharacterSheetFactory(),
            kind=WoundKind.MAJOR,
            damage_taken=99,
        )

        self.assertEqual(choose_mend_wound(self.garrick(), other), self.minor_wound())

    def test_after_the_fight_ends_the_share_stays_at_the_last_rounds(self) -> None:
        self.hit(12)
        self.hit(9)

        self.in_round(4, status=RoundStatus.COMPLETED)

        # Four rounds in: 0.75 - 2 x 0.05 = 0.65 of 21. Ending the fight never restores 75%.
        self.assertEqual(healable_left(self.minor_wound()), 13)
        self.assertEqual(self.mended_with_a_huge_heal(self.minor_wound()), 13)

    def test_damage_outside_a_fight_or_to_a_body_with_no_sheet_makes_no_minor_wound(self) -> None:
        self.in_round(2, status=RoundStatus.COMPLETED)
        loner = CharacterSheetFactory()

        self.assertIsNone(record_minor_damage(loner, 10))
        self.assertIsNone(record_minor_damage(None, 10))
        self.assertIsNone(record_minor_damage(self.garrick(), 10))
        self.assertEqual(Wound.objects.count(), 0)

"""Anima blocks the lethal part of a blow (#5664).

One scenario, built once: Ysmay, level 1 with 100 health and 100 anima, stands in a fight that
has reached round 1 against an ogre whose club lands the same blow every time. Each test sets
how much health and anima she has, so that the blow takes her the amount past 0 that the test
needs, forces the result of the roll, and lets the round resolve.

The expected numbers come from the approved spec (call 23 and the walkthrough): of 10 lethal
damage a critical success blocks all for 2 anima, a success all for 5, a partial success all
for 10, a failure half for 5, and a botch nothing for nothing.
"""

from __future__ import annotations

from django.db import transaction
from django.test import override_settings, tag
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionBackend
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.harness import JourneyCase
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import (
    CheckCapture,
    SeededLevelLadderMixin,
    force_every_check_outcome,
)
from world.combat.duels import create_pvp_duel
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatParticipant,
    ThreatPoolEntry,
)
from world.combat.sent_flying_content import (
    SENT_FLYING_IMPACT_DAMAGE_TYPE_NAME,
    ensure_sent_flying_content,
)
from world.combat.services import apply_damage_to_opponent, resolve_round
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionResistanceModifierFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate, DamageType
from world.conditions.services import apply_condition
from world.conditions.types import RoundTickResult
from world.fatigue.constants import EffortLevel
from world.magic.effect_palette_content import REFLECT_CONDITION_NAME, ensure_reflect_content
from world.magic.factories import (
    AffinityInteractionFactory,
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    LethalDamageAnimaAwardFactory,
    ResonanceFactory,
    SoulfrayContentFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    ensure_soulfray_config,
)
from world.magic.models import AffinityInteraction, CharacterAnima
from world.magic.seeds_cast import get_magic_check_type
from world.magic.services.soulfray import soulfray_condition_id
from world.mechanics.effect_handlers import apply_resolved_damage
from world.scenes.constants import RoundStatus
from world.seeds.modifier_values import seed_level_seam_tables
from world.traits.factories import CheckOutcomeFactory, CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals, Wound
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import _apply_round_tick_damage, _ensure_death_check_type

MAX_HEALTH = 100
MAX_ANIMA = 100

#: Result name, success level, percent of lethal damage blocked, anima for 10 points blocked.
RESULTS = (
    ("Critical Success", 2, 100, 2),
    ("Success", 1, 100, 5),
    ("Partial Success", 0, 100, 10),
    ("Failure", -1, 50, 10),
    ("Critical Failure", -2, 0, 0),
)


@override_settings(SEED_SAMPLE_CONTENT=True)
class AnimaBlocksLethalDamage(SeededLevelLadderMixin, JourneyCase):
    ysmay_pk: int
    hobb_pk: int
    encounter_pk: int
    opponent_pk: int
    participant_pk: int
    entry_pk: int
    blow: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        seed_level_seam_tables()
        seed_survivability_content()
        for name, level, percent, per_ten in RESULTS:
            LethalDamageAnimaAwardFactory(
                outcome_tier=CheckOutcomeFactory(name=name, success_level=level),
                percent_blocked=percent,
                anima_per_ten_blocked=per_ten,
            )
        room = cls.make_room("The Gatehouse")
        ysmay = cls.make_player("Ysmay", room=room)
        CharacterVitals.objects.create(
            character_sheet=ysmay.sheet_data,
            health=MAX_HEALTH,
            max_health=MAX_HEALTH,
            base_max_health=MAX_HEALTH,
        )
        CharacterAnimaFactory(character=ysmay.sheet_data, current=MAX_ANIMA, maximum=MAX_ANIMA)
        encounter = CombatEncounterFactory(room=room, status=RoundStatus.DECLARING, round_number=1)
        participant = CombatParticipantFactory(
            encounter=encounter, character_sheet=ysmay.sheet_data
        )
        opponent = CombatOpponentFactory(
            encounter=encounter, name="Ogre", level=3, health=300, max_health=300
        )
        entry = ThreatPoolEntryFactory(pool=opponent.threat_pool, name="Club")
        cls.hobb_pk = cls.make_player("Hobb", room=room).pk
        cls.ysmay_pk = ysmay.sheet_data.pk
        cls.encounter_pk = encounter.pk
        cls.opponent_pk = opponent.pk
        cls.participant_pk = participant.pk
        cls.entry_pk = entry.pk
        flush_cache()
        cls.blow = cls._measure_the_blow()
        flush_cache()

    @classmethod
    def _measure_the_blow(cls) -> int:
        """The health one club blow takes from her, read once and rolled back. It is a flat
        blow: nothing is rolled for it, so every test's blow is this size."""
        with transaction.atomic():
            cls._strike()
            taken = MAX_HEALTH - CharacterVitals.objects.get(character_sheet_id=cls.ysmay_pk).health
            transaction.set_rollback(True)
        return taken

    @classmethod
    def _strike(cls) -> None:
        encounter = CombatEncounter.objects.get(pk=cls.encounter_pk)
        action = CombatOpponentAction.objects.create(
            opponent=CombatOpponent.objects.get(pk=cls.opponent_pk),
            round_number=encounter.round_number,
            threat_entry=ThreatPoolEntry.objects.get(pk=cls.entry_pk),
        )
        action.targets.add(CombatParticipant.objects.get(pk=cls.participant_pk))
        resolve_round(encounter)

    # -- the scenario's pieces --------------------------------------------------------

    def sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.ysmay_pk)

    def vitals(self) -> CharacterVitals:
        return CharacterVitals.objects.get(character_sheet=self.sheet())

    def anima(self) -> int:
        return CharacterAnima.objects.get(character=self.sheet()).current

    def set_anima(self, current: int) -> None:
        anima = CharacterAnima.objects.get(character=self.sheet())
        anima.current = current
        anima.save(update_fields=["current"])

    def lethal_by(self, past: int) -> None:
        """Leave her health so that the club takes her ``past`` points below 0."""
        self.assertGreater(self.blow, past, "the club is too small for this test")
        vitals = self.vitals()
        vitals.health = self.blow - past
        vitals.save(update_fields=["health"])

    def struck(self, result: str) -> CheckCapture:
        """The round resolves with every roll landing on ``result``."""
        self.watch(self.sheet().character)
        with force_every_check_outcome(CheckOutcome.objects.get(name=result)) as capture:
            self._strike()
        return capture

    def rolls_of(self, capture: CheckCapture, check_type) -> int:
        return sum(1 for call in capture.calls if call.check_type.pk == check_type.pk)

    def assertBlow(  # noqa: N802 - unittest style
        self,
        capture: CheckCapture,
        *,
        anima: int,
        health: int,
        line: str,
        death_check: bool,
    ) -> None:
        self.assertEqual(self.anima(), anima)
        self.assertEqual(self.vitals().health, health)
        self.assertTold(self.sheet().character, line)
        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 1)
        # A death check that fails starts bleeding out, which rolls the same check again.
        self.assertEqual(self.rolls_of(capture, _ensure_death_check_type()) > 0, death_check)
        # The whole blow counts for the injury, the blocked part included.
        self.assertEqual(
            sum(w.damage_taken for w in Wound.objects.filter(character_sheet=self.sheet())),
            self.blow,
        )

    # -- journeys ----------------------------------------------------------------------

    def test_a_critical_success_blocks_it_all_for_two_anima(self) -> None:
        self.lethal_by(10)
        capture = self.struck("Critical Success")
        self.assertBlow(
            capture,
            anima=98,
            health=0,
            line="Your anima blocks 10 damage. Cost: 2 anima.",
            death_check=False,
        )

    def test_a_success_blocks_it_all_for_five_anima(self) -> None:
        onlooker = CharacterSheet.objects.get(pk=self.hobb_pk).character
        self.watch(onlooker)
        self.lethal_by(10)
        capture = self.struck("Success")
        self.assertBlow(
            capture,
            anima=95,
            health=0,
            line="Your anima blocks 10 damage. Cost: 5 anima.",
            death_check=False,
        )
        self.assertNotTold(onlooker, "Your anima blocks")

    def test_a_partial_success_blocks_it_all_for_ten_anima(self) -> None:
        self.lethal_by(10)
        capture = self.struck("Partial Success")
        self.assertBlow(
            capture,
            anima=90,
            health=0,
            line="Your anima blocks 10 damage. Cost: 10 anima.",
            death_check=False,
        )

    def test_a_failure_blocks_half_and_the_rest_needs_a_death_check(self) -> None:
        self.lethal_by(10)
        capture = self.struck("Failure")
        self.assertBlow(
            capture,
            anima=95,
            health=-5,
            line="Your anima blocks 5 damage. Cost: 5 anima.",
            death_check=True,
        )

    def test_a_botch_blocks_nothing(self) -> None:
        self.lethal_by(10)
        capture = self.struck("Critical Failure")
        self.assertBlow(
            capture,
            anima=100,
            health=-10,
            line="Your anima blocks no damage.",
            death_check=True,
        )

    def test_two_anima_block_only_four_points(self) -> None:
        self.lethal_by(10)
        self.set_anima(2)
        capture = self.struck("Success")
        self.assertBlow(
            capture,
            anima=0,
            health=-6,
            line="Your anima blocks 4 damage. Cost: 2 anima.",
            death_check=True,
        )

    def test_with_no_anima_there_is_no_roll_and_a_death_check(self) -> None:
        self.lethal_by(10)
        self.set_anima(0)
        capture = self.struck("Success")
        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 0)
        self.assertNotTold(self.sheet().character, "Your anima blocks")
        self.assertEqual(self.vitals().health, -10)
        self.assertGreater(self.rolls_of(capture, _ensure_death_check_type()), 0)

    def test_an_unconscious_character_still_rolls_and_gets_no_soulfray(self) -> None:
        SoulfrayContentFactory()
        ensure_soulfray_config()
        self.assertIsNotNone(soulfray_condition_id())
        character = self.sheet().character
        # Less anima than the blow wants, so the roll takes all she has.
        self.set_anima(2)
        apply_condition(character, ConditionTemplate.get_by_name("Unconscious"))
        vitals = self.vitals()
        vitals.health = 0
        vitals.save(update_fields=["health"])

        capture = self.struck("Success")

        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 1)
        # A success spends 5 anima for every 10 points, so 2 anima block 4.
        self.assertEqual(self.anima(), 0)
        self.assertEqual(self.vitals().health, -(self.blow - 4))
        self.assertEqual(
            list(
                ConditionInstance.objects.filter(
                    target_id=character.pk, condition_id=soulfray_condition_id()
                ).values_list("severity", flat=True)
            ),
            [],
        )

    def test_a_poison_tick_of_two_kinds_is_one_roll_and_one_line(self) -> None:
        vitals = self.vitals()
        vitals.health = 0
        vitals.save(update_fields=["health"])
        character = self.sheet().character
        self.watch(character)

        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")) as capture:
            _apply_round_tick_damage(
                character, RoundTickResult(damage_dealt=[(None, 6), (None, 4)])
            )

        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 1)
        lines = [line for line in self.mailbox(character).lines if "Your anima" in line]
        self.assertEqual(len(lines), 1, lines)
        self.assertEqual(self.vitals().health, 0)

    def test_a_blow_to_exactly_zero_is_not_lethal(self) -> None:
        self.lethal_by(0)
        capture = self.struck("Failure")
        self.assertEqual(self.anima(), 100)
        self.assertEqual(self.vitals().health, 0)
        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 0)
        self.assertEqual(self.rolls_of(capture, _ensure_death_check_type()), 0)

    def club_sends_her_flying(self) -> None:
        """The club throws her, and the fall at the end of the round hurts her again."""
        ensure_sent_flying_content()
        entry = ThreatPoolEntry.objects.get(pk=self.entry_pk)
        entry.sends_flying = True
        entry.save(update_fields=["sends_flying"])

    def test_the_landing_of_a_blow_that_threw_her_is_rolled_against(self) -> None:
        self.club_sends_her_flying()
        vitals = self.vitals()
        vitals.health = self.blow + 1
        vitals.save(update_fields=["health"])

        capture = self.struck("Success")

        # The club leaves her at 1, so only the landing is lethal.
        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 1)
        self.assertLess(self.anima(), MAX_ANIMA)
        self.assertEqual(self.vitals().health, 0)
        self.assertEqual(self.rolls_of(capture, _ensure_death_check_type()), 0)

    @tag("regression")
    def test_a_landing_softened_to_nothing_rolls_no_death_check(self) -> None:
        """Regression for #5691. A harm of 0 cannot kill, a landing's included."""
        self.club_sends_her_flying()
        feather = ConditionTemplateFactory(name="Falls Like A Feather")
        ConditionResistanceModifierFactory(
            condition=feather,
            damage_type=DamageType.objects.get(name=SENT_FLYING_IMPACT_DAMAGE_TYPE_NAME),
            modifier_value=12,
        )
        apply_condition(self.sheet().character, feather)
        self.lethal_by(10)
        self.set_anima(0)

        capture = self.struck("Success")

        self.assertEqual(self.vitals().health, -10)
        # The club's own death check, and none for the landing.
        self.assertEqual(self.rolls_of(capture, _ensure_death_check_type()), 1)

    def poisoned_by(self, source, result: str) -> CheckCapture:
        """A poison tick of 10 from ``source`` lands on her at 0 health."""
        vitals = self.vitals()
        vitals.health = 0
        vitals.save(update_fields=["health"])
        character = self.sheet().character
        self.watch(character)
        with force_every_check_outcome(CheckOutcome.objects.get(name=result)) as capture:
            _apply_round_tick_damage(
                character,
                RoundTickResult(damage_dealt=[(None, 10)], damage_sources=[source]),
            )
        return capture

    def test_another_players_poison_takes_no_anima(self) -> None:
        hobb = CharacterSheet.objects.get(pk=self.hobb_pk).character

        capture = self.poisoned_by(hobb, "Success")

        self.assertLess(self.vitals().health, 0)
        self.assertEqual(self.anima(), MAX_ANIMA)
        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 0)
        self.assertNotTold(self.sheet().character, "Your anima")

    def test_an_npcs_harm_during_a_player_duel_is_rolled_against(self) -> None:
        fight = CombatEncounter.objects.get(pk=self.encounter_pk)
        fight.status = RoundStatus.COMPLETED
        fight.save(update_fields=["status"])
        hobb = CharacterSheet.objects.get(pk=self.hobb_pk)
        create_pvp_duel(hobb, self.sheet(), self.sheet().character.location)
        ogre = CombatOpponent.objects.get(pk=self.opponent_pk).objectdb
        vitals = self.vitals()
        vitals.health = 0
        vitals.save(update_fields=["health"])

        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")) as capture:
            apply_resolved_damage(self.sheet().character, 40, None, source_character=ogre)

        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 1)
        self.assertLess(self.anima(), MAX_ANIMA)
        self.assertEqual(self.vitals().health, 0)

    def mirror_ward_on_the_ogre(self) -> CombatOpponent:
        ensure_reflect_content()
        ward = ConditionTemplate.get_by_name(REFLECT_CONDITION_NAME)
        ward.reactive_anima_cost = 0
        ward.save(update_fields=["reactive_anima_cost"])
        ogre = CombatOpponent.objects.get(pk=self.opponent_pk)
        apply_condition(ogre.objectdb, ward, source_character=ogre.objectdb)
        return ogre

    def test_her_blow_come_back_from_an_npcs_mirror_ward_can_start_dying(self) -> None:
        ogre = self.mirror_ward_on_the_ogre()
        vitals = self.vitals()
        vitals.health = 0
        vitals.save(update_fields=["health"])
        self.watch(self.sheet().character)

        with force_every_check_outcome(CheckOutcome.objects.get(name="Failure")) as capture:
            apply_damage_to_opponent(ogre, 40, source_sheet=self.sheet())

        self.assertEqual(self.rolls_of(capture, get_magic_check_type()), 1)
        self.assertLess(self.vitals().health, 0)
        self.assertGreater(self.rolls_of(capture, _ensure_death_check_type()), 0)
        # One blow, one wound.
        self.assertEqual(Wound.objects.filter(character_sheet=self.sheet()).count(), 1)

    def test_a_places_casting_penalty_stays_off_the_roll_against_her_reflected_cast(self) -> None:
        """A place penalizes casts of its affinity (#3771); the blow come back is no cast."""
        ogre = self.mirror_ward_on_the_ogre()
        sweep_check = CheckTypeFactory(name="Sweep Check")
        resonance = ResonanceFactory()
        oppressed = ConditionTemplateFactory(name="Oppressed")
        for check_type in (sweep_check, get_magic_check_type()):
            ConditionCheckModifierFactory(
                condition=oppressed, check_type=check_type, modifier_value=-12
            )
        AffinityInteractionFactory(source_affinity=resonance.affinity, place_condition=oppressed)
        self.addCleanup(AffinityInteraction.objects.clear_cache)
        gift = GiftFactory(name="Ember")
        gift.resonances.add(resonance)
        sweep = TechniqueFactory(
            gift=gift,
            effect_type=EffectTypeFactory(base_power=40),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=sweep_check),
        )
        TechniqueDamageProfileFactory(technique=sweep, damage_type=None, minimum_success_level=1)
        CharacterTechniqueFactory(character=self.sheet(), technique=sweep)
        vitals = self.vitals()
        vitals.health = 0
        vitals.save(update_fields=["health"])
        character = self.sheet().character
        apply_condition(character, oppressed)
        ref = ActionRef(backend=ActionBackend.COMBAT, technique_id=sweep.pk, action_slot="focused")
        declared = dispatch_player_action(
            character,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": ogre.pk},
        )
        self.assertTrue(declared.deferred, declared)

        # The ogre swings at nobody, so the one magic check is against her own blow.
        ThreatPoolEntry.objects.filter(pk=self.entry_pk).delete()
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")) as capture:
            resolve_round(CombatEncounter.objects.get(pk=self.encounter_pk))

        modifiers = {
            check.pk: [c.extra_modifiers for c in capture.calls if c.check_type.pk == check.pk]
            for check in (sweep_check, get_magic_check_type())
        }
        self.assertEqual(modifiers[sweep_check.pk][0], -12)  # her cast pays the penalty
        self.assertEqual(modifiers[get_magic_check_type().pk], [0])

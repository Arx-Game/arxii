"""Journeys for what a bottle does: drink (#2852, #2862) and poison (#520, #1050).

From ``world.conditions.intoxication_service``: a drink's potency adds to Intoxicated; "past
the Blackout threshold each further drink rolls the existing stamina check", and a failure
"lands the built Unconscious condition ... plus Hungover for the morning after". Dusted climbs
as deep; Hazed "tops out at Blissed and can never drop anyone".

From ``batch_chronic_effect_tick`` and ``docs/systems/conditions.md``: Poisoned hurts at the
end of each round, and Slow Poison waits for the daily tick, which skips anyone in a round,
"keeps health strictly above the knockout floor" and leaves Poisoned alone.

Ysmay drinks from a bottle she holds, typed as ``use``. The stomach roll is pinned. Health is
read off the vitals the web client shows her.
"""

from __future__ import annotations

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_handling_your_things_journeys import held_item
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import SeededLevelLadderMixin, force_every_check_outcome
from world.conditions.constants import (
    POISONED_CONDITION_NAME,
    SLOW_POISON_CONDITION_NAME,
    UNCONSCIOUS_CONDITION_NAME,
)
from world.conditions.factories import (
    ConditionDamageOverTimeFactory,
    ConditionTemplateFactory,
)
from world.conditions.intoxication_content import ensure_intoxication_content
from world.conditions.models import ConditionTemplate
from world.conditions.services import (
    apply_condition,
    batch_chronic_effect_tick,
    ensure_poison_content,
    get_active_conditions,
)
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneRoundFactory, SceneRoundParticipantFactory
from world.scenes.models import SceneRound
from world.scenes.round_services import advance_scene_round
from world.traits.factories import CheckOutcomeFactory
from world.vitals.models import CharacterVitals

#: Blackout, the depth from which each drink rolls the stomach.
BLACKOUT = 7
#: What one dose of 4, as ``ensure_poison_content`` authors it, takes off her: it reads as
#: damage level 1, and level 1 against a level 1 toughness of 0.5 loses 32.5 percent (2.7).
POISONED_A_ROUND = 3
SLOW_POISON_A_DAY = 2


class DrinkingTooMuch(SeededLevelLadderMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        ensure_intoxication_content()
        ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME)
        self.taproom = self.make_room("The Taproom")
        self.ysmay = self.make_player("Ysmay", room=self.taproom)
        self.hobb = self.make_player("Hobb", room=self.taproom)
        self.watch(self.hobb)
        self.stomach_holds = CheckOutcomeFactory(name="Success", success_level=1)
        self.stomach_turns = CheckOutcomeFactory(name="Failure", success_level=-1)

    def bottle(self, name: str, *, potency: int, of: str | None = None) -> None:
        """A bottle in Ysmay's hands; ``of`` names a drug in place of plain drink."""
        consequence = ConsequenceFactory(label=name)
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.INTOXICATE,
            target=EffectTarget.SELF,
            condition_template=ConditionTemplate.objects.get(name=of) if of else None,
            intoxication_potency=potency,
        )
        pool = ConsequencePoolFactory(name=f"{name} pool")
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        held_item(
            self.ysmay,
            name,
            is_consumable=False,
            on_use_pool=pool,
            on_use_check_type=None,
        )

    def drink(self, name: str, *, holds: bool = True) -> int:
        """She drinks; how many times her stomach was rolled."""
        outcome = self.stomach_holds if holds else self.stomach_turns
        with force_every_check_outcome(outcome) as rolled:
            self.telnet(self.ysmay, f"use {name}")
        return len(rolled.calls)

    def feels(self) -> dict[str, int]:
        """Her own conditions list, as the web shows it to her: each one's severity."""
        response = self.api(self.account_of(self.ysmay)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.ysmay.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        return {row["name"]: row["severity"] for row in response.json()}

    def test_each_drink_adds_to_the_last_and_a_strong_stomach_keeps_her_up(self) -> None:
        self.bottle("Ale", potency=2)

        self.assertEqual(self.drink("Ale"), 0)
        self.assertEqual(self.feels(), {"Intoxicated": 2})
        self.assertEqual([self.drink("Ale") for _ in range(2)], [0, 0])
        self.assertEqual(self.feels(), {"Intoxicated": 6})

        # The fourth passes Blackout, so her stomach is rolled, and holds.
        self.assertEqual(self.drink("Ale"), 1)
        self.assertEqual(self.feels(), {"Intoxicated": 8})
        self.assertNotTold(self.ysmay, "The last drink is too much.")

    def test_the_drink_her_stomach_loses_drops_her_with_a_hangover_waiting(self) -> None:
        self.bottle("Brandy", potency=BLACKOUT)

        self.assertEqual(self.drink("Brandy", holds=False), 1)

        self.assertTold(self.ysmay, "The last drink is too much. You fall to the floor.")
        self.assertTold(self.hobb, "folds to the floor, dead drunk.")
        self.assertEqual(set(self.feels()), {"Intoxicated", "Hungover", UNCONSCIOUS_CONDITION_NAME})

    def test_dream_dust_takes_her_under_as_drink_does(self) -> None:
        self.bottle("Dream Dust", potency=BLACKOUT, of="Dusted")

        self.assertEqual(self.drink("Dream Dust", holds=False), 1)

        self.assertTold(self.ysmay, "The floor rises up to meet you.")
        feels = self.feels()
        self.assertEqual(feels["Dusted"], BLACKOUT)
        self.assertEqual(set(feels), {"Dusted", "Hungover", UNCONSCIOUS_CONDITION_NAME})

    def test_haze_never_drops_anyone_however_much_she_takes(self) -> None:
        self.bottle("Haze", potency=2 * BLACKOUT, of="Hazed")

        self.assertEqual([self.drink("Haze", holds=False) for _ in range(2)], [0, 0])

        self.assertNotTold(self.ysmay, "The last drink is too much.")
        self.assertEqual(self.feels(), {"Hazed": 4 * BLACKOUT})


class PoisonFastAndSlow(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        ensure_poison_content()
        self.room = self.make_room("The Cellar")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        CharacterVitals.objects.create(
            character_sheet=self.ysmay.sheet_data, health=100, max_health=100, base_max_health=100
        )

    def poisoned_with(self, name: str) -> None:
        apply_condition(self.ysmay, ConditionTemplate.objects.get(name=name))

    def health(self) -> int:
        """Her health, as her own status panel shows it."""
        response = self.api(self.account_of(self.ysmay)).get(f"/api/vitals/{self.ysmay.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["health"]

    def scene_round(self) -> SceneRound:
        scene_round = SceneRoundFactory(status=RoundStatus.DECLARING, round_number=1)
        SceneRoundParticipantFactory(scene_round=scene_round, character_sheet=self.ysmay.sheet_data)
        return scene_round

    def test_poison_hurts_as_a_scene_round_ends_and_not_day_by_day(self) -> None:
        self.poisoned_with(POISONED_CONDITION_NAME)

        self.assertEqual(batch_chronic_effect_tick().examined, 0)
        self.assertEqual(self.health(), 100)
        advance_scene_round(self.scene_round())

        self.assertEqual(self.health(), 100 - POISONED_A_ROUND)

    def test_a_round_takes_exactly_what_a_poison_is_written_to_do(self) -> None:
        venom = ConditionTemplateFactory(name="Viper Venom")
        ConditionDamageOverTimeFactory(condition=venom, base_damage=10)
        self.poisoned_with("Viper Venom")

        advance_scene_round(self.scene_round())

        # 10 once, less the 32.5 percent her toughness takes: 6.75.
        self.assertEqual(self.health(), 93)

    def test_slow_poison_waits_for_the_day_and_for_the_round_to_be_over(self) -> None:
        self.poisoned_with(SLOW_POISON_CONDITION_NAME)
        scene_round = self.scene_round()

        # The day comes round while she is in a round, and passes her over.
        self.assertEqual(batch_chronic_effect_tick().active_round_skipped, 1)
        self.assertEqual(self.health(), 100)
        # The round ends, which is not a day.
        advance_scene_round(scene_round)
        self.assertEqual(self.health(), 100)

        SceneRound.objects.filter(pk=scene_round.pk).delete()
        self.assertEqual(batch_chronic_effect_tick().ticked, 1)
        self.assertEqual(self.health(), 100 - SLOW_POISON_A_DAY)

    def test_slow_poison_wears_her_down_and_never_fells_her(self) -> None:
        self.poisoned_with(SLOW_POISON_CONDITION_NAME)

        for _day in range(60):
            batch_chronic_effect_tick()

        self.assertEqual(self.health(), 21)  # a point above the knockout floor, 20 of 100
        self.assertEqual(
            {row.condition.name for row in get_active_conditions(self.ysmay)},
            {SLOW_POISON_CONDITION_NAME},
        )

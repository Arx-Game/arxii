"""Adding the Abyss to a cast, the surplus past safe, and the corruption curve (#5347).

Ysmay is a Primal caster who holds Devotion (Primal) and Cruelty (Abyssal). She pulls a thread
that holds 8 Devotion and 2 Cruelty and burns both into one cast. The maintainer's rules, from
the issue:

    7. "Abyssal resonance wants to be used, however, and can travel down *other* threads as
    well. ... you could put abyssal resonance which would respond quite eagerly to you, and
    make the technique stronger than it otherwise would be, at the cost of darkening your
    threads and possibly earning abyssal corruption."

    10. "can someone burn in both primal and abyssal simultaneously? I would tend to want the
    answer to be yes, where it's always additive, because otherwise they would undermine the
    temptation - they might be stronger with primal alone."

    17. "Well, it'd cost resonance, right? That's probably enough for non-lethal. low stakes
    are low stakes."

    40. Below half Abyssal she takes a light share of a cast's corruption, "half the
    proportion of abyssal resonance in their aura, or 10%, whichever is higher", and from half
    Abyssal up she takes her Abyssal share itself.

Hand-worked numbers from the issue's walkthrough (the technique here channels 20 intensity at
control 22, so spare control is 2 and a burn's ceiling is half the intensity, 10):

* The thread is 20 percent Abyssal (2 of 10). Burning 3 Devotion and 7 Cruelty reaches 10, so
  safe Abyss is floor(20 percent x 10) = 2 plus the 2 spare control = 4, and the surplus is
  7 - 4 = 3.
* Burning 3 Devotion and 3 Cruelty reaches 6, so safe is floor(20 percent x 6) = 1 plus 2 = 3
  and nothing is past it. The Abyss she burned is 3 points, and a Primal caster takes the light
  10 percent of them: ceil(3 x 10 / 100) = 1.
* A surplus of 3 against a row that spreads 70 percent of it moves floor(3 x 70 / 100) = 2
  points of the thread's Devotion into the Abyss at the Primal-to-Abyssal Fall rate (1.20, which
  makes 2 points 2).
* A chosen Abyssal cast at 20, 40 and 60 percent Abyssal is taken at 10, 20 and 60 percent of
  the full tick.
"""

from __future__ import annotations

from decimal import Decimal

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from integration_tests.test_resonance_strain_journeys import _BurningResonance
from world.checks.constants import EffectType, InfectionTarget
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.constants import OpponentTier, RiskLevel
from world.combat.factories import (
    ClashConfigFactory,
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.services import resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import DamageSuccessLevelMultiplierFactory
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    CharacterAuraFactory,
    CharacterResonanceFactory,
    MishapPoolTierFactory,
    ResonanceFactory,
    ThreadResonanceFactory,
    ensure_soulfray_config,
)
from world.magic.models import Affinity, CharacterAnima, ResonanceConversion, ThreadResonance
from world.magic.services.thread_rows import refresh_leading_resonance
from world.mechanics.factories import CharacterEngagementFactory
from world.scenes.constants import RoundStatus
from world.scenes.models import Scene
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.models import CheckOutcome
from world.traits.services import ensure_canonical_check_outcome

PAST_SAFE = "You pushed the Abyss past the safe margin. You roll to contain it."


class _TheAbyssInACast(_BurningResonance):
    """The world every journey here shares: Devotion, Cruelty and a thread holding both."""

    #: The technique's control. 22 over its intensity of 20 leaves 2 spare control.
    CONTROL = 22

    def setUp(self) -> None:
        super().setUp()
        # Staff value an Abyssal burned point above a Primal one; the default is 1 for each.
        self.abyssal.burn_value = Decimal("1.50")
        self.abyssal.save(update_fields=["burn_value"])
        Affinity.objects.clear_cache()
        self.technique.control = self.CONTROL
        self.technique.save(update_fields=["control"])
        self.devotion = ResonanceFactory(name="Devotion", affinity=self.primal)
        self.cruelty = ResonanceFactory(name="Cruelty", affinity=self.abyssal)
        self.technique.gift.resonances.add(self.devotion)
        # The Fall rate is authored per resonance: Devotion falls into Cruelty.
        ResonanceConversion.objects.create(
            source_resonance=self.devotion,
            target_affinity=self.abyssal,
            target_resonance=self.cruelty,
        )

    def abyss_caster(self, name: str, *, abyssal: int = 0):
        """A caster who holds Devotion and Cruelty, ``abyssal`` percent Abyssal (rest Primal).

        Returns ``(character, thread)``; the thread holds 8 Devotion and 2 Cruelty.
        """
        character = self.caster(name)
        sheet = character.sheet_data
        CharacterAuraFactory(
            character=sheet,
            celestial="0",
            primal=str(100 - abyssal),
            abyssal=str(abyssal),
        )
        thread = self.thread_for(character, self.devotion)
        CharacterResonanceFactory(
            character_sheet=sheet, resonance=self.cruelty, balance=10, lifetime_earned=10
        )
        ThreadResonanceFactory(thread=thread, resonance=self.devotion, amount=8)
        ThreadResonanceFactory(thread=thread, resonance=self.cruelty, amount=2)
        refresh_leading_resonance(thread)
        character.threads.invalidate()
        return character, thread

    def thread_rows(self, thread) -> dict[int, int]:
        """What the thread holds now, by resonance id, read from the database."""
        return dict(
            ThreadResonance.objects.filter(thread=thread).values_list("resonance_id", "amount")
        )

    def two_part_burn(self, devotion: int, cruelty: int) -> list[dict]:
        return [
            {"resonance_id": self.devotion.pk, "points": devotion},
            {"resonance_id": self.cruelty.pk, "points": cruelty},
        ]

    def preview(self, character, thread, burn_parts: list[dict]) -> dict:
        """The pull panel's read, through the REST endpoint the web client calls."""
        response = self.api(self.account_of(character)).post(
            "/api/magic/thread-pull-preview/",
            {
                "character_sheet_id": character.sheet_data.pk,
                "tier": 1,
                "thread_ids": [thread.pk],
                "technique_id": self.technique.pk,
                "burn_parts": burn_parts,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def burn_cast_line(self, thread, devotion: int, cruelty: int) -> str:
        return (
            f"cast {self.technique.name} pull={thread.name} "
            f"stoke={self.devotion.name}:{devotion},{self.cruelty.name}:{cruelty}"
        )


class _TheFight(_TheAbyssInACast):
    """A fight in the Lantern: ``RISK`` says whether anyone in it can die."""

    RISK = RiskLevel.LETHAL

    def setUp(self) -> None:
        super().setUp()
        ClashConfigFactory()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
            room=self.lantern,
            risk_level=self.RISK,
        )
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool, base_damage=1)
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter,
            tier=OpponentTier.MOOK,
            health=50,
            max_health=50,
            threat_pool=pool,
        )

    def fighter(self, name: str, *, abyssal: int = 0):
        """A caster with the Abyss and a seat in the fight; returns ``(character, thread)``."""
        character, thread = self.abyss_caster(name, abyssal=abyssal)
        CombatParticipantFactory(encounter=self.encounter, character_sheet=character.sheet_data)
        CharacterEngagementFactory(character=character.sheet_data)
        return character, thread

    def declare_burn(self, character, thread, burn_parts: list[dict]):
        """Declare a focused cast with a pull and a burn, through the web dispatch endpoint."""
        with (
            force_check_outcome(CheckOutcome.objects.get(name="Critical Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(character)).post(
                f"/api/actions/characters/{character.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "combat",
                        "technique_id": self.technique.pk,
                        "action_slot": "focused",
                    },
                    "kwargs": {
                        "effort_level": EffortLevel.MEDIUM,
                        "focused_opponent_target_id": self.opponent.pk,
                        "pull_resonance_id": thread.resonance.pk,
                        "pull_tier": 1,
                        "pull_thread_ids": [thread.pk],
                        "pull_burn": burn_parts,
                    },
                },
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.data)

    def resolve(self) -> None:
        """Resolve the round with every roll a Critical Success."""
        with (
            force_every_check_outcome(CheckOutcome.objects.get(name="Critical Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(self.encounter)


class AddingTheAbyssToAPrimalCast(_TheFight):
    """Verification 1: the preview shows what is safe, the Abyss adds power, and burning up to
    safe costs only the usual corruption."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    RISK = RiskLevel.LETHAL

    def test_the_preview_names_safe_four_and_surplus_three_and_the_abyss_adds_power(self) -> None:
        ysmay, thread = self.fighter("Ysmay")

        shown = self.preview(ysmay, thread, self.two_part_burn(devotion=3, cruelty=7))

        safe = shown["safe"]
        self.assertEqual(
            (safe["thread_share_percent"], safe["spare_control"]),
            (20, 2),
        )
        self.assertEqual((safe["abyss_reached"], safe["safe"], safe["surplus"]), (7, 4, 3))
        self.assertFalse(safe["waived"])
        power = shown["power"]
        # "it's always additive": the same ten points burned as Devotion alone are worth less.
        self.assertIsNotNone(power["primal_alone_total"])
        self.assertEqual(power["primal_alone_points"], 10)
        self.assertGreater(power["total"], power["primal_alone_total"])
        burned = [line for line in power["lines"] if line["kind"] == "burn"]
        self.assertEqual({line["name"] for line in burned}, {"Devotion", "Cruelty"})

    def test_burning_up_to_safe_has_no_surplus_and_only_the_usual_corruption(self) -> None:
        ysmay, thread = self.fighter("Ysmay")
        shown = self.preview(ysmay, thread, self.two_part_burn(devotion=3, cruelty=3))
        self.assertEqual(
            (shown["safe"]["safe"], shown["safe"]["abyss_reached"], shown["safe"]["surplus"]),
            (3, 3, 0),
        )

        self.declare_burn(ysmay, thread, self.two_part_burn(devotion=3, cruelty=3))
        # A fight's burn resolves with the cast, once (#5347): nothing is stoked yet.
        self.assertNotTold(ysmay, "You stoke")
        self.resolve()
        self.assertTold(ysmay, f"You stoke 3 of 3 {self.devotion.name} resonance.")
        self.assertTold(ysmay, f"You stoke 3 of 3 {self.cruelty.name} resonance.")

        self.assertNotTold(ysmay, "past the safe margin")
        # The Abyss she burned is 3 points and a Primal caster takes the light 10 percent of
        # them, rounded up once: ceil(3 x 10 / 100) = 1. Devotion corrupts nothing.
        self.assertEqual(self.corruption(ysmay, self.cruelty), 1)
        self.assertEqual(self.corruption(ysmay, self.devotion), 0)
        # Nothing spread into her thread.
        self.assertEqual(self.thread_rows(thread), {self.devotion.pk: 8, self.cruelty.pk: 2})


class APastSafeBurnInAScene(_TheAbyssInACast):
    """Verification 2, a scene with no encounter: "scenes pay" (answered 2026-11-29)."""

    def setUp(self) -> None:
        super().setUp()
        # Staff have named the resilience check, so the containment roll is made.
        config = ensure_soulfray_config()
        # Out of a fight she is not engaged, so her control also carries the social safety
        # bonus. Take it off the technique so her spare control is the fight's 2 again.
        self.technique.control = self.CONTROL - config.social_safety_bonus
        self.technique.save(update_fields=["control"])
        pool = ConsequencePoolFactory(name="Where the Abyss spills")
        for name in CANONICAL_OUTCOME_LEVELS:
            spill = ConsequenceFactory(
                outcome_tier=ensure_canonical_check_outcome(name), label=f"Spill {name}"
            )
            ConsequenceEffectFactory(
                consequence=spill,
                effect_type=EffectType.INFECT_FROM_SURPLUS,
                infection_target=InfectionTarget.THREADS,
                surplus_percent=70,
            )
            ConsequencePoolEntryFactory(pool=pool, consequence=spill)
        MishapPoolTierFactory(min_deficit=1, max_deficit=None, consequence_pool=pool)

    def test_three_past_safe_draws_a_mishap_at_full_anima_and_moves_two_thread_points(
        self,
    ) -> None:
        ysmay, thread = self.abyss_caster("Ysmay")

        told, _channeled = self.cast_with_outcome(
            ysmay, self.burn_cast_line(thread, 3, 7), "Critical Success"
        )

        self.assertIn(PAST_SAFE, told)
        # 70 percent of 3 is 2: two Devotion points moved, and fell at the 1.20 Fall rate.
        self.assertEqual(self.thread_rows(thread), {self.devotion.pk: 6, self.cruelty.pk: 4})
        # She was nowhere near empty: the mishap came from the surplus, not from running dry.
        anima = CharacterAnima.objects.get(character=ysmay.sheet_data)
        self.assertGreaterEqual(anima.current, anima.maximum - 1)

    def test_the_web_cast_carries_the_containment_sentences_and_outcome(self) -> None:
        """The web client reads the same containment sentences telnet prints, and the tier the
        containment roll landed in, from the cast result it is sent (#5347)."""
        ysmay, thread = self.abyss_caster("Ysmay")
        scene = Scene.objects.get(location_id=self.lantern.pk, is_active=True)

        # Every roll, the containment roll included, lands Critical Success.
        with (
            force_every_check_outcome(CheckOutcome.objects.get(name="Critical Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(ysmay)).post(
                "/api/action-requests/cast/",
                {
                    "scene": scene.pk,
                    "initiator_persona": ysmay.sheet_data.primary_persona.pk,
                    "technique_id": self.technique.pk,
                    "pull": {
                        "resonance_id": self.devotion.pk,
                        "tier": 1,
                        "thread_ids": [thread.pk],
                        "burn": self.two_part_burn(3, 7),
                    },
                },
                format="json",
            )

        self.assertEqual(response.status_code, 201, response.data)
        result = response.json()["result"]["technique_result"]
        self.assertIn(PAST_SAFE, result["containment_lines"])
        self.assertEqual(result["containment_outcome"], "Critical Success")

    def test_burning_to_safe_in_the_same_scene_draws_nothing(self) -> None:
        ysmay, thread = self.abyss_caster("Ysmay")

        told, _channeled = self.cast_with_outcome(
            ysmay, self.burn_cast_line(thread, 3, 3), "Critical Success"
        )

        self.assertNotIn("past the safe margin", told)
        self.assertEqual(self.thread_rows(thread), {self.devotion.pk: 8, self.cruelty.pk: 2})


class APastSafeBurnInAFight(_TheFight):
    """Verification 2, in a fight: a lethal one pays the cost, a non-lethal one only the
    resonance (rule 17)."""

    def setUp(self) -> None:
        super().setUp()
        pool = ConsequencePoolFactory(name="Where the Abyss spills")
        for name in CANONICAL_OUTCOME_LEVELS:
            spill = ConsequenceFactory(
                outcome_tier=ensure_canonical_check_outcome(name), label=f"Spill {name}"
            )
            ConsequenceEffectFactory(
                consequence=spill,
                effect_type=EffectType.INFECT_FROM_SURPLUS,
                infection_target=InfectionTarget.THREADS,
                surplus_percent=70,
            )
            ConsequencePoolEntryFactory(pool=pool, consequence=spill)
        MishapPoolTierFactory(min_deficit=1, max_deficit=None, consequence_pool=pool)

    def burn_past_safe(self):
        ysmay, thread = self.fighter("Ysmay")
        # Record what she is told from the declaration on: the round tells her on commit.
        self.watch(ysmay)
        self.declare_burn(ysmay, thread, self.two_part_burn(devotion=3, cruelty=7))
        self.resolve()
        return ysmay, thread


class APastSafeBurnInALethalFight(APastSafeBurnInAFight):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    RISK = RiskLevel.LETHAL

    def test_the_surplus_draws_a_mishap_and_moves_two_thread_points(self) -> None:
        ysmay, thread = self.burn_past_safe()

        self.assertTold(ysmay, PAST_SAFE)
        self.assertEqual(self.thread_rows(thread), {self.devotion.pk: 6, self.cruelty.pk: 4})
        anima = CharacterAnima.objects.get(character=ysmay.sheet_data)
        self.assertGreaterEqual(anima.current, anima.maximum - 1)


class APastSafeBurnInAFightNobodyCanDieIn(APastSafeBurnInAFight):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    RISK = RiskLevel.MODERATE

    def test_only_the_resonance_is_lost(self) -> None:
        ysmay, thread = self.burn_past_safe()

        self.assertNotTold(ysmay, "past the safe margin")
        self.assertEqual(self.thread_rows(thread), {self.devotion.pk: 8, self.cruelty.pk: 2})
        # The resonance is what it cost her: 3 and 7 burned, and 1 Devotion for the pull.
        self.assertEqual(self.balance(ysmay, self.devotion), 10 - 1 - 3)
        self.assertEqual(self.balance(ysmay, self.cruelty), 10 - 7)


class TheCorruptionOfAChosenAbyssalSpend(_TheAbyssInACast):
    """Verification 3 (rule 40): a chosen Abyssal tick is taken at 10, 20 and 60 percent.

    The full tick is what a caster 100 percent Abyssal takes for the same cast, who takes all of
    it. The others take that tick at their share: ceil(full x share / 100).
    """

    CONTROL = 40

    def cast_burning_cruelty(self, name: str, abyssal: int) -> int:
        """The corruption a ``abyssal`` percent Abyssal caster takes from burning 10 Cruelty."""
        character, thread = self.abyss_caster(name, abyssal=abyssal)
        self.cast_with_outcome(
            character,
            f"cast {self.technique.name} pull={thread.name} stoke={self.cruelty.name}:10",
            "Critical Success",
        )
        return self.corruption(character, self.cruelty)

    def test_twenty_forty_and_sixty_percent_abyssal_take_ten_twenty_and_sixty(self) -> None:
        full = self.cast_burning_cruelty("Full", 100)
        self.assertGreater(full, 0)

        taken = {
            share: self.cast_burning_cruelty(f"Caster{share}", share) for share in (20, 40, 60)
        }

        part = {20: 10, 40: 20, 60: 60}
        self.assertEqual(
            taken,
            {share: -(-full * percent // 100) for share, percent in part.items()},
        )

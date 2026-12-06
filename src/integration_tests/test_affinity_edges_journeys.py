"""Affinity edges, and what a kindled thread adds to a cast (#5347).

Each affinity has an edge over the one it beats: the Abyss beats Primal, Primal beats
Celestial, Celestial beats the Abyss. The edge is a modest bonus to the power of the part of the
cast worked in that affinity, added as its own line in the cast's power ledger.

The maintainer's rules (2026-11-29):

* "Basically if you have the advantage against X and they have a defense created via X, you
  should have a bonus to attack it, and if you're attacked by X, you have a stronger defense
  against it. Works for everything - dispels, wards, healing, whatever."
* "no penalties on -beneficial- abilities to those you have an advantage against. We don't want
  to penalize people working together, just reward them for attacking what they're strong
  against."
* Asked which affinity's edge applies when one cast burns several affinities: "Each part, own
  edge; replace".
* Asked whether the defensive edge covers any defence she makes: "Any defense".
* "I sort of feel that burning in additional resonance should be a bonus on top of kindling,
  especially if kindling is proportional to the resonances that are in the thread."
* "My reservation is that if they make no choice and just accepts defaults, I don't want them
  to be automatically weaker in situations in which they would expect to be stronger"
* "No corruption when grabbing a kindled abyss for free - we want people who are only partially
  abyssal to never get Abyssal corruption unless they make a choice to really go for it."

Numbers staff set here: the edge is 25 percent (``AuraPowerConfig.affinity_edge_percent``), and
no bonus check is configured, so every worth roll is 100 percent. Hand-worked from the spec:

* A burn of 10 points, all reached (a Critical Success on the strain roll), buys 95 power on a
  technique of intensity 20 (the strain curve is 10 a point for five points, then 9). The power
  is shared out by the points each part burned: 6 of 10 is 95 * 6 // 10 = 57, 4 of 10 is
  95 * 4 // 10 = 38. A part's edge is its power times 25 percent, rounded down: 57 * 25 // 100
  is 14.
* A defence roll carries the edge percent of one difficulty level
  (``difficulty_points(1)``): her edge over an attacker her affinity beats is added to the roll,
  and an attacker's edge over her is taken off it.
* Kindled power: a thread at level 23 reads 23 plus the kindled levels its other resonances add,
  each its pull levels times its affinity's boost percent times its share of what was imbued in
  the thread, and a thread reads a multiplier of its level divided by ten, rounded down. The
  pull's intensity bump is 3, so the ledger's thread power line is 3 times the multiplier.
"""

from __future__ import annotations

from decimal import Decimal

from actions.factories import ActionTemplateFactory
from integration_tests.test_abyssal_temptation_journeys import _AnAbyssalCasterInAScene
from integration_tests.test_dodging_journeys import RecordingRoll, _TheCellar
from integration_tests.test_resonance_strain_journeys import _BurningResonance
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.services import difficulty_points
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.constants import ActionCategory, OpponentTier
from world.combat.factories import (
    ClashConfigFactory,
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatRoundAction
from world.combat.services import resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import DamageSuccessLevelMultiplierFactory
from world.fatigue.constants import EffortLevel
from world.magic.constants import TargetKind
from world.magic.factories import (
    AuraPowerConfigFactory,
    BinaryEffectTypeFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    KindledStrengthTierFactory,
    ResonanceFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPullEffectFactory,
    ensure_conversion_pairs,
    kindle_resonance,
)
from world.magic.models import Affinity
from world.magic.services.thread_rows import add_to_resonance_row, refresh_leading_resonance
from world.mechanics.factories import CharacterEngagementFactory
from world.scenes.constants import RoundStatus
from world.traits.factories import StatTraitFactory
from world.traits.models import CheckOutcome

ACTION_OUTCOMES_URL = "/api/combat/action-outcome-details/"
EDGE_PREFIX = "Edge against"


class _AFightWhereAffinitiesMeet(_BurningResonance):
    """A Celestial fighter with a hostile technique and a benign one, an encounter, and the
    strain numbers of the burn journeys (``_BurningResonance``)."""

    def setUp(self) -> None:
        super().setUp()
        ClashConfigFactory()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=2, multiplier=Decimal("1.00"), label="Full"
        )
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("0.50"), label="Partial"
        )
        AuraPowerConfigFactory()
        strike_check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=strike_check, trait=StatTraitFactory(), weight=1)
        self.strike = TechniqueFactory(
            gift=GiftFactory(),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=strike_check),
            clash_capable=True,
        )
        TechniqueDamageProfileFactory(technique=self.strike, base_damage=5)
        self.mercy = ResonanceFactory(name="Mercy", affinity=self.celestial)
        self.devotion = ResonanceFactory(name="Devotion", affinity=self.primal)
        self.cruelty = ResonanceFactory(name="Cruelty", affinity=self.abyssal)

    def fighter_against(self, affinity: Affinity, *, name: str = "Ysmay"):
        """A Celestial fighter in a fresh encounter with one opponent of ``affinity``."""
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.lantern
        )
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool, base_damage=1)
        self.opponent = CombatOpponentFactory(
            encounter=self.encounter,
            tier=OpponentTier.MOOK,
            health=500,
            max_health=500,
            threat_pool=pool,
            affinity=affinity,
        )
        character = self.caster(name, aura="celestial")
        sheet = character.sheet_data
        CharacterTechniqueFactory(character=sheet, technique=self.strike)
        CombatParticipantFactory(encounter=self.encounter, character_sheet=sheet)
        CharacterEngagementFactory(character=sheet)
        return character

    def burn_and_cast(self, character, technique, parts: list[tuple]) -> list[dict]:
        """Declare ``technique`` at the opponent with a pull on a thread of the first part's
        resonance and a burn of every ``(resonance, points)`` part, every point reached (a
        Critical Success on the strain roll); resolve the round and return the cast's power
        ledger as the combat log reads it."""
        pulled = parts[0][0]
        thread = self.thread_for(character, pulled, balance=30)
        for resonance, _points in parts[1:]:
            CharacterResonanceFactory(
                character_sheet=character.sheet_data,
                resonance=resonance,
                balance=30,
                lifetime_earned=30,
            )
        kwargs = {
            "effort_level": EffortLevel.MEDIUM,
            "focused_opponent_target_id": self.opponent.pk,
            "confirm_soulfray_risk": True,
            "pull_resonance_id": pulled.pk,
            "pull_tier": 1,
            "pull_thread_ids": [thread.pk],
            "pull_burn": [
                {"resonance_id": resonance.pk, "points": points} for resonance, points in parts
            ],
        }
        ref = {"backend": "combat", "technique_id": technique.pk, "action_slot": "focused"}
        with (
            force_check_outcome(CheckOutcome.objects.get(name="Critical Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(character)).post(
                f"/api/actions/characters/{character.pk}/dispatch/",
                {"ref": ref, "kwargs": kwargs},
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.data)
        # A fight's strain roll is made once, as the cast resolves (#5347), so the round's
        # rolls land Critical Success: every point of the burn is reached.
        with force_every_check_outcome(CheckOutcome.objects.get(name="Critical Success")):
            resolve_round(self.encounter)
        action = CombatRoundAction.objects.get(participant__character_sheet=character.sheet_data)
        self.assertIsNotNone(action.interaction_id, "Her action left no log entry.")
        read = self.api(self.account_of(character)).get(
            ACTION_OUTCOMES_URL, {"action_interaction_ids": str(action.interaction_id)}
        )
        self.assertEqual(read.status_code, 200, read.data)
        # The rows the combat log's detail view draws, the same a scene cast shows (#5347).
        self.power_rows = [(row["label"], row["value"]) for row in read.data[0]["power_parts"]]
        return read.data[0]["power_ledger"]["entries"]

    @staticmethod
    def edge_lines(entries: list[dict]) -> list[tuple[str, int]]:
        """Each edge line of the ledger as ``(label, amount)``."""
        return [
            (row["source_label"], row["amount"])
            for row in entries
            if row["source_label"].startswith(EDGE_PREFIX)
        ]


class ACelestialCastAgainstWhatItBeats(_AFightWhereAffinitiesMeet):
    """Verification 4: the edge is the cast's, and each part of a burn takes its own."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_a_celestial_part_gains_its_edge_against_an_abyssal_opponent(self) -> None:
        ysmay = self.fighter_against(self.abyssal)

        entries = self.burn_and_cast(ysmay, self.strike, [(self.mercy, 6), (self.devotion, 4)])

        # The Celestial part is 95 * 6 // 10 = 57 power and Celestial beats the Abyss:
        # 57 * 25 // 100 = 14. The Primal part beats nothing here and gains nothing.
        self.assertEqual(
            self.edge_lines(entries), [("Edge against an Abyssal target, Celestial part", 14)]
        )
        # The combat log shows the cast's power as rows, the edge among them.
        self.assertIn(("Celestial edge", 14), self.power_rows)
        self.assertEqual(self.power_rows[0][0], "Technique")

    def test_the_same_cast_against_a_primal_opponent_gains_no_edge(self) -> None:
        ysmay = self.fighter_against(self.primal)

        entries = self.burn_and_cast(ysmay, self.strike, [(self.mercy, 6), (self.devotion, 4)])

        # Celestial does not beat Primal, and Primal does not beat Primal.
        self.assertEqual(self.edge_lines(entries), [])

    def test_each_part_of_a_mixed_burn_takes_its_own_edge(self) -> None:
        ysmay = self.fighter_against(self.primal)

        entries = self.burn_and_cast(ysmay, self.strike, [(self.mercy, 4), (self.cruelty, 6)])

        # Against a Primal target only the Abyssal part has an edge: 95 * 6 // 10 = 57 power,
        # 57 * 25 // 100 = 14. The Celestial part's 38 power gains nothing, and nothing is
        # taken from it. The line reads as the approved design shows it.
        self.assertEqual(
            self.edge_lines(entries), [("Edge against a Primal target, Abyssal part", 14)]
        )
        self.assertTrue(all(row["amount"] >= 0 for row in entries), entries)

    def test_a_cast_that_helps_never_loses_power_to_an_edge(self) -> None:
        ysmay = self.fighter_against(self.abyssal)

        entries = self.burn_and_cast(ysmay, self.technique, [(self.mercy, 6), (self.devotion, 4)])

        # The benign technique has no edge, and no line of its ledger is a penalty.
        self.assertEqual(self.edge_lines(entries), [])
        self.assertTrue(all(row["amount"] >= 0 for row in entries), entries)


class HerDefenceCarriesHerEdge(_TheCellar):
    """Verification 4: her defence roll reads the edge from her aura, whoever attacks.

    The Celestial defender stands in the cellar and a blade shoots at her. Celestial beats the
    Abyss, so an Abyssal attacker's shot meets a roll raised by the edge. Primal beats
    Celestial, so a Primal attacker's shot meets a roll lowered by it. An attacker with no
    affinity leaves the roll alone. Each is the edge percent (25) of one difficulty level.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        _celestial, self.primal, self.abyssal = ensure_conversion_pairs()
        Affinity.objects.clear_cache()
        AuraPowerConfigFactory()
        self.one_level = difficulty_points(1)
        self.assertGreater(self.one_level, 0, "The check tables carry no difficulty points.")
        self.edge = self.one_level * 25 // 100
        self.assertGreater(self.edge, 0)
        self.defender = self.fighter("Ysmay", at=self.stage)
        CharacterAuraFactory(
            character=self.defender.sheet_data, celestial="100", primal="0", abyssal="0"
        )

    def defence_when_shot_by(self, affinity: Affinity | None) -> tuple[list[int], dict]:
        """Resolve one shot at her; the modifier her defence roll carried and her roll card."""
        archer = self.blade("Archer", at=self.gallery)
        archer.affinity = affinity
        archer.save()
        roll = RecordingRoll(2)
        self.resolve(roll)
        response = self.api(self.account_of(self.defender)).get(
            "/api/checks/consequence-outcomes/",
            {"character": self.defender.sheet_data.pk, "encounter": self.encounter.pk},
        )
        self.assertEqual(response.status_code, 200, response.content)
        (row,) = response.json()["results"]
        return roll.extras(), row

    @staticmethod
    def card_labels(row: dict) -> list[str]:
        return [line["label"] for line in row["modifiers"]]

    def test_an_abyssal_attacker_meets_her_edge(self) -> None:
        extras, row = self.defence_when_shot_by(self.abyssal)

        self.assertEqual(extras, [self.edge])
        self.assertEqual(self.card_labels(row), ["Affinity edge"])

    def test_a_primal_attacker_has_its_edge_over_her(self) -> None:
        extras, row = self.defence_when_shot_by(self.primal)

        self.assertEqual(extras, [-self.edge])
        self.assertEqual(self.card_labels(row), ["Affinity edge"])

    def test_an_attacker_with_no_affinity_leaves_her_roll_alone(self) -> None:
        extras, row = self.defence_when_shot_by(None)

        self.assertEqual(extras, [0])
        self.assertEqual(self.card_labels(row), [])


class TheKindledThreadAddsItsPowerByShare(_AnAbyssalCasterInAScene):
    """Verification 7: every kindled resonance on a pulled thread adds its power by share.

    Her thread is woven on the technique at level 23 and holds 50 Warmth (Primal, leading, and
    the one that pays the pull), 30 Praedari (Abyssal) and 20 Grief (Primal) of the 100 imbued.
    Praedari is kindled Blazing (12 pull levels, and the Abyss boosts kindling by 150 percent:
    12 * 150 // 100 = 18) and Grief Faint (10 pull levels at Primal's 100 percent). Neither is
    the payer, and neither is paid for.

    * Nothing kindled: the thread reads 23, a multiplier of 2, and the thread power line is
      3 * 2 = 6.
    * Praedari kindled: 18 * 30 // 100 = 5 of it counts, so the thread reads 28, still a
      multiplier of 2, and the line is 6.
    * Grief kindled as well: 10 * 20 // 100 = 2 more counts, so the thread reads 30, a
      multiplier of 3, and the line is 3 * 3 = 9.
    """

    kindle_praedari = False
    weave_strand = False

    def setUp(self) -> None:
        super().setUp()
        self.grief = ResonanceFactory(name="Grief", affinity=self.primal)
        CharacterResonanceFactory(
            character_sheet=self.sheet, resonance=self.grief, balance=10, lifetime_earned=0
        )
        ThreadPullEffectFactory(
            target_kind=TargetKind.TECHNIQUE,
            resonance=self.warmth,
            tier=1,
            min_thread_level=0,
            as_intensity_bump=True,
            intensity_bump_amount=3,
        )
        self.faint = KindledStrengthTierFactory(rank=1, name="Faint", pull_levels=10)
        self.blazing = KindledStrengthTierFactory(
            rank=3, name="Blazing", cast_power=6, earn_percent=100, pull_levels=12
        )
        self.lantern = ThreadFactory(
            owner=self.sheet,
            resonance=self.warmth,
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=self.technique,
            level=23,
            name="Lantern Strand",
        )
        add_to_resonance_row(self.lantern, self.warmth, 50)
        add_to_resonance_row(self.lantern, self.praedari, 30)
        add_to_resonance_row(self.lantern, self.grief, 20)
        refresh_leading_resonance(self.lantern)
        self.ysmay.threads.invalidate()

    def pull_in_warmth(self) -> dict:
        """Cast the default way, Warmth paying the pull; the cast's power ledger."""
        return self.cast(
            self.warmth,
            pull={
                "tier": 1,
                "thread_ids": [self.lantern.pk],
                "payers": {str(self.lantern.pk): self.warmth.pk},
            },
        )

    def test_each_kindled_resonance_adds_by_its_share_and_a_default_cast_is_no_weaker(
        self,
    ) -> None:
        plain = self.pull_in_warmth()
        kindle_resonance(self.sheet, self.praedari, self.blazing)
        abyss_kindled = self.pull_in_warmth()
        kindle_resonance(self.sheet, self.grief, self.faint)
        both_kindled = self.pull_in_warmth()

        self.assertEqual(self.line(plain, "thread power"), 6)
        self.assertEqual(self.line(abyss_kindled, "thread power"), 6)
        self.assertEqual(self.line(both_kindled, "thread power"), 9)
        # She chose nothing different each time, and kindling never made her cast weaker.
        self.assertGreaterEqual(abyss_kindled["total"], plain["total"])
        self.assertGreater(both_kindled["total"], abyss_kindled["total"])

    def test_a_free_kindled_abyss_earns_no_corruption(self) -> None:
        kindle_resonance(self.sheet, self.praedari, self.blazing)
        kindle_resonance(self.sheet, self.grief, self.faint)
        praedari_before = self.corruption(self.praedari)
        warmth_before = self.corruption(self.warmth)

        self.pull_in_warmth()

        # The Abyss was right there for the taking: no corruption, and nothing paid for it.
        self.assertEqual(self.corruption(self.praedari), praedari_before)
        self.assertEqual(self.corruption(self.warmth), warmth_before)
        self.assertEqual(self.earned(self.praedari), 0)

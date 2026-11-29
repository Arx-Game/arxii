"""Fuzz: each affinity has an edge over the one it beats, as properties (#5347).

The maintainer's rules, from the issue:

    26. "Each affinity has an edge over the affinity it beats: the Celestial over the Abyssal,
    the Abyssal over the Primal and the Primal over the Celestial."

    27. "Each part of the power gets its own affinity's edge, so an Abyssal part against a
    Primal target gains the edge and the Primal part gains nothing."

    28. "A beneficial cast never takes a penalty from an edge. A heal reads the wound, not the
    patient: a wound from steel carries no source and the edge reads +0."

    29. "A target the affinity does not beat gives nothing."

    41. "A defender's edge applies to any defence she makes, read from her aura, and her skill
    only shrinks the attacker's edge."

    42. "Her skill never gives her an edge of her own."

The size of an edge is the staff-set percent. The configuration is unsaved wherever a property
sweeps it, so no example rewrites a singleton row, except the defence properties, whose rows
the Hypothesis transaction rolls back after each example.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.combat.models import CombatOpponent
from world.magic.factories import (
    AuraPowerConfigFactory,
    CharacterAuraFactory,
    ensure_conversion_pairs,
)
from world.magic.models import Affinity, AuraPowerConfig
from world.magic.services.edges import (
    CastEdge,
    EdgePart,
    defence_edge_modifier,
    edge_lines,
    edge_percent_kept,
)
from world.magic.services.entity_affinity import beaten_affinity
from world.magic.services.power_terms import PowerTermContext, affinity_edge_term
from world.skills.factories import MagicSkillFactory
from world.skills.services import set_skill_trait

ONE_LEVEL_POINTS = 20
EDGE_PERCENT = 25
affinity_index = st.integers(0, 2)
powers = st.integers(0, 500)
worths = st.integers(0, 300)


def _config(edge_percent: int = EDGE_PERCENT, per_point: int = 0) -> AuraPowerConfig:
    """An unsaved config with the starting edge and a chosen skill shrink per point."""
    return AuraPowerConfig(
        affinity_edge_percent=edge_percent, edge_mitigation_percent_per_skill_point=per_point
    )


class _Affinities(HypothesisTestCase):
    """The three canonical affinities, made once for every property."""

    @classmethod
    def setUpTestData(cls) -> None:
        Affinity.objects.clear_cache()
        cls.celestial, cls.primal, cls.abyssal = ensure_conversion_pairs()
        cls.affinities = (cls.celestial, cls.primal, cls.abyssal)

    def _beats(self, winner: Affinity, loser: Affinity) -> bool:
        beaten = beaten_affinity(winner)
        return beaten is not None and beaten.pk == loser.pk


class EdgeLineProperties(_Affinities):
    """What a cast's parts earn against a target's affinity."""

    @given(part=affinity_index, target=affinity_index, power=powers, worth=worths)
    def test_no_edge_against_an_affinity_it_does_not_beat(
        self, part: int, target: int, power: int, worth: int
    ) -> None:
        """Rule 29: a target the part's affinity does not beat gives it nothing."""
        winner, loser = self.affinities[part], self.affinities[target]
        edge = CastEdge(
            parts=(EdgePart(affinity=winner, power=power),),
            target_affinity=loser,
            worth_by_affinity={winner.pk: worth},
        )
        lines = edge_lines(edge=edge, config=_config())
        if not self._beats(winner, loser):
            self.assertEqual(lines, ())

    @given(
        part=affinity_index,
        target=affinity_index,
        power=powers,
        worth=worths,
        edge_percent=st.integers(0, 200),
        rank=st.integers(0, 60),
        per_point=st.integers(0, 100),
        is_wound=st.booleans(),
    )
    def test_the_edge_is_never_negative(  # noqa: PLR0913 - one swept input each
        self,
        part: int,
        target: int,
        power: int,
        worth: int,
        edge_percent: int,
        rank: int,
        per_point: int,
        is_wound: bool,
    ) -> None:
        """Rule 28: an edge never takes power, even when the target's skill shrinks it past
        100 percent or the worth roll is 0. Shrinking stops at no edge, never an edge of her own."""
        winner, loser = self.affinities[part], self.affinities[target]
        config = _config(edge_percent, per_point)
        edge = CastEdge(
            parts=(EdgePart(affinity=winner, power=power),),
            target_affinity=loser,
            target_is_wound=is_wound,
            worth_by_affinity={winner.pk: worth},
            target_skill_rank=rank,
        )
        for line in edge_lines(edge=edge, config=config):
            self.assertGreater(line.amount, 0)
        self.assertGreaterEqual(edge_percent_kept(config, rank), 0)

    @given(power_a=powers, power_b=powers, worth=worths)
    @example(power_a=10, power_b=8, worth=120)
    def test_each_part_takes_its_own_edge(self, power_a: int, power_b: int, worth: int) -> None:
        """Rule 27, the approved demo's first screen: an Abyssal part of power 10 against a
        Primal target at a 25 percent edge and a worth of 120 gains 3, and the Primal part gains
        nothing. Against a Celestial target the Primal part gains it instead."""
        abyssal_part = EdgePart(affinity=self.abyssal, power=power_a)
        primal_part = EdgePart(affinity=self.primal, power=power_b)
        worth_by = {self.abyssal.pk: worth, self.primal.pk: worth}
        against_primal = edge_lines(
            edge=CastEdge(
                parts=(abyssal_part, primal_part),
                target_affinity=self.primal,
                worth_by_affinity=worth_by,
            ),
            config=_config(),
        )
        self.assertEqual(
            [line.amount for line in against_primal],
            [power_a * EDGE_PERCENT * worth // 10_000]
            if power_a * EDGE_PERCENT * worth >= 10_000
            else [],
        )
        against_celestial = edge_lines(
            edge=CastEdge(
                parts=(abyssal_part, primal_part),
                target_affinity=self.celestial,
                worth_by_affinity=worth_by,
            ),
            config=_config(),
        )
        self.assertEqual(
            sum(line.amount for line in against_celestial), power_b * EDGE_PERCENT * worth // 10_000
        )

    def test_the_demo_edge_reads_three(self) -> None:
        """The approved demo: 10 power x (25% edge x worth 120%) = 30%, which adds 3."""
        edge = CastEdge(
            parts=(
                EdgePart(affinity=self.abyssal, power=10),
                EdgePart(affinity=self.primal, power=8),
            ),
            target_affinity=self.primal,
            worth_by_affinity={self.abyssal.pk: 120},
        )
        (line,) = edge_lines(edge=edge, config=_config())
        self.assertEqual(line.amount, 3)


class HealEdgeProperties(_Affinities):
    """A heal reads the wound's affinity, never the patient's."""

    @given(healer=affinity_index, wound=st.none() | affinity_index, patient=affinity_index)
    def test_a_heal_reads_the_wound_not_the_patient(
        self, healer: int, wound: int | None, patient: int
    ) -> None:
        """Rule 28: whatever affinity the patient has, the edge is the healer part's edge over
        the wound's source affinity. A wound with no source (steel) reads +0."""
        AuraPowerConfigFactory(pk=1, affinity_edge_percent=EDGE_PERCENT)
        healer_affinity = self.affinities[healer]
        patient_sheet = CharacterSheetFactory()
        aura_kwargs = {"celestial": Decimal(0), "primal": Decimal(0), "abyssal": Decimal(0)}
        aura_kwargs[("celestial", "primal", "abyssal")[patient]] = Decimal(100)
        CharacterAuraFactory(character=patient_sheet, **aura_kwargs)
        wound_affinity = None if wound is None else self.affinities[wound]
        ctx = PowerTermContext(
            sheet=CharacterSheetFactory(),
            technique=None,
            applicable_threads=[],
            target_sheet=patient_sheet,
            edge_parts=(EdgePart(affinity=healer_affinity, power=40),),
            edge_target_affinity=wound_affinity,
            edge_target_is_wound=True,
        )
        expected = (
            40 * EDGE_PERCENT // 100
            if wound_affinity is not None and self._beats(healer_affinity, wound_affinity)
            else 0
        )
        self.assertEqual(affinity_edge_term(ctx), expected)


class DefenceEdgeProperties(_Affinities):
    """The edge a defence roll carries, read from her aura."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ModifierLevelBaseline.objects.create(
            lane=ModifierLane.CHECK, level=1, baseline=ONE_LEVEL_POINTS
        )
        cls.skills = []
        for affinity, name in zip(
            cls.affinities, ("Edge Heroism", "Edge Reflection", "Edge Villainy"), strict=True
        ):
            skill = MagicSkillFactory(name=name)
            affinity.skill = skill
            affinity.save()
            cls.skills.append(skill)
        Affinity.objects.clear_cache()

    def _defender(self, affinity: int, rank: int):
        sheet = CharacterSheetFactory()
        kwargs = {"celestial": Decimal(0), "primal": Decimal(0), "abyssal": Decimal(0)}
        kwargs[("celestial", "primal", "abyssal")[affinity]] = Decimal(100)
        CharacterAuraFactory(character=sheet, **kwargs)
        if rank:
            set_skill_trait(sheet, self.skills[affinity], rank, "test")
        return sheet

    @given(
        defender=affinity_index,
        attacker=affinity_index,
        rank=st.integers(0, 60),
        per_point=st.integers(0, 100),
    )
    def test_her_skill_only_shrinks_their_edge(
        self, defender: int, attacker: int, rank: int, per_point: int
    ) -> None:
        """Rules 41 and 42: her edge over the attacker is a bonus whatever her skill; the
        attacker's edge over her is never above zero and never turns into a bonus however
        high her skill; an attacker neither beats nor is beaten by gives nothing."""
        AuraPowerConfigFactory(pk=1)
        config = AuraPowerConfig.objects.get(pk=1)
        config.affinity_edge_percent = EDGE_PERCENT
        config.edge_mitigation_percent_per_skill_point = per_point
        config.save()
        hers, theirs = self.affinities[defender], self.affinities[attacker]
        opponent = CombatOpponent(affinity=theirs, objectdb=None)
        modifier = defence_edge_modifier(self._defender(defender, rank), opponent)
        if self._beats(hers, theirs):
            self.assertIsNotNone(modifier)
            self.assertGreater(modifier.value, 0)
        elif self._beats(theirs, hers):
            self.assertTrue(modifier is None or modifier.value < 0)
            shrunk = ONE_LEVEL_POINTS * EDGE_PERCENT * edge_percent_kept(config, rank) // 10_000
            self.assertEqual(0 if modifier is None else -modifier.value, shrunk)
        else:
            self.assertIsNone(modifier)

    def test_an_opponent_with_no_affinity_gives_no_edge_either_way(self) -> None:
        """Review Focus 5: an NPC with no authored affinity and no sheet gets no edge."""
        AuraPowerConfigFactory(pk=1)
        modifier = defence_edge_modifier(
            self._defender(0, 0), CombatOpponent(affinity=None, objectdb=None)
        )
        self.assertIsNone(modifier)

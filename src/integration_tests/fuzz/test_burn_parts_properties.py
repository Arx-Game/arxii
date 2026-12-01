"""Fuzz: a burn is a list of parts, one per resonance, as properties (#5347).

The maintainer's rules, from the issue:

    7. "One ceiling per cast, however many resonances she burns. The ceiling is shared
    between the parts in proportion to what she asked of each."

    8. "A part is capped by what is left of its own resonance once the pull is paid. A
    resonance with nothing left reaches nothing, and the other parts still burn."

    10. "Any resonance she holds may burn into a cast. It need not be one that pays for a
    thread she pulled."

``resolve_burn`` caps each part by its own balance, shares one ceiling between the parts in
proportion to what each asked, and rolls one strain check. Every check here is forced to the
tier that reaches all of what was capped (``reach_percent`` 100), so the properties read the
caps and the shares and not the dice.
"""

from __future__ import annotations

from collections.abc import Sequence

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.models import StrainBurnReach
from world.combat.services.encounter.config import get_strain_config
from world.magic.factories import (
    CharacterResonanceFactory,
    ResonanceFactory,
    ensure_conversion_pairs,
)
from world.magic.models import Resonance
from world.magic.services.burn import burn_ceiling, resolve_burn
from world.magic.types.burn import BurnPartRequest, BurnResult
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.services import ensure_canonical_check_outcome

RESONANCE_COUNT = 3
intensities = st.integers(0, 200)
balances = st.integers(0, 60)
asks = st.integers(0, 60)
balance_lists = st.lists(balances, min_size=RESONANCE_COUNT, max_size=RESONANCE_COUNT)
ask_lists = st.lists(asks, min_size=RESONANCE_COUNT, max_size=RESONANCE_COUNT)


class BurnPartsTests(HypothesisTestCase):
    """One ceiling, one roll and each part's own balance decide what a burn reaches."""

    @classmethod
    def setUpTestData(cls) -> None:
        CheckSystemSetupFactory.create()
        cls.celestial, cls.primal, cls.abyssal = ensure_conversion_pairs()
        cls.resonances = [
            ResonanceFactory(name=f"Burn part {index}", affinity=cls.primal)
            for index in range(RESONANCE_COUNT)
        ]
        check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check, trait=StatTraitFactory(), weight=1)
        config = get_strain_config()
        config.strain_check_type = check
        config.save()
        cls.reaches_all = ensure_canonical_check_outcome("Success")
        StrainBurnReach.objects.create(outcome_tier=cls.reaches_all, reach_percent=100)

    def _sheet(self, held: Sequence[int]) -> CharacterSheet:
        """A character holding ``held[i]`` of the i-th resonance."""
        sheet = CharacterSheetFactory()
        for resonance, balance in zip(self.resonances, held, strict=True):
            CharacterResonanceFactory(
                character_sheet=sheet,
                resonance=resonance,
                balance=balance,
                lifetime_earned=balance,
            )
        return sheet

    def _burn(
        self,
        sheet: CharacterSheet,
        asked: Sequence[int],
        intensity: int,
        pull_costs: dict[int, int] | None = None,
        resonances: Sequence[Resonance] | None = None,
    ) -> BurnResult:
        parts = [
            BurnPartRequest(resonance=resonance, points=points)
            for resonance, points in zip(resonances or self.resonances, asked, strict=False)
        ]
        with force_every_check_outcome(self.reaches_all):
            return resolve_burn(
                sheet=sheet,
                parts=parts,
                runtime_intensity=intensity,
                pull_costs=pull_costs or {},
            )

    @settings(max_examples=25, deadline=None)
    @given(held=balance_lists, asked=ask_lists, intensity=intensities)
    def test_one_ceiling_covers_every_part(
        self, held: list[int], asked: list[int], intensity: int
    ) -> None:
        """Rule 7: however many resonances she burns, they share one ceiling."""
        result = self._burn(self._sheet(held), asked, intensity)

        ceiling = burn_ceiling(intensity, get_strain_config())
        assert result.ceiling == ceiling
        assert sum(part.reached for part in result.parts) <= ceiling
        for part, balance, ask in zip(result.parts, held, asked, strict=True):
            assert part.reached <= min(balance, ask)

    @settings(max_examples=25, deadline=None)
    @given(held=balance_lists, asked=ask_lists, intensity=intensities)
    def test_each_part_is_capped_by_its_balance(
        self, held: list[int], asked: list[int], intensity: int
    ) -> None:
        """Rule 8: a resonance with nothing left once the pull is paid reaches nothing, and
        the other parts still burn."""
        sheet = self._sheet(held)
        spent_first = {self.resonances[0].pk: held[0]}

        result = self._burn(sheet, asked, intensity, pull_costs=spent_first)

        first, *others = result.parts
        assert first.reached == 0
        alone = self._burn(
            sheet, asked[1:], intensity, resonances=self.resonances[1:], pull_costs=spent_first
        )
        assert [part.reached for part in others] == [part.reached for part in alone.parts]

    @settings(max_examples=25, deadline=None)
    @given(
        held=st.lists(st.integers(60, 100), min_size=RESONANCE_COUNT, max_size=RESONANCE_COUNT),
        asked=st.lists(st.integers(1, 60), min_size=RESONANCE_COUNT, max_size=RESONANCE_COUNT),
        intensity=st.integers(0, 60),
    )
    def test_shares_follow_the_asked_proportion(
        self, held: list[int], asked: list[int], intensity: int
    ) -> None:
        """Rule 7: the ceiling is shared in proportion to what she asked of each part, to
        within one point of rounding, and all of it is shared out when she asked for more."""
        result = self._burn(self._sheet(held), asked, intensity)

        ceiling = burn_ceiling(intensity, get_strain_config())
        total = sum(asked)
        if total <= ceiling:
            assert [part.reached for part in result.parts] == asked
            return
        assert sum(part.reached for part in result.parts) == ceiling
        for part, ask in zip(result.parts, asked, strict=True):
            assert abs(part.reached * total - ask * ceiling) <= total

    @settings(max_examples=25, deadline=None)
    @given(held=balance_lists, intensity=intensities)
    def test_any_held_resonance_may_burn(self, held: list[int], intensity: int) -> None:
        """Rule 10: a resonance that pays for no thread is burned like any other, and is
        refused only by its own balance and the one ceiling."""
        result = self._burn(self._sheet(held), [60] * RESONANCE_COUNT, intensity, pull_costs={})

        ceiling = burn_ceiling(intensity, get_strain_config())
        assert sum(part.reached for part in result.parts) == min(
            ceiling, sum(min(balance, 60) for balance in held)
        )

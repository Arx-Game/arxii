"""Fuzz: the safe amount of the Abyss in a cast, and the surplus past it, as properties (#5347).

The maintainer's rules, from the issue:

    8. "define how much resonance is -safe- for a thread/cast based on a character's control
    ... allow people to pour in more resonance than is safe for a pull/cast, in exchange for
    higher tier pull bonuses/+power/+intensity."

    9. "Maybe the safe amount being modified by skill would be redundant if we derive it from
    the worth roll as well. so I agree with the reviewer."

    11. The surplus is "higher than 0, in the case of a room's affinity fucking with you, or
    higher than your thread's usual proportions in the case of an abyssal in the throes of
    corruption, or higher than its proportion in the case of someone deliberately trying to
    gain more power." The thread's usual share is the Abyss's share of everything imbued into
    that thread.

    17. "Well, it'd cost resonance, right? That's probably enough for non-lethal."

    13. "We want to make it a trickle, not convert everything at once."

``safe_amount`` reads a caster's pulled threads and a burn already resolved, so each example
builds a thread holding some Abyss and some Primal, and a ``BurnResult`` of two parts. The
shared catalog lives once in ``setUpTestData`` (a Hypothesis test's own ``setUp`` runs outside
any transaction, so it would leak rows between examples).
"""

from __future__ import annotations

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.combat.services.encounter.config import get_strain_config
from world.magic.factories import (
    ResonanceFactory,
    ThreadFactory,
    ThreadResonanceFactory,
    ensure_conversion_pairs,
)
from world.magic.models import Affinity, Thread
from world.magic.services.surplus import infection_points, safe_amount, safe_points
from world.magic.types.burn import BurnPartResult, BurnResult, BurnValuation
from world.skills.factories import MagicSkillFactory
from world.traits.factories import CharacterTraitValueFactory

amounts = st.integers(0, 60)
points = st.integers(0, 60)
stats = st.integers(0, 40)


def _part(resonance, reached: int) -> BurnPartResult:
    """A part that reached ``reached`` of ``resonance``, valued at face (no hasty fall)."""
    return BurnPartResult(
        resonance=resonance,
        requested=reached,
        capped=reached,
        reached=reached,
        valuation=BurnValuation(
            points=reached, valued_points=reached, strain_units=reached, hasty_fall=False
        ),
    )


class SafeAmountProperties(HypothesisTestCase):
    """Rules 8, 9, 11 and 17: what is safe, what is past it, and where a fight waives it."""

    @classmethod
    def setUpTestData(cls) -> None:
        Affinity.objects.clear_cache()
        cls.celestial, cls.primal, cls.abyssal = ensure_conversion_pairs()
        cls.abyss_resonance = ResonanceFactory(name="Safe amount abyss", affinity=cls.abyssal)
        cls.primal_resonance = ResonanceFactory(name="Safe amount primal", affinity=cls.primal)
        cls.skill = MagicSkillFactory(name="Safe amount skill")
        cls.abyssal.skill = cls.skill
        cls.abyssal.save()
        Affinity.objects.clear_cache()

    def _caster(self, abyss_in: int, primal_in: int) -> tuple[CharacterSheet, Thread]:
        """A caster with one pulled thread imbued with ``abyss_in`` and ``primal_in``."""
        sheet = CharacterSheetFactory()
        thread = ThreadFactory(owner=sheet, resonance=self.primal_resonance)
        ThreadResonanceFactory(thread=thread, resonance=self.primal_resonance, amount=primal_in)
        ThreadResonanceFactory(thread=thread, resonance=self.abyss_resonance, amount=abyss_in)
        return sheet, thread

    def _burn(self, abyss: int, primal: int) -> BurnResult:
        return BurnResult(
            parts=(_part(self.primal_resonance, primal), _part(self.abyss_resonance, abyss)),
            ceiling=abyss + primal,
            capped=abyss + primal,
            reach_percent=100,
        )

    @settings(max_examples=25, deadline=None)
    @given(
        abyss_in=amounts,
        primal_in=amounts,
        abyss=points,
        primal=points,
        control=stats,
        intensity=stats,
    )
    @example(abyss_in=2, primal_in=8, abyss=7, primal=3, control=12, intensity=10)
    def test_safe_is_thread_share_of_reached_plus_spare_control(  # noqa: PLR0913
        self,
        abyss_in: int,
        primal_in: int,
        abyss: int,
        primal: int,
        control: int,
        intensity: int,
    ) -> None:
        """Rules 8 and 11: safe is the Abyss's share of the pulled thread times what she
        reached, plus one safe point for each point of control over intensity, and the
        surplus is the Abyss reached past that.

        The walkthrough: a thread holding 8 Primal and 2 Abyssal is 20 percent Abyssal, she
        reached 10 and 7 of them are Abyssal, control 12 against intensity 10, so safe is
        2 + 2 = 4 and the surplus is 3.
        """
        sheet, thread = self._caster(abyss_in, primal_in)

        result = safe_amount(
            sheet=sheet,
            threads=[thread],
            burn=self._burn(abyss, primal),
            control=control,
            intensity=intensity,
            waived=False,
        )

        total = abyss_in + primal_in
        per_point = get_strain_config().safe_burn_per_spare_control
        spare = max(control - intensity, 0)
        share_part = abyss_in * (abyss + primal) // total if total else 0
        assert result.safe == share_part + spare * per_point
        assert result.abyss_reached == abyss
        assert result.surplus == max(0, abyss - result.safe)
        assert result.spare_control == spare
        if (abyss_in, primal_in, abyss, primal, control, intensity) == (2, 8, 7, 3, 12, 10):
            assert (result.safe, result.surplus) == (4, 3)

    @settings(max_examples=25, deadline=None)
    @given(skill_value=st.integers(0, 50), abyss=points, control=stats, intensity=stats)
    def test_skill_never_moves_the_safe_amount(
        self, skill_value: int, abyss: int, control: int, intensity: int
    ) -> None:
        """Rule 9: her affinity skill does not raise the safe amount, because it already
        counts in the worth roll. A caster with any value in the Abyss's skill has the safe
        amount of one with none."""
        plain, plain_thread = self._caster(2, 8)
        skilled, skilled_thread = self._caster(2, 8)
        CharacterTraitValueFactory(character=skilled, trait=self.skill, value=skill_value)
        burn = self._burn(abyss, 3)

        def read(sheet: CharacterSheet, thread: Thread):
            return safe_amount(
                sheet=sheet,
                threads=[thread],
                burn=burn,
                control=control,
                intensity=intensity,
                waived=False,
            )

        assert read(skilled, skilled_thread) == read(plain, plain_thread)

    @settings(max_examples=25, deadline=None)
    @given(abyss=points, control=stats, intensity=stats)
    def test_waived_has_no_surplus(self, abyss: int, control: int, intensity: int) -> None:
        """Rule 17: in a fight nobody can die in, pouring in more costs only the resonance:
        a waived cast has no surplus however much Abyss it burned."""
        sheet, thread = self._caster(0, 10)

        result = safe_amount(
            sheet=sheet,
            threads=[thread],
            burn=self._burn(abyss, 0),
            control=control,
            intensity=intensity,
            waived=True,
        )

        assert result.surplus == 0
        assert result.waived

    @given(
        abyssal_in_threads=amounts,
        total_in_threads=st.integers(1, 120),
        reached=points,
        spare=stats,
    )
    def test_safe_points_never_pass_what_was_reached_by_share(
        self, abyssal_in_threads: int, total_in_threads: int, reached: int, spare: int
    ) -> None:
        """Rule 11: a thread's usual share can never make more than the points reached
        safe. With no spare control, safe is at most the reached points, whatever the
        thread holds (an all-Abyss thread makes all of it safe, never more)."""
        abyssal = min(abyssal_in_threads, total_in_threads)
        safe = safe_points(
            abyssal_in_threads=abyssal,
            total_in_threads=total_in_threads,
            reached=reached,
            spare=0,
        )
        assert 0 <= safe <= reached
        assert (
            safe_points(
                abyssal_in_threads=abyssal,
                total_in_threads=total_in_threads,
                reached=reached,
                spare=spare,
            )
            == safe + spare
        )

    @given(surplus=st.integers(0, 100), percent=st.integers(0, 100))
    @example(surplus=3, percent=70)
    def test_infection_moves_at_least_one_point(self, surplus: int, percent: int) -> None:
        """Rule 13: an infection row moves ``floor(surplus x percent / 100)`` points and
        always at least one, so a trickle is never none. A surplus of 3 at 70 percent moves 2."""
        moved = infection_points(surplus, percent)

        assert moved >= 1
        assert moved == max(1, surplus * percent // 100)
        if (surplus, percent) == (3, 70):
            assert moved == 2


class PlaceForcedBurnProperties(HypothesisTestCase):
    """Rule 11 and the owner's rulings of 2026-11-30 on what a place forces into a cast.

    Rule 11: the surplus is "higher than 0, in the case of a room's affinity fucking with you".
    The ruling on two forced shares: "logically it should probably be cumulative ... One of our
    Evil Gals who is deep into Abyssal corruption also going to a deeply Abyssal place is
    probably gonna really be struggling."
    """

    @classmethod
    def setUpTestData(cls) -> None:
        Affinity.objects.clear_cache()
        cls.celestial, cls.primal, cls.abyssal = ensure_conversion_pairs()
        cls.abyss_resonance = ResonanceFactory(name="Forced place abyss", affinity=cls.abyssal)
        cls.primal_resonance = ResonanceFactory(name="Forced place primal", affinity=cls.primal)

    @settings(max_examples=25, deadline=None)
    @given(own=points, place=st.integers(1, 60), control=stats, intensity=stats)
    @example(own=0, place=5, control=40, intensity=0)
    def test_a_place_part_is_all_past_the_safe_amount(
        self, own: int, place: int, control: int, intensity: int
    ) -> None:
        """Whatever her control spares, every Abyssal point a place forced is surplus."""
        from dataclasses import replace

        sheet = CharacterSheetFactory()
        place_part = replace(_part(self.abyss_resonance, place), from_place=True)
        burn = BurnResult(
            parts=(_part(self.abyss_resonance, own), place_part),
            ceiling=own + place,
            capped=own + place,
            reach_percent=100,
        )
        amount = safe_amount(
            sheet=sheet,
            threads=(),
            burn=burn,
            control=control,
            intensity=intensity,
            waived=False,
        )
        self.assertGreaterEqual(amount.surplus, place)

    @given(place=st.integers(0, 60), compelled=st.integers(0, 60), same=st.booleans())
    @example(place=5, compelled=4, same=True)
    def test_a_place_and_a_compulsion_force_their_shares_together(
        self, place: int, compelled: int, same: bool
    ) -> None:
        """The two forced shares add: the cast takes the place's points plus the Compulsion's,
        the place's as its own part supplied by the place, and one line per resonance."""
        from world.magic.services.forced_burn import (
            ForcedBurn,
            forced_lines,
            forcing,
            with_forced_part,
        )

        compelled_resonance = self.abyss_resonance if same else self.primal_resonance

        def forced(resonance, amount: int, *, from_place: bool) -> ForcedBurn:
            return ForcedBurn(
                resonance=resonance,
                points=amount,
                check_result=None,  # type: ignore[arg-type]  # the roll is not read here
                band=None,
                line="",
                from_place=from_place,
            )

        rows = forcing(
            forced(self.abyss_resonance, place, from_place=True),
            forced(compelled_resonance, compelled, from_place=False),
        )
        parts = with_forced_part((), rows)

        self.assertEqual(sum(part.points for part in parts), place + compelled)
        self.assertEqual(sum(part.points for part in parts if part.from_place), place)
        expected_lines = len({row.resonance.pk for row in rows})
        self.assertEqual(len(forced_lines(rows)), expected_lines)

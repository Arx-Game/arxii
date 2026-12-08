"""Fuzz: how much of a wound a heal can still reach (#5436).

The approved spec's rule, in its own words: a wound can be healed up to 75 percent of its size.
That share holds through the round after the wound landed, then falls 5 percentage points each
round, and never goes below 0. A fight that ends freezes the share at the fight's last round,
so it never grows back. What a healer can still mend is that share of the wound's size, less
what has already been mended, and never more.

The oracle counts in twentieths of a wound (75 percent is 15 of them, a 5 point step is one),
so it shares no arithmetic with the code's ``Decimal`` fraction.

The same module states the other end of the rule: damage taken out of a fight, or by a body with
no sheet, makes no minor wound at all.
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.scenes.constants import RoundStatus
from world.vitals.constants import WoundKind
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import Wound
from world.vitals.services import mend_wound
from world.vitals.wounds import healable_left, record_minor_damage

sizes = st.integers(1, 500)
landed_in = st.integers(1, 12)
fight_rounds = st.integers(1, 30)
fight_states = st.sampled_from(
    [RoundStatus.DECLARING, RoundStatus.RESOLVING, RoundStatus.COMPLETED]
)


def reachable(size: int, landed: int, last_round: int) -> int:
    """The health a wound can ever have mended at the fight's ``last_round``.

    "75 percent of its size, held through the round after it landed, then 5 percentage points
    less per round, never below 0." In twentieths: 15, less one per round past ``landed + 1``.
    """
    rounds_falling = max(0, last_round - landed - 1)
    twentieths = max(0, 15 - rounds_falling)
    return size * twentieths // 20


class TheShareOfAWound(HypothesisTestCase):
    """A wound row in a fight, with the fight at some round."""

    def _wound(self, size: int, landed: int, encounter, mended: int = 0) -> Wound:
        return Wound.objects.create(
            character_sheet=CharacterSheetFactory(),
            kind=WoundKind.MAJOR,
            damage_taken=size,
            health_mended_total=mended,
            created_encounter=encounter,
            created_round=landed,
        )

    @settings(max_examples=60)
    @given(size=sizes, landed=landed_in, round_now=fight_rounds, state=fight_states)
    @example(size=100, landed=1, round_now=1, state=RoundStatus.RESOLVING)
    @example(size=100, landed=1, round_now=2, state=RoundStatus.RESOLVING)
    @example(size=100, landed=1, round_now=3, state=RoundStatus.RESOLVING)
    @example(size=100, landed=1, round_now=30, state=RoundStatus.COMPLETED)
    def test_the_share_is_seventy_five_percent_then_five_points_less_a_round(
        self, size: int, landed: int, round_now: int, state: str
    ) -> None:
        flush_cache()
        fight = CombatEncounterFactory(status=state, round_number=round_now)
        wound = self._wound(size, landed, fight)

        assert healable_left(wound) == reachable(size, landed, round_now)

    @settings(max_examples=40)
    @given(
        size=sizes,
        landed=landed_in,
        last_round=fight_rounds,
        other_round=fight_rounds,
    )
    def test_a_finished_fight_holds_the_share_at_its_last_round(
        self, size: int, landed: int, last_round: int, other_round: int
    ) -> None:
        flush_cache()
        over = CombatEncounterFactory(status=RoundStatus.COMPLETED, round_number=last_round)
        wound = self._wound(size, landed, over)
        # Another fight going on at any round changes nothing about this wound.
        CombatEncounterFactory(status=RoundStatus.RESOLVING, round_number=other_round)

        assert healable_left(wound) == reachable(size, landed, last_round)

    @settings(max_examples=40)
    @given(size=sizes, round_now=fight_rounds)
    def test_a_wound_that_never_landed_in_a_fight_keeps_seventy_five_percent(
        self, size: int, round_now: int
    ) -> None:
        flush_cache()
        CombatEncounterFactory(status=RoundStatus.RESOLVING, round_number=round_now)
        wound = Wound.objects.create(
            character_sheet=CharacterSheetFactory(), kind=WoundKind.MAJOR, damage_taken=size
        )

        assert healable_left(wound) == size * 15 // 20

    @settings(max_examples=60)
    @given(
        size=sizes,
        landed=landed_in,
        round_now=fight_rounds,
        mended_share=st.integers(0, 100),
        offered=st.integers(0, 1000),
    )
    def test_what_is_left_is_the_share_less_what_was_mended_and_a_mend_never_passes_it(
        self, size: int, landed: int, round_now: int, mended_share: int, offered: int
    ) -> None:
        flush_cache()
        fight = CombatEncounterFactory(status=RoundStatus.RESOLVING, round_number=round_now)
        mended = size * mended_share // 100
        wound = self._wound(size, landed, fight, mended=mended)
        vitals = CharacterVitalsFactory(
            character_sheet=wound.character_sheet, health=1, max_health=2000, base_max_health=2000
        )
        share = reachable(size, landed, round_now)

        left = healable_left(wound)
        done = mend_wound(CharacterSheetFactory(), vitals.character_sheet, wound, amount=offered)

        assert left == max(0, share - mended)
        assert left <= share
        assert done == min(offered, left)
        wound.refresh_from_db()
        assert wound.health_mended_total <= max(mended, share)


class DamageThatMakesNoMinorWound(HypothesisTestCase):
    """A minor wound records damage taken in a fight and nowhere else."""

    @settings(max_examples=30)
    @given(amount=st.integers(-20, 500), state=st.sampled_from([None, RoundStatus.COMPLETED]))
    def test_damage_out_of_a_fight_makes_no_minor_wound(
        self, amount: int, state: str | None
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        if state is not None:
            fight = CombatEncounterFactory(status=state, round_number=3)
            CombatParticipantFactory(encounter=fight, character_sheet=sheet)

        assert record_minor_damage(sheet, amount) is None
        assert not Wound.objects.exists()

    @settings(max_examples=20)
    @given(amount=st.integers(-20, 500))
    def test_a_body_with_no_sheet_makes_no_minor_wound(self, amount: int) -> None:
        flush_cache()
        assert record_minor_damage(None, amount) is None
        assert not Wound.objects.exists()

    @settings(max_examples=30)
    @given(amount=st.integers(-20, 0), round_now=fight_rounds)
    def test_damage_of_nothing_or_less_makes_no_minor_wound_even_in_a_fight(
        self, amount: int, round_now: int
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        fight = CombatEncounterFactory(status=RoundStatus.RESOLVING, round_number=round_now)
        CombatParticipantFactory(encounter=fight, character_sheet=sheet)

        assert record_minor_damage(sheet, amount) is None
        assert not Wound.objects.exists()

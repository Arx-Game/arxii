"""Fuzz: how much health a character can have, and what slow harm can take (#520, #1256, #2756).

The rules, as the vitals services state them:

    Slow harm: "never to/below the knockout floor, never increasing it ... clamps post-damage
    health strictly above" 20% of maximum. "Returns the health actually removed."
    Maximum health: "if the new max drops below current health, current health is clamped down
    to the new max - the character never gets injured by a recomputation, only un-bolstered. If
    new max is >= current health, current is untouched (no free heal)", and it is never below 0.
    Frailty: "its severity counts accumulated decline", one point of maximum health each. The
    dying floor "is aging_floor_fraction of the character's base max health", 20% as shipped.
    Base maximum: "class stage-rate sum + stamina term + covenant-role armor", where the armor
    is the level times the vow's bonus and a vow counts only while it is engaged.

Every oracle here counts in whole numbers: "above 20% of maximum" is "five times it is more
than maximum".
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassLevelFactory, ClassStageHealthRateFactory
from world.classes.models import PathStage
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.models import ConditionModifierEffect
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantRoleBonusFactory,
    make_engaged_member,
)
from world.fatigue.tests import setup_stat
from world.mechanics.factories import max_health_modifier_target
from world.traits.constants import PrimaryStat
from world.vitals.constants import FRAILTY_CONDITION_NAME, WOUND_DESCRIPTIONS
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.harm.services import apply_clamped_chronic_damage
from world.vitals.models import CharacterVitals
from world.vitals.services import (
    derive_base_max_health,
    frailty_floor_reached,
    get_vitals_consequence_config,
    recompute_max_health,
)

#: The first level of each stage, from ``PathStage``.
FIRST_LEVEL = {
    PathStage.PROSPECT: 1,
    PathStage.POTENTIAL: 3,
    PathStage.PUISSANT: 6,
    PathStage.TRUE: 11,
    PathStage.GRAND: 16,
    PathStage.TRANSCENDENT: 21,
}


def levels_in(stage: PathStage, level: int) -> int:
    """How many of the levels 1 to ``level`` belong to ``stage``."""
    after = [first for first in FIRST_LEVEL.values() if first > FIRST_LEVEL[stage]]
    last = min([level, *(first - 1 for first in after)])
    return max(0, last - FIRST_LEVEL[stage] + 1)


class SlowHarm(HypothesisTestCase):
    """Harm outside a round: a long poison, a lingering wound."""

    @settings(max_examples=80)
    @given(
        maximum=st.integers(1, 500),
        share=st.integers(-20, 100),
        amount=st.integers(-50, 2000),
    )
    @example(maximum=100, share=100, amount=30)
    @example(maximum=100, share=25, amount=1000)
    @example(maximum=100, share=21, amount=1)
    @example(maximum=100, share=10, amount=5)
    @example(maximum=100, share=50, amount=0)
    def test_it_stops_just_above_a_knockout_and_never_heals(
        self, maximum: int, share: int, amount: int
    ) -> None:
        flush_cache()
        before = maximum * share // 100
        vitals = CharacterVitalsFactory(health=before, max_health=maximum)

        removed = apply_clamped_chronic_damage(vitals.character_sheet, amount)

        vitals.refresh_from_db()
        assert removed == before - vitals.health
        assert removed >= 0
        if amount <= 0:
            assert removed == 0
        elif 5 * (before - amount) > maximum:
            assert removed == amount
        elif removed:
            # As far down as it goes: one point less would be the knockout band.
            assert 5 * vitals.health > maximum >= 5 * (vitals.health - 1)
        else:
            assert 5 * (before - 1) <= maximum


class MaximumHealth(HypothesisTestCase):
    """Maximum health after threads and old age, and what it does to current health."""

    @settings(max_examples=60)
    @given(
        base=st.integers(1, 400),
        threads=st.integers(0, 60),
        frailty=st.integers(0, 450),
        share=st.integers(0, 150),
    )
    @example(base=100, threads=0, frailty=0, share=100)
    @example(base=100, threads=0, frailty=15, share=100)
    @example(base=100, threads=0, frailty=79, share=100)
    @example(base=100, threads=0, frailty=80, share=100)
    @example(base=100, threads=10, frailty=0, share=40)
    def test_it_follows_the_base_threads_and_frailty_and_never_heals_or_hurts(
        self, base: int, threads: int, frailty: int, share: int
    ) -> None:
        flush_cache()
        before = base * share // 100
        vitals = CharacterVitalsFactory(base_max_health=base, max_health=base, health=before)
        sheet = vitals.character_sheet
        old_age = ConditionTemplateFactory(name=FRAILTY_CONDITION_NAME)
        ConditionModifierEffect.objects.create(
            condition=old_age,
            modifier_target=max_health_modifier_target(),
            value=-1,
            scales_with_severity=True,
        )
        if frailty:
            ConditionInstanceFactory(target=sheet.character, condition=old_age, severity=frailty)

        returned = recompute_max_health(sheet, thread_addend=threads)

        vitals.refresh_from_db()
        expected = max(0, base + threads - frailty)
        assert returned == vitals.max_health == expected
        assert vitals.health == min(before, expected)
        assert frailty_floor_reached(sheet) == (5 * expected <= base)

    def test_a_sheet_with_no_vitals_has_none_and_reaches_no_floor(self) -> None:
        sheet = CharacterSheetFactory()

        assert recompute_max_health(sheet, thread_addend=5) == 0
        assert not frailty_floor_reached(sheet)

    @settings(max_examples=40)
    @given(
        level=st.integers(1, 24),
        rates=st.lists(st.integers(0, 30), min_size=6, max_size=6),
        stamina=st.integers(0, 50),
        weight=st.integers(0, 6),
        vow=st.sampled_from(["none", "engaged", "not engaged"]),
        armor=st.integers(1, 9),
        threads=st.integers(0, 20),
    )
    @example(
        level=4, rates=[10, 15, 0, 0, 0, 0], stamina=6, weight=3, vow="none", armor=4, threads=5
    )
    @example(
        level=5, rates=[0, 0, 0, 0, 0, 0], stamina=0, weight=0, vow="engaged", armor=4, threads=0
    )
    def test_the_base_is_the_class_the_stamina_and_the_engaged_vow(  # noqa: PLR0913
        self,
        level: int,
        rates: list[int],
        stamina: int,
        weight: int,
        vow: str,
        armor: int,
        threads: int,
    ) -> None:
        flush_cache()
        config = get_vitals_consequence_config()
        config.stamina_to_health_weight = weight
        config.save(update_fields=["stamina_to_health_weight"])
        vitals = CharacterVitalsFactory(base_max_health=None, max_health=0, health=0)
        sheet = vitals.character_sheet
        held = CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
        for stage, rate in zip(PathStage, rates, strict=True):
            ClassStageHealthRateFactory(
                character_class=held.character_class, stage=stage, health_per_level=rate
            )
        setup_stat(sheet.character, PrimaryStat.STAMINA, stamina)
        if vow != "none":
            if vow == "engaged":
                membership = make_engaged_member(character_sheet=sheet)
            else:
                membership = CharacterCovenantRoleFactory(character_sheet=sheet, engaged=False)
            CovenantRoleBonusFactory(
                covenant_role=membership.covenant_role,
                modifier_target=max_health_modifier_target(),
                bonus_per_level=armor,
            )

        base = (
            sum(
                rate * levels_in(stage, level) for stage, rate in zip(PathStage, rates, strict=True)
            )
            + stamina * weight
            + (level * armor if vow == "engaged" else 0)
        )
        assert derive_base_max_health(sheet) == base
        assert recompute_max_health(sheet, thread_addend=threads) == base + threads

    @settings(max_examples=20)
    @given(stamina=st.integers(0, 50), weight=st.integers(0, 6))
    def test_with_no_class_the_base_is_the_stamina_alone(self, stamina: int, weight: int) -> None:
        flush_cache()
        config = get_vitals_consequence_config()
        config.stamina_to_health_weight = weight
        config.save(update_fields=["stamina_to_health_weight"])
        sheet = CharacterSheetFactory()
        setup_stat(sheet.character, PrimaryStat.STAMINA, stamina)

        assert derive_base_max_health(sheet) == stamina * weight


class HowHurtSheLooks(HypothesisTestCase):
    """The words for a wound, "from healthiest to worst"; no database, an unsaved row."""

    @given(health=st.integers(-300, 300), maximum=st.integers(0, 300))
    @example(health=0, maximum=0)
    @example(health=-5, maximum=100)
    def test_the_share_of_health_is_never_below_none(self, health: int, maximum: int) -> None:
        share = CharacterVitals(health=health, max_health=maximum).health_percentage

        if maximum == 0 or health <= 0:
            assert share == 0
        else:
            assert round(share * maximum) == health

    @given(
        row=st.integers(0, len(WOUND_DESCRIPTIONS) - 1),
        tens=st.integers(1, 40),
        short_by=st.integers(1, 400),
    )
    def test_each_row_begins_at_its_share_and_a_worse_row_follows(
        self, row: int, tens: int, short_by: int
    ) -> None:
        maximum = tens * 10
        threshold, words = WOUND_DESCRIPTIONS[row]
        at_threshold = round(threshold * maximum)
        ordered = [text for _share, text in WOUND_DESCRIPTIONS]

        exactly = CharacterVitals(health=at_threshold, max_health=maximum)
        below = CharacterVitals(health=at_threshold - short_by, max_health=maximum)

        assert exactly.wound_description == words
        if row == len(ordered) - 1:
            assert below.wound_description == words
        else:
            assert ordered.index(below.wound_description) > row

    @given(maximum=st.integers(1, 400))
    def test_whole_is_the_first_row_and_nothing_left_is_the_last(self, maximum: int) -> None:
        whole = CharacterVitals(health=maximum, max_health=maximum)
        half = CharacterVitals(health=maximum, max_health=2 * maximum)
        spent = CharacterVitals(health=0, max_health=maximum)

        assert whole.wound_description == "healthy appearance"
        assert half.wound_description == "seriously wounded"
        assert spent.wound_description == "incapacitated"

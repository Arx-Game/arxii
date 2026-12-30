"""Fuzz: what a pool can hold, what an action adds to it, and when it breaks you (#5697).

The rules come from ``docs/systems/fatigue.md`` and the docstrings it points to in
``world.fatigue.services`` and ``world.fatigue.constants``:

    Capacity: "endurance stat points x stat_multiplier + willpower points x
        willpower_multiplier + the FATIGUE_LEVEL_BONUS lane's baseline at the character's
        level + the pool's capacity lever (never below 0 in total)". "A stat's points are its
        stored value divided by 10, rounded down." The row ships at 10 and 3. "A capacity read
        never reads or creates a FatiguePool."
    Zones: "Fresh under 41 percent of capacity, Strained under 61, Tired under 81,
        Overexerted under 100, Exhausted at 100 and above", at 0, -1, -2, -3 and -4 to a check.
    Cost: "base_cost times the effort multiplier, at least 1, then scaled by
        fatigue_cost_percent, and never below 1". Very low effort is a tenth, low a half,
        medium the whole, high twice and extreme three and a half times.
    Collapse risk: "VERY_LOW / LOW: never collapses. MEDIUM: collapses only when EXHAUSTED.
        HIGH / EXTREME: collapses when OVEREXERTED or EXHAUSTED."
    Collapse: an endurance check, and if it fails a willpower check. "On a failed endurance
        check the strain ... is applied to health ... regardless of the power-through outcome."
    Casting: "Fatigue = effective_anima_cost * base_ratio // 100", at 25 percent; an immune
        cast skips the collapse check.
    Recovery: ``recovered_fatigue`` "scales the amount by 100 + percent percent, drops a part
        of a point, and holds the result between 0 and what the pool holds"; a card's percent
        and a condition's add (ruling 66).
    Present: "every other character in the room that has a sheet and is being played by
        someone at that moment. An NPC a GM is playing counts." A cover story's card is not read.

Rolls are forced: these are the rules around the two checks, not the dice.
"""

from __future__ import annotations

from fractions import Fraction
from math import floor

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.constants import ActionCategory
from core.table_cache import forget_all_table_reads
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.combat.factories import StrainConfigFactory
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionTemplateFactory,
)
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import SocialFatiguePresenceRule
from world.fatigue.action_pipeline import execute_action_with_fatigue
from world.fatigue.constants import EffortLevel, FatigueZone
from world.fatigue.models import FatigueConfig, FatiguePool
from world.fatigue.services import (
    apply_fatigue,
    apply_technique_fatigue,
    fatigue_cost_for,
    get_fatigue_capacities,
    get_fatigue_penalty,
    get_fatigue_percentage,
    get_fatigue_zone,
    get_fatigue_zone_readonly,
    get_full_status,
    others_present,
    recovered_fatigue,
    regain_fatigue,
    should_check_collapse,
    wipe_fatigue,
)
from world.fatigue.tests import setup_stat
from world.mechanics.constants import (
    FATIGUE_CAPACITY_CATEGORY_NAME,
    FATIGUE_COST_CATEGORY_NAME,
    FATIGUE_COST_TARGET_NAME,
    FATIGUE_REGAIN_CATEGORY_NAME,
)
from world.mechanics.test_helpers import grant_lever, lever_target
from world.quirks.tests.roll_setup import make_player, make_room, outcome_tiers
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory, RosterEntryFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.models import TraitCategory
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import CharacterVitals
from world.vitals.services import tick_round_for_targets

PHYSICAL, SOCIAL, MENTAL = ActionCategory.PHYSICAL, ActionCategory.SOCIAL, ActionCategory.MENTAL
POOLS = (PHYSICAL, SOCIAL, MENTAL)

#: Each zone with the first percent of capacity past it, and what it costs a level 1 character's
#: check: 10 to 40 percent of the 18 points from level 1 down (#6099).
ZONES = (
    (FatigueZone.FRESH, 41, 0),
    (FatigueZone.STRAINED, 61, -2),
    (FatigueZone.TIRED, 81, -4),
    (FatigueZone.OVEREXERTED, 100, -5),
    (FatigueZone.EXHAUSTED, None, -7),
)
#: What each effort adds at level 1: 18 points lie below it and 8 above.
EFFORT_POINTS = {
    EffortLevel.VERY_LOW: -5,
    EffortLevel.LOW: -2,
    EffortLevel.MEDIUM: 0,
    EffortLevel.HIGH: 2,
    EffortLevel.EXTREME: 3,
}
EFFORT = {
    EffortLevel.VERY_LOW: Fraction(1, 10),
    EffortLevel.LOW: Fraction(1, 2),
    EffortLevel.MEDIUM: Fraction(1),
    EffortLevel.HIGH: Fraction(2),
    EffortLevel.EXTREME: Fraction(7, 2),
}
#: The zones in which each effort risks collapse.
RISK = {
    EffortLevel.VERY_LOW: set(),
    EffortLevel.LOW: set(),
    EffortLevel.MEDIUM: {FatigueZone.EXHAUSTED},
    EffortLevel.HIGH: {FatigueZone.OVEREXERTED, FatigueZone.EXHAUSTED},
    EffortLevel.EXTREME: {FatigueZone.OVEREXERTED, FatigueZone.EXHAUSTED},
}
CAST_RISK = {FatigueZone.OVEREXERTED, FatigueZone.EXHAUSTED}

#: So much health that no strain here comes near a wound.
HEALTH = 1_000_000

efforts = st.sampled_from(list(EffortLevel))
#: A check is passed above level 0: a Partial Success (0) does not hold her up.
results = st.sampled_from(sorted(CANONICAL_OUTCOME_LEVELS))
pools = st.sampled_from(POOLS)
percents = st.integers(-300, 300)
three = st.tuples(st.integers(0, 150), st.integers(0, 150), st.integers(0, 150))


def zone_and_penalty(current: int, capacity: int) -> tuple[str, int]:
    """The zone sentence, in whole numbers. With no capacity any fatigue is Exhausted."""
    for zone, past, penalty in ZONES:
        if past is None or current * 100 < past * capacity or (not capacity and not current):
            return zone, penalty
    raise AssertionError


def _forget_rolled_back_rows() -> None:
    """Drop the cached rows an earlier example wrote and its rollback took away."""
    for model in (FatiguePool, FatigueConfig, CharacterVitals, ModifierLevelBaseline):
        model.flush_instance_cache(force=True)
    forget_all_table_reads()


def _sheet(stats: tuple[int, int, int] = (0, 0, 0), willpower: int = 0) -> CharacterSheet:
    sheet = CharacterSheetFactory()
    for stat, value, category in (
        ("stamina", stats[0], TraitCategory.PHYSICAL),
        ("composure", stats[1], TraitCategory.SOCIAL),
        ("stability", stats[2], TraitCategory.MENTAL),
        ("willpower", willpower, TraitCategory.META),
    ):
        setup_stat(sheet.character, stat, value, category)
    return sheet


def _tire(sheet: CharacterSheet, pool: str, points: int) -> None:
    FatiguePool.objects.create(character_sheet=sheet, **{f"{pool}_current": points})


def _held(sheet: CharacterSheet) -> dict[str, int]:
    row = FatiguePool.objects.filter(character_sheet=sheet).values_list(
        "physical_current", "social_current", "mental_current"
    )[0]
    return dict(zip(POOLS, row, strict=True))


def _health(sheet: CharacterSheet) -> int:
    return CharacterVitals.objects.filter(character_sheet=sheet).values_list("health", flat=True)[0]


class WhatAPoolHolds(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        stats=three,
        willpower=st.integers(0, 150),
        multipliers=st.none() | st.tuples(st.integers(0, 25), st.integers(0, 10)),
        level_bonus=st.none() | st.integers(0, 40),
        levers=st.tuples(st.integers(-80, 80), st.integers(-80, 80), st.integers(-80, 80)),
    )
    @example(stats=(30, 40, 50), willpower=20, multipliers=None, level_bonus=None, levers=(0, 0, 0))
    @example(stats=(0, 0, 0), willpower=0, multipliers=None, level_bonus=None, levers=(0, 0, 0))
    @example(
        stats=(39, 9, 0), willpower=29, multipliers=(20, 5), level_bonus=7, levers=(20, 0, -80)
    )
    def test_capacity_is_the_sum_the_doc_writes_and_reading_it_makes_no_row(
        self,
        stats: tuple[int, int, int],
        willpower: int,
        multipliers: tuple[int, int] | None,
        level_bonus: int | None,
        levers: tuple[int, int, int],
    ) -> None:
        _forget_rolled_back_rows()
        sheet = _sheet(stats, willpower)
        # With no row authored the shipped terms are read: 10 and 3.
        of_stat, of_willpower = multipliers or (10, 3)
        FatigueConfig.objects.all().delete()
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.FATIGUE_LEVEL_BONUS).delete()
        if multipliers:
            FatigueConfig.objects.create(
                pk=1, stat_multiplier=of_stat, willpower_multiplier=of_willpower
            )
        if level_bonus is not None:
            ModifierLevelBaseline.objects.create(
                lane=ModifierLane.FATIGUE_LEVEL_BONUS, level=1, baseline=level_bonus
            )
        for pool, lever in zip(POOLS, levers, strict=True):
            if lever:
                grant_lever(sheet, FATIGUE_CAPACITY_CATEGORY_NAME, pool, lever)

        expected = {
            pool: max(
                0,
                stat // 10 * of_stat + willpower // 10 * of_willpower + (level_bonus or 0) + lever,
            )
            for pool, stat, lever in zip(POOLS, stats, levers, strict=True)
        }
        assert get_fatigue_capacities(sheet) == expected
        status = get_full_status(sheet, pool=None)
        assert {pool: block["capacity"] for pool, block in status.items()} == expected
        assert {block["current"] for block in status.values()} == {0}
        assert not FatiguePool.objects.filter(character_sheet=sheet).exists()

    @settings(max_examples=30)
    @given(
        pool=pools,
        points=st.integers(0, 15),
        lever=st.integers(-20, 60),
        current=st.integers(0, 220),
    )
    @example(pool=PHYSICAL, points=10, lever=0, current=0)
    @example(pool=PHYSICAL, points=10, lever=0, current=40)
    @example(pool=PHYSICAL, points=10, lever=0, current=41)
    @example(pool=PHYSICAL, points=10, lever=0, current=60)
    @example(pool=PHYSICAL, points=10, lever=0, current=61)
    @example(pool=SOCIAL, points=10, lever=0, current=80)
    @example(pool=SOCIAL, points=10, lever=0, current=81)
    @example(pool=MENTAL, points=10, lever=0, current=99)
    @example(pool=MENTAL, points=10, lever=0, current=100)
    # No capacity: untired is Fresh, any fatigue at all is Exhausted.
    @example(pool=MENTAL, points=0, lever=0, current=0)
    @example(pool=MENTAL, points=0, lever=0, current=5)
    # A card's extra room moves the zone: 20 of 30 is Tired, 20 of 50 is Fresh.
    @example(pool=PHYSICAL, points=3, lever=0, current=20)
    @example(pool=PHYSICAL, points=3, lever=20, current=20)
    @example(pool=PHYSICAL, points=10, lever=0, current=200)
    def test_the_share_of_capacity_used_names_the_zone_the_penalty_and_the_risk(
        self, pool: str, points: int, lever: int, current: int
    ) -> None:
        _forget_rolled_back_rows()
        sheet = _sheet(tuple(points * 10 if each == pool else 0 for each in POOLS))
        if lever:
            grant_lever(sheet, FATIGUE_CAPACITY_CATEGORY_NAME, pool, lever)
        _tire(sheet, pool, current)

        zone, penalty = zone_and_penalty(current, max(0, points * 10 + lever))

        assert get_fatigue_zone(sheet, pool) == zone
        assert get_fatigue_zone_readonly(sheet, pool) == zone
        assert get_fatigue_penalty(sheet, pool) == penalty
        block = get_full_status(sheet, pool=FatiguePool.objects.get(character_sheet=sheet))[pool]
        assert (block["current"], block["zone"]) == (current, zone)
        # The share itself is the bar the player sees: past 100 when over, and full at once
        # for a pool with no room.
        room = max(0, points * 10 + lever)
        share = 100 * current / room if room else 100.0 if current else 0.0
        assert abs(get_fatigue_percentage(sheet, pool) - share) < 0.001
        assert abs(block["percentage"] - share) <= 0.051
        for effort, risky in RISK.items():
            assert should_check_collapse(sheet, pool, effort) == (zone in risky), effort


class WhatAnActionCosts(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        pool=pools,
        base=st.integers(1, 200),
        effort=efforts,
        general=percents,
        levered=pools,
        own=percents,
    )
    @example(pool=PHYSICAL, base=1, effort=EffortLevel.VERY_LOW, general=0, levered=SOCIAL, own=0)
    @example(pool=PHYSICAL, base=10, effort=EffortLevel.EXTREME, general=0, levered=SOCIAL, own=0)
    # A Tireless row pays nine of ten; Shy pays half again, for social fatigue only.
    @example(pool=PHYSICAL, base=10, effort=EffortLevel.MEDIUM, general=-10, levered=SOCIAL, own=50)
    @example(pool=SOCIAL, base=10, effort=EffortLevel.MEDIUM, general=-10, levered=SOCIAL, own=50)
    @example(pool=SOCIAL, base=10, effort=EffortLevel.MEDIUM, general=-100, levered=SOCIAL, own=0)
    @example(pool=PHYSICAL, base=100, effort=EffortLevel.VERY_LOW, general=0, levered=SOCIAL, own=0)
    @example(pool=PHYSICAL, base=10, effort=EffortLevel.LOW, general=0, levered=SOCIAL, own=0)
    @example(pool=MENTAL, base=10, effort=EffortLevel.MEDIUM, general=-10, levered=SOCIAL, own=50)
    def test_the_cost_is_effort_then_the_added_percentages_and_never_free(  # noqa: PLR0913 - one argument per drawn part of the price
        self, pool: str, base: int, effort: str, general: int, levered: str, own: int
    ) -> None:
        _forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        if general:
            grant_lever(sheet, FATIGUE_COST_CATEGORY_NAME, FATIGUE_COST_TARGET_NAME, general)
        if own:
            grant_lever(sheet, FATIGUE_COST_CATEGORY_NAME, levered, own)

        percent = general + (own if levered == pool else 0)
        priced = max(1, floor(base * EFFORT[effort]))
        assert fatigue_cost_for(sheet, pool, base, effort) == max(
            1, floor(Fraction(priced * (100 + percent), 100))
        )


class WhenATiredCharacterPushesOn(SeededLevelLadderMixin, HypothesisTestCase):
    """The collapse sequence, on the three paths that run it. Stamina 100 is 100 capacity."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        outcome_tiers()

    def _character(self, current: int, pool: str = PHYSICAL) -> CharacterSheet:
        _forget_rolled_back_rows()
        sheet = _sheet((100, 100, 100))
        CharacterVitalsFactory(
            character_sheet=sheet, health=HEALTH, max_health=HEALTH, base_max_health=HEALTH
        )
        _tire(sheet, pool, current)
        return sheet

    @settings(max_examples=30)
    @given(
        current=st.integers(0, 260),
        base=st.integers(1, 40),
        effort=efforts,
        endurance=results,
        willpower=results,
    )
    @example(current=78, base=5, effort=EffortLevel.HIGH, endurance="Failure", willpower="Failure")
    @example(current=78, base=5, effort=EffortLevel.HIGH, endurance="Failure", willpower="Success")
    @example(current=78, base=5, effort=EffortLevel.HIGH, endurance="Success", willpower="Failure")
    @example(
        current=78, base=5, effort=EffortLevel.MEDIUM, endurance="Failure", willpower="Failure"
    )
    @example(
        current=97, base=5, effort=EffortLevel.MEDIUM, endurance="Failure", willpower="Failure"
    )
    @example(
        current=0, base=5, effort=EffortLevel.EXTREME, endurance="Failure", willpower="Failure"
    )
    @example(
        current=78,
        base=5,
        effort=EffortLevel.HIGH,
        endurance="Partial Success",
        willpower="Partial Success",
    )
    @example(
        current=78,
        base=5,
        effort=EffortLevel.HIGH,
        endurance="Failure",
        willpower="Critical Success",
    )
    @example(current=200, base=5, effort=EffortLevel.HIGH, endurance="Failure", willpower="Failure")
    @example(
        current=0, base=10, effort=EffortLevel.VERY_LOW, endurance="Success", willpower="Success"
    )
    @example(current=0, base=10, effort=EffortLevel.LOW, endurance="Success", willpower="Success")
    def test_an_action_costs_then_risks_collapse_by_its_effort(
        self, current: int, base: int, effort: str, endurance: str, willpower: str
    ) -> None:
        sheet = self._character(current)
        seen: list[tuple[int, int]] = []
        tiers = outcome_tiers()
        endures = tiers[endurance].success_level > 0
        pushes = tiers[willpower].success_level > 0

        def roll(effort_modifier: int, penalty: int) -> str:
            seen.append((effort_modifier, penalty))
            return "the roll"

        with force_check_outcome(tiers[endurance], tiers[willpower]) as rolled:
            result = execute_action_with_fatigue(sheet, PHYSICAL, base, effort, check_fn=roll)

        cost = max(1, floor(base * EFFORT[effort]))
        assert result.fatigue_applied == cost
        # Fatigue has no ceiling: it may pass capacity.
        assert _held(sheet) == {PHYSICAL: current + cost, SOCIAL: 0, MENTAL: 0}
        # The check is rolled at the zone she was in before the action tired her.
        assert seen == [(EFFORT_POINTS[effort], zone_and_penalty(current, 100)[1])]
        assert result.check_result == "the roll"
        assert result.effort_level == effort
        assert result.level_ups == []  # the pipeline pays no development itself (#3039)

        zone = zone_and_penalty(current + cost, 100)[0]
        assert result.fatigue_zone == zone
        at_risk = zone in RISK[effort]
        assert result.collapse_triggered == at_risk
        broke = at_risk and not endures
        assert result.collapsed == (broke and not pushes)
        assert result.powered_through == (broke and pushes)
        assert len(rolled.calls) == (0 if not at_risk else 1 if endures else 2)
        # Pushing on hurts whether or not she manages it; enduring does not.
        assert (result.strain_damage >= 1) == broke
        assert _health(sheet) == HEALTH - result.strain_damage

    @settings(max_examples=30)
    @given(
        pool=pools,
        current=st.integers(0, 260),
        anima=st.integers(0, 200),
        immune=st.booleans(),
        endurance=results,
    )
    @example(pool=PHYSICAL, current=0, anima=8, immune=False, endurance="Failure")
    @example(pool=SOCIAL, current=0, anima=4, immune=False, endurance="Failure")
    @example(pool=PHYSICAL, current=0, anima=0, immune=False, endurance="Failure")
    @example(pool=MENTAL, current=200, anima=8, immune=True, endurance="Failure")
    @example(pool=PHYSICAL, current=200, anima=8, immune=False, endurance="Failure")
    @example(pool=PHYSICAL, current=80, anima=4, immune=False, endurance="Failure")
    def test_a_cast_tires_by_a_quarter_of_its_anima_and_risks_collapse_from_overexerted(
        self, pool: str, current: int, anima: int, immune: bool, endurance: str
    ) -> None:
        sheet = self._character(current, pool)
        StrainConfigFactory()  # 25 percent
        tiers = outcome_tiers()
        endures = tiers[endurance].success_level > 0

        with force_check_outcome(tiers[endurance], tiers["Failure"]) as rolled:
            added = apply_technique_fatigue(sheet, pool, anima, immune_to_fatigue_collapse=immune)

        assert added == anima // 4
        assert _held(sheet) == {**dict.fromkeys(POOLS, 0), pool: current + added}
        at_risk = added > 0 and not immune
        at_risk = at_risk and zone_and_penalty(current + added, 100)[0] in CAST_RISK
        assert len(rolled.calls) == (0 if not at_risk else 1 if endures else 2)
        assert (_health(sheet) < HEALTH) == (at_risk and not endures)

    @settings(max_examples=25)
    @given(current=st.integers(0, 260), endurance=results)
    @example(current=80, endurance="Failure")
    @example(current=81, endurance="Failure")
    @example(current=200, endurance="Success")
    def test_the_end_of_a_round_risks_collapse_from_overexerted_without_a_cast(
        self, current: int, endurance: str
    ) -> None:
        sheet = self._character(current)
        tiers = outcome_tiers()
        endures = tiers[endurance].success_level > 0

        with force_check_outcome(tiers[endurance], tiers["Failure"]) as rolled:
            tick_round_for_targets([sheet.character], timing="end")

        at_risk = zone_and_penalty(current, 100)[0] in CAST_RISK
        assert len(rolled.calls) == (0 if not at_risk else 1 if endures else 2)
        assert (_health(sheet) < HEALTH) == (at_risk and not endures)


class WhatComesBack(HypothesisTestCase):
    @settings(max_examples=30)
    @given(amount=st.integers(0, 500), percent=percents, current=st.integers(0, 500))
    @example(amount=30, percent=-25, current=100)
    @example(amount=30, percent=-250, current=100)
    @example(amount=30, percent=300, current=50)
    def test_a_recovery_is_its_scaled_whole_points_held_to_the_pool(
        self, amount: int, percent: int, current: int
    ) -> None:
        scaled = floor(Fraction(amount * (100 + percent), 100))
        assert recovered_fatigue(amount, percent, current) == min(current, max(0, scaled))

    @settings(max_examples=30)
    @given(
        share=st.none() | st.integers(0, 100),
        before=st.integers(0, 250),
        pool=pools,
        card=st.integers(-150, 150),
        condition=st.integers(-150, 50),
        wipe=st.booleans(),
    )
    # Alas, Alack and Woe on the mental pool, alone and with a card (ruling 66).
    @example(share=None, before=80, pool=MENTAL, card=0, condition=-25, wipe=False)
    @example(share=None, before=80, pool=MENTAL, card=-25, condition=-25, wipe=False)
    @example(share=None, before=80, pool=MENTAL, card=-50, condition=-100, wipe=False)
    @example(share=None, before=40, pool=MENTAL, card=0, condition=-25, wipe=True)
    @example(share=None, before=40, pool=MENTAL, card=0, condition=-50, wipe=True)
    @example(share=None, before=40, pool=MENTAL, card=0, condition=-100, wipe=True)
    @example(share=None, before=80, pool=PHYSICAL, card=50, condition=0, wipe=False)
    @example(share=50, before=80, pool=PHYSICAL, card=0, condition=0, wipe=False)
    @example(share=None, before=250, pool=PHYSICAL, card=0, condition=0, wipe=True)
    def test_a_card_and_a_condition_add_on_their_own_pool_and_no_other(  # noqa: PLR0913 - one argument per drawn part of the regain
        self, share: int | None, before: int, pool: str, card: int, condition: int, wipe: bool
    ) -> None:
        _forget_rolled_back_rows()
        sheet = _sheet((100, 100, 100))
        FatigueConfig.objects.all().delete()
        if share is not None:
            FatigueConfig.objects.create(pk=1, regain_percent=share)
        if card:
            grant_lever(sheet, FATIGUE_REGAIN_CATEGORY_NAME, pool, card)
        slowed = ConditionTemplateFactory()
        if condition:
            ConditionModifierEffectFactory(
                condition=slowed,
                modifier_target=lever_target(FATIGUE_REGAIN_CATEGORY_NAME, pool),
                value=condition,
            )
        ConditionInstanceFactory(target=sheet.character, condition=slowed)
        FatiguePool.objects.create(
            character_sheet=sheet,
            physical_current=before,
            social_current=before,
            mental_current=before,
        )

        (wipe_fatigue if wipe else regain_fatigue)(sheet)

        # A wipe gives back all she holds; a regain the row's share of 100 capacity.
        whole = before if wipe else (30 if share is None else share)
        expected = {}
        for each in POOLS:
            percent = card + condition if each == pool else 0
            back = max(0, floor(Fraction(whole * (100 + percent), 100)))
            expected[each] = max(0, before - back)
        assert _held(sheet) == expected


class WhoIsPresent(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        played=st.integers(0, 3),
        lent=st.integers(0, 2),
        nobodys=st.integers(0, 2),
        things=st.integers(0, 2),
        cover=st.booleans(),
    )
    @example(played=0, lent=1, nobodys=1, things=1, cover=False)
    @example(played=3, lent=0, nobodys=0, things=0, cover=True)
    def test_only_the_characters_someone_plays_here_count(
        self, played: int, lent: int, nobodys: int, things: int, cover: bool
    ) -> None:
        _forget_rolled_back_rows()
        room = make_room("The Gilded Hall")
        sheet = make_player("Kathryn", room=room).sheet_data
        card = DistinctionFactory(name="Extrovert")
        CharacterDistinctionFactory(character=sheet, distinction=card, is_cover=cover)
        SocialFatiguePresenceRule.objects.create(
            distinction=card,
            percent_alone=0,
            percent_per_other=-10,
            least_percent=-90,
            most_percent=0,
        )
        make_player("Elsewhere", room=make_room("The Kitchens"))
        for number in range(played):
            make_player(f"Guest {number}", room=room)
        for number in range(lent + nobodys):
            npc = CharacterFactory(db_key=f"Footman {number}", location=room)
            CharacterSheetFactory(character=npc)
            if number < lent:
                entry = RosterEntryFactory(character_sheet__character=npc)
                NPCLoanFactory(roster_entry=entry, status=NPCLoanStatus.ACTIVE)
        for number in range(things):
            ObjectDBFactory(db_key=f"Vase {number}", location=room)

        others = played + lent
        assert others_present(sheet) == others
        # Extrovert: 10 percent less a head, unless the card is only her cover story.
        assert fatigue_cost_for(sheet, SOCIAL, 100, EffortLevel.MEDIUM) == (
            100 if cover else 100 - 10 * others
        )
        # What she is charged is that price.
        charged = apply_fatigue(sheet, SOCIAL, 100, EffortLevel.MEDIUM)
        assert _held(sheet)[SOCIAL] == charged == (100 if cover else 100 - 10 * others)

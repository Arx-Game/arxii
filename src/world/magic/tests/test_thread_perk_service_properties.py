"""Properties and plain cases of the thread perk service (#4458).

Rules from the spec:

    "Free points are never negative after any sequence of buys and refunds."

    "A perk is active exactly when its thread is not retired, the thread has the resonance
    points the perk needs, and the perk it requires is active."

    "Spent points are the sum of ``points_spent`` on the thread's holdings, so when staff later
    change a perk's value she is never overdrawn, and refunding the perk returns what she paid."

    "A refund sets ``refunded_at`` and keeps the row, so the game never deletes the name and
    description she wrote."
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.achievements.factories import AchievementFactory
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.conditions.factories import ConditionCheckModifierFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.covenants.factories import VowSituationalPerkFactory
from world.covenants.perks.constants import PerkEffectKind
from world.covenants.perks.services import applicable_perks
from world.magic.exceptions import (
    FacetNeededByFlourish,
    PerkNeedsFacet,
    PerkPointsShort,
    PerkRefundBlockedByUpgrade,
    ThreadPerkError,
)
from world.magic.factories import (
    FacetFactory,
    MotifFactory,
    MotifResonanceAssociationFactory,
    MotifResonanceFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
    ThreadPerkLimitFactory,
    ThreadResonanceFactory,
)
from world.magic.models.perks import ThreadPerkConfig, ThreadPerkHolding
from world.magic.services.motif_facet import unbind_motif_facet
from world.magic.services.perks import (
    active_perk_ids_by_sheet,
    buy_thread_perk,
    held_perks,
    perk_cost,
    perk_is_active,
    perk_points,
    perks_open_to,
    refund_thread_perk,
    resonance_points,
    sync_thread_perks,
    thread_perk_listing,
)
from world.progression.models import AchievementRequirement

#: Perk points a thread earns at levels 10 and 20 in these tests.
EARNED_AT_10 = 6
EARNED_AT_20 = 12


def _write_baselines(*rows: tuple[int, int]) -> None:
    for level, baseline in rows:
        ModifierLevelBaseline.objects.update_or_create(
            lane=ModifierLane.THREAD_PERK_POINTS,
            level=level,
            defaults={"baseline": baseline},
        )


def _cheap_refunds() -> None:
    ThreadPerkConfig.objects.update_or_create(pk=1, defaults={"refund_ap_cost": 1})


class PerkPointsAreNeverNegativeTests(HypothesisTestCase):
    """Free points equal earned less what held rows paid, floored at 0, whatever was bought."""

    @given(
        values=st.lists(st.integers(1, 7), min_size=3, max_size=3),
        steps=st.lists(
            st.tuples(st.sampled_from(["buy", "refund"]), st.integers(0, 2)),
            min_size=1,
            max_size=8,
        ),
    )
    @settings(max_examples=25, deadline=None)
    def test_free_points_match_earned_less_spent_and_no_row_is_deleted(
        self, values: list[int], steps: list[tuple[str, int]]
    ) -> None:
        _write_baselines((10, EARNED_AT_10), (20, EARNED_AT_20))
        _cheap_refunds()
        thread = ThreadFactory(level=20)
        perks = [ThreadPerkFactory(value=value, min_thread_level=10) for value in values]
        seen_rows = 0

        for action, index in steps:
            perk = perks[index]
            holding = ThreadPerkHolding.objects.filter(thread=thread, perk=perk).first()
            try:
                if action == "buy":
                    buy_thread_perk(thread, perk)
                elif holding is not None and holding.refunded_at is None:
                    refund_thread_perk(holding)
            except ThreadPerkError:
                pass
            points = perk_points(thread)
            held = ThreadPerkHolding.objects.filter(thread=thread).held()
            spent = sum(row.points_spent for row in held)
            assert points.earned == EARNED_AT_20
            assert points.spent == spent
            assert points.free >= 0
            assert points.free == max(0, EARNED_AT_20 - spent)
            rows = ThreadPerkHolding.objects.filter(thread=thread).count()
            assert rows >= seen_rows
            seen_rows = rows


class PerkIsActiveProperties(HypothesisTestCase):
    """A held perk is active exactly when the thread, its points and its required perk allow."""

    @given(
        amount_a=st.integers(0, 60),
        amount_b=st.integers(0, 60),
        needed=st.integers(0, 12),
        retired=st.booleans(),
        required_state=st.sampled_from(["none", "held", "refunded", "absent"]),
        required_needed=st.integers(0, 12),
    )
    @settings(max_examples=60, deadline=None)
    def test_active_exactly_when_not_retired_enough_points_and_required_active(  # noqa: PLR0913
        self,
        amount_a: int,
        amount_b: int,
        needed: int,
        retired: bool,
        required_state: str,
        required_needed: int,
    ) -> None:
        _write_baselines((10, EARNED_AT_10), (20, EARNED_AT_20))
        resonance_a = ResonanceFactory()
        resonance_b = ResonanceFactory()
        thread = ThreadFactory(level=20, resonance=resonance_a)
        ThreadResonanceFactory(thread=thread, resonance=resonance_a, amount=amount_a)
        ThreadResonanceFactory(thread=thread, resonance=resonance_b, amount=amount_b)
        if retired:
            thread.retired_at = timezone.now()
            thread.save(update_fields=["retired_at"])

        required = None
        if required_state != "none":
            required = ThreadPerkFactory(
                resonance=resonance_a, required_resonance_points=required_needed
            )
            if required_state != "absent":
                ThreadPerkHoldingFactory(
                    thread=thread,
                    perk=required,
                    refunded_at=timezone.now() if required_state == "refunded" else None,
                )
        perk = ThreadPerkFactory(
            resonance=resonance_a, required_resonance_points=needed, requires=required
        )
        holding = ThreadPerkHoldingFactory(thread=thread, perk=perk)

        total = amount_a + amount_b
        share_a = EARNED_AT_20 * amount_a // total if total else EARNED_AT_20
        enough = share_a >= needed
        required_active = required is None or (
            required_state == "held" and not retired and share_a >= required_needed
        )

        assert resonance_points(thread, resonance=resonance_a) == share_a
        assert perk_is_active(holding) == (not retired and enough and required_active)


class PerkOnlySituationalRowProperties(HypothesisTestCase):
    """A situational row with no vow role fires for its perk's holder only while it is active."""

    @given(
        amount_a=st.integers(0, 60),
        amount_b=st.integers(0, 60),
        needed=st.integers(0, 12),
        retired=st.booleans(),
        refunded=st.booleans(),
    )
    @settings(max_examples=40, deadline=None)
    def test_a_role_less_row_fires_exactly_while_its_perk_is_active(
        self, amount_a: int, amount_b: int, needed: int, retired: bool, refunded: bool
    ) -> None:
        _write_baselines((10, EARNED_AT_10), (20, EARNED_AT_20))
        resonance_a = ResonanceFactory()
        thread = ThreadFactory(level=20, resonance=resonance_a)
        ThreadResonanceFactory(thread=thread, resonance=resonance_a, amount=amount_a)
        ThreadResonanceFactory(thread=thread, resonance=ResonanceFactory(), amount=amount_b)
        if retired:
            thread.retired_at = timezone.now()
            thread.save(update_fields=["retired_at"])
        perk = ThreadPerkFactory(resonance=resonance_a, required_resonance_points=needed)
        holding = ThreadPerkHoldingFactory(
            thread=thread, perk=perk, refunded_at=timezone.now() if refunded else None
        )
        row = VowSituationalPerkFactory(
            covenant_role=None,
            focus_pick=perk,
            effect_kind=PerkEffectKind.POWER_BONUS,
        )
        other = ThreadFactory(level=20).owner

        fired = applicable_perks(
            thread.owner, effect_kind=PerkEffectKind.POWER_BONUS, resolution=None, target=None
        )
        fired_for_other = applicable_perks(
            other, effect_kind=PerkEffectKind.POWER_BONUS, resolution=None, target=None
        )

        active = perk_is_active(holding)
        assert [firing.perk for firing in fired] == ([row] if active else [])
        assert all(firing.perk_thread_level == 20 for firing in fired)
        assert fired_for_other == []
        batch = active_perk_ids_by_sheet({thread.owner_id}).get(thread.owner_id, set())
        assert (perk.pk in batch) == active


class PerkServiceExampleTests(HypothesisTestCase):
    """Plain cases the plan's review focus names, and the rules around buying and refunding."""

    def test_no_baseline_row_earns_nothing_and_neither_the_list_nor_a_buy_raises_config(self):
        thread = ThreadFactory(level=20)
        perk = ThreadPerkFactory(value=1, min_thread_level=10)

        points = perk_points(thread)
        listed = perks_open_to(thread)

        assert (points.earned, points.spent, points.free) == (0, 0, 0)
        assert [row.perk for row in listed] == [perk]
        assert listed[0].can_buy is False
        assert listed[0].points_short == 1
        with self.assertRaises(PerkPointsShort):
            buy_thread_perk(thread, perk)

    def test_a_thread_at_level_zero_earns_the_points_of_a_row_at_level_zero(self):
        ModifierLevelBaseline(
            lane=ModifierLane.THREAD_PERK_POINTS, level=0, baseline=2
        ).full_clean()
        with self.assertRaises(ValidationError):
            ModifierLevelBaseline(lane=ModifierLane.ANIMA_POOL, level=0, baseline=2).full_clean()
        _write_baselines((0, 2), (10, EARNED_AT_10))

        assert perk_points(ThreadFactory(level=0)).earned == 2
        assert perk_points(ThreadFactory(level=9)).earned == 2
        assert perk_points(ThreadFactory(level=10)).earned == EARNED_AT_10

    def test_a_baseline_lowered_after_a_buy_takes_nothing_away_and_refunds_what_was_paid(self):
        _write_baselines((10, EARNED_AT_10))
        _cheap_refunds()
        thread = ThreadFactory(level=10)
        perk = ThreadPerkFactory(value=4, min_thread_level=10)
        holding = buy_thread_perk(thread, perk)
        assert holding.points_spent == 4
        assert perk_points(thread).free == EARNED_AT_10 - 4

        _write_baselines((10, 2))
        lowered = perk_points(thread)

        assert (lowered.earned, lowered.spent, lowered.free) == (2, 4, 0)
        assert [row.perk for row in held_perks(thread)] == [perk]
        assert refund_thread_perk(holding) == 4
        holding.refresh_from_db()
        assert holding.refunded_at is not None
        assert holding.points_spent == 0
        assert perk_points(thread).free == 2

    def test_a_retired_thread_makes_a_perk_inactive_and_suppresses_its_condition(self):
        _write_baselines((10, EARNED_AT_10))
        thread = ThreadFactory(level=10)
        template = ConditionTemplateFactory()
        perk = ThreadPerkFactory(value=2, min_thread_level=10, condition_template=template)
        holding = buy_thread_perk(thread, perk)
        character = thread.owner.character
        instance = ConditionInstance.objects.get(target=character, condition=template)
        assert instance.is_suppressed is False
        assert perk_is_active(holding) is True

        thread.retired_at = timezone.now()
        thread.save(update_fields=["retired_at"])
        sync_thread_perks(thread.owner)

        instance.refresh_from_db()
        assert perk_is_active(holding) is False
        assert instance.is_suppressed is True

    def test_a_perk_with_no_condition_buys_syncs_and_refunds_without_touching_conditions(self):
        _write_baselines((10, EARNED_AT_10))
        _cheap_refunds()
        thread = ThreadFactory(level=10)
        perk = ThreadPerkFactory(value=2, min_thread_level=10, condition_template=None)

        holding = buy_thread_perk(thread, perk)
        sync_thread_perks(thread.owner)
        refund_thread_perk(holding)

        assert ConditionInstance.objects.filter(target=thread.owner.character).count() == 0

    def test_a_refund_then_a_rebuy_reuses_the_row_and_keeps_the_players_text(self):
        _write_baselines((10, EARNED_AT_10))
        _cheap_refunds()
        thread = ThreadFactory(level=10)
        perk = ThreadPerkFactory(value=2, min_thread_level=10)
        first = buy_thread_perk(thread, perk, "Ember Grip", "Warm to the touch.")
        refund_thread_perk(first)

        again = buy_thread_perk(thread, perk)

        assert again.pk == first.pk
        assert again.refunded_at is None
        assert again.points_spent == 2
        assert (again.custom_name, again.custom_description) == (
            "Ember Grip",
            "Warm to the touch.",
        )
        assert ThreadPerkHolding.objects.filter(thread=thread, perk=perk).count() == 1

    def test_a_refund_is_refused_while_a_held_perk_requires_this_one(self):
        _write_baselines((10, EARNED_AT_10))
        _cheap_refunds()
        thread = ThreadFactory(level=10)
        base = ThreadPerkFactory(value=1, min_thread_level=10)
        upgrade = ThreadPerkFactory(value=1, min_thread_level=10, requires=base)
        base_holding = buy_thread_perk(thread, base)
        buy_thread_perk(thread, upgrade)

        with self.assertRaises(PerkRefundBlockedByUpgrade) as raised:
            refund_thread_perk(base_holding)

        assert raised.exception.user_message == (
            f"{upgrade.name} requires this perk. Refund {upgrade.name} first."
        )
        base_holding.refresh_from_db()
        assert base_holding.refunded_at is None

    def test_the_open_list_hides_what_the_thread_cannot_reach_and_shows_what_it_lacks(self):
        _write_baselines((10, EARNED_AT_10), (20, EARNED_AT_20))
        resonance = ResonanceFactory()
        other = ResonanceFactory()
        thread = ThreadFactory(level=10, resonance=resonance)
        ThreadResonanceFactory(thread=thread, resonance=resonance, amount=30)
        ThreadResonanceFactory(thread=thread, resonance=other, amount=0)
        fits = ThreadPerkFactory(value=1, min_thread_level=10)
        ThreadPerkFactory(value=1, min_thread_level=20)
        ThreadPerkFactory(value=1, min_thread_level=10, resonance=other)
        gated = ThreadPerkFactory(value=1, min_thread_level=10)
        AchievementRequirement.objects.create(achievement=AchievementFactory(), thread_perk=gated)
        short = ThreadPerkFactory(
            value=1, min_thread_level=10, resonance=resonance, required_resonance_points=9
        )

        listed = {row.perk.pk: row for row in perks_open_to(thread)}

        assert set(listed) == {fits.pk, short.pk}
        assert listed[fits.pk].can_buy is True
        assert listed[short.pk].can_buy is False
        assert listed[short.pk].resonance_points_needed == 9
        assert listed[short.pk].resonance_points_have == EARNED_AT_10

    def test_an_upgrade_is_listed_without_a_buy_until_its_required_perk_is_held(self):
        _write_baselines((10, EARNED_AT_10))
        thread = ThreadFactory(level=10)
        base = ThreadPerkFactory(value=1, min_thread_level=10)
        upgrade = ThreadPerkFactory(value=1, min_thread_level=10, requires=base)

        before = {row.perk.pk: row for row in perks_open_to(thread)}
        buy_thread_perk(thread, base)
        after = {row.perk.pk: row for row in perks_open_to(thread)}

        assert before[upgrade.pk].requires == base
        assert before[upgrade.pk].requires_held is False
        assert before[upgrade.pk].can_buy is False
        assert base.pk not in after
        assert after[upgrade.pk].requires_held is True
        assert after[upgrade.pk].can_buy is True

    def test_the_open_list_prices_a_perk_by_its_limits_as_a_buy_does(self):
        _write_baselines((10, EARNED_AT_10))
        thread = ThreadFactory(level=10)
        perk = ThreadPerkFactory(value=4, min_thread_level=10)
        ThreadPerkLimitFactory(perk=perk)

        listed = perks_open_to(thread)
        holding = buy_thread_perk(thread, perk)

        assert listed[0].cost == perk_cost(perk) == holding.points_spent == 2

    def test_the_open_list_costs_the_same_queries_for_three_perks_and_for_twelve(self):
        _write_baselines((10, EARNED_AT_10))
        thread = ThreadFactory(level=10)
        for _ in range(3):
            ThreadPerkFactory(value=1, min_thread_level=10)
        with CaptureQueriesContext(connection) as small:
            first = perks_open_to(thread)
        for _ in range(9):
            ThreadPerkFactory(value=1, min_thread_level=10)
        with CaptureQueriesContext(connection) as large:
            second = perks_open_to(thread)

        assert (len(first), len(second)) == (3, 12)
        assert len(large) == len(small)

    def test_the_list_carries_effect_lines_at_the_same_queries_for_any_catalog(self):
        _write_baselines((10, EARNED_AT_10))
        thread = ThreadFactory(level=10)

        def add_perk(*, held: bool) -> None:
            template = ConditionTemplateFactory()
            ConditionCheckModifierFactory(condition=template, modifier_value=2)
            perk = ThreadPerkFactory(value=1, min_thread_level=10, condition_template=template)
            VowSituationalPerkFactory(covenant_role=None, focus_pick=perk)
            if held:
                ThreadPerkHoldingFactory(thread=thread, perk=perk, points_spent=1)

        add_perk(held=True)
        for _ in range(2):
            add_perk(held=False)
        # The first reads create and then cache the refund cost singleton; measure after both.
        thread_perk_listing(thread)
        thread_perk_listing(thread)
        with CaptureQueriesContext(connection) as small:
            first = thread_perk_listing(thread)
        for _ in range(9):
            add_perk(held=False)
        with CaptureQueriesContext(connection) as large:
            second = thread_perk_listing(thread)

        assert (len(first.available), len(second.available)) == (2, 11)
        assert len(large) == len(small)
        for row in [*first.owned, *first.available, *second.available]:
            assert len(row.effects) == 2
            assert row.effects[0].endswith("checks +2")

    def test_a_perk_her_motif_lacks_the_facet_for_is_listed_with_the_buys_own_refusal(self):
        _write_baselines((10, EARNED_AT_10))
        thread = ThreadFactory(level=10)
        facet = FacetFactory(name="<facet>")
        ThreadPerkFactory(value=1, min_thread_level=10, required_facet=facet)
        ThreadPerkFactory(value=1, min_thread_level=10)

        blocked, open_row = sorted(thread_perk_listing(thread).available, key=lambda r: r.can_buy)

        assert not blocked.can_buy
        assert blocked.blocked_reason == PerkNeedsFacet("<facet>").user_message
        assert open_row.can_buy
        assert open_row.blocked_reason == ""

    def test_a_facet_cannot_be_untied_while_a_held_perk_needs_it_and_can_once_it_is_refunded(self):
        thread = ThreadFactory(level=20)
        sheet = thread.owner
        facet = FacetFactory(name="<facet>")
        resonance = thread.resonance
        association = MotifResonanceAssociationFactory(
            motif_resonance=MotifResonanceFactory(
                motif=MotifFactory(character=sheet), resonance=resonance
            ),
            facet=facet,
        )
        perk = ThreadPerkFactory(required_facet=facet)
        holding = ThreadPerkHoldingFactory(thread=thread, perk=perk)

        with self.assertRaises(FacetNeededByFlourish):
            unbind_motif_facet(sheet, facet, association.motif_resonance.resonance)

        holding.refunded_at = timezone.now()
        holding.save(update_fields=["refunded_at"])
        unbind_motif_facet(sheet, facet, association.motif_resonance.resonance)

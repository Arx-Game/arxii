"""Peril pools: a player's blow never offers a death, and shared rows keep their own weights.

Which pool a peril draws from and who may die in it is in
``integration_tests.fuzz.test_who_may_die_properties``.
"""

from django.test import TestCase, override_settings

from world.vitals.factories import (
    create_abandonment_pools,
    create_bleed_out_terminal_pool,
)


class BleedOutTerminalPoolTests(TestCase):
    """bleed_out_terminal factory seeds the rows that save her."""

    def setUp(self) -> None:
        self.pool = create_bleed_out_terminal_pool()

    def test_pool_has_recover_row(self) -> None:
        """Pool must contain a recover consequence (character_loss=False, label 'recover')."""
        entries = list(self.pool.entries.select_related("consequence").all())
        recover_entries = [e for e in entries if e.consequence.label == "recover"]
        self.assertGreater(
            len(recover_entries), 0, "bleed_out_terminal must have a recover consequence"
        )

    def test_pool_has_stay_incapacitated_row(self) -> None:
        entries = list(self.pool.entries.select_related("consequence").all())
        stay_entries = [e for e in entries if e.consequence.label == "stay_incapacitated"]
        self.assertGreater(
            len(stay_entries), 0, "bleed_out_terminal must have a stay_incapacitated consequence"
        )


class AbandonmentPoolsTests(TestCase):
    """create_abandonment_pools seeds all three named abandonment pools."""

    def setUp(self) -> None:
        self.pools = create_abandonment_pools()

    def test_all_pools_have_recover_row(self) -> None:
        for name, pool in self.pools.items():
            recover_entries = [
                e
                for e in pool.entries.select_related("consequence").all()
                if e.consequence.label == "recover"
            ]
            self.assertGreater(
                len(recover_entries), 0, f"{name} pool must have a recover consequence"
            )


@override_settings(SEED_SAMPLE_CONTENT=True)
class EnsureSurroundedContentTests(TestCase):
    """Surrounded, and the pool a player's own foe draws from in it (#1733, ADR-0023).

    Gates on SEED_SAMPLE_CONTENT (#2698) — the Surrounded ConditionTemplate is
    content-repo-owned.
    """

    def test_creates_condition_with_three_stages(self) -> None:
        from world.vitals.factories import ensure_surrounded_content

        result = ensure_surrounded_content()
        assert result["condition"].name == "Surrounded"
        assert [s.stage_order for s in result["stages"]] == [1, 2, 3]

    def test_pvp_pool_has_no_death_row(self) -> None:
        from world.vitals.factories import ensure_surrounded_content

        result = ensure_surrounded_content()
        pvp_pool = result["pools"]["surrounded_terminal_pvp"]
        assert not any(c.character_loss for c in pvp_pool.cached_consequences)


class PerPoolWeightTests(TestCase):
    """weight_override is set per-pool so the weight-sharing bug cannot recur.

    The same Consequence row (keyed on outcome_tier+label) is shared across
    pools, but each ConsequencePoolEntry carries an explicit weight_override so
    _entry_to_weighted uses the pool-specific weight, not the Consequence base
    weight (which only reflects whichever pool created the row first).
    """

    def setUp(self) -> None:
        self.bleed_out = create_bleed_out_terminal_pool()
        self.pools = create_abandonment_pools()

    def _entry_weight(self, pool, label: str) -> int:
        """Return the resolved weight for a consequence label within a pool."""
        entry = pool.entries.select_related("consequence").get(consequence__label=label)
        # weight_override is the pool-specific weight; it must always be set.
        if entry.weight_override is not None:
            return entry.weight_override
        return entry.consequence.weight

    def test_stay_incapacitated_weight_enemy_is_2(self) -> None:
        """abandonment_enemy: stay_incapacitated weight=2."""
        self.assertEqual(
            self._entry_weight(self.pools["abandonment_enemy"], "stay_incapacitated"), 2
        )

    def test_enemy_and_bleed_out_share_consequence_row_but_differ_in_weight(self) -> None:
        """The die Consequence is the same DB row across pools but pool weights differ."""
        bleed_entry = self.bleed_out.entries.select_related("consequence").get(
            consequence__label="die"
        )
        enemy_entry = (
            self.pools["abandonment_enemy"]
            .entries.select_related("consequence")
            .get(consequence__label="die")
        )
        # Shared row
        self.assertEqual(bleed_entry.consequence_id, enemy_entry.consequence_id)
        # Per-pool weights differ
        self.assertNotEqual(bleed_entry.weight_override, enemy_entry.weight_override)
        self.assertEqual(bleed_entry.weight_override, 1)
        self.assertEqual(enemy_entry.weight_override, 2)

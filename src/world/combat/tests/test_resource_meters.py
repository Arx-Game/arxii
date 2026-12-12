"""Cross-domain fixtures for the editable, pinned resource presets."""

from dataclasses import replace
from unittest.mock import patch

from django.test import TestCase

from world.areas.positioning.factories import RampartFactory
from world.areas.positioning.services import damage_rampart, restore_rampart
from world.combat.factories import CombatOpponentFactory
from world.combat.morale import (
    OpponentMoraleState,
    apply_morale_damage,
    morale_state_for,
    move_morale,
)
from world.mechanics.meters import preview
from world.mechanics.meters.models import MeterDefinition
from world.mechanics.meters.publication import initial, publish
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.health import move_health
from world.vitals.services import process_damage_consequences


class ResourceMeterTests(TestCase):
    def test_morale_crossings_and_recovery_follow_pinned_revision(self):
        opponent = CombatOpponentFactory(morale=60, max_morale=100)
        self.assertEqual(apply_morale_damage(opponent, 35), 35)
        self.assertEqual(morale_state_for(opponent), OpponentMoraleState.BREAK)
        row = MeterDefinition.objects.get(key=initial("morale").key)
        for rule in row.draft["rules"]:
            if rule["threshold"] == 50:
                rule["threshold"] = 60
        row.save()
        publish(row)
        move_morale(opponent, "recover", 26)
        self.assertEqual(morale_state_for(opponent), OpponentMoraleState.STEADY)
        self.assertEqual(
            morale_state_for(CombatOpponentFactory(morale=51)), OpponentMoraleState.FALTER
        )

    def test_depletion_and_reverse_crossings_in_order(self):
        facts = {"maximum": 100, "amount": 60}
        self.assertEqual(
            preview(initial("morale"), "damage", 70, facts=facts).effects, ("falter", "break")
        )
        self.assertEqual(
            preview(initial("morale"), "recover", 10, facts=facts).effects, ("falter", "steady")
        )

    def test_boss_floor_and_operation_order(self):
        facts = dict.fromkeys(
            ("combo", "crit", "hold", "debuff", "suppression", "novelty", "bonus"), 0
        )
        facts.update(maximum=30, damage=1, reinforcers=4)
        end = preview(initial("boss_break"), "pressure", 1, facts=facts)
        self.assertEqual(end.value, 0)
        self.assertEqual(
            end.effects, ("credit", "vulnerability", "recognition", "celebration", "surge")
        )
        self.assertEqual(
            preview(initial("boss_break"), "pressure", 0, facts=facts).effects, ("credit",)
        )

    def test_ward_recovery_and_subsequent_damage_share_native_points(self):
        wall = RampartFactory(integrity=4, max_integrity=10)
        restore_rampart(wall, 30)
        self.assertFalse(damage_rampart(wall, 9))
        wall.refresh_from_db()
        self.assertEqual(wall.integrity, 1)
        self.assertTrue(damage_rampart(wall, 1))

    def test_breached_fort_cannot_recover(self):
        facts = {"maximum": 50, "level": 1, "breached": True}
        self.assertFalse(preview(initial("fortification"), "restore", 0, facts=facts).allowed)

    def test_authored_survival_order_and_negative_health(self):
        vitals = CharacterVitalsFactory(health=5, max_health=100)
        rules = tuple(
            replace(rule, effects=("knockout", "death"))
            if rule.event == "survival" and not rule.priority
            else rule
            for rule in initial("health").rules
        )
        row, _ = MeterDefinition.objects.update_or_create(
            key="health", defaults={"draft": replace(initial("health"), rules=rules).data()}
        )
        publish(row)
        move_health(vitals, "damage", 60)
        self.assertEqual(vitals.health, -55)
        order = []
        with (
            patch(
                "world.vitals.services._process_knockout_tier",
                side_effect=lambda **_: order.append("knockout"),
            ),
            patch(
                "world.vitals.services._process_death_tier",
                side_effect=lambda **_: order.append("death"),
            ),
            patch("world.vitals.services._process_wound_tier") as wound,
        ):
            process_damage_consequences(vitals.character_sheet, 60, None)
            wound.assert_not_called()
        self.assertEqual(order, ["knockout", "death"])

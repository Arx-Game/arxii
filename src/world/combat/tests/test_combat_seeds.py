"""Combat seed composition tests (#1706).

Covers the flee retrofit (stat + skill legs) and the resist
checks' single-stat compositions. The Melee Combat skill catalog is seeded
by ``world.seeds.combat_checks``; these tests exercise the combat factories'
compositions against it.
"""

from django.test import TestCase, override_settings

from world.seeds.combat_checks import ensure_melee_combat_skill


@override_settings(SEED_SAMPLE_CONTENT=True)  # wire_flee_check_type gates on #2698
class FleeSkillLegTests(TestCase):
    """#1706 — flee gains a Melee Combat skill leg."""

    def test_flee_has_skill_leg(self):
        from world.combat.factories import wire_flee_check_type

        ensure_melee_combat_skill()
        ct = wire_flee_check_type()
        trait_names = {t.trait.name for t in ct.traits.all()}  # type: ignore[attr-defined]
        self.assertEqual(trait_names, {"agility", "wits", "Melee Combat"})

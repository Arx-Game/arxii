"""Tests for the summon → Companion promotion bridge (#2502)."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, override_settings

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import CombatAllegiance, OpponentStatus
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory, ThreatPoolFactory
from world.companions.content import ensure_companion_content
from world.companions.factories import CompanionArchetypeFactory
from world.companions.services import PromoteSummonError, promote_summon_to_companion
from world.magic.specialization.services import grant_gift_to_character


@override_settings(SEED_SAMPLE_CONTENT=True)  # ensure_charm_content gates on #2698
class PromoteSummonTests(TestCase):
    """Summon-path and charmed-enemy-path promotion to persistent Companion."""

    def setUp(self) -> None:
        from evennia import create_object

        self.room = create_object("typeclasses.rooms.Room", key="Promote Test Room")
        self.sheet = CharacterSheetFactory()
        self.sheet.character.location = self.room
        self.sheet.character.save()

        self.gift = ensure_companion_content()
        self.resonance = self.gift.resonances.first()
        grant_gift_to_character(self.sheet, self.gift, resonances=[self.resonance])

        # Seed charm content for the charmed-enemy-path tests.
        from world.conditions.charm_content import ensure_charm_content

        ensure_charm_content()

        # Give the GIFT thread enough level for Companion Capacity.
        from world.magic.constants import TargetKind
        from world.magic.models.threads import Thread

        self.thread = Thread.objects.get(
            owner=self.sheet, target_kind=TargetKind.GIFT, target_gift=self.gift
        )
        self.thread.level = 10
        self.thread.save(update_fields=["level"])

        self.archetype = CompanionArchetypeFactory(
            name="Promote Test Beast",
            bind_difficulty_level=1,
            capacity_cost=5,
            charm_difficulty_reduction_tenths=0,
        )

        self.encounter = CombatEncounterFactory()
        self.threat_pool = ThreatPoolFactory()

    def test_over_capacity_rejected(self):
        """Promotion fails when Companion Capacity is exceeded."""

        # Fill capacity with an expensive companion.
        expensive_archetype = CompanionArchetypeFactory(
            name="Expensive Beast",
            bind_difficulty_level=1,
            capacity_cost=100,  # exceeds capacity (thread level 10 → low capacity)
        )
        # Use a summon to attempt promotion
        opponent = CombatOpponentFactory(
            encounter=self.encounter,
            threat_pool=self.threat_pool,
        )
        opponent.allegiance = CombatAllegiance.ALLY
        opponent.summoned_by = self.sheet
        opponent.status = OpponentStatus.ACTIVE
        opponent.save(update_fields=["allegiance", "summoned_by", "status"])

        with self.assertRaises(PromoteSummonError) as ctx:
            promote_summon_to_companion(
                caster_sheet=self.sheet,
                combat_opponent=opponent,
                archetype=expensive_archetype,
                granting_gift=self.gift,
                name="Should Fail",
            )
        self.assertIn("Capacity", ctx.exception.user_message)

    def test_failed_charm_cleanup_rolls_back_the_new_companion(self):
        """Binding and charm cleanup share one transaction."""
        from world.checks.test_helpers import force_check_outcome
        from world.companions.models import Companion
        from world.conditions.constants import CHARM_CONDITION_NAME
        from world.conditions.models import ConditionTemplate
        from world.conditions.services import apply_condition, get_active_conditions
        from world.traits.factories import CheckOutcomeFactory

        archetype = CompanionArchetypeFactory(
            bind_difficulty_level=1, capacity_cost=5, charm_difficulty_reduction_tenths=40
        )
        opponent = CombatOpponentFactory(encounter=self.encounter, threat_pool=self.threat_pool)
        charm = ConditionTemplate.get_by_name(CHARM_CONDITION_NAME)
        apply_condition(opponent.objectdb, charm, source_character=self.sheet.character)
        success = CheckOutcomeFactory(name="Forced Rollback Success", success_level=5)
        before = Companion.objects.count()
        with (
            force_check_outcome(success),
            patch(
                "world.companions.services._consume_promotion_charm",
                side_effect=RuntimeError("cleanup failed"),
            ),
            self.assertRaisesRegex(RuntimeError, "cleanup failed"),
        ):
            promote_summon_to_companion(
                caster_sheet=self.sheet,
                combat_opponent=opponent,
                archetype=archetype,
                granting_gift=self.gift,
                name="Must Roll Back",
            )
        self.assertEqual(Companion.objects.count(), before)
        self.assertTrue(get_active_conditions(opponent.objectdb, condition=charm).exists())

    def test_won_over_opponent_refused_once_charmer_leaves_the_room(self):
        """Fix round 1: the won-over promote path must require
        ``bind_window_open`` — a surviving charm condition is not enough once
        the charmer has left the room (#4091 Decision 19)."""
        from evennia import create_object

        from world.conditions.constants import CHARM_CONDITION_NAME
        from world.conditions.models import ConditionTemplate
        from world.conditions.services import apply_condition
        from world.scenes.constants import RoundStatus

        opponent = CombatOpponentFactory(
            encounter=self.encounter,
            threat_pool=self.threat_pool,
        )
        opponent.allegiance = CombatAllegiance.ENEMY
        opponent.status = OpponentStatus.WON_OVER
        opponent.save(update_fields=["allegiance", "status"])
        self.encounter.status = RoundStatus.COMPLETED
        self.encounter.save(update_fields=["status"])

        # Start the charmer IN the opponent's room (a legitimate charm), then
        # move them away — ``self.room`` from setUp isn't where the opponent's
        # ephemeral body spawned (``self.encounter`` has its own combat room).
        self.sheet.character.location = opponent.objectdb.location
        self.sheet.character.save()

        charm_template = ConditionTemplate.get_by_name(CHARM_CONDITION_NAME)
        target_character = opponent.objectdb
        apply_condition(target_character, charm_template, source_character=self.sheet.character)

        other_room = create_object("typeclasses.rooms.Room", key="Promote Elsewhere", nohome=True)
        self.sheet.character.location = other_room
        self.sheet.character.save()

        with self.assertRaises(PromoteSummonError) as ctx:
            promote_summon_to_companion(
                caster_sheet=self.sheet,
                combat_opponent=opponent,
                archetype=self.archetype,
                granting_gift=self.gift,
                name="Should Fail",
            )
        self.assertIn("cannot be promoted", ctx.exception.user_message)

    def test_second_promote_of_same_won_over_opponent_is_refused_cleanly(self):
        """Fix round 1: a successful won-over promote deletes the nameless body
        and nulls the cached ``objectdb`` (``delete_won_over_npc``) — a second
        promote attempt on the same ``CombatOpponent`` must be refused cleanly
        rather than reaching ``_is_charmed_by_caster`` with a deleted object."""
        from world.checks.test_helpers import force_check_outcome
        from world.conditions.constants import CHARM_CONDITION_NAME
        from world.conditions.models import ConditionTemplate
        from world.conditions.services import apply_condition
        from world.scenes.constants import RoundStatus
        from world.traits.factories import CheckOutcomeFactory

        charmed_archetype = CompanionArchetypeFactory(
            name="Twice Bound Beast",
            bind_difficulty_level=1,
            capacity_cost=5,
            charm_difficulty_reduction_tenths=40,  # auto-success
        )

        opponent = CombatOpponentFactory(
            encounter=self.encounter,
            threat_pool=self.threat_pool,
        )
        opponent.allegiance = CombatAllegiance.ENEMY
        opponent.status = OpponentStatus.WON_OVER
        opponent.save(update_fields=["allegiance", "status"])
        self.encounter.status = RoundStatus.COMPLETED
        self.encounter.save(update_fields=["status"])

        self.sheet.character.location = opponent.objectdb.location
        self.sheet.character.save()

        charm_template = ConditionTemplate.get_by_name(CHARM_CONDITION_NAME)
        target_character = opponent.objectdb
        apply_condition(target_character, charm_template, source_character=self.sheet.character)

        success = CheckOutcomeFactory(name="Forced Twice Bind Success", success_level=5)
        with force_check_outcome(success):
            promote_summon_to_companion(
                caster_sheet=self.sheet,
                combat_opponent=opponent,
                archetype=charmed_archetype,
                granting_gift=self.gift,
                name="First Bind",
            )

        # The held opponent instance's own cache, not a re-query: proves the
        # delete fix, not just the DB row.
        self.assertIsNone(opponent.objectdb_id)

        with self.assertRaises(PromoteSummonError) as ctx:
            promote_summon_to_companion(
                caster_sheet=self.sheet,
                combat_opponent=opponent,
                archetype=charmed_archetype,
                granting_gift=self.gift,
                name="Second Bind",
            )
        self.assertIn("cannot be promoted", ctx.exception.user_message)

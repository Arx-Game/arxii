"""A cast sight across the cast seam, the round seam and the scheduler (#5403).

Casting stamps the success level; a sight cast in no round runs out in real time; a
sight cast in a round keeps its count; one call uses every sight up.
"""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import (
    get_settle_config,
    settle_round_effects,
    settled_effects_tick,
)
from world.conditions.sight import active_sight, consume_sight
from world.conditions.types import SightGrant
from world.magic.factories import TechniqueAppliedConditionFactory, TechniqueFactory
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.condition_application import apply_technique_conditions
from world.scenes.factories import SceneRoundParticipantFactory


class SightCastTests(TestCase):
    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.technique = self._sight_technique(
            "<placeholder aura sight>", sight_reads_aura=True, sight_reads_perks=True
        )

    def _sight_technique(self, name: str, **grants: bool):
        template = ConditionTemplateFactory(
            name=name,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=2,
            **grants,
        )
        technique = TechniqueFactory()
        # Severity follows the success level, so a weaker recast is a lower severity.
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=template,
            target_kind=ConditionTargetKind.SELF,
            severity_per_extra_sl=1,
        )
        return technique

    def _cast(self, technique, success_level: int) -> ConditionInstance:
        results = apply_technique_conditions(
            technique=technique,
            success_level=success_level,
            eff_intensity=1,
            targets_by_kind={ConditionTargetKind.SELF: [self.sheet.character]},
            source_character=self.sheet.character,
        )
        return results[0].instance

    def _assert_lasts_one_round_of_time(self, instance: ConditionInstance, since) -> None:
        period = timedelta(seconds=get_settle_config().settled_seconds_per_round)
        self.assertIsNone(instance.rounds_remaining)
        self.assertGreaterEqual(instance.expires_at, since + period)
        self.assertLessEqual(instance.expires_at, timezone.now() + period)

    def test_a_cast_outside_a_round_runs_out_in_real_time(self) -> None:
        since = timezone.now()
        instance = self._cast(self.technique, 3)

        self.assertEqual(instance.cast_success_level, 3)
        self._assert_lasts_one_round_of_time(instance, since)
        sight = active_sight(self.sheet)
        self.assertEqual(sight.reading(SightGrant.AURA).success_level, 3)
        self.assertEqual(sight.reading(SightGrant.PERKS).success_level, 3)
        self.assertIsNone(sight.reading(SightGrant.SCAR_DETAIL))

        instance.expires_at = timezone.now() - timedelta(seconds=1)
        instance.save(update_fields=["expires_at"])
        # Expired and not yet swept: it reads nothing.
        self.assertFalse(active_sight(self.sheet))
        settled_effects_tick()
        self.assertFalse(ConditionInstance.objects.filter(target=self.sheet.character).exists())

    def test_a_weaker_recast_replaces_the_sight_and_renews_its_time(self) -> None:
        first = self._cast(self.technique, 3)
        first.expires_at = timezone.now() + timedelta(seconds=5)
        first.save(update_fields=["expires_at"])

        since = timezone.now()
        second = self._cast(self.technique, 1)

        self.assertEqual(second.pk, first.pk)
        self.assertEqual(second.cast_success_level, 1)
        self._assert_lasts_one_round_of_time(second, since)
        self.assertEqual(active_sight(self.sheet).reading(SightGrant.AURA).success_level, 1)

    def test_a_cast_in_a_round_keeps_its_count_until_the_fight_ends(self) -> None:
        SceneRoundParticipantFactory(character_sheet=self.sheet)
        instance = self._cast(self.technique, 2)

        self.assertEqual(instance.rounds_remaining, 2)
        self.assertIsNone(instance.expires_at)

        since = timezone.now()
        settle_round_effects([self.sheet.character])

        self._assert_lasts_one_round_of_time(instance, since)

    def test_one_call_uses_up_every_sight(self) -> None:
        scars = self._sight_technique("<placeholder scar sight>", sight_reads_scars=True)
        self._cast(self.technique, 2)
        self._cast(scars, 4)
        sight = active_sight(self.sheet)
        self.assertEqual(sight.reading(SightGrant.AURA).success_level, 2)
        self.assertEqual(sight.reading(SightGrant.SCAR_DETAIL).success_level, 4)

        consume_sight(self.sheet)

        self.assertFalse(active_sight(self.sheet))
        self.assertFalse(ConditionInstance.objects.filter(target=self.sheet.character).exists())

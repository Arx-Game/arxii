"""A cast sight across the cast seam, the fight-end seam and the scheduler (#5403).

Casting stamps the success level. A sight cast outside a fight runs out in real time; a
sight cast in a fight keeps its round count until the fight ends. A later cast that puts a
sight up ends the sights earlier casts put up. A sight is a capability effect, read while its
condition lasts; nothing uses it up (#5423).
"""

from datetime import timedelta

from django.test import TestCase, tag
from django.utils import timezone

from actions.definitions.cast import CastTechniqueAction
from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome
from world.combat.constants import EncounterOutcome
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.services import complete_encounter
from world.conditions.consent import answer_condition_consent
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition, get_settle_config, settled_effects_tick
from world.conditions.sight import is_sight, is_up, sight_values
from world.conditions.types import CastApplied
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.condition_application import apply_technique_conditions
from world.scenes.factories import SceneFactory, SceneRoundParticipantFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.traits.factories import (
    CheckSystemSetupFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

SIGHT_SECONDS = 90


class SightCastTests(TestCase):
    def setUp(self) -> None:
        config = get_settle_config()
        self.addCleanup(setattr, config, "sight_seconds", config.sight_seconds)
        config.sight_seconds = SIGHT_SECONDS
        config.save()
        self.sheet = CharacterSheetFactory()
        self.template = self._sight_template(
            "<placeholder aura sight>", sight_reads_aura=True, sight_reads_perks=True
        )
        self.technique = self._sight_technique(self.template)

    def _sight_template(self, name: str, **grants: bool):
        return ConditionTemplateFactory(
            name=name,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=2,
            **grants,
        )

    def _sight_technique(self, template):
        technique = TechniqueFactory()
        # Severity follows the success level, so a weaker recast is a lower severity.
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=template,
            target_kind=ConditionTargetKind.SELF,
            severity_per_extra_sl=1,
        )
        return technique

    def _cast(
        self, technique, success_level: int, cast_applied: CastApplied | None = None
    ) -> ConditionInstance:
        results = apply_technique_conditions(
            technique=technique,
            success_level=success_level,
            effective_power=1,
            targets_by_kind={ConditionTargetKind.SELF: [self.sheet.character]},
            source_character=self.sheet.character,
            cast_applied=cast_applied,
        )
        return results[0].instance

    def _assert_lasts_the_sight_time(self, instance: ConditionInstance, since) -> None:
        period = timedelta(seconds=SIGHT_SECONDS)
        self.assertIsNone(instance.rounds_remaining)
        self.assertGreaterEqual(instance.expires_at, since + period)
        self.assertLessEqual(instance.expires_at, timezone.now() + period)

    def test_a_cast_outside_a_fight_runs_out_in_real_time(self) -> None:
        since = timezone.now()
        instance = self._cast(self.technique, 3)

        self.assertEqual(instance.cast_success_level, 3)
        self._assert_lasts_the_sight_time(instance, since)
        sight = sight_values(self.sheet)
        self.assertGreater(sight.aura_sight, 0)
        self.assertGreater(sight.perk_sight, 0)
        self.assertEqual(sight.scar_sight, 0)

        instance.expires_at = timezone.now() - timedelta(seconds=1)
        instance.save(update_fields=["expires_at"])
        # Expired and not yet swept: it reads nothing.
        self.assertFalse(sight_values(self.sheet).senses)
        settled_effects_tick()
        self.assertFalse(ConditionInstance.objects.filter(target=self.sheet.character).exists())

    def test_a_buff_cast_outside_a_fight_runs_out_by_its_rounds(self) -> None:
        since = timezone.now()
        instance = self._cast(self._sight_technique(self._sight_template("<placeholder buff>")), 1)

        lasts = timedelta(seconds=2 * get_settle_config().settled_seconds_per_round)
        self.assertIsNone(instance.rounds_remaining)
        self.assertGreaterEqual(instance.expires_at, since + lasts)
        self.assertLessEqual(instance.expires_at, timezone.now() + lasts)

    def test_a_debuff_cast_on_a_named_npc_in_a_fight_keeps_its_count(self) -> None:
        CombatOpponentFactory(
            encounter=CombatEncounterFactory(), persona=self.sheet.primary_persona
        )
        instance = self._cast(
            self._sight_technique(self._sight_template("<placeholder debuff>")), 1
        )

        self.assertEqual(instance.rounds_remaining, 2)
        self.assertIsNone(instance.expires_at)

    def test_an_offer_accepted_late_lasts_its_full_time(self) -> None:
        instance = self._cast(self._sight_technique(self._sight_template("<placeholder offer>")), 1)
        lasts = instance.expires_at - instance.last_settled_tick_at
        hour_ago = timezone.now() - timedelta(hours=1)
        instance.last_settled_tick_at = hour_ago
        instance.expires_at = hour_ago + lasts
        instance.is_suppressed = instance.awaiting_consent = True
        instance.save()

        since = timezone.now()
        answer_condition_consent(instance, accept=True)

        self.assertGreaterEqual(instance.expires_at, since + lasts)

    def test_a_cast_in_a_scene_round_runs_out_in_real_time(self) -> None:
        SceneRoundParticipantFactory(character_sheet=self.sheet)
        since = timezone.now()

        instance = self._cast(self.technique, 2)

        self._assert_lasts_the_sight_time(instance, since)

    def test_a_cast_in_a_fight_keeps_its_count_until_the_fight_ends(self) -> None:
        encounter = CombatEncounterFactory()
        CombatParticipantFactory(encounter=encounter, character_sheet=self.sheet)
        instance = self._cast(self.technique, 2)

        self.assertEqual(instance.rounds_remaining, 2)
        self.assertIsNone(instance.expires_at)

        since = timezone.now()
        complete_encounter(encounter, outcome=EncounterOutcome.ABANDONED)

        self._assert_lasts_the_sight_time(instance, since)

    def test_a_weaker_later_cast_replaces_the_sight_and_renews_its_time(self) -> None:
        first = self._cast(self.technique, 3)
        first.expires_at = timezone.now() + timedelta(seconds=5)
        first.modifier_level = 9
        first.save(update_fields=["expires_at", "modifier_level"])

        since = timezone.now()
        second = self._cast(self.technique, 1)

        self.assertEqual(second.pk, first.pk)
        self.assertEqual(second.cast_success_level, 1)
        self.assertEqual(second.severity, 1)
        # It counts at the later cast's own level, not the stronger earlier one's.
        self.assertEqual(second.modifier_level, 1)
        self._assert_lasts_the_sight_time(second, since)
        self.assertGreater(sight_values(self.sheet).aura_sight, 0)

    def test_a_later_row_of_the_same_cast_does_not_replace_the_sight(self) -> None:
        rider = TechniqueFactory()
        TechniqueAppliedConditionFactory(
            technique=rider, condition=self.template, target_kind=ConditionTargetKind.SELF
        )
        cast_applied: CastApplied = set()
        first = self._cast(self.technique, 3, cast_applied)
        expires_at = first.expires_at

        self._cast(rider, 3, cast_applied)

        self.assertEqual(first.severity, 3)
        self.assertIsNone(first.rounds_remaining)
        self.assertEqual(first.expires_at, expires_at)

    def test_a_reapplication_with_no_cast_keeps_the_clock(self) -> None:
        instance = self._cast(self.technique, 1)
        expires_at = instance.expires_at

        apply_condition(self.sheet.character, self.template, severity=5)

        self.assertEqual(instance.severity, 5)
        self.assertIsNone(instance.rounds_remaining)
        self.assertEqual(instance.expires_at, expires_at)

    def _wear_a_sight(self):
        worn = self._sight_template("<placeholder worn sight>", sight_reads_true_nature=True)
        ConditionInstanceFactory(target=self.sheet.character, condition=worn, rounds_remaining=None)
        return worn

    def _sights_up(self) -> set:
        now = timezone.now()
        return {
            instance.condition
            for instance in self.sheet.character.conditions.current()
            if is_up(instance, now) and is_sight(instance.condition)
        }

    @tag("regression")
    def test_a_later_cast_of_another_sight_ends_the_earlier_one(self) -> None:
        """Regression for #5403. A later cast replaces the earlier sight, of any kind."""
        scars = self._sight_template("<placeholder scar sight>", sight_reads_scars=True)
        worn = self._wear_a_sight()
        self._cast(self.technique, 3)

        self._cast(self._sight_technique(scars), 1)

        self.assertEqual(self._sights_up(), {scars, worn})

    def test_a_cast_that_applies_no_sight_leaves_the_earlier_one(self) -> None:
        scars = self._sight_template("<placeholder scar sight>", sight_reads_scars=True)
        hard = TechniqueFactory()
        TechniqueAppliedConditionFactory(
            technique=hard,
            condition=scars,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=3,
        )
        self._cast(self.technique, 2)

        apply_technique_conditions(
            technique=hard,
            success_level=1,
            effective_power=1,
            targets_by_kind={ConditionTargetKind.SELF: [self.sheet.character]},
            source_character=self.sheet.character,
        )

        self.assertEqual(self._sights_up(), {self.template})

    def test_one_cast_keeps_both_its_sights_beside_a_worn_one(self) -> None:
        scars = self._sight_template("<placeholder scar sight>", sight_reads_scars=True)
        # Both come from one cast, so the second does not end the first.
        cast_applied: CastApplied = set()
        self._cast(self.technique, 2, cast_applied)
        self._cast(self._sight_technique(scars), 4, cast_applied)
        worn = self._wear_a_sight()

        sight = sight_values(self.sheet)
        self.assertGreater(sight.aura_sight, 0)
        self.assertGreater(sight.scar_sight, 0)
        self.assertGreater(sight.true_sight, 0)
        self.assertEqual(self._sights_up(), {self.template, scars, worn})


@tag("regression")
class SightCastReplyTests(TestCase):
    """Regression for #5403.

    A cast that failed reported the same success as one that put the sight up, so
    "Look with" showed the sight and spent the one-time look roll with no sight there.
    """

    def setUp(self) -> None:
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        profile = RoomProfileFactory()
        sheet = CharacterSheetFactory()
        self.character = sheet.character
        self.character.location = profile.objectdb
        self.character.save()
        SceneFactory(location=profile)
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        sight = ConditionTemplateFactory(
            name="<placeholder cast sight>",
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=2,
            sight_reads_aura=True,
        )
        self.technique = TechniqueFactory(
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueAppliedConditionFactory(
            technique=self.technique, condition=sight, target_kind=ConditionTargetKind.SELF
        )
        grant_technique(sheet.primary_persona, self.technique)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )

    def _cast_reply(self, outcome_name: str) -> dict:
        outcome = CheckOutcome.objects.get(name=outcome_name)
        with force_check_outcome(outcome):
            result = CastTechniqueAction().run(actor=self.character, technique_id=self.technique.pk)
        self.assertTrue(result.success, result.message)
        return result.data

    def test_a_cast_says_whether_a_sight_went_up(self) -> None:
        self.assertEqual(self._cast_reply("Failure"), {"sight_applied": False})
        self.assertEqual(self._cast_reply("Success"), {"sight_applied": True})

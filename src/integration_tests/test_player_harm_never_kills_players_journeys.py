"""Harm one player's character does to another names who did it (#5664).

Damage with no attacker can kill. A player's character never kills another player's
character (ADR-0023, ADR-4418), and that rule reads the harm's source. So each way Ysmay
can harm Hobb has to name Ysmay, both on the Bleeding Out it leaves him with and on
whatever carries the harm there. An NPC's harm is named the same way.

Hobb starts each journey with 1 health and no anima, so any harm below starts him bleeding
out. Every roll fails, which fails the death check and springs a trap.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import override_settings
from evennia.objects.models import ObjectDB

from actions.constants import TargetKind
from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from actions.models import ConsequencePool
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_a_hidden_caster_stays_hidden_journeys import CAST, _TheHiddenCaster
from integration_tests.test_defending_a_room_journeys import WatchhouseCase, exit_between
from integration_tests.test_handling_your_things_journeys import held_item
from world.areas.positioning.constants import PositionKind
from world.areas.positioning.factories import wire_fall_triggers
from world.areas.positioning.models import Position
from world.areas.positioning.plummet_content import ensure_fall_content
from world.areas.positioning.services import force_move_to_position
from world.battles.constants import BattleActionKind, BattleSideRole
from world.battles.resolution import resolve_battle_round
from world.battles.services import (
    add_place,
    add_side,
    add_unit,
    begin_battle_round,
    create_battle,
    declare_battle_action,
    enlist_participant,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget, EffectType, PositionDestination
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_every_check_outcome, make_check_result
from world.combat.interpose_content import ensure_interpose_content
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionDamageOverTimeFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionInstance, ConditionStageOnEntry, ConditionTemplate
from world.conditions.services import apply_condition, bulk_apply_conditions
from world.conditions.types import BulkConditionApplication
from world.currency.services import get_or_create_purse
from world.magic.effect_palette_content import (
    TELEKINESIS_CONDITION_NAME,
    ensure_telekinesis_content,
)
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    LethalDamageAnimaAwardFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima
from world.mechanics.factories import SituationTrapLinkFactory
from world.mechanics.situation_services import instantiate_situation
from world.projects.constants import ProjectKind, ProjectStatus
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.room_features.factories import TrapFactory
from world.scenes.models import PendingSuddenHarm, SceneRound
from world.scenes.round_services import resolve_scene_round
from world.seeds.modifier_values import seed_check_level_baselines, seed_level_seam_tables
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.models import CharacterVitals
from world.vitals.peril_designations import bleed_out_condition_id
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import is_dead, tick_round_for_targets

#: More than any mitigation takes off, so a single blow always gets through to 1 health.
BLOW = 40


def seed_dying() -> None:
    """The tables and pools that turn a lethal blow into Bleeding Out."""
    CheckSystemSetupFactory.create()
    seed_check_level_baselines()
    seed_level_seam_tables()
    seed_survivability_content()


def venom() -> ConditionTemplate:
    """A poison that damages over time."""
    template = ConditionTemplateFactory(name="Venom", is_negative=True)
    ConditionDamageOverTimeFactory(
        condition=template, damage_type=DamageTypeFactory(name="Venom"), base_damage=BLOW
    )
    return template


def pool_of(effect_type: str, *, label: str, **fields: object) -> ConsequencePool:
    """A pool with one consequence whose one effect lands on the target."""
    pool = ConsequencePoolFactory(name=f"{label} pool")
    consequence = ConsequenceFactory(label=label)
    ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
    ConsequenceEffectFactory(
        consequence=consequence,
        effect_type=effect_type,
        target=EffectTarget.TARGET,
        **{"condition_template": None, **fields},
    )
    return pool


def leave_at_deaths_door(character: ObjectDB) -> None:
    """1 health and no anima."""
    CharacterVitals.objects.update_or_create(
        character_sheet=character.sheet_data,
        defaults={"health": 1, "max_health": 100, "base_max_health": 100},
    )
    CharacterAnima.objects.filter(character=character.sheet_data).delete()


def connect(test: JourneyCase, character: ObjectDB):
    """Seat ``character``'s player at the keyboard; the returned patcher's stop takes them away."""
    seated = patch.object(character.sessions, "count", return_value=1)
    seated.start()
    test.addCleanup(seated.stop)
    return seated


class _HarmsMixin:
    """What each journey reads about Hobb."""

    def assert_outlives_the_bleed_out(self, character: ObjectDB) -> None:
        """He is bleeding out, every roll fails to the end of it, and he is alive."""
        with self.every_roll_fails():
            for _ in range(8):
                tick_round_for_targets([character])
        self.assertFalse(is_dead(character.sheet_data))

    def every_roll_fails(self):
        return force_every_check_outcome(CheckOutcome.objects.get(name="Failure"))

    def bleeding_out_source(self, character: ObjectDB) -> int | None:
        """The character his Bleeding Out names; fails when he is not bleeding out."""
        rows = list(
            ConditionInstance.objects.filter(
                target_id=character.pk, condition_id=bleed_out_condition_id()
            ).values_list("source_character_id", flat=True)
        )
        self.assertEqual(len(rows), 1, f"{character.key} is not bleeding out")
        return rows[0]


@override_settings(SEED_SAMPLE_CONTENT=True)
class HarmFromWhatAPlayerUses(_HarmsMixin, JourneyCase):
    """Ysmay uses something on Hobb."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        leave_at_deaths_door(self.hobb)
        connect(self, self.hobb)

    def use_on_hobb(self, pool: ConsequencePool) -> None:
        held_item(
            self.ysmay,
            "Vial",
            is_consumable=False,
            on_use_pool=pool,
            on_use_check_type=None,
            on_use_target_kind=TargetKind.CHARACTER,
        )
        with self.every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.ysmay, "use Vial on Hobb")
        self.assertIn("You use Vial", told)

    def hurting(self) -> ConsequencePool:
        return pool_of(EffectType.DEAL_DAMAGE, label="hurt", damage_amount=BLOW)

    def tick(self) -> None:
        with self.every_roll_fails():
            tick_round_for_targets([self.hobb])

    def test_damage_dealt_at_once_names_her(self) -> None:
        self.use_on_hobb(self.hurting())

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_damage_held_for_an_interposer_still_names_her(self) -> None:
        ensure_interpose_content()

        self.use_on_hobb(self.hurting())

        held = PendingSuddenHarm.objects.get(target_sheet=self.hobb.sheet_data)
        self.assertEqual(held.source_sheet_id, self.ysmay.sheet_data.pk)
        with self.every_roll_fails():
            resolve_scene_round(SceneRound.objects.get(pk=held.scene_round_id))
        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_her_poison_names_her_when_it_ticks(self) -> None:
        template = venom()
        self.use_on_hobb(
            pool_of(EffectType.APPLY_CONDITION, label="poison", condition_template=template)
        )

        self.tick()

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_an_npcs_poison_names_the_npc(self) -> None:
        brute = CharacterSheetFactory().character
        apply_condition(self.hobb, venom(), source_character=brute)

        self.tick()

        self.assertEqual(self.bleeding_out_source(self.hobb), brute.pk)

    def test_a_tick_that_mixes_her_poison_with_an_npcs_is_hers(self) -> None:
        brute = CharacterSheetFactory().character
        rot = ConditionTemplateFactory(name="Rot", is_negative=True)
        ConditionDamageOverTimeFactory(
            condition=rot, damage_type=DamageTypeFactory(name="Rot"), base_damage=BLOW * 2
        )
        apply_condition(self.hobb, rot, source_character=brute)
        self.use_on_hobb(
            pool_of(EffectType.APPLY_CONDITION, label="poison", condition_template=venom())
        )

        self.tick()

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_a_peril_she_lays_directly_names_her(self) -> None:
        peril = ConditionTemplate.objects.get(pk=bleed_out_condition_id())

        self.use_on_hobb(
            pool_of(EffectType.APPLY_CONDITION, label="fell", condition_template=peril)
        )

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_an_npcs_poison_she_tops_up_is_hers(self) -> None:
        template = venom()
        apply_condition(self.hobb, template, source_character=CharacterSheetFactory().character)

        self.use_on_hobb(
            pool_of(EffectType.APPLY_CONDITION, label="poison", condition_template=template)
        )
        self.tick()

        row = ConditionInstance.objects.get(target_id=self.hobb.pk, condition=template)
        self.assertEqual(row.source_persona_id, self.ysmay.sheet_data.primary_persona.pk)
        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_an_npcs_dose_she_tops_up_is_hers(self) -> None:
        template = venom()
        apply_condition(self.hobb, template, source_character=CharacterSheetFactory().character)

        self.use_on_hobb(
            pool_of(
                EffectType.INTOXICATE,
                label="dose",
                condition_template=template,
                intoxication_potency=1,
            )
        )

        row = ConditionInstance.objects.get(target_id=self.hobb.pk, condition=template)
        self.assertEqual(row.source_character_id, self.ysmay.pk)

    def test_a_tick_that_mixes_her_poison_with_his_own_is_hers(self) -> None:
        rot = ConditionTemplateFactory(name="Rot", is_negative=True)
        ConditionDamageOverTimeFactory(
            condition=rot, damage_type=DamageTypeFactory(name="Rot"), base_damage=BLOW
        )
        apply_condition(self.hobb, rot, source_character=self.hobb)
        self.use_on_hobb(
            pool_of(EffectType.APPLY_CONDITION, label="poison", condition_template=venom())
        )

        self.tick()

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_his_own_poison_she_tops_up_is_hers(self) -> None:
        template = venom()
        apply_condition(self.hobb, template, source_character=self.hobb)

        self.use_on_hobb(
            pool_of(EffectType.APPLY_CONDITION, label="poison", condition_template=template)
        )
        self.tick()

        row = ConditionInstance.objects.get(target_id=self.hobb.pk, condition=template)
        self.assertEqual(row.source_character_id, self.ysmay.pk)
        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_drowning_after_a_breath_she_made_him_hold_names_her(self) -> None:
        drowning = venom()
        held = ConditionTemplateFactory(
            name="Held Under",
            is_negative=True,
            holds_breath=True,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=1,
            breath_runs_out_condition=drowning,
        )
        self.use_on_hobb(pool_of(EffectType.APPLY_CONDITION, label="dunk", condition_template=held))

        for _ in range(4):
            if ConditionInstance.objects.filter(
                target_id=self.hobb.pk, condition_id=bleed_out_condition_id()
            ).exists():
                break
            self.tick()

        row = ConditionInstance.objects.get(target_id=self.hobb.pk, condition=drowning)
        self.assertEqual(row.source_character_id, self.ysmay.pk)
        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_a_stage_her_doses_reach_tops_up_an_npcs_rot_in_her_name(self) -> None:
        rot = ConditionTemplateFactory(name="Rot", is_negative=True)
        ConditionDamageOverTimeFactory(condition=rot, damage_type=DamageTypeFactory(name="Rot"))
        apply_condition(self.hobb, rot, source_character=CharacterSheetFactory().character)
        draught = ConditionTemplateFactory(name="Draught")
        ConditionStageFactory(condition=draught, stage_order=1, severity_threshold=1)
        second = ConditionStageFactory(condition=draught, stage_order=2, severity_threshold=2)
        ConditionStageOnEntry.objects.create(stage=second, condition=rot, severity=3)
        dose = pool_of(
            EffectType.INTOXICATE,
            label="dose",
            condition_template=draught,
            intoxication_potency=1,
        )
        held_item(
            self.ysmay,
            "Vial",
            is_consumable=False,
            on_use_pool=dose,
            on_use_check_type=None,
            on_use_target_kind=TargetKind.CHARACTER,
        )

        for _ in range(2):
            with self.every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
                self.telnet(self.ysmay, "use Vial on Hobb")

        row = ConditionInstance.objects.get(target_id=self.hobb.pk, condition=rot)
        self.assertEqual((row.severity, row.source_character_id), (3, self.ysmay.pk))

    def test_a_condition_that_cannot_harm_names_nobody(self) -> None:
        warmed = ConditionTemplateFactory(name="Warmed")
        self.use_on_hobb(
            pool_of(EffectType.APPLY_CONDITION, label="warm", condition_template=warmed)
        )

        row = ConditionInstance.objects.get(target_id=self.hobb.pk, condition=warmed)
        self.assertIsNone(row.source_character_id)

    def test_a_drink_that_damages_over_time_names_who_gave_it(self) -> None:
        template = venom()

        self.use_on_hobb(
            pool_of(
                EffectType.INTOXICATE,
                label="dose",
                condition_template=template,
                intoxication_potency=1,
            )
        )

        row = ConditionInstance.objects.get(target_id=self.hobb.pk, condition=template)
        self.assertEqual(row.source_character_id, self.ysmay.pk)

    def test_a_push_off_a_ledge_names_her(self) -> None:
        ensure_fall_content()
        wire_fall_triggers()
        ground = Position.objects.create(
            room=self.room, name="the floor", kind=PositionKind.PRIMARY
        )
        Position.objects.create(
            room=self.room,
            name="the drop",
            kind=PositionKind.CHASM,
            elevation_anchor=ground,
        )
        for character in (self.ysmay, self.hobb):
            force_move_to_position(character, ground)

        self.use_on_hobb(
            pool_of(
                EffectType.MOVE_TO_POSITION,
                label="shove",
                position_destination=PositionDestination.NAMED,
                position_name="the drop",
            )
        )
        # She is there to catch him, so he falls at the end of the round.
        self.tick()

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)


@override_settings(SEED_SAMPLE_CONTENT=True)
class HarmFromATrap(_HarmsMixin, JourneyCase):
    """Hobb meets a snare in the Lantern that Ysmay's character put there."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        self.room = self.make_room("The Lantern")
        self.profile = RoomProfileFactory(objectdb=self.room)
        self.yard = self.make_room("The Yard")
        self.door = exit_between("door", self.yard, self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        leave_at_deaths_door(self.hobb)
        connect(self, self.hobb)

    def snare(self, effect_type: str, **fields: object) -> ConsequencePool:
        """A trap pool that lands on whoever fails against it."""
        pool = pool_of(effect_type, label="snare", **fields)
        consequence = pool.entries.get().consequence
        # A trap's pool is read by the roll's result: this one lands on a failure.
        consequence.outcome_tier = CheckOutcome.objects.get(name="Failure")
        consequence.save()
        effect = consequence.effects.get()
        effect.target = EffectTarget.SELF
        effect.save()
        return pool

    def conjure(self, pool: ConsequencePool) -> None:
        """A hazard as a cast leaves it: in plain sight and counting down."""
        TrapFactory(
            room_profile=self.profile,
            name="Snare",
            consequence_pool=pool,
            is_hidden=False,
            duration_rounds=3,
            created_by_sheet=self.ysmay.sheet_data,
        )

    def fail_to_disarm_it(self) -> None:
        with self.every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.hobb, "trap disarm Snare")
        self.assertIn("You trigger Snare while trying to disarm it!", told)

    def test_a_conjured_snare_springs_in_her_name(self) -> None:
        self.conjure(self.snare(EffectType.DEAL_DAMAGE, damage_amount=BLOW))

        self.fail_to_disarm_it()

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_a_conjured_snare_that_cannot_kill_names_nobody(self) -> None:
        snagged = ConditionTemplateFactory(name="Snagged", is_negative=True)
        self.conjure(self.snare(EffectType.APPLY_CONDITION, condition_template=snagged))

        self.fail_to_disarm_it()

        row = ConditionInstance.objects.get(target_id=self.hobb.pk, condition=snagged)
        self.assertIsNone(row.source_character_id)

    def test_a_trap_she_placed_as_gm_names_nobody(self) -> None:
        link = SituationTrapLinkFactory(
            name="Snare",
            consequence_pool=self.snare(EffectType.DEAL_DAMAGE, damage_amount=BLOW),
        )
        self.hobb.location = self.yard
        self.hobb.save()
        instantiate_situation(
            link.situation_template, self.room, placed_by_sheet=self.ysmay.sheet_data
        )

        with self.every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.hobb, "door")

        self.assertIn("You trigger Snare!", told)
        self.assertIsNone(self.bleeding_out_source(self.hobb))

    def grip_hobb_onto_a_hidden_snare(
        self, *, source: ObjectDB | None, conjured: bool = False
    ) -> None:
        """``source`` forces Hobb, who has anima to spend, onto a hidden snare: a GM's, or
        one Ysmay ``conjured``."""
        ensure_telekinesis_content()
        start = Position.objects.create(room=self.room, name="the floor", kind=PositionKind.PRIMARY)
        corner = Position.objects.create(
            room=self.room, name="the corner", kind=PositionKind.PRIMARY
        )
        force_move_to_position(self.hobb, start)
        TrapFactory(
            room_profile=self.profile,
            position=corner,
            name="Snare",
            consequence_pool=self.snare(EffectType.DEAL_DAMAGE, damage_amount=BLOW),
            is_hidden=True,
            duration_rounds=3 if conjured else None,
            created_by_sheet=self.ysmay.sheet_data if conjured else None,
        )
        CharacterAnimaFactory(character=self.hobb.sheet_data, current=100, maximum=100)
        LethalDamageAnimaAwardFactory(
            outcome_tier=CheckOutcome.objects.get(name="Failure"),
            percent_blocked=50,
            anima_per_ten_blocked=10,
        )
        grip = BulkConditionApplication(
            target=self.hobb,
            template=ConditionTemplate.get_by_name(TELEKINESIS_CONDITION_NAME),
            cast_destination_id=corner.pk,
        )
        with self.every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            bulk_apply_conditions([grip], source_character=source)

    def hobbs_anima(self) -> int:
        return CharacterAnima.objects.get(character=self.hobb.sheet_data).current

    def test_forcing_him_onto_a_hidden_snare_names_her(self) -> None:
        self.grip_hobb_onto_a_hidden_snare(source=self.ysmay)

        self.assertLess(CharacterVitals.objects.get(character_sheet=self.hobb.sheet_data).health, 0)
        self.assertEqual(self.hobbs_anima(), 100)
        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_an_npc_forcing_him_onto_her_conjured_snare_names_her(self) -> None:
        brute = CharacterSheetFactory().character

        self.grip_hobb_onto_a_hidden_snare(source=brute, conjured=True)

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assertLess(CharacterVitals.objects.get(character_sheet=self.hobb.sheet_data).health, 0)
        self.assertEqual(self.hobbs_anima(), 100)
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_a_snare_nobody_forced_him_onto_can_still_kill_him(self) -> None:
        self.grip_hobb_onto_a_hidden_snare(source=None)

        self.assertLess(self.hobbs_anima(), 100)
        self.assertIsNone(self.bleeding_out_source(self.hobb))
        with self.every_roll_fails():
            for _ in range(8):
                tick_round_for_targets([self.hobb])
        self.assertTrue(is_dead(self.hobb.sheet_data))


@override_settings(SEED_SAMPLE_CONTENT=True)
class HarmFromAPlayersWard(_HarmsMixin, WatchhouseCase):
    """Ysmay raises a ward on her Watchhouse, and Hobb walks back into it."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        exit_between("door", self.yard, self.watchhouse)
        leave_at_deaths_door(self.hobb)
        connect(self, self.hobb)
        self.hobb.location = self.yard
        self.hobb.save()

    def raise_ward(self, line: str) -> None:
        self.telnet(self.ysmay, line)
        project = Project.objects.filter(kind=ProjectKind.ROOM_DEFENSE_INSTALLATION).get(
            status=ProjectStatus.ACTIVE
        )
        purse_total = project.threshold_target * 100
        purse = self.ysmay.sheet_data.purse
        purse.balance = purse_total
        purse.save(update_fields=["balance"])
        self.telnet(self.ysmay, f"project/donate {project.pk}={purse_total}")
        ensure_canonical_check_outcome("Success")
        ensure_canonical_check_outcome("Failure")
        scan_active_projects()

    def walk_in(self) -> None:
        with self.every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.hobb, "door")

    def test_the_wards_blow_names_her_and_his_screen_does_not(self) -> None:
        get_or_create_purse(self.ysmay.sheet_data)
        ResonanceFactory(name="Wrath")
        venom()
        self.raise_ward(f"defense install ward resonance=Wrath condition=Venom damage={BLOW}")

        self.walk_in()

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        poisoned = ConditionInstance.objects.get(target_id=self.hobb.pk, condition__name="Venom")
        self.assertEqual(poisoned.source_character_id, self.ysmay.pk)
        response = self.api(self.account_of(self.hobb)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.hobb.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        shown = [row["source_character_name"] for row in response.json()]
        self.assertGreater(len(shown), 1)
        self.assertEqual(set(shown), {None})
        self.assert_outlives_the_bleed_out(self.hobb)

    def test_an_upgrade_that_leaves_the_damage_keeps_naming_who_set_it(self) -> None:
        get_or_create_purse(self.ysmay.sheet_data)
        ResonanceFactory(name="Wrath")
        self.raise_ward(f"defense install ward resonance=Wrath damage={BLOW}")
        self.raise_ward("defense upgrade ward resonance=Wrath level=2")

        self.walk_in()

        self.assertEqual(self.bleeding_out_source(self.hobb), self.ysmay.pk)
        self.assert_outlives_the_bleed_out(self.hobb)


@override_settings(SEED_SAMPLE_CONTENT=True)
class HarmFromALostBattleAction(_HarmsMixin, JourneyCase):
    """Hobb's strike fails with Ysmay standing against him."""

    def test_the_failure_names_the_player_across_the_field(self) -> None:
        seed_dying()
        room = self.make_room("The Gates")
        ysmay = self.make_player("Ysmay", room=room)
        hobb = self.make_player("Hobb", room=room)
        leave_at_deaths_door(hobb)
        connect(self, hobb)
        battle = create_battle(name="The Gates Fall")
        attackers = add_side(battle=battle, role=BattleSideRole.ATTACKER)
        defenders = add_side(battle=battle, role=BattleSideRole.DEFENDER)
        place = add_place(battle=battle, name="The Gates")
        unit = add_unit(battle=battle, side=defenders, name="Foes", descriptor="infantry")
        participant = enlist_participant(
            battle=battle, character_sheet=hobb.sheet_data, side=attackers, place=place
        )
        enlist_participant(
            battle=battle, character_sheet=ysmay.sheet_data, side=defenders, place=place
        )
        battle_round = begin_battle_round(battle=battle)
        technique = TechniqueFactory(action_template=ActionTemplateFactory(), damage_profile=False)
        CharacterTechniqueFactory(character=hobb.sheet_data, technique=technique)
        declare_battle_action(
            participant=participant,
            action_kind=BattleActionKind.STRIKE,
            technique=technique,
            target_unit=unit,
        )

        with (
            patch("world.battles.resolution.resolve_battle_technique") as strike,
            self.every_roll_fails(),
        ):
            strike.return_value = make_check_result(-BLOW)
            resolve_battle_round(battle_round=battle_round)

        self.assertEqual(self.bleeding_out_source(hobb), ysmay.pk)
        self.assert_outlives_the_bleed_out(hobb)


@override_settings(SEED_SAMPLE_CONTENT=True)
class HiddenPoisonFromACastsOwnPool(_TheHiddenCaster):
    """Brenna's hidden cast has a pool that poisons Cassian, who misses who cast."""

    def cast_at_cassian(self, pool: ConsequencePool) -> None:
        """Brenna's hidden cast, whose own pool lands on Cassian."""
        consequence = pool.entries.get().consequence
        consequence.outcome_tier = CheckOutcome.objects.get(name="Success")
        consequence.save()
        action_template = self.whisper.action_template
        action_template.consequence_pool = pool
        action_template.save()
        # An effect for an ally, so that the cast can be aimed at somebody else.
        TechniqueAppliedConditionFactory(
            technique=self.whisper, target_kind="ally", minimum_success_level=1
        )
        with (
            force_every_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(self.brenna)).post(
                CAST,
                {
                    "scene": self.encounter.scene_id,
                    "initiator_persona": self.brenna.sheet_data.primary_persona.pk,
                    "technique_id": self.whisper.pk,
                    "target_persona": self.cassian.sheet_data.primary_persona.pk,
                    "cast_openly": False,
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.content)

    def test_a_dose_from_her_hidden_cast_carries_the_cast(self) -> None:
        template = venom()

        self.cast_at_cassian(
            pool_of(
                EffectType.INTOXICATE,
                label="hidden dose",
                condition_template=template,
                intoxication_potency=1,
            )
        )

        row = ConditionInstance.objects.get(target_id=self.cassian.pk, condition=template)
        self.assertEqual(
            (row.source_character_id, row.source_technique_id), (self.brenna.pk, self.whisper.pk)
        )

    def test_the_poison_names_her_and_nobody_who_missed_the_cast_reads_it(self) -> None:
        template = venom()
        template.upkeep_anima_per_round = 2
        template.save()
        pool = pool_of(EffectType.APPLY_CONDITION, label="hidden", condition_template=template)
        self.cast_at_cassian(pool)

        row = ConditionInstance.objects.get(target_id=self.cassian.pk, condition=template)
        self.assertEqual(
            (row.source_character_id, row.source_technique_id), (self.brenna.pk, self.whisper.pk)
        )

        # She cannot pay to keep it up, so it lapses in a later round. Upkeep is only
        # taken up for a bearer who has an anima pool of their own.
        CharacterAnima.objects.get_or_create(
            character=self.cassian.sheet_data, defaults={"current": 5, "maximum": 10}
        )
        self.empty_brennas_anima()
        self.play_the_round()

        self.assertReads(self.brenna, "You cannot sustain Venom on Cassian; it lapses.")
        self.assertReads(self.cassian, "The Venom over you lapses.")
        for reader in (self.cassian, self.dara):
            self.assertNeverReads(reader, "Brenna")

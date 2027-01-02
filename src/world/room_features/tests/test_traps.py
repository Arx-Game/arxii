"""Integration tests for dramatic traps (#1051, #520 Phase 6).

A trap is a room-anchored hazard. On entry an armed, not-yet-resolved trap
runs a detection check whose graded outcome is resolved through the trap's
``consequence_pool`` via the shared effect-handler path
(``select_consequence`` -> ``apply_resolution`` -> ``_deal_damage`` ->
``deal_harm``). A success-tier roll carries no damage
consequence (the entrant spots and avoids it); a failure-tier roll fires the
authored damage. Disarm routes the same pool through ``disarm_check_type``.
"""

from unittest.mock import patch

from django.test import TestCase
from evennia import create_object

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.registry import get_action
from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from evennia_extensions.models import RoomProfile
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.services import place_in_position
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_check_outcome
from world.checks.types import ResolutionContext
from world.conditions.factories import DamageTypeFactory
from world.magic.factories import ResonanceFactory, ThreadFactory
from world.magic.services import (
    apply_damage_reduction_from_threads,
    seed_thread_survivability_tuning,
)
from world.mechanics.effect_handlers import apply_effect
from world.mechanics.factories import SituationTemplateFactory, SituationTrapLinkFactory
from world.mechanics.situation_services import instantiate_situation
from world.room_features.factories import TrapFactory
from world.room_features.models import Trap
from world.room_features.trap_services import (
    check_room_traps_on_entry,
    check_traps_at_position,
    search_room_traps,
)
from world.traits.factories import CheckOutcomeFactory
from world.vitals.factories import CharacterVitalsFactory

#: What the spikes' 30 does to a level 1 character. The amount is read as a damage level (3.14,
#: between the middles of levels 3 and 4, 28 and 42.5) and meets the character's toughness (0.5:
#: half of level 1's 18 points). A gap of 2.64 takes 8.6 percent off: 30 x 0.914 is 27.4.
SPIKES_LAND = 27


class _TrapSceneMixin:
    """Builds a character, a room, and one armed spike-trap dealing 30 on failure."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.failure_outcome = CheckOutcomeFactory(name="Trap-Failure", success_level=0)
        cls.success_outcome = CheckOutcomeFactory(name="Trap-Success", success_level=1)

    def setUp(self) -> None:
        self.room_profile = RoomProfileFactory()
        self.room = self.room_profile.objectdb
        self.character = CharacterFactory(db_key="victim")
        self.sheet = CharacterSheetFactory(character=self.character)
        self.vitals = CharacterVitalsFactory(character_sheet=self.sheet, health=100, max_health=100)

        # Consequence pool: a FAILURE-tier consequence dealing 30 self-damage.
        pool = ConsequencePoolFactory()
        consequence = ConsequenceFactory(outcome_tier=self.failure_outcome, character_loss=False)
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.DEAL_DAMAGE,
            target=EffectTarget.SELF,
            damage_amount=30,
            damage_type=DamageTypeFactory(name="trap-spikes"),
        )
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)

        self.trap = TrapFactory(
            room_profile=self.room_profile,
            consequence_pool=pool,
            detect_check_type=CheckTypeFactory(name="Detect Traps"),
            disarm_check_type=CheckTypeFactory(name="Disarm Traps"),
            detect_difficulty_level=1,
            disarm_difficulty_level=1,
        )

    def _health(self) -> int:
        self.vitals.refresh_from_db()
        return self.vitals.health


class TrapModelTest(_TrapSceneMixin, TestCase):
    def test_factory_builds_armed_hidden_undetected_trap(self) -> None:
        assert self.trap.is_armed is True
        assert self.trap.is_hidden is True
        assert self.trap.detected_by.count() == 0
        assert self.trap.room_profile == self.room_profile

    def test_room_profile_reverse_accessor(self) -> None:
        assert list(self.room_profile.traps.all()) == [self.trap]

    def test_position_defaults_to_none(self) -> None:
        assert self.trap.position is None


class TrapEntryResolutionTest(_TrapSceneMixin, TestCase):
    def test_armed_undetected_trap_fires_on_failed_detection(self) -> None:
        with force_check_outcome(self.failure_outcome):
            check_room_traps_on_entry(self.character, self.room)

        assert self._health() == 100 - SPIKES_LAND
        assert self.sheet in self.trap.detected_by.all()

    def test_detection_success_avoids_damage(self) -> None:
        with force_check_outcome(self.success_outcome):
            check_room_traps_on_entry(self.character, self.room)

        assert self._health() == 100
        assert self.sheet in self.trap.detected_by.all()

    def test_already_resolved_trap_does_not_refire(self) -> None:
        self.trap.detected_by.add(self.sheet)
        with force_check_outcome(self.failure_outcome):
            check_room_traps_on_entry(self.character, self.room)

        assert self._health() == 100

    def test_disarmed_trap_does_not_fire(self) -> None:
        self.trap.is_armed = False
        self.trap.save(update_fields=["is_armed"])
        with force_check_outcome(self.failure_outcome):
            check_room_traps_on_entry(self.character, self.room)

        assert self._health() == 100

    def test_room_without_profile_is_noop(self) -> None:
        # A bare object with no room_profile must not raise.
        check_room_traps_on_entry(self.character, self.character)
        assert self._health() == 100


class TrapDisarmActionTest(_TrapSceneMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.character.location = self.room
        self.character.save()
        # Disarm finds only a trap the actor has detected (or that is plain to see).
        self.trap.detected_by.add(self.sheet)

    def test_successful_disarm_disarms_trap(self) -> None:
        action = get_action("disarm_trap")
        with force_check_outcome(self.success_outcome):
            result = action.run(self.character, trap_id=self.trap.pk)

        assert result.success is True
        self.trap.refresh_from_db()
        assert self.trap.is_armed is False
        assert self._health() == 100

    def test_failed_disarm_triggers_trap(self) -> None:
        action = get_action("disarm_trap")
        with force_check_outcome(self.failure_outcome):
            result = action.run(self.character, trap_id=self.trap.pk)

        assert result.success is False
        self.trap.refresh_from_db()
        assert self.trap.is_armed is True
        assert self._health() == 100 - SPIKES_LAND


class TrapMoveIntegrationTest(_TrapSceneMixin, TestCase):
    def test_moving_into_trapped_room_fires_trap(self) -> None:
        with force_check_outcome(self.failure_outcome):
            self.character.move_to(self.room, quiet=True)

        assert self._health() == 100 - SPIKES_LAND


class PositionScopedTrapTest(_TrapSceneMixin, TestCase):
    """Trap.position scoping (#1317): a position-anchored trap only fires there."""

    def setUp(self) -> None:
        super().setUp()
        self.character.location = self.room
        self.character.save()
        self.spike_position = PositionFactory(room=self.room, name="spike_pit")
        self.other_position = PositionFactory(room=self.room, name="safe_spot")
        self.trap.position = self.spike_position
        self.trap.save(update_fields=["position"])

    def test_position_scoped_trap_fires_at_its_own_position(self) -> None:
        place_in_position(self.character, self.spike_position)
        with force_check_outcome(self.failure_outcome):
            check_traps_at_position(self.character, self.spike_position)

        assert self._health() == 100 - SPIKES_LAND
        assert self.sheet in self.trap.detected_by.all()

    def test_position_scoped_trap_does_not_fire_elsewhere(self) -> None:
        place_in_position(self.character, self.other_position)
        with force_check_outcome(self.failure_outcome):
            check_traps_at_position(self.character, self.other_position)

        assert self._health() == 100
        assert self.sheet not in self.trap.detected_by.all()

    def test_room_wide_trap_still_fires_via_check_traps_at_position(self) -> None:
        """A trap with position=None (room-wide) still fires no matter which
        Position within the room is checked — unchanged pre-#1317 semantics,
        now reachable via the position-aware entry point too."""
        self.trap.position = None
        self.trap.save(update_fields=["position"])
        place_in_position(self.character, self.other_position)
        with force_check_outcome(self.failure_outcome):
            check_traps_at_position(self.character, self.other_position)

        assert self._health() == 100 - SPIKES_LAND

    def test_room_entry_still_finds_position_scoped_trap_when_landing_there(self) -> None:
        """check_room_traps_on_entry derives the entrant's landing Position and
        now also checks position-scoped traps anchored there."""
        place_in_position(self.character, self.spike_position)
        with force_check_outcome(self.failure_outcome):
            check_room_traps_on_entry(self.character, self.room)

        assert self._health() == 100 - SPIKES_LAND

    def test_room_entry_does_not_fire_position_scoped_trap_elsewhere(self) -> None:
        place_in_position(self.character, self.other_position)
        with force_check_outcome(self.failure_outcome):
            check_room_traps_on_entry(self.character, self.room)

        assert self._health() == 100


class DealDamageThreadReductionTest(TestCase):
    """Thread-derived DR reduces _deal_damage (trap/effect-handler path) (#1251)."""

    def setUp(self) -> None:
        seed_thread_survivability_tuning()
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.vitals = CharacterVitalsFactory(character_sheet=self.sheet, health=100, max_health=100)
        # Invest threads so the character has non-zero DR.
        ThreadFactory(owner=self.sheet, resonance=ResonanceFactory(), level=10)
        ThreadFactory(owner=self.sheet, resonance=ResonanceFactory(), level=10)

    def _health(self) -> int:
        self.vitals.refresh_from_db()
        return self.vitals.health

    def test_deal_damage_reduced_by_threads(self) -> None:
        """A thread-invested character takes less damage than the raw authored amount."""
        damage_type = DamageTypeFactory(name="trap-fire")
        effect = ConsequenceEffectFactory(
            consequence=ConsequenceFactory(),
            effect_type=EffectType.DEAL_DAMAGE,
            damage_amount=10,
            damage_type=damage_type,
            target=EffectTarget.SELF,
        )
        context = ResolutionContext(character=self.character)

        with patch("world.vitals.harm.services.roll_injuries", autospec=True):
            result = apply_effect(effect, context)

        assert result.applied is True
        # Two level 10 threads score 2, and the tuning row takes 20 x 2 / (2 + 8), 4 of the 10.
        # Any amount below 12.5 reads as damage level 1, and level 1 against a toughness of 0.5
        # loses 32.5 percent: 6 x 0.675 is 4.05.
        self.assertEqual(apply_damage_reduction_from_threads(self.character, 10), 6)
        self.assertEqual(self._health(), 100 - 4)

    def test_deal_damage_unchanged_without_threads(self) -> None:
        """With no threads only toughness lowers the authored damage."""
        sheet_no_threads = CharacterSheetFactory()
        character_no_threads = sheet_no_threads.character
        vitals_no_threads = CharacterVitalsFactory(
            character_sheet=sheet_no_threads, health=100, max_health=100
        )
        damage_type = DamageTypeFactory(name="trap-ice")
        effect = ConsequenceEffectFactory(
            consequence=ConsequenceFactory(),
            effect_type=EffectType.DEAL_DAMAGE,
            damage_amount=15,
            damage_type=damage_type,
            target=EffectTarget.SELF,
        )
        context = ResolutionContext(character=character_no_threads)

        with patch("world.vitals.harm.services.roll_injuries", autospec=True):
            apply_effect(effect, context)

        vitals_no_threads.refresh_from_db()
        # 15 reads as damage level 1.42, and a gap of 0.92 to a toughness of 0.5 takes 26.25
        # percent off: 15 x 0.7375 is 11.06.
        self.assertEqual(vitals_no_threads.health, 100 - 11)


class SituationInstantiatedTrapEntryTest(_TrapSceneMixin, TestCase):
    """A Trap minted by instantiate_situation behaves exactly like a hand-placed one.

    Reuses _TrapSceneMixin's character/vitals/consequence-pool setup, but
    replaces the mixin's TrapFactory-built trap with one minted via
    instantiate_situation from a SituationTrapLink — same pool, same check
    types, same difficulties — so the existing damage assertions apply
    unchanged.
    """

    def setUp(self) -> None:
        super().setUp()
        pool = self.trap.consequence_pool
        detect_check_type = self.trap.detect_check_type
        disarm_check_type = self.trap.disarm_check_type
        self.trap.delete()

        template = SituationTemplateFactory()
        SituationTrapLinkFactory(
            situation_template=template,
            name="Situation Spike Pit",
            consequence_pool=pool,
            detect_check_type=detect_check_type,
            disarm_check_type=disarm_check_type,
            detect_difficulty_level=1,
            disarm_difficulty_level=1,
        )

        instantiate_situation(template, self.room)
        self.trap = self.room_profile.traps.get(name="Situation Spike Pit")

    def test_instantiated_trap_fires_on_failed_detection(self) -> None:
        with force_check_outcome(self.failure_outcome):
            check_room_traps_on_entry(self.character, self.room)

        assert self._health() == 100 - SPIKES_LAND
        assert self.sheet in self.trap.detected_by.all()

    def test_instantiated_trap_detection_success_avoids_damage(self) -> None:
        with force_check_outcome(self.success_outcome):
            check_room_traps_on_entry(self.character, self.room)

        assert self._health() == 100
        assert self.sheet in self.trap.detected_by.all()


class GMPlacedTrapProvenanceTest(TestCase):
    """A GM-placed trap records who placed it, and stops at scene end (#3002)."""

    def setUp(self) -> None:
        super().setUp()
        self.room = create_object("typeclasses.rooms.Room", key="Ambush Site", nohome=True)
        self.room_profile, _ = RoomProfile.objects.get_or_create(objectdb=self.room)

    def test_instantiate_situation_stamps_the_placing_sheet(self) -> None:
        from world.mechanics.factories import (
            SituationTemplateFactory,
            SituationTrapLinkFactory,
        )
        from world.mechanics.situation_services import instantiate_situation

        template = SituationTemplateFactory()
        SituationTrapLinkFactory(situation_template=template, name="Spike Pit")
        sheet = CharacterSheetFactory()

        instantiate_situation(template, self.room, placed_by_sheet=sheet)

        trap = Trap.objects.get(room_profile=self.room_profile, name="Spike Pit")
        assert trap.created_by_sheet_id == sheet.pk

    def test_instantiate_situation_without_a_sheet_leaves_provenance_null(self) -> None:
        from world.mechanics.factories import (
            SituationTemplateFactory,
            SituationTrapLinkFactory,
        )
        from world.mechanics.situation_services import instantiate_situation

        template = SituationTemplateFactory()
        SituationTrapLinkFactory(situation_template=template, name="Spike Pit")

        instantiate_situation(template, self.room)

        trap = Trap.objects.get(room_profile=self.room_profile, name="Spike Pit")
        assert trap.created_by_sheet_id is None

    def test_scene_finish_disarms_gm_traps_and_spares_authored_ones(self) -> None:
        from world.scenes.factories import SceneFactory
        from world.scenes.scene_admin_services import finish_scene_full

        sheet = CharacterSheetFactory()
        gm_trap = TrapFactory(
            room_profile=self.room_profile, name="GM Snare", created_by_sheet=sheet
        )
        authored_trap = TrapFactory(room_profile=self.room_profile, name="Ancient Pit")
        scene = SceneFactory(room=self.room)

        finish_scene_full(scene)

        gm_trap.refresh_from_db()
        authored_trap.refresh_from_db()
        assert gm_trap.is_armed is False
        assert authored_trap.is_armed is True


class GMTrapManagementLifecycleTest(TestCase):
    """Chained end-to-end journey through the whole #3002 GM trap loop, exercising the
    seam every per-task test covered piecemeal: place via ``set_situation`` with an
    active scene, then ``list_room_traps``, ``gm_disarm_trap``, ``arm_trap``, and
    ``finish_scene_full`` in sequence, on the SAME trap instance.
    """

    def setUp(self) -> None:
        super().setUp()
        from world.gm.constants import GMLevel
        from world.gm.factories import GMProfileFactory
        from world.roster.factories import RosterEntryFactory, RosterTenureFactory
        from world.scenes.factories import SceneFactory, SceneParticipationFactory
        from world.scenes.interaction_services import invalidate_active_scene_cache

        self.room = create_object("typeclasses.rooms.Room", key="Ambush Site", nohome=True)
        self.room_profile, _ = RoomProfile.objects.get_or_create(objectdb=self.room)

        self.gm_character = CharacterFactory(db_key="gm", location=self.room)
        CharacterSheetFactory(character=self.gm_character)
        entry = RosterEntryFactory(character_sheet__character=self.gm_character)
        tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
        account = tenure.player_data.account
        self.gm_character.db_account = account
        GMProfileFactory(account=account, level=GMLevel.JUNIOR)
        self.scene = SceneFactory(room=self.room)
        SceneParticipationFactory(scene=self.scene, account=account, is_gm=True)
        invalidate_active_scene_cache(self.room)

        self.template = SituationTemplateFactory()
        SituationTrapLinkFactory(situation_template=self.template, name="Chained Snare")

    def test_place_list_disarm_arm_then_finish_scene(self) -> None:
        from actions.definitions.situations import SetSituationAction
        from actions.definitions.traps import (
            ArmTrapAction,
            GmDisarmTrapAction,
            ListRoomTrapsAction,
        )
        from world.scenes.scene_admin_services import finish_scene_full

        # An admin-authored trap already sits in this room and must be untouched
        # throughout - it has no created_by_sheet, so it is neither GM-scoped nor
        # torn down at scene end.
        authored_trap = TrapFactory(room_profile=self.room_profile, name="Ancient Pit")

        place_result = SetSituationAction().run(
            self.gm_character, situation_template_id=self.template.pk
        )
        assert place_result.success is True
        trap = Trap.objects.get(room_profile=self.room_profile, name="Chained Snare")
        assert trap.created_by_sheet_id == self.gm_character.character_sheet.pk

        list_result = ListRoomTrapsAction().run(self.gm_character)
        assert list_result.success is True
        assert trap.pk in {row["id"] for row in list_result.data["traps"]}

        disarm_result = GmDisarmTrapAction().run(self.gm_character, trap_id=trap.pk)
        assert disarm_result.success is True
        trap.refresh_from_db()
        assert trap.is_armed is False

        arm_result = ArmTrapAction().run(self.gm_character, trap_id=trap.pk)
        assert arm_result.success is True
        trap.refresh_from_db()
        assert trap.is_armed is True

        finish_scene_full(self.scene)

        trap.refresh_from_db()
        authored_trap.refresh_from_db()
        assert trap.is_armed is False
        assert authored_trap.is_armed is True


class NotHiddenTrapBypassTest(_TrapSceneMixin, TestCase):
    """``is_hidden=False`` (#3011) skips the roll entirely, on every detection path."""

    def setUp(self) -> None:
        super().setUp()
        self.trap.is_hidden = False
        self.trap.save(update_fields=["is_hidden"])

    def test_entry_skips_the_roll_and_avoids_damage(self) -> None:
        with patch("world.checks.announce.perform_check") as mock_perform_check:
            check_room_traps_on_entry(self.character, self.room)

        mock_perform_check.assert_not_called()
        assert self._health() == 100
        assert self.sheet in self.trap.detected_by.all()

    def test_position_scoped_entry_also_skips_the_roll(self) -> None:
        self.character.location = self.room
        self.character.save()
        position = PositionFactory(room=self.room, name="obvious-spike-pit")
        self.trap.position = position
        self.trap.save(update_fields=["position"])
        place_in_position(self.character, position)

        with patch("world.checks.announce.perform_check") as mock_perform_check:
            check_traps_at_position(self.character, position)

        mock_perform_check.assert_not_called()
        assert self._health() == 100
        assert self.sheet in self.trap.detected_by.all()


class TrapEntryMessagingTest(_TrapSceneMixin, TestCase):
    """The detector-only entry message (#3011) names what happened."""

    def test_spotting_the_trap_messages_the_detector(self) -> None:
        with (
            force_check_outcome(self.success_outcome),
            patch.object(self.character, "msg") as mock_msg,
        ):
            check_room_traps_on_entry(self.character, self.room)

        mock_msg.assert_called_once()
        (message,) = mock_msg.call_args.args
        assert self.trap.name in message
        assert "spot" in message.lower()

    def test_triggering_the_trap_messages_the_detector(self) -> None:
        with (
            force_check_outcome(self.failure_outcome),
            patch.object(self.character, "msg") as mock_msg,
        ):
            check_room_traps_on_entry(self.character, self.room)

        mock_msg.assert_called_once()
        (message,) = mock_msg.call_args.args
        assert self.trap.name in message
        assert "trigger" in message.lower()

    def test_not_hidden_trap_sends_no_entry_message(self) -> None:
        self.trap.is_hidden = False
        self.trap.save(update_fields=["is_hidden"])
        with patch.object(self.character, "msg") as mock_msg:
            check_room_traps_on_entry(self.character, self.room)

        mock_msg.assert_not_called()


class SearchRoomTrapsServiceTest(_TrapSceneMixin, TestCase):
    """``search_room_traps`` (#3011) — the deliberate-search sibling of entry detection."""

    def test_hidden_armed_trap_detected_on_success(self) -> None:
        with force_check_outcome(self.success_outcome):
            found = search_room_traps(
                self.character, self.room_profile, self.trap.detect_check_type
            )

        assert found == [self.trap]
        assert self.sheet in self.trap.detected_by.all()

    def test_hidden_armed_trap_not_detected_on_failure(self) -> None:
        # A dedicated miss tier, not the mixin's entry-focused failure_outcome:
        # search_room_traps reads a plain (non-pool) detection check, whose
        # success/failure is the generic success_level-sign convention
        # (matching SearchAction._detect_concealed_characters and clue search)
        # -- unlike entry/disarm, which key off whether the pool has a matching
        # consequence row for the rolled tier, regardless of its sign.
        miss = CheckOutcomeFactory(name="Trap-Search-Miss", success_level=-1)
        with force_check_outcome(miss):
            found = search_room_traps(
                self.character, self.room_profile, self.trap.detect_check_type
            )

        assert found == []
        assert self.sheet not in self.trap.detected_by.all()
        # A failed SEARCH never fires the trap's consequence — only physically
        # entering (or a failed disarm) can trigger it.
        assert self._health() == 100

    def test_not_hidden_trap_is_not_a_search_candidate(self) -> None:
        self.trap.is_hidden = False
        self.trap.save(update_fields=["is_hidden"])

        with patch("world.checks.services.perform_check_with_modifiers") as mock_perform_check:
            found = search_room_traps(
                self.character, self.room_profile, self.trap.detect_check_type
            )

        mock_perform_check.assert_not_called()
        assert found == []

    def test_already_detected_trap_is_not_a_search_candidate(self) -> None:
        self.trap.detected_by.add(self.sheet)

        with patch("world.checks.services.perform_check_with_modifiers") as mock_perform_check:
            found = search_room_traps(
                self.character, self.room_profile, self.trap.detect_check_type
            )

        mock_perform_check.assert_not_called()
        assert found == []

    def test_disarmed_trap_is_not_a_search_candidate(self) -> None:
        self.trap.is_armed = False
        self.trap.save(update_fields=["is_armed"])

        with patch("world.checks.services.perform_check_with_modifiers") as mock_perform_check:
            found = search_room_traps(
                self.character, self.room_profile, self.trap.detect_check_type
            )

        mock_perform_check.assert_not_called()
        assert found == []

    def test_sheet_less_searcher_returns_empty(self) -> None:
        bare_character = CharacterFactory(db_key="no-sheet")

        found = search_room_traps(bare_character, self.room_profile, self.trap.detect_check_type)

        assert found == []

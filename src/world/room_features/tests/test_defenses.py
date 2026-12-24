"""Tests for the #2177 defense models (bars/ward/alarm)."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from evennia_extensions.models import ExitProfile, RoomProfile
from world.locations.constants import LocationRole
from world.room_features.constants import (
    EXIT_BARS_MAX_LEVEL,
    ROOM_ALARM_MAX_LEVEL,
    ROOM_WARD_MAX_LEVEL,
    DefenseKind,
)
from world.room_features.models import ExitBarsDetails, RoomAlarmDetails, RoomWardDetails


class ExitBarsDetailsTests(TestCase):
    def test_one_bars_row_per_exit_independent_of_room_features(self):
        room = ObjectDBFactory(db_key="BarsRoom", db_typeclass_path="typeclasses.rooms.Room")
        dest = ObjectDBFactory(db_key="BarsDest", db_typeclass_path="typeclasses.rooms.Room")
        exit_obj = ObjectDBFactory(db_key="north", db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = dest
        exit_obj.save()
        exit_profile = ExitProfile.get_or_create_for_exit(exit_obj)
        bars = ExitBarsDetails.objects.create(exit_profile=exit_profile, level=2)
        assert bars.level == 2
        assert ExitBarsDetails.objects.filter(exit_profile=exit_profile).active().count() == 1

    def test_dissolved_bars_excluded_from_active(self):
        from django.utils import timezone

        room = ObjectDBFactory(db_key="BarsRoom2", db_typeclass_path="typeclasses.rooms.Room")
        dest = ObjectDBFactory(db_key="BarsDest2", db_typeclass_path="typeclasses.rooms.Room")
        exit_obj = ObjectDBFactory(db_key="south", db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = dest
        exit_obj.save()
        exit_profile = ExitProfile.get_or_create_for_exit(exit_obj)
        bars = ExitBarsDetails.objects.create(
            exit_profile=exit_profile, dissolved_at=timezone.now()
        )
        assert not ExitBarsDetails.objects.filter(exit_profile=exit_profile).active().exists()
        assert ExitBarsDetails.objects.filter(pk=bars.pk).exists()


class ReinstallingBarsTests(TestCase):
    @tag("regression")
    def test_reinstall_after_bars_destroyed(self):
        """Regression for #5350. Bars an exit lost to destruction can be installed again.

        The bars row is one per exit and a destroyed row stays (it is dissolved, not deleted),
        so installing new bars made a second row and broke the one-per-exit key.
        """
        from django.utils import timezone

        from world.room_features.services import _install_or_level_bars

        room = ObjectDBFactory(db_key="BarsRoom3", db_typeclass_path="typeclasses.rooms.Room")
        dest = ObjectDBFactory(db_key="BarsDest3", db_typeclass_path="typeclasses.rooms.Room")
        exit_obj = ObjectDBFactory(db_key="east", db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = dest
        exit_obj.save()
        exit_profile = ExitProfile.get_or_create_for_exit(exit_obj)
        ExitBarsDetails.objects.create(
            exit_profile=exit_profile, level=1, dissolved_at=timezone.now()
        )

        _install_or_level_bars(exit_profile, 3)

        bars = ExitBarsDetails.objects.get(exit_profile=exit_profile)
        assert bars.dissolved_at is None
        assert bars.level == 3


class RoomWardAlarmCoexistenceTests(TestCase):
    def test_ward_and_alarm_and_room_feature_coexist(self):
        from world.room_features.constants import RoomFeatureServiceStrategy
        from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory

        room_profile = RoomProfileFactory()
        kind = RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.LAB)
        RoomFeatureInstanceFactory(room_profile=room_profile, feature_kind=kind)

        from world.magic.factories import ResonanceFactory

        resonance = ResonanceFactory()
        ward = RoomWardDetails.objects.create(room_profile=room_profile, resonance=resonance)
        alarm = RoomAlarmDetails.objects.create(room_profile=room_profile)

        assert ward.room_profile_id == room_profile.pk
        assert alarm.room_profile_id == room_profile.pk
        # RoomFeatureInstance still active -- the three models don't collide.
        assert room_profile.feature_instance.feature_kind_id == kind.pk


class DefenseConstantsTests(TestCase):
    def test_max_levels_are_five(self):
        assert EXIT_BARS_MAX_LEVEL == 5
        assert ROOM_WARD_MAX_LEVEL == 5
        assert ROOM_ALARM_MAX_LEVEL == 5

    def test_defense_kind_choices(self):
        assert set(DefenseKind.values) == {"EXIT_BARS", "ROOM_WARD", "ROOM_ALARM"}


class DefenseProgressionDetailsTests(TestCase):
    def _project(self):
        from datetime import timedelta

        from django.utils import timezone

        from world.character_sheets.factories import CharacterSheetFactory
        from world.projects.constants import CompletionMode, ProjectKind
        from world.projects.models import Project
        from world.scenes.factories import PersonaFactory

        sheet = CharacterSheetFactory()
        persona = PersonaFactory(character_sheet=sheet)
        return Project.objects.create(
            kind=ProjectKind.ROOM_DEFENSE_INSTALLATION,
            completion_mode=CompletionMode.SINGLE_THRESHOLD,
            owner_persona=persona,
            threshold_target=500,
            started_at=timezone.now(),
            time_limit=timezone.now() + timedelta(days=7),
        )

    def test_bars_progression_targets_exit_profile_only(self):
        from world.room_features.models import DefenseProgressionDetails

        room = ObjectDBFactory(db_key="ProgRoom", db_typeclass_path="typeclasses.rooms.Room")
        dest = ObjectDBFactory(db_key="ProgDest", db_typeclass_path="typeclasses.rooms.Room")
        exit_obj = ObjectDBFactory(db_key="up", db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = dest
        exit_obj.save()
        exit_profile = ExitProfile.get_or_create_for_exit(exit_obj)
        project = self._project()
        details = DefenseProgressionDetails.objects.create(
            project=project,
            defense_kind=DefenseKind.EXIT_BARS,
            target_exit_profile=exit_profile,
            target_level=1,
        )
        assert details.target_room_profile is None

    def test_ward_progression_targets_room_profile_and_resonance(self):
        from world.magic.factories import ResonanceFactory
        from world.room_features.models import DefenseProgressionDetails

        room_profile = RoomProfileFactory()
        resonance = ResonanceFactory()
        project = self._project()
        details = DefenseProgressionDetails.objects.create(
            project=project,
            defense_kind=DefenseKind.ROOM_WARD,
            target_room_profile=room_profile,
            target_level=1,
            resonance=resonance,
        )
        assert details.target_exit_profile is None
        assert details.resonance_id == resonance.pk


class CompleteDefenseInstallationTests(TestCase):
    def _project(self, threshold=500):
        from datetime import timedelta

        from django.utils import timezone

        from world.character_sheets.factories import CharacterSheetFactory
        from world.projects.constants import CompletionMode, ProjectKind
        from world.projects.models import Project
        from world.scenes.factories import PersonaFactory

        sheet = CharacterSheetFactory()
        persona = PersonaFactory(character_sheet=sheet)
        return Project.objects.create(
            kind=ProjectKind.ROOM_DEFENSE_INSTALLATION,
            completion_mode=CompletionMode.SINGLE_THRESHOLD,
            owner_persona=persona,
            threshold_target=threshold,
            started_at=timezone.now(),
            time_limit=timezone.now() + timedelta(days=7),
        )

    def test_completes_bars_install(self):
        from world.room_features.models import DefenseProgressionDetails, ExitBarsDetails
        from world.room_features.services import complete_defense_installation

        room = ObjectDBFactory(db_key="CDIRoom", db_typeclass_path="typeclasses.rooms.Room")
        dest = ObjectDBFactory(db_key="CDIDest", db_typeclass_path="typeclasses.rooms.Room")
        exit_obj = ObjectDBFactory(db_key="down", db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = dest
        exit_obj.save()
        exit_profile = ExitProfile.get_or_create_for_exit(exit_obj)
        project = self._project()
        DefenseProgressionDetails.objects.create(
            project=project,
            defense_kind=DefenseKind.EXIT_BARS,
            target_exit_profile=exit_profile,
            target_level=1,
        )
        complete_defense_installation(project)
        assert ExitBarsDetails.objects.filter(exit_profile=exit_profile).active().exists()

    def test_completes_ward_install_with_resonance(self):
        from world.magic.factories import ResonanceFactory
        from world.room_features.models import DefenseProgressionDetails, RoomWardDetails
        from world.room_features.services import complete_defense_installation

        room_profile = RoomProfileFactory()
        resonance = ResonanceFactory()
        project = self._project()
        DefenseProgressionDetails.objects.create(
            project=project,
            defense_kind=DefenseKind.ROOM_WARD,
            target_room_profile=room_profile,
            target_level=1,
            resonance=resonance,
        )
        complete_defense_installation(project)
        ward = RoomWardDetails.objects.filter(room_profile=room_profile).active().first()
        assert ward is not None
        assert ward.resonance_id == resonance.pk

    def test_upgrade_bumps_level_not_downgrade(self):
        from world.room_features.models import DefenseProgressionDetails, RoomAlarmDetails
        from world.room_features.services import complete_defense_installation

        room_profile = RoomProfileFactory()
        RoomAlarmDetails.objects.create(room_profile=room_profile, level=2)
        project = self._project()
        DefenseProgressionDetails.objects.create(
            project=project,
            defense_kind=DefenseKind.ROOM_ALARM,
            target_room_profile=room_profile,
            target_level=1,
        )
        complete_defense_installation(project)
        alarm = RoomAlarmDetails.objects.get(room_profile=room_profile)
        assert alarm.level == 2  # unchanged -- target_level (1) is not an upgrade


class ReactToUnauthorizedEntryTests(TestCase):
    def _room_ward_and_intruder(self, *, condition=None, damage=0):
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import ResonanceFactory
        from world.room_features.models import RoomWardDetails
        from world.scenes.factories import PersonaFactory

        room = ObjectDBFactory(db_key="ReactRoom", db_typeclass_path="typeclasses.rooms.Room")
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        resonance = ResonanceFactory()
        ward = RoomWardDetails.objects.create(
            room_profile=room_profile,
            resonance=resonance,
            reaction_condition=condition,
            reaction_damage_amount=damage,
        )
        intruder = ObjectDBFactory(
            db_key="ReactMallory", db_typeclass_path="typeclasses.characters.Character"
        )
        intruder.location = room
        intruder.save()
        sheet = CharacterSheetFactory(character=intruder)
        PersonaFactory(character_sheet=sheet)
        return room, ward, intruder

    def test_ward_applies_condition_to_unauthorized_entrant(self):
        from world.conditions.factories import ConditionTemplateFactory
        from world.room_features.services import react_to_unauthorized_entry

        condition = ConditionTemplateFactory()
        room, _ward, intruder = self._room_ward_and_intruder(condition=condition)
        react_to_unauthorized_entry(intruder, room)
        assert intruder.condition_instances.filter(condition=condition).exists()

    def test_ward_lapsed_does_not_react(self):
        from django.utils import timezone

        from world.conditions.factories import ConditionTemplateFactory
        from world.room_features.services import react_to_unauthorized_entry

        condition = ConditionTemplateFactory()
        room, ward, intruder = self._room_ward_and_intruder(condition=condition)
        ward.lapsed_at = timezone.now()
        ward.save(update_fields=["lapsed_at"])
        react_to_unauthorized_entry(intruder, room)
        assert not intruder.condition_instances.filter(condition=condition).exists()

    def test_owner_entering_does_not_trigger_ward(self):
        from world.character_sheets.factories import CharacterSheetFactory
        from world.conditions.factories import ConditionTemplateFactory
        from world.locations.services import transfer_ownership
        from world.room_features.services import react_to_unauthorized_entry
        from world.scenes.factories import PersonaFactory

        condition = ConditionTemplateFactory()
        room, _ward, _intruder = self._room_ward_and_intruder(condition=condition)
        room_profile = RoomProfile.objects.get(objectdb=room)
        owner = ObjectDBFactory(
            db_key="ReactOwner", db_typeclass_path="typeclasses.characters.Character"
        )
        owner.location = room
        owner.save()
        owner_sheet = CharacterSheetFactory(character=owner)
        owner_persona = PersonaFactory(character_sheet=owner_sheet)
        owner_sheet.active_persona = owner_persona
        owner_sheet.save(update_fields=["active_persona"])
        transfer_ownership(room_profile=room_profile, to_persona=owner_persona)

        react_to_unauthorized_entry(owner, room)
        assert not owner.condition_instances.filter(condition=condition).exists()

    def test_alarm_notifies_owner(self):
        from world.character_sheets.factories import CharacterSheetFactory
        from world.locations.services import transfer_ownership
        from world.narrative.models import NarrativeMessageDelivery
        from world.room_features.models import RoomAlarmDetails
        from world.room_features.services import react_to_unauthorized_entry
        from world.scenes.factories import PersonaFactory

        room = ObjectDBFactory(db_key="AlarmRoom", db_typeclass_path="typeclasses.rooms.Room")
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        owner_sheet = CharacterSheetFactory()
        owner_persona = PersonaFactory(character_sheet=owner_sheet)
        transfer_ownership(room_profile=room_profile, to_persona=owner_persona)
        RoomAlarmDetails.objects.create(room_profile=room_profile)

        intruder = ObjectDBFactory(
            db_key="AlarmMallory", db_typeclass_path="typeclasses.characters.Character"
        )
        intruder.location = room
        intruder.save()
        intruder_sheet = CharacterSheetFactory(character=intruder)
        PersonaFactory(character_sheet=intruder_sheet)

        react_to_unauthorized_entry(intruder, room)
        assert NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=owner_sheet
        ).exists()

    def test_ward_damage_debits_intruder_health(self):
        """``reaction_damage_amount`` genuinely debits health via ``arm_or_apply_sudden_harm``.

        Regression guard for #1228/PR #1285: a prior damage path silently no-op'd
        because it never wrote the debit through to ``vitals.health`` before running
        consequences. Asserting only "no exception raised" would not have caught
        that -- assert the actual health drop.
        """
        from world.room_features.services import react_to_unauthorized_entry
        from world.vitals.factories import CharacterVitalsFactory

        room, _ward, intruder = self._room_ward_and_intruder(damage=15)
        vitals = CharacterVitalsFactory(
            character_sheet=intruder.sheet_data, health=100, max_health=100
        )

        react_to_unauthorized_entry(intruder, room)

        vitals.refresh_from_db()
        # 15 reads as damage level 1.42, and a gap of 0.92 to a level 1 intruder's toughness
        # (0.5) takes 26.25 percent off: 15 x 0.7375 is 11.06.
        assert vitals.health == 100 - 11

    def test_alarm_message_is_identity_transparent(self):
        """``RoomAlarmDetails`` is identity-transparent (ADR-0083): neither the
        owner notification body nor the room echo may ever contain the
        intruder's name/key.
        """
        from world.character_sheets.factories import CharacterSheetFactory
        from world.locations.services import transfer_ownership
        from world.narrative.models import NarrativeMessageDelivery
        from world.room_features.models import RoomAlarmDetails
        from world.room_features.services import react_to_unauthorized_entry
        from world.scenes.factories import PersonaFactory

        room = ObjectDBFactory(
            db_key="AlarmIdentityRoom", db_typeclass_path="typeclasses.rooms.Room"
        )
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        owner_sheet = CharacterSheetFactory()
        owner_persona = PersonaFactory(character_sheet=owner_sheet)
        transfer_ownership(room_profile=room_profile, to_persona=owner_persona)
        RoomAlarmDetails.objects.create(room_profile=room_profile)

        intruder = ObjectDBFactory(
            db_key="IdentityMallory", db_typeclass_path="typeclasses.characters.Character"
        )
        intruder.location = room
        intruder.save()
        intruder_sheet = CharacterSheetFactory(character=intruder)
        PersonaFactory(character_sheet=intruder_sheet)

        with patch.object(room, "msg_contents") as room_msg_contents:
            react_to_unauthorized_entry(intruder, room)
            echo_text = room_msg_contents.call_args.args[0]
        assert intruder.db_key not in echo_text

        delivery = NarrativeMessageDelivery.objects.get(recipient_character_sheet=owner_sheet)
        assert intruder.db_key not in delivery.message.body

    def test_alarm_notifies_tenant_when_no_ownership_row(self):
        """A tenant-only room (no LocationOwnership row anywhere in the cascade --
        the shape of a StartingArea.grants_residence_tenancy home) still delivers
        the alarm notification to the tenant persona (#2177 whole-branch review,
        Important #1).
        """
        from world.character_sheets.factories import CharacterSheetFactory
        from world.locations.services import grant_tenancy
        from world.narrative.models import NarrativeMessageDelivery
        from world.room_features.models import RoomAlarmDetails
        from world.room_features.services import react_to_unauthorized_entry
        from world.scenes.factories import PersonaFactory

        room = ObjectDBFactory(db_key="AlarmTenantRoom", db_typeclass_path="typeclasses.rooms.Room")
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        tenant_sheet = CharacterSheetFactory()
        tenant_persona = PersonaFactory(character_sheet=tenant_sheet)
        grant_tenancy(
            kind=LocationRole.TENANT, room_profile=room_profile, tenant_persona=tenant_persona
        )
        RoomAlarmDetails.objects.create(room_profile=room_profile)

        intruder = ObjectDBFactory(
            db_key="TenantAlarmMallory", db_typeclass_path="typeclasses.characters.Character"
        )
        intruder.location = room
        intruder.save()
        intruder_sheet = CharacterSheetFactory(character=intruder)
        PersonaFactory(character_sheet=intruder_sheet)

        react_to_unauthorized_entry(intruder, room)
        assert NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=tenant_sheet
        ).exists()

    def test_alarm_org_holder_does_not_crash_or_notify(self):
        """``_trigger_alarm`` no-ops (does not crash) when the room's owner is an
        Organization -- only a Persona holder gets notified (#2177 Task 8 fix).
        """
        from world.character_sheets.factories import CharacterSheetFactory
        from world.locations.services import transfer_ownership
        from world.narrative.models import NarrativeMessageDelivery
        from world.room_features.models import RoomAlarmDetails
        from world.room_features.services import react_to_unauthorized_entry
        from world.scenes.factories import PersonaFactory
        from world.societies.factories import OrganizationFactory

        room = ObjectDBFactory(db_key="AlarmOrgRoom", db_typeclass_path="typeclasses.rooms.Room")
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        org = OrganizationFactory()
        transfer_ownership(room_profile=room_profile, to_organization=org)
        RoomAlarmDetails.objects.create(room_profile=room_profile)

        intruder = ObjectDBFactory(
            db_key="OrgMallory", db_typeclass_path="typeclasses.characters.Character"
        )
        intruder.location = room
        intruder.save()
        intruder_sheet = CharacterSheetFactory(character=intruder)
        PersonaFactory(character_sheet=intruder_sheet)

        react_to_unauthorized_entry(intruder, room)  # must not raise

        assert not NarrativeMessageDelivery.objects.exists()


class RoomWardUpkeepTickTests(TestCase):
    def _ward(self, *, level=1, reserve=0):
        from world.magic.factories import ResonanceFactory
        from world.room_features.models import RoomWardDetails

        room_profile = RoomProfileFactory()
        resonance = ResonanceFactory()
        return RoomWardDetails.objects.create(
            room_profile=room_profile, resonance=resonance, level=level, resonance_reserve=reserve
        )

    def test_tick_drains_reserve_by_level_scaled_amount(self):
        from world.room_features.services import room_ward_upkeep_tick

        ward = self._ward(level=2, reserve=100)
        room_ward_upkeep_tick()
        ward.refresh_from_db()
        assert ward.resonance_reserve == 90  # 2 * 5 drained
        assert ward.lapsed_at is None

    def test_tick_lapses_ward_when_reserve_depleted(self):
        from world.room_features.services import room_ward_upkeep_tick

        ward = self._ward(level=1, reserve=2)
        room_ward_upkeep_tick()
        ward.refresh_from_db()
        assert ward.resonance_reserve == 0
        assert ward.lapsed_at is not None

    def test_tick_skips_dissolved_wards(self):
        from django.utils import timezone

        from world.room_features.services import room_ward_upkeep_tick

        ward = self._ward(level=1, reserve=100)
        ward.dissolved_at = timezone.now()
        ward.save(update_fields=["dissolved_at"])
        room_ward_upkeep_tick()
        ward.refresh_from_db()
        assert ward.resonance_reserve == 100  # untouched

    def test_tick_is_noop_for_already_lapsed_ward(self):
        from django.utils import timezone

        from world.room_features.services import room_ward_upkeep_tick

        ward = self._ward(level=1, reserve=0)
        original_lapsed_at = timezone.now()
        ward.lapsed_at = original_lapsed_at
        ward.save(update_fields=["lapsed_at"])

        room_ward_upkeep_tick()

        ward.refresh_from_db()
        assert ward.lapsed_at == original_lapsed_at  # not re-stamped
        assert ward.resonance_reserve == 0  # not re-clamped/modified

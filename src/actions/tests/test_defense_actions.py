"""Tests for the #2177 defense install/upgrade/fund Actions."""

from __future__ import annotations

from django.test import TestCase

from actions.definitions.room_features import StartDefenseInstallationAction
from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from evennia_extensions.models import RoomProfile
from world.character_sheets.factories import CharacterSheetFactory
from world.locations.services import transfer_ownership
from world.room_features.constants import DefenseKind
from world.scenes.factories import PersonaFactory


class StartDefenseInstallationActionTests(TestCase):
    def _owner_actor_and_room(self):
        room = ObjectDBFactory(db_key="SDIRoom", db_typeclass_path="typeclasses.rooms.Room")
        account = AccountFactory(username="sdi_account")
        actor = CharacterFactory(db_key="SDIAlice", location=room)
        actor.db_account = account
        actor.save()
        sheet = CharacterSheetFactory(character=actor)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        transfer_ownership(room_profile=room_profile, to_persona=persona)
        return actor, room, room_profile

    def test_install_bars_on_exit(self):
        actor, room, _room_profile = self._owner_actor_and_room()
        dest = ObjectDBFactory(db_key="SDIDest", db_typeclass_path="typeclasses.rooms.Room")
        exit_obj = ObjectDBFactory(db_key="east", db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = dest
        exit_obj.save()

        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.EXIT_BARS,
            target_level=1,
            exit=exit_obj,
        )
        assert result.success
        from world.projects.models import Project

        assert Project.objects.filter(pk=result.data["project_id"]).exists()

    def test_install_ward_requires_resonance(self):
        actor, _room, _room_profile = self._owner_actor_and_room()
        result = StartDefenseInstallationAction().run(
            actor=actor, defense_kind=DefenseKind.ROOM_WARD, target_level=1
        )
        assert not result.success

    def test_install_ward_with_resonance(self):
        from world.magic.factories import ResonanceFactory

        actor, _room, _room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
        )
        assert result.success

    def test_install_alarm(self):
        actor, _room, _room_profile = self._owner_actor_and_room()
        result = StartDefenseInstallationAction().run(
            actor=actor, defense_kind=DefenseKind.ROOM_ALARM, target_level=1
        )
        assert result.success

    def test_non_owner_cannot_install(self):
        room = ObjectDBFactory(db_key="SDIRoom2", db_typeclass_path="typeclasses.rooms.Room")
        account = AccountFactory(username="sdi_account2")
        actor = CharacterFactory(db_key="SDIBob", location=room)
        actor.db_account = account
        actor.save()
        sheet = CharacterSheetFactory(character=actor)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])
        result = StartDefenseInstallationAction().run(
            actor=actor, defense_kind=DefenseKind.ROOM_ALARM, target_level=1
        )
        assert not result.success

    def test_level_exceeding_max_rejected(self):
        actor, _room, _room_profile = self._owner_actor_and_room()
        result = StartDefenseInstallationAction().run(
            actor=actor, defense_kind=DefenseKind.ROOM_ALARM, target_level=99
        )
        assert not result.success

    def test_install_alarm_not_an_upgrade_rejected(self):
        from world.room_features.models import RoomAlarmDetails

        actor, _room, room_profile = self._owner_actor_and_room()
        RoomAlarmDetails.objects.create(room_profile=room_profile, level=1)

        result = StartDefenseInstallationAction().run(
            actor=actor, defense_kind=DefenseKind.ROOM_ALARM, target_level=1
        )
        assert result.success is False

    def test_install_bars_not_an_upgrade_rejected(self):
        from evennia_extensions.models import ExitProfile
        from world.room_features.models import ExitBarsDetails

        actor, room, _room_profile = self._owner_actor_and_room()
        dest = ObjectDBFactory(db_key="SDIDest2", db_typeclass_path="typeclasses.rooms.Room")
        exit_obj = ObjectDBFactory(db_key="west", db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = dest
        exit_obj.save()
        exit_profile = ExitProfile.get_or_create_for_exit(exit_obj)
        ExitBarsDetails.objects.create(exit_profile=exit_profile, level=1)

        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.EXIT_BARS,
            target_level=1,
            exit=exit_obj,
        )
        assert result.success is False

    def test_install_bars_via_exit_id_kwarg(self):
        actor, room, _room_profile = self._owner_actor_and_room()
        dest = ObjectDBFactory(db_key="SDIDest3", db_typeclass_path="typeclasses.rooms.Room")
        exit_obj = ObjectDBFactory(db_key="up", db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = dest
        exit_obj.save()

        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.EXIT_BARS,
            target_level=1,
            exit_id=exit_obj.pk,
        )
        assert result.success
        from world.projects.models import Project

        assert Project.objects.filter(pk=result.data["project_id"]).exists()


class WardReactionConditionInstallTests(TestCase):
    """Tests for the #2280 ward reaction condition + damage wiring."""

    def _owner_actor_and_room(self):
        room = ObjectDBFactory(db_key="WardReactRoom", db_typeclass_path="typeclasses.rooms.Room")
        account = AccountFactory(username="ward_react")
        actor = CharacterFactory(db_key="WardReactAlice", location=room)
        actor.db_account = account
        actor.save()
        sheet = CharacterSheetFactory(character=actor)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        transfer_ownership(room_profile=room_profile, to_persona=persona)
        return actor, room, room_profile

    def _negative_condition(self):
        from world.conditions.factories import (
            ConditionCategoryFactory,
            ConditionTemplateFactory,
        )

        category = ConditionCategoryFactory()
        return ConditionTemplateFactory(name="Burning", category=category, is_negative=True)

    def _positive_condition(self):
        from world.conditions.factories import (
            ConditionCategoryFactory,
            ConditionTemplateFactory,
        )

        category = ConditionCategoryFactory()
        return ConditionTemplateFactory(name="Empowered", category=category, is_negative=False)

    def test_install_ward_with_condition_and_damage(self):
        from world.magic.factories import ResonanceFactory

        actor, _room, _room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        condition = self._negative_condition()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
            reaction_condition=condition,
            reaction_damage_amount=5,
        )
        assert result.success
        from world.room_features.models import DefenseProgressionDetails

        details = DefenseProgressionDetails.objects.get(project_id=result.data["project_id"])
        assert details.reaction_condition == condition
        assert details.reaction_damage_amount == 5

    def test_install_ward_with_condition_only(self):
        from world.magic.factories import ResonanceFactory

        actor, _room, _room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        condition = self._negative_condition()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
            reaction_condition=condition,
        )
        assert result.success
        from world.room_features.models import DefenseProgressionDetails

        details = DefenseProgressionDetails.objects.get(project_id=result.data["project_id"])
        assert details.reaction_condition == condition
        assert details.reaction_damage_amount == 0

    def test_install_ward_with_damage_only(self):
        from world.magic.factories import ResonanceFactory

        actor, _room, _room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
            reaction_damage_amount=10,
        )
        assert result.success
        from world.room_features.models import DefenseProgressionDetails

        details = DefenseProgressionDetails.objects.get(project_id=result.data["project_id"])
        assert details.reaction_condition is None
        assert details.reaction_damage_amount == 10

    def test_install_ward_with_neither_condition_nor_damage(self):
        from world.magic.factories import ResonanceFactory

        actor, _room, _room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
        )
        assert result.success
        from world.room_features.models import DefenseProgressionDetails

        details = DefenseProgressionDetails.objects.get(project_id=result.data["project_id"])
        assert details.reaction_condition is None
        assert details.reaction_damage_amount == 0

    def test_install_ward_rejects_non_negative_condition(self):
        from actions.definitions.room_features import _MSG_CONDITION_NOT_NEGATIVE
        from world.magic.factories import ResonanceFactory

        actor, _room, _room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        condition = self._positive_condition()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
            reaction_condition=condition,
        )
        assert not result.success
        assert result.message == _MSG_CONDITION_NOT_NEGATIVE

    def test_install_ward_rejects_nonexistent_condition_id(self):
        from actions.definitions.room_features import _MSG_CONDITION_NOT_FOUND
        from world.magic.factories import ResonanceFactory

        actor, _room, _room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
            reaction_condition_id=999999,
        )
        assert not result.success
        assert result.message == _MSG_CONDITION_NOT_FOUND.format(name=999999)

    def test_install_ward_with_condition_id_resolves_condition(self):
        from world.magic.factories import ResonanceFactory

        actor, _room, _room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        condition = self._negative_condition()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
            reaction_condition_id=condition.pk,
        )
        assert result.success
        from world.room_features.models import DefenseProgressionDetails

        details = DefenseProgressionDetails.objects.get(project_id=result.data["project_id"])
        assert details.reaction_condition == condition

    def test_complete_defense_installation_sets_reaction_fields_on_ward(self):
        """End-to-end: project completion creates a ward with reaction fields."""
        from world.magic.factories import ResonanceFactory
        from world.room_features.services import complete_defense_installation

        actor, _room, room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        condition = self._negative_condition()
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
            reaction_condition=condition,
            reaction_damage_amount=7,
        )
        assert result.success

        from world.projects.models import Project

        project = Project.objects.get(pk=result.data["project_id"])
        complete_defense_installation(project)

        from world.room_features.models import RoomWardDetails

        ward = RoomWardDetails.objects.get(room_profile=room_profile)
        assert ward.reaction_condition == condition
        assert ward.reaction_damage_amount == 7

    def test_upgrade_ward_preserves_existing_reaction_condition(self):
        """Upgrading a ward without specifying a new condition keeps the old one."""
        from world.magic.factories import ResonanceFactory
        from world.room_features.services import complete_defense_installation

        actor, _room, room_profile = self._owner_actor_and_room()
        resonance = ResonanceFactory()
        condition = self._negative_condition()

        # Install with condition
        result = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=1,
            resonance=resonance,
            reaction_condition=condition,
            reaction_damage_amount=3,
        )
        assert result.success
        from world.projects.models import Project

        project = Project.objects.get(pk=result.data["project_id"])
        complete_defense_installation(project)

        # Upgrade without specifying condition — should preserve
        result2 = StartDefenseInstallationAction().run(
            actor=actor,
            defense_kind=DefenseKind.ROOM_WARD,
            target_level=2,
            resonance=resonance,
        )
        assert result2.success
        project2 = Project.objects.get(pk=result2.data["project_id"])
        complete_defense_installation(project2)

        from world.room_features.models import RoomWardDetails

        ward = RoomWardDetails.objects.get(room_profile=room_profile)
        assert ward.level == 2
        assert ward.reaction_condition == condition
        assert ward.reaction_damage_amount == 3


class FundRoomWardActionTests(TestCase):
    def _owner_actor_with_ward(self, balance=50):
        from world.magic.factories import ResonanceFactory
        from world.magic.models.aura import CharacterResonance
        from world.room_features.models import RoomWardDetails

        room = ObjectDBFactory(db_key="FundRoom", db_typeclass_path="typeclasses.rooms.Room")
        account = AccountFactory(username="fund_account")
        actor = CharacterFactory(db_key="FundCarol", location=room)
        actor.db_account = account
        actor.save()
        sheet = CharacterSheetFactory(character=actor)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        transfer_ownership(room_profile=room_profile, to_persona=persona)
        resonance = ResonanceFactory()
        ward = RoomWardDetails.objects.create(room_profile=room_profile, resonance=resonance)
        CharacterResonance.objects.create(
            character_sheet=sheet, resonance=resonance, balance=balance
        )
        return actor, ward, sheet, resonance

    def test_fund_ward_debits_resonance_and_credits_reserve(self):
        from actions.definitions.room_features import FundRoomWardAction
        from world.magic.models.aura import CharacterResonance

        actor, ward, sheet, resonance = self._owner_actor_with_ward(balance=50)
        result = FundRoomWardAction().run(actor=actor, amount=20)
        assert result.success
        ward.refresh_from_db()
        assert ward.resonance_reserve == 20
        cr = CharacterResonance.objects.get(character_sheet=sheet, resonance=resonance)
        assert cr.balance == 30

    def test_fund_ward_insufficient_balance_fails(self):
        from actions.definitions.room_features import FundRoomWardAction

        actor, _ward, _sheet, _resonance = self._owner_actor_with_ward(balance=5)
        result = FundRoomWardAction().run(actor=actor, amount=20)
        assert not result.success

    def test_fund_ward_clears_lapsed(self):
        from django.utils import timezone

        from actions.definitions.room_features import FundRoomWardAction

        actor, ward, _sheet, _resonance = self._owner_actor_with_ward(balance=50)
        ward.lapsed_at = timezone.now()
        ward.save(update_fields=["lapsed_at"])
        result = FundRoomWardAction().run(actor=actor, amount=10)
        assert result.success
        ward.refresh_from_db()
        assert ward.lapsed_at is None

    def test_fund_ward_negative_amount_rejected(self):
        from actions.definitions.room_features import _MSG_INVALID_AMOUNT, FundRoomWardAction

        actor, ward, _sheet, _resonance = self._owner_actor_with_ward(balance=50)
        result = FundRoomWardAction().run(actor=actor, amount=-100)
        assert not result.success
        assert result.message == _MSG_INVALID_AMOUNT
        ward.refresh_from_db()
        assert ward.resonance_reserve == 0

    def test_fund_ward_zero_amount_rejected(self):
        from actions.definitions.room_features import _MSG_INVALID_AMOUNT, FundRoomWardAction

        actor, _ward, _sheet, _resonance = self._owner_actor_with_ward(balance=50)
        result = FundRoomWardAction().run(actor=actor, amount=0)
        assert not result.success
        assert result.message == _MSG_INVALID_AMOUNT

    def test_fund_ward_no_active_persona_fails(self):
        from actions.definitions.room_features import (
            _MSG_NO_ACTIVE_CHARACTER,
            FundRoomWardAction,
        )

        room = ObjectDBFactory(
            db_key="FundRoomNoPersona", db_typeclass_path="typeclasses.rooms.Room"
        )
        actor = CharacterFactory(db_key="FundGrace", location=room)
        result = FundRoomWardAction().run(actor=actor, amount=20)
        assert not result.success
        assert result.message == _MSG_NO_ACTIVE_CHARACTER

    def test_fund_ward_not_standing_fails(self):
        from actions.definitions.room_features import _MSG_NOT_STANDING, FundRoomWardAction
        from world.magic.factories import ResonanceFactory
        from world.magic.models.aura import CharacterResonance
        from world.room_features.models import RoomWardDetails

        room = ObjectDBFactory(
            db_key="FundRoomNotStanding", db_typeclass_path="typeclasses.rooms.Room"
        )
        actor = CharacterFactory(db_key="FundDave", location=room)
        sheet = CharacterSheetFactory(character=actor)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        # Deliberately no transfer_ownership()/tenancy call -- no standing.
        resonance = ResonanceFactory()
        RoomWardDetails.objects.create(room_profile=room_profile, resonance=resonance)
        CharacterResonance.objects.create(character_sheet=sheet, resonance=resonance, balance=50)
        result = FundRoomWardAction().run(actor=actor, amount=20)
        assert not result.success
        assert result.message == _MSG_NOT_STANDING

    def test_fund_ward_no_ward_in_room_fails(self):
        from actions.definitions.room_features import _MSG_NO_WARD, FundRoomWardAction

        room = ObjectDBFactory(db_key="FundRoomNoWard", db_typeclass_path="typeclasses.rooms.Room")
        actor = CharacterFactory(db_key="FundEve", location=room)
        sheet = CharacterSheetFactory(character=actor)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        transfer_ownership(room_profile=room_profile, to_persona=persona)
        # No RoomWardDetails created for this room_profile.
        result = FundRoomWardAction().run(actor=actor, amount=20)
        assert not result.success
        assert result.message == _MSG_NO_WARD

    def test_fund_ward_no_resonance_row_fails(self):
        from actions.definitions.room_features import (
            _MSG_INSUFFICIENT_RESONANCE,
            FundRoomWardAction,
        )
        from world.magic.factories import ResonanceFactory
        from world.room_features.models import RoomWardDetails

        room = ObjectDBFactory(db_key="FundRoomNoRow", db_typeclass_path="typeclasses.rooms.Room")
        actor = CharacterFactory(db_key="FundFrank", location=room)
        sheet = CharacterSheetFactory(character=actor)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=room)
        transfer_ownership(room_profile=room_profile, to_persona=persona)
        resonance = ResonanceFactory()
        RoomWardDetails.objects.create(room_profile=room_profile, resonance=resonance)
        # Deliberately no CharacterResonance row at all for this persona/resonance.
        result = FundRoomWardAction().run(actor=actor, amount=20)
        assert not result.success
        assert result.message == _MSG_INSUFFICIENT_RESONANCE

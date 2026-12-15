from django.test import TestCase

from evennia_extensions.constants import ExitKind
from evennia_extensions.factories import (
    GMCharacterFactory,
    ObjectDBFactory,
    StaffCharacterFactory,
)
from evennia_extensions.models import ExitProfile, RoomProfile
from evennia_extensions.services.exits import set_locked
from flows.factories import SceneDataManagerFactory
from flows.object_states.character_state import CharacterState
from flows.object_states.exit_state import ExitState
from flows.object_states.room_state import RoomState
from world.character_sheets.factories import CharacterSheetFactory
from world.locations.constants import LocationRole
from world.locations.services import grant_tenancy, transfer_ownership
from world.scenes.factories import PersonaFactory


class ObjectStatePermissionTests(TestCase):
    def setUp(self):
        self.context = SceneDataManagerFactory()
        self.room = ObjectDBFactory(
            db_key="hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.char = ObjectDBFactory(
            db_key="Alice",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        self.dest = ObjectDBFactory(
            db_key="outside",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.exit = ObjectDBFactory(
            db_key="out",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.room,
            destination=self.dest,
        )
        self.item = ObjectDBFactory(db_key="rock", location=self.room)
        for obj in (self.room, self.dest, self.exit, self.char, self.item):
            self.context.initialize_state_for_object(obj)
        # #3477 — RoomProfile.published_at defaults to now(), so self.dest is
        # already published; these tests exercise the lock/bars/window gates
        # in isolation, unaffected by the separate publish gate covered below.

    def test_default_state_allows_moving_items(self):
        item_state = self.context.get_state_by_pk(self.item.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        dest_state = self.context.get_state_by_pk(self.dest.pk)
        assert item_state.can_move(actor_state, dest_state)

    def test_room_and_exit_cannot_move(self):
        room_state: RoomState = self.context.get_state_by_pk(self.room.pk)
        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        dest_state = self.context.get_state_by_pk(self.dest.pk)
        assert not room_state.can_move(actor_state, dest_state)
        assert not exit_state.can_move(actor_state, dest_state)

    def test_character_can_move_themselves(self):
        char_state: CharacterState = self.context.get_state_by_pk(self.char.pk)
        dest_state = self.context.get_state_by_pk(self.dest.pk)
        assert char_state.can_move(char_state, dest_state)

    def test_character_cannot_be_moved_by_others(self):
        char_state: CharacterState = self.context.get_state_by_pk(self.char.pk)
        actor_state = self.context.get_state_by_pk(self.item.pk)
        dest_state = self.context.get_state_by_pk(self.dest.pk)
        assert not char_state.can_move(actor_state, dest_state)

    def test_object_cannot_move_into_itself(self):
        item_state = self.context.get_state_by_pk(self.item.pk)
        assert not item_state.can_move(item_state, item_state)

    def test_unlocked_exit_allows_traversal(self):
        """Baseline: an unlocked exit is unaffected by the #1866 lock gate.

        Confirms the new lock-checking branch is a no-op when the exit is not locked.
        """
        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        assert exit_state.can_traverse(actor_state)

    def test_locked_exit_blocks_non_owner_non_tenant(self):
        """A locked exit blocks a caller who is neither owner nor tenant (#1866).

        Exercises the real ``is_owner``/``is_tenant`` gate end-to-end, no mocking.
        """
        set_locked(self.exit, True)
        sheet = CharacterSheetFactory(character=self.char)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])

        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        assert not exit_state.can_traverse(actor_state)

    def test_locked_exit_allows_room_owner(self):
        """A locked exit still allows the source room's owner to traverse (#1866).

        Grants real ownership via ``transfer_ownership``; no mocking. The typed
        lock, the guest held and the tenant let through are the lock journey's
        (``integration_tests/test_keeping_a_house_journeys.py``).
        """
        set_locked(self.exit, True)
        sheet = CharacterSheetFactory(character=self.char)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])

        room_profile = RoomProfile.objects.filter(objectdb=self.room).first()
        if room_profile is None:
            room_profile = RoomProfile.objects.create(objectdb=self.room)
        transfer_ownership(room_profile=room_profile, to_persona=persona)

        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        assert exit_state.can_traverse(actor_state)

    def test_locked_exit_allows_room_tenant(self):
        """A locked exit still allows a (non-owner) tenant of the source room (#1866).

        Grants real tenancy via ``grant_tenancy`` (mirrors
        ``test_locked_exit_allows_room_owner``'s ownership-transfer pattern, but
        for the tenant branch of the ``is_owner(...) or is_tenant(...)`` gate).
        """
        set_locked(self.exit, True)
        sheet = CharacterSheetFactory(character=self.char)
        persona = PersonaFactory(character_sheet=sheet)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])

        room_profile = RoomProfile.objects.filter(objectdb=self.room).first()
        if room_profile is None:
            room_profile = RoomProfile.objects.create(objectdb=self.room)
        grant_tenancy(kind=LocationRole.TENANT, room_profile=room_profile, tenant_persona=persona)

        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        assert exit_state.can_traverse(actor_state)

    def test_locked_exit_blocks_actor_with_no_character_sheet(self):
        """A locked exit blocks a plain ObjectDB actor with no CharacterSheet at all (#1866).

        Exercises the ``elif room is not None: return False`` branch in
        ``ExitState.can_traverse`` — distinct from the "has a sheet but isn't
        owner/tenant" case covered by ``test_locked_exit_blocks_non_owner_non_tenant``.
        """
        set_locked(self.exit, True)

        # self.item is a plain ObjectDB with no attached CharacterSheet.
        actor_state = self.context.get_state_by_pk(self.item.pk)
        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        assert not exit_state.can_traverse(actor_state)

    def test_closed_window_blocks_traversal(self):
        """A closed window blocks traversal (#2175)."""
        profile = ExitProfile.get_or_create_for_exit(self.exit)
        profile.exit_kind = ExitKind.WINDOW
        profile.save()

        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        assert not exit_state.can_traverse(actor_state)

    def test_open_window_allows_traversal(self):
        """An open window allows traversal (#2175)."""
        profile = ExitProfile.get_or_create_for_exit(self.exit)
        profile.exit_kind = ExitKind.WINDOW
        profile.is_open = True
        profile.save()

        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        assert exit_state.can_traverse(actor_state)

    def test_open_window_respects_lock(self):
        """An open window still respects the lock for non-owner/non-tenant (#2175)."""
        set_locked(self.exit, True)
        profile = ExitProfile.get_or_create_for_exit(self.exit)
        profile.exit_kind = ExitKind.WINDOW
        profile.is_open = True
        profile.save()

        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        assert not exit_state.can_traverse(actor_state)

    def test_unpublished_destination_blocks_plain_character(self):
        """An unpublished destination room isn't enterable by a plain character (#3477).

        The room doesn't exist in the live world yet — checked independently
        of (and ahead of) the lock/bars/window gates above.
        """
        dest_profile = RoomProfile.objects.filter(objectdb=self.dest).first()
        dest_profile.published_at = None
        dest_profile.save(update_fields=["published_at"])

        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        actor_state = self.context.get_state_by_pk(self.char.pk)
        assert not exit_state.can_traverse(actor_state)

    def test_unpublished_destination_allows_gm_character(self):
        """A GM character (a story-runner) can still step into an unpublished room (#3477)."""
        dest_profile = RoomProfile.objects.filter(objectdb=self.dest).first()
        dest_profile.published_at = None
        dest_profile.save(update_fields=["published_at"])

        gm = GMCharacterFactory()
        self.context.initialize_state_for_object(gm)
        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        gm_state = self.context.get_state_by_pk(gm.pk)
        assert exit_state.can_traverse(gm_state)

    def test_unpublished_destination_allows_staff_character(self):
        """A staff character (a story-runner) can still step into an unpublished room (#3477)."""
        dest_profile = RoomProfile.objects.filter(objectdb=self.dest).first()
        dest_profile.published_at = None
        dest_profile.save(update_fields=["published_at"])

        staff = StaffCharacterFactory()
        self.context.initialize_state_for_object(staff)
        exit_state: ExitState = self.context.get_state_by_pk(self.exit.pk)
        staff_state = self.context.get_state_by_pk(staff.pk)
        assert exit_state.can_traverse(staff_state)

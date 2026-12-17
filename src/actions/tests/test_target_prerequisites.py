"""Menu and dispatch share one check (#4030): check_availability agrees with run()."""

from __future__ import annotations

import django.test

from actions.registry import get_action
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.consent.factories import SocialConsentPreferenceFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.action_services import not_receptive_refusal
from world.scenes.constants import (
    PersonaType,
    RoundStatus,
    SceneRoundParticipantStatus,
    SceneRoundStartReason,
)
from world.scenes.factories import PersonaFactory
from world.scenes.models import SceneActionDeclaration, SceneRound, SceneRoundParticipant


def _room(name: str) -> object:
    return ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.rooms.Room")


def _pc(name: str, room: object) -> tuple:
    actor = CharacterFactory(db_key=name, location=room)
    sheet = CharacterSheetFactory(character=actor)
    RosterTenureFactory(roster_entry=RosterEntryFactory(character_sheet=sheet))
    return actor, sheet


class ChallengeAvailabilityTests(django.test.TestCase):
    def setUp(self) -> None:
        self.room = _room("Arena")
        self.actor, _ = _pc("Challenger", self.room)
        self.target, self.target_sheet = _pc("Target", self.room)
        self.persona_pk = self.target_sheet.primary_persona.pk

    def _availability(self):
        return get_action("challenge").check_availability(
            self.actor, context={"kwargs": {"target_persona_id": self.persona_pk}}
        )

    def test_available_for_a_consenting_colocated_target(self) -> None:
        assert self._availability().available

    def test_other_room_is_unavailable_and_run_does_not_find_them(self) -> None:
        self.target.move_to(_room("Elsewhere"), quiet=True)
        availability = self._availability()
        result = get_action("challenge").run(self.actor, target_persona_id=self.persona_pk)
        assert not availability.available
        assert availability.reasons == ["You can only challenge someone in the same room."]
        assert result.message == f"'{self.persona_pk}' not found."

    def test_self_is_unavailable(self) -> None:
        own = self.actor.sheet_data.primary_persona.pk
        availability = get_action("challenge").check_availability(
            self.actor, context={"kwargs": {"target_persona_id": own}}
        )
        assert not availability.available

    def test_master_switch_refusal_is_the_one_not_receptive_sentence(self) -> None:
        """A closed challenge reads the sentence every closed social action reads (#5412)."""
        SocialConsentPreferenceFactory(
            tenure=self.target_sheet.roster_entry.current_tenure, allow_social_actions=False
        )
        availability = self._availability()
        assert not availability.available
        assert availability.reasons == [not_receptive_refusal(self.target_sheet.primary_persona)]


class GuardAvailabilityTests(django.test.TestCase):
    def test_no_active_round_is_unavailable_with_the_run_message(self) -> None:
        room = _room("Hall")
        actor, _ = _pc("Guard", room)
        _ally, ally_sheet = _pc("Ally", room)
        pk = ally_sheet.primary_persona.pk
        for key in ("scene_succor", "scene_interpose"):
            availability = get_action(key).check_availability(
                actor, context={"kwargs": {"target_persona_id": pk}}
            )
            result = get_action(key).run(actor, target_persona_id=pk)
            assert not availability.available
            assert availability.reasons == [result.message]


class SuccorFindsAMaskedAllyByPersonaIdTests(django.test.TestCase):
    """A masked ally is found by ``target_persona_id`` or by the mask's name as ``ally_name``,
    never by the real character key (#4030, #5403)."""

    def setUp(self) -> None:
        self.room = _room("MaskedHall")
        self.guard, self.guard_sheet = _pc("MaskedGuard", self.room)
        self.ally, self.ally_sheet = _pc("MaskedAllyRealName", self.room)
        self.mask = PersonaFactory(
            character_sheet=self.ally_sheet,
            name="A Cloaked Stranger",
            persona_type=PersonaType.TEMPORARY,
            is_fake_name=True,
        )
        # The mask is the face the ally wears now; a face not worn is refused (#5403).
        self.ally_sheet.active_persona = self.mask
        self.ally_sheet.save(update_fields=["active_persona"])
        self.scene_round = SceneRound.objects.create(
            room=RoomProfileFactory(objectdb=self.room),
            status=RoundStatus.DECLARING,
            round_number=1,
            start_reason=SceneRoundStartReason.OPT_IN,
        )
        self.guard_participant = SceneRoundParticipant.objects.create(
            scene_round=self.scene_round,
            character_sheet=self.guard_sheet,
            status=SceneRoundParticipantStatus.ACTIVE,
        )
        self.ally_participant = SceneRoundParticipant.objects.create(
            scene_round=self.scene_round,
            character_sheet=self.ally_sheet,
            status=SceneRoundParticipantStatus.ACTIVE,
        )

    def test_available_via_target_persona_id_under_a_mask(self) -> None:
        availability = get_action("scene_succor").check_availability(
            self.guard, context={"kwargs": {"target_persona_id": self.mask.pk}}
        )
        assert availability.available

    def test_ally_name_is_found_by_the_worn_face_and_not_the_real_name(self) -> None:
        """A typed ``ally_name`` finds the ally by the mask name, never the real key (#5403)."""
        by_mask = get_action("scene_succor").check_availability(
            self.guard, context={"kwargs": {"ally_name": self.mask.name}}
        )
        by_real_name = get_action("scene_succor").check_availability(
            self.guard, context={"kwargs": {"ally_name": self.ally.key}}
        )
        assert by_mask.available
        assert not by_real_name.available

    def test_run_declares_succor_against_the_real_participant(self) -> None:
        result = get_action("scene_succor").run(self.guard, target_persona_id=self.mask.pk)

        assert result.success, result.message
        decl = SceneActionDeclaration.objects.get(
            scene_round=self.scene_round,
            round_number=1,
            participant=self.guard_participant,
        )
        assert decl.succor_target_id == self.ally_participant.pk

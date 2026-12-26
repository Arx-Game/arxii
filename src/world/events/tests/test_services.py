"""Tests for event service functions."""

from django.test import TestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.events.constants import EventStatus, InvitationTargetType
from world.events.factories import (
    EventFactory,
    EventHostFactory,
    EventInvitationFactory,
)
from world.events.services import (
    complete_event,
    get_visible_events,
    start_event,
)
from world.events.types import EventError
from world.gm.constants import GMPromptKind, GMPromptStatus
from world.gm.prompt_services import route_narratable_event
from world.gm.types import NarratableEvent
from world.locations.factories import LocationOwnershipFactory
from world.scenes.constants import InteractionMode, ScenePrivacyMode
from world.scenes.factories import PersonaFactory, SceneGMParticipationFactory
from world.scenes.models import Interaction, Scene
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
    SocietyFactory,
)


class EventLifecycleTest(TestCase):
    def test_start_private_event_creates_private_scene(self) -> None:
        event = EventFactory(status=EventStatus.SCHEDULED, is_public=False)
        event.location.is_public = False
        event.location.save()
        host = EventHostFactory(event=event)
        LocationOwnershipFactory(
            on_room=True, room_profile=event.location, holder_persona=host.persona
        )
        start_event(event)
        scene = Scene.objects.get(event=event)
        self.assertEqual(scene.privacy_mode, ScenePrivacyMode.PRIVATE)

    def test_start_private_event_in_public_room_rejected(self) -> None:
        event = EventFactory(status=EventStatus.SCHEDULED, is_public=False)
        # event.location.is_public defaults True (publicly listed)
        with self.assertRaises(EventError) as ctx:
            start_event(event)
        self.assertEqual(ctx.exception.user_message, EventError.PRIVATE_IN_PUBLIC_ROOM)
        self.assertFalse(Scene.objects.filter(event=event).exists())
        event.refresh_from_db()
        self.assertEqual(event.status, EventStatus.SCHEDULED)  # transaction rolled back


class CompleteEventExpiresGMPromptsTest(TestCase):
    """Completing an event whose linked scene carries a pending narration
    GMPrompt releases that prompt's authored text exactly once (#4101 fix
    round 1) -- the event-completion path in ``_finish_event_scenes``.

    Release is deferred to ``transaction.on_commit`` (#4101 fix round 2), so
    the triggering call runs inside ``captureOnCommitCallbacks``.
    """

    def test_complete_event_releases_pending_narration_prompt_once(self) -> None:
        sheet = CharacterSheetFactory()
        gm = AccountFactory()
        event = EventFactory(status=EventStatus.SCHEDULED, is_public=True)
        start_event(event)
        scene = Scene.objects.get(event=event)
        SceneGMParticipationFactory(scene=scene, account=gm)

        [prompt] = route_narratable_event(
            NarratableEvent(
                kind=GMPromptKind.MIRACLE,
                scene=scene,
                character_sheet=sheet,
                private_text="a quiet miracle",
            )
        )

        with self.captureOnCommitCallbacks(execute=True):
            complete_event(event)

        prompt.refresh_from_db()
        self.assertEqual(prompt.status, GMPromptStatus.DISMISSED)
        self.assertEqual(
            Interaction.objects.filter(
                content="a quiet miracle",
                mode=InteractionMode.WHISPER,
                receivers__persona=sheet.primary_persona,
            ).count(),
            1,
        )

    def test_complete_event_expire_then_finish_still_pushes_live(self) -> None:
        """#4101 fix round 3 (N4): ``expire_scene_prompts`` decides (and
        captures) push-live eligibility UNDER THE SIBLING LOCK, while the
        scene is still active -- BEFORE ``_finish_event_scenes`` calls
        ``scene.finish_scene()`` right after it. Deciding lazily inside the
        deferred ``on_commit`` callback instead (the round 2 shape) would see
        ``scene.is_active`` already False by the time it finally runs and
        wrongly skip the live push, even though the scene was still active at
        the moment release was actually decided.
        """
        from unittest import mock

        sheet = CharacterSheetFactory()
        gm = AccountFactory()
        event = EventFactory(status=EventStatus.SCHEDULED, is_public=True)
        start_event(event)
        scene = Scene.objects.get(event=event)
        SceneGMParticipationFactory(scene=scene, account=gm)

        [prompt] = route_narratable_event(
            NarratableEvent(
                kind=GMPromptKind.MIRACLE,
                scene=scene,
                character_sheet=sheet,
                room_text="a wonder occurs",
            )
        )

        with mock.patch("world.scenes.interaction_services.push_interaction") as push:
            with self.captureOnCommitCallbacks(execute=True):
                complete_event(event)

        prompt.refresh_from_db()
        self.assertEqual(prompt.status, GMPromptStatus.DISMISSED)
        push.assert_called_once()
        self.assertEqual(push.call_args.kwargs.get("location"), scene.room)
        self.assertTrue(Interaction.objects.filter(content="a wonder occurs", scene=scene).exists())


class GetVisibleEventsTest(TestCase):
    def test_anonymous_sees_only_public(self) -> None:
        public = EventFactory(is_public=True)
        private = EventFactory(is_public=False)
        cancelled = EventFactory(is_public=True, status=EventStatus.CANCELLED)
        events = get_visible_events(persona=None)
        self.assertIn(public, events)
        self.assertNotIn(private, events)
        self.assertNotIn(cancelled, events)

    def test_persona_sees_public_and_hosted(self) -> None:
        persona = PersonaFactory()
        public = EventFactory(is_public=True)
        private_hosted = EventFactory(is_public=False)
        EventHostFactory(event=private_hosted, persona=persona)
        private_other = EventFactory(is_public=False)
        events = get_visible_events(persona=persona)
        self.assertIn(public, events)
        self.assertIn(private_hosted, events)
        self.assertNotIn(private_other, events)

    def test_persona_sees_invited_events(self) -> None:
        persona = PersonaFactory()
        private_invited = EventFactory(is_public=False)
        EventInvitationFactory(
            event=private_invited,
            target_type=InvitationTargetType.PERSONA,
            target_persona=persona,
        )
        events = get_visible_events(persona=persona)
        self.assertIn(private_invited, events)

    def test_persona_sees_org_invited_events(self) -> None:
        persona = PersonaFactory()
        org = OrganizationFactory()
        OrganizationMembershipFactory(persona=persona, organization=org)
        private_event = EventFactory(is_public=False)
        EventInvitationFactory(
            event=private_event,
            target_type=InvitationTargetType.ORGANIZATION,
            target_persona=None,
            target_organization=org,
        )
        events = get_visible_events(persona=persona)
        self.assertIn(private_event, events)

    def test_persona_sees_society_invited_events(self) -> None:
        persona = PersonaFactory()
        society = SocietyFactory()
        org = OrganizationFactory(society=society)
        OrganizationMembershipFactory(persona=persona, organization=org)
        private_event = EventFactory(is_public=False)
        EventInvitationFactory(
            event=private_event,
            target_type=InvitationTargetType.SOCIETY,
            target_persona=None,
            target_society=society,
        )
        events = get_visible_events(persona=persona)
        self.assertIn(private_event, events)

    def test_non_member_cannot_see_org_invited_event(self) -> None:
        persona = PersonaFactory()
        org = OrganizationFactory()
        private_event = EventFactory(is_public=False)
        EventInvitationFactory(
            event=private_event,
            target_type=InvitationTargetType.ORGANIZATION,
            target_persona=None,
            target_organization=org,
        )
        events = get_visible_events(persona=persona)
        self.assertNotIn(private_event, events)

    def test_cancelled_excluded(self) -> None:
        persona = PersonaFactory()
        cancelled = EventFactory(is_public=True, status=EventStatus.CANCELLED)
        events = get_visible_events(persona=persona)
        self.assertNotIn(cancelled, events)

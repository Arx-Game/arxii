"""Delivery routing on scene action requests (#903)."""

from django.core.exceptions import ValidationError
from django.test import TestCase, tag

from actions.factories import ActionTemplateFactory
from world.scenes.action_constants import ActionDelivery
from world.scenes.action_services import (
    _create_result_interaction,
    create_action_request,
    resolve_delivery,
)
from world.scenes.constants import InteractionMode, ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    InteractionReceiverFactory,
    PersonaFactory,
    PlaceFactory,
    PlacePresenceFactory,
    SceneActionRequestFactory,
    SceneFactory,
)
from world.scenes.interaction_services import can_view_interaction
from world.scenes.tests.cast_test_helpers import make_enhanced_result as _make_enhanced_result


class SceneActionRequestDeliveryFieldTests(TestCase):
    def test_delivery_defaults_to_empty_meaning_template_default(self) -> None:
        request = SceneActionRequestFactory()
        assert request.delivery == ""
        assert list(request.delivery_receivers.all()) == []

    def test_delivery_accepts_choices(self) -> None:
        request = SceneActionRequestFactory(delivery=ActionDelivery.WHISPER)
        assert request.delivery == ActionDelivery.WHISPER


class ResolveDeliveryTests(TestCase):
    def test_explicit_override_wins(self) -> None:
        template = ActionTemplateFactory(default_delivery=ActionDelivery.TABLE_TALK)
        assert (
            resolve_delivery(requested=ActionDelivery.WHISPER, template=template)
            == ActionDelivery.WHISPER
        )

    def test_template_default_when_no_override(self) -> None:
        template = ActionTemplateFactory(default_delivery=ActionDelivery.WHISPER)
        assert resolve_delivery(requested="", template=template) == ActionDelivery.WHISPER

    def test_pose_fallback(self) -> None:
        assert resolve_delivery(requested="", template=None) == ActionDelivery.POSE


class CreateActionRequestDeliveryTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.scene = SceneFactory()
        cls.initiator = PersonaFactory()
        cls.target = PersonaFactory()

    def test_request_stores_explicit_delivery(self) -> None:
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="seduce",
            delivery=ActionDelivery.WHISPER,
        )
        assert request.delivery == ActionDelivery.WHISPER

    def test_table_talk_requires_initiator_at_place(self) -> None:
        with self.assertRaises(ValidationError):
            create_action_request(
                scene=self.scene,
                initiator_persona=self.initiator,
                target_persona=self.target,
                action_key="gossip",
                delivery=ActionDelivery.TABLE_TALK,
            )

    def test_delivery_receivers_set_when_provided(self) -> None:
        extra = PersonaFactory()
        request = create_action_request(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            action_key="seduce",
            delivery=ActionDelivery.WHISPER,
            delivery_receivers=[self.target, extra],
        )
        assert set(request.delivery_receivers.all()) == {self.target, extra}


class ResultInteractionRoutingTests(TestCase):
    """The result interaction rides the audience plumbing #900 made private."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        cls.initiator = PersonaFactory()
        cls.target = PersonaFactory()
        cls.outsider = PersonaFactory()

    def _request(self, **kwargs):
        return SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            **kwargs,
        )

    def test_whisper_delivery_creates_receiver_scoped_whisper(self) -> None:
        request = self._request(delivery=ActionDelivery.WHISPER)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.mode == InteractionMode.WHISPER
        assert can_view_interaction(interaction, self.target) is True
        assert can_view_interaction(interaction, self.initiator) is True
        assert can_view_interaction(interaction, self.outsider) is False

    def test_whisper_delivery_honors_explicit_receivers(self) -> None:
        confidant = PersonaFactory()
        request = self._request(delivery=ActionDelivery.WHISPER)
        request.delivery_receivers.set([self.target, confidant])
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert can_view_interaction(interaction, confidant) is True
        assert can_view_interaction(interaction, self.outsider) is False

    def test_pose_delivery_unchanged_public(self) -> None:
        request = self._request(delivery=ActionDelivery.POSE)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.mode == InteractionMode.ACTION
        assert can_view_interaction(interaction, self.outsider) is True

    def test_blank_delivery_uses_template_default(self) -> None:
        template = ActionTemplateFactory(default_delivery=ActionDelivery.WHISPER)
        request = self._request(delivery="", action_template=template)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.mode == InteractionMode.WHISPER
        assert can_view_interaction(interaction, self.outsider) is False

    @tag("regression")
    def test_result_of_an_action_sent_with_a_whisper_stays_with_the_whisper(self) -> None:
        """Regression for #5381. A whispered action's result reached the whole room.

        The action's row routes to the room by default and the request names no delivery,
        so the result went out as a public row while the whisper that carried it did not.
        """
        confidant = PersonaFactory()
        whisper = InteractionFactory(
            persona=self.initiator, scene=self.scene, mode=InteractionMode.WHISPER
        )
        InteractionReceiverFactory(interaction=whisper, persona=self.target)
        InteractionReceiverFactory(interaction=whisper, persona=confidant)
        template = ActionTemplateFactory(default_delivery=ActionDelivery.POSE)
        request = self._request(delivery="", action_template=template, source_interaction=whisper)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.mode == InteractionMode.WHISPER
        assert can_view_interaction(interaction, self.target) is True
        assert can_view_interaction(interaction, confidant) is True
        assert can_view_interaction(interaction, self.outsider) is False

    @tag("regression")
    def test_result_of_an_action_sent_with_table_talk_stays_at_the_table(self) -> None:
        """Regression for #5381. The result follows the table talk that carried the action."""
        place = PlaceFactory()
        table_talk = InteractionFactory(
            persona=self.initiator, scene=self.scene, mode=InteractionMode.SAY, place=place
        )
        InteractionReceiverFactory(interaction=table_talk, persona=self.target)
        template = ActionTemplateFactory(default_delivery=ActionDelivery.POSE)
        request = self._request(
            delivery="", action_template=template, source_interaction=table_talk
        )
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.place_id == place.pk
        assert can_view_interaction(interaction, self.target) is True
        assert can_view_interaction(interaction, self.outsider) is False

    def test_a_named_whisper_still_tells_everyone_the_whisper_reached(self) -> None:
        """The composer names "whisper" on an action written in a whisper (#5381)."""
        confidant = PersonaFactory()
        whisper = InteractionFactory(
            persona=self.initiator, scene=self.scene, mode=InteractionMode.WHISPER
        )
        InteractionReceiverFactory(interaction=whisper, persona=self.target)
        InteractionReceiverFactory(interaction=whisper, persona=confidant)
        request = self._request(delivery=ActionDelivery.WHISPER, source_interaction=whisper)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.mode == InteractionMode.WHISPER
        assert can_view_interaction(interaction, confidant) is True
        assert can_view_interaction(interaction, self.outsider) is False

    def test_a_named_pose_is_not_narrowed_by_a_whispered_source(self) -> None:
        whisper = InteractionFactory(
            persona=self.initiator, scene=self.scene, mode=InteractionMode.WHISPER
        )
        InteractionReceiverFactory(interaction=whisper, persona=self.target)
        request = self._request(delivery=ActionDelivery.POSE, source_interaction=whisper)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.mode == InteractionMode.ACTION
        assert can_view_interaction(interaction, self.outsider) is True

    def test_result_of_an_action_sent_with_a_pose_keeps_the_rows_default(self) -> None:
        pose = InteractionFactory(persona=self.initiator, scene=self.scene)
        template = ActionTemplateFactory(default_delivery=ActionDelivery.WHISPER)
        request = self._request(delivery="", action_template=template, source_interaction=pose)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.mode == InteractionMode.WHISPER
        assert can_view_interaction(interaction, self.outsider) is False

    def test_table_talk_delivery_scopes_to_place(self) -> None:
        place = PlaceFactory()
        PlacePresenceFactory(place=place, persona=self.initiator)
        PlacePresenceFactory(place=place, persona=self.target)
        request = self._request(delivery=ActionDelivery.TABLE_TALK)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.place_id == place.pk
        assert can_view_interaction(interaction, self.target) is True
        assert can_view_interaction(interaction, self.outsider) is False

    def test_table_talk_without_place_falls_back_to_public(self) -> None:
        request = self._request(delivery=ActionDelivery.TABLE_TALK)
        interaction = _create_result_interaction(
            action_request=request, result=_make_enhanced_result()
        )
        assert interaction.place_id is None
        assert can_view_interaction(interaction, self.outsider) is True


class MutterDeliveryTests(TestCase):
    """#905 — partial echo: full to receivers, fragment to the room."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        cls.initiator = PersonaFactory()
        cls.target = PersonaFactory()
        cls.outsider = PersonaFactory()

    def test_fragment_leaks_subset_with_elision(self) -> None:
        from world.scenes.interaction_services import mutter_fragment

        text = "meet me behind the granary at midnight and bring the ledger"
        fragment = mutter_fragment(text)

        original_words = set(text.split())
        leaked = [w for w in fragment.split() if w != "..."]
        assert leaked  # at least one word always escapes
        assert all(word in original_words for word in leaked)
        assert "... ..." not in fragment  # runs collapse

    def test_fragment_of_empty_text(self) -> None:
        from world.scenes.interaction_services import mutter_fragment

        assert mutter_fragment("") == "..."

    def test_mutter_delivery_scopes_full_and_publishes_fragment(self) -> None:
        from world.scenes.models import Interaction

        request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.initiator,
            target_persona=self.target,
            delivery=ActionDelivery.MUTTER,
        )
        before = set(Interaction.objects.values_list("pk", flat=True))
        full = _create_result_interaction(action_request=request, result=_make_enhanced_result())
        new_rows = Interaction.objects.exclude(pk__in=before)

        assert full.mode == InteractionMode.MUTTER
        # Full result: receiver-scoped like a whisper.
        assert can_view_interaction(full, self.target) is True
        assert can_view_interaction(full, self.outsider) is False
        # A second, PUBLIC fragment interaction exists — what the room heard.
        fragment = new_rows.exclude(pk=full.pk).get()
        assert fragment.mode == InteractionMode.MUTTER
        assert can_view_interaction(fragment, self.outsider) is True

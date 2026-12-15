"""A mask keeps the real name and the old face out of every command (#5403).

Alice wears a mask called the Grey Fox in the Lantern, and Bob stands beside her. Bob must
not reach her through her real name, and once she takes the mask off he must not reach her
through the Fox either: no command tells him the Fox is whoever stands there. An organization
task is the exception: its mark need not be present, so it may name a face not worn now
(``actions/tests/test_old_face_regressions.py``).
"""

from django.test import tag

from actions.constants import CANNOT_SEE_THEM_MESSAGE as NOT_VISIBLE_LINE
from actions.factories import ActionTemplateFactory
from integration_tests.test_look_and_glance_journeys import DESCRIPTION, _LookCase
from world.societies.factories import OrganizationFactory

# challenge and rally have their own line for somebody elsewhere, and read as
# that (``OldFaceReadsAsElsewhereJourneyTests``). Persuade answers with the line for a face that
# is not here; a look, a glance and a study name what was sent, as every input does.
FOX_ACTIONS = ("persuade", "study")


class OldFaceAcrossActionsJourneyTests(_LookCase):
    """Rook wore the Stag Mask while Wren met him, and has now taken it off."""

    def setUp(self) -> None:
        super().setUp()
        self.web(self.rook, "set_active_persona", persona_id=self.rook_sheet.primary_persona.pk)

    def test_every_action_aimed_at_the_mask_refuses_as_for_a_face_that_is_not_here(self) -> None:
        for key in ("look", *FOX_ACTIONS):
            result = self.web(self.wren, key, target_persona_id=self.mask.pk).detail
            self.assertFalse(result.success, key)
            found = f"'{self.mask.pk}' not found."
            self.assertEqual(result.message, NOT_VISIBLE_LINE if key == "persuade" else found, key)
            self.assertFalse(result.data, key)

    def test_an_invitation_to_an_organization_reads_the_mask_as_somebody_elsewhere(self) -> None:
        organization = OrganizationFactory()
        result = self.web(
            self.wren, "org_invite", target_persona_id=self.mask.pk, organization_id=organization.pk
        ).detail
        self.assertEqual((result.success, result.message), (False, f"'{self.mask.pk}' not found."))


@tag("regression")
class OldFaceReadsAsElsewhereJourneyTests(_LookCase):
    """Regression for #5403. The mask taken off and a stranger across town answer alike."""

    def setUp(self) -> None:
        super().setUp()
        self.web(self.rook, "set_active_persona", persona_id=self.rook_sheet.primary_persona.pk)
        ash = self.make_player("Ash", room=self.make_room("The Docks"))
        self.away = ash.sheet_data.primary_persona

    def answer(self, key: str, **kwargs: int) -> tuple[bool, str | None, object]:
        """What the action said, with the id sent written as ``<id>``: an input's not-found line
        quotes what the client sent, and the two ids sent here differ."""
        result = self.web(self.wren, key, **kwargs).detail
        message = result.message
        for sent in kwargs.values():
            message = message and message.replace(f"'{sent}'", "'<id>'")
        return result.success, message, result.data or None

    def test_every_action_answers_both_alike(self) -> None:
        for key in ("study", "challenge", "rally", "send_away"):
            for name in ("target", "target_persona_id"):
                with self.subTest(key=key, name=name):
                    self.assertEqual(
                        self.answer(key, **{name: self.mask.pk}),
                        self.answer(key, **{name: self.away.pk}),
                    )

    def test_a_social_action_sent_by_the_web_answers_instead_of_failing(self) -> None:
        ActionTemplateFactory(key="persuade", name="Persuade")
        client = self.api(self.account_of(self.wren))
        url = f"/api/actions/characters/{self.wren.pk}/dispatch/"
        ref = {"backend": "registry", "registry_key": "persuade"}

        def sent(persona_id: int) -> dict:
            body = {"ref": ref, "kwargs": {"target_persona_id": persona_id}}
            response = client.post(url, body, format="json")
            self.assertEqual(response.status_code, 200)
            return response.json()

        for persona_id in (999999, self.away.pk, self.mask.pk):
            with self.subTest(persona_id=persona_id):
                reply = sent(persona_id)
                self.assertEqual((reply["success"], reply["message"]), (False, NOT_VISIBLE_LINE))
        # Somebody standing here is rolled against, and the reply reaches the browser.
        self.assertFalse(sent(self.rook_sheet.primary_persona.pk)["deferred"])


class RealNameJourneyTests(_LookCase):
    """Rook wears the Stag Mask, and Wren types his real name."""

    def test_a_real_name_finds_nobody_and_the_name_of_the_mask_finds_him(self) -> None:
        for line in ("look rook", "look roo", "glance rook"):
            typed = line.split(maxsplit=1)[1]
            # A look and a glance answer in the shared line.
            self.assertEqual(self.told(line), f"'{typed}' not found.", line)
        self.assertIn(DESCRIPTION, self.told("look stag mask"))

    def test_taking_the_mask_off_swaps_which_name_answers(self) -> None:
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)
        self.assertEqual(self.told("look stag mask"), "'stag mask' not found.")
        self.assertNotIn("not found", self.told("look rook"))

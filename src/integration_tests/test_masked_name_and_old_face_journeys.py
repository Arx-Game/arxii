"""A mask keeps the real name and the old face out of every command (#5403).

Alice wears a mask called the Grey Fox in the Lantern, and Bob stands beside her. Bob must
not reach her through her real name, and once she takes the mask off he must not reach her
through the Fox either: no command tells him the Fox is whoever stands there. An organization
task is the exception: its mark need not be present, so it may name a face not worn now
(``actions/tests/test_old_face_regressions.py``).
"""

from integration_tests.test_look_and_glance_journeys import DESCRIPTION, NOT_VISIBLE_LINE, _LookCase
from world.societies.factories import OrganizationFactory

FOX_ACTIONS = ("identify", "challenge", "sense_mood", "rally", "persuade")


class OldFaceAcrossActionsJourneyTests(_LookCase):
    """Rook wore the Stag Mask while Wren met him, and has now taken it off."""

    def setUp(self) -> None:
        super().setUp()
        self.web(self.rook, "set_active_persona", persona_id=self.rook_sheet.primary_persona.pk)

    def test_every_action_aimed_at_the_mask_gets_the_look_refusal(self) -> None:
        for key in ("look", *FOX_ACTIONS):
            result = self.web(self.wren, key, target_persona_id=self.mask.pk).detail
            self.assertFalse(result.success, key)
            self.assertEqual(result.message, NOT_VISIBLE_LINE, key)
            self.assertFalse(result.data, key)

    def test_an_invitation_to_an_organization_reads_the_mask_as_somebody_elsewhere(self) -> None:
        organization = OrganizationFactory()
        result = self.web(
            self.wren, "org_invite", target_persona_id=self.mask.pk, organization_id=organization.pk
        ).detail
        self.assertEqual(
            (result.success, result.message),
            (False, "You must be in the same room to invite someone."),
        )

    def test_the_persona_menu_dispatch_by_target_gets_the_same_refusal(self) -> None:
        for key in ("identify", "challenge", "sense_mood", "rally"):
            result = self.web(self.wren, key, target=self.mask.pk).detail
            self.assertEqual(result.message, NOT_VISIBLE_LINE, key)


class RealNameJourneyTests(_LookCase):
    """Rook wears the Stag Mask, and Wren types his real name."""

    def test_a_real_name_finds_nobody_and_the_name_of_the_mask_finds_him(self) -> None:
        for line in ("look rook", "look roo", "glance rook"):
            typed = line.split(maxsplit=1)[1]
            self.assertEqual(self.told(line), f"Could not find '{typed}'.", line)
        self.assertIn(DESCRIPTION, self.told("look stag mask"))

    def test_taking_the_mask_off_swaps_which_name_answers(self) -> None:
        own = self.rook_sheet.primary_persona
        self.web(self.rook, "set_active_persona", persona_id=own.pk)
        self.assertEqual(self.told("look stag mask"), "Could not find 'stag mask'.")
        self.assertNotIn("Could not find", self.told("look rook"))

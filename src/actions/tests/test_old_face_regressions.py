"""What an action must refuse once the face it was aimed at is no longer worn (#5403).

Bob met Alice as the Grey Fox. She has taken the mask off. A look at the Fox already answers
"You can't see them from here."; the other actions that take a persona id are refused by the
input that reads the id, with that line or with their own line for somebody elsewhere, so none
of them tells Bob that the Fox is whoever stands there now.
"""

from django.test import TestCase, tag

from actions.constants import CANNOT_SEE_THEM_MESSAGE
from actions.definitions.perception import LOOK_NOT_VISIBLE_MESSAGE
from actions.registry import get_action
from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.models import CharacterSheet
from world.magic.factories import CharacterTechniqueFactory, TechniqueFactory
from world.roster.factories import RosterEntryFactory
from world.scenes.services import create_mask, record_persona_discovery
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.models import OrganizationRank
from world.tasking.constants import TaskTargetKind
from world.tasking.factories import TaskTemplateFactory
from world.tasking.models import OrgTask

# Actions that take the aimed-at face as ``target_persona_id``. ``issue_org_task`` is not one:
# its mark need not be present, so it may name a face not worn now. Nor are accuse, smear,
# frame job and coerce: they act on the face named (world/secrets/tests/test_accusing_a_face.py).
BY_TARGET_PERSONA_ID = (
    "look",
    "glance",
    "study",
    "persuade",
    "challenge",
    "flirt",
    "intimidate",
    "scene_succor",
    "scene_interpose",
    "send_away",
    "charm_asset",
    "org_invite",
    "invite_to_voyage",
)

# These answer such a face with what they say of anybody who is not there (not found, quoting
# the id they were sent), so that the reply never says the person is in front of the asker
# under another face.
ANSWERED_AS_ELSEWHERE = {
    "rally": "'{sent}' not found.",
}

# Actions that also read the face as an integer ``target``, which is how the persona menu sends it.
BY_TARGET = {
    "rally": ANSWERED_AS_ELSEWHERE["rally"],
}


class OldFaceAcrossActionsTests(TestCase):
    """Rook is remembered by two faces in the Lantern: his own and a stag mask. Wren can aim an
    action at either one by its id.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.room = RoomProfileFactory().objectdb
        cls.viewer = RosterEntryFactory().character_sheet.character
        cls.viewer.move_to(cls.room, quiet=True)
        cls.sheet = RosterEntryFactory().character_sheet
        cls.rook = cls.sheet.character
        cls.rook.move_to(cls.room, quiet=True)
        cls.own_face = cls.sheet.primary_persona
        cls.mask = create_mask(cls.sheet, name="Stag Mask")
        cls.technique = TechniqueFactory()
        CharacterTechniqueFactory(character=cls.viewer.sheet_data, technique=cls.technique)

    def _wear(self, persona) -> None:
        # The shared sheet row is the one the action reads; ``self.sheet`` is this test's own copy.
        sheet = CharacterSheet.objects.get(pk=self.sheet.pk)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])

    def _assert_refused(self, actor, persona) -> None:
        for key in BY_TARGET_PERSONA_ID:
            action = get_action(key)
            # A cast is asked for a technique before it is aimed, so it is given one.
            given = {"technique": self.technique} if key == "cast_technique" else {}
            result = action.run(actor, target_persona_id=persona.pk, **given)
            self.assertFalse(result.success, key)
            # An action that reads the id as an input answers in the shared line and quotes
            # the id it was given; the rest keep the one line that names nobody.
            declares = any(
                "target_persona_id" in kind.web_keys(name)
                for name, kind in action.inputs.items()
                if hasattr(kind, "web_keys")
            )
            said = f"'{persona.pk}' not found." if declares else LOOK_NOT_VISIBLE_MESSAGE
            self.assertEqual(result.message, said, key)
            self.assertFalse(result.data, key)
        self.assertEqual(
            get_action("cast_technique").web_refusal(actor, {"target_persona_id": persona.pk}),
            CANNOT_SEE_THEM_MESSAGE,
        )
        organization = OrganizationFactory()
        for key, said in ANSWERED_AS_ELSEWHERE.items():
            result = get_action(key).run(
                actor,
                target_persona_id=persona.pk,
                organization_id=organization.pk,
                role_context="contact",
            )
            self.assertEqual(
                (result.success, result.message), (False, said.format(sent=persona.pk)), key
            )
        for key, said in BY_TARGET.items():
            result = get_action(key).run(actor, target=persona.pk)
            self.assertEqual(result.message, said.format(sent=persona.pk), key)

    def _assert_not_refused(self, actor, persona) -> None:
        from actions.errors import InputRefused
        from actions.inputs.binding import bind_inputs

        for key in BY_TARGET_PERSONA_ID:
            action = get_action(key)
            if not any(
                "target_persona_id" in kind.web_keys(name)
                for name, kind in action.inputs.items()
                if hasattr(kind, "web_keys")
            ):
                continue
            try:
                bind_inputs(action, actor, {"target_persona_id": persona.pk})
            except InputRefused as refused:
                # Another input may be missing, or the actor may be the target; only the
                # answer for a face that cannot be reached is the one in question.
                self.assertNotIn(
                    str(refused), (LOOK_NOT_VISIBLE_MESSAGE, f"'{persona.pk}' not found."), key
                )
        self.assertIsNone(
            get_action("cast_technique").web_refusal(actor, {"target_persona_id": persona.pk})
        )

    def test_the_one_refusal_line_is_the_look_line(self) -> None:
        self.assertEqual(LOOK_NOT_VISIBLE_MESSAGE, CANNOT_SEE_THEM_MESSAGE)

    @tag("regression")
    def test_an_old_mask_is_refused_by_every_action(self) -> None:
        """Regression for #5403."""
        self._wear(self.mask)
        self._wear(self.own_face)
        self._assert_refused(self.viewer, self.mask)

    @tag("regression")
    def test_the_face_under_a_worn_mask_is_refused_by_every_action(self) -> None:
        """Regression for #5403."""
        self._wear(self.mask)
        self._assert_refused(self.viewer, self.own_face)

    @tag("regression")
    def test_an_organization_task_may_still_name_an_old_mask(self) -> None:
        """Regression for #5403."""
        org = OrganizationFactory()
        rank = (
            OrganizationRank.objects.filter(organization=org, can_manage_ranks=True)
            .order_by("tier")
            .first()
        )
        OrganizationMembershipFactory(
            organization=org, persona=self.viewer.sheet_data.primary_persona, rank=rank
        )
        template = TaskTemplateFactory(target_kind=TaskTargetKind.PERSONA)
        self._wear(self.own_face)

        result = get_action("issue_org_task").run(
            self.viewer,
            template_id=template.pk,
            org_id=org.pk,
            target_persona_id=self.mask.pk,
        )

        self.assertTrue(result.success, result.message)
        task_id = result.data["task_id"]
        self.assertEqual(result.message, f"Task #{task_id} issued: {template.name}.")
        self.assertEqual(result.data, {"task_id": task_id})
        self.assertEqual(OrgTask.objects.get(pk=task_id).target_persona, self.mask)

    def test_the_face_being_worn_is_not_refused_on_that_ground(self) -> None:
        self._wear(self.mask)
        self._assert_not_refused(self.viewer, self.mask)

    def test_the_character_and_one_who_knows_both_faces_are_not_refused(self) -> None:
        self._wear(self.own_face)
        self._assert_not_refused(self.rook, self.mask)
        record_persona_discovery(self.mask, self.own_face, self.viewer.sheet_data)
        self._assert_not_refused(self.viewer, self.mask)

"""Accuse, smear, frame and coerce act on the face they are aimed at (#5403).

Alice wears a mask called the Grey Fox. Bob accuses the Grey Fox. The accusation is about the
Grey Fox: Bob's list of secrets, the public scandal feed, the heat the law puts on someone and
the leverage Bob may press all name the Grey Fox, and nothing ties it to Alice. That holds
whether Alice wears the mask now or took it off earlier, so these four actions may name a face
not worn now.

One scene serves every variation: Bob stands in a Workshop of Iniquity in a kingdom where theft
is a crime, holding evidence of a theft the Grey Fox really did.
"""

from django.test import tag
from rest_framework.test import APITestCase

from actions.registry import get_action
from evennia_extensions.factories import AccountFactory, RoomProfileFactory
from evennia_extensions.models import PlayerData
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_sheets.models import CharacterSheet
from world.items.factories import ItemInstanceFactory
from world.justice.constants import DEFAULT_HEAT_WEIGHT, EvidenceState
from world.justice.factories import AreaLawFactory, CrimeKindFactory
from world.justice.models import CrimeEvidence, FrameJobDetails, PersonaHeat
from world.justice.services import tag_deed_crimes
from world.justice.tests.utils import set_character_location
from world.room_features.constants import RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask, record_persona_discovery
from world.secrets.factories import SecretFactory
from world.secrets.models import Secret
from world.secrets.own import own_secret_entries
from world.secrets.services import expose_secret, mint_leverage
from world.societies.factories import LegendEntryFactory, SocietyFactory
from world.tidings.services import public_feed_for_societies

KNOWN_URL = "/api/secrets/known/"
FOUR_ACTIONS = (
    "mint_accusation",
    "accuse_of_crime",
    "smear_accusation",
    "start_frame_job",
    "coerce",
)


@tag("regression")
class AccusingTheGreyFoxTests(APITestCase):
    """Bob, a played character, aims the four actions at Alice's faces."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.crown = SocietyFactory()
        cls.kingdom = AreaFactory(level=AreaLevel.KINGDOM, dominant_society=cls.crown)
        cls.theft = CrimeKindFactory(slug="theft", name="Theft")
        AreaLawFactory(area=cls.kingdom, crime_kind=cls.theft, heat_weight=DEFAULT_HEAT_WEIGHT)

        # Alice is an NPC (no tenure), so she may be accused and coerced without consent.
        cls.alice_sheet = RosterEntryFactory().character_sheet
        cls.alice_face = cls.alice_sheet.primary_persona
        cls.fox = create_mask(cls.alice_sheet, name="Grey Fox")

        cls.bob_account = AccountFactory()
        player_data, _ = PlayerData.objects.get_or_create(account=cls.bob_account)
        cls.bob_entry = RosterEntryFactory()
        RosterTenureFactory(player_data=player_data, roster_entry=cls.bob_entry)
        cls.bob_sheet = cls.bob_entry.character_sheet
        cls.bob = cls.bob_sheet.character

        workshop = RoomProfileFactory(area=cls.kingdom)
        kind = RoomFeatureKindFactory(
            name="Workshop of Iniquity",
            service_strategy=RoomFeatureServiceStrategy.WORKSHOP_OF_INIQUITY,
        )
        RoomFeatureInstanceFactory(room_profile=workshop, feature_kind=kind, level=1)
        set_character_location(cls.bob, workshop.objectdb)

        # The Grey Fox really did this theft; Bob holds its evidence.
        cls.deed = LegendEntryFactory(
            persona=cls.fox, scene=SceneFactory(location=RoomProfileFactory(area=cls.kingdom))
        )
        tag_deed_crimes(cls.deed, [cls.theft])
        cls.evidence = CrimeEvidence.objects.get(deed=cls.deed)
        cls.evidence.item_instance = ItemInstanceFactory(holder_character_sheet=cls.bob_sheet)
        cls.evidence.state = EvidenceState.GATHERED
        cls.evidence.save(update_fields=["item_instance", "state"])

    def setUp(self) -> None:
        self.client.force_authenticate(user=self.bob_account)

    def _wear(self, persona) -> None:
        sheet = CharacterSheet.objects.get(pk=self.alice_sheet.pk)
        sheet.active_persona = persona
        sheet.save(update_fields=["active_persona"])

    def _known(self, **params) -> list[dict]:
        params["viewer"] = self.bob_entry.pk
        return self.client.get(KNOWN_URL, params).data["results"]

    def _accuse(self, persona):
        return get_action("accuse_of_crime").run(
            self.bob,
            target_persona_id=persona.pk,
            crime={
                "crime_kind_id": self.theft.pk,
                "content": "The Grey Fox lifted the duke's seal.",
            },
        )

    def _assert_about_the_fox(self, result) -> None:
        self.assertTrue(result.success, result.message)
        secret = Secret.objects.get(pk=result.data["secret_id"])
        # Bob's list names the mask, and Alice's tab does not show it.
        self.assertEqual([row["subject"] for row in self._known()], ["Grey Fox"])
        self.assertEqual(self._known(subject=self.alice_sheet.pk), [])
        # The law hunts the mask, never the face under it.
        self.assertEqual(PersonaHeat.objects.get(persona=self.fox).value, DEFAULT_HEAT_WEIGHT)
        self.assertFalse(PersonaHeat.objects.filter(persona=self.alice_face).exists())
        # Alice's own sheet reads it as a secret about the Grey Fox.
        own = {entry["id"]: entry["subject"] for entry in own_secret_entries(self.alice_sheet)}
        self.assertEqual(own[secret.pk], "Grey Fox")
        # Once public, the scandal feed names the mask.
        expose_secret(secret, societies=[self.crown])
        feed = public_feed_for_societies([self.crown.pk])
        self.assertEqual([item.subject for item in feed], ["Grey Fox"])

    def test_the_four_actions_may_name_a_face_not_worn_now(self) -> None:
        """Regression for #5403."""
        self._wear(self.alice_face)
        for key in FOUR_ACTIONS:
            gate = get_action(key).persona_not_worn_refusal(
                self.bob, {"target_persona_id": self.fox.pk}
            )
            self.assertIsNone(gate, key)

    def test_an_accusation_at_the_worn_mask_is_about_the_mask(self) -> None:
        """Regression for #5403."""
        self._wear(self.fox)
        self._assert_about_the_fox(self._accuse(self.fox))

    def test_an_accusation_at_a_mask_taken_off_is_about_the_mask(self) -> None:
        """Regression for #5403."""
        self._wear(self.alice_face)
        self._assert_about_the_fox(self._accuse(self.fox))

    def test_coercion_needs_leverage_over_the_face_named(self) -> None:
        """Regression for #5403."""
        self._wear(self.alice_face)
        about_alice = SecretFactory(subject_sheet=self.alice_sheet)
        mint_leverage(
            holder_sheet=self.bob_sheet, subject_sheet=self.alice_sheet, founded_on=about_alice
        )
        coerce = get_action("coerce")

        refused = coerce.run(self.bob, target_persona_id=self.fox.pk, role_context="informant")
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "You hold no leverage over them.")

        held = coerce.run(self.bob, target_persona_id=self.alice_face.pk, role_context="contact")
        self.assertTrue(held.success, held.message)

        # Once Bob knows the two faces are one person, the leverage reaches the mask too.
        record_persona_discovery(self.fox, self.alice_face, self.bob_sheet)
        linked = coerce.run(self.bob, target_persona_id=self.fox.pk, role_context="informant")
        self.assertTrue(linked.success, linked.message)
        # The line names the face, never its type ("Grey Fox (Temporary)").
        self.assertEqual(linked.message, "You now hold Grey Fox as a coerced informant.")

    def _frame(self, persona):
        return get_action("start_frame_job").run(
            self.bob,
            target_persona_id=persona.pk,
            evidence_id=self.evidence.pk,
            crime={"crime_kind_id": self.theft.pk, "content": "Alice lifted the duke's seal."},
        )

    def test_a_frame_compares_faces_not_characters(self) -> None:
        """Regression for #5403."""
        self._wear(self.alice_face)
        self.assertEqual(
            self._frame(self.fox).message,
            "They actually did it — that's not a frame, that's evidence.",
        )

        framed = self._frame(self.alice_face)
        self.assertTrue(framed.success, framed.message)
        self.assertIn(f"work on {self.alice_face.name}'s ruin.", framed.message)
        details = FrameJobDetails.objects.get(project_id=framed.data["project_id"])
        self.assertEqual(details.subject_persona, self.alice_face)

    def test_a_frame_of_a_face_known_to_be_the_culprit_is_refused(self) -> None:
        """Regression for #5403."""
        self._wear(self.fox)
        record_persona_discovery(self.fox, self.alice_face, self.bob_sheet)
        self.assertEqual(
            self._frame(self.alice_face).message,
            "They actually did it — that's not a frame, that's evidence.",
        )

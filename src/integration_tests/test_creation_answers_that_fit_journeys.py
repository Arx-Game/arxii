"""Journeys: a character in creation keeps only the answers that fit (#5773).

Wren's player makes a character on the web and the warden reviews it. One house of
their own goes from the Lineage page to the finished sheet; every answer that hung on an
older template, path, beginning or species is dropped or reported; and a character that
staff are reading does not change under them.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings, tag
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import AdminJourneyCase
from world.areas.models import Area
from world.character_creation.constants import (
    AGE_MAX_ETERNAL_YOUTH,
    AGE_MIN,
    AnchorSource,
    FamilyPath,
    Parentage,
    Stage,
)
from world.character_creation.factories import (
    BeginningsFactory,
    BeginningTraditionFactory,
    GroupPromptFactory,
    OriginTemplateFactory,
    OriginTemplateSlotChoiceFactory,
    RealmFactory,
)
from world.character_creation.models import CharacterDraft, CharacterOriginSlot, DraftApplication
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import CharacterSheet, Heritage
from world.distinctions.factories import DistinctionFactory
from world.forms.factories import (
    FormTraitFactory,
    FormTraitOptionFactory,
    SpeciesFormTraitFactory,
)
from world.game_clock.factories import GameClockFactory
from world.gm.factories import GMTableFactory
from world.magic.factories import TraditionFactory
from world.mechanics.meters.publication import ensure_defaults
from world.roster.constants import NOBLE_KIND_NAME
from world.roster.factories import FamilyFactory, FamilyKindFactory, UnionKindFactory
from world.roster.models import Family, Kinsperson
from world.roster.models.choices import RosterType
from world.roster.seeds import ensure_rosters
from world.roster.services import kinship
from world.societies.factories import (
    OrganizationFactory,
    OrganizationTypeFactory,
    SocietyFactory,
)
from world.societies.houses.almanach import (
    assign_holder,
    batch_unclaimed,
    chain_land_domain,
    describe_demesne,
    name_rung,
    plant_rung,
    publish_house,
)
from world.societies.houses.constants import HouseClaimStatus, TitleTier
from world.societies.houses.factories import HouseTemplateFactory
from world.societies.houses.models import (
    HouseCharterOption,
    HouseCharterQuestion,
    HouseClaim,
    HouseTemplate,
    Title,
)
from world.societies.models import Organization, OrganizationReputation
from world.species.factories import SpeciesFactory
from world.worship.factories import WorshippedBeingFactory, WorshipTraditionFactory

CREATION = "/api/character-creation"
DOES_NOT_APPLY = "One of those choices does not apply to this charter."
NOT_FOR_BEGINNING = "This tradition is not available for the selected beginning."
NAME_THE_PARENT = "Name the parent whose species you selected"


class CreationAnswersCase(FinalizationTestMixin, AdminJourneyCase):
    """A finished draft of Wren's, and the warden signed in to the admin."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self._setup_finalization_base(self, prefix="Fit", height_min=700, height_max=800)
        self.account = AccountFactory(username="wrens_player")
        self.wren = self.api(self.account)
        self.warden = AccountFactory(username="fit_warden", is_staff=True)
        self.staff = self.api(self.warden)

    # -- what Wren's player and staff do ---------------------------------------

    def _new_draft(self, template=None, **draft_data) -> CharacterDraft:
        draft = self._create_base_draft(first_name="Wren", **draft_data)
        if template is not None:
            draft.selected_origin_template = template
            draft.draft_data.pop("tarot_card_name", None)
            draft.save()
        return draft

    def _url(self, draft: CharacterDraft) -> str:
        return f"{CREATION}/drafts/{draft.pk}/"

    def _patch(self, draft: CharacterDraft, body: dict) -> dict:
        response = self.wren.patch(self._url(draft), body, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    @staticmethod
    def _errors(body: dict, stage: Stage) -> list[str]:
        return body["stage_errors"].get(str(int(stage)), [])

    def _submit(self, draft: CharacterDraft) -> int:
        response = self.wren.post(f"{self._url(draft)}submit/", {}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def _staff_step(self, application_id: int, step: str, body: dict | None = None):
        return self.staff.post(
            f"{CREATION}/applications/{application_id}/{step}/", body or {}, format="json"
        )

    def _claim_for_review(self, application_id: int) -> None:
        response = self._staff_step(application_id, "claim")
        self.assertEqual(response.status_code, 200, response.content)


class AHouseOfTheirOwn(CreationAnswersCase):
    """Wren's player takes the undefined Barony of Thornmere and defines its house."""

    def setUp(self) -> None:
        super().setUp()
        noble = FamilyKindFactory(name=NOBLE_KIND_NAME, styles_as_house=True)
        self.society = SocietyFactory(name="Fit Court", realm=self.realm)
        self.crown = OrganizationFactory(name="The Fit Crown", society=self.society)
        self.charter = HouseTemplateFactory(
            name="Fit Barony Charter",
            realm=self.realm,
            kind=noble,
            society=self.society,
            org_type=self.crown.org_type,
            liege=self.crown,
        )
        county = plant_rung(
            realm=self.realm, tier=TitleTier.COUNTY, name="Thornshire", held_by=self.crown
        )
        publish_house(self.crown)
        self.title = plant_rung(
            realm=self.realm, tier=TitleTier.BARONY, name="Thornmere", parent_title=county
        )
        self.claiming = OriginTemplateFactory(
            beginning=self.beginnings,
            name="Noble born",
            allows_claim_family=True,
            allows_name_family=False,
            allows_no_family=False,
            parentage=Parentage.KNOWN,
        )

    def _define_house(
        self, draft: CharacterDraft, name: str = "Thornwood", **chapters
    ) -> HouseClaim:
        response = self.wren.post(
            f"{self._url(draft)}house-claim/",
            {
                "title": self.title.pk,
                "template": self.charter.pk,
                "house_name": name,
                "backstory": "An old line of the marches.",
                "words": "The Marches Hold",
                "colors": "grey and gold",
                "sigil_description": "A tower on a grey field.",
                **chapters,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return HouseClaim.objects.get(draft=draft)

    def _answer_house(self, claim: HouseClaim, action: str) -> None:
        """The warden's bulk action on the admin's list of claims."""
        self.client.post(
            reverse("admin:arxii_houseclaim_changelist"),
            {"action": action, "_selected_action": [claim.pk]},
        )

    def _lineage(self, draft: CharacterDraft) -> list[str]:
        return self._errors(self.wren.get(self._url(draft)).json(), Stage.LINEAGE)

    @tag("regression")
    def test_the_house_and_the_character_are_approved(self) -> None:
        """Regression for #5773. The Lineage stage asked for a family for as long as the
        draft had none, and a draft that defines a house has none until approval."""
        draft = self._new_draft(self.claiming)
        self.assertEqual(self._lineage(draft), ["Select a family"])
        claim = self._define_house(draft)
        body = self.wren.get(self._url(draft)).json()
        self.assertEqual(self._errors(body, Stage.LINEAGE), [])
        self.assertEqual(body["surname"], "Thornwood")

        application = self._submit(draft)
        self._claim_for_review(application)
        summary = self.staff.get(f"{CREATION}/applications/{application}/").json()["draft_summary"]
        self.assertEqual(summary["family"], "Thornwood")

        # The character waits for the house, and staff are told so.
        waiting = self._staff_step(application, "approve", {"comment": "Welcome!"})
        self.assertEqual(waiting.status_code, 400, waiting.content)
        self.assertEqual(
            waiting.json()["detail"],
            "House Thornwood is still pending. Approve or refuse it in the admin first.",
        )
        thread = self.staff.get(f"{CREATION}/applications/{application}/").json()
        self.assertEqual(thread["status"], "in_review")
        self.assertNotIn("Welcome!", [row["text"] for row in thread["comments"]])
        self.assertFalse(Family.objects.filter(name="Thornwood").exists())

        self._answer_house(claim, "approve_claims")
        approved = self._staff_step(application, "approve")
        self.assertEqual(approved.status_code, 200, approved.content)

        house = Organization.objects.get(family__name="Thornwood")
        self.assertEqual(Title.objects.get(pk=self.title.pk).house_id, house.pk)
        node = Kinsperson.objects.get(family__name="Thornwood", sheet__isnull=False)
        sheet = CharacterSheet.objects.get(pk=node.sheet_id)
        self.assertEqual(sheet.family.name, "Thornwood")
        self.assertEqual(sheet.character.db_key, "Wren Thornwood")
        self.assertEqual(sheet.primary_persona.name, "Wren Thornwood")

    @tag("regression")
    def test_the_lands_keep_their_names_when_approved_the_second_time(self) -> None:
        """Regression for a failed approval: the titles stayed seated and named in memory, so
        the next approval built the house without the land names its player wrote."""
        ensure_defaults()  # a game that already has characters has published its meters
        duchy = plant_rung(realm=self.realm, tier=TitleTier.DUCHY, name="Fervor")
        county = Title.objects.get(tier=TitleTier.COUNTY, seat_domain=duchy.seat_domain)
        (ours,) = batch_unclaimed(parent_title=county, tier=TitleTier.BARONY, count=1)
        demesne = chain_land_domain(ours)
        describe_demesne(
            domain=demesne, description="", hall_name="The Old Hall", land_shape_names=[]
        )
        draft = self._new_draft(self.claiming)
        lands = [{"title": ours.pk, "land_name": "Greystone", "hall_name": "Greystone Keep"}]
        claim = self._define_house(draft, title=duchy.pk, lands=lands)
        self._answer_house(claim, "approve_claims")
        application = self._submit(draft)
        self._claim_for_review(application)
        self.take_away_roster(RosterType.ACTIVE)
        self.assertEqual(self._staff_step(application, "approve").status_code, 500)

        ensure_rosters()
        approved = self._staff_step(application, "approve")

        self.assertEqual(approved.status_code, 200, approved.content)
        house = Organization.objects.get(family__name="Thornwood")
        Title.flush_instance_cache()
        land = Title.objects.get(pk=ours.pk)
        self.assertEqual((land.name, land.house_id), ("Greystone", house.pk))
        hall = Area.objects.filter(pk=demesne.hall_id).values_list("name", flat=True)
        self.assertEqual(hall.get(), "Greystone Keep", "as the database holds it")

    @tag("regression")
    def test_a_house_that_cannot_be_built_stops_the_approval(self) -> None:
        """Regression for #5773. A land of the house took a name that another title took
        first. The character stays with staff, who read why, and the claim is not lost."""
        duchy = plant_rung(realm=self.realm, tier=TitleTier.DUCHY, name="Fervor")
        county = Title.objects.get(tier=TitleTier.COUNTY, seat_domain=duchy.seat_domain)
        ours, theirs = batch_unclaimed(parent_title=county, tier=TitleTier.BARONY, count=2)
        draft = self._new_draft(self.claiming)
        claim = self._define_house(
            draft,
            title=duchy.pk,
            lands=[{"title": ours.pk, "land_name": "Greystone"}],
        )
        self._answer_house(claim, "approve_claims")
        name_rung(theirs, "Greystone")
        application = self._submit(draft)
        self._claim_for_review(application)

        refused = self._staff_step(application, "approve")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(
            refused.json()["detail"],
            "House Thornwood cannot be built. A land by that name already exists.",
        )
        self.assertEqual(DraftApplication.objects.get(pk=application).status, "in_review")
        self.assertTrue(HouseClaim.objects.filter(draft=draft).exists())
        self.assertFalse(CharacterSheet.objects.filter(character__db_key="Wren Thornwood"))

        # Staff give the other barony another name, and the same approval goes through.
        name_rung(Title.objects.get(pk=theirs.pk), "Blackstone")
        approved = self._staff_step(application, "approve")
        self.assertEqual(approved.status_code, 200, approved.content)
        house = Organization.objects.get(family__name="Thornwood")
        self.assertEqual(Title.objects.get(pk=duchy.pk).house_id, house.pk)

    def test_a_house_with_a_spouse_waits_until_staff_have_set_up_marriage(self) -> None:
        draft = self._new_draft(self.claiming)
        claim = self._define_house(draft, kin=[{"name": "Dario", "relation": "spouse"}])
        self._answer_house(claim, "approve_claims")
        application = self._submit(draft)
        self._claim_for_review(application)

        refused = self._staff_step(application, "approve")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(
            refused.json()["detail"],
            "House Thornwood cannot be built. Staff have not set up marriage yet.",
        )
        self.assertTrue(HouseClaim.objects.filter(draft=draft).exists())

        UnionKindFactory(name="Marriage")
        approved = self._staff_step(application, "approve")
        self.assertEqual(approved.status_code, 200, approved.content)
        house = Organization.objects.get(family__name="Thornwood")
        self.assertTrue(Kinsperson.objects.filter(family=house.family, name="Dario").exists())

    @tag("regression")
    def test_a_refused_house_asks_for_another_family(self) -> None:
        """Regression for #5773. A refused house counts for nothing, and the stage says why."""
        draft = self._new_draft(self.claiming)
        claim = self._define_house(draft)
        self._answer_house(claim, "reject_claims")
        self.assertEqual(HouseClaim.objects.get(pk=claim.pk).status, HouseClaimStatus.REJECTED)
        self.assertEqual(
            self._lineage(draft), ["House Thornwood was refused; select another family"]
        )
        refused = self.wren.post(f"{self._url(draft)}submit/", {}, format="json")
        self.assertEqual(refused.status_code, 400, refused.content)

    @tag("regression")
    def test_a_house_whose_name_was_taken_since_is_reported(self) -> None:
        """Regression for #5773. The build would refuse the name when staff approve."""
        draft = self._new_draft(self.claiming)
        self._define_house(draft)
        FamilyFactory(name="Thornwood")
        self.assertEqual(self._lineage(draft), ["A family by that name already exists"])

    @tag("regression")
    def test_a_house_the_new_beginning_does_not_reach_is_reported(self) -> None:
        """Regression for #5773. The claim was checked only when it was filed."""
        lowborn = BeginningsFactory(name="Lowborn", starting_area=self.area)
        lowborn.allowed_species.add(self.species)
        BeginningTraditionFactory(beginning=lowborn, tradition=self.tradition)
        OriginTemplateFactory(
            beginning=lowborn,
            allows_claim_family=True,
            allows_name_family=False,
            max_claim_tier=TitleTier.BARONY,
            parentage=Parentage.KNOWN,
        )
        duchy = plant_rung(realm=self.realm, tier=TitleTier.DUCHY, name="Fervor")
        draft = self._new_draft(self.claiming)
        self._define_house(draft, title=duchy.pk)
        body = self._patch(draft, {"selected_beginnings_id": lowborn.pk})
        self.assertEqual(
            self._errors(body, Stage.LINEAGE), ["Your upbringing does not reach that seat."]
        )

    @tag("regression")
    def test_a_seat_staff_gave_away_is_reported(self) -> None:
        """Regression for #5773. Approval would have taken the seat from its new house."""
        draft = self._new_draft(self.claiming)
        self._define_house(draft)
        assign_holder(self.title, OrganizationFactory(name="House Other", society=self.society))
        self.assertEqual(self._lineage(draft), ["That title cannot be claimed. Pick another one."])

    @tag("regression")
    def test_a_house_in_another_realm_is_refused_when_it_is_filed(self) -> None:
        """Regression for #5773. One draft files one house, so a house its Lineage stage can
        never take has to be refused at once."""
        far = plant_rung(realm=RealmFactory(name="Far"), tier=TitleTier.DUCHY, name="Farmark")
        draft = self._new_draft(self.claiming)
        refused = self.wren.post(
            f"{self._url(draft)}house-claim/",
            {
                "title": far.pk,
                "template": self.charter.pk,
                "house_name": "Thornwood",
                "backstory": "x",
                "words": "w",
                "colors": "c",
                "sigil_description": "s",
            },
            format="json",
        )
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], "That family is not from your starting area")

    @tag("regression")
    def test_an_answer_about_the_own_house_reaches_it(self) -> None:
        """Regression for #5773. The house stood only after the answers were written."""
        slot = GroupPromptFactory(
            template=self.claiming,
            name="Standing at home",
            applies_to=FamilyPath.CLAIMED,
            anchor_source=AnchorSource.OWN_FAMILY,
            is_required=True,
        )
        choice = OriginTemplateSlotChoiceFactory(slot=slot, name="Cherished", reputation_seed=40)
        draft = self._new_draft(self.claiming)
        claim = self._define_house(draft)
        body = self._patch(draft, {"draft_data": {"origin_choices": {str(slot.pk): choice.pk}}})
        self.assertEqual(self._errors(body, Stage.LINEAGE), [])
        self.assertEqual(body["derived_anchors"][str(slot.pk)]["name"], "Thornwood")
        self._answer_house(claim, "approve_claims")
        application = self._submit(draft)
        self._claim_for_review(application)
        approved = self._staff_step(application, "approve")
        self.assertEqual(approved.status_code, 200, approved.content)
        house = Organization.objects.get(family__name="Thornwood")
        self.assertEqual(CharacterOriginSlot.objects.get(slot=slot).organization, house)
        self.assertEqual(OrganizationReputation.objects.get(organization=house).value, 40)

    @tag("regression")
    def test_a_house_left_for_another_family_is_not_built(self) -> None:
        """Regression for #5773. The family the player joined last is the one on the sheet."""
        katta = FamilyFactory(name="Katta", origin_realm=self.realm)
        OrganizationFactory(name="House Katta", family=katta, society=self.society)
        seat = kinship.create_person(name="Wrenna", family=katta)
        seat.is_appable = True
        seat.save(update_fields=["is_appable"])
        draft = self._new_draft(self.claiming)
        claim = self._define_house(draft)
        self._answer_house(claim, "approve_claims")
        self._patch(draft, {"family_id": katta.pk})
        body = self._patch(draft, {"claimed_kin_slot_id": seat.pk})
        self.assertEqual(self._errors(body, Stage.LINEAGE), [])

        application = self._submit(draft)
        self._claim_for_review(application)
        approved = self._staff_step(application, "approve")
        self.assertEqual(approved.status_code, 200, approved.content)
        sheet = Kinsperson.objects.get(pk=seat.pk).sheet
        self.assertEqual(sheet.family.name, "Katta")
        self.assertEqual(sheet.character.db_key, "Wren Katta")
        self.assertFalse(Organization.objects.filter(family__name="Thornwood").exists())

    @tag("regression")
    def test_the_player_goes_back_to_the_house_after_another_family(self) -> None:
        """Regression for #5773. Clearing the other family brings the house back."""
        katta = FamilyFactory(name="Katta", origin_realm=self.realm)
        draft = self._new_draft(self.claiming)
        self._define_house(draft)
        self._patch(draft, {"family_id": katta.pk})
        body = self._patch(draft, {"family_id": None})
        self.assertEqual(self._errors(body, Stage.LINEAGE), [])
        self.assertEqual(body["surname"], "Thornwood")

    def test_a_house_looked_at_is_put_down_again(self) -> None:
        """A player with no house of their own clears a family they picked (#6142)."""
        katta = FamilyFactory(name="Katta", origin_realm=self.realm)
        draft = self._new_draft(self.claiming)
        picked = self._patch(draft, {"family_id": katta.pk})
        self.assertEqual(picked["family"]["name"], "Katta")
        cleared = self._patch(draft, {"family_id": None})
        self.assertIsNone(cleared["family"])
        read_back = self.wren.get(self._url(draft))
        self.assertEqual(read_back.status_code, 200, read_back.content)
        self.assertIsNone(read_back.json()["family"])

    @tag("regression")
    def test_a_gm_cannot_finish_a_house_without_staff(self) -> None:
        """Regression for #5773. The GM's path to the roster skips the review a house needs."""
        table = GMTableFactory(gm__account=self.account)
        draft = self._new_draft(self.claiming)
        self._define_house(draft)
        refused = self.wren.post(
            f"{self._url(draft)}finalize-gm/",
            {"target_table": table.pk, "story_title": "The Marches"},
            format="json",
        )
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(
            refused.json()["detail"],
            "A house of its own needs staff approval. Submit the character for review.",
        )
        self.assertTrue(CharacterDraft.objects.filter(pk=draft.pk).exists())


class AnswersOfAnotherFamily(CreationAnswersCase):
    """Two family templates ask different questions; a third path names no parents."""

    def setUp(self) -> None:
        super().setUp()
        self.served = OrganizationFactory(name="House Regency")
        liturgy = WorshipTraditionFactory(name="Fit Liturgy")
        self.god = WorshippedBeingFactory(name="Calyx Fit", tradition=liturgy)
        self.household = self._template("Caretaker Household", "Charge", "Granaries")
        self.household.served_house_choices.add(self.served)
        patron = HouseCharterQuestion.objects.create(
            name="Fit Patron", prompt="Which god?", sets_patron=True, patron_tradition=liturgy
        )
        self.household.charter_questions.add(patron)
        self.workshop = self._template("Workshop", "Trade", "Glass")
        self.common = OriginTemplateFactory(
            beginning=self.beginnings,
            name="Common born",
            allows_claim_family=True,
            allows_name_family=True,
            allows_no_family=True,
            parentage=Parentage.KNOWN,
            family_templates=[self.household, self.workshop],
        )

    def _template(self, name: str, question: str, option: str) -> HouseTemplate:
        template = HouseTemplateFactory(
            name=name, realm=self.realm, org_type=OrganizationTypeFactory(name="commoner_family")
        )
        asked = HouseCharterQuestion.objects.create(name=question, prompt=f"{question}?")
        HouseCharterOption.objects.create(definition=asked, name=option)
        template.charter_questions.add(asked)
        return template

    def _picks(self, template: HouseTemplate) -> dict[str, list[int]]:
        question = template.charter_questions.get(sets_patron=False)
        return {str(question.pk): [question.options.get().pk]}

    def _household_draft(self) -> CharacterDraft:
        """A draft on the household, every one of its questions answered by the player."""
        draft = self._new_draft(self.common)
        self._patch(draft, {"family_path": FamilyPath.NAMED})
        self._patch(
            draft,
            {
                "draft_data": {
                    "new_family_name": "Cisternwright",
                    "family_template_id": self.household.pk,
                    "family_facet_picks": self._picks(self.household),
                    "family_patron_being_id": self.god.pk,
                },
                "served_house_id": self.served.pk,
            },
        )
        return draft

    @tag("regression")
    def test_another_template_drops_the_answers_of_the_first(self) -> None:
        """Regression for #5773. The picks, the god and the served house stayed behind, and
        the server refused them for questions the page no longer asked."""
        draft = self._household_draft()
        body = self._patch(draft, {"draft_data": {"family_template_id": self.workshop.pk}})
        self.assertNotIn(DOES_NOT_APPLY, self._errors(body, Stage.LINEAGE))
        self.assertFalse(body["draft_data"].get("family_facet_picks"))
        self.assertIsNone(body["draft_data"].get("family_patron_being_id"))
        self.assertIsNone(body["served_house"])
        # What still fits stays, and the new template's own question finishes the stage.
        self.assertEqual(body["draft_data"]["new_family_name"], "Cisternwright")
        body = self._patch(
            draft, {"draft_data": {"family_facet_picks": self._picks(self.workshop)}}
        )
        self.assertEqual(self._errors(body, Stage.LINEAGE), [])
        self._submit(draft)

    def _left_behind(self) -> CharacterDraft:
        """A draft saved before the fix: the workshop picked, the household's answers held."""
        draft = self._household_draft()
        draft = CharacterDraft.objects.get(pk=draft.pk)
        draft.draft_data["family_template_id"] = self.workshop.pk
        draft.draft_data["family_facet_picks"] = self._picks(self.household)
        draft.draft_data["family_patron_being_id"] = self.god.pk
        draft.served_house = self.served
        draft.save()
        body = self.wren.get(self._url(draft)).json()
        self.assertIn(DOES_NOT_APPLY, self._errors(body, Stage.LINEAGE))
        return draft

    @tag("regression")
    def test_a_draft_left_in_that_state_recovers(self) -> None:
        """Regression for #5773. Opening Lineage, or picking the template again, is enough."""
        for body in (
            {"current_stage": int(Stage.LINEAGE)},
            {"draft_data": {"family_template_id": self.workshop.pk}},
        ):
            with self.subTest(body=body):
                CharacterDraft.objects.filter(account=self.account).delete()
                draft = self._left_behind()
                after = self._patch(draft, body)
                self.assertNotIn(DOES_NOT_APPLY, self._errors(after, Stage.LINEAGE))
                self.assertIsNone(after["served_house"])

    @tag("regression")
    def test_a_path_with_no_parents_drops_the_second_parent(self) -> None:
        """Regression for #5773. Lineage asked for a name the page had no field for."""
        khati = SpeciesFactory(name="Fit Khati")
        parent = {"second_parent_species_id": khati.pk}
        for path in (FamilyPath.CLAIMED, FamilyPath.NONE):
            with self.subTest(path=path):
                CharacterDraft.objects.filter(account=self.account).delete()
                draft = self._household_draft()
                body = self._patch(draft, parent)
                self.assertIn(NAME_THE_PARENT, self._errors(body, Stage.LINEAGE))
                body = self._patch(draft, {"family_path": path})
                self.assertNotIn(NAME_THE_PARENT, self._errors(body, Stage.LINEAGE))
                self.assertIsNone(body["second_parent_species"])
                self.assertIsNone(body["draft_data"].get("family_template_id"))

    def test_a_new_beginning_keeps_the_parents_already_named(self) -> None:
        """What the player typed is theirs to delete, on a beginning that asks for a path too."""
        riverborn = BeginningsFactory(name="Riverborn", starting_area=self.area)
        riverborn.allowed_species.add(self.species)
        OriginTemplateFactory(
            beginning=riverborn,
            allows_name_family=True,
            allows_no_family=True,
            parentage=Parentage.KNOWN,
            family_templates=[self.workshop],
        )
        draft = self._household_draft()
        self._patch(draft, {"draft_data": {"line_parent_name": "Maud"}})
        body = self._patch(draft, {"selected_beginnings_id": riverborn.pk})
        self.assertEqual(body["family_path"], "")
        self.assertEqual(body["draft_data"]["line_parent_name"], "Maud")

    def _with_parents(self) -> tuple[CharacterDraft, dict]:
        """A household draft with both parents written, and everything its player typed."""
        draft = self._household_draft()
        typed = {
            "new_family_name": "Cisternwright",
            "line_parent_name": "Maud",
            "line_parent_gender_id": self.gender.pk,
            "line_parent_fate": "dead",
            "other_parent_name": "Osric",
            "other_parent_gender_id": self.gender.pk,
            "other_parent_fate": "missing",
        }
        self._patch(draft, {"draft_data": typed})
        return draft, typed

    @tag("regression")
    def test_a_look_at_another_path_keeps_what_was_typed(self) -> None:
        """Regression for #5773. The path is a choice to look around in; the family's name
        and its parents are the player's own text and come back with their path."""
        draft, typed = self._with_parents()
        for path in (FamilyPath.CLAIMED, FamilyPath.NONE):
            with self.subTest(path=path):
                away = self._patch(draft, {"family_path": path})
                self.assertNotEqual(away["surname"], "Cisternwright")
                back = self._patch(draft, {"family_path": FamilyPath.NAMED})
                kept = {key: back["draft_data"].get(key) for key in typed}
                self.assertEqual(kept, typed)
                self.assertEqual(back["surname"], "Cisternwright")

    @tag("regression")
    def test_a_character_of_no_family_has_none_of_the_parents_typed_before(self) -> None:
        """Regression for #5773. The names wait on the draft and are not on the character."""
        draft, _typed = self._with_parents()
        self._patch(draft, {"family_path": FamilyPath.NONE})
        body = self._patch(draft, {"draft_data": {"tarot_card_name": self.tarot_card.name}})
        self.assertEqual(self._errors(body, Stage.LINEAGE), [])
        application = self._submit(draft)
        self._claim_for_review(application)
        approved = self._staff_step(application, "approve")
        self.assertEqual(approved.status_code, 200, approved.content)
        self.assertFalse(Kinsperson.objects.filter(name__in=("Maud", "Osric")).exists())
        self.assertFalse(Family.objects.filter(name="Cisternwright").exists())

    @tag("regression")
    def test_a_draft_left_with_a_second_parent_recovers(self) -> None:
        """Regression for #5773. Saved before the fix, freed when Lineage is opened."""
        draft = self._household_draft()
        self._patch(draft, {"family_path": FamilyPath.NONE})
        draft = CharacterDraft.objects.get(pk=draft.pk)
        draft.second_parent_species = SpeciesFactory(name="Fit Khati")
        draft.save()
        body = self._patch(draft, {"current_stage": int(Stage.LINEAGE)})
        self.assertNotIn(NAME_THE_PARENT, self._errors(body, Stage.LINEAGE))


class AnswersOfAnotherBeginning(CreationAnswersCase):
    """A second beginning offers another tradition and holds people who are all young."""

    def setUp(self) -> None:
        super().setUp()
        GameClockFactory(anchor_ic_time=datetime(1000, 6, 1, tzinfo=UTC), paused=True)
        misbegotten = Heritage.objects.create(
            name="Fit Misbegotten",
            is_special=True,
            family_known=False,
            first_appeared_ic=date(980, 1, 1),
        )
        self.tree_born = BeginningsFactory(
            name="Tree Born", starting_area=self.area, heritage=misbegotten
        )
        self.elf = SpeciesFactory(name="Fit Elf", eternal_youth=True)
        self.tree_born.allowed_species.add(self.species)
        self.beginnings.allowed_species.add(self.elf)
        self.other_tradition = TraditionFactory(name="Fit Lamplighters")
        BeginningTraditionFactory(beginning=self.tree_born, tradition=self.other_tradition)

    @tag("regression")
    def test_another_beginning_drops_a_tradition_it_does_not_offer(self) -> None:
        """Regression for #5773. The tradition stayed and approval wrote it on the character."""
        draft = self._new_draft()
        body = self._patch(draft, {"selected_beginnings_id": self.tree_born.pk})
        self.assertIsNone(body["selected_tradition"])
        self.assertEqual(self._errors(body, Stage.GIFT), ["Select a tradition"])

    def test_a_tradition_both_beginnings_offer_stays(self) -> None:
        """Only an answer that no longer fits is dropped."""
        BeginningTraditionFactory(beginning=self.tree_born, tradition=self.tradition)
        draft = self._new_draft()
        body = self._patch(draft, {"selected_beginnings_id": self.tree_born.pk})
        self.assertEqual(body["selected_tradition"]["id"], self.tradition.pk)
        self.assertEqual(self._errors(body, Stage.GIFT), [])

    @tag("regression")
    def test_a_draft_that_holds_such_a_tradition_cannot_be_approved(self) -> None:
        """Regression for #5773. A draft submitted before the fix is stopped at approval."""
        draft = self._new_draft()
        application = self._submit(draft)
        self._claim_for_review(application)
        draft = CharacterDraft.objects.get(pk=draft.pk)
        draft.selected_tradition = self.other_tradition
        draft.save()
        body = self.wren.get(self._url(draft)).json()
        self.assertEqual(self._errors(body, Stage.GIFT), [NOT_FOR_BEGINNING])
        refused = self._staff_step(application, "approve")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertIn(Stage.GIFT.label, refused.json()["detail"])

    @tag("regression")
    def test_an_age_that_no_longer_fits_is_reported_and_kept(self) -> None:
        """Regression for #5773. The age was checked only when it was typed."""
        draft = self._new_draft()
        draft.age = 40
        draft.save()
        for change, oldest in (
            ({"selected_species_id": self.elf.pk}, AGE_MAX_ETERNAL_YOUTH),
            (
                {
                    "selected_beginnings_id": self.tree_born.pk,
                    "selected_species_id": self.species.pk,
                },
                20,
            ),
        ):
            with self.subTest(change=change):
                body = self._patch(draft, change)
                self.assertEqual(body["age"], 40)
                self.assertEqual(
                    self._errors(body, Stage.APPEARANCE),
                    [f"Age must be between {AGE_MIN} and {oldest} years"],
                )
                refused = self.wren.post(f"{self._url(draft)}submit/", {}, format="json")
                self.assertEqual(refused.status_code, 400, refused.content)
        body = self._patch(draft, {"age": 20})
        self.assertEqual(self._errors(body, Stage.APPEARANCE), [])


class ACharacterStaffAreReading(CreationAnswersCase):
    """Between the submission and the answer, the player reads and staff decide."""

    @tag("regression")
    def test_it_does_not_change_until_it_is_taken_back(self) -> None:
        """Regression for #5773. Staff could approve something they had not read."""
        card = DistinctionFactory(name="Fit Card")
        table = GMTableFactory(gm__account=self.account)
        draft = self._new_draft()
        application = self._submit(draft)
        cards = f"/api/distinctions/drafts/{draft.pk}/distinctions/"
        for step, words in (
            ("submitted", "Un-submit it on the Review page to edit it."),
            ("in_review", "you can't change it until they answer."),
        ):
            if step == "in_review":
                self._claim_for_review(application)
            self.assertEqual(DraftApplication.objects.get(pk=application).status, step)
            before = CharacterDraft.objects.filter(pk=draft.pk).values().get()
            for method, url, body in (
                ("patch", self._url(draft), {"draft_data": {"first_name": "Mallory"}}),
                ("patch", self._url(draft), {"current_stage": 1, "age": 30}),
                ("post", f"{self._url(draft)}select-tradition/", {"tradition_id": None}),
                ("post", f"{self._url(draft)}load-default-life/", {}),
                ("post", f"{self._url(draft)}clear-life/", {}),
                ("post", f"{self._url(draft)}house-claim/", {}),
                (
                    "post",
                    f"{self._url(draft)}finalize-gm/",
                    {"target_table": table.pk, "story_title": "Around the queue"},
                ),
                ("post", f"{CREATION}/draft-markings/", {"name": "a brand"}),
                ("post", f"{CREATION}/draft-striking-features/", {}),
                ("post", f"{CREATION}/draft-colorings/", {}),
                ("post", cards, {"distinction_id": card.pk}),
                ("put", f"{cards}sync/", {"distinctions": []}),
            ):
                with self.subTest(step=step, url=url, body=body):
                    refused = getattr(self.wren, method)(url, body, format="json")
                    self.assertEqual(refused.status_code, 403, refused.content)
                    self.assertIn(words, refused.json()["detail"])
            self.assertEqual(CharacterDraft.objects.filter(pk=draft.pk).values().get(), before)

    @tag("regression")
    def test_the_player_turns_the_pages_and_nothing_else_moves(self) -> None:
        """Regression for #5773. A turn of the page repairs nothing while staff read."""
        draft = self._new_draft()
        application = self._submit(draft)
        draft = CharacterDraft.objects.get(pk=draft.pk)
        # An old family pick, and a color the species does not offer. The player's own save
        # drops both.
        draft.draft_data["family_facet_picks"] = {"1": [1]}
        color = FormTraitOptionFactory(trait__name="fit_hair_color")
        draft.draft_data["form_traits"] = {color.trait.name: color.pk}
        draft.save()
        held = dict(draft.draft_data)
        body = self._patch(draft, {"current_stage": int(Stage.LINEAGE)})
        self.assertEqual(body["current_stage"], int(Stage.LINEAGE))
        self.assertEqual(CharacterDraft.objects.get(pk=draft.pk).draft_data, held)

        taken_back = self.wren.post(f"{self._url(draft)}unsubmit/", {}, format="json")
        self.assertEqual(taken_back.status_code, 200, taken_back.content)
        body = self._patch(draft, {"draft_data": {"first_name": "Wrena"}})
        self.assertEqual(body["draft_data"]["first_name"], "Wrena")
        self.assertNotIn("family_facet_picks", body["draft_data"])
        self.assertEqual(body["draft_data"]["form_traits"], {})
        again = self.wren.post(f"{self._url(draft)}resubmit/", {}, format="json")
        self.assertEqual(again.status_code, 200, again.content)
        self.assertEqual(DraftApplication.objects.get(pk=application).status, "submitted")


class WhatIsToldAndSaved(CreationAnswersCase):
    """What the player and staff are told of an unfinished character, and what a pick saves."""

    def test_submitting_again_is_refused_while_the_draft_names_the_unfinished_stage(self) -> None:
        """The page reads the stage it names from this answer (#5773)."""
        draft = self._new_draft()
        application = self._submit(draft)
        self.wren.post(f"{self._url(draft)}unsubmit/", {}, format="json")
        body = self._patch(draft, {"draft_data": {"selected_technique_ids": []}})
        unfinished = [stage for stage, done in body["stage_completion"].items() if not done]
        self.assertEqual(unfinished, [str(int(Stage.GIFT)), str(int(Stage.REVIEW))])
        refused = self.wren.post(f"{self._url(draft)}resubmit/", {}, format="json")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(DraftApplication.objects.get(pk=application).status, "revisions_requested")

    @override_settings(
        SITE_URL="https://arx.test", STAFF_ALERT_DISCORD_WEBHOOK="https://discord.test/hook"
    )
    def test_staff_hear_on_discord_each_time_a_character_waits_for_them(self) -> None:
        """A first submission and a resubmission alert staff, and a quick third does not (#6242)."""
        cache.clear()
        draft = self._new_draft()
        name = draft.draft_data["first_name"]
        with patch("world.staff_inbox.alerts.requests.post") as post:
            application = self._submit(draft)
            for _ in range(2):
                self.wren.post(f"{self._url(draft)}unsubmit/", {}, format="json")
                again = self.wren.post(f"{self._url(draft)}resubmit/", {}, format="json")
                self.assertEqual(again.status_code, 200, again.content)
        link = f"<https://arx.test/staff/applications/{application}>"
        self.assertEqual(
            [sent.kwargs["json"]["content"] for sent in post.call_args_list],
            [
                f"New character to review: {name}\n{link}",
                f"Resubmitted character to review: {name}\n{link}",
            ],
        )

    @override_settings(
        SITE_URL="https://arx.test", STAFF_ALERT_DISCORD_WEBHOOK="https://discord.test/hook"
    )
    def test_a_name_puts_no_link_of_its_own_in_the_staff_channel(self) -> None:
        """Staff see one line, one link and no Markdown, however the name is written (#6242)."""
        draft = self._new_draft()
        typed = "Ann\n@everyone[Open the page](https://evil.example/login) " + "x" * 3000
        self._patch(draft, {"draft_data": {"first_name": typed}})
        with patch("world.staff_inbox.alerts.requests.post") as post:
            application = self._submit(draft)
        line, link = post.call_args.kwargs["json"]["content"].split("\n")
        self.assertEqual(link, f"<https://arx.test/staff/applications/{application}>")
        self.assertTrue(
            line.startswith("New character to review: Ann everyone Open the page "), line
        )
        self.assertNotRegex(line, r"[\[\]()<>/@]")
        self.assertEqual(post.call_args.kwargs["json"]["allowed_mentions"], {"parse": []})
        self.assertLessEqual(len(line), 200)

    def test_an_answer_that_comes_too_late_is_refused_with_its_reason(self) -> None:
        """The Review page and the staff page print the ``detail`` of these answers (#5773)."""
        draft = self._new_draft()
        application = self._submit(draft)
        self._claim_for_review(application)
        late = self.wren.post(f"{self._url(draft)}unsubmit/", {}, format="json")
        self.assertEqual(late.status_code, 400, late.content)
        self.assertEqual(
            late.json()["detail"],
            "You can only un-submit an application while it is submitted.",
        )
        gone = self.wren.post(f"{self._url(draft)}withdraw/", {}, format="json")
        self.assertEqual(gone.status_code, 200, gone.content)
        refused = self._staff_step(application, "approve")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(
            refused.json()["detail"],
            "Can only approve applications that are in In Review status.",
        )
        self.assertEqual(DraftApplication.objects.get(pk=application).status, "withdrawn")

    @tag("regression")
    def test_staff_read_which_stage_stops_an_approval(self) -> None:
        """Regression for #5773. The staff page prints this answer."""
        draft = self._new_draft()
        application = self._submit(draft)
        self._claim_for_review(application)
        draft = CharacterDraft.objects.get(pk=draft.pk)
        draft.age = AGE_MAX_ETERNAL_YOUTH * 10
        draft.save()
        refused = self._staff_step(application, "approve")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(refused.json()["detail"], "Cannot finalize: incomplete stages: Appearance")
        self.assertEqual(DraftApplication.objects.get(pk=application).status, "in_review")

    def test_a_pick_sent_alone_leaves_every_other_answer(self) -> None:
        """The page sends one key, and the server keeps the rest (#5773)."""
        hair = FormTraitFactory(name="fit_hair", display_name="Hair")
        braided = FormTraitOptionFactory(trait=hair, name="braided", display_name="Braided")
        SpeciesFormTraitFactory(species=self.species, trait=hair)
        draft = self._new_draft()
        before = dict(CharacterDraft.objects.get(pk=draft.pk).draft_data)
        self._patch(draft, {"draft_data": {"form_traits": {hair.name: braided.pk}}})
        after = CharacterDraft.objects.filter(pk=draft.pk).values_list("draft_data", flat=True)
        self.assertEqual(after.get(), before | {"form_traits": {hair.name: braided.pk}})

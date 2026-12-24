"""CG API for Upbringings (#3617)."""

from django.test import TestCase
from evennia.accounts.models import AccountDB
from rest_framework.test import APIClient

from world.character_creation.constants import AnchorSource, FamilyPath, QuestionKind, Stage
from world.character_creation.factories import (
    BeginningsFactory,
    CharacterDraftFactory,
    OriginTemplateFactory,
    OriginTemplateSlotChoiceFactory,
    OriginTemplateSlotFactory,
)
from world.character_creation.models import CharacterDraft
from world.roster.factories import (
    FamilyFactory,
    FamilyKindFactory,
    KinSlotPoolFactory,
    KinspersonFactory,
)
from world.societies.factories import OrganizationFactory, VacancyFactory


class UpbringingListTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.account = AccountDB.objects.create_user(username="upb", password="x")
        cls.template = OriginTemplateFactory(cg_point_cost=2, allows_claim_family=True)
        cls.slot = OriginTemplateSlotFactory(template=cls.template, allows_text=False)
        cls.choice = OriginTemplateSlotChoiceFactory(slot=cls.slot, cost_per_influence=3)
        cls.inactive = OriginTemplateFactory(beginning=cls.template.beginning, is_active=False)

    def test_a_deleted_question_stops_being_served(self):
        """Reported from production: deleted questions came back with ``"id": null``.

        The staff Builder deleted them and stopped showing them; the guided flow
        kept offering them. Django's ``Collector.delete()`` sets ``pk = None`` on
        the instances it deleted, and on this identity-mapped model those are the
        shared cached instances - so the zombie rows serialize with a null id.

        They were still reachable because the list view prefetched slots with
        ``Prefetch(..., to_attr="cached_slots")``. ``to_attr`` writes a plain
        attribute into the instance ``__dict__``, Django skips a prefetch whose
        ``to_attr`` is already set, and the identity map hands the same instance
        to the next request - so the second GET re-serves the first GET's slot
        list however much the table has changed underneath it (ADR-0263).

        Two GETs with a delete in between is the smallest shape that shows it;
        one GET alone passes on the broken code.
        """
        client = APIClient()
        client.force_authenticate(self.account)
        # Path-scoped (#4395): a write-in on every path is retired from creation.
        doomed = OriginTemplateSlotFactory(
            template=self.template, name="Doomed", sort_order=9, applies_to=FamilyPath.CLAIMED
        )
        url = f"/api/character-creation/origin-templates/?beginning={self.template.beginning_id}"

        first = client.get(url)
        assert doomed.id in [slot["id"] for slot in first.json()[0]["slots"]]

        doomed.delete()

        rows = client.get(url).json()
        served = [slot["id"] for slot in rows[0]["slots"]]
        assert None not in served, (
            f"a deleted question is still being served, with a null id: {served}"
        )
        assert doomed.id not in served, f"the deleted question is still served: {served}"

    def test_list_carries_paths_prompts_and_choices_and_hides_inactive(self):
        client = APIClient()
        client.force_authenticate(self.account)
        res = client.get(
            f"/api/character-creation/origin-templates/?beginning={self.template.beginning_id}"
        )
        assert res.status_code == 200
        rows = res.json()
        assert [r["id"] for r in rows] == [self.template.id]
        row = rows[0]
        assert row["cg_point_cost"] == 2
        assert row["allows_claim_family"]
        assert row["allows_name_family"]
        assert not row["allows_no_family"]
        slot = row["slots"][0]
        assert slot["applies_to"] == FamilyPath.ANY
        assert slot["allows_text"] is False
        assert slot["choices"][0] == {
            "id": self.choice.id,
            "name": self.choice.name,
            "description": "",
            "cg_point_cost": 0,
            "cost_per_influence": 3,
            "offers": [],
            "sort_order": self.choice.sort_order,
        }

    def test_claimable_kind_ids_query_count_does_not_grow_with_template_count(self):
        """claimable_kind_ids is one batched query per response, not one per row.

        Two independent beginnings (never touched before in this test, so
        SharedMemoryModel's identity map holds no warm state for either) isolate
        the comparison from cross-request cache effects: 1 template vs 3
        templates must cost the same number of queries.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        one_beginning = BeginningsFactory()
        one_template = OriginTemplateFactory(beginning=one_beginning)
        one_template.claimable_kinds.add(FamilyKindFactory())

        three_beginning = BeginningsFactory()
        for _ in range(3):
            template = OriginTemplateFactory(beginning=three_beginning)
            template.claimable_kinds.add(FamilyKindFactory())

        # Separate clients (no shared session) so both requests pay the same
        # one-time session-creation cost - the comparison isolates the
        # origin-templates query count, not Django's session bookkeeping.
        client_one = APIClient()
        client_one.force_authenticate(self.account)
        with CaptureQueriesContext(connection) as ctx_one:
            res_one = client_one.get(
                f"/api/character-creation/origin-templates/?beginning={one_beginning.id}"
            )
        assert res_one.status_code == 200
        assert len(res_one.json()) == 1

        client_three = APIClient()
        client_three.force_authenticate(self.account)
        with CaptureQueriesContext(connection) as ctx_three:
            res_three = client_three.get(
                f"/api/character-creation/origin-templates/?beginning={three_beginning.id}"
            )
        assert res_three.status_code == 200
        assert len(res_three.json()) == 3

        assert len(ctx_one.captured_queries) == len(ctx_three.captured_queries)


class DraftUpbringingPatchTest(TestCase):
    def setUp(self):
        self.account = AccountDB.objects.create_user(username="patcher", password="x")
        self.template = OriginTemplateFactory(allows_claim_family=True)
        self.draft = CharacterDraftFactory(
            account=self.account,
            selected_area=self.template.beginning.starting_area,
            selected_beginnings=self.template.beginning,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.account)
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"

    def test_patch_selects_upbringing_and_path(self):
        res = self.client.patch(
            self.url, {"selected_origin_template_id": self.template.id}, format="json"
        )
        assert res.status_code == 200, res.json()
        assert res.json()["selected_origin_template"]["id"] == self.template.id
        res = self.client.patch(self.url, {"family_path": FamilyPath.NAMED}, format="json")
        assert res.status_code == 200
        res = self.client.patch(
            self.url,
            {"draft_data": {"new_family_name": "Vale", "origin_choices": {"1": None}}},
            format="json",
        )
        assert res.status_code == 200
        draft = CharacterDraft.objects.get(pk=self.draft.pk)
        assert draft.family_path == FamilyPath.NAMED
        assert draft.draft_data["new_family_name"] == "Vale"

    def test_patch_refuses_a_path_the_upbringing_lacks(self):
        self.client.patch(
            self.url, {"selected_origin_template_id": self.template.id}, format="json"
        )
        res = self.client.patch(self.url, {"family_path": FamilyPath.NONE}, format="json")
        assert res.status_code == 400

    def test_patch_refuses_a_foreign_upbringing(self):
        other = OriginTemplateFactory()
        res = self.client.patch(self.url, {"selected_origin_template_id": other.id}, format="json")
        assert res.status_code == 400

    def test_patch_refuses_a_malformed_family_facet_picks(self):
        """A garbage payload gets a 400, not a 500 (#3648 review)."""
        res = self.client.patch(
            self.url, {"draft_data": {"family_facet_picks": "garbage"}}, format="json"
        )
        assert res.status_code == 400
        assert "family_facet_picks" in res.json()["draft_data"]

    def test_changing_upbringing_clears_downstream_keys(self):
        self.client.patch(
            self.url, {"selected_origin_template_id": self.template.id}, format="json"
        )
        self.client.patch(
            self.url,
            {"draft_data": {"new_family_name": "Vale", "origin_choices": {"1": None}}},
            format="json",
        )
        second = OriginTemplateFactory(beginning=self.template.beginning, allows_no_family=True)
        self.client.patch(self.url, {"selected_origin_template_id": second.id}, format="json")
        draft = CharacterDraft.objects.get(pk=self.draft.pk)
        assert "origin_choices" not in draft.draft_data
        assert draft.draft_data["new_family_name"] == "Vale", "typed text is the player's (#5773)"

    def test_switching_family_path_clears_claimed_family_and_kin_claims(self):
        """A PATCH that switches paths drops the old path's family/kin claims (#3617 review)."""
        self.client.patch(
            self.url, {"selected_origin_template_id": self.template.id}, format="json"
        )
        self.client.patch(self.url, {"family_path": FamilyPath.CLAIMED}, format="json")
        draft = CharacterDraft.objects.get(pk=self.draft.pk)
        draft.family = FamilyFactory()
        draft.claimed_kin_slot = KinspersonFactory()
        draft.claimed_kin_pool = KinSlotPoolFactory()
        draft.save(update_fields=["family", "claimed_kin_slot", "claimed_kin_pool"])

        res = self.client.patch(self.url, {"family_path": FamilyPath.NAMED}, format="json")
        assert res.status_code == 200

        draft.refresh_from_db()
        assert draft.family_path == FamilyPath.NAMED
        assert draft.family is None
        assert draft.claimed_kin_slot is None
        assert draft.claimed_kin_pool is None

    def test_a_response_makes_one_validator_pass_and_reads_it_both_ways(self):
        """``stage_completion`` and ``stage_errors`` come from the same pass (#5130):
        the validators are most of a draft response's cost, and it used to run twice."""
        from unittest import mock

        from world.character_creation import validators

        with mock.patch.object(
            validators, "get_all_stage_errors", wraps=validators.get_all_stage_errors
        ) as passes:
            body = self.client.get(self.url).json()
        assert passes.call_count == 1
        draft = CharacterDraft.objects.get(pk=self.draft.pk)
        expected = {str(int(stage)): done for stage, done in draft.get_stage_completion().items()}
        assert body["stage_completion"] == expected
        # A stage with an error is not complete, and the two keys agree on which.
        assert body["stage_errors"][str(int(Stage.LINEAGE))]
        assert body["stage_completion"][str(int(Stage.LINEAGE))] is False

    def _claim(self, family):
        """Put the draft on the claim path with ``family`` picked; the last response."""
        self.client.patch(
            self.url, {"selected_origin_template_id": self.template.id}, format="json"
        )
        self.client.patch(self.url, {"family_path": FamilyPath.CLAIMED}, format="json")
        return self.client.patch(self.url, {"family_id": family.id}, format="json")

    @staticmethod
    def _lineage_errors(response) -> list[str]:
        return response.json()["stage_errors"].get(str(int(Stage.LINEAGE)), [])

    def test_a_seat_is_picked_through_the_draft_and_completes_the_family(self):
        """The seat picker's own request, end to end (#5130): a claimed family is
        incomplete until a seat of it is picked, and the answer names the seat."""
        realm = self.template.beginning.starting_area.realm
        family = FamilyFactory(origin_realm=realm)
        seat = KinspersonFactory(family=family, is_appable=True)

        res = self._claim(family)
        assert res.status_code == 200
        assert "Choose your place in the family" in self._lineage_errors(res)

        res = self.client.patch(
            self.url, {"claimed_kin_slot_id": seat.id, "claimed_kin_pool_id": None}, format="json"
        )
        assert res.status_code == 200
        assert res.json()["claimed_kin_slot"] == seat.id
        assert "Choose your place in the family" not in self._lineage_errors(res)

        # Letting the seat go leaves the family without a place again.
        res = self.client.patch(
            self.url, {"claimed_kin_slot_id": None, "claimed_kin_pool_id": None}, format="json"
        )
        assert res.json()["claimed_kin_slot"] is None
        assert "Choose your place in the family" in self._lineage_errors(res)

    def test_changing_the_family_lets_go_of_the_old_familys_seat(self):
        """A seat belongs to one family (#5130): it does not follow the draft."""
        realm = self.template.beginning.starting_area.realm
        first = FamilyFactory(origin_realm=realm)
        second = FamilyFactory(origin_realm=realm)
        seat = KinspersonFactory(family=first, is_appable=True)
        pool = KinSlotPoolFactory(family=first)
        self._claim(first)
        self.client.patch(self.url, {"claimed_kin_slot_id": seat.id}, format="json")

        res = self.client.patch(self.url, {"family_id": second.id}, format="json")
        assert res.json()["claimed_kin_slot"] is None
        assert "Choose your place in the family" in self._lineage_errors(res)

        # The same for a counted opening.
        self.client.patch(self.url, {"family_id": first.id}, format="json")
        self.client.patch(self.url, {"claimed_kin_pool_id": pool.id}, format="json")
        res = self.client.patch(self.url, {"family_id": second.id}, format="json")
        assert res.json()["claimed_kin_pool"] is None

    def test_clearing_the_upbringing_also_clears_the_vacancy_and_served_house(self):
        """A PATCH that nulls the Upbringing must drop a stale Vacancy pick too (#3648 review).

        Otherwise ``calculate_upbringing_cost()`` keeps pricing a Vacancy the
        player is no longer tied to any Upbringing for.
        """
        self.client.patch(
            self.url, {"selected_origin_template_id": self.template.id}, format="json"
        )
        family = FamilyFactory(influence=5)
        org = OrganizationFactory(family=family)
        vacancy = VacancyFactory(organization=org, cg_point_cost=5)
        draft = CharacterDraft.objects.get(pk=self.draft.pk)
        draft.selected_vacancy = vacancy
        draft.served_house = org
        draft.save(update_fields=["selected_vacancy", "served_house"])
        assert draft.calculate_upbringing_cost() > 0

        res = self.client.patch(self.url, {"selected_origin_template_id": None}, format="json")
        assert res.status_code == 200, res.json()
        assert res.json()["selected_vacancy"] is None
        assert res.json()["served_house"] is None

        draft.refresh_from_db()
        assert draft.selected_vacancy is None
        assert draft.served_house is None
        assert draft.calculate_upbringing_cost() == 0

    def test_patching_the_same_family_path_is_a_noop(self):
        self.client.patch(
            self.url, {"selected_origin_template_id": self.template.id}, format="json"
        )
        self.client.patch(self.url, {"family_path": FamilyPath.CLAIMED}, format="json")
        draft = CharacterDraft.objects.get(pk=self.draft.pk)
        family = FamilyFactory()
        draft.family = family
        draft.save(update_fields=["family"])

        res = self.client.patch(self.url, {"family_path": FamilyPath.CLAIMED}, format="json")
        assert res.status_code == 200

        draft.refresh_from_db()
        assert draft.family_path == FamilyPath.CLAIMED
        assert draft.family == family


class DraftDerivedAnchorsTest(TestCase):
    """Ruling L: the draft response carries the resolved org a client can't derive itself."""

    def setUp(self):
        self.account = AccountDB.objects.create_user(username="derived", password="x")
        self.family = FamilyFactory(influence=3)
        self.house = OrganizationFactory(name="Hold", family=self.family)
        self.template = OriginTemplateFactory(allows_claim_family=True, allows_name_family=False)
        self.slot = OriginTemplateSlotFactory(
            template=self.template, kind=QuestionKind.GROUP, anchor_source=AnchorSource.OWN_FAMILY
        )
        self.draft = CharacterDraftFactory(
            account=self.account,
            selected_area=self.template.beginning.starting_area,
            selected_beginnings=self.template.beginning,
            selected_origin_template=self.template,
            family=self.family,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.account)

    def test_draft_get_carries_derived_anchors_keyed_by_slot_id(self):
        res = self.client.get(f"/api/character-creation/drafts/{self.draft.pk}/")
        assert res.status_code == 200, res.json()
        assert res.json()["derived_anchors"] == {
            str(self.slot.id): {"id": self.house.id, "name": "Hold", "influence": 3}
        }

    def test_draft_get_carries_none_when_the_family_has_no_house(self):
        self.house.family = None
        self.house.save(update_fields=["family"])

        res = self.client.get(f"/api/character-creation/drafts/{self.draft.pk}/")
        assert res.status_code == 200, res.json()
        assert res.json()["derived_anchors"] == {str(self.slot.id): None}

"""Charters, claims and the pledged liege (#4983 slice 1, #4984): staff record a
dormant kingdom's charter and a queen's claim through the web dispatch, pledge a duchy
to a crown, and define a house there; a player is refused; CG's undefined-house picker
never lists a crown, a titular rung or a seat chain's inner rung."""

from __future__ import annotations

from rest_framework.test import APIClient

from integration_tests.harness import JourneyCase
from world.character_creation.factories import RealmFactory
from world.character_sheets.factories import GenderFactory
from world.roster.factories import (
    FamilyFactory,
    KinspersonFactory,
    ParentageEdgeFactory,
    UnionFactory,
    UnionKindFactory,
)
from world.societies.factories import OrganizationFactory
from world.societies.houses.almanach import (
    assign_holder,
    charter_fief,
    plant_rung,
    publish_house,
    record_claim,
)
from world.societies.houses.almanach_reads import ladder_for_realm
from world.societies.houses.constants import (
    SuccessionDerivation,
    SuccessionGenderTiebreak,
    SuccessionOrdering,
    TitleStation,
    TitleTier,
)
from world.societies.houses.models import FealtyEdge, SuccessionLaw, Title


class ChartersAndClaimsJourney(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.realm = RealmFactory(name="Luxen")
        cls.throne = OrganizationFactory(name="The Umbral Throne")
        cls.empire_realm = RealmFactory(name="Umbros")
        cls.imperial = plant_rung(
            realm=cls.empire_realm,
            tier=TitleTier.EMPIRE,
            name="The Umbral Empire",
            held_by=cls.throne,
        )
        cls.republic = plant_rung(realm=cls.realm, tier=TitleTier.KINGDOM, name="Republic of Luxen")
        cls.brittany = plant_rung(
            realm=cls.realm, tier=TitleTier.DUCHY, name="Brittany", parent_title=cls.republic
        )
        cls.anjou = plant_rung(
            realm=cls.realm, tier=TitleTier.DUCHY, name="Anjou", parent_title=cls.republic
        )

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Map Room")
        self.staff = self.make_player("Apostate", room=room)
        account = self.account_of(self.staff)
        account.is_staff = True
        account.save()
        self.player = self.make_player("Hobb", room=room)

    def test_a_dormant_crown_is_chartered_claimed_and_read_back(self) -> None:
        planted = self.web(
            self.staff,
            "almanach_plant_rung",
            realm_id=self.realm.pk,
            tier=TitleTier.KINGDOM,
            name="Kingdom of Luxen",
        )
        assert planted.detail.success, planted.detail.message
        old_crown = Title.objects.get(pk=planted.detail.data["title_id"])
        told = self.web(
            self.staff,
            "almanach_set_station",
            title_id=old_crown.pk,
            station=TitleStation.TITULAR,
        )
        assert told.detail.success, told.detail.message
        for fief in (self.brittany, self.anjou):
            charted = self.web(
                self.staff,
                "almanach_charter_fief",
                title_id=old_crown.pk,
                fief_title_id=fief.pk,
                basis="Before the revolt",
            )
            assert charted.detail.success, charted.detail.message
        sharlotte = KinspersonFactory(name="Sharlotte")
        claimed = self.web(
            self.staff,
            "almanach_record_claim",
            title_id=old_crown.pk,
            kinsperson_id=sharlotte.pk,
            basis="The exiled queen",
        )
        assert claimed.detail.success, claimed.detail.message
        rows = {r.title_id: r for r in ladder_for_realm(self.realm).rows}
        assert rows[old_crown.pk].state == "Titular"
        assert not rows[old_crown.pk].claimable
        assert rows[old_crown.pk].claimant_name == "Sharlotte"
        # the Almanach title page says what the charter holds and who claims it
        page = self.api(self.account_of(self.staff)).get(
            f"/api/almanach/titles/{old_crown.pk}/document/"
        )
        assert page.status_code == 200, page.content
        assert [f["name"] for f in page.data["chartered_fiefs"]] == ["Anjou", "Brittany"]
        assert page.data["claims"][0]["basis"] == "The exiled queen"
        assert page.data["title"]["station"] == TitleStation.TITULAR
        assert page.data["chain"][0]["name"] == "Luxen"

    def test_a_pledged_duchy_swears_to_the_crown_it_was_pledged_to(self) -> None:
        pledged = self.web(
            self.staff,
            "almanach_set_pledged_liege",
            title_id=self.brittany.pk,
            liege_title_id=self.imperial.pk,
        )
        assert pledged.detail.success, pledged.detail.message
        dukes = OrganizationFactory(name="House Brittany")
        assign_holder(self.brittany, dukes)
        assert FealtyEdge.objects.get(vassal=dukes).liege_id == self.throne.pk

    def test_a_spouse_waits_until_staff_have_set_up_marriage(self) -> None:
        family = FamilyFactory(name="Crownfast")
        house = OrganizationFactory(name="House Crownfast", family=family)
        wedding = {
            "org_id": house.pk,
            "name": "Aldric",
            "relation": "spouse",
            "spouse_kinsperson_id": KinspersonFactory(family=family, name="Beatrys").pk,
        }
        refused = self.web(self.staff, "almanach_edit_kin", **wedding)
        assert not refused.detail.success
        assert refused.detail.message == "Staff have not set up marriage yet."

        UnionKindFactory(name="Marriage")
        recorded = self.web(self.staff, "almanach_edit_kin", **wedding)
        assert recorded.detail.success, recorded.detail.message

    def test_a_player_is_refused_and_the_picker_lists_only_undefined_houses(self) -> None:
        for key, kwargs in (
            (
                "almanach_charter_fief",
                {"title_id": self.republic.pk, "fief_title_id": self.anjou.pk},
            ),
            ("almanach_record_claim", {"title_id": self.anjou.pk, "kinsperson_id": 0}),
            ("almanach_set_station", {"title_id": self.anjou.pk, "station": TitleStation.TITULAR}),
            ("almanach_set_pledged_liege", {"title_id": self.anjou.pk, "liege_title_id": None}),
        ):
            refused = self.web(self.player, key, **kwargs)
            assert not refused.detail.success, key
        titular = plant_rung(
            realm=self.realm,
            tier=TitleTier.DUCHY,
            name="Old Anjou",
            parent_title=self.republic,
            station=TitleStation.TITULAR,
        )
        inner = Title.objects.get(seat_domain=self.anjou.seat_domain, tier=TitleTier.COUNTY)
        response = self.api(self.account_of(self.player)).get(
            "/api/character-creation/house-titles/"
        )
        assert response.status_code == 200, response.content
        ids = {t["id"] for t in response.data}
        assert self.anjou.pk in ids
        assert self.republic.pk not in ids
        assert titular.pk not in ids
        assert inner.pk not in ids

    def test_staff_see_the_heir_and_an_open_seat(self) -> None:
        """Ruling 5 and call 11 of #6197: the page names the heir, and says the seat is
        open once the ruler is dead. Nobody is seated by it."""
        family = FamilyFactory(name="Anjou")
        law = SuccessionLaw.objects.create(
            name="Feudal law",
            derivation=SuccessionDerivation.BLOOD,
            ordering_rule=SuccessionOrdering.MOST_POWERFUL_GIFTED,
        )
        house = OrganizationFactory(name="House Anjou", family=family, default_succession_law=law)
        assign_holder(self.anjou, house)
        duke = KinspersonFactory(name="Duke", family=family)
        self.anjou.holder = duke
        self.anjou.save()
        for name, rating in (("Elder", 1), ("Stronger", 3)):
            child = KinspersonFactory(name=name, family=family, gifted_rating=rating)
            ParentageEdgeFactory(child=child, parent=duke)

        def page() -> dict:
            client = self.api(self.account_of(self.staff))
            response = client.get(f"/api/almanach/titles/{self.anjou.pk}/document/")
            assert response.status_code == 200, response.content
            return response.data["title"]

        before = page()
        assert before["succession"] == "Feudal law"
        assert before["passes"] == "By blood"
        assert [heir["name"] for heir in before["heirs"]] == ["Stronger", "Elder"]
        assert not before["seat_open"]
        duke.is_deceased = True
        duke.save()
        after = page()
        assert after["seat_open"]
        assert after["holder_id"] == duke.pk

    def test_the_heir_by_family_shape(self) -> None:
        """Owner rulings on #6197, as the staff title page reads: no child, the spouse; equal
        levels, the older; only women inherit, no man however strong."""
        family = FamilyFactory(name="Anjou")
        law = SuccessionLaw.objects.create(
            name="Feudal law",
            derivation=SuccessionDerivation.BLOOD,
            ordering_rule=SuccessionOrdering.MOST_POWERFUL_GIFTED,
        )
        house = OrganizationFactory(name="House Anjou", family=family, default_succession_law=law)
        assign_holder(self.anjou, house)
        ruler = KinspersonFactory(name="Ruler", family=family)
        self.anjou.holder = ruler
        self.anjou.save()
        UnionFactory(
            kind=UnionKindFactory(name="Marriage", confers_wedlock=True),
            members=[ruler, KinspersonFactory(name="Husband")],
        )
        client = self.api(self.account_of(self.staff))

        def heirs() -> list[str]:
            response = client.get(f"/api/almanach/titles/{self.anjou.pk}/document/")
            assert response.status_code == 200, response.content
            return [heir["name"] for heir in response.data["title"]["heirs"]]

        def child(name: str, gender: str, *, age: int, rating: int) -> None:
            ParentageEdgeFactory(
                parent=ruler,
                child=KinspersonFactory(
                    name=name,
                    family=family,
                    gender=GenderFactory(key=gender),
                    age=age,
                    gifted_rating=rating,
                ),
            )

        assert heirs() == ["Husband"]
        child("Daughter", "female", age=20, rating=2)
        child("Older Son", "male", age=30, rating=2)
        assert heirs() == ["Older Son", "Daughter"]
        child("Strong Son", "male", age=18, rating=5)
        assert heirs() == ["Strong Son", "Older Son", "Daughter"]
        law.gender_tiebreak = SuccessionGenderTiebreak.FEMALE_ONLY
        law.save()
        assert heirs() == ["Daughter"]

    def test_anyone_reads_who_rules_a_realm_and_who_disputes_it(self) -> None:
        """Scenarios 1, 2 and 4 of #6197, as a visitor with no account."""
        church = OrganizationFactory(name="The Church")
        assign_holder(self.republic, church)
        self.republic.succession_law = SuccessionLaw.objects.create(
            name="Theocracy",
            description="The Church names its own.",
            derivation=SuccessionDerivation.STORY,
        )
        self.republic.holder_style_male = self.republic.holder_style_female = "Dominus"
        self.republic.holder_style_neutral = "Dominus"
        elder = KinspersonFactory(name="Leopold")
        self.republic.holder = elder
        self.republic.save()
        charter_fief(title=self.imperial, fief=self.republic, basis="In revolt, at war")
        for name, basis in (("Sharlotte", "By her husband's law"), ("The Twins", "By blood")):
            record_claim(title=self.republic, claimant=KinspersonFactory(name=name), basis=basis)

        def crowns(slug: str) -> list[dict]:
            response = APIClient().get(f"/api/realms/{slug}/crowns/")
            assert response.status_code == 200, response.content
            return response.data

        # an unpublished house is not named, and neither is its ruler
        (crown,) = crowns("luxen")
        assert (crown["ruler"], crown["ruling_body"]) == ("", "")
        publish_house(church)
        (crown,) = crowns("luxen")
        assert crown["ruler"] == "Dominus Leopold"
        assert crown["ruling_body"] == "The Church"
        assert crown["government"] == "Theocracy"
        assert crown["government_description"] == "The Church names its own."
        assert [(c["name"], c["note"]) for c in crown["claims"]] == [
            ("Sharlotte", "By her husband's law"),
            ("The Twins", "By blood"),
        ]
        assert crown["chartered_by"][0]["name"] == "The Umbral Empire"
        (empire,) = crowns("umbros")
        assert [(f["name"], f["note"]) for f in empire["charter"]] == [
            ("Republic of Luxen", "In revolt, at war")
        ]
        assert crown["heir"] == ""  # only by story
        elder.is_deceased = True
        elder.save()
        assert crowns("luxen")[0]["ruler"] == ""

    def test_anyone_reads_the_heir_and_never_a_secret_child(self) -> None:
        """The heir by blood on the realm page comes from the public record only."""
        empress = KinspersonFactory(name="Empress")
        known = KinspersonFactory(name="Known Child", age=20)
        secret = KinspersonFactory(name="Secret Child", age=30)
        ParentageEdgeFactory(child=known, parent=empress)
        ParentageEdgeFactory(child=secret, parent=empress, is_public_record=False)
        self.imperial.holder = empress
        self.imperial.succession_law = SuccessionLaw.objects.create(
            name="Eldest inherits", derivation=SuccessionDerivation.BLOOD
        )
        self.imperial.save()

        def heir() -> str:
            (empire,) = APIClient().get("/api/realms/umbros/crowns/").data
            return empire["heir"]

        assert heir() == ""  # the throne is not published yet
        publish_house(self.throne)
        assert heir() == "Known Child"
        self.imperial.holder = None
        self.imperial.save()
        assert heir() == ""  # nobody to be heir to
        self.imperial.holder = empress
        self.imperial.save()
        known.believed_deceased = True
        known.save()
        assert heir() == ""

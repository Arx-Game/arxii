"""Tests for the houses system (#1884): naming, recognition, succession,
fealty, pacts, domains, and the house feed."""

from django.test import TestCase, override_settings

from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory, GenderFactory
from world.character_sheets.services import create_character_with_sheet
from world.currency.services import (
    accrue_income_stream,
    get_or_create_treasury,
    transfer,
)
from world.projects.constants import ProjectKind, ProjectStatus
from world.roster.constants import NOBLE_KIND_NAME, MembershipBasis
from world.roster.factories import (
    FamilyFactory,
    FamilyKindFactory,
    KinspersonFactory,
    ParentageEdgeFactory,
    UnionFactory,
    UnionKindFactory,
)
from world.roster.models import FamilyMembership, ParentageEdge
from world.roster.services.kinship import add_membership
from world.scenes.factories import PersonaFactory
from world.societies.factories import OrganizationFactory
from world.societies.houses.constants import (
    DERIVED_NAME_ALIAS_CATEGORY,
    DomainCrisisSeverity,
    NameDegree,
    PactCommitmentKind,
    PactDissolutionReason,
    RecognitionRuleKind,
    SuccessionDerivation,
    SuccessionGenderTiebreak,
    SuccessionOrdering,
    TitleSuffixMode,
    TitleTier,
)
from world.societies.houses.models import (
    DomainCrisis,
    HoldingKind,
    HouseRecognitionRule,
    MarriagePact,
    NobiliaryParticle,
    SuccessionLaw,
    Title,
)
from world.societies.houses.services import (
    CommitmentSpec,
    HousesServiceError,
    acknowledge_into_family,
    add_holding,
    breach_commitment,
    complete_domain_improvement,
    create_domain,
    derive_succession_candidates,
    dissolve_pact,
    full_display_name,
    handle_death_for_pacts,
    liege_chain_of,
    recognize_birth,
    sign_marriage_pact,
    start_domain_improvement,
    swear_fealty,
    sync_name_aliases,
    vassals_of,
)
from world.traits.factories import CheckOutcomeFactory


def _make_house(family_name: str = "Velaryon"):
    family = FamilyFactory(name=family_name, kind=FamilyKindFactory(name=NOBLE_KIND_NAME))
    org = OrganizationFactory(name=f"House {family_name}", family=family)
    return family, org


class DisplayNameTests(TestCase):
    """First + particle + House naming (#1884)."""

    def test_particle_renders_between_first_and_house(self):
        family, org = _make_house("Argente")
        NobiliaryParticle.objects.create(
            realm=org.society.realm,
            kind=FamilyKindFactory(name=NOBLE_KIND_NAME),
            particle="du",
        )
        person = KinspersonFactory(name="Lysande Argente", family=family)
        self.assertEqual(full_display_name(person), "Lysande du Argente")

    def test_no_particle_row_renders_plain(self):
        family, _org = _make_house("Umbra")
        person = KinspersonFactory(name="Kael Umbra", family=family)
        self.assertEqual(full_display_name(person), "Kael Umbra")

    def test_unhoused_person_keeps_bare_name(self):
        person = KinspersonFactory(name="Nix")
        self.assertEqual(full_display_name(person), "Nix")


class CanonNamingTests(TestCase):
    """Canon particle grammar (#3261): bands, taken-in forms, née, degrees."""

    @classmethod
    def setUpTestData(cls):
        from django.utils import timezone

        cls.female = GenderFactory(key="female")
        cls.regente, cls.regente_org = _make_house("Regente")
        cls.society = cls.regente_org.society
        cls.realm = cls.society.realm
        noble = FamilyKindFactory(name=NOBLE_KIND_NAME)
        cls.vaelmont = FamilyFactory(name="Vaelmont", kind=noble)
        cls.vaelmont_org = OrganizationFactory(
            name="House Vaelmont", family=cls.vaelmont, society=cls.society
        )
        # Luxen canon rows: du at duchy+, attached D' below, dau taken-in.
        NobiliaryParticle.objects.create(
            realm=cls.realm,
            kind=noble,
            tier_floor=TitleTier.DUCHY,
            particle="du",
            taken_in_particle="dau",
        )
        NobiliaryParticle.objects.create(
            realm=cls.realm,
            kind=noble,
            tier_floor="",
            particle="D'",
            taken_in_particle="dau",
        )
        Title.objects.create(
            name="Duchy of Vaelmont",
            tier=TitleTier.DUCHY,
            realm=cls.realm,
            house=cls.vaelmont_org,
        )
        cls.now = timezone.now()

    def _member(self, name, family, basis, *, gender=None, also_born_in=None):
        from django.utils import timezone

        person = KinspersonFactory(name=name, family=family, gender=gender)
        if also_born_in is not None:
            FamilyMembership.objects.create(
                kinsperson=person,
                family=also_born_in,
                basis=MembershipBasis.BORN,
                is_primary=False,
                started_at=timezone.now(),
            )
        FamilyMembership.objects.create(
            kinsperson=person,
            family=family,
            basis=basis,
            started_at=timezone.now(),
        )
        return person

    def test_banded_particle_follows_house_tier(self):
        ducal = self._member("Elia Vaelmont", self.vaelmont, MembershipBasis.BORN)
        self.assertEqual(full_display_name(ducal), "Elia du Vaelmont")

    def test_lesser_band_particle_attaches_unspaced(self):
        lesser = self._member("Sybel Regente", self.regente, MembershipBasis.BORN)
        self.assertEqual(full_display_name(lesser), "Sybel D'Regente")

    def test_taken_in_full_formal_carries_bare_nee_segment(self):
        bride = self._member(
            "Sharlotte Vaelmont",
            self.vaelmont,
            MembershipBasis.MARRIED_IN,
            also_born_in=self.regente,
        )
        self.assertEqual(full_display_name(bride), "Sharlotte ne Regente dau Vaelmont")

    def test_common_degree_omits_nee_segment(self):
        bride = self._member(
            "Sharlotte Vaelmont",
            self.vaelmont,
            MembershipBasis.MARRIED_IN,
            also_born_in=self.regente,
        )
        self.assertEqual(
            full_display_name(bride, degree=NameDegree.COMMON),
            "Sharlotte dau Vaelmont",
        )

    def test_familiar_degree_is_bare_first_name(self):
        bride = self._member(
            "Sharlotte Vaelmont",
            self.vaelmont,
            MembershipBasis.MARRIED_IN,
            also_born_in=self.regente,
        )
        self.assertEqual(full_display_name(bride, degree=NameDegree.FAMILIAR), "Sharlotte")

    def test_adopted_wears_taken_in_form_without_nee(self):
        ward = self._member("Cyn Vaelmont", self.vaelmont, MembershipBasis.ADOPTED)
        self.assertEqual(full_display_name(ward), "Cyn dau Vaelmont")

    def test_styled_degree_and_title_suffix(self):
        queen = self._member(
            "Sharlotte Vaelmont",
            self.vaelmont,
            MembershipBasis.MARRIED_IN,
            gender=self.female,
            also_born_in=self.regente,
        )
        Title.objects.create(
            name="Monarch of Luxen",
            tier=TitleTier.KINGDOM,
            realm=self.realm,
            house=self.vaelmont_org,
            holder=queen,
        )
        self.assertEqual(
            full_display_name(queen, degree=NameDegree.STYLED),
            "Queen Sharlotte dau Vaelmont",
        )
        self.assertEqual(
            full_display_name(queen, title_suffix=TitleSuffixMode.PRIMARY),
            "Queen Sharlotte ne Regente dau Vaelmont, Monarch of Luxen",
        )

    def test_taken_in_blank_falls_back_to_born_form(self):
        family, org = _make_house("Redcloud")
        NobiliaryParticle.objects.create(
            realm=org.society.realm,
            kind=FamilyKindFactory(name=NOBLE_KIND_NAME),
            particle="ul",
            taken_in_particle="",
        )
        ward = self._member("Ryska Redcloud", family, MembershipBasis.ADOPTED)
        self.assertEqual(full_display_name(ward), "Ryska ul Redcloud")


class NameAliasTests(TestCase):
    """Derived-name aliases sync onto the character object (#3261)."""

    @classmethod
    def setUpTestData(cls):
        cls.regente, cls.regente_org = _make_house("Regente")
        cls.realm = cls.regente_org.society.realm
        noble = FamilyKindFactory(name=NOBLE_KIND_NAME)
        cls.vaelmont = FamilyFactory(name="Vaelmont", kind=noble)
        cls.vaelmont_org = OrganizationFactory(
            name="House Vaelmont", family=cls.vaelmont, society=cls.regente_org.society
        )
        NobiliaryParticle.objects.create(
            realm=cls.realm,
            kind=noble,
            particle="du",
            taken_in_particle="dau",
        )

    def _derived_aliases(self, character) -> set[str]:
        return set(
            character.aliases.get(
                category=DERIVED_NAME_ALIAS_CATEGORY, return_list=True, default=[]
            )
        )

    def test_membership_writes_resync_degree_aliases(self):
        character, sheet, _persona = create_character_with_sheet(
            character_key="Sharlotte Regente",
            primary_persona_name="Sharlotte Regente",
        )
        person = KinspersonFactory(name="Sharlotte Regente", sheet=sheet)
        add_membership(kinsperson=person, family=self.regente, basis=MembershipBasis.BORN)
        self.assertIn("sharlotte du regente", self._derived_aliases(character))
        self.assertIn("sharlotte", self._derived_aliases(character))

        add_membership(kinsperson=person, family=self.vaelmont, basis=MembershipBasis.MARRIED_IN)
        aliases = self._derived_aliases(character)
        self.assertIn("sharlotte dau vaelmont", aliases)
        self.assertIn("sharlotte ne regente dau vaelmont", aliases)
        self.assertNotIn("sharlotte du regente", aliases)

    def test_sheetless_kin_sync_is_a_noop(self):
        person = KinspersonFactory(name="Quiet Cousin")
        sync_name_aliases(person)  # must not raise


class RecognitionTests(TestCase):
    """Realm recognition rules applied to births (#1884)."""

    @classmethod
    def setUpTestData(cls):
        cls.female = GenderFactory(key="female")
        cls.male = GenderFactory(key="male")
        cls.family, cls.org = _make_house()
        cls.realm = cls.org.society.realm
        cls.wedlock_kind = UnionKindFactory(name="Marriage", confers_wedlock=True)

    def _birth(self, *, mother=None, father=None, union=None):
        child = KinspersonFactory(name="Newborn")
        if mother is not None:
            ParentageEdgeFactory(child=child, parent=mother, born_within_union=union)
        if father is not None:
            ParentageEdgeFactory(child=child, parent=father, born_within_union=union)
        return child

    def test_matrilineal_auto_recognizes_in_wedlock(self):
        HouseRecognitionRule.objects.create(
            realm=self.realm, kind=RecognitionRuleKind.MATRILINEAL_AUTO_WEDLOCK
        )
        mother = KinspersonFactory(gender=self.female, family=self.family)
        spouse = KinspersonFactory(gender=self.male)
        union = UnionFactory(kind=self.wedlock_kind, members=[mother, spouse])
        child = self._birth(mother=mother, father=spouse, union=union)
        membership = recognize_birth(child)
        self.assertIsNotNone(membership)
        self.assertEqual(membership.basis, MembershipBasis.BORN)
        child.refresh_from_db()
        self.assertEqual(child.family_id, self.family.pk)

    def test_matrilineal_out_of_wedlock_is_mothers_option(self):
        HouseRecognitionRule.objects.create(
            realm=self.realm, kind=RecognitionRuleKind.MATRILINEAL_AUTO_WEDLOCK
        )
        HouseRecognitionRule.objects.create(
            realm=self.realm, kind=RecognitionRuleKind.MOTHER_OPTION_OUT_OF_WEDLOCK
        )
        mother = KinspersonFactory(gender=self.female, family=self.family)
        child = self._birth(mother=mother)
        self.assertIsNone(recognize_birth(child))
        # The option, exercised:
        membership = acknowledge_into_family(child, self.family)
        self.assertEqual(membership.basis, MembershipBasis.LEGITIMIZED)

    def test_patrilineal_auto_recognizes_in_wedlock(self):
        HouseRecognitionRule.objects.create(
            realm=self.realm, kind=RecognitionRuleKind.PATRILINEAL_AUTO_WEDLOCK
        )
        father = KinspersonFactory(gender=self.male, family=self.family)
        wife = KinspersonFactory(gender=self.female)
        union = UnionFactory(kind=self.wedlock_kind, members=[father, wife])
        child = self._birth(mother=wife, father=father, union=union)
        membership = recognize_birth(child)
        self.assertIsNotNone(membership)
        self.assertEqual(membership.family_id, self.family.pk)

    def test_consort_children_of_titleholder_recognized_without_wedlock(self):
        HouseRecognitionRule.objects.create(
            realm=self.realm, kind=RecognitionRuleKind.CONSORT_CHILDREN_ENNOBLED
        )
        matriarch = KinspersonFactory(gender=self.female, family=self.family)
        Title.objects.create(
            name="Countess of Emberfall",
            tier="county",
            realm=self.realm,
            house=self.org,
            holder=matriarch,
        )
        consort = KinspersonFactory(gender=self.male)
        child = self._birth(mother=matriarch, father=consort)
        membership = recognize_birth(child)
        self.assertIsNotNone(membership)
        self.assertEqual(membership.family_id, self.family.pk)

    def test_already_familied_child_untouched(self):
        other = FamilyFactory(name="Otherkin")
        child = KinspersonFactory(family=other)
        self.assertIsNone(recognize_birth(child))


class SuccessionTests(TestCase):
    """Who inherits a title under each government (#6197, rulings 5 and 6 and calls 8 to 10).

    The daughters-first rule itself is the property in
    ``integration_tests/fuzz/test_succession_order_properties.py``.
    """

    @classmethod
    def setUpTestData(cls):
        cls.female = GenderFactory(key="female", display_name="Female")
        cls.male = GenderFactory(key="male", display_name="Male")
        cls.family, cls.org = _make_house("Ashmere")
        cls.realm = cls.org.society.realm
        cls.ruler = KinspersonFactory(name="Ruler", age=60, family=cls.family)
        cls.wedlock = UnionKindFactory(name="Marriage", confers_wedlock=True)

    def _heirs(self, *, derivation=SuccessionDerivation.BLOOD, **settings):
        settings.setdefault("ordering_rule", SuccessionOrdering.MOST_POWERFUL_GIFTED)
        law = SuccessionLaw.objects.create(name=derivation, derivation=derivation, **settings)
        title = Title.objects.create(
            name=f"Seat by {derivation}",
            tier="duchy",
            realm=self.realm,
            house=self.org,
            holder=self.ruler,
            succession_law=law,
        )
        return [heir.name for heir in derive_succession_candidates(title)]

    def _child(self, name, gender, *, rating=0, union=None, **fields):
        fields = {"age": 20, "family": self.family, **fields}
        child = KinspersonFactory(name=name, gender=gender, gifted_rating=rating, **fields)
        ParentageEdgeFactory(child=child, parent=self.ruler, born_within_union=union)
        return child

    def _wed(self, name, gender):
        spouse = KinspersonFactory(name=name, gender=gender)
        UnionFactory(kind=self.wedlock, members=[self.ruler, spouse])
        add_membership(kinsperson=spouse, family=self.family, basis=MembershipBasis.MARRIED_IN)
        return spouse

    def test_the_highest_level_child_inherits_then_the_older(self):
        self._child("Elder Son", self.male, rating=2, age=30)
        self._child("Younger Daughter", self.female, rating=2, age=25)
        self._child("Strongest", self.male, rating=3, age=18)
        self._child("Dead", self.female, rating=5, is_deceased=True)
        self._child("Outside the family", self.female, rating=5, family=None)
        self.assertEqual(self._heirs(), ["Strongest", "Elder Son", "Younger Daughter"])

    def test_a_played_heir_is_read_from_their_sheet(self):
        """Gender, age and level live on the sheet; the family tree node holds none."""
        played = {}
        for name, gender, years in (
            ("Played Son", self.male, 40),
            ("Older Daughter", self.female, 30),
            ("Younger Daughter", self.female, 20),
        ):
            sheet = CharacterSheetFactory(gender=gender, matured_years=years)
            played[name] = self._child("", None, age=None, sheet=sheet)
        law = SuccessionLaw.objects.create(
            name="Daughters first",
            derivation=SuccessionDerivation.BLOOD,
            ordering_rule=SuccessionOrdering.MOST_POWERFUL_GIFTED,
            gender_tiebreak=SuccessionGenderTiebreak.FEMALE,
        )
        title = Title.objects.create(
            name="Seat",
            tier="duchy",
            realm=self.realm,
            house=self.org,
            holder=self.ruler,
            succession_law=law,
        )
        names = ["Older Daughter", "Younger Daughter", "Played Son"]
        self.assertEqual(derive_succession_candidates(title), [played[name] for name in names])
        law.gender_tiebreak = SuccessionGenderTiebreak.FEMALE_ONLY
        self.assertEqual(derive_succession_candidates(title), [played[name] for name in names[:2]])

    def test_where_only_women_inherit_a_man_is_never_named(self):
        self._child("Son", self.male, rating=5)
        aunt = KinspersonFactory(name="Aunt", gender=self.female)
        add_membership(kinsperson=aunt, family=self.family, basis=MembershipBasis.BORN)
        self._wed("Wife", self.female)
        only_women = {"gender_tiebreak": SuccessionGenderTiebreak.FEMALE_ONLY}
        self.assertEqual(self._heirs(**only_women), ["Aunt", "Wife"])

    def test_a_daughter_passed_over_does_not_return_as_a_relative(self):
        """Born out of wedlock where the law asks for it, and only women inherit."""
        daughter = self._child("Out of wedlock", self.female, rating=5)
        add_membership(kinsperson=daughter, family=self.family, basis=MembershipBasis.BORN)
        self._wed("Wife", self.female)
        only_women = {"gender_tiebreak": SuccessionGenderTiebreak.FEMALE_ONLY}
        self.assertEqual(self._heirs(require_wedlock=True, **only_women), ["Wife"])

    def test_a_visitor_reads_the_heir_the_world_believes_in(self):
        """The public heir gives away neither a false parent nor a masked marriage."""
        believed = self._child("Believed Child", self.male, age=30)
        true_child = self._child("True Child", self.male, age=20)
        edge = ParentageEdge.objects.get(child=believed)
        edge.is_true = False
        edge.save()
        self.assertEqual(self._heirs(), ["True Child"])
        title = Title.objects.get(house=self.org, holder=self.ruler)
        self.assertEqual(derive_succession_candidates(title, viewer=None), [believed, true_child])
        for child in (believed, true_child):
            child.is_deceased = True
            child.save()
        spouse = self._wed("Masked Spouse", self.male)
        self.assertEqual(derive_succession_candidates(title, viewer=None), [spouse])
        union = spouse.unions.get()
        union.made_under_faces = True
        union.save()
        self.assertEqual(derive_succession_candidates(title, viewer=None), [])
        self.assertEqual(derive_succession_candidates(title), [spouse])

    def test_a_childless_ruler_is_followed_by_the_spouse(self):
        self._wed("Husband", self.male)
        self.assertEqual(self._heirs(), ["Husband"])

    def test_the_eldest_child_born_in_wedlock(self):
        spouse = KinspersonFactory(name="Spouse", is_deceased=True)
        union = UnionFactory(kind=self.wedlock, members=[self.ruler, spouse])
        self._child("Younger", self.female, rating=5, age=20, union=union)
        self._child("Eldest", self.male, age=30, union=union)
        self._child("Out of wedlock", self.male, age=40)
        self.assertEqual(
            self._heirs(ordering_rule=SuccessionOrdering.ELDEST, require_wedlock=True),
            ["Eldest", "Younger"],
        )

    def test_a_vote_lists_the_family_and_a_story_names_nobody(self):
        for name in ("Elector A", "Elector B"):
            add_membership(
                kinsperson=KinspersonFactory(name=name),
                family=self.family,
                basis=MembershipBasis.BORN,
            )
        self.assertEqual(
            set(self._heirs(derivation=SuccessionDerivation.VOTE)), {"Elector A", "Elector B"}
        )
        self.assertEqual(self._heirs(derivation=SuccessionDerivation.STORY), [])

    def test_a_title_follows_its_house_unless_it_has_a_government_of_its_own(self):
        self._child("Heir", self.female)
        blood = SuccessionLaw.objects.create(name="Blood", derivation=SuccessionDerivation.BLOOD)
        story = SuccessionLaw.objects.create(name="Story", derivation=SuccessionDerivation.STORY)
        self.org.default_succession_law = blood
        self.org.save(update_fields=["default_succession_law"])
        title = Title.objects.create(
            name="Seat", tier="duchy", realm=self.realm, house=self.org, holder=self.ruler
        )
        self.assertEqual([h.name for h in derive_succession_candidates(title)], ["Heir"])
        title.succession_law = story
        self.assertEqual(derive_succession_candidates(title), [])


class FealtyTests(TestCase):
    """The realm tree (#1884)."""

    def test_swear_walk_and_cycle_refusal(self):
        crown = OrganizationFactory(name="The Crown")
        duchy = OrganizationFactory(name="Duchy Ash")
        county = OrganizationFactory(name="County Brack")
        swear_fealty(vassal=duchy, liege=crown)
        swear_fealty(vassal=county, liege=duchy)
        self.assertEqual(vassals_of(crown), [duchy])
        self.assertEqual(set(vassals_of(crown, recursive=True)), {duchy, county})
        self.assertEqual(liege_chain_of(county), [duchy, crown])
        with self.assertRaises(HousesServiceError):
            swear_fealty(vassal=crown, liege=county)


class PactTests(TestCase):
    """Marriage pacts: coded commitments fire; the pact dies with a spouse."""

    @classmethod
    def setUpTestData(cls):
        cls.senior_family, cls.senior = _make_house("Imperial")
        cls.junior_family, cls.junior = _make_house("Ridgeback")
        cls.wedlock = UnionKindFactory(name="Marriage", confers_wedlock=True)
        cls.bride = KinspersonFactory(name="Imperial Daughter", family=cls.senior_family)
        cls.groom = KinspersonFactory(name="Gifted Warrior", family=cls.junior_family)
        cls.union = UnionFactory(kind=cls.wedlock, members=[cls.bride, cls.groom])

    def test_dowry_moves_treasury_coin_at_signing(self):
        transfer(amount=5000, reason="seed", to_treasury=get_or_create_treasury(self.senior))
        sign_marriage_pact(
            union=self.union,
            senior_house=self.senior,
            junior_house=self.junior,
            commitments=[CommitmentSpec(kind=PactCommitmentKind.DOWRY, amount=3000)],
        )
        self.assertEqual(get_or_create_treasury(self.senior).balance, 2000)
        self.assertEqual(get_or_create_treasury(self.junior).balance, 3000)

    def test_subsidy_materializes_obligation_and_dissolution_stops_it(self):
        pact = sign_marriage_pact(
            union=self.union,
            senior_house=self.senior,
            junior_house=self.junior,
            commitments=[CommitmentSpec(kind=PactCommitmentKind.SUBSIDY, percent=10)],
        )
        commitment = pact.commitments.get()
        self.assertIsNotNone(commitment.obligation)
        self.assertTrue(commitment.obligation.active)
        self.assertEqual(commitment.obligation.percent, 10)
        dissolve_pact(pact, reason=PactDissolutionReason.ANNULMENT)
        commitment.obligation.refresh_from_db()
        self.assertFalse(commitment.obligation.active)

    def test_residency_marries_junior_spouse_into_senior_family(self):
        sign_marriage_pact(
            union=self.union,
            senior_house=self.senior,
            junior_house=self.junior,
            commitments=[
                CommitmentSpec(kind=PactCommitmentKind.RESIDENCY, committed_person=self.groom)
            ],
        )
        self.groom.refresh_from_db()
        self.assertEqual(self.groom.family_id, self.senior_family.pk)
        membership = FamilyMembership.objects.get(
            kinsperson=self.groom, family=self.senior_family, ended_at__isnull=True
        )
        self.assertEqual(membership.basis, MembershipBasis.MARRIED_IN)

    def test_pact_dies_with_a_spouse(self):
        pact = sign_marriage_pact(
            union=self.union, senior_house=self.senior, junior_house=self.junior
        )
        self.bride.is_deceased = True
        self.bride.save(update_fields=["is_deceased"])
        dissolved = handle_death_for_pacts(self.bride)
        self.assertEqual([p.pk for p in dissolved], [pact.pk])
        pact.refresh_from_db()
        self.assertEqual(pact.dissolution_reason, PactDissolutionReason.DEATH)

    def test_breach_stamps_and_stops_obligation(self):
        pact = sign_marriage_pact(
            union=self.union,
            senior_house=self.senior,
            junior_house=self.junior,
            commitments=[CommitmentSpec(kind=PactCommitmentKind.SUBSIDY, percent=5)],
        )
        commitment = pact.commitments.get()
        breach_commitment(commitment)
        self.assertIsNotNone(commitment.breached_at)
        commitment.obligation.refresh_from_db()
        self.assertFalse(commitment.obligation.active)

    def test_one_pact_per_union(self):
        sign_marriage_pact(union=self.union, senior_house=self.senior, junior_house=self.junior)
        with self.assertRaises(HousesServiceError):
            sign_marriage_pact(union=self.union, senior_house=self.senior, junior_house=self.junior)
        self.assertEqual(MarriagePact.objects.count(), 1)


class DomainTests(TestCase):
    """Domains feed the org books through the existing stream spine (#1884)."""

    @classmethod
    def setUpTestData(cls):
        cls.family, cls.org = _make_house("Westrock")
        cls.area = AreaFactory()
        cls.persona = PersonaFactory()

    def test_holding_materializes_income_stream(self):
        domain = create_domain(area=self.area, name="Westrock Vale", owner_org=self.org)
        kind = HoldingKind.objects.create(
            name="Farmland", stream_kind="domain_tax", base_gross=1200
        )
        holding = add_holding(domain=domain, kind=kind)
        self.assertEqual(holding.income_stream.organization, self.org)
        self.assertEqual(holding.income_stream.gross_amount, 1200)
        self.assertEqual(holding.income_stream.area, self.area)

    def test_accrual_scales_a_holdings_gross_by_domain_prosperity(self):
        # #2238 — prosperity drives income: a thriving domain amasses more per cycle.
        domain = create_domain(area=self.area, name="Westrock Vale", owner_org=self.org)
        kind = HoldingKind.objects.create(
            name="Farmland", stream_kind="domain_tax", base_gross=1000
        )
        stream = add_holding(domain=domain, kind=kind).income_stream

        for prosperity, expected in ((50, 1000), (100, 2000), (0, 0)):
            domain.prosperity = prosperity
            domain.save(update_fields=["prosperity"])
            stream.uncollected_pool = 0
            stream.save(update_fields=["uncollected_pool"])
            accrue_income_stream(stream)
            self.assertEqual(stream.uncollected_pool, expected, f"prosperity {prosperity}")

    def test_accrual_is_unscaled_for_non_domain_streams(self):
        from world.currency.models import OrgIncomeStream

        stream = OrgIncomeStream.objects.create(
            organization=self.org, name="Kickups", kind="crime_kickup", gross_amount=500
        )
        accrue_income_stream(stream)
        self.assertEqual(stream.uncollected_pool, 500)  # no domain_holding → no scaling

    def test_unrest_crisis_chance_is_zero_at_or_below_threshold(self):
        from world.societies.houses.services import unrest_crisis_chance

        self.assertEqual(unrest_crisis_chance(50), 0.0)
        self.assertEqual(unrest_crisis_chance(60), 0.0)

    def test_unrest_crisis_chance_scales_above_threshold(self):
        from world.societies.houses.services import unrest_crisis_chance

        self.assertAlmostEqual(unrest_crisis_chance(80), 0.4)  # (80 - 60) * 2 / 100

    def test_maybe_open_unrest_crisis_fires_on_a_low_roll(self):
        from world.societies.houses.models import DomainCrisis
        from world.societies.houses.services import maybe_open_unrest_crisis

        domain = create_domain(area=self.area, name="Restless", owner_org=self.org)
        domain.unrest = 80
        domain.save(update_fields=["unrest"])

        crisis = maybe_open_unrest_crisis(domain, roll=0.0)
        self.assertIsNotNone(crisis)
        self.assertEqual(DomainCrisis.objects.filter(domain=domain).count(), 1)

    def test_maybe_open_unrest_crisis_skips_while_one_is_open(self):
        from world.societies.houses.services import maybe_open_unrest_crisis

        domain = create_domain(area=self.area, name="Restless", owner_org=self.org)
        domain.unrest = 90
        domain.save(update_fields=["unrest"])

        maybe_open_unrest_crisis(domain, roll=0.0)
        # An unresolved crisis is already open → no second one piles on.
        self.assertIsNone(maybe_open_unrest_crisis(domain, roll=0.0))

    def test_maybe_open_unrest_crisis_never_fires_for_a_calm_domain(self):
        from world.societies.houses.services import maybe_open_unrest_crisis

        domain = create_domain(area=self.area, name="Calm", owner_org=self.org)  # unrest 10
        self.assertIsNone(maybe_open_unrest_crisis(domain, roll=0.0))

    def test_improvement_project_applies_on_success(self):
        domain = create_domain(area=self.area, name="Westrock Vale", owner_org=self.org)
        kind = HoldingKind.objects.create(
            name="Farmland", stream_kind="domain_tax", base_gross=1000
        )
        holding = add_holding(domain=domain, kind=kind)
        project = start_domain_improvement(
            domain=domain,
            persona=self.persona,
            cost=10_000,
            gross_increase=500,
            prosperity_increase=2,
            holding=holding,
        )
        self.assertEqual(project.kind, ProjectKind.DOMAIN_IMPROVEMENT)
        self.assertEqual(project.threshold_target, 100)
        project.outcome_tier = CheckOutcomeFactory(success_level=2)
        project.status = ProjectStatus.COMPLETED
        project.save()
        complete_domain_improvement(project)
        domain.refresh_from_db()
        holding.income_stream.refresh_from_db()
        self.assertEqual(domain.prosperity, 52)  # PLACEHOLDER default 50 + 2
        self.assertEqual(holding.income_stream.gross_amount, 1500)

    def test_failed_improvement_opens_crisis(self):
        domain = create_domain(area=self.area, name="Westrock Vale", owner_org=self.org)
        project = start_domain_improvement(
            domain=domain, persona=self.persona, cost=5000, prosperity_increase=1
        )
        project.outcome_tier = CheckOutcomeFactory(success_level=-2)
        project.status = ProjectStatus.FAILED
        project.save()
        complete_domain_improvement(project)
        crisis = DomainCrisis.objects.get(domain=domain)
        self.assertEqual(crisis.severity, DomainCrisisSeverity.TROUBLE)
        domain.refresh_from_db()
        self.assertEqual(domain.prosperity, 50)  # untouched on failure


@override_settings(SEED_SAMPLE_CONTENT=True)
class HousesSeedTests(TestCase):
    """The houses demo cluster is idempotent and walkable (#1884).

    ``realms.Realm`` is content-repo-owned (#2698); SEED_SAMPLE_CONTENT opts
    this suite into the sample-seeding path so "Arx" (and everything
    downstream of it in seed_houses_demo) actually seeds.
    """

    def test_seed_idempotent_and_walkable(self):
        from world.seeds.houses import (
            CROWN_ORG_NAME,
            DOMAIN_NAME,
            DUCAL_TITLE_NAME,
            HOUSE_ORG_NAME,
            seed_houses_demo,
        )
        from world.societies.models import Organization

        seed_houses_demo()
        seed_houses_demo()  # idempotent
        house = Organization.objects.get(name=HOUSE_ORG_NAME)
        self.assertIsNotNone(house.family)
        self.assertEqual(house.fealty.liege.name, CROWN_ORG_NAME)
        # `house.titles`/`house.domains` also carry the demo definer ladder's
        # own Kingdom-tier anchor + its bundled seat chain (#3983 Plan B Task
        # 7, `_seed_demo_definer_ladder`) — scope to the original ducal title
        # and domain by name rather than asserting a bare total count.
        title = house.titles.get(name=DUCAL_TITLE_NAME)
        self.assertIsNotNone(title.holder)
        domain = house.domains.get(name=DOMAIN_NAME)
        # Farmland plus the Quarry and Lumber camp material holdings (#696 gap 8).
        self.assertEqual(domain.holdings.count(), 3)
        holding = domain.holdings.get(kind__name="Farmland PLACEHOLDER")
        self.assertEqual(holding.income_stream.organization, house)

    def test_sample_vacancy_seeded_on_the_placeholder_house(self):
        """A single ``seed_houses_demo()`` call already seeds the sample Vacancy (#3648).

        Regression for a first pass that put this inside ``_seed_house_creator``,
        which runs before the placeholder house Organization exists on the very
        first (and, in production, only) call - the Vacancy never appeared through
        the real seeding pipeline. It now lands after the house is created and
        bound to its Family, in ``seed_houses_demo`` itself.
        """
        from world.seeds.houses import HOUSE_ORG_NAME, seed_houses_demo
        from world.societies.models import Vacancy

        seed_houses_demo()
        self.assertTrue(
            Vacancy.objects.filter(
                name="Household guard PLACEHOLDER", organization__name=HOUSE_ORG_NAME
            ).exists()
        )

        seed_houses_demo()  # idempotent - no duplicate
        self.assertEqual(
            Vacancy.objects.filter(
                name="Household guard PLACEHOLDER", organization__name=HOUSE_ORG_NAME
            ).count(),
            1,
        )


class HouseChannelTests(TestCase):
    """A house's ORG channel (#3299) reaches its playing household, vassals cascaded."""

    def test_house_channel_reaches_member_and_vassal_accounts(self):
        from evennia_extensions.factories import AccountFactory
        from world.channels.models import Channel
        from world.channels.services import can_access_channel, provision_org_channel
        from world.character_sheets.factories import CharacterSheetFactory
        from world.roster.factories import (
            PlayerDataFactory,
            RosterEntryFactory,
            RosterTenureFactory,
        )
        from world.societies.membership_services import (
            ensure_default_rank_ladder,
            join_organization,
        )

        _family, house = _make_house("Channelwright")
        _vfamily, vassal = _make_house("Bannerkin")
        swear_fealty(vassal=vassal, liege=house)

        def playing_member(org):
            account = AccountFactory()
            # Only a membership on the character's primary face opens an org channel.
            sheet = CharacterSheetFactory()
            persona = sheet.primary_persona
            RosterTenureFactory(
                player_data=PlayerDataFactory(account=account),
                roster_entry=RosterEntryFactory(character_sheet=sheet),
                end_date=None,
            )
            ensure_default_rank_ladder(org)
            join_organization(org, persona)
            return account

        member_account = playing_member(house)
        vassal_account = playing_member(vassal)
        outsider = AccountFactory()

        channel = provision_org_channel(house)
        self.assertEqual(channel.organization, house)
        self.assertTrue(can_access_channel(member_account, channel))
        self.assertTrue(can_access_channel(vassal_account, channel))
        self.assertFalse(can_access_channel(outsider, channel))
        # Idempotent re-run: still the one channel.
        self.assertEqual(provision_org_channel(house).pk, channel.pk)
        self.assertEqual(Channel.objects.filter(organization=house).count(), 1)


class TreeNamesTests(TestCase):
    """``tree_names_for`` (#4209): the batched full-formal name never drifts from
    ``full_display_name``, and the tree form is relative to the page's family."""

    @classmethod
    def setUpTestData(cls):
        from django.utils import timezone

        from world.roster.factories import KinspersonFactory

        cls.female = GenderFactory(key="female")
        noble = FamilyKindFactory(name=NOBLE_KIND_NAME)
        cls.regente, cls.regente_org = _make_house("Regente")
        society = cls.regente_org.society
        cls.realm = society.realm
        cls.vaelmont = FamilyFactory(name="Vaelmont", kind=noble)
        cls.vaelmont_org = OrganizationFactory(
            name="House Vaelmont", family=cls.vaelmont, society=society
        )
        NobiliaryParticle.objects.create(
            realm=cls.realm,
            kind=noble,
            tier_floor=TitleTier.DUCHY,
            particle="du",
            taken_in_particle="dau",
        )
        NobiliaryParticle.objects.create(
            realm=cls.realm, kind=noble, tier_floor="", particle="D'", taken_in_particle="dau"
        )
        now = timezone.now()

        def member(name, family, basis, *, gender=None, born_in=None):
            person = KinspersonFactory(name=name, family=family, gender=gender)
            if born_in is not None:
                FamilyMembership.objects.create(
                    kinsperson=person,
                    family=born_in,
                    basis=MembershipBasis.BORN,
                    is_primary=False,
                    started_at=now,
                )
            FamilyMembership.objects.create(
                kinsperson=person, family=family, basis=basis, started_at=now
            )
            return person

        # The duchess: born, titled, styled by the title row.
        cls.elia = member("Elia Vaelmont", cls.vaelmont, MembershipBasis.BORN, gender=cls.female)
        Title.objects.create(
            name="Duchy of Vaelmont",
            tier=TitleTier.DUCHY,
            realm=cls.realm,
            house=cls.vaelmont_org,
            holder=cls.elia,
            holder_style_female="Duchess",
        )
        # Married in from Regente: the née segment at full formal.
        cls.sharlotte = member(
            "Sharlotte Vaelmont",
            cls.vaelmont,
            MembershipBasis.MARRIED_IN,
            gender=cls.female,
            born_in=cls.regente,
        )
        # A lesser house's born member, attached particle, untitled courtesy style.
        cls.sybel = member("Sybel Regente", cls.regente, MembershipBasis.BORN, gender=cls.female)
        # An unhoused commoner family: no particle, no style.
        cls.driftkin = FamilyFactory(name="Driftkin")
        cls.wren = member("Wren Driftkin", cls.driftkin, MembershipBasis.BORN)
        # Nobody's: the bare node name everywhere.
        cls.nix = KinspersonFactory(name="Nix")
        cls.people = [cls.elia, cls.sharlotte, cls.sybel, cls.wren, cls.nix]

    def test_batched_full_name_agrees_with_the_per_person_composer(self):
        from world.societies.houses.services import tree_names_for

        names = tree_names_for(self.people, within=self.vaelmont)
        for person in self.people:
            self.assertEqual(names[person.pk].full, full_display_name(person), person.name)
        self.assertEqual(names[self.elia.pk].full, "Duchess Elia du Vaelmont")
        self.assertEqual(names[self.sharlotte.pk].full, "Lady Sharlotte ne Regente dau Vaelmont")
        self.assertEqual(names[self.sybel.pk].full, "Lady Sybel D'Regente")
        self.assertEqual(names[self.wren.pk].full, "Wren Driftkin")
        self.assertEqual(names[self.nix.pk].full, "Nix")

    def test_tree_form_is_relative_to_the_page_family(self):
        from world.societies.houses.services import tree_names_for

        on_vaelmont = tree_names_for(self.people, within=self.vaelmont)
        self.assertEqual(on_vaelmont[self.elia.pk].short, "Elia")
        self.assertEqual(on_vaelmont[self.sharlotte.pk].short, "Sharlotte ne Regente")
        # Not of the name: the common degree, so the relative keeps their house.
        self.assertEqual(on_vaelmont[self.sybel.pk].short, "Sybel D'Regente")
        self.assertEqual(on_vaelmont[self.wren.pk].short, "Wren Driftkin")
        self.assertEqual(on_vaelmont[self.nix.pk].short, "Nix")

        on_regente = tree_names_for(self.people, within=self.regente)
        self.assertEqual(on_regente[self.sybel.pk].short, "Sybel")
        # Sharlotte's Regente membership is her birth, not her name: on the
        # Regente page she is a relative who married out.
        self.assertEqual(on_regente[self.sharlotte.pk].short, "Sharlotte dau Vaelmont")

        on_driftkin = tree_names_for(self.people, within=self.driftkin)
        self.assertEqual(on_driftkin[self.wren.pk].short, "Wren")

        ego = tree_names_for(self.people, within=None)
        self.assertEqual(ego[self.elia.pk].short, "Elia du Vaelmont")
        self.assertEqual(ego[self.nix.pk].short, "Nix")

    def test_query_count_does_not_grow_with_the_people(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from world.societies.houses.services import tree_names_for

        tree_names_for(self.people, within=self.vaelmont)  # warm the identity map
        with CaptureQueriesContext(connection) as one:
            tree_names_for([self.elia], within=self.vaelmont)
        with CaptureQueriesContext(connection) as five:
            tree_names_for(self.people, within=self.vaelmont)
        self.assertEqual(len(one.captured_queries), len(five.captured_queries))

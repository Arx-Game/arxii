"""Kinship graph tests (#2062): derivation matrix, visibility, souls, slots."""

from __future__ import annotations

from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.constants import (
    NOBLE_KIND_NAME,
    DefinitionTier,
    MaritalStatus,
    MembershipBasis,
    ParentageKind,
    RelationshipType,
)
from world.roster.factories import (
    FamilyFactory,
    FamilyKindFactory,
    KinSlotPoolFactory,
    KinspersonFactory,
    UnionKindFactory,
)
from world.roster.models import Kinsperson, RosterEntry
from world.roster.services import kinship
from world.roster.services.kinship import OMNISCIENT
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.services import record_persona_discovery


def _person(name: str, **kwargs) -> Kinsperson:
    return kinship.create_person(name=name, **kwargs)


def _pc_with_entry(name: str):
    """A sheet-bound node + its RosterEntry (the viewer identity)."""
    from world.roster.factories import RosterEntryFactory

    character = CharacterFactory(db_key=name)
    sheet = CharacterSheetFactory(character=character)
    entry = RosterEntryFactory(character_sheet=sheet)
    node = kinship.create_person(tier=DefinitionTier.PC, sheet=sheet)
    return node, entry, sheet


class DerivationMatrixTests(TestCase):
    """Blood, marriage, foster, and step relations derive with distinct labels."""

    def setUp(self) -> None:
        self.mother = _person("Mother")
        self.father = _person("Father")
        self.child = _person("Child")
        kinship.record_parentage(child=self.child, parent=self.mother)
        kinship.record_parentage(child=self.child, parent=self.father)

    def test_parent_child_labels(self) -> None:
        assert (
            kinship.derive_relationship(self.child, self.mother, OMNISCIENT)
            == RelationshipType.PARENT
        )
        assert (
            kinship.derive_relationship(self.mother, self.child, OMNISCIENT)
            == RelationshipType.CHILD
        )

    def test_full_and_half_siblings(self) -> None:
        full = _person("Full Sibling")
        kinship.record_parentage(child=full, parent=self.mother)
        kinship.record_parentage(child=full, parent=self.father)
        half = _person("Half Sibling")
        kinship.record_parentage(child=half, parent=self.mother)
        assert kinship.derive_relationship(self.child, full, OMNISCIENT) == RelationshipType.SIBLING
        assert (
            kinship.derive_relationship(self.child, half, OMNISCIENT)
            == RelationshipType.HALF_SIBLING
        )

    def test_polycule_four_parents_all_derive(self) -> None:
        """Tree-of-Souls children carry N parents, any composition."""
        extra_a = _person("Third Parent")
        extra_b = _person("Fourth Parent")
        kinship.record_parentage(child=self.child, parent=extra_a, kind=ParentageKind.TREE_OF_SOULS)
        kinship.record_parentage(child=self.child, parent=extra_b, kind=ParentageKind.TREE_OF_SOULS)
        edges = kinship.parents_of(self.child, OMNISCIENT)
        assert len(edges) == 4
        assert (
            kinship.derive_relationship(self.child, extra_b, OMNISCIENT) == RelationshipType.PARENT
        )

    def test_vampiric_progenitor_coexists_with_biological(self) -> None:
        sire = _person("Progenitor")
        kinship.record_parentage(child=self.child, parent=sire, kind=ParentageKind.VAMPIRIC_EMBRACE)
        kinds = {e.kind for e in kinship.parents_of(self.child, OMNISCIENT)}
        assert ParentageKind.VAMPIRIC_EMBRACE in kinds
        assert ParentageKind.BIOLOGICAL in kinds

    def test_foster_labeled_and_excluded_from_lineage(self) -> None:
        foster = _person("Foster Mother")
        kinship.record_parentage(child=self.child, parent=foster, kind=ParentageKind.FOSTER)
        assert (
            kinship.derive_relationship(self.child, foster, OMNISCIENT)
            == RelationshipType.FOSTER_PARENT
        )
        # Lineage walks exclude foster: no sibling via foster parent.
        foster_kid = _person("Foster Sibling")
        kinship.record_parentage(child=foster_kid, parent=foster, kind=ParentageKind.FOSTER)
        assert (
            kinship.derive_relationship(self.child, foster_kid, OMNISCIENT)
            == RelationshipType.FOSTER_SIBLING
        )

    def test_spouse_step_and_in_law_derive_from_unions(self) -> None:
        marriage = UnionKindFactory()
        stepmother = _person("Stepmother")
        kinship.record_union(kind=marriage, members=[self.father, stepmother])
        assert (
            kinship.derive_relationship(self.father, stepmother, OMNISCIENT)
            == RelationshipType.SPOUSE
        )
        assert (
            kinship.derive_relationship(self.child, stepmother, OMNISCIENT)
            == RelationshipType.STEP_PARENT
        )
        # In-law: spouse's blood kin.
        step_mother_mother = _person("Stepmother's Mother")
        kinship.record_parentage(child=stepmother, parent=step_mother_mother)
        assert (
            kinship.derive_relationship(self.father, step_mother_mother, OMNISCIENT)
            == RelationshipType.IN_LAW
        )

    def test_grandparent_aunt_cousin_walks(self) -> None:
        grandma = _person("Grandmother")
        kinship.record_parentage(child=self.mother, parent=grandma)
        aunt = _person("Aunt")
        kinship.record_parentage(child=aunt, parent=grandma)
        cousin = _person("Cousin")
        kinship.record_parentage(child=cousin, parent=aunt)
        assert (
            kinship.derive_relationship(self.child, grandma, OMNISCIENT)
            == RelationshipType.GRANDPARENT
        )
        assert (
            kinship.derive_relationship(self.child, aunt, OMNISCIENT) == RelationshipType.AUNT_UNCLE
        )
        assert (
            kinship.derive_relationship(self.child, cousin, OMNISCIENT) == RelationshipType.COUSIN
        )

    def test_adding_a_brother_ripples_everywhere(self) -> None:
        """The ripple rule: one added node updates every derived readout."""
        grandchild = _person("Grandchild")
        kinship.record_parentage(child=grandchild, parent=self.child)
        brother = _person("New Brother")
        kinship.record_parentage(child=brother, parent=self.mother)
        kinship.record_parentage(child=brother, parent=self.father)
        assert (
            kinship.derive_relationship(grandchild, brother, OMNISCIENT)
            == RelationshipType.AUNT_UNCLE
        )
        assert (
            kinship.derive_relationship(self.mother, brother, OMNISCIENT) == RelationshipType.CHILD
        )


class KinRecordTests(TestCase):
    """A record read once answers exactly what the walk answers alone (#5130).

    ``load_kin_record`` exists so that labelling every open seat of a house
    against its head is a fixed number of queries; the labels must not move.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        marriage = UnionKindFactory()
        names = [
            "Grandmother",
            "Grandfather",
            "Mother",
            "Father",
            "Aunt",
            "Uncle",
            "Cousin",
            "Ego",
            "Sister",
            "Half",
            "Spouse",
            "SpouseMother",
            "SpouseSister",
            "Niece",
            "Son",
            "Grandson",
            "Stepmother",
            "Stepson",
            "Foster",
            "FosterKid",
            "Secret",
            "Former",
            "Stranger",
        ]
        cls.p = {name: _person(name) for name in names}
        p = cls.p

        def child_of(child: str, *parents: str, **kwargs) -> None:
            for parent in parents:
                kinship.record_parentage(child=p[child], parent=p[parent], **kwargs)

        child_of("Mother", "Grandmother", "Grandfather")
        child_of("Aunt", "Grandmother", "Grandfather")
        child_of("Cousin", "Aunt", "Uncle")
        child_of("Ego", "Mother", "Father")
        child_of("Sister", "Mother", "Father")
        child_of("Half", "Father")
        child_of("Niece", "Sister")
        child_of("Son", "Ego", "Spouse")
        child_of("Grandson", "Son")
        child_of("SpouseSister", "SpouseMother")
        child_of("Spouse", "SpouseMother")
        child_of("Stepson", "Stepmother")
        child_of("Ego", "Foster", kind=ParentageKind.FOSTER)
        child_of("FosterKid", "Foster", kind=ParentageKind.FOSTER)
        # A child Ego has never acknowledged: off the public record.
        child_of("Secret", "Ego", is_public_record=False)
        kinship.record_union(kind=marriage, members=[p["Aunt"], p["Uncle"]])
        kinship.record_union(kind=marriage, members=[p["Ego"], p["Spouse"]])
        kinship.record_union(kind=marriage, members=[p["Father"], p["Stepmother"]])
        ended = kinship.record_union(kind=marriage, members=[p["Sister"], p["Former"]])
        kinship.end_union(ended)

    def test_every_pair_reads_the_same_with_a_record(self) -> None:
        people = list(self.p.values())
        # From people at each depth of the tree, to everyone.
        froms = [self.p[n] for n in ("Ego", "Mother", "Son", "Spouse", "Sister", "Stepson", "Aunt")]
        for viewer in (None, OMNISCIENT):
            record = kinship.load_kin_record(people, viewer)
            for a in froms:
                for b in people:
                    alone = kinship.derive_relationship(a, b, viewer)
                    read = kinship.derive_relationship(a, b, viewer, record=record)
                    assert read == alone, (a.name, b.name, viewer, alone, read)

    def test_a_record_around_one_person_reaches_every_label(self) -> None:
        """Read around Ego alone, the record still answers for cousins and in-laws:
        whoever it does not cover is asked of the database, never guessed."""
        ego = self.p["Ego"]
        record = kinship.load_kin_record([ego], OMNISCIENT)
        expected = {
            "Mother": RelationshipType.PARENT,
            "Son": RelationshipType.CHILD,
            "Secret": RelationshipType.CHILD,
            "Sister": RelationshipType.SIBLING,
            "Half": RelationshipType.HALF_SIBLING,
            "Spouse": RelationshipType.SPOUSE,
            "Stepmother": RelationshipType.STEP_PARENT,
            "Foster": RelationshipType.FOSTER_PARENT,
            "FosterKid": RelationshipType.FOSTER_SIBLING,
            "Grandmother": RelationshipType.GRANDPARENT,
            "Grandson": RelationshipType.GRANDCHILD,
            "Aunt": RelationshipType.AUNT_UNCLE,
            "Niece": RelationshipType.NIECE_NEPHEW,
            "Cousin": RelationshipType.COUSIN,
            "SpouseMother": RelationshipType.IN_LAW,
            "SpouseSister": RelationshipType.IN_LAW,
            "Stranger": None,
            # An ended union makes nobody an in-law.
            "Former": None,
        }
        for name, label in expected.items():
            assert (
                kinship.derive_relationship(ego, self.p[name], OMNISCIENT, record=record) == label
            ), name

    def test_a_hidden_child_is_not_in_a_public_record(self) -> None:
        ego = self.p["Ego"]
        record = kinship.load_kin_record([ego, self.p["Secret"]], None)
        assert kinship.derive_relationship(ego, self.p["Secret"], None, record=record) is None
        # A record read for one viewer is never read for another.
        assert (
            kinship.derive_relationship(ego, self.p["Secret"], OMNISCIENT, record=record)
            == RelationshipType.CHILD
        )

    def test_a_spouses_child_is_a_stepchild(self) -> None:
        """The step relation reads from both sides. Until #5130 the walk asked
        whether the stepchild was their own step-parent, so this never matched."""
        father, stepson = self.p["Father"], self.p["Stepson"]
        assert (
            kinship.derive_relationship(stepson, father, OMNISCIENT) == RelationshipType.STEP_PARENT
        )
        assert (
            kinship.derive_relationship(father, stepson, OMNISCIENT) == RelationshipType.STEP_CHILD
        )

    def test_labelling_many_against_one_costs_no_more_than_labelling_a_few(self) -> None:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        ego = self.p["Ego"]
        few = [self.p[name] for name in ("Son", "Cousin", "Stranger")]
        many = [person for person in self.p.values() if person is not ego]

        def cost(people) -> int:
            with CaptureQueriesContext(connection) as ctx:
                record = kinship.load_kin_record(list(self.p.values()), None)
                for person in people:
                    kinship.derive_relationship(ego, person, None, record=record)
            return len(ctx.captured_queries)

        assert cost(many) == cost(few)


class VisibilityTests(TestCase):
    """Truth vs public record, per-viewer knowledge, staff-only facts."""

    def setUp(self) -> None:
        self.child_node, self.child_entry, self.child_sheet = _pc_with_entry("Heir")
        self.official = _person("Official Father")
        self.real = _person("Real Father")
        kinship.record_parentage(child=self.child_node, parent=self.official, is_true=False)
        self.hidden = kinship.record_parentage(
            child=self.child_node,
            parent=self.real,
            is_public_record=False,
            secret_content="The heir's true father is another PLACEHOLDER.",
        )

    def test_public_false_edge_renders_to_strangers(self) -> None:
        _stranger_node, stranger_entry, _sheet = _pc_with_entry("Stranger")
        edges = kinship.parents_of(self.child_node, stranger_entry)
        assert [e.parent_id for e in edges] == [self.official.pk]

    def test_subject_does_not_know_their_own_hidden_truth(self) -> None:
        """The Misbegotten rule: even the child starts unaware."""
        edges = kinship.parents_of(self.child_node, self.child_entry)
        assert [e.parent_id for e in edges] == [self.official.pk]

    def test_secret_knowledge_reveals_the_truth(self) -> None:
        from world.secrets.services import grant_secret_knowledge

        assert self.hidden.secret is not None
        grant_secret_knowledge(roster_entry=self.child_entry, secret=self.hidden.secret)
        parent_ids = {e.parent_id for e in kinship.parents_of(self.child_node, self.child_entry)}
        assert self.real.pk in parent_ids

    def test_subject_unaware_secret_off_own_shelf(self) -> None:
        from world.secrets.services import secrets_owned_by

        assert self.hidden.secret is not None
        shelf = secrets_owned_by(self.child_sheet)
        assert self.hidden.secret not in list(shelf)

    def test_hidden_fact_with_no_secret_is_staff_only(self) -> None:
        ghost_parent = _person("Ghost")
        nameless = _person("Nameless Child")
        edge = kinship.record_parentage(child=nameless, parent=ghost_parent, is_public_record=False)
        assert edge.secret is None
        assert kinship.parents_of(nameless, self.child_entry) == []
        assert len(kinship.parents_of(nameless, OMNISCIENT)) == 1


class SoulChainTests(TestCase):
    """The Monique/Covet case: chains are transitive, knowledge is per-life."""

    def setUp(self) -> None:
        self.pc_node, self.pc_entry, self.pc_sheet = _pc_with_entry("Seeker")
        self.covet = _person("Covet", is_deceased=True)
        self.monique = _person("Monique", is_deceased=True)
        inc = kinship.record_incarnation(soul=None, kinsperson=self.covet, is_public_record=True)
        self.soul = inc.soul
        # Monique's membership is public (the world knew she was Covet reborn).
        kinship.record_incarnation(soul=self.soul, kinsperson=self.monique, is_public_record=True)
        # The PC's own membership is hidden behind a secret.
        self.own = kinship.record_incarnation(
            soul=self.soul,
            kinsperson=self.pc_node,
            is_public_record=False,
            secret_content="You are the latest life of an old soul PLACEHOLDER.",
        )

    def test_unaware_pc_sees_no_chain(self) -> None:
        assert kinship.incarnation_chain_of(self.pc_node, self.pc_entry) == []

    def test_learning_own_membership_reveals_public_lives_only(self) -> None:
        from world.secrets.services import grant_secret_knowledge

        grant_secret_knowledge(roster_entry=self.pc_entry, secret=self.own.secret)
        chain_ids = {
            inc.kinsperson_id for inc in kinship.incarnation_chain_of(self.pc_node, self.pc_entry)
        }
        # Both prior lives are public record, so knowing your own membership
        # reveals the whole public chain — Covet AND Monique here.
        assert chain_ids == {self.covet.pk, self.monique.pk}

    def test_hidden_intermediate_life_stays_undiscovered(self) -> None:
        from world.secrets.services import grant_secret_knowledge

        # Re-hide Monique's membership behind its own (unlearned) secret.
        monique_inc = self.soul.incarnations.get(kinsperson=self.monique)
        monique_inc.is_public_record = False
        monique_inc.save(update_fields=["is_public_record"])
        grant_secret_knowledge(roster_entry=self.pc_entry, secret=self.own.secret)
        chain_ids = {
            inc.kinsperson_id for inc in kinship.incarnation_chain_of(self.pc_node, self.pc_entry)
        }
        assert chain_ids == {self.covet.pk}
        assert (
            kinship.derive_relationship(self.pc_node, self.covet, self.pc_entry)
            == RelationshipType.PAST_INCARNATION
        )


class SlotAndPoolTests(TestCase):
    def test_mint_from_pool_decrements_and_links_parents(self) -> None:
        family = FamilyFactory(kind=FamilyKindFactory(name=NOBLE_KIND_NAME))
        parent = KinspersonFactory(family=family)
        pool = KinSlotPoolFactory(family=family, count_remaining=2, parents=[parent])

        minted = kinship.mint_from_pool(pool)

        pool.refresh_from_db()
        assert pool.count_remaining == 1
        assert minted.is_appable
        assert [e.parent_id for e in kinship.parents_of(minted, OMNISCIENT)] == [parent.pk]

    def test_exhausted_pool_refuses(self) -> None:
        pool = KinSlotPoolFactory(count_remaining=0)
        with self.assertRaises(kinship.KinshipServiceError):
            kinship.mint_from_pool(pool)

    def test_claim_binds_sheet_and_closes_slot(self) -> None:
        family = FamilyFactory()
        slot = KinspersonFactory(family=family, is_appable=True, name="Open Slot")
        character = CharacterFactory(db_key="Claimant")
        sheet = CharacterSheetFactory(character=character)

        claimed = kinship.claim_appable_node(node=slot, sheet=sheet)

        assert claimed.sheet_id == sheet.pk
        assert claimed.definition_tier == DefinitionTier.PC
        assert not claimed.is_appable

    def test_double_claim_refused(self) -> None:
        slot = KinspersonFactory(is_appable=True)
        sheet_a = CharacterSheetFactory(character=CharacterFactory(db_key="First"))
        sheet_b = CharacterSheetFactory(character=CharacterFactory(db_key="Second"))
        kinship.claim_appable_node(node=slot, sheet=sheet_a)
        with self.assertRaises(kinship.KinshipServiceError):
            kinship.claim_appable_node(node=slot, sheet=sheet_b)


class MembershipTests(TestCase):
    def test_primary_membership_maintains_surname_denorm(self) -> None:
        person = KinspersonFactory()
        old_family = FamilyFactory()
        new_family = FamilyFactory()
        kinship.add_membership(kinsperson=person, family=old_family, basis=MembershipBasis.BORN)
        person.refresh_from_db()
        assert person.family_id == old_family.pk

        kinship.add_membership(
            kinsperson=person, family=new_family, basis=MembershipBasis.MARRIED_IN
        )
        person.refresh_from_db()
        assert person.family_id == new_family.pk
        assert person.family_memberships.filter(is_primary=True).count() == 1

    def test_end_membership_clears_denorm(self) -> None:
        person = KinspersonFactory()
        family = FamilyFactory()
        membership = kinship.add_membership(
            kinsperson=person, family=family, basis=MembershipBasis.BORN
        )
        kinship.end_membership(membership=membership)
        person.refresh_from_db()
        assert person.family_id is None


class DeferredDefinitionTests(TestCase):
    def test_only_the_holder_may_define(self) -> None:
        holder_sheet = CharacterSheetFactory(character=CharacterFactory(db_key="Holder"))
        other_sheet = CharacterSheetFactory(character=CharacterFactory(db_key="Other"))
        node = KinspersonFactory(name="", deferred_definer=holder_sheet)
        with self.assertRaises(kinship.KinshipServiceError):
            kinship.define_deferred(actor_sheet=other_sheet, node=node, name="Intruder's Idea")
        defined = kinship.define_deferred(
            actor_sheet=holder_sheet, node=node, name="My Long-Lost Mother"
        )
        assert defined.name == "My Long-Lost Mother"
        assert defined.deferred_definer is None


class SeedTests(TestCase):
    def test_kinship_demo_seed_idempotent(self) -> None:
        from world.seeds.kinship import DUCAL_HOUSE_NAME, seed_kinship_demo

        seed_kinship_demo()
        first_count = Kinsperson.objects.count()
        seed_kinship_demo()
        assert Kinsperson.objects.count() == first_count
        from world.roster.models import Family

        family = Family.objects.get(name=DUCAL_HOUSE_NAME)
        nodes, pools = kinship.open_slots_for(family)
        assert len(nodes) == 2
        assert len(pools) == 1

    def test_tree_payload_hides_the_truth_from_strangers(self) -> None:
        from world.roster.models import Family
        from world.seeds.kinship import DUCAL_HOUSE_NAME, seed_kinship_demo

        seed_kinship_demo()
        family = Family.objects.get(name=DUCAL_HOUSE_NAME)
        _node, entry, _sheet = _pc_with_entry("Bystander")
        payload = kinship.family_tree_for(family, entry)
        # The hidden-true sire edge is invisible; the public-false edge shows.
        hidden = [e for e in payload.parentage if e["via_secret"]]
        assert hidden == []
        omniscient_payload = kinship.family_tree_for(family, OMNISCIENT)
        assert any(not e["is_true"] for e in omniscient_payload.parentage)


class BelievedDeathTests(TestCase):
    """#3983 spec Testing (3): a believed death is what the world sees, and
    the world never sees past it. ``believed_deceased`` is the public value;
    ``is_deceased`` is the truth, and only staff read it."""

    @classmethod
    def setUpTestData(cls):
        cls.family = FamilyFactory(name="Brasa", kind=FamilyKindFactory(name=NOBLE_KIND_NAME))
        cls.heir = _person("Living Heir")
        # The house puts it about that the heir died; the heir is alive.
        # ``record_public_belief`` is the house-side writer for this
        # (#3983); the field itself is the roster's.
        cls.heir.believed_deceased = True
        cls.heir.save(update_fields=["believed_deceased"])
        kinship.add_membership(kinsperson=cls.heir, family=cls.family, basis=MembershipBasis.BORN)

    def test_the_public_tree_reads_a_believed_death_as_death(self) -> None:
        _node, entry, _sheet = _pc_with_entry("Bystander")
        node = next(
            n for n in kinship.family_tree_for(self.family, entry).nodes if n["id"] == self.heir.pk
        )
        assert node["is_deceased"] is True, "the heir is alive; the world believes otherwise"
        assert "believed_deceased" not in node, "the flag itself would give the hiding away"

    def test_staff_read_the_truth_and_the_belief_side_by_side(self) -> None:
        node = next(
            n
            for n in kinship.family_tree_for(self.family, OMNISCIENT).nodes
            if n["id"] == self.heir.pk
        )
        assert node["is_deceased"] is False
        assert node["believed_deceased"] is True

    def test_a_real_death_reads_as_death_to_everyone(self) -> None:
        dead = _person("Truly Dead", is_deceased=True)
        kinship.add_membership(kinsperson=dead, family=self.family, basis=MembershipBasis.BORN)
        _node, entry, _sheet = _pc_with_entry("Mourner")
        public = next(
            n for n in kinship.family_tree_for(self.family, entry).nodes if n["id"] == dead.pk
        )
        staff = next(
            n for n in kinship.family_tree_for(self.family, OMNISCIENT).nodes if n["id"] == dead.pk
        )
        assert public["is_deceased"] is True
        assert staff["is_deceased"] is True


class RosterEntryFactoryCheck(TestCase):
    def test_pc_with_entry_helper(self) -> None:
        node, entry, sheet = _pc_with_entry("Selfcheck")
        assert node.sheet_id == sheet.pk
        assert isinstance(entry, RosterEntry)


class EndUnionTests(TestCase):
    """``end_union`` is the first writer for ``Union.ended_at`` (#2358)."""

    def test_end_union_sets_ended_at(self) -> None:
        marriage = UnionKindFactory()
        a, b = _person("Spouse A"), _person("Spouse B")
        union = kinship.record_union(kind=marriage, members=[a, b])
        assert union.ended_at is None
        kinship.end_union(union)
        union.refresh_from_db()
        assert union.ended_at is not None

    def test_end_union_idempotent(self) -> None:
        marriage = UnionKindFactory()
        a, b = _person("Spouse C"), _person("Spouse D")
        union = kinship.record_union(kind=marriage, members=[a, b])
        kinship.end_union(union)
        first_ended_at = union.ended_at
        kinship.end_union(union)
        union.refresh_from_db()
        assert union.ended_at == first_ended_at


class KinspersonLifeFieldsTests(TestCase):
    """The two public-record columns #4239 adds: missing, and the obituary."""

    def test_missing_and_obituary_default_empty(self):
        node = KinspersonFactory(name="Kathryn")
        node.refresh_from_db()
        self.assertFalse(node.is_missing)
        self.assertEqual(node.obituary, "")


class MaritalStatusTests(TestCase):
    """Marital status is derived from the unions a viewer can see (#4232)."""

    def setUp(self) -> None:
        self.marriage = UnionKindFactory(name="Marriage")
        self.person, self.entry, self.sheet = _pc_with_entry("Wedded")

    def test_no_node_and_no_union_read_single(self) -> None:
        assert kinship.marital_status_of(None, OMNISCIENT) == MaritalStatus.SINGLE
        assert kinship.marital_status_of(self.person, OMNISCIENT) == MaritalStatus.SINGLE

    def test_an_open_union_with_a_living_partner_reads_married(self) -> None:
        kinship.record_union(kind=self.marriage, members=[self.person, _person("Spouse")])
        assert kinship.marital_status_of(self.person, self.entry) == MaritalStatus.MARRIED

    def test_an_ended_union_reads_divorced(self) -> None:
        union = kinship.record_union(kind=self.marriage, members=[self.person, _person("Ex")])
        kinship.end_union(union)
        assert kinship.marital_status_of(self.person, self.entry) == MaritalStatus.DIVORCED

    def test_an_open_union_whose_partner_is_dead_reads_widowed(self) -> None:
        kinship.record_union(
            kind=self.marriage, members=[self.person, _person("Late", is_deceased=True)]
        )
        assert kinship.marital_status_of(self.person, self.entry) == MaritalStatus.WIDOWED

    def test_married_beats_widowed_beats_divorced(self) -> None:
        ended = kinship.record_union(kind=self.marriage, members=[self.person, _person("Ex")])
        kinship.end_union(ended)
        assert kinship.marital_status_of(self.person, self.entry) == MaritalStatus.DIVORCED
        kinship.record_union(
            kind=self.marriage, members=[self.person, _person("Late", is_deceased=True)]
        )
        assert kinship.marital_status_of(self.person, self.entry) == MaritalStatus.WIDOWED
        kinship.record_union(kind=self.marriage, members=[self.person, _person("Second")])
        assert kinship.marital_status_of(self.person, self.entry) == MaritalStatus.MARRIED

    def test_a_union_that_confers_no_wedlock_is_not_a_marriage(self) -> None:
        paramour = UnionKindFactory(name="Paramour", confers_wedlock=False)
        kinship.record_union(kind=paramour, members=[self.person, _person("Lover")])
        assert kinship.marital_status_of(self.person, self.entry) == MaritalStatus.SINGLE

    def test_a_secret_union_reads_single_to_a_stranger_and_married_to_a_knower(self) -> None:
        from world.secrets.factories import SecretFactory
        from world.secrets.services import grant_secret_knowledge

        secret = SecretFactory(subject_sheet=self.sheet)
        kinship.record_union(
            kind=self.marriage,
            members=[self.person, _person("Hidden Spouse")],
            is_public_record=False,
            secret=secret,
        )
        _node, stranger, _sheet = _pc_with_entry("Stranger")
        assert kinship.marital_status_of(self.person, stranger) == MaritalStatus.SINGLE
        assert kinship.marital_status_of(self.person, None) == MaritalStatus.SINGLE
        grant_secret_knowledge(roster_entry=stranger, secret=secret)
        assert kinship.marital_status_of(self.person, stranger) == MaritalStatus.MARRIED
        assert kinship.marital_status_of(self.person, OMNISCIENT) == MaritalStatus.MARRIED

    def test_a_believed_death_widows_the_viewer_but_not_staff(self) -> None:
        spouse = _person("Reported Dead")
        spouse.believed_deceased = True
        spouse.save(update_fields=["believed_deceased"])
        kinship.record_union(kind=self.marriage, members=[self.person, spouse])
        assert kinship.marital_status_of(self.person, self.entry) == MaritalStatus.WIDOWED
        assert kinship.marital_status_of(self.person, OMNISCIENT) == MaritalStatus.MARRIED


class RecordMarriageTests(TestCase):
    """``record_marriage`` is what a wedding without a betrothal writes (#4232)."""

    def test_marries_under_the_universal_wedlock_kind_first(self) -> None:
        from world.character_creation.factories import RealmFactory

        realm_kind = UnionKindFactory(name="Handfasting", realm=RealmFactory())
        universal = UnionKindFactory(name="Marriage")
        a, b = _person("A"), _person("B")
        union = kinship.record_marriage([a, b])
        assert union.kind == universal
        assert union.kind != realm_kind
        assert set(union.members.all()) == {a, b}

    def test_an_existing_open_marriage_is_returned_not_duplicated(self) -> None:
        UnionKindFactory(name="Marriage")
        a, b = _person("A"), _person("B")
        first = kinship.record_marriage([a, b])
        assert kinship.record_marriage([b, a]) == first
        assert a.unions.count() == 1

    def test_an_ended_marriage_does_not_count(self) -> None:
        UnionKindFactory(name="Marriage")
        a, b = _person("A"), _person("B")
        first = kinship.record_marriage([a, b])
        kinship.end_union(first)
        assert kinship.record_marriage([a, b]) != first

    def test_no_wedlock_kind_refuses(self) -> None:
        UnionKindFactory(name="Paramour", confers_wedlock=False)
        with self.assertRaises(kinship.KinshipServiceError) as caught:
            kinship.wedlock_union_kind()
        assert caught.exception.user_message == "No law of marriage exists to wed under."


class MarriageBindsTests(TestCase):
    """A marriage must end, by death or dissolution, before either party marries again
    (ruling on #4232); ended marriages stay on the record."""

    def setUp(self) -> None:
        UnionKindFactory(name="Marriage")
        self.a, self.b, self.c = _person("A"), _person("B"), _person("C")

    def test_a_person_a_marriage_still_binds_is_refused(self) -> None:
        first = kinship.record_marriage([self.a, self.b])
        with self.assertRaises(kinship.KinshipServiceError) as caught:
            kinship.record_marriage([self.a, self.c])
        expected = "A is already married; that marriage must end first."
        assert caught.exception.user_message == expected
        with self.assertRaises(kinship.KinshipServiceError):
            kinship.record_marriage([self.c, self.b])
        assert kinship.binding_marriage_of(self.a) == first
        assert self.a.unions.count() == 1

    def test_a_dissolved_marriage_frees_both_and_stays_on_the_record(self) -> None:
        first = kinship.record_marriage([self.a, self.b])
        kinship.end_union(first)
        second = kinship.record_marriage([self.a, self.c])
        assert second != first
        assert kinship.binding_marriage_of(self.a) == second
        assert set(self.a.unions.all()) == {first, second}

    def test_a_dead_spouse_frees_the_survivor_without_ending_the_union(self) -> None:
        first = kinship.record_marriage([self.a, self.b])
        self.b.is_deceased = True
        self.b.save(update_fields=["is_deceased"])
        assert kinship.binding_marriage_of(self.a) is None
        kinship.record_marriage([self.a, self.c])
        first.refresh_from_db()
        assert first.ended_at is None

    def test_a_spouse_the_world_believes_dead_still_binds_while_alive(self) -> None:
        """Death is the truth, not the belief: a plot that wants the widow free has
        staff end the marriage on the record."""
        first = kinship.record_marriage([self.a, self.b])
        self.b.believed_deceased = True
        self.b.save(update_fields=["believed_deceased"])
        assert kinship.binding_marriage_of(self.a) == first
        with self.assertRaises(kinship.KinshipServiceError):
            kinship.record_marriage([self.a, self.c])
        kinship.end_union(first)
        kinship.record_marriage([self.a, self.c])

    def test_a_marriage_is_between_exactly_two_people(self) -> None:
        with self.assertRaises(kinship.KinshipServiceError) as caught:
            kinship.record_marriage([self.a, self.b, self.c])
        assert caught.exception.user_message == "A marriage is between two people."
        marriage = kinship.wedlock_union_kind()
        with self.assertRaises(kinship.KinshipServiceError):
            kinship.record_union(kind=marriage, members=[self.a, self.b, self.c])
        # A non-wedlock union may still hold a polycule.
        bond = UnionKindFactory(name="Bond", confers_wedlock=False)
        union = kinship.record_union(kind=bond, members=[self.a, self.b, self.c])
        assert union.members.count() == len([self.a, self.b, self.c])

    def test_a_consort_kind_does_not_bind(self) -> None:
        consort = UnionKindFactory(name="Consort", confers_wedlock=False)
        kinship.record_union(kind=consort, members=[self.a, self.b])
        assert kinship.binding_marriage_of(self.a) is None
        kinship.record_marriage([self.a, self.c])


class UnionEdgeWedlockTests(TestCase):
    """A tree's union edges name every member and say whether the kind confers
    wedlock (#5017), so a page listing who may hold a family's title keeps to
    members and their wedded spouses. A person in two unions used to be tagged
    with the last one by the many-to-many prefetch (one identity-mapped
    instance), and the earlier union lost them."""

    def test_union_edges_carry_members_and_confers_wedlock(self) -> None:
        family = FamilyFactory(name="House Katta")
        member = _person("Kathryn")
        kinship.add_membership(kinsperson=member, family=family, basis=MembershipBasis.BORN)
        spouse = _person("Galleron")
        lover = _person("Rook")
        kinship.record_union(kind=UnionKindFactory(name="Marriage"), members=[member, spouse])
        kinship.record_union(
            kind=UnionKindFactory(name="Dalliance", confers_wedlock=False), members=[member, lover]
        )
        payload = kinship.family_tree_for(family, OMNISCIENT)
        unions = {u["kind"]: u for u in payload.unions}
        assert set(unions) == {"Marriage", "Dalliance"}
        assert sorted(unions["Marriage"]["member_ids"]) == sorted([member.pk, spouse.pk])
        assert sorted(unions["Dalliance"]["member_ids"]) == sorted([member.pk, lover.pk])
        assert unions["Marriage"]["confers_wedlock"] is True
        assert unions["Dalliance"]["confers_wedlock"] is False
        assert {n["id"] for n in payload.nodes} == {member.pk, spouse.pk, lover.pk}
        # the per-person walk sees both partners too
        assert {p.pk for p in kinship.spouses_of(member, OMNISCIENT)} == {spouse.pk, lover.pk}
        assert kinship.binding_marriage_of(member).kind.name == "Marriage"


@tag("regression")
class UnionUnderAFaceTests(TestCase):
    """A spouse who married a mask reads the mask until they find out who wears it."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.wearer, cls.wearer_entry, cls.wearer_sheet = _pc_with_entry("Birch")
        cls.partner, cls.partner_entry, cls.partner_sheet = _pc_with_entry("Cade")
        cls.mask = PersonaFactory(
            character_sheet=cls.wearer_sheet,
            name="Stag Mask",
            is_fake_name=True,
            persona_type=PersonaType.TEMPORARY,
        )
        union = kinship.record_union(kind=UnionKindFactory(), members=[cls.wearer, cls.partner])
        kinship.record_union_faces(
            union, [cls.mask, cls.partner_sheet.primary_persona], new_union=True
        )

    def _names(self, subject_sheet, viewer) -> tuple[set[str], set[int | None], list[dict]]:
        payload = kinship.kin_tree_for_sheet(subject_sheet, viewer)
        names = {node[key] for node in payload.nodes for key in ("name", "full_name")}
        return names, {node["sheet_id"] for node in payload.nodes}, payload.unions

    def test_the_partners_tree_names_the_face(self) -> None:
        """Regression for #5403."""
        names, sheet_ids, unions = self._names(self.partner_sheet, self.partner_entry)
        assert "Stag Mask" in names
        assert "Birch" not in names
        assert self.wearer_sheet.pk not in sheet_ids
        assert len(unions) == 1
        assert self.wearer.pk not in unions[0]["member_ids"]
        assert kinship.spouses_of(self.partner, self.partner_entry) == []
        assert kinship.spouse_faces_of(self.partner, self.partner_entry) == ["Stag Mask"]
        assert kinship.marital_status_of(self.partner, self.partner_entry) == MaritalStatus.MARRIED

    def test_the_wearers_own_pages_show_the_partner_nothing(self) -> None:
        """Regression for #5403."""
        names, _sheet_ids, unions = self._names(self.wearer_sheet, self.partner_entry)
        assert unions == []
        assert "Cade" not in names
        assert kinship.derive_relationship(self.partner, self.wearer, self.partner_entry) is None
        assert kinship.marital_status_of(self.wearer, self.partner_entry) == MaritalStatus.SINGLE

    def test_the_wearer_reads_the_marriage_as_it_is(self) -> None:
        """Regression for #5403."""
        names, _sheet_ids, unions = self._names(self.wearer_sheet, self.wearer_entry)
        assert {"Birch", "Cade"} <= names
        assert sorted(unions[0]["member_ids"]) == sorted([self.wearer.pk, self.partner.pk])

    def test_a_partner_who_found_out_reads_the_person(self) -> None:
        """Regression for #5403."""
        record_persona_discovery(self.mask, self.wearer_sheet.primary_persona, self.partner_sheet)
        names, sheet_ids, _unions = self._names(self.partner_sheet, self.partner_entry)
        assert "Birch" in names
        assert self.wearer_sheet.pk in sheet_ids
        assert (
            kinship.derive_relationship(self.partner, self.wearer, self.partner_entry)
            == RelationshipType.SPOUSE
        )

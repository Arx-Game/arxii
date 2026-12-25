"""Journeys for reading how two characters are related (#2062, #3003, #4232).

One family is built once: Ego, the generations either side of them, the people they and
theirs married, fostered and lost. A signed-in reader asks the page what each is to Ego.
Every label is worked out from who bore whom and who married whom, never stored, so one
more birth or one ended marriage changes what everybody reads.
"""

from __future__ import annotations

from collections import Counter

from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory, CharacterFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.constants import DefinitionTier, ParentageKind, RelationshipType
from world.roster.factories import FamilyFactory, UnionKindFactory
from world.roster.models import Kinsperson, Union
from world.roster.services import kinship

RELATIONSHIP = "/api/roster/kin/relationship/"

#: child: its parents
BLOOD = {
    "Mother": ("Grandmother",),
    "Aunt": ("Grandmother",),
    "Cousin": ("Aunt",),
    "Ego": ("Mother", "Father"),
    "Sister": ("Mother", "Father"),
    "Half": ("Father",),
    "Niece": ("Sister",),
    "Son": ("Ego",),
    "Grandson": ("Son",),
    "Spouse": ("SpouseMother",),
    "Stepson": ("Stepmother",),
}
MARRIED = (("Ego", "Spouse"), ("Father", "Stepmother"), ("Sister", "Brother-in-law"))


class HowTheyAreRelated(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.reader_pk = AccountFactory().pk
        cls.kin_pks: dict[str, int] = {}
        for child, parents in BLOOD.items():
            for parent in parents:
                kinship.record_parentage(child=cls._made(child), parent=cls._made(parent))
        for kind, child, parent in (
            (ParentageKind.BIOLOGICAL, "Rowan", "First Parent"),
            (ParentageKind.BIOLOGICAL, "Rowan", "Second Parent"),
            (ParentageKind.TREE_OF_SOULS, "Rowan", "Third Parent"),
            (ParentageKind.TREE_OF_SOULS, "Rowan", "Fourth Parent"),
            (ParentageKind.VAMPIRIC_EMBRACE, "Rowan", "Progenitor"),
            (ParentageKind.FOSTER, "Ego", "Foster Mother"),
            (ParentageKind.FOSTER, "Foster Sibling", "Foster Mother"),
        ):
            kinship.record_parentage(child=cls._made(child), parent=cls._made(parent), kind=kind)
        marriage = UnionKindFactory(name="Marriage")
        cls.union_pks = {}
        for pair in MARRIED:
            union = kinship.record_union(kind=marriage, members=[cls._made(name) for name in pair])
            cls.union_pks[pair] = union.pk
        cls._made("Stranger")
        flush_cache()

    @classmethod
    def _made(cls, name: str) -> Kinsperson:
        """The character ``name``, written into the family tree on first mention."""
        if name not in cls.kin_pks:
            sheet = CharacterSheetFactory(character=CharacterFactory(db_key=name))
            cls.kin_pks[name] = kinship.create_person(tier=DefinitionTier.PC, sheet=sheet).pk
        return Kinsperson.objects.get(pk=cls.kin_pks[name])

    def _sheet_id(self, name: str) -> int:
        """Somebody already in the family; a name nobody has is a mistake in the test."""
        return Kinsperson.objects.get(pk=self.kin_pks[name]).sheet_id

    def _tree(self, sheet_id: int) -> dict:
        """The kin tree on somebody's page, as a reader with no secrets sees it."""
        reader = AccountFactory._meta.model.objects.get(pk=self.reader_pk)
        response = self.api(reader).get(f"/api/roster/kin/tree/{sheet_id}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _to(self, one: str, other: str) -> str | None:
        """What ``other`` is to ``one``, as a reader with no secrets sees it."""
        reader = AccountFactory._meta.model.objects.get(pk=self.reader_pk)
        response = self.api(reader).get(
            RELATIONSHIP, {"a": self._sheet_id(one), "b": self._sheet_id(other)}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["label"]

    def test_what_each_of_them_is_to_ego(self) -> None:
        expected = {
            "Ego": RelationshipType.SELF,
            "Mother": RelationshipType.PARENT,
            "Father": RelationshipType.PARENT,
            "Son": RelationshipType.CHILD,
            "Sister": RelationshipType.SIBLING,
            "Half": RelationshipType.HALF_SIBLING,
            "Spouse": RelationshipType.SPOUSE,
            "Stepmother": RelationshipType.STEP_PARENT,
            # Fostering is a care, not a bloodline, and always says so.
            "Foster Mother": RelationshipType.FOSTER_PARENT,
            "Foster Sibling": RelationshipType.FOSTER_SIBLING,
            "Grandmother": RelationshipType.GRANDPARENT,
            "Grandson": RelationshipType.GRANDCHILD,
            "Aunt": RelationshipType.AUNT_UNCLE,
            "Niece": RelationshipType.NIECE_NEPHEW,
            "Cousin": RelationshipType.COUSIN,
            "SpouseMother": RelationshipType.IN_LAW,
            "Brother-in-law": RelationshipType.IN_LAW,
            "Stranger": None,
        }
        self.assertEqual({name: self._to("Ego", name) for name in expected}, expected)
        # And from the other side.
        self.assertEqual(self._to("Mother", "Ego"), RelationshipType.CHILD)
        self.assertEqual(self._to("Foster Mother", "Ego"), RelationshipType.FOSTER_CHILD)
        self.assertEqual(self._to("Father", "Stepson"), RelationshipType.STEP_CHILD)

    def test_a_child_of_the_tree_of_souls_has_every_parent_who_made_them(self) -> None:
        """Two bore them and two joined; a vampire's progenitor is a parent beside those."""
        for name in ("First Parent", "Second Parent", "Third Parent", "Fourth Parent"):
            self.assertEqual(self._to("Rowan", name), RelationshipType.PARENT, name)
        self.assertEqual(self._to("Rowan", "Progenitor"), RelationshipType.PARENT)
        # The tree still says which bond is which: five parents, three kinds of them.
        edges = self._tree(self._sheet_id("Rowan"))["parentage"]
        self.assertEqual(
            Counter(edge["kind"] for edge in edges if edge["child_id"] == self.kin_pks["Rowan"]),
            {"biological": 2, "tree_of_souls": 2, "vampiric_embrace": 1},
        )

    def test_a_character_of_a_house_is_shown_the_whole_house(self) -> None:
        """Not only the people the walk from them reaches: a cousin nobody traced is on it."""
        family = FamilyFactory()
        sheet = CharacterSheetFactory(character=CharacterFactory(db_key="Scion"))
        scion = kinship.create_person(tier=DefinitionTier.PC, sheet=sheet, family=family)
        distant = kinship.create_person(name="Distant Cousin", family=family)
        tree = self._tree(sheet.pk)
        self.assertEqual({node["id"] for node in tree["nodes"]}, {scion.pk, distant.pk})

    def test_a_new_brother_is_everybodys_kin_at_once(self) -> None:
        # The class keeps the family; the test reads a copy of it, so he goes in both and out.
        self.addCleanup(type(self).kin_pks.pop, "Brother", None)
        self.kin_pks["Brother"] = self._made("Brother").pk
        for parent in ("Mother", "Father"):
            kinship.record_parentage(child=self._made("Brother"), parent=self._made(parent))
        self.assertEqual(self._to("Ego", "Brother"), RelationshipType.SIBLING)
        self.assertEqual(self._to("Son", "Brother"), RelationshipType.AUNT_UNCLE)
        self.assertEqual(self._to("Mother", "Brother"), RelationshipType.CHILD)
        self.assertEqual(self._to("Cousin", "Brother"), RelationshipType.COUSIN)

    def test_an_ended_marriage_makes_nobody_an_in_law(self) -> None:
        kinship.end_union(Union.objects.get(pk=self.union_pks["Ego", "Spouse"]))
        self.assertIsNone(self._to("Ego", "Spouse"))
        self.assertIsNone(self._to("Ego", "SpouseMother"))
        self.assertEqual(self._to("Ego", "Brother-in-law"), RelationshipType.IN_LAW)

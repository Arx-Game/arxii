"""Fuzz: the shapes the portal, motif facet and number-only lines find things with (#5350).

The rules, from the spec's shape list: a number finds the one row it numbers and no other, and
a row outside the actor's scope is never found or admitted (``RowByNumber``: ``pact ratify``,
``pact divorce``, ``missive read``); an anchor is found only in the actor's own room, by its
kind's name in any case, and a dissolved one never (``AnchorHere``: ``portal dissolve``); a
facet is found by the spelling ``find_facet`` resolves, and by no other (``FacetNamed``:
``motif bindfacet``).
"""

from __future__ import annotations

from django.utils import timezone
from evennia.objects.models import ObjectDB
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.divorce import OWN_UNION
from actions.definitions.motif_facet import FacetNamed
from actions.definitions.portals import AnchorHere
from evennia_extensions.factories import RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import FacetFactory, PortalAnchorFactory, PortalAnchorKindFactory
from world.magic.models import FacetAlias
from world.magic.services.facets import find_facet
from world.roster.factories import KinspersonFactory, UnionFactory

EVERY_WORD = st.text(max_size=12)


class RowByNumberProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        sheet = CharacterSheetFactory()
        cls.actor_pk = sheet.character.pk
        mine = KinspersonFactory(sheet=sheet)
        cls.own = UnionFactory(members=[mine, KinspersonFactory()])
        cls.others = UnionFactory(members=[KinspersonFactory(), KinspersonFactory()])

    @given(number=st.integers(-3, 10**6), hash_mark=st.booleans())
    @settings(max_examples=40, deadline=None)
    def test_a_number_finds_the_row_it_numbers_only_when_the_actor_may_name_it(
        self, number: int, hash_mark: bool
    ) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        typed = f"#{number}" if hash_mark else str(number)
        found = OWN_UNION.named(actor, typed, {})
        self.assertEqual([row.pk for row in found], [self.own.pk] if number == self.own.pk else [])

    @given(typed=EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_text_that_is_no_whole_number_finds_nothing(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        if typed.strip().lstrip("#").isascii() and typed.strip().lstrip("#").isdigit():
            return
        self.assertEqual(OWN_UNION.named(actor, typed, {}), [])

    def test_a_row_outside_the_actors_scope_is_never_admitted_or_looked_up(self) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        self.assertTrue(OWN_UNION.admits(actor, self.own, {}))
        self.assertFalse(OWN_UNION.admits(actor, self.others, {}))
        self.assertIsNone(OWN_UNION.lookup_id(actor, self.others.pk))


class AnchorHereProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.room = RoomProfileFactory()
        cls.elsewhere = RoomProfileFactory()
        cls.actor_pk = CharacterSheetFactory().character.pk
        actor = ObjectDB.objects.get(pk=cls.actor_pk)
        actor.db_location = cls.room.objectdb
        actor.save()
        cls.mirror = PortalAnchorFactory(
            room_profile=cls.room, kind=PortalAnchorKindFactory(name="Silvered Mirror")
        )
        cls.dissolved = PortalAnchorFactory(
            room_profile=cls.room,
            kind=PortalAnchorKindFactory(name="Old Well"),
            dissolved_at=timezone.now(),
        )
        cls.far = PortalAnchorFactory(
            room_profile=cls.elsewhere, kind=PortalAnchorKindFactory(name="Far Door")
        )

    @given(typed=st.sampled_from(["Silvered Mirror", "silvered mirror", "SILVERED MIRROR"]))
    @settings(max_examples=10, deadline=None)
    def test_the_kind_name_finds_the_anchor_in_any_case(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        self.assertEqual(
            [each.pk for each in AnchorHere().named(actor, typed, {})], [self.mirror.pk]
        )

    @given(typed=st.sampled_from(["Old Well", "Far Door"]) | EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_a_dissolved_or_distant_anchor_is_never_found_by_name(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = {each.pk for each in AnchorHere().named(actor, typed, {})}
        self.assertFalse(found & {self.dissolved.pk, self.far.pk})

    @given(raw_id=st.one_of(st.integers(-3, 10**6), EVERY_WORD))
    @settings(max_examples=40, deadline=None)
    def test_a_number_finds_only_an_active_anchor_in_the_room(self, raw_id: object) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = AnchorHere().lookup_id(actor, raw_id)
        self.assertTrue(found is None or found.pk == self.mirror.pk)
        self.assertFalse(AnchorHere().admits(actor, self.far, {}))
        self.assertFalse(AnchorHere().admits(actor, self.dissolved, {}))


class FacetNamedProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.actor_pk = CharacterSheetFactory().character.pk
        cls.wolf = FacetFactory(name="Wolf")
        cls.owl = FacetFactory(name="Owl")
        FacetAlias.objects.create(name="Lupine", facet=cls.wolf)

    @given(typed=st.sampled_from(["Wolf", "wolf", "WOLVES", "Wolfs", "lupine", "Lupine"]))
    @settings(max_examples=20, deadline=None)
    def test_a_name_or_alias_finds_its_facet(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = FacetNamed().named(actor, typed, {})
        expected = find_facet(typed)
        self.assertEqual([each.pk for each in found], [expected.pk] if expected else [])

    @given(typed=EVERY_WORD)
    @settings(max_examples=40, deadline=None)
    def test_no_text_finds_a_facet_the_catalog_does_not_resolve(self, typed: str) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = FacetNamed().named(actor, typed, {})
        expected = find_facet(typed)
        self.assertEqual([each.pk for each in found], [expected.pk] if expected else [])

    @given(raw_id=st.one_of(st.integers(-3, 10**6), EVERY_WORD))
    @settings(max_examples=30, deadline=None)
    def test_an_id_finds_only_a_row_of_the_catalog(self, raw_id: object) -> None:
        actor = ObjectDB.objects.get(pk=self.actor_pk)
        found = FacetNamed().lookup_id(actor, raw_id)
        self.assertTrue(found is None or found.pk in {self.wolf.pk, self.owl.pk})

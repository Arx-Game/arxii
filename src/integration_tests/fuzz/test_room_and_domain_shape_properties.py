"""Fuzz: the shapes for an exit of her room, a domain she runs and a holding of that domain
find only what they admit (#5350).

The rules, from the approved spec's shape list:

- An exit shape names only exits that stand in the actor's own room, by key or alias in any
  case and by a prefix; an exit of another room is no more reachable by its number.
- A domain shape names only domains the actor's active persona may run. Left out of the line,
  the domain is read from ``SoleDomain``, which offers one domain only when she runs exactly
  one.
- A holding shape names only the holdings of the domain bound before it.
"""

from __future__ import annotations

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.definitions.domains import AdministeredDomain, HoldingOfDomain, SoleDomain
from actions.definitions.doors import ExitHere
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.models import Domain, DomainHolding, HoldingKind
from world.societies.houses.services import add_holding, create_domain

OWN_EXIT = "gate"
OTHER_EXIT = "postern"
MY_DOMAINS = ("Westrock Vale", "Westrock Mill")
OTHER_DOMAIN = "Eastmarch"


def _exit(name: str, room: ObjectDB, destination: ObjectDB) -> ObjectDB:
    each = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
    each.location = room
    each.destination = destination
    each.save()
    return each


class RoomAndDomainShapeProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = ObjectDBFactory(db_key="The Hall", db_typeclass_path="typeclasses.rooms.Room")
        yard = ObjectDBFactory(db_key="The Yard", db_typeclass_path="typeclasses.rooms.Room")
        ysmay = CharacterSheetFactory(character=CharacterFactory(db_key="Ysmay", location=room))
        own = _exit(OWN_EXIT, room, yard)
        other = _exit(OTHER_EXIT, yard, room)
        westrock = OrganizationFactory(name="House Westrock")
        OrganizationMembershipFactory(organization=westrock, persona=ysmay.primary_persona, rank=1)
        for name in MY_DOMAINS:
            create_domain(area=AreaFactory(), name=name, owner_org=westrock)
        create_domain(
            area=AreaFactory(), name=OTHER_DOMAIN, owner_org=OrganizationFactory(name="Eastmarch")
        )
        kind = HoldingKind.objects.create(name="Farmland", stream_kind="domain_tax", base_gross=1)
        vale = Domain.objects.get(name=MY_DOMAINS[0])
        mill = Domain.objects.get(name=MY_DOMAINS[1])
        add_holding(domain=vale, kind=kind, name="South Fields")
        add_holding(domain=mill, kind=kind, name="Mill Race")
        cls.ysmay_pk = ysmay.pk
        cls.own_exit_pk = own.pk
        cls.other_exit_pk = other.pk
        cls.other_domain_pk = Domain.objects.get(name=OTHER_DOMAIN).pk
        cls.vale_pk = vale.pk
        cls.mill_pk = mill.pk
        flush_cache()

    def actor(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @given(length=st.integers(1, 7), shout=st.booleans())
    @settings(max_examples=40, deadline=None)
    def test_an_exit_shape_names_only_exits_of_her_room(self, length: int, shout: bool) -> None:
        shape = ExitHere()
        actor = self.actor()
        for name in (OWN_EXIT, OTHER_EXIT):
            typed = name[:length].upper() if shout else name[:length]
            for each in shape.named(actor, typed, {}):
                self.assertEqual(each.pk, self.own_exit_pk)
        self.assertIsNone(shape.lookup_id(actor, self.other_exit_pk))
        self.assertEqual([each.pk for each in shape.offered(actor, {})], [self.own_exit_pk])

    @given(length=st.integers(1, 13), shout=st.booleans())
    @settings(max_examples=40, deadline=None)
    def test_a_domain_shape_names_only_domains_she_runs(self, length: int, shout: bool) -> None:
        shape = AdministeredDomain()
        actor = self.actor()
        for name in (*MY_DOMAINS, OTHER_DOMAIN):
            typed = name[:length].upper() if shout else name[:length]
            for each in shape.named(actor, typed, {}):
                self.assertIn(each.name, MY_DOMAINS)
        self.assertIsNone(shape.lookup_id(actor, self.other_domain_pk))
        self.assertFalse(shape.admits(actor, Domain.objects.get(pk=self.other_domain_pk), {}))
        self.assertEqual(sorted(each.name for each in shape.offered(actor, {})), sorted(MY_DOMAINS))

    @given(gone=st.booleans())
    @settings(max_examples=4, deadline=None)
    def test_the_domain_left_out_is_read_only_when_she_runs_exactly_one(self, gone: bool) -> None:
        actor = self.actor()
        self.assertEqual(SoleDomain().offered(actor, {}), [])
        if gone:
            Domain.objects.filter(pk=self.mill_pk).delete()
            flush_cache()
            self.assertEqual([each.pk for each in SoleDomain().offered(actor, {})], [self.vale_pk])

    @given(length=st.integers(1, 12), shout=st.booleans())
    @settings(max_examples=30, deadline=None)
    def test_a_holding_shape_names_only_holdings_of_the_domain_bound(
        self, length: int, shout: bool
    ) -> None:
        actor = self.actor()
        vale = Domain.objects.get(pk=self.vale_pk)
        shape = HoldingOfDomain()
        for name in ("South Fields", "Mill Race"):
            typed = name[:length].upper() if shout else name[:length]
            for each in shape.named(actor, typed, {"domain": vale}):
                self.assertEqual(each.domain_id, self.vale_pk)
        self.assertEqual(shape.named(actor, "Mill Race", {"domain": vale}), [])
        self.assertEqual(shape.named(actor, "South Fields", {}), [])
        other = DomainHolding.objects.get(name="Mill Race")
        self.assertFalse(shape.admits(actor, other, {"domain": vale}))

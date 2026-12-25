"""Fuzz: what an event's spread and spending are worth, and who it invites, as properties.

From ``world.events.services``: the catering score is the "sum of quality multipliers over the
tagged provisions, capped" at twelve items (#2869), where only something edible put into a
vessel set out for the event counts, once; the grandeur score is a "Sqrt-diminishing-returns
score off total grandeur spend, capped" at 40, one point per 1,000 coppers, so "10x the
coppers gets ~3x the score" (#2357). From ``DiscriminatorMixin``: an invitation's type
"selects which FK is active".
"""

from __future__ import annotations

from itertools import product

from django.core.exceptions import ValidationError
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.currency.services import get_or_create_purse, transfer
from world.events.constants import EventStatus, GrandeurCategory, InvitationTargetType
from world.events.factories import EventFactory
from world.events.models import Event, EventInvitation
from world.events.services import (
    _catering_score,
    _grandeur_score,
    contribute_grandeur,
    designate_catering_container,
    tag_catered_provision,
)
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory, QualityTierFactory
from world.items.models import ItemInstance, ItemTemplate, QualityTier
from world.scenes.factories import PersonaFactory
from world.societies.factories import OrganizationFactory, SocietyFactory

#: What the tier multiplies by; an item of no tier counts as 1.
TIERS = {"none": 1.0, "Fine": 1.25, "Masterwork": 1.6}

#: (tier, edible, put into the vessel that was set out, times it was put in)
dishes = st.lists(
    st.tuples(
        st.sampled_from(sorted(TIERS)),
        st.booleans(),
        st.booleans(),
        st.integers(min_value=1, max_value=3),
    ),
    max_size=5,
)


class EventSpreadProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        sheet = CharacterSheetFactory()
        cls.sheet_id = sheet.pk
        cls.event_id = EventFactory(status=EventStatus.ACTIVE).pk
        cls.tier_ids = {
            name: QualityTierFactory(name=name, stat_multiplier=str(worth)).pk
            for name, worth in TIERS.items()
            if name != "none"
        }
        cls.dish_id = ItemTemplateFactory(name="Dish", is_consumable=True, max_charges=1).pk
        cls.knife_id = ItemTemplateFactory(name="Knife").pk
        vessel = ItemTemplateFactory(name="Vessel", is_container=True)
        cls.vessel_ids = {
            set_out: ItemInstanceFactory(template=vessel).pk for set_out in (True, False)
        }

    def setUp(self) -> None:
        super().setUp()
        self.event = Event.objects.get(pk=self.event_id)

    @settings(max_examples=30)
    @given(dishes=dishes)
    @example(dishes=[("Fine", True, True, 1), ("Masterwork", True, True, 1)])
    @example(dishes=[("none", True, True, 3)])
    @example(dishes=[("none", False, True, 1), ("none", True, False, 1)])
    @example(dishes=[("none", True, True, 1)] * 13)
    @example(dishes=[("Masterwork", True, True, 1)] * 13)
    def test_the_spread_is_worth_the_quality_of_what_was_set_out(self, dishes) -> None:
        character = CharacterSheetFactory._meta.model.objects.get(pk=self.sheet_id).character
        vessels = {key: ItemInstance.objects.get(pk=pk) for key, pk in self.vessel_ids.items()}
        designate_catering_container(self.event, character, vessels[True])
        counted = []
        for tier, edible, set_out, times in dishes:
            template_id = self.dish_id if edible else self.knife_id
            item = ItemInstanceFactory(
                template=ItemTemplate.objects.get(pk=template_id),
                quality_tier=(
                    None if tier == "none" else QualityTier.objects.get(pk=self.tier_ids[tier])
                ),
            )
            for _ in range(times):
                tag_catered_provision(item, vessels[set_out], character)
            if edible and set_out:
                counted.append(TIERS[tier])
        worth = sum(counted[:12])
        self.assertLessEqual(abs(_catering_score(self.event) - worth), 0.5 + 1e-9)

    @settings(max_examples=30)
    @given(payments=st.lists(st.integers(min_value=1, max_value=3_000_000), max_size=4))
    @example(payments=[])
    @example(payments=[9_000])
    @example(payments=[9_000, 81_000])
    @example(payments=[50_000_000])
    def test_grandeur_is_the_root_of_the_spending_up_to_forty(self, payments) -> None:
        sheet = CharacterSheetFactory._meta.model.objects.get(pk=self.sheet_id)
        purse = get_or_create_purse(sheet)
        if payments:
            transfer(amount=sum(payments), reason="fuzz seed", to_purse=purse)
        for amount in payments:
            contribute_grandeur(
                self.event,
                sheet.primary_persona,
                category=GrandeurCategory.VENUE,
                amount=amount,
                from_purse=purse,
            )
        score = _grandeur_score(self.event)
        points = sum(payments) / 1000
        self.assertLessEqual(score, 40)
        # The nearest whole number to the root, said without taking a root.
        if points < 40.5**2:
            self.assertLessEqual(points, (score + 0.5) ** 2)
            if score:
                self.assertGreaterEqual(points, (score - 0.5) ** 2)
        else:
            self.assertEqual(score, 40)


class InvitationTargetProperties(HypothesisTestCase):
    FIELDS = {
        InvitationTargetType.PERSONA: "target_persona",
        InvitationTargetType.ORGANIZATION: "target_organization",
        InvitationTargetType.SOCIETY: "target_society",
    }

    @classmethod
    def setUpTestData(cls) -> None:
        cls.event_id = EventFactory().pk
        cls.target_ids = {
            "target_persona_id": PersonaFactory().pk,
            "target_organization_id": OrganizationFactory().pk,
            "target_society_id": SocietyFactory().pk,
        }

    def test_an_invitation_names_only_what_its_type_says(self) -> None:
        """Every type with every set of targets named, twenty-four in all."""
        names = ("persona", "organization", "society")
        for target_type, used in product(InvitationTargetType, product((True, False), repeat=3)):
            named = {name for name, is_used in zip(names, used, strict=True) if is_used}
            invitation = EventInvitation(
                event_id=self.event_id,
                target_type=target_type,
                **{f"target_{name}_id": self.target_ids[f"target_{name}_id"] for name in named},
            )
            with self.subTest(target_type=target_type, named=named):
                if {f"target_{name}" for name in named} == {self.FIELDS[target_type]}:
                    invitation.clean()
                    continue
                with self.assertRaises(ValidationError):
                    invitation.clean()

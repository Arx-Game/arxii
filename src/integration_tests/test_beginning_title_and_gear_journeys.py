"""Journeys: the title and the starting gear a Beginning gives.

The expected values are the owner's: a Khati from Luxen is "Sinner" and carries a Sinner's
Mask, a character from Arx has no title, and nobility from elsewhere is Lady or Princess.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import Gender
from world.items.factories import ItemTemplateFactory
from world.items.models import ItemInstance
from world.roster.constants import MembershipBasis
from world.roster.factories import FamilyFactory
from world.roster.services.kinship import add_membership
from world.societies.factories import OrganizationFactory, SocietyFactory
from world.societies.houses.constants import TitleTier
from world.societies.houses.models import NobiliaryParticle, Title


class TheBeginningNamesAndEquips(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.room = self.make_room("The Salvation Steps")
        self.player = self.make_player("Watcher", room=self.room)
        self.account = self.account_of(self.player)
        self._setup_finalization_base(self, prefix="Sinner", height_min=700, height_max=800)
        self.gender = Gender.objects.get_or_create(
            key="female", defaults={"display_name": "Female"}
        )[0]
        self.mask = ItemTemplateFactory(name="Sinner's Mask")
        self.retired = ItemTemplateFactory(name="A Withdrawn Veil", is_active=False)

    def _begin(self, **fields: str) -> None:
        for name, value in fields.items():
            setattr(self.beginnings, name, value)
        self.beginnings.save()

    def _finalize(self):
        draft = self._create_base_draft(first_name="Vess")
        draft.selected_gender = self.gender
        draft.save()
        return finalize_character(draft, add_to_roster=True)

    def _fullname(self, character) -> str:
        """The heading of the character's sheet, as another player reads it."""
        response = self.api(self.account).get(f"/api/character-sheets/{character.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["identity"]["fullname"]

    def test_a_sinner_starts_with_the_title_and_the_mask(self) -> None:
        self._begin(title="Sinner")
        self.beginnings.starting_items.add(self.mask, self.retired)
        draft = self._create_base_draft(first_name="Vess")
        waiting = self.api(self.account).get(f"/api/character-creation/drafts/{draft.pk}/review/")
        self.assertEqual(waiting.status_code, 200, waiting.content)
        self.assertTrue(waiting.json()["identity"]["fullname"].startswith("Sinner Vess"))
        self.assertEqual(
            [item["display_name"] for item in waiting.json()["carried"]], ["Sinner's Mask"]
        )

        character = finalize_character(draft, add_to_roster=True)

        self.assertTrue(self._fullname(character).startswith("Sinner Vess"))
        # The name itself stays bare, so nobody has to type the title.
        self.assertTrue(character.key.startswith("Vess"))
        held = ItemInstance.objects.filter(holder_character_sheet=character.sheet_data)
        self.assertEqual([item.template for item in held], [self.mask])
        self.assertEqual(held[0].game_object.location, character)

    def test_a_title_set_later_reaches_a_character_already_made_and_gear_does_not(self) -> None:
        character = self._finalize()
        self.assertTrue(self._fullname(character).startswith("Vess"))

        self._begin(title="Sinner", title_female="Penitent")
        self.beginnings.starting_items.add(self.mask)

        self.assertTrue(self._fullname(character).startswith("Penitent Vess"))
        self.assertFalse(
            ItemInstance.objects.filter(holder_character_sheet=character.sheet_data).exists()
        )

    def test_nobility_abroad_is_lady_and_nobility_of_arx_is_not(self) -> None:
        character = self._finalize()
        family = FamilyFactory(name="Vaelmont")
        house = OrganizationFactory(
            name="House Vaelmont", family=family, society=SocietyFactory(realm=self.realm)
        )
        person = character.sheet_data.kinsperson
        add_membership(
            kinsperson=person, family=family, basis=MembershipBasis.BORN, is_primary=True
        )
        character.sheet_data.family = family
        character.sheet_data.save()

        # A realm with no nobiliary particle has no nobility: Arx.
        self.assertTrue(self._fullname(character).startswith("Vess"))

        NobiliaryParticle.objects.create(realm=self.realm, kind=family.kind, particle="dau")
        self.assertTrue(self._fullname(character).startswith("Lady Vess"))

        self._begin(title_male="Prince", title_female="Princess")
        self.assertTrue(self._fullname(character).startswith("Princess Vess"))

        Title.objects.create(
            name="Duchy of Vaelmont",
            tier=TitleTier.DUCHY,
            realm=self.realm,
            house=house,
            holder=person,
        )
        self.assertTrue(self._fullname(character).startswith("Duchess Vess"))

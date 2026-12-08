"""A mask or a kit disguise changes nothing on a character's roster page (#5403).

Alice lets everyone read the magic section of her sheet and has a life on record. Bob reads
her page. While she wears a mask, a named other face or a kit disguise, the page he reads is
the same one: it is her primary persona's page, not what stands in the room. Knowing who is
under the mask changes nothing on it, and her own visibility settings apply as usual.

Expected values come from the owner's ruling: "The roster page never changes when they put
on a mask."
"""

from __future__ import annotations

from typing import Any

from django.test import tag

from integration_tests.harness import JourneyCase
from world.character_sheets.factories import ProfileFactory
from world.character_sheets.models import PlateInk
from world.character_sheets.types import SheetVisibility
from world.classes.factories import PathFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.forms.factories import CharacterFormFactory, CharacterFormStateFactory
from world.forms.models import ConcealmentLevel, DisguiseKind, FormType
from world.forms.services import apply_disguise
from world.magic.factories import CharacterAuraFactory
from world.progression.factories import CharacterPathHistoryFactory
from world.scenes.models import Persona
from world.scenes.services import record_persona_discovery
from world.scenes.tests.friend_helpers import befriend


@tag("regression")
class ARosterPageIsThePrimaryPersonasPage(JourneyCase):
    """Regression for #5403. The page was cut down or relabelled while a mask was worn."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.alice = self.make_player("Alice", room=self.lantern)
        self.bob = self.make_player("Bob", room=self.lantern)
        self.sheet = self.alice.sheet_data
        CharacterAuraFactory(character=self.sheet)
        CharacterDistinctionFactory(
            character=self.sheet, distinction=DistinctionFactory(name="<real distinction>")
        )
        CharacterPathHistoryFactory(character=self.sheet, path=PathFactory(name="<real path>"))
        self.sheet.magic_visibility = SheetVisibility.PUBLIC
        self.sheet.plate_ink = PlateInk.NIGHT
        self.sheet.save(update_fields=["magic_visibility", "plate_ink"])

    def bobs_page(self) -> dict[str, Any]:
        response = self.api(self.account_of(self.bob)).get(
            f"/api/character-sheets/{self.sheet.pk}/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_a_mask_with_a_cover_story_changes_nothing(self) -> None:
        before = self.bobs_page()
        self.assertIn("<real distinction>", str(before))
        self.assertIsNotNone(before["magic"]["aura"])

        self.telnet(self.alice, "persona mask Owl Mask")
        mask = Persona.objects.get(character_sheet=self.sheet, name="Owl Mask")
        mask.profile = ProfileFactory(background="<cover story>")
        mask.save(update_fields=["profile"])

        self.assertEqual(self.bobs_page(), before)

        record_persona_discovery(mask, self.sheet.primary_persona, self.bob.sheet_data)
        self.assertEqual(self.bobs_page(), before)

    def test_a_named_other_face_keeps_the_friends_tier_open_to_a_friend(self) -> None:
        self.sheet.magic_visibility = SheetVisibility.FRIENDS
        self.sheet.save(update_fields=["magic_visibility"])
        befriend(self.account_of(self.alice).player_data, self.account_of(self.bob).player_data)
        before = self.bobs_page()
        self.assertIsNotNone(before["magic"]["aura"])

        self.telnet(self.alice, "persona create Gray Fox")
        self.telnet(self.alice, "persona Gray Fox")

        self.assertEqual(self.bobs_page(), before)

    def test_a_private_section_stays_private_under_a_mask(self) -> None:
        self.sheet.magic_visibility = SheetVisibility.SELF
        self.sheet.save(update_fields=["magic_visibility"])
        self.assertIsNone(self.bobs_page()["magic"])

        self.telnet(self.alice, "persona mask Owl Mask")

        self.assertIsNone(self.bobs_page()["magic"])

    def test_a_kit_disguise_over_her_own_face_changes_nothing(self) -> None:
        # A character made in creation has a form state; this test character is given one.
        true_form = CharacterFormFactory(character=self.sheet, form_type=FormType.TRUE)
        CharacterFormStateFactory(character=self.sheet, active_form=true_form)
        kit = CharacterFormFactory(character=self.sheet, form_type=FormType.DISGUISE)
        before = self.bobs_page()

        apply_disguise(
            self.alice, kit, kind=DisguiseKind.MUNDANE, concealment_level=ConcealmentLevel.FULL
        )

        self.assertEqual(self.bobs_page(), before)

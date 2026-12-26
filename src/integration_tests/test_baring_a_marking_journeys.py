"""Journeys: a marking under clothes, and changing shape from the web's form switcher (#5697).

Ysmay has a serpent tattooed on her chest and wears a shirt over it. The rules are those of
``docs/systems/forms.md`` and the docstrings of the show and conceal actions (#2985):

- "A marking shows iff every worn layer at its region is see-through: exposing cut, sheer
  material, or worn open via the show verb." Her own look reads it covered or not.
- ``reveal`` bares it by the marking's name or by the body part, the room sees her do it, and
  "dressing at the region re-closes it". ``cover`` closes it by hand, and is "honest when
  fabric cannot help".
- ``POST /api/forms/alternate-selves/shift/``: "a foreign/unknown id returns 400 with a
  uniform safe message (no repertoire leak)", and the list says which self is worn.
"""

from __future__ import annotations

from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.capability_content import AT_WILL_SHIFTING
from world.conditions.factories import CapabilityTypeFactory
from world.forms.constants import MarkingKind
from world.forms.factories import (
    AlternateSelfFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
)
from world.forms.models import ActiveAlternateSelf, FormType
from world.forms.services.markings import grant_marking
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory, TemplateSlotFactory
from world.items.models import ItemInstance, Silhouette, WearFamily
from world.mechanics.factories import ModifierCategoryFactory, ModifierSourceFactory
from world.mechanics.models import CharacterModifier, ModifierTarget
from world.roster.models import RosterTenure
from world.roster.services.selection import set_selected_entry
from world.traits.factories import ensure_level_ladder

SERPENT = "a coiled serpent"
ON_SHOW = f"{SERPENT} (torso)"
SELVES_URL = "/api/forms/alternate-selves/"


class AMarkingUnderHerClothes(JourneyCase):
    """Hobb looks at Ysmay as she covers and bares the serpent."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Lantern")
        ysmay, hobb = (cls.make_player(name, room=room) for name in ("Ysmay", "Hobb"))
        cls.ysmay_pk, cls.hobb_pk = ysmay.pk, hobb.pk
        grant_marking(
            ysmay.sheet_data,
            body_region=BodyRegion.TORSO,
            kind=MarkingKind.TATTOO,
            name=SERPENT,
        )
        cls.shirt_pk = cls.garment(ysmay, "Linen Shirt").pk
        flush_cache()

    @staticmethod
    def garment(
        wearer,
        name: str,
        *,
        region: str = BodyRegion.TORSO,
        layer: str = EquipmentLayer.BASE,
        **fields,
    ) -> ItemInstance:
        """A garment ``wearer`` holds, made for one place on the body."""
        template = ItemTemplateFactory(name=name, **fields)
        TemplateSlotFactory(template=template, body_region=region, equipment_layer=layer)
        piece = ItemInstanceFactory(
            template=template,
            game_object=ObjectDBFactory(db_key=name, location=wearer),
            holder_character_sheet=wearer.sheet_data,
        )
        wearer.carried_items.invalidate()
        return piece

    def setUp(self) -> None:
        super().setUp()
        sheets = {sheet.pk: sheet.character for sheet in self._sheets()}
        self.ysmay, self.hobb = sheets[self.ysmay_pk], sheets[self.hobb_pk]
        self.watch(self.hobb)

    def _sheets(self):
        from world.character_sheets.models import CharacterSheet

        return CharacterSheet.objects.filter(pk__in=[self.ysmay_pk, self.hobb_pk])

    def hobb_sees(self) -> str:
        return strip_ansi(self.telnet(self.hobb, "look Ysmay"))

    def test_a_shirt_hides_it_and_she_bares_it_and_covers_it_again(self) -> None:
        self.assertIn(ON_SHOW, self.hobb_sees())
        self.assertNotIn("Markings", self.telnet(self.ysmay, "look Hobb"))
        self.assertIn(
            "That is already plainly visible.", self.telnet(self.ysmay, f"reveal {SERPENT}")
        )
        self.assertIn(
            f"Nothing you wear covers {SERPENT}", self.telnet(self.ysmay, f"cover {SERPENT}")
        )

        self.telnet(self.ysmay, "wear Linen Shirt")
        self.assertNotIn(SERPENT, self.hobb_sees())
        self.assertIn(ON_SHOW, strip_ansi(self.telnet(self.ysmay, "look me")))

        # By the marking's name, and the room sees her do it.
        self.assertIn(
            f"You bare {SERPENT} for all to see.", self.telnet(self.ysmay, f"reveal {SERPENT}")
        )
        self.assertTold(self.hobb, f"clothing, baring {SERPENT}.")
        self.assertIn(ON_SHOW, self.hobb_sees())
        self.assertIn(f"You cover {SERPENT} back up.", self.telnet(self.ysmay, f"cover {SERPENT}"))
        self.assertNotIn(SERPENT, self.hobb_sees())
        self.assertIn("That is already covered.", self.telnet(self.ysmay, f"cover {SERPENT}"))

        # By the body part; then a cloak put on over it closes the shirt again, so the shirt
        # hides the skin once the cloak is off.
        self.assertIn(
            "You bare your torso for all to see.", self.telnet(self.ysmay, "reveal torso")
        )
        self.assertIn(ON_SHOW, self.hobb_sees())
        self.garment(self.ysmay, "Wool Cloak", layer=EquipmentLayer.OUTER)
        self.telnet(self.ysmay, "wear Wool Cloak")
        self.assertNotIn(SERPENT, self.hobb_sees())
        self.assertIn("Wool Cloak", self.telnet(self.ysmay, "remove Wool Cloak"))
        self.assertNotIn(SERPENT, self.hobb_sees())

    def test_what_does_not_blanket_the_skin_there_leaves_it_on_show(self) -> None:
        self.garment(self.ysmay, "Wool Hose", region=BodyRegion.LEFT_LEG)
        self.telnet(self.ysmay, "wear Wool Hose")
        self.assertIn(ON_SHOW, self.hobb_sees())
        self.garment(self.ysmay, "Gauze Shift", is_revealing=True)
        self.telnet(self.ysmay, "wear Gauze Shift")
        self.assertIn(ON_SHOW, self.hobb_sees())
        self.telnet(self.ysmay, "remove Gauze Shift")

        # The cut of a piece bares the skin, whatever its template is made of.
        shirt = ItemInstance.objects.get(pk=self.shirt_pk)
        shirt.silhouette = Silhouette.objects.create(
            name="plunging bodice", wear_family=WearFamily.TORSO_GARMENT, exposes_beneath=True
        )
        shirt.save(update_fields=["silhouette"])
        self.telnet(self.ysmay, "wear Linen Shirt")
        self.assertIn(ON_SHOW, self.hobb_sees())

    def test_somebody_elses_marking_is_not_hers_to_show(self) -> None:
        theirs = grant_marking(
            self.hobb.sheet_data,
            body_region=BodyRegion.TORSO,
            kind=MarkingKind.TATTOO,
            name="a drowned bell",
        )
        self.garment(self.hobb, "Canvas Vest")
        self.telnet(self.hobb, "wear Canvas Vest")
        self.assertIn(
            "'a drowned bell' not found.", self.telnet(self.ysmay, "reveal a drowned bell")
        )
        by_id = self.web(self.ysmay, "reveal", marking_id=theirs.pk).detail
        self.assertEqual((by_id.success, by_id.message), (False, f"'{theirs.pk}' not found."))
        self.assertNotIn("drowned bell", strip_ansi(self.telnet(self.ysmay, "look Hobb")))


class ChangingShapeFromTheFormSwitcher(JourneyCase):
    """Ysmay's browser lists her alternate selves, puts one on and takes it off."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Glade"))
        self.sheet = self.ysmay.sheet_data
        CharacterFormStateFactory(
            character=self.sheet,
            active_form=CharacterFormFactory(character=self.sheet, form_type=FormType.TRUE),
        )
        self.beast = AlternateSelfFactory(character=self.sheet, display_name="the Beast")
        self.owl = AlternateSelfFactory(character=self.sheet, display_name="the Owl")
        capability = CapabilityTypeFactory(name=AT_WILL_SHIFTING, innate_level_tenths=0)
        target = ModifierTarget.objects.create(
            name=f"capability_{capability.pk}",
            category=ModifierCategoryFactory(name="capability"),
            target_capability=capability,
        )
        CharacterModifier.objects.create(
            character=self.sheet, target=target, source=ModifierSourceFactory(), value=1
        )
        self.browser = self.api(self.account_of(self.ysmay))

    def _listed(self) -> dict[str, bool]:
        response = self.browser.get(SELVES_URL, {"character_sheet": self.sheet.pk})
        self.assertEqual(response.status_code, 200, response.content)
        return {row["display_name"]: row["is_active"] for row in response.json()["results"]}

    def _shift(self, pk: int):
        return self.browser.post(f"{SELVES_URL}shift/", {"alternate_self_id": pk}, format="json")

    def _worn(self) -> int | None:
        row = ActiveAlternateSelf.objects.filter(character=self.sheet).first()
        return row.alternate_self_id if row is not None else None

    def test_she_puts_one_on_and_takes_it_off(self) -> None:
        self.assertEqual(self._listed(), {"the Beast": False, "the Owl": False})

        shifted = self._shift(self.beast.pk)
        self.assertEqual(shifted.status_code, 200, shifted.content)
        row = ActiveAlternateSelf.objects.get(character=self.sheet)
        self.assertEqual(shifted.json(), {"active_alternate_self_id": row.pk})
        self.assertEqual(self._worn(), self.beast.pk)
        self.assertEqual(self._listed(), {"the Beast": True, "the Owl": False})

        reverted = self.browser.post(f"{SELVES_URL}revert/", format="json")
        self.assertEqual(reverted.status_code, 200, reverted.content)
        self.assertEqual(reverted.json(), {"active_alternate_self_id": None})
        self.assertIsNone(self._worn())
        self.assertEqual(self._listed(), {"the Beast": False, "the Owl": False})

    def test_a_strangers_self_is_answered_as_one_that_does_not_exist(self) -> None:
        theirs = AlternateSelfFactory(character=CharacterSheetFactory(), display_name="the Hare")
        for pk in (theirs.pk, 999999):
            refused = self._shift(pk)
            self.assertEqual(refused.status_code, 400, refused.content)
            self.assertEqual(refused.json(), [f"'{pk}' not found."])
        self.assertIsNone(self._worn())
        self.assertNotIn("the Hare", self._listed())

    def test_with_no_character_chosen_there_is_no_shape_to_change(self) -> None:
        tenure = RosterTenure.objects.get(roster_entry__character_sheet=self.sheet)
        set_selected_entry(tenure.player_data, None)
        for response, words in (
            (self._shift(self.beast.pk), "You must be playing a character to shift forms."),
            (
                self.browser.post(f"{SELVES_URL}revert/", format="json"),
                "You must be playing a character to revert forms.",
            ),
        ):
            self.assertEqual(response.status_code, 400, response.content)
            self.assertEqual(response.json(), [words])
        self.assertIsNone(self._worn())

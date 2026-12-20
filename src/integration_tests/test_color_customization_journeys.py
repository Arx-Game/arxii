"""Journeys: a player customizes hair, eye and skin colors in character creation (#5611).

The owner's rules behind it, from the issue's Decisions and Walkthrough:

- A color keeps a simple swatch, and a Customize panel adds a shade, a second color and
  where it sits. The words are the ones in the issue's table: "Auburn, deep", "Auburn,
  deep, with light blonde streaks", "Green (left), grey (right)", "Teal (sea-glass)".
- "A color's name must match the color": a color off the wheel is named by where it
  falls, never by the swatch the player started on.
- A description belongs to the color it was written for: it stays for a small change
  inside the same color band and clears when the color moves to another band.
- The colors a character may have are the species' list plus the parents' (#5605). A
  wheel color the character is not allowed is refused, and so is a second color on a
  character who may not mix colors.
- The colors chosen in creation are the natural coloring. A dye in play lays over them,
  and washing it out brings the whole natural coloring back.

Every expected word comes from that table and those rules. The test colors were worked
out by hand against the listed colors below (the distances are in the comments), not
read back from the code.
"""

from __future__ import annotations

from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from world.character_creation.factories import CharacterDraftFactory
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import (
    DEFAULT_STATS,
    FinalizationTestMixin,
)
from world.forms.factories import FormTraitFactory, FormTraitOptionFactory
from world.forms.models import CharacterFormValue, FormTrait, SpeciesFormTrait, TraitType
from world.forms.services import change_appearance, reset_trait_to_natural
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import ItemTemplateAppearanceEffect
from world.roster.factories import (
    KinspersonFactory,
    KinspersonTraitValueFactory,
    ParentageEdgeFactory,
    RosterTenureFactory,
)
from world.roster.models import RosterEntry
from world.species.factories import SpeciesFactory

COLORINGS_URL = "/api/character-creation/draft-colorings/"

# The listed colors. Auburn and Blonde are the character's own; Green is another
# species' hair color.
AUBURN = "#7a3220"
BLONDE = "#d9b96a"
HAIR_GREEN = "#3f7d4a"
# 23.4 from Auburn (inside the 26 that counts as close) and lighter than it by 0.09.
NEAR_AUBURN_AND_LIGHTER = "#8f4a38"
# 2.7 from the other species' Green.
NEAR_GREEN = "#42804c"
# Further than 26 from every listed hair color; hue 170 and 174, in the Teal band.
TEAL = "#3f9c8c"
ANOTHER_TEAL = "#35938a"
# Further than 26 from every listed hair color; hue 351, in the Red band.
RED = "#c8203a"


def _color_traits(species) -> dict[str, object]:
    """Hair and eye color as staff author them: listed colors, the mixed option and the
    option for a color no list carries. The species lists Auburn, Blonde and Multihued
    hair, and Green, Grey and Mismatched eyes."""
    hair = FormTraitFactory(
        name="hair_color", display_name="Hair Color", trait_type=TraitType.COLOR, sort_order=1
    )
    eyes = FormTraitFactory(
        name="eye_color", display_name="Eye Color", trait_type=TraitType.COLOR, sort_order=2
    )

    def option(trait: FormTrait, name: str, color: str = ""):
        return FormTraitOptionFactory(
            trait=trait, name=name.lower(), display_name=name, color_hex=color
        )

    made = {
        "hair": hair,
        "eyes": eyes,
        "auburn": option(hair, "Auburn", AUBURN),
        "blonde": option(hair, "Blonde", BLONDE),
        "hair_green": option(hair, "Green", HAIR_GREEN),
        "multihued": option(hair, "Multihued"),
        "uncanny": option(hair, "Uncanny"),
        "green": option(eyes, "Green", "#4a8a4f"),
        "grey": option(eyes, "Grey", "#8a949c"),
        "mismatched": option(eyes, "Mismatched"),
    }
    hair.composite_option = made["multihued"]
    hair.unnatural_option = made["uncanny"]
    hair.is_cosmetic = True
    hair.save()
    eyes.composite_option = made["mismatched"]
    eyes.save()
    SpeciesFormTrait.objects.create(
        species=species, trait=hair, is_available_in_cg=True
    ).allowed_options.set([made["auburn"], made["blonde"], made["multihued"]])
    SpeciesFormTrait.objects.create(
        species=species, trait=eyes, is_available_in_cg=True
    ).allowed_options.set([made["green"], made["grey"], made["mismatched"]])
    return made


class CustomizedColorsReachTheSheet(FinalizationTestMixin, JourneyCase):
    """A player sets a shade, streaks and an eye each, and the finished sheet says so."""

    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory()
        self._setup_finalization_base(self, prefix="Coloring", height_min=1100, height_max=1200)
        self.rows = _color_traits(self.species)
        self.client = self.api(self.account)

    def _set(self, **body) -> dict:
        response = self.client.post(COLORINGS_URL, body, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def _sheet_traits(self, sheet) -> dict[str, dict]:
        response = self.client.get(f"/api/character-sheets/{sheet.pk}/")
        self.assertEqual(response.status_code, 200)
        return {entry["trait"]: entry for entry in response.data["appearance"]["form_traits"]}

    def _colored_draft(self):
        """A draft with a deep auburn head streaked light blonde, and an eye of each color."""
        rows = self.rows
        draft = self._create_base_draft(
            first_name="Isolde",
            stats=DEFAULT_STATS,
            form_traits={"hair_color": rows["auburn"].id, "eye_color": rows["green"].id},
        )

        # The deep shade keeps the color's name.
        shaded = self._set(
            trait=rows["hair"].id, base={"option": rows["auburn"].id, "shade": "deep"}
        )
        self.assertEqual(shaded["words"], "Auburn, deep")

        # Streaks of a second color read with their place.
        streaked = self._set(
            trait=rows["hair"].id,
            base={"option": rows["auburn"].id, "shade": "deep"},
            pattern="streaks",
            second={"option": rows["blonde"].id, "shade": "light"},
        )
        self.assertEqual(streaked["words"], "Auburn, deep, with light blonde streaks")

        # An eye each reads left and right.
        eyes = self._set(
            trait=rows["eyes"].id,
            base={"option": rows["green"].id},
            pattern="each_eye",
            second={"option": rows["grey"].id},
        )
        self.assertEqual(eyes["words"], "Green (left), grey (right)")
        return draft

    def _finished(self, draft):
        """The draft finalized, played by the journey's account."""
        draft.refresh_from_db()
        sheet = finalize_character(draft, add_to_roster=True).sheet_data
        entry = RosterEntry.objects.get(character_sheet=sheet)
        RosterTenureFactory(
            player_data=PlayerData.objects.get_or_create(account=self.account)[0],
            roster_entry=entry,
        )
        # A factory row is not a tenure service: the entry's memoised tenures are the
        # ones finalize read, so they are dropped by hand.
        entry.invalidate_tenure_cache()
        character = sheet.character
        character.db_account = self.account
        character.location = self.make_room("Coloring Room")
        character.save()
        return sheet, character

    def test_a_shade_streaks_and_an_eye_each_read_on_the_page_and_the_sheet(self) -> None:
        rows = self.rows
        draft = self._colored_draft()

        # The draft carries both rows, and the picks are still the base colors.
        saved = self.client.get(f"/api/character-creation/drafts/{draft.id}/").data
        self.assertEqual(
            sorted(row["words"] for row in saved["colorings"]),
            ["Auburn, deep, with light blonde streaks", "Green (left), grey (right)"],
        )
        self.assertEqual(
            saved["draft_data"]["form_traits"],
            {"hair_color": rows["auburn"].id, "eye_color": rows["green"].id},
        )

        # Review lays the draft out as the sheet will read it, in the same words.
        review = self.client.get(f"/api/character-creation/drafts/{draft.pk}/review/")
        self.assertEqual(review.status_code, 200, review.content)
        self.assertEqual(
            {row["trait"]: row["value"] for row in review.json()["appearance"]["form_traits"]},
            {
                "Hair Color": "Auburn, deep, with light blonde streaks",
                "Eye Color": "Green (left), grey (right)",
            },
        )

        sheet, character = self._finished(draft)

        traits = self._sheet_traits(sheet)
        self.assertEqual(traits["Hair Color"]["value"], "Auburn, deep, with light blonde streaks")
        self.assertEqual(traits["Hair Color"]["pattern"], "streaks")
        # Auburn a quarter of the way to black, and blonde a quarter of the way to white.
        self.assertEqual(traits["Hair Color"]["colors"], ["#5c2618", "#e3cb8f"])
        self.assertEqual(traits["Eye Color"]["value"], "Green (left), grey (right)")
        self.assertEqual(traits["Eye Color"]["pattern"], "each_eye")
        # The eyes are drawn as eyes, and the hair is not.
        self.assertTrue(traits["Eye Color"]["eye"])
        self.assertFalse(traits["Hair Color"]["eye"])

        # A mix is stored under the feature's mixed option, as a dye mix in play is.
        value = CharacterFormValue.objects.get(form__character=sheet, trait=rows["hair"])
        self.assertEqual(value.option, rows["multihued"])
        self.assertEqual(value.natural_option, rows["multihued"])

        # Telnet's sheet reads the same words, typed as the character.
        told = self.telnet(character, "sheet")
        self.assertIn("Hair Color: Auburn, deep, with light blonde streaks", told)
        self.assertIn("Eye Color: Green (left), grey (right)", told)

        # A look at her reads the same words.
        looked = strip_ansi(self.telnet(character, "look me"))
        self.assertIn("Hair: Auburn, deep, with light blonde streaks\n", looked)
        self.assertIn("Eyes: Green (left), grey (right)\n", looked)

    def test_a_dye_covers_the_natural_coloring_and_washing_it_out_brings_it_back(self) -> None:
        rows = self.rows
        sheet, character = self._finished(self._colored_draft())

        # A dye in play lays over the natural coloring and does not erase it. She uses
        # a dye she holds, the way a player dyes her hair.
        persona = sheet.primary_persona
        dye = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Blonde Dye", is_consumable=True, max_charges=1),
            game_object=ObjectDBFactory(db_key="Blonde Dye", location=character),
            holder_character_sheet=sheet,
            charges=1,
        )
        ItemTemplateAppearanceEffect.objects.create(
            item_template=dye.template, trait=rows["hair"], target_option=rows["blonde"]
        )
        character.carried_items.invalidate()
        used = self.telnet(character, "use Blonde Dye")
        self.assertIn("You use Blonde Dye.", used)
        self.assertEqual(self._sheet_traits(sheet)["Hair Color"]["value"], "Blonde")
        self.assertEqual(self._sheet_traits(sheet)["Hair Color"]["colors"], [])
        dyed = strip_ansi(self.telnet(character, "look me"))
        self.assertIn("Hair: Blonde\n", dyed)
        self.assertNotIn("streaks", dyed)
        # No item or action washes a dye out yet, so the wash-out is the service a
        # future one will call.
        reset_trait_to_natural(character, rows["hair"], persona=persona)
        self.assertEqual(
            self._sheet_traits(sheet)["Hair Color"]["value"],
            "Auburn, deep, with light blonde streaks",
        )
        washed = strip_ansi(self.telnet(character, "look me"))
        self.assertIn("Hair: Auburn, deep, with light blonde streaks\n", washed)

        # A dye blended over a natural mix reads as every color in it, and washes out.
        change_appearance(character, rows["hair"], rows["hair_green"], persona=persona, blend=True)
        self.assertEqual(self._sheet_traits(sheet)["Hair Color"]["value"], "Auburn-Blonde-Green")
        reset_trait_to_natural(character, rows["hair"], persona=persona)
        self.assertEqual(
            self._sheet_traits(sheet)["Hair Color"]["value"],
            "Auburn, deep, with light blonde streaks",
        )


class WheelColorsFollowTheAllowedColors(JourneyCase):
    """A color off the wheel is named by where it falls and kept to the allowed colors."""

    def setUp(self) -> None:
        super().setUp()
        self.species = SpeciesFactory(name="Jc Coloring Species")
        self.rows = _color_traits(self.species)
        account = AccountFactory()
        self.draft = CharacterDraftFactory(account=account, selected_species=self.species)
        self.client = self.api(account)
        self.url = f"/api/character-creation/drafts/{self.draft.pk}/"

    def _set(self, **body):
        return self.client.post(COLORINGS_URL, body, format="json")

    def _saved(self) -> dict:
        return self.client.get(self.url).json()

    def _give_a_parent_uncanny_hair(self) -> None:
        mother = KinspersonFactory(species=self.species)
        father = KinspersonFactory(species=self.species)
        KinspersonTraitValueFactory(
            kinsperson=father, trait=self.rows["hair"], option=self.rows["uncanny"]
        )
        slot = KinspersonFactory(name="Jc Coloring Child", is_appable=True)
        ParentageEdgeFactory(child=slot, parent=mother)
        ParentageEdgeFactory(child=slot, parent=father)
        self.draft.claimed_kin_slot = slot
        self.draft.save(update_fields=["claimed_kin_slot"])

    def test_a_wheel_color_takes_the_name_of_the_color_it_is_close_to(self) -> None:
        rows = self.rows
        # The player started from Blonde; the wheel lands close to Auburn.
        self.client.patch(
            self.url,
            {"draft_data": {"form_traits": {"hair_color": rows["blonde"].id}}},
            format="json",
        )
        answer = self._set(trait=rows["hair"].id, base={"color_hex": NEAR_AUBURN_AND_LIGHTER})
        self.assertEqual(answer.status_code, 201, answer.data)
        self.assertEqual(answer.data["words"], "Auburn, light")
        self.assertEqual(answer.data["base_color"]["color_hex"], NEAR_AUBURN_AND_LIGHTER)
        # The pick followed the color, so the name and the pick agree.
        self.assertEqual(
            self._saved()["draft_data"]["form_traits"], {"hair_color": rows["auburn"].id}
        )

    def test_a_color_the_character_is_not_allowed_is_refused(self) -> None:
        rows = self.rows
        self.client.patch(
            self.url,
            {"draft_data": {"form_traits": {"hair_color": rows["auburn"].id}}},
            format="json",
        )
        # Another species' green, and a teal no list carries: neither parent has one.
        for color in (NEAR_GREEN, TEAL):
            refused = self._set(trait=rows["hair"].id, base={"color_hex": color})
            self.assertEqual(refused.status_code, 400, refused.data)
            self.assertEqual(refused.data["color"], ["Your character cannot have that color."])
        # The same green as a listed option is refused as well.
        listed = self._set(trait=rows["hair"].id, base={"option": rows["hair_green"].id})
        self.assertEqual(listed.status_code, 400, listed.data)
        saved = self._saved()
        self.assertEqual(saved["draft_data"]["form_traits"], {"hair_color": rows["auburn"].id})
        self.assertEqual(saved["colorings"], [])

    def test_an_uncanny_color_from_a_parent_is_named_by_its_band_and_described(self) -> None:
        rows = self.rows
        self._give_a_parent_uncanny_hair()

        # The option alone stands for no color, so the stage still asks for one.
        bare = self.client.patch(
            self.url,
            {"draft_data": {"form_traits": {"hair_color": rows["uncanny"].id}}},
            format="json",
        )
        self.assertEqual(bare.status_code, 200, bare.content)
        asked = [line for lines in bare.json()["stage_errors"].values() for line in lines]
        self.assertIn("Pick a hair color", asked)

        teal = self._set(trait=rows["hair"].id, base={"color_hex": TEAL})
        self.assertEqual(teal.status_code, 201, teal.data)
        self.assertEqual(teal.data["words"], "Teal")
        asked = [line for lines in self._saved()["stage_errors"].values() for line in lines]
        self.assertNotIn("Pick a hair color", asked)
        self.assertTrue(teal.data["base_color"]["uncanny"])

        described = self._set(
            trait=rows["hair"].id, base={"color_hex": TEAL, "description": "sea-glass"}
        )
        self.assertEqual(described.data["words"], "Teal (sea-glass)")

        # A small move inside the band keeps the description.
        nudged = self._set(
            trait=rows["hair"].id, base={"color_hex": ANOTHER_TEAL, "description": "sea-glass"}
        )
        self.assertEqual(nudged.data["words"], "Teal (sea-glass)")

        # A move to another band clears it, whatever the page still holds.
        moved = self._set(
            trait=rows["hair"].id, base={"color_hex": RED, "description": "sea-glass"}
        )
        self.assertEqual(moved.data["words"], "Red")

        # The parent goes: the pick and its coloring go with them.
        self._set(trait=rows["hair"].id, base={"color_hex": TEAL, "description": "sea-glass"})
        self.draft.refresh_from_db()
        self.draft.claimed_kin_slot = None
        self.draft.save(update_fields=["claimed_kin_slot"])
        gone = self.client.patch(self.url, {"second_parent_species_id": None}, format="json")
        self.assertEqual(gone.status_code, 200, gone.content)
        self.assertEqual(gone.json()["draft_data"]["form_traits"], {})
        self.assertEqual(gone.json()["colorings"], [])

    def test_a_second_color_needs_the_mixed_color_and_another_swatch_resets_the_shade(self) -> None:
        rows = self.rows
        self.client.patch(
            self.url,
            {"draft_data": {"form_traits": {"hair_color": rows["auburn"].id}}},
            format="json",
        )
        made = self._set(
            trait=rows["hair"].id,
            base={"option": rows["auburn"].id, "shade": "deep"},
            pattern="two_tone",
            second={"option": rows["blonde"].id},
        )
        self.assertEqual(made.data["words"], "Deep auburn over blonde")

        # Pressing another swatch keeps the pattern and drops the old color's shade.
        pressed = self.client.patch(
            self.url,
            {"draft_data": {"form_traits": {"hair_color": rows["blonde"].id}}},
            format="json",
        )
        self.assertEqual(
            [row["words"] for row in pressed.json()["colorings"]], ["Blonde over blonde"]
        )

        # Each color of a pattern is one color: the mixed option is not, as the second
        # color or as the base, and the refusal leaves the coloring as it was.
        for base, second in (
            ({"option": rows["blonde"].id}, {"option": rows["multihued"].id}),
            ({"option": rows["multihued"].id}, {"option": rows["blonde"].id}),
        ):
            mixed = self._set(trait=rows["hair"].id, base=base, pattern="streaks", second=second)
            self.assertEqual(mixed.status_code, 400, mixed.data)
            self.assertEqual(mixed.data, {"color": ["Your character cannot have that color."]})
        kept = self.client.get(self.url).json()["colorings"]
        self.assertEqual([row["words"] for row in kept], ["Blonde over blonde"])

        # The mixed swatch pressed over a pattern is the plain mixed color again.
        plain = self.client.patch(
            self.url,
            {"draft_data": {"form_traits": {"hair_color": rows["multihued"].id}}},
            format="json",
        )
        self.assertEqual([row["words"] for row in plain.json()["colorings"]], ["Multihued"])
        self.assertEqual([row["pattern"] for row in plain.json()["colorings"]], [""])
        self._set(
            trait=rows["hair"].id,
            base={"option": rows["blonde"].id},
            pattern="two_tone",
            second={"option": rows["blonde"].id},
        )

        # A species that does not list the mixed color offers no pattern.
        SpeciesFormTrait.objects.get(species=self.species, trait=rows["hair"]).set_allowed_options(
            [rows["auburn"], rows["blonde"]]
        )
        refused = self._set(
            trait=rows["hair"].id,
            base={"option": rows["auburn"].id},
            pattern="streaks",
            second={"option": rows["blonde"].id},
        )
        self.assertEqual(refused.status_code, 400, refused.data)
        # And the pattern the draft held is cleared the next time it is saved.
        cleared = self.client.patch(self.url, {"second_parent_species_id": None}, format="json")
        self.assertEqual([row["words"] for row in cleared.json()["colorings"]], ["Blonde"])

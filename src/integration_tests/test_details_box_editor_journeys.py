"""Journeys for the persona editor and the kit disguise editor (#5403).

Rook, whose body has a tail, sets up what the Stag shows and how it hides the tail and a
Mage Scar. Later Rook puts on a disguise kit as the Stag and sets what it shows, which is the
Stag's own box. What each save
shows is read as Wren is told it by ``glance Rook``, which never rolls. Nobody else can
read or write either one.
"""

from __future__ import annotations

from django.utils import timezone
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.models import Gender, Pronouns
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.services import apply_condition, remove_condition
from world.forms.constants import MarkingKind
from world.forms.factories import (
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    HeightBandFactory,
    SpeciesFormTraitFactory,
)
from world.forms.models import LookResult, TraitType
from world.forms.services.markings import ensure_true_form, grant_marking
from world.items.constants import BodyRegion
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.magic.constants import AlterationKind
from world.magic.factories import MagicalAlterationTemplateFactory, ResonanceFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.scenes.services import set_active_persona
from world.species.factories import SpeciesFactory

KIT_URL = "/api/forms/details-box/kit/"
KIT_WORN_URL = "/api/forms/details-box/kit/worn/"
NOT_HER_PERSONA_LINE = "That is not one of your identities."
NOT_HER_CHARACTER_LINE = "That isn't one of your characters."
PRIMARY_LINE = "A primary persona has no details box."
NOT_ON_HER_LINE = "That is not on this character."
ONE_TARGET_LINE = "A hidden feature names one thing."
UNKNOWN_LINE = "That choice is not on the list."
NO_KIT_LINE = "No kit disguise is worn."


def persona_url(persona) -> str:
    return f"/api/forms/details-box/persona/{persona.pk}/"


class _RookWithATail(JourneyCase):
    """Rook, a demon with a tail and red hair, and Wren who looks on."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.rook = self.make_player("Rook", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        self.sheet = self.rook.sheet_data

        self.demon = SpeciesFactory(name="<Demon>")
        self.human = SpeciesFactory(name="<Human>")
        self.sheet.species = self.demon
        self.sheet.save(update_fields=["species"])

        self.hair = FormTraitFactory(name="hair_color", display_name="<Hair Color>")
        self.red = FormTraitOptionFactory(trait=self.hair, name="journey_red", display_name="<Red>")
        self.brown = FormTraitOptionFactory(
            trait=self.hair, name="journey_brown", display_name="<Brown>"
        )
        self.tail = FormTraitFactory(
            name="journey_tail", display_name="<Tail>", trait_type=TraitType.FEATURE
        )
        barbed = FormTraitOptionFactory(trait=self.tail, name="barbed", display_name="<Barbed>")
        SpeciesFormTraitFactory(species=self.demon, trait=self.tail)

        body = ensure_true_form(self.sheet)
        CharacterFormValueFactory(form=body, trait=self.hair, option=self.red)
        CharacterFormValueFactory(form=body, trait=self.tail, option=barbed)

    def call(self, character, method: str, url: str, body: dict | None = None):
        client = self.api(self.account_of(character))
        header = {"HTTP_X_CHARACTER_ID": str(character.pk)}
        if method == "get":
            return client.get(url, **header)
        return client.post(url, body or {}, format="json", **header)

    # The name Wren types: the face Rook wears now, never his real name under another face.
    worn_name = "Rook"

    def glance(self) -> tuple[list[str], str]:
        """What Wren is told by ``glance`` at the face Rook wears: its lines and Oddities."""
        told = strip_ansi(self.telnet(self.wren, f"glance {self.worn_name}"))
        self.assertIn("Physical characteristics", told)
        oddities = told.partition("\nOddities\n")[2].partition("\nHealth:")[0]
        return told.splitlines(), oddities

    def save(self, url: str, body: dict) -> dict:
        """Rook saves, and the editor as it now stands."""
        response = self.call(self.rook, "post", url, body)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def hair_now(self, state: dict) -> tuple[int | None, str]:
        [row] = [row for row in state["traits"] if row["trait_id"] == self.hair.pk]
        return row["option_id"], row["text"]


class PersonaEditorJourneyTests(_RookWithATail):
    worn_name = "The Stag"

    def setUp(self) -> None:
        super().setUp()
        self.stag = PersonaFactory(
            character_sheet=self.sheet, name="The Stag", persona_type=PersonaType.ESTABLISHED
        )

    def test_rook_sets_up_what_the_stag_shows(self) -> None:
        gender, _ = Gender.objects.get_or_create(
            key="journey_gender", defaults={"display_name": "<Gender>"}
        )
        pronouns, _ = Pronouns.objects.get_or_create(
            key="journey_pronouns",
            defaults={
                "display_name": "<Pronouns>",
                "subject": "xe",
                "object": "xem",
                "possessive": "xyr",
            },
        )
        height = HeightBandFactory(name="journey_tall", display_name="<Tall>")
        staff_only = HeightBandFactory(
            name="journey_giant", display_name="<Giant>", is_cg_selectable=False
        )
        scar = MagicalAlterationTemplateFactory(kind=AlterationKind.MAGE_SCAR, marks_body=True)
        apply_condition(self.rook, scar.condition_template)
        marking = grant_marking(
            self.sheet, body_region=BodyRegion.NECK, kind=MarkingKind.TATTOO, name="<Ink>"
        )
        corruption = ConditionTemplateFactory(
            name="<Blackened Veins>",
            is_visible_to_others=True,
            corruption_resonance=ResonanceFactory(name="<Spite>"),
        )
        apply_condition(self.rook, corruption)
        plain = ConditionTemplateFactory(name="<Bruised>", is_visible_to_others=True)
        apply_condition(self.rook, plain)

        opened = self.call(self.rook, "get", persona_url(self.stag))
        self.assertEqual(opened.status_code, 200, opened.content)
        # A new box starts empty: nothing is copied from the character.
        self.assertIsNone(opened.json()["species_id"])
        offered = {band["id"] for band in opened.json()["height_bands"]}
        self.assertIn(height.pk, offered)
        self.assertNotIn(staff_only.pk, offered)
        [tail] = opened.json()["features"]
        self.assertEqual(tail["trait_id"], self.tail.pk)
        self.assertIn(self.demon.pk, tail["species_ids"])
        self.assertNotIn(self.human.pk, tail["species_ids"])
        # Only a corruption condition is offered beside the markings and the Mage Scar.
        self.assertEqual(
            {
                (row["marking_id"], row["scar_template_id"], row["corruption_condition_id"])
                for row in opened.json()["scars"]
            },
            {(marking.pk, None, None), (None, scar.pk, None), (None, None, corruption.pk)},
        )
        refused = self.call(
            self.rook,
            "post",
            persona_url(self.stag),
            {"hidden": [{"corruption_condition_id": plain.pk, "how": "<sleeves>"}]},
        )
        self.assertEqual(refused.json()["detail"], NOT_ON_HER_LINE)

        saved = self.call(
            self.rook,
            "post",
            persona_url(self.stag),
            {
                "species_id": self.human.pk,
                "gender_id": gender.pk,
                "pronouns_id": pronouns.pk,
                "age": 30,
                "height_band_id": height.pk,
                "traits": [{"trait_id": self.hair.pk, "option_id": self.brown.pk, "text": ""}],
                "hidden": [
                    {"trait_id": self.tail.pk, "how": "<strapped>"},
                    {"scar_template_id": scar.pk, "how": "<powdered>"},
                    {"marking_id": marking.pk, "how": "<collared>"},
                    {"corruption_condition_id": corruption.pk, "how": "<under paint>"},
                ],
            },
        )
        self.assertEqual(saved.status_code, 200, saved.content)
        worn = self.web(self.rook, "set_active_persona", persona_id=self.stag.pk).detail
        self.assertTrue(worn.success, worn.message)
        lines, oddities = self.glance()
        for line in (
            "Species: <Human>",
            "Gender: <Gender>",
            "Age: 30",
            "Height: <Tall>",
            "Hair: <Brown>",
        ):
            self.assertIn(line, lines)
        self.assertNotIn("<Barbed>", oddities)

        # A claim left out is kept, and blank words stop hiding the tail.
        changed = self.call(
            self.rook,
            "post",
            persona_url(self.stag),
            {"age": None, "hidden": [{"trait_id": self.tail.pk, "how": ""}]},
        )
        self.assertEqual(changed.status_code, 200, changed.content)
        self.assertEqual(changed.json()["species_id"], self.human.pk)
        self.assertIsNone(changed.json()["age"])
        self.assertEqual(
            {row["how"] for row in changed.json()["scars"]},
            {"<powdered>", "<collared>", "<under paint>"},
        )
        lines, oddities = self.glance()
        self.assertIn("Age: ???", lines)
        self.assertIn("<Barbed>", oddities)

    def test_a_partial_save_keeps_the_words_it_did_not_send(self) -> None:
        scar = MagicalAlterationTemplateFactory(kind=AlterationKind.MAGE_SCAR, marks_body=True)
        apply_condition(self.rook, scar.condition_template)
        url = persona_url(self.stag)
        hair = self.hair.pk
        self.save(
            url,
            {
                "traits": [{"trait_id": hair, "option_id": self.brown.pk, "text": "<oiled>"}],
                "hidden": [
                    {"trait_id": self.tail.pk, "how": "<strapped>"},
                    {"scar_template_id": scar.pk, "how": "<powdered>"},
                ],
            },
        )

        # An entry keeps what it does not send: words with an option, an option with words.
        state = self.save(url, {"traits": [{"trait_id": hair, "option_id": self.red.pk}]})
        self.assertEqual(self.hair_now(state), (self.red.pk, "<oiled>"))
        state = self.save(url, {"traits": [{"trait_id": hair, "text": "<waxed>"}]})
        self.assertEqual(self.hair_now(state), (self.red.pk, "<waxed>"))
        state = self.save(url, {"hidden": [{"trait_id": self.tail.pk}]})
        self.assertEqual(state["features"][0]["how"], "<strapped>")
        state = self.save(url, {"traits": [{"trait_id": hair, "text": None}]})
        self.assertEqual(self.hair_now(state), (self.red.pk, ""))

        # A scar that healed keeps its row: a save that lists it is not refused.
        remove_condition(self.rook, scar.condition_template)
        healed = self.save(url, {"hidden": [{"scar_template_id": scar.pk, "how": "<rouged>"}]})
        self.assertEqual([row["how"] for row in healed["scars"]], ["<rouged>"])
        cleared = self.save(url, {"hidden": [{"scar_template_id": scar.pk, "how": ""}]})
        self.assertEqual(cleared["scars"], [])

    def test_nobody_else_edits_it_and_a_wrong_save_changes_nothing(self) -> None:
        url = persona_url(self.stag)
        for method in ("get", "post"):
            with self.subTest(method=method):
                refused = self.call(self.wren, method, url, {"age": 99})
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertEqual(refused.json()["detail"], NOT_HER_PERSONA_LINE)
        # Naming Rook's character in the header does not make it Wren's.
        borrowed = self.api(self.account_of(self.wren)).get(
            url, HTTP_X_CHARACTER_ID=str(self.rook.pk)
        )
        self.assertEqual(borrowed.status_code, 403, borrowed.content)
        self.assertEqual(borrowed.json()["detail"], NOT_HER_CHARACTER_LINE)
        told = self.web(self.wren, "edit_details_box", persona_id=self.stag.pk, age=99).detail
        self.assertEqual(told.message, NOT_HER_PERSONA_LINE)

        primary = self.call(self.rook, "get", persona_url(self.sheet.primary_persona))
        self.assertEqual(primary.json()["detail"], PRIMARY_LINE)

        theirs = grant_marking(
            self.wren.sheet_data,
            body_region=BodyRegion.NECK,
            kind=MarkingKind.TATTOO,
            name="<Other ink>",
        )
        for hidden, line in (
            ({"marking_id": theirs.pk, "how": "<x>"}, NOT_ON_HER_LINE),
            ({"how": "<x>"}, ONE_TARGET_LINE),
            ({"trait_id": self.tail.pk, "marking_id": theirs.pk, "how": "<x>"}, ONE_TARGET_LINE),
        ):
            with self.subTest(hidden=hidden):
                refused = self.call(self.rook, "post", url, {"age": 99, "hidden": [hidden]})
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertEqual(refused.json()["detail"], line)
        # Only what the editor shows can be set.
        staff_only = HeightBandFactory(name="journey_giant", is_cg_selectable=False)
        for body, line in (
            ({"traits": [{"trait_id": self.tail.pk, "text": "<x>"}]}, UNKNOWN_LINE),
            ({"hidden": [{"trait_id": self.hair.pk, "how": "<x>"}]}, NOT_ON_HER_LINE),
            ({"height_band_id": staff_only.pk}, UNKNOWN_LINE),
        ):
            with self.subTest(body=body):
                refused = self.call(self.rook, "post", url, {"age": 99, **body})
                self.assertEqual(refused.status_code, 400, refused.content)
                self.assertEqual(refused.json()["detail"], line)
        self.assertIsNone(self.call(self.rook, "get", url).json()["age"])


class KitEditorJourneyTests(_RookWithATail):
    """A kit is worn as one persona, and what it shows is that persona's box."""

    worn_name = "The Stag"

    def _kit(self, name: str, holder):
        template = ItemTemplateFactory(name=name)
        template.disguise_kit_effects.create()
        return ItemInstanceFactory(
            template=template,
            game_object=ObjectDBFactory(db_key=name, location=holder),
            holder_character_sheet=holder.sheet_data,
        )

    def use(self, character, kit) -> dict:
        used = self.call(character, "post", f"/api/items/inventory/{kit.pk}/use/")
        self.assertEqual(used.status_code, 200, used.content)
        return used.json()

    def test_rook_puts_on_a_kit_and_sets_what_it_shows(self) -> None:
        kit = self._kit("<Disguise Kit>", self.rook)
        stag = PersonaFactory(
            character_sheet=self.sheet, name="The Stag", persona_type=PersonaType.ESTABLISHED
        )

        none_worn = self.call(self.rook, "get", KIT_URL)
        self.assertEqual(none_worn.status_code, 404, none_worn.content)
        self.assertEqual(none_worn.json()["detail"], NO_KIT_LINE)
        self.assertEqual(
            self.call(self.rook, "get", KIT_WORN_URL).json(),
            {"persona_id": None, "persona_name": ""},
        )
        # A kit with nothing but a disguise still offers Use.
        listed = self.call(self.rook, "get", f"/api/items/inventory/?character={self.rook.pk}")
        [row] = [row for row in listed.json()["results"] if row["id"] == kit.pk]
        self.assertTrue(row["is_usable"])

        # Put on while the Stag is worn, the kit is worn as the Stag.
        set_active_persona(self.sheet, stag)
        self.assertTrue(self.use(self.rook, kit)["wears_kit_disguise"])
        self.assertEqual(
            self.call(self.rook, "get", KIT_WORN_URL).json(),
            {"persona_id": stag.pk, "persona_name": "The Stag"},
        )
        opened = self.call(self.rook, "get", KIT_URL)
        self.assertEqual(opened.status_code, 200, opened.content)
        self.assertEqual(opened.json()["persona_id"], stag.pk)
        self.assertEqual(opened.json()["persona_name"], "The Stag")
        self.assertEqual(opened.json()["kit_instance_id"], kit.pk)

        worn = self.sheet.forms.get(kit_instance=kit)
        # Hobb has already rolled against the kit as it was put on.
        hobb = self.make_player("Hobb", room=self.room)
        seen = LookResult.objects.create(
            viewer=hobb.sheet_data,
            persona=stag,
            disguise_form=worn,
            day=timezone.localdate(),
            success_level=1,
        )

        self.save(
            KIT_URL,
            {
                "species_id": self.human.pk,
                "traits": [{"trait_id": self.hair.pk, "option_id": self.brown.pk}],
                "hidden": [{"trait_id": self.tail.pk, "how": "<under the coat>"}],
            },
        )
        lines, oddities = self.glance()
        self.assertIn("Species: <Human>", lines)
        self.assertIn("Hair: <Brown>", lines)
        self.assertNotIn("<Barbed>", oddities)
        # Editing a worn disguise gives no viewer a new roll.
        self.assertTrue(LookResult.objects.filter(pk=seen.pk).exists())
        # What the kit shows is the Stag's own box.
        self.assertEqual(
            self.hair_now(self.call(self.rook, "get", persona_url(stag)).json())[0], self.brown.pk
        )

        # Using the kit while another face is worn puts the Stag back on.
        set_active_persona(self.sheet, self.sheet.primary_persona)
        self.use(self.rook, kit)
        self.sheet.refresh_from_db()
        self.assertEqual(self.sheet.active_persona_id, stag.pk)
        lines, _oddities = self.glance()
        self.assertIn("Hair: <Brown>", lines)

        # A second kit put on as the Stag keeps what Rook wrote.
        spare = self._kit("<Spare Kit>", self.rook)
        self.use(self.rook, spare)
        self.assertEqual(self.sheet.forms.get(kit_instance=spare).persona, stag)
        lines, _oddities = self.glance()
        self.assertIn("Hair: <Brown>", lines)

        self.assertEqual(self.call(self.wren, "get", KIT_URL).status_code, 404)
        refused = self.call(self.wren, "post", KIT_URL, {"age": 99})
        self.assertEqual(refused.json()["detail"], NO_KIT_LINE)

    def test_a_kit_handed_on_starts_blank_and_rook_keeps_his_words(self) -> None:
        stag = PersonaFactory(
            character_sheet=self.sheet, name="The Stag", persona_type=PersonaType.ESTABLISHED
        )
        set_active_persona(self.sheet, stag)
        kit = self._kit("<Disguise Kit>", self.rook)
        self.use(self.rook, kit)
        self.save(KIT_URL, {"traits": [{"trait_id": self.hair.pk, "option_id": self.brown.pk}]})

        kit.holder_character_sheet = self.wren.sheet_data
        kit.save(update_fields=["holder_character_sheet"])
        kit.game_object.location = self.wren
        kit.game_object.save()
        # Wren wears her own face, so the kit is worn as no persona and has nothing to edit.
        self.assertFalse(self.use(self.wren, kit)["wears_kit_disguise"])
        self.assertEqual(
            self.call(self.wren, "get", KIT_WORN_URL).json(),
            {"persona_id": None, "persona_name": ""},
        )
        self.assertEqual(self.call(self.wren, "get", KIT_URL).status_code, 404)
        self.assertIsNone(self.wren.sheet_data.forms.get(kit_instance=kit).persona)

        # Nothing Rook wrote is gone.
        self.assertEqual(
            self.hair_now(self.call(self.rook, "get", persona_url(stag)).json())[0], self.brown.pk
        )
        self.assertEqual(self.sheet.forms.get(kit_instance=kit).persona, stag)

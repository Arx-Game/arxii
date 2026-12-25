"""Journeys: a player makes a vampire or a dhampir in character creation (#5612).

A Peerage player picks Vampire. The draft asks for Life Before Undeath and has no
default. A life the beginning does not allow (Cinderi) is refused, and Human is
accepted. The hair colors offered are the Human ones, and a trait only the Vampire
row lists (fangs) is offered too. The finished sheet reads "Human Vampire" and the
character holds the Human gift and the Vampire gift.

A dhampir claims a slot whose mother is a Human vampire. They are never asked for
Life Before Undeath: it is read from the mother. The child finishes as a Human
Dhampir with the Human colors. A dhampir claiming a slot with no vampire parent is
refused on Lineage.

The expected colors, names and gifts come from the authored rows below and the
maintainer's rulings on the issue, not from the code under test.
"""

from __future__ import annotations

from datetime import UTC, datetime

from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.character_creation.factories import OriginTemplateFactory
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import (
    DEFAULT_STATS,
    FinalizationTestMixin,
)
from world.character_sheets.models import Gender
from world.codex.factories import CodexEntryFactory
from world.codex.models import CharacterCodexKnowledge
from world.forms.factories import FormTraitFactory, FormTraitOptionFactory
from world.forms.models import SpeciesFormTrait, TraitType
from world.magic.factories import TechniqueFactory
from world.magic.models import CharacterGift
from world.magic.seeds_cast import get_standalone_cast_template
from world.predicates.predicates import CharacterPredicateContext, evaluate
from world.roster.factories import KinspersonFactory, ParentageEdgeFactory
from world.species.factories import (
    SpeciesFactory,
    SpeciesGiftGrantFactory,
    SpeciesStatBonusFactory,
    make_language_with_target,
)
from world.traits.models import CharacterTraitValue
from world.vitals.aging import run_birthday_tick


class AVampireAndADhampirAreMadeInCreation(FinalizationTestMixin, JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self.account = AccountFactory()
        self._setup_finalization_base(self, prefix="Vj", height_min=700, height_max=800)
        self.human = SpeciesFactory(name="Vj Human")
        self.cinderi = SpeciesFactory(name="Vj Cinderi")
        self.vampire = SpeciesFactory(name="Vj Vampire", is_layered=True)
        self.dhampir = SpeciesFactory(name="Vj Dhampir", is_layered=True, base_from_parent=True)
        self.beginnings.allowed_species.set([self.vampire, self.dhampir])
        self.beginnings.allowed_base_species.set([self.human])

        self.hair = FormTraitFactory(
            name="vj_hair_color", display_name="Hair color", trait_type=TraitType.COLOR
        )
        self.black = FormTraitOptionFactory(trait=self.hair, name="vj_black")
        self.copper = FormTraitOptionFactory(trait=self.hair, name="vj_copper")
        self.ash = FormTraitOptionFactory(trait=self.hair, name="vj_ash")
        SpeciesFormTrait.objects.create(
            species=self.human, trait=self.hair, is_available_in_cg=True
        ).allowed_options.set([self.black, self.copper])
        SpeciesFormTrait.objects.create(
            species=self.cinderi, trait=self.hair, is_available_in_cg=True
        ).allowed_options.set([self.ash])
        # As on production: the Vampire row lists the trait with no colors, which
        # alone would offer every color.
        SpeciesFormTrait.objects.create(
            species=self.vampire, trait=self.hair, is_available_in_cg=True
        )
        self.fangs = FormTraitFactory(name="vj_fangs", display_name="Fangs")
        FormTraitOptionFactory(trait=self.fangs, name="vj_long")
        SpeciesFormTrait.objects.create(
            species=self.vampire, trait=self.fangs, is_available_in_cg=True
        )

        self.human_gift = SpeciesGiftGrantFactory(species=self.human).gift
        self.vampire_gift = SpeciesGiftGrantFactory(species=self.vampire).gift
        self.client = self.api(self.account)

    def _url(self, draft) -> str:
        return f"/api/character-creation/drafts/{draft.pk}/"

    def _errors(self, draft) -> list[str]:
        body = self.client.get(self._url(draft)).json()
        return [message for messages in body["stage_errors"].values() for message in messages]

    def _options(self, draft, species) -> dict[str, list[str]]:
        response = self.client.get(
            f"/api/character-creation/form-options/{species.pk}/", {"draft": draft.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return {
            row["trait"]["name"]: sorted(option["name"] for option in row["options"])
            for row in response.json()["traits"]
        }

    def _sheet_species_name(self, sheet) -> str:
        staff = self.api(AccountFactory(is_staff=True))
        response = staff.get(f"/api/character-sheets/{sheet.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["identity"]["species"]["name"]

    def test_a_vampire_picks_a_life_before_undeath_and_carries_both_species(self) -> None:
        draft = self._create_base_draft(first_name="Ysolde")
        picked = self.client.patch(
            self._url(draft), {"selected_species_id": self.vampire.pk}, format="json"
        )
        self.assertEqual(picked.status_code, 200, picked.content)
        self.assertIsNone(picked.json()["selected_base_species"])
        self.assertIn("Choose your Life Before Undeath", self._errors(draft))

        refused = self.client.patch(
            self._url(draft), {"selected_base_species_id": self.cinderi.pk}, format="json"
        )
        self.assertEqual(refused.status_code, 400, refused.content)

        human = self.client.patch(
            self._url(draft), {"selected_base_species_id": self.human.pk}, format="json"
        )
        self.assertEqual(human.status_code, 200, human.content)
        self.assertEqual(human.json()["selected_base_species"]["name"], "Vj Human")
        self.assertNotIn("Choose your Life Before Undeath", self._errors(draft))

        self.assertEqual(
            self._options(draft, self.vampire),
            {"vj_hair_color": ["vj_black", "vj_copper"], "vj_fangs": ["vj_long"]},
        )
        # Customizing a color (#5611) holds to the same Human colors.
        cinderi_hair = self.client.post(
            "/api/character-creation/draft-colorings/",
            {"trait": self.hair.pk, "base": {"option": self.ash.pk}},
            format="json",
        )
        self.assertEqual(cinderi_hair.status_code, 400, cinderi_hair.content)
        human_hair = self.client.post(
            "/api/character-creation/draft-colorings/",
            {"trait": self.hair.pk, "base": {"option": self.black.pk}},
            format="json",
        )
        self.assertEqual(human_hair.status_code, 201, human_hair.content)

        draft.refresh_from_db()
        character = finalize_character(draft, add_to_roster=True)
        sheet = character.sheet_data
        self.assertEqual((sheet.species, sheet.base_species), (self.vampire, self.human))
        self.assertEqual(self._sheet_species_name(sheet), "Vj Human Vj Vampire")
        gifts = set(CharacterGift.objects.filter(character=sheet).values_list("gift", flat=True))
        self.assertLessEqual({self.human_gift.pk, self.vampire_gift.pk}, gifts)

    def test_a_finished_human_vampire_carries_what_both_species_give(self) -> None:
        """Each expected value is one authored below on the Human or the Vampire row."""
        SpeciesStatBonusFactory(species=self.human, stat="strength", value=10)
        SpeciesStatBonusFactory(species=self.vampire, stat="charm", value=10)
        tongues = {}
        entries = {}
        arts = {}
        for species, gift in (
            (self.human, self.human_gift),
            (self.vampire, self.vampire_gift),
        ):
            tongues[species], _ = make_language_with_target(f"{species.name} Tongue")
            species.starting_languages.add(tongues[species])
            entries[species] = CodexEntryFactory(name=f"{species.name} Lore")
            species.codex_entry = entries[species]
            species.eternal_youth = species == self.vampire
            species.save(update_fields=["codex_entry", "eternal_youth"])
            arts[species] = TechniqueFactory(
                name=f"{species.name} Art",
                gift=gift,
                effect_type=self.effect_type,
                action_template=get_standalone_cast_template(),
            )

        # Both species' bonuses are points to spend: 350, and 10 from each.
        stats = {**DEFAULT_STATS, "strength": 40, "charm": 40}
        draft = self._create_base_draft(first_name="Ysolde", stats=stats)
        draft.selected_species = self.vampire
        draft.selected_base_species = self.human
        draft.save(update_fields=["selected_species", "selected_base_species"])

        self.assertEqual(
            self.client.get(self._url(draft)).json()["stat_bonuses"], {"strength": 10, "charm": 10}
        )
        too_old = self.client.patch(self._url(draft), {"age": 60}, format="json")
        self.assertEqual(too_old.status_code, 400, too_old.content)
        self.assertIn("eternal youth", str(too_old.json()))
        offered = self.client.get(
            "/api/character-creation/technique-options/",
            {"draft_id": draft.pk, "gift_id": self.gift.pk},
        )
        self.assertEqual(offered.status_code, 200, offered.content)
        for art in arts.values():
            self.assertIn(art.name, offered.content.decode())
        review = self.client.get(f"{self._url(draft)}review/")
        self.assertEqual(review.status_code, 200, review.content)
        self.assertEqual(review.json()["identity"]["species"]["name"], "Vj Human Vj Vampire")

        draft.refresh_from_db()
        sheet = finalize_character(draft, add_to_roster=True).sheet_data
        spoken = set(
            CharacterTraitValue.objects.filter(character=sheet).values_list("trait_id", flat=True)
        )
        self.assertLessEqual({tongue.trait_id for tongue in tongues.values()}, spoken)
        known = set(
            CharacterCodexKnowledge.objects.filter(roster_entry=sheet.roster_entry).values_list(
                "entry_id", flat=True
            )
        )
        self.assertLessEqual({entry.pk for entry in entries.values()}, known)

        # Her 12 June birthday passes and a vampire does not grow older.
        years = sheet.matured_years
        run_birthday_tick(
            ic_start=datetime(1000, 6, 1, tzinfo=UTC), ic_end=datetime(1000, 7, 1, tzinfo=UTC)
        )
        sheet.refresh_from_db()
        self.assertEqual(sheet.matured_years, years)

        # Content gated on either species opens to her, and content gated on neither does not.
        who = CharacterPredicateContext(sheet.character)
        for species, opens in ((self.human, True), (self.vampire, True), (self.cinderi, False)):
            rule = {"leaf": "has_species", "params": {"species_id": species.pk}}
            self.assertEqual(evaluate(rule, who), opens, species.name)

    def test_a_stranger_sees_a_human_vampires_human_parts_as_ordinary(self) -> None:
        ears = FormTraitFactory(
            name="vj_ears", display_name="Ears", trait_type=TraitType.FEATURE, sort_order=90
        )
        round_ears = FormTraitOptionFactory(trait=ears, name="vj_round", display_name="Round")
        FormTraitOptionFactory(trait=ears, name="vj_notched", display_name="Notched")
        SpeciesFormTrait.objects.create(species=self.human, trait=ears, is_available_in_cg=True)

        draft = self._create_base_draft(first_name="Ysolde", form_traits={"vj_ears": round_ears.pk})
        draft.selected_species = self.vampire
        draft.selected_base_species = self.human
        draft.save(update_fields=["selected_species", "selected_base_species"])
        ysolde = finalize_character(draft, add_to_roster=True)

        room = self.make_room("The Lantern")
        ysolde.location = room
        wren = self.make_player("Wren", room=room)
        told = strip_ansi(self.telnet(wren, "glance Ysolde"))
        self.assertIn("Vj Human Vj Vampire", told)
        self.assertIn("Ears", told)
        self.assertNotIn("Oddities", told)

        # The sheet page names both species to a stranger, as it does to the owner.
        page = self.api(self.account_of(wren)).get(f"/api/character-sheets/{ysolde.sheet_data.pk}/")
        self.assertEqual(page.status_code, 200, page.content)
        self.assertEqual(page.data["identity"]["species"]["name"], "Vj Human Vj Vampire")
        entry = self.api(self.account_of(wren)).get(
            f"/api/roster/entries/{ysolde.sheet_data.roster_entry.pk}/"
        )
        self.assertEqual(entry.status_code, 200, entry.content)
        race = entry.json()["character"]["race"]
        self.assertEqual(race["species"]["name"], "Vj Human Vj Vampire")

    def _slot_with_mother(self, species, base=None):
        female, _ = Gender.objects.get_or_create(key="female", defaults={"display_name": "Female"})
        male, _ = Gender.objects.get_or_create(key="male", defaults={"display_name": "Male"})
        mother = KinspersonFactory(gender=female, species=species, base_species=base)
        father = KinspersonFactory(gender=male, species=self.human)
        slot = KinspersonFactory(name="Heir", is_appable=True)
        ParentageEdgeFactory(child=slot, parent=mother)
        ParentageEdgeFactory(child=slot, parent=father)
        return slot

    def test_a_dhampir_takes_the_vampire_mothers_life_and_is_never_asked(self) -> None:
        draft = self._create_base_draft(first_name="Ilse")
        picked = self.client.patch(
            self._url(draft), {"selected_species_id": self.dhampir.pk}, format="json"
        )
        self.assertEqual(picked.status_code, 200, picked.content)
        self.assertNotIn("Choose your Life Before Undeath", self._errors(draft))
        self.assertTrue(
            any("claim a slot with a vampire parent" in error for error in self._errors(draft))
        )

        draft.claimed_kin_slot = self._slot_with_mother(self.vampire, base=self.human)
        draft.save(update_fields=["claimed_kin_slot"])
        body = self.client.get(self._url(draft)).json()
        self.assertEqual(body["selected_base_species"]["name"], "Vj Human")
        lineage_errors = [m for ms in body["stage_errors"].values() for m in ms]
        self.assertFalse([m for m in lineage_errors if "vampire" in m.lower()], lineage_errors)
        self.assertEqual(
            self._options(draft, self.dhampir)["vj_hair_color"], ["vj_black", "vj_copper"]
        )

        # The Review page lists the mother's Human tongue, as the finished sheet will.
        tongue, _ = make_language_with_target("Vj Human Tongue")
        self.human.starting_languages.add(tongue)
        review = self.client.get(f"{self._url(draft)}review/")
        self.assertEqual(review.status_code, 200, review.content)
        self.assertIn("Vj Human Tongue", [row["name"] for row in review.json()["languages"]])

        draft.refresh_from_db()
        character = finalize_character(draft, add_to_roster=True)
        sheet = character.sheet_data
        self.assertEqual((sheet.species, sheet.base_species), (self.dhampir, self.human))
        self.assertEqual(self._sheet_species_name(sheet), "Vj Human Vj Dhampir")

    def test_a_dhampir_cannot_claim_a_slot_with_no_vampire_parent(self) -> None:
        draft = self._create_base_draft(first_name="Ilse")
        draft.selected_species = self.dhampir
        draft.claimed_kin_slot = self._slot_with_mother(self.human)
        draft.save(update_fields=["selected_species", "claimed_kin_slot"])
        self.assertIn(
            "This slot has no vampire mother or father, so a Vj Dhampir cannot claim it",
            self._errors(draft),
        )

    def test_a_vampire_other_parent_is_named_with_their_life_and_passes_its_colors(self) -> None:
        draft = self._create_base_draft(first_name="Maud", other_parent_name="Corvin")
        # The page asks for parents on the path of a family of the player's own (#5773).
        draft.selected_origin_template = OriginTemplateFactory(beginning=self.beginnings)
        draft.save()
        named = self.client.patch(
            self._url(draft), {"second_parent_species_id": self.vampire.pk}, format="json"
        )
        self.assertEqual(named.status_code, 200, named.content)
        self.assertIn("Choose what the Vj Vampire parent was before", self._errors(draft))

        based = self.client.patch(
            self._url(draft), {"second_parent_base_species_id": self.cinderi.pk}, format="json"
        )
        self.assertEqual(based.status_code, 200, based.content)
        self.assertNotIn("Choose what the Vj Vampire parent was before", self._errors(draft))
        response = self.client.get(
            f"/api/character-creation/form-options/{self.species.pk}/", {"draft": draft.pk}
        )
        groups = [
            (group["source"], sorted(option["name"] for option in group["options"]))
            for group in response.json()["inherited"]
        ]
        self.assertEqual(groups, [("Vj Cinderi Vj Vampire parent", ["vj_ash"])])

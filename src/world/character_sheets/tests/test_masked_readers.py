"""Every reader of a body reads what the face presents (#5403).

The sheet, the mask phrase, the ambient species line, the apparent height and the owner's
telnet sheet, each against a character whose real body differs from what the mask shows.
"""

from dataclasses import dataclass

from django.test import tag
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, ObjectDBFactory, RoomProfileFactory
from evennia_extensions.models import PlayerData
from flows.filters.evaluator import evaluate_filter
from flows.models import Trigger
from world.character_sheets.factories import GenderFactory
from world.forms.factories import (
    BuildFactory,
    CharacterFormFactory,
    CharacterFormStateFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    HeightBandFactory,
    PersonaTraitDescriptorFactory,
    SpeciesFormTraitFactory,
)
from world.forms.models import DetailsBox, FormType, HiddenFeature, TraitType
from world.forms.services import get_apparent_height
from world.locations.constants import LocationParentType
from world.narrative.ambient_content import compile_line_filter
from world.narrative.ambient_triggers import (
    SCOPE_ROOM,
    ensure_ambient_group_trigger,
    ensure_ambient_trigger,
    room_scope_key,
)
from world.narrative.constants import ConditionType
from world.narrative.factories import AmbientEmoteConditionFactory, AmbientEmoteLineFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.factories import PersonaDiscoveryFactory, PersonaFactory
from world.scenes.persona_display import compose_sdesc
from world.species.factories import SpeciesFactory


@dataclass(frozen=True)
class _Moved:
    character: object


def _played(account):
    roster_entry = RosterEntryFactory()
    player_data, _ = PlayerData.objects.get_or_create(account=account)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)
    set_selected_entry(player_data, roster_entry)
    return roster_entry.character_sheet


@tag("regression")
class MaskedReaderTests(APITestCase):
    """Regression for #5403. Readers outside the resolver showed the real body."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = AccountFactory()
        cls.stranger = AccountFactory()
        cls.sheet = _played(cls.owner)
        cls.viewer_sheet = _played(cls.stranger)

        cls.real_species = SpeciesFactory(name="Realkind")
        cls.claimed_species = SpeciesFactory(name="Claimedkind")
        cls.real_gender = GenderFactory(key="female", display_name="Female")
        cls.claimed_gender = GenderFactory(key="male", display_name="Male")
        cls.real_band = HeightBandFactory(
            name="realband", display_name="Realband", min_inches=60, max_inches=69
        )
        cls.claimed_band = HeightBandFactory(
            name="claimedband", display_name="Claimedband", min_inches=100, max_inches=109
        )
        sheet = cls.sheet
        sheet.species = cls.real_species
        sheet.gender = cls.real_gender
        sheet.matured_years = 40
        sheet.withered_years = 0
        sheet.true_height_inches = 65
        sheet.build = BuildFactory(name="realbuild", display_name="Realbuild")
        sheet.pronoun_subject = "she"
        sheet.pronoun_object = "her"
        sheet.pronoun_possessive = "hers"
        sheet.birthday_month = 3
        sheet.birthday_day = 15
        sheet.save()

        cls.eyes = FormTraitFactory(name="eye_color", display_name="Eyes")
        cls.green = FormTraitOptionFactory(trait=cls.eyes, name="green", display_name="Green")
        cls.gold = FormTraitOptionFactory(trait=cls.eyes, name="gold", display_name="Gold")
        cls.horns = FormTraitFactory(
            name="horn_type", display_name="Horns", trait_type=TraitType.FEATURE
        )
        cls.tall_horns = FormTraitOptionFactory(
            trait=cls.horns, name="tall", display_name="Tall", height_modifier_inches=10
        )
        form = CharacterFormFactory(character=sheet, form_type=FormType.TRUE)
        CharacterFormValueFactory(form=form, trait=cls.eyes, option=cls.green)
        CharacterFormStateFactory(character=sheet, active_form=form)

        cls.mask = PersonaFactory(character_sheet=sheet, name="stag mask", is_fake_name=True)
        sheet.active_persona = cls.mask
        sheet.save(update_fields=["active_persona"])

    def _claim(self) -> DetailsBox:
        return DetailsBox.objects.create(
            persona=self.mask,
            shown_species=self.claimed_species,
            shown_gender=self.claimed_gender,
            shown_age=23,
            shown_height_band=self.claimed_band,
        )

    def _sheet_as(self, account) -> dict:
        self.client.force_authenticate(user=account)
        return self.client.get(f"/api/character-sheets/{self.sheet.pk}/").data

    def _assert_real(self, data: dict) -> None:
        identity, appearance = data["identity"], data["appearance"]
        assert identity["age"] == 40
        assert identity["species"]["name"] == "Realkind"
        assert identity["gender"]["name"] == "Female"
        assert identity["pronouns"]["subject"] == "she"
        assert identity["birthday"] is not None
        assert appearance["build"]["name"] == "Realbuild"
        assert appearance["height_band"] == "Realband"

    def test_a_mask_nobody_filled_in_gives_the_sheet_no_real_detail(self) -> None:
        """Regression for #5403."""
        data = self._sheet_as(self.stranger)

        identity, appearance = data["identity"], data["appearance"]
        assert identity["age"] is None
        assert identity["species"] is None
        assert identity["gender"] is None
        assert identity["birthday"] is None
        assert identity["pronouns"] == {"subject": "they", "object": "them", "possessive": "their"}
        assert appearance["build"] is None
        assert appearance["height_band"] is None

    def test_the_sheet_shows_what_the_mask_claims(self) -> None:
        """Regression for #5403."""
        self._claim()

        data = self._sheet_as(self.stranger)

        assert data["identity"]["age"] == 23
        assert data["identity"]["species"]["name"] == "Claimedkind"
        assert data["identity"]["gender"]["name"] == "Male"
        assert data["appearance"]["height_band"] == "Claimedband"
        assert data["appearance"]["build"] is None

    def test_the_sheet_reads_question_marks_on_the_lines_look_does(self) -> None:
        """Regression for #5403. The web sheet left an unfilled line out."""
        SpeciesFormTraitFactory(species=self.claimed_species, trait=self.eyes)
        DetailsBox.objects.create(persona=self.mask, shown_species=self.claimed_species)

        lines = self._sheet_as(self.stranger)["appearance"]["unknown_lines"]

        assert [(line["label"], line["value"]) for line in lines] == [
            ("Gender", "???"),
            ("Age", "???"),
            ("Height", "???"),
            ("Eyes", "???"),
        ]
        assert self._sheet_as(self.owner)["appearance"]["unknown_lines"] == []

    def test_the_owner_reads_the_real_details(self) -> None:
        """Regression for #5403."""
        self._claim()

        self._assert_real(self._sheet_as(self.owner))

    def test_a_viewer_who_saw_through_reads_the_real_details(self) -> None:
        """Regression for #5403."""
        self._claim()
        PersonaDiscoveryFactory(
            persona=self.mask,
            linked_to=self.sheet.primary_persona,
            discovered_by=self.viewer_sheet,
        )

        self._assert_real(self._sheet_as(self.stranger))

    def test_the_mask_phrase_names_no_real_gender(self) -> None:
        """Regression for #5403."""
        assert compose_sdesc(self.mask) == "a person wearing a stag mask"

        self._claim()

        assert compose_sdesc(self.mask) == "a man wearing a stag mask"

    def _species_line_matches(self, species) -> bool:
        line = AmbientEmoteLineFactory(bystander_body="A murmur.")
        AmbientEmoteConditionFactory(
            line=line, condition_type=ConditionType.SPECIES, species=species
        )
        return evaluate_filter(
            compile_line_filter(line), _Moved(self.sheet.character), self_ref=None
        )

    def test_a_species_line_reads_the_shown_species(self) -> None:
        """Regression for #5403."""
        assert not self._species_line_matches(self.real_species)

        self._claim()

        assert self._species_line_matches(self.claimed_species)
        assert not self._species_line_matches(self.real_species)

    def test_a_stored_room_trigger_stops_reading_the_real_species(self) -> None:
        """Regression for #5403."""
        from world.narrative.ambient_triggers import resync_stale_species_triggers

        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        profile = RoomProfileFactory(objectdb=room)
        line = AmbientEmoteLineFactory(
            parent_type=LocationParentType.ROOM,
            room_profile=profile,
            area=None,
            bystander_body="A murmur.",
        )
        AmbientEmoteConditionFactory(
            line=line, condition_type=ConditionType.SPECIES, species=self.real_species
        )
        stored = {"path": "character.item_data.species.name", "op": "==", "value": "Realkind"}
        definition = ensure_ambient_group_trigger(
            SCOPE_ROOM, room_scope_key(profile), stored, [line.pk], []
        )
        ensure_ambient_trigger(room, definition)

        resync_stale_species_triggers()

        filters = [t.additional_filter_condition for t in Trigger.objects.filter(obj=room)]
        assert filters == [compile_line_filter(line)]
        assert filters != [stored]

    def test_apparent_height_skips_a_hidden_part(self) -> None:
        """Regression for #5403."""
        form = self.sheet.form_state_or_none.active_form
        CharacterFormValueFactory(form=form, trait=self.horns, option=self.tall_horns)
        assert get_apparent_height(self.sheet.character)[0] == 75
        box = DetailsBox.objects.create(persona=self.mask)
        HiddenFeature.objects.create(box=box, trait=self.horns, how="a deep hood")

        assert get_apparent_height(self.sheet.character)[0] == 65

    def test_the_owner_telnet_sheet_reads_the_real_body(self) -> None:
        """Regression for #5403."""
        self._claim()
        PersonaTraitDescriptorFactory(persona=self.mask, trait=self.eyes, option=self.gold, text="")
        item_data = self.sheet.character.item_data

        assert item_data.eye_color == "Green"
        assert item_data.height == "Realband"

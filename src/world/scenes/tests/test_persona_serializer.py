from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.services import create_character_with_sheet
from world.roster.constants import NOBLE_KIND_NAME, MembershipBasis
from world.roster.factories import (
    FamilyFactory,
    FamilyKindFactory,
    KinspersonFactory,
    MediaFactory,
)
from world.roster.services.kinship import add_membership
from world.scenes.factories import PersonaFactory
from world.scenes.models import PersonaType
from world.scenes.serializers import PersonaSerializer
from world.societies.factories import OrganizationFactory
from world.societies.houses.constants import NameDegree
from world.societies.houses.models import NobiliaryParticle


class PersonaSerializerThumbnailMediaUrlTestCase(TestCase):
    def test_thumbnail_media_url_is_none_when_thumbnail_fk_is_null(self) -> None:
        """A true face with no thumbnail has none; the client draws its letter avatar."""
        persona = CharacterSheetFactory().primary_persona
        data = PersonaSerializer(persona).data
        assert data["thumbnail_media_url"] is None
        assert data["thumbnail_url"] == ""

    def test_thumbnail_media_url_returns_cloudinary_url_when_set(self) -> None:
        """thumbnail_media_url equals Persona.thumbnail.cloudinary_url when set."""
        media = MediaFactory()
        persona = PersonaFactory(thumbnail=media)
        data = PersonaSerializer(persona).data
        assert data["thumbnail_media_url"] == media.cloudinary_url


class PersonaSerializerDisplayNameTestCase(TestCase):
    """#3261 — display_name derives the particled name for PRIMARY personas only."""

    def _housed_primary(self):
        _character, sheet, persona = create_character_with_sheet(
            character_key="Sharlotte Regente",
            primary_persona_name="Sharlotte Regente",
        )
        noble = FamilyKindFactory(name=NOBLE_KIND_NAME)
        family = FamilyFactory(name="Regente", kind=noble)
        org = OrganizationFactory(name="House Regente", family=family)
        NobiliaryParticle.objects.create(
            realm=org.society.realm,
            kind=noble,
            particle="du",
            taken_in_particle="dau",
        )
        person = KinspersonFactory(name="Sharlotte Regente", sheet=sheet)
        add_membership(kinsperson=person, family=family, basis=MembershipBasis.BORN)
        return persona

    def test_primary_persona_renders_particled_common_form(self) -> None:
        persona = self._housed_primary()
        data = PersonaSerializer(persona).data
        assert data["display_name"] == "Sharlotte du Regente"

    def test_degree_preference_is_honored(self) -> None:
        persona = self._housed_primary()
        persona.name_degree = NameDegree.FAMILIAR
        persona.save(update_fields=["name_degree"])
        data = PersonaSerializer(persona).data
        assert data["display_name"] == "Sharlotte"

    def test_disguise_presents_claimed_name_bare(self) -> None:
        """A non-primary face never leaks the kinship-derived name (#3261)."""
        primary = self._housed_primary()
        mask = PersonaFactory(
            character_sheet=primary.character_sheet,
            persona_type=PersonaType.TEMPORARY,
            name="Mysterious Stranger",
            is_fake_name=True,
        )
        data = PersonaSerializer(mask).data
        assert data["display_name"] == "Mysterious Stranger"

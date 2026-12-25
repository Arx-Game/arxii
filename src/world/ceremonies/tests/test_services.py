"""Service tests for ceremony lifecycle (#2289): open/offer/speech/finish/abandon."""

from unittest import mock

from django.test import TestCase, tag

from world.ceremonies.constants import (
    CeremonyStatus,
    CeremonyTypeKey,
)
from world.ceremonies.factories import CeremonyTypeFactory
from world.ceremonies.models import CeremonyOffering
from world.ceremonies.services import (
    finish_ceremony,
    open_ceremony,
    open_funeral_for,
    record_offering,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory
from world.worship.factories import WorshippedBeingFactory
from world.worship.models import WorshipDeclaration


def _persona_with_sheet():
    sheet = CharacterSheetFactory()
    persona = sheet.primary_persona
    return persona, sheet


def _dead_sheet():
    sheet = CharacterSheetFactory()
    CharacterVitalsFactory(character_sheet=sheet, life_state=CharacterLifeState.DEAD)
    return sheet


class OpenCeremonyTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.factories import RoomProfileFactory

        cls.funeral_type = CeremonyTypeFactory(key=CeremonyTypeKey.FUNERAL, name="Funeral")
        cls.public = WorshippedBeingFactory()
        cls.dark = WorshippedBeingFactory()
        cls.location = RoomProfileFactory()

    def _officiant(self, public=None, secret=None):
        persona, sheet = _persona_with_sheet()
        if public or secret:
            WorshipDeclaration.objects.create(
                character_sheet=sheet, public_being=public, secret_being=secret
            )
        return persona, sheet

    def test_secret_being_override_is_twisted_with_public_front(self) -> None:
        persona, _ = self._officiant(public=self.public, secret=self.dark)
        with mock.patch("world.ceremonies.leak.run_twisted_rite_leak") as leak:
            ceremony = open_ceremony(
                officiant_persona=persona,
                type_key=CeremonyTypeKey.FUNERAL,
                honoree_sheets=[_dead_sheet()],
                location_profile=self.location,
                being=self.dark,
            )
        self.assertEqual(ceremony.being, self.dark)
        self.assertEqual(ceremony.presented_being, self.public)
        self.assertTrue(ceremony.is_twisted)
        leak.assert_called_once()

    def test_third_being_override_is_open_rite(self) -> None:
        third = WorshippedBeingFactory()
        persona, _ = self._officiant(public=self.public, secret=self.dark)
        ceremony = open_ceremony(
            officiant_persona=persona,
            type_key=CeremonyTypeKey.FUNERAL,
            honoree_sheets=[_dead_sheet()],
            location_profile=self.location,
            being=third,
        )
        self.assertEqual(ceremony.being, third)
        self.assertEqual(ceremony.presented_being, third)
        self.assertFalse(ceremony.is_twisted)


class CoronationFinishTests(TestCase):
    """Coronation finish (#2358): mints the honoree deed + the permanent record."""

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.factories import RoomProfileFactory

        CeremonyTypeFactory(key=CeremonyTypeKey.CORONATION, name="Coronation")
        cls.location = RoomProfileFactory()

    def _open_coronation(self, *, title_name: str = "Duke of Crownfast"):
        from world.roster.factories import FamilyFactory, KinspersonFactory
        from world.societies.factories import OrganizationFactory
        from world.societies.houses.models import Title

        persona, officiant_sheet = _persona_with_sheet()
        being = WorshippedBeingFactory()
        WorshipDeclaration.objects.create(character_sheet=officiant_sheet, public_being=being)

        family = FamilyFactory(name=title_name)
        org = OrganizationFactory(name=f"House {title_name}", family=family)
        realm = org.society.realm
        honoree_sheet = CharacterSheetFactory()
        holder_kin = KinspersonFactory(family=family, sheet=honoree_sheet)
        title = Title.objects.create(
            name=title_name, tier="duchy", realm=realm, house=org, holder=holder_kin
        )
        ceremony = open_ceremony(
            officiant_persona=persona,
            type_key=CeremonyTypeKey.CORONATION,
            honoree_sheets=[honoree_sheet],
            location_profile=self.location,
            title=title,
        )
        return ceremony, honoree_sheet, title

    @tag("regression")
    def test_a_masked_officiant_earns_the_deed_as_the_mask(self) -> None:
        """Regression for #5403. The rite is the deed of the face that led it."""
        ceremony, _honoree_sheet, _title = self._open_coronation()
        mask = PersonaFactory(
            character_sheet=ceremony.officiant.character_sheet,
            persona_type=PersonaType.TEMPORARY,
        )
        ceremony.officiant = mask
        ceremony.save(update_fields=["officiant"])

        finish_ceremony(ceremony=ceremony)

        from world.societies.models import LegendEntry

        deed = LegendEntry.objects.get(title__startswith="Officiated")
        self.assertEqual(deed.persona_id, mask.pk)


class CeremonyFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.factories import RoomProfileFactory

        cls.funeral_type = CeremonyTypeFactory(key=CeremonyTypeKey.FUNERAL, name="Funeral")
        cls.being = WorshippedBeingFactory()
        cls.location = RoomProfileFactory()

    def _open_funeral(self):
        persona, sheet = _persona_with_sheet()
        WorshipDeclaration.objects.create(character_sheet=sheet, public_being=self.being)
        dead = _dead_sheet()
        ceremony = open_ceremony(
            officiant_persona=persona,
            type_key=CeremonyTypeKey.FUNERAL,
            honoree_sheets=[dead],
            location_profile=self.location,
        )
        return ceremony, sheet, dead

    def test_offering_snapshots_item_legend_value(self) -> None:
        from world.items.factories import ItemInstanceFactory
        from world.societies.factories import LegendEntryFactory, LegendSourceTypeFactory

        ceremony, _, _ = self._open_funeral()
        instance = ItemInstanceFactory(template__value=10)
        source_type = LegendSourceTypeFactory()
        sheet = CharacterSheetFactory()
        deed = LegendEntryFactory(
            persona=sheet.primary_persona, source_type=source_type, base_value=75
        )
        instance.legend_deeds.add(deed)

        record_offering(ceremony=ceremony, item_instances=[instance])

        offering = CeremonyOffering.objects.get(ceremony=ceremony)
        self.assertEqual(offering.item_legend_value, 75)

    def test_finish_tallies_honoree_and_officiant_deeds_and_calls_will_seam(self) -> None:
        from world.societies.models import LegendEntry

        ceremony, officiant_sheet, dead = self._open_funeral()
        with mock.patch("world.ceremonies.services.execute_will") as seam:
            finish_ceremony(ceremony=ceremony)
        seam.assert_called_once_with(dead)
        ceremony.refresh_from_db()
        self.assertEqual(ceremony.status, CeremonyStatus.COMPLETED)
        self.assertIsNotNone(ceremony.finished_at)
        honoree = ceremony.honorees.get()
        self.assertGreater(honoree.prestige_awarded, 0)
        self.assertTrue(LegendEntry.objects.filter(persona=dead.primary_persona).exists())
        self.assertTrue(
            LegendEntry.objects.filter(persona=officiant_sheet.primary_persona).exists()
        )

    def test_finish_adds_offering_legend_to_honoree_deed(self) -> None:
        from world.items.factories import ItemInstanceFactory
        from world.societies.factories import LegendEntryFactory, LegendSourceTypeFactory
        from world.societies.models import LegendEntry

        ceremony, _officiant_sheet, dead = self._open_funeral()

        # Offer a legendary item (legend_value=75) alongside a plain item (legend_value=0)
        legendary = ItemInstanceFactory(template__value=10)
        source_type = LegendSourceTypeFactory()
        maker_sheet = CharacterSheetFactory()
        deed = LegendEntryFactory(
            persona=maker_sheet.primary_persona, source_type=source_type, base_value=75
        )
        legendary.legend_deeds.add(deed)
        plain = ItemInstanceFactory(template__value=5)

        record_offering(ceremony=ceremony, item_instances=[legendary, plain])

        with mock.patch("world.ceremonies.services.execute_will"):
            finish_ceremony(ceremony=ceremony)

        # #3463: the ceremony deed is now minted at ZERO — a rite that risked
        # nothing is worth no song. The row survives because a conversion
        # ceremony's deed carries the scandal archetypes that route the #1464
        # fork, so the assertion moves to what the offering actually feeds now:
        # the honoree's PRESTIGE. Offerings still make a funeral grander; they
        # just no longer make the dead legendary.
        honoree_deed = LegendEntry.objects.filter(
            persona=dead.primary_persona,
            source_type__name="Ceremony",
        ).first()
        self.assertIsNotNone(honoree_deed)
        self.assertEqual(honoree_deed.base_value, 0)
        honoree = ceremony.honorees.get(honoree_sheet=dead)
        self.assertGreater(honoree.prestige_awarded, 0)

        # The maker's deed survives — item was destroyed but deed is not.
        self.assertTrue(LegendEntry.objects.filter(pk=deed.pk).exists())
        self.assertEqual(deed.persona, maker_sheet.primary_persona)

    def test_open_funeral_for_finds_only_open_funerals(self) -> None:
        ceremony, _, dead = self._open_funeral()
        self.assertEqual(open_funeral_for(dead), ceremony)
        finish_ceremony(ceremony=ceremony)
        self.assertIsNone(open_funeral_for(dead))


class ConversionFinishTests(TestCase):
    """#2361 — the self-officiated solo route resolves entirely at finish."""

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.factories import RoomProfileFactory

        CeremonyTypeFactory(key=CeremonyTypeKey.CONVERSION, name="Conversion")
        cls.old_being = WorshippedBeingFactory()
        cls.new_being = WorshippedBeingFactory()
        cls.location = RoomProfileFactory()

    def _self_officiated(self, *, with_prior_declaration=True):
        sheet = CharacterSheetFactory()
        if with_prior_declaration:
            WorshipDeclaration.objects.create(character_sheet=sheet, public_being=self.old_being)
        persona = sheet.primary_persona
        ceremony = open_ceremony(
            officiant_persona=persona,
            type_key=CeremonyTypeKey.CONVERSION,
            honoree_sheets=[sheet],
            location_profile=self.location,
            being=self.new_being,
        )
        return ceremony, sheet

    def test_old_secret_row_untouched_by_conversion(self) -> None:
        """Ratified amendment #3 — a mooted secret faith becomes historical, not deleted.

        This is a no-op to PROVE, not build: convert_public_worship only ever
        writes ``public_being``/``public_is_sincere`` — the secret side of the
        declaration is never in its ``update_fields``.
        """
        from world.secrets.factories import SecretFactory

        sheet = CharacterSheetFactory()
        dark_being = WorshippedBeingFactory()
        secret = SecretFactory(subject_sheet=sheet, content="Secretly worships The Hollow Flame")
        declaration = WorshipDeclaration.objects.create(
            character_sheet=sheet,
            public_being=self.old_being,
            secret_being=dark_being,
            secret=secret,
        )
        persona = sheet.primary_persona
        ceremony = open_ceremony(
            officiant_persona=persona,
            type_key=CeremonyTypeKey.CONVERSION,
            honoree_sheets=[sheet],
            location_profile=self.location,
            being=self.new_being,
        )

        finish_ceremony(ceremony=ceremony)

        declaration.refresh_from_db()
        self.assertEqual(declaration.public_being_id, self.new_being.pk)
        self.assertEqual(declaration.secret_being_id, dark_being.pk)
        self.assertEqual(declaration.secret_id, secret.pk)
        secret.refresh_from_db()
        self.assertEqual(secret.content, "Secretly worships The Hollow Flame")
        # Still independently discoverable — untouched by conversion means the
        # normal grant path still works exactly as it always did.
        from world.roster.factories import (
            PlayerDataFactory,
            RosterEntryFactory,
            RosterTenureFactory,
        )
        from world.secrets.services import grant_secret_knowledge, secret_known_to

        knower_entry = RosterEntryFactory()
        RosterTenureFactory(
            roster_entry=knower_entry, player_data=PlayerDataFactory(), player_number=1
        )
        grant_secret_knowledge(roster_entry=knower_entry, secret=secret)
        self.assertTrue(secret_known_to(secret, knower_entry))


class ConversionScandalForkTests(TestCase):
    """#2361 — the deed rides the existing #1464 scandal fork via _mint_ceremony_deed."""

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia_extensions.factories import RoomProfileFactory
        from world.areas.constants import AreaLevel
        from world.areas.factories import AreaFactory
        from world.character_creation.factories import RealmFactory
        from world.seeds.scandal_archetypes import seed_scandal_archetypes
        from world.societies.factories import SocietyFactory

        CeremonyTypeFactory(key=CeremonyTypeKey.CONVERSION, name="Conversion")
        cls.old_being = WorshippedBeingFactory()
        cls.new_being = WorshippedBeingFactory()
        seed_scandal_archetypes()
        cls.realm = RealmFactory()
        # method=5 (extreme Honor) reacts hard to Treacherous Scandal's method_delta=-3.
        cls.honor_bound = SocietyFactory(realm=cls.realm, method=5)
        cls.kingdom = AreaFactory(level=AreaLevel.KINGDOM, realm=cls.realm)
        cls.profile = RoomProfileFactory(area=cls.kingdom, is_public=True)

    def _scene(self):
        from world.scenes.factories import SceneFactory

        return SceneFactory(location=self.profile)

    def test_conversion_away_from_declared_faith_tags_treacherous_scandal(self) -> None:
        from world.societies.models import LegendEntry

        scene = self._scene()
        sheet = CharacterSheetFactory()
        WorshipDeclaration.objects.create(character_sheet=sheet, public_being=self.old_being)
        persona = sheet.primary_persona
        ceremony = open_ceremony(
            officiant_persona=persona,
            type_key=CeremonyTypeKey.CONVERSION,
            honoree_sheets=[sheet],
            location_profile=self.profile,
            being=self.new_being,
            scene=scene,
        )

        finish_ceremony(ceremony=ceremony)

        entry = LegendEntry.objects.get(persona=persona, title__startswith="Converted to")
        self.assertEqual({a.name for a in entry.archetypes.all()}, {"Treacherous Scandal"})
        self.assertIn(self.honor_bound, entry.societies_aware.all())

    def test_first_declaration_carries_no_archetype_and_skips_scandal_fork(self) -> None:
        from world.societies.models import LegendEntry

        scene = self._scene()
        sheet = CharacterSheetFactory()  # no prior declaration
        persona = sheet.primary_persona
        ceremony = open_ceremony(
            officiant_persona=persona,
            type_key=CeremonyTypeKey.CONVERSION,
            honoree_sheets=[sheet],
            location_profile=self.profile,
            being=self.new_being,
            scene=scene,
        )

        finish_ceremony(ceremony=ceremony)

        entry = LegendEntry.objects.get(persona=persona, title__startswith="Converted to")
        self.assertEqual(entry.archetypes.count(), 0)
        self.assertEqual(entry.societies_aware.count(), 0)

"""Who is told a cast's perks, and what telling nobody costs (#5403)."""

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.magic.constants import TargetKind
from world.magic.factories import (
    ResonanceFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models.perks import ThreadPerkShown
from world.magic.services.cast_observation import CastAudience
from world.magic.services.perk_casts import tell_perk_sights_of_cast
from world.scenes.models import Interaction

PERK_TEXT = "<held sight>"


class PerkSightLineTests(TestCase):
    def setUp(self) -> None:
        self.room = ObjectDBFactory(
            db_key="<yard>", db_typeclass_path="typeclasses.rooms.Room", nohome=True
        )
        self.caster = self._sheet_in_room()
        self.technique = TechniqueFactory()
        thread = ThreadFactory(
            owner=self.caster,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=self.technique,
            level=10,
        )
        self.holding = ThreadPerkHoldingFactory(
            thread=thread, perk=ThreadPerkFactory(sight_text=PERK_TEXT)
        )

    def _sheet_in_room(self):
        sheet = CharacterSheetFactory()
        sheet.character.location = self.room
        sheet.character.save()
        return sheet

    def _reader(self):
        sheet = self._sheet_in_room()
        ConditionInstanceFactory(
            target=sheet.character, condition=ConditionTemplateFactory(sight_reads_perks=True)
        )
        return sheet

    def _switch_on(self) -> None:
        ThreadPerkShown.objects.create(holding=self.holding, persona=self.caster.primary_persona)

    def _cast(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            tell_perk_sights_of_cast(
                caster_persona=self.caster.primary_persona,
                technique=self.technique,
                audience=CastAudience(concealed=False, full=[], vague=[], effect_only=[]),
                location=self.room,
                scene=None,
            )

    def _told(self) -> set:
        return {
            receiver.persona
            for line in Interaction.objects.filter(content__contains=PERK_TEXT)
            for receiver in line.receivers.all()
        }

    def _queries_of_a_cast(self) -> str:
        with CaptureQueriesContext(connection) as ctx:
            self._cast()
        return "\n".join(query["sql"] for query in ctx.captured_queries).lower()

    @tag("regression")
    def test_a_sleeper_who_hears_no_room_lines_is_told_nothing(self) -> None:
        """Regression for #5403. Only a viewer who perceives the cast reads its perks."""
        self._switch_on()
        awake = self._reader()
        asleep = self._reader()
        ConditionInstanceFactory(
            target=asleep.character,
            condition=ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME),
        )

        self._cast()

        self.assertEqual(self._told(), {awake.primary_persona})

    @tag("regression")
    def test_with_no_sight_in_the_room_no_perk_line_is_built(self) -> None:
        """Regression for #5403. Nobody can read the perks, so they are not read."""
        self._switch_on()
        self._sheet_in_room()

        sql = self._queries_of_a_cast()

        self.assertNotIn("threadperkshown", sql)
        self.assertNotIn("personatraitdescriptor", sql)

    @tag("regression")
    def test_with_no_perk_switched_on_the_face_is_not_read(self) -> None:
        """Regression for #5403. The face is read only to fill a line that will be told."""
        self._reader()

        sql = self._queries_of_a_cast()

        self.assertIn("threadperkshown", sql)
        self.assertNotIn("personatraitdescriptor", sql)

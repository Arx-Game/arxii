"""``LookAction`` with a cast sight up, across the cast seam and the look reader (#5403).

The expected readings are the spec's: a character reads all of herself and staff read all of
anyone. Such a look still shows what the sight reads, such as an aura. No look uses a sight
up: it lasts as long as its condition (#5423).
"""

from decimal import Decimal

from django.test import TestCase, tag
from evennia import create_object

from actions.definitions.perception import LookAction
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.sight import sight_values
from world.magic.factories import (
    CharacterAuraFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.condition_application import apply_technique_conditions
from world.roster.factories import RosterTenureFactory


class LookWithACastSightTests(TestCase):
    def setUp(self) -> None:
        self.room = create_object("typeclasses.rooms.Room", key="<room>", nohome=True)
        self.viewer = self._sheet_in_the_room()
        self.target = self._sheet_in_the_room()
        sight = ConditionTemplateFactory(
            name="<placeholder aura sight>",
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=2,
            sight_reads_aura=True,
        )
        technique = TechniqueFactory()
        TechniqueAppliedConditionFactory(
            technique=technique, condition=sight, target_kind=ConditionTargetKind.SELF
        )
        apply_technique_conditions(
            technique=technique,
            success_level=2,
            effective_power=1,
            targets_by_kind={ConditionTargetKind.SELF: [self.viewer.character]},
            source_character=self.viewer.character,
        )

    def _sheet_in_the_room(self):
        sheet = CharacterSheetFactory()
        sheet.character.location = self.room
        sheet.character.save()
        CharacterAuraFactory(
            character=sheet,
            celestial=Decimal(0),
            primal=Decimal("75.00"),
            abyssal=Decimal("25.00"),
        )
        return sheet

    def _look(self, target) -> str:
        """Look at ``target``; return the affinity words the look read, blank for none."""
        result = LookAction().run(self.viewer.character, target=target.character)
        self.assertTrue(result.success, result.message)
        aura = result.data["character_look"]["aura"]
        return aura["words"] if aura else ""

    @tag("regression")
    def test_a_look_at_yourself_reads_the_sight_and_leaves_it_up(self) -> None:
        """Regression for #5403. The sight shows her own aura and is not used up."""
        self.assertEqual(self._look(self.viewer), "Primal (most), Abyssal (a fifth).")

        self.assertGreater(sight_values(self.viewer).aura_sight, 0)

        self._look(self.target)
        self.assertGreater(sight_values(self.viewer).aura_sight, 0)

    @tag("regression")
    def test_a_staff_look_reads_the_sight_and_leaves_it_up(self) -> None:
        """Regression for #5403. A staff look shows the aura and does not use the sight up."""
        tenure = RosterTenureFactory(roster_entry__character_sheet=self.viewer)
        account = tenure.player_data.account
        account.is_staff = True
        account.save(update_fields=["is_staff"])

        self.assertEqual(self._look(self.target), "Primal (most), Abyssal (a fifth).")

        self.assertGreater(sight_values(self.viewer).aura_sight, 0)

"""Journeys for choosing a fighting style after creation (#6214).

Wren has just entered the game with no fighting style. She reads the list the character sheet
opens (``GET /api/covenants/combat-styles/``), picks a style from the sheet (the web dispatch)
or by typing ``fightingstyle <style>``, and changes her mind.

Expected values come from the owner's ruling (2027-01-01): a style is chosen before a vow, the
list says which vows each pairs with, a player may "freely change it for a while", and the
first style's skill depends on how much training a character's distinctions gave.
Level 2 as the end of "a while" is the owner's too; the size of the start is the builder's.
"""

from __future__ import annotations

from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework import status

from integration_tests.harness import JourneyCase
from world.battles.factories import (
    BattleFactory,
    BattleParticipantFactory,
    BattleSideFactory,
)
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import ParticipantStatus
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.covenants.constants import CovenantType
from world.covenants.factories import (
    CombatStyleFactory,
    CombatStyleGearFactory,
    CovenantFactory,
    CovenantRoleFactory,
    CovenantRoleTechniqueSpecialtyFactory,
    engage_vow_with_thread,
)
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
)
from world.items.constants import GearArchetype
from world.magic.constants import TechniqueFunction
from world.magic.factories import TraditionFactory
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.missions.constants import ExternalAct, OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.scenes.constants import RoundStatus
from world.skills.factories import MagicSkillFactory
from world.skills.services import set_skill_trait, skill_rating
from world.traits.models import TraitChangeSource

STYLES_URL = "/api/covenants/combat-styles/"
CHOOSE = "choose_fighting_style"
IN_A_FIGHT = "You can choose a fighting style only outside a fight."
SETTLED = "You can change your fighting style only before level 2."


class _TheYard(JourneyCase):
    """Two styles: The Daring Dance pairs with Quicksilver, The Iron Mask with Bulwark."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Practice Yard")
        self.wren = self.make_player("Wren", room=self.room)
        self.quicksilver = CovenantRoleFactory(name="Quicksilver")
        self.bulwark = CovenantRoleFactory(name="Bulwark")
        self.dance = CombatStyleFactory(name="The Daring Dance")
        self.mask = CombatStyleFactory(name="The Iron Mask")
        CombatStyleGearFactory(style=self.dance, gear_archetype=GearArchetype.LIGHT_ARMOR)
        self.dance.compatible_roles.add(self.quicksilver)
        self.mask.compatible_roles.add(self.bulwark)
        # Another school teaches the Mask; Wren belongs to none.
        self.mask.taught_by.add(TraditionFactory(name="The Masked School"))

    def pick(self, style) -> str:
        """What the sheet's button sends, and the line that comes back."""
        return self.web(self.wren, CHOOSE, style_id=style.pk).detail.message

    def style(self):
        sheet = self.wren.sheet_data
        sheet.refresh_from_db()
        return sheet.combat_style

    def vow(self, role) -> dict:
        return {"id": role.pk, "name": role.name}

    def shown_skill(self, who) -> int:
        """The style skill on the player's own sheet."""
        sheet = self.api(self.account_of(who)).get(f"/api/character-sheets/{who.pk}/")
        return sheet.json()["combat_style"]["skill_value"]

    def reach_level(self, level: int) -> None:
        sheet = self.wren.sheet_data
        CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
        sheet.invalidate_class_level_cache()


class ChoosingAFightingStyle(_TheYard):
    def test_the_list_names_the_vows_each_style_works_with(self) -> None:
        response = self.api(self.account_of(self.wren)).get(STYLES_URL)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        rows = {row["name"]: row for row in response.json()}
        self.assertEqual(rows["The Daring Dance"]["vows"], [self.vow(self.quicksilver)])
        self.assertEqual(rows["The Iron Mask"]["vows"], [self.vow(self.bulwark)])
        self.assertEqual(
            rows["The Daring Dance"]["armor_kinds"],
            [{"value": GearArchetype.LIGHT_ARMOR, "label": "Light Armor"}],
        )

        told = self.telnet(self.wren, "fightingstyle")
        self.assertIn("The Daring Dance. Vows: Quicksilver.", told)
        self.assertIn("The Iron Mask. Vows: Bulwark.", told)

    def test_a_vow_opens_with_what_it_strengthens_and_one_read_serves_them_all(self) -> None:
        CovenantRoleTechniqueSpecialtyFactory(
            covenant_role=self.quicksilver, function=TechniqueFunction.CHARM
        )
        client = self.api(self.account_of(self.wren))

        with CaptureQueriesContext(connection) as queries:
            response = client.get("/api/covenants/roles/")

        shown = {row["name"]: row["technique_specialties"] for row in response.json()}
        self.assertEqual([row["function_display"] for row in shown["Quicksilver"]], ["Charm"])
        self.assertEqual(shown["Bulwark"], [])
        reads = [query for query in queries if "techniquespecialty" in query["sql"]]
        self.assertEqual(len(reads), 1)

    def test_she_picks_any_style_and_changes_it_freely(self) -> None:
        self.assertEqual(self.pick(self.dance), "Fighting style set to The Daring Dance.")
        self.assertEqual(self.style(), self.dance)

        self.assertIn(
            "Fighting style set to The Iron Mask.",
            self.telnet(self.wren, "fightingstyle the iron mask"),
        )
        self.assertEqual(self.style(), self.mask)
        self.assertIn("The Iron Mask (yours).", self.telnet(self.wren, "fightingstyle"))

        self.pick(self.dance)
        self.assertEqual(self.style(), self.dance)

        self.assertIn("not found", self.telnet(self.wren, "fightingstyle The Glass Waltz"))
        self.assertEqual(self.style(), self.dance)

    def test_the_first_style_starts_at_her_training_and_the_skill_follows_a_change(self) -> None:
        """The owner: her training distinctions set the start; only extra styles are at 0."""
        for style in (self.dance, self.mask):
            style.skill = MagicSkillFactory(name=style.name)
            style.save()
        schooled = DistinctionFactory(name="Schooled", max_rank=2)
        DistinctionEffectFactory(
            distinction=schooled,
            target=ModifierTargetFactory(
                name="magic_training_points",
                category=ModifierCategoryFactory(name="character_creation"),
            ),
            value_per_rank=20,
        )

        # A start of 10, half the training points on top, and no more than creation allows.
        for name, rank, expected in (("Ilse", 0, 10), ("Maren", 1, 20), ("Odile", 2, 30)):
            with self.subTest(rank=rank):
                who = self.make_player(name, room=self.room)
                if rank:
                    CharacterDistinctionFactory(
                        character=who.sheet_data, distinction=schooled, rank=rank
                    )
                self.web(who, CHOOSE, style_id=self.dance.pk)
                self.assertEqual(self.shown_skill(who), expected)
                self.assertEqual(skill_rating(who.sheet_data, self.mask.skill), 0)

                self.telnet(who, "fightingstyle The Iron Mask")
                self.assertEqual(self.shown_skill(who), expected)
                self.assertEqual(skill_rating(who.sheet_data, self.dance.skill), 0)

        # What she learned in the other style is traded, not lost.
        set_skill_trait(who.sheet_data, self.dance.skill, 12, TraitChangeSource.GM_GRANT)
        self.web(who, CHOOSE, style_id=self.dance.pk)
        self.assertEqual(self.shown_skill(who), 30)
        self.assertEqual(skill_rating(who.sheet_data, self.mask.skill), 12)

    def test_the_choice_settles_at_level_two_but_a_first_pick_stays_open(self) -> None:
        self.reach_level(2)

        self.pick(self.dance)
        self.assertEqual(self.style(), self.dance)

        self.assertEqual(self.pick(self.mask), SETTLED)
        self.assertEqual(self.style(), self.dance)

    def test_nothing_changes_in_a_fight(self) -> None:
        fight = CombatEncounterFactory(room=self.room, status=RoundStatus.DECLARING)
        CombatParticipantFactory(
            encounter=fight, character_sheet=self.wren.sheet_data, status=ParticipantStatus.ACTIVE
        )

        self.assertIn(IN_A_FIGHT, self.telnet(self.wren, "fightingstyle The Daring Dance"))
        self.assertIsNone(self.style())

        sheet = self.wren.sheet_data
        sheet.combat_style = self.dance
        sheet.save(update_fields=["combat_style"])
        self.assertEqual(self.pick(self.mask), IN_A_FIGHT)
        self.assertEqual(self.style(), self.dance)

    def test_nothing_changes_in_a_battle(self) -> None:
        battle = BattleFactory()
        BattleParticipantFactory(
            battle=battle,
            side=BattleSideFactory(battle=battle),
            character_sheet=self.wren.sheet_data,
        )

        self.assertEqual(self.pick(self.dance), IN_A_FIGHT)
        self.assertIsNone(self.style())

    def test_a_lit_vow_goes_out_when_the_new_style_does_not_work_with_it(self) -> None:
        self.pick(self.dance)
        vow = engage_vow_with_thread(
            self.wren.sheet_data,
            self.quicksilver,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE),
            thread_level=10,
        )

        self.pick(self.mask)

        vow.refresh_from_db()
        self.assertFalse(vow.engaged)


class AMissionWaitsForAStyle(_TheYard):
    """The shape of the seeded tutorial step: one act, then the next step."""

    def setUp(self) -> None:
        super().setUp()
        self.template = MissionTemplateFactory(name="A Way to Fight")
        self.step = MissionNodeFactory(template=self.template, key="choose", is_entry=True)
        self.after = MissionNodeFactory(template=self.template, key="after")
        MissionOptionFactory(
            node=self.step,
            order=0,
            option_kind=OptionKind.EXTERNAL_ACT,
            source_kind=OptionSource.AUTHORED,
            required_act=ExternalAct.STYLE_CHOSEN,
            authored_ic_framing="You have a way to fight.",
            branch_target=self.after,
        ).full_clean()

    def test_it_moves_on_when_she_picks_one(self) -> None:
        mission = staff_assign_mission(self.template, self.wren)
        self.assertEqual(mission.current_node, self.step)

        self.pick(self.dance)

        mission.refresh_from_db()
        self.assertEqual(mission.current_node, self.after)

    def test_she_passes_it_at_once_with_a_style_from_creation(self) -> None:
        self.pick(self.dance)

        mission = staff_assign_mission(self.template, self.wren)

        mission.refresh_from_db()
        self.assertEqual(mission.current_node, self.after)

"""Journeys for the lines the game itself tells a room (#5759, #5859).

A finished line can hold a name, an item, an outfit or a sentence that a person wrote. A brace
or a dollar sign in it is an ordinary character: the room reads the line whole, with the name
as it was given. Most names here hold ``{caller}`` or ``$You()``, which a template would fill
in. A marker it does not know stays as text even where the line forgot to escape it.

One player action per kind of line: a servant sent for an outfit, a guard's challenge, a
portal, a piece of clothing shown and covered, a line of the Narrator's and a declaration of
stakes. The rule is the issue's; the sentences are the game's own.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import tag

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_keeping_a_house_journeys import exit_between
from integration_tests.test_sharing_a_story_journeys import _TwoTables
from world.areas.factories import AreaFactory
from world.checks.factories import CheckTypeFactory
from world.conditions.constants import Allegiance
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    OutfitFactory,
    TemplateSlotFactory,
)
from world.locations.constants import LocationRole
from world.locations.factories import LocationTenancyFactory
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    PortalAnchorFactory,
    PortalAnchorKindFactory,
    TechniqueFactory,
)
from world.npc_services.factories import FunctionaryFactory
from world.npc_services.models import AssignmentRole, NPCAssignment, NPCSourceType
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.factories import SceneFactory
from world.scenes.models import Scene
from world.societies.constants import StakeSeverity
from world.stories.factories import EpisodeSceneFactory, StakeFactory


@tag("regression")
class TheGameNamesWhatSomebodyNamed(JourneyCase):
    """Ysmay lives at the Lantern, with a yard to the north; Hobb is beside her."""

    def setUp(self) -> None:
        super().setUp()
        area = AreaFactory()
        self.lantern, self.yard = self.make_room("The Lantern"), self.make_room("The Yard")
        self.lantern_profile = RoomProfileFactory(objectdb=self.lantern, area=area)
        self.yard_profile = RoomProfileFactory(objectdb=self.yard, area=area)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.watch(self.ysmay, self.hobb)

    def post(self, role: AssignmentRole, room, name: str) -> None:
        """An NPC called *name* serves in *room* as *role*."""
        NPCAssignment.objects.create(
            source_type=NPCSourceType.FUNCTIONARY,
            functionary=FunctionaryFactory(room=room, name_override=name),
            room=room,
            assignment_role=role,
            assigned_by=self.hobb.sheet_data.primary_persona,
        )

    def test_a_servant_and_the_outfit_they_fetch(self) -> None:
        """Regression for #5759. Ysmay calls for an outfit whose wardrobe is in another room."""
        LocationTenancyFactory(
            room_profile=self.lantern_profile,
            tenant_persona=self.ysmay.sheet_data.primary_persona,
            kind=LocationRole.TENANT,
        )
        self.post(AssignmentRole.SERVANT, self.lantern_profile, "Corin {caller} the $Quick")
        wardrobe = ItemInstanceFactory(
            game_object=ObjectDBFactory(db_key="wardrobe", location=self.yard),
            holder_character_sheet=self.ysmay.sheet_data,
        )
        OutfitFactory(
            name="Court {Attire} for $You()",
            character_sheet=self.ysmay.sheet_data,
            wardrobe=wardrobe,
        )
        with patch("world.npc_services.servant_fetch.delay") as errand:
            self.telnet(self.ysmay, "wear outfit Court {Attire} for $You()")
        self.assertTold(
            self.hobb,
            "Corin {caller} the $Quick bows and departs to fetch your Court {Attire} for $You().",
        )
        _seconds, come_back, *args = errand.call_args.args
        come_back(*args)
        self.assertTold(
            self.hobb,
            "Corin {caller} the $Quick returns with your Court {Attire} for $You() "
            "and helps you change.",
        )

    def test_a_guard_who_challenges_her(self) -> None:
        """Regression for #5759. Ysmay walks into a yard where she has no standing."""
        exit_between("north", self.lantern, self.yard)
        self.hobb.move_to(self.yard, quiet=True)
        self.post(AssignmentRole.GUARD, self.yard_profile, "Bran {caller} the $You()")
        self.telnet(self.ysmay, "north")
        self.assertEqual(self.ysmay.location, self.yard)
        self.assertTold(self.hobb, "Bran {caller} the $You() calls out: 'Halt! Who goes there?'")

    def test_a_portal_she_steps_through(self) -> None:
        """Regression for #5759. The mirrors at both ends were named by the people who own them."""
        kind = PortalAnchorKindFactory(name="Mirror")
        PortalAnchorFactory(
            room_profile=self.lantern_profile, kind=kind, name="a {caller} $You() mirror"
        )
        PortalAnchorFactory(room_profile=self.yard_profile, kind=kind, name="a { of black glass")
        CharacterAnimaFactory(character=self.ysmay.sheet_data, current=10, maximum=10)
        CharacterTechniqueFactory(
            character=self.ysmay.sheet_data, technique=TechniqueFactory(travel_anchor_kind=kind)
        )
        tobin = self.make_player("Tobin", room=self.yard)
        self.watch(tobin)
        result = self.web(self.ysmay, "travel_to", target=self.yard.pk).detail
        self.assertTrue(result.success, result.message)
        self.assertTold(self.hobb, "Ysmay steps into a {caller} $You() mirror.")
        self.assertTold(tobin, "Ysmay steps out of a { of black glass.")

    def test_a_shirt_she_shows_and_covers(self) -> None:
        """Regression for #5759. Ysmay opens her coat over a shirt with a name of its own."""
        for name, layer in (
            ("Shirt of {caller} $You()", EquipmentLayer.BASE),
            ("Coat", EquipmentLayer.OUTER),
        ):
            piece = ItemInstanceFactory(
                custom_name=name,
                game_object=ObjectDBFactory(db_key=name, location=self.ysmay),
                holder_character_sheet=self.ysmay.sheet_data,
            )
            TemplateSlotFactory(
                template=piece.template, body_region=BodyRegion.TORSO, equipment_layer=layer
            )
            EquippedItemFactory(
                character=self.ysmay.sheet_data,
                item_instance=piece,
                body_region=BodyRegion.TORSO,
                equipment_layer=layer,
            )
        self.telnet(self.ysmay, "show Shirt of {caller} $You()")
        self.assertTold(self.hobb, "outer layers, revealing Shirt of {caller} $You().")
        self.telnet(self.ysmay, "cover Shirt of {caller} $You()")
        self.assertTold(self.hobb, "outer layers over Shirt of {caller} $You().")

    def test_a_line_of_the_narrators(self) -> None:
        """Regression for #5759. Ysmay sends away somebody she has won over."""
        SceneFactory(room=self.lantern)
        tam = self.make_player("Tam {caller} the $You()", room=self.lantern)
        tam.sheet_data.roster_entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))
        ConditionInstanceFactory(
            target=tam,
            condition=ConditionTemplateFactory(
                name="Won Over",
                sets_allegiance=Allegiance.ALLY_OF_CASTER,
                allegiance_break_check_type=CheckTypeFactory(name="Won Over Break"),
            ),
            source_character=self.ysmay,
            severity=4,
        )
        self.telnet(self.ysmay, "sway dismiss Tam {caller} the $You()")
        self.assertShownRow(self.hobb, "Tam {caller} the $You() leaves at Ysmay's word.")


@tag("regression")
class TheStakesAreReadAsWritten(_TwoTables):
    def test_a_declaration_of_stakes(self) -> None:
        """Regression for #5759. Ravenna declares a stake whose words hold a brace."""
        wager = "The {old} healer may owe $You() and {"
        StakeFactory(beat=self.beat, severity=StakeSeverity.DIRE, player_summary=wager)
        self.telnet(self.ravenna, "scene start The Knock")
        self.telnet(self.ysmay, "say I am listening.")
        EpisodeSceneFactory(episode=self.episode, scene=Scene.objects.get(name="The Knock"))
        result = self.web(self.ravenna, "declare_stakes", beat_id=self.beat.pk).detail
        self.assertTrue(result.success, result.message)
        self.assertTold(self.ysmay, f"Dire: {wager}")

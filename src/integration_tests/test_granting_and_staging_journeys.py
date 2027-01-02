"""Journeys for the commands ledger (#3657, tranche 15): the GM grants and staging group,
the mission party and the house's domains. A GM dresses a room with a position
blueprint and awards a distinction; a mission holder invites a companion; a wronged
character answers a secret; a house leader runs a domain. Each types what the person
types through the real command handler and asserts what they were told and what the
rows now hold."""

from __future__ import annotations

from django.test import override_settings, tag

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.factories import AreaFactory
from world.areas.positioning.factories import PositionBlueprintFactory
from world.areas.positioning.models import ObjectPosition, Position
from world.areas.positioning.services import add_blueprint_position, place_in_position
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import CharacterDistinction, SheetUpdateRequest
from world.distinctions.types import DistinctionOrigin, SheetUpdateRequestStatus
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.missions.models import MissionInvite, MissionParticipant
from world.missions.services.run import staff_assign_mission
from world.progression.models.rewards import ExperiencePointsData
from world.projects.constants import ProjectKind
from world.projects.models import Project
from world.relationships.factories import GrievanceOptionFactory
from world.relationships.models import CharacterRelationship
from world.roster.models import RosterEntry
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.secrets.factories import SecretFactory, SecretVictimFactory
from world.secrets.services import grant_secret_knowledge
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.models import DomainHolding, HoldingKind, HouseStature, StatureBand
from world.societies.houses.services import create_domain
from world.societies.models import OrganizationOffice
from world.traits.constants import TraitCategory, TraitType
from world.traits.factories import TraitFactory, ensure_level_ladder
from world.vitals.seeds import ensure_foundational_capabilities


def staff(case: JourneyCase, character) -> None:
    """Make ``character``'s account staff, the way a staffer's is."""
    account = case.account_of(character)
    account.is_staff = True
    account.save(update_fields=["is_staff"])


def gm(case: JourneyCase, character, level: str) -> None:
    """Give ``character``'s account GM trust at ``level``."""
    GMProfileFactory(account=case.account_of(character), level=level)


def entry_of(character) -> RosterEntry:
    """The roster entry ``make_player`` gave ``character``."""
    return RosterEntry.objects.get(character_sheet_id=character.pk)


def fund_xp(case: JourneyCase, character, amount: int) -> ExperiencePointsData:
    """Give ``character``'s account ``amount`` XP to spend."""
    return ExperiencePointsData.objects.create(
        account=case.account_of(character), total_earned=amount, total_spent=0
    )


def xp_spent(case: JourneyCase, character) -> int:
    tracker = ExperiencePointsData.objects.get(account=case.account_of(character))
    tracker.refresh_from_db()
    return tracker.total_spent


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Movement capability is sample-seeded
class SettingTheStage(JourneyCase):
    """Hobb, newly approved as a GM, stages the solar with a position blueprint;
    Ysmay, a player, may only read the room; Marrow is staff."""

    def setUp(self) -> None:
        super().setUp()
        self.solar = self.make_room("The Solar")
        self.ysmay = self.make_player("Ysmay", room=self.solar)
        self.hobb = self.make_player("Hobb", room=self.solar)
        self.marrow = self.make_player("Marrow", room=self.make_room("The Gallery"))
        gm(self, self.hobb, GMLevel.STARTING)
        staff(self, self.marrow)
        ensure_foundational_capabilities()  # taking a position asks whether one can move
        ensure_level_ladder()  # and a capability is read as a level on the check ladder
        self.lone_dais = PositionBlueprintFactory(name="Lone Dais")
        add_blueprint_position(self.lone_dais, "Center", description="The centre")
        self.tight_alley = PositionBlueprintFactory(name="Tight Alley")
        add_blueprint_position(self.tight_alley, "Alley", description="A narrow passage")

    def test_a_starting_gm_stages_the_room_and_restages_it(self) -> None:
        self.assertIn(
            "No positions are set in this room yet.", self.telnet(self.hobb, "stage positions")
        )
        told = self.telnet(self.hobb, "stage positions list")
        self.assertIn("Position blueprints:", told)
        self.assertIn(f"  {self.lone_dais.pk}: Lone Dais", told)
        self.assertIn(f"  {self.tight_alley.pk}: Tight Alley", told)
        self.assertIn(
            "stage positions[/replace] <blueprint>",
            self.telnet(self.hobb, "stage positions/replace"),
        )
        self.assertIn(
            "'Grand Hall' not found.",
            self.telnet(self.hobb, "stage positions Grand Hall"),
        )
        self.assertIn("GM trust required.", self.telnet(self.ysmay, "stage positions Lone Dais"))
        self.assertFalse(Position.objects.filter(room=self.solar).exists())

        self.assertIn(
            "You set the stage with Lone Dais: Center.",
            self.telnet(self.hobb, "stage positions Lone Dais"),
        )
        self.assertEqual(
            list(Position.objects.filter(room=self.solar).values_list("name", flat=True)),
            ["Center"],
        )
        told = self.telnet(self.hobb, "stage positions")
        self.assertIn("Positions here:", told)
        self.assertIn("  Center", told)

        # A second staging needs the switch; a staged room is not silently doubled.
        self.assertIn(
            "This room is already staged.", self.telnet(self.hobb, "stage positions Tight Alley")
        )
        self.assertIn(
            "You set the stage with Tight Alley: Alley.",
            self.telnet(self.hobb, "stage positions/replace Tight Alley"),
        )
        self.assertEqual(
            list(Position.objects.filter(room=self.solar).values_list("name", flat=True)),
            ["Alley"],
        )

        # Someone standing on the stage keeps it from being struck.
        self.telnet(self.ysmay, "position Alley")
        self.assertTrue(ObjectPosition.objects.filter(position__room=self.solar).exists())
        self.assertIn(
            "Cannot restage an occupied room.",
            self.telnet(self.hobb, f"stage positions/replace {self.lone_dais.pk}"),
        )
        self.assertTrue(Position.objects.filter(room=self.solar, name="Alley").exists())

    def test_the_positions_list_names_each_occupant_as_the_viewer_sees_her(self) -> None:
        """An occupant is named by the face she wears, and one the viewer cannot perceive is a
        nameless someone: the list never prints a real name (#5350, on the web as on telnet)."""
        self.telnet(self.hobb, "stage positions Lone Dais")
        center = Position.objects.get(room=self.solar, name="Center")
        sheet = self.ysmay.sheet_data
        sheet.active_persona = PersonaFactory(
            character_sheet=sheet, persona_type=PersonaType.TEMPORARY, name="A Veiled Stranger"
        )
        sheet.save()
        place_in_position(self.ysmay, center)

        told = self.telnet(self.hobb, "position")
        self.assertIn("A Veiled Stranger", told)
        self.assertNotIn("Ysmay", told)

        ConditionInstanceFactory(
            target=self.ysmay,
            condition=ConditionTemplateFactory(
                name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
            ),
        )
        told = self.telnet(self.hobb, "position")
        self.assertIn("someone", told)
        self.assertNotIn("Ysmay", told)
        self.assertNotIn("A Veiled Stranger", told)

    def test_staff_stage_by_id_and_the_hub_names_the_room_default(self) -> None:
        self.assertIn(
            "You set the stage with Lone Dais: Center.",
            self.telnet(self.marrow, f"stage positions {self.lone_dais.pk}"),
        )
        self.assertTrue(Position.objects.filter(room=self.marrow.location, name="Center").exists())

        RoomProfileFactory(objectdb=self.solar, default_blueprint=self.tight_alley)
        told = self.telnet(self.ysmay, "stage positions")
        self.assertIn("No positions are set in this room yet.", told)
        self.assertIn(f"Default blueprint here: Tight Alley (pk {self.tight_alley.pk})", told)


class RewardingAPlayer(JourneyCase):
    """Ravenna, a GM, rewards Ysmay, who stands in the same room."""

    @tag("regression")
    def test_the_player_hears_of_each_award(self) -> None:
        """Regression for #6284. An award changed the character and told the player nothing."""
        hall = self.make_room("The Long Hall")
        ravenna = self.make_player("Ravenna", room=hall)
        ysmay = self.make_player("Ysmay", room=hall)
        gm(self, ravenna, GMLevel.SENIOR)
        TraitFactory(name="Poise", trait_type=TraitType.SKILL, category=TraitCategory.SOCIAL)
        TraitFactory(name="Grit", trait_type=TraitType.STAT, category=TraitCategory.PHYSICAL)
        OrganizationFactory(name="The Lamplighters")
        self.connect_telnet(ysmay)
        self.watch(ysmay)
        scene = SceneFactory(room=hall, is_active=True)
        SceneParticipationFactory(
            scene=scene, account=self.account_of(ravenna), is_gm=True, is_owner=True
        )
        self.assertIn(
            "Awarded 5 XP to Ysmay.",
            self.telnet(ravenna, "gm award Ysmay xp=5 reason=You held the bridge."),
        )
        self.assertTold(ysmay, "You receive 5 XP. You held the bridge.")
        for typed, told in (
            ("dev=Poise amount=2 reason=Well held.", "2 development points in Poise. Well held."),
            ("stat=Grit reason=You endured.", "a point of Grit. You endured."),
            (
                "hare=The Lamplighters reason=A debt.",
                "a Golden Hare from The Lamplighters. A debt.",
            ),
        ):
            self.telnet(ravenna, f"gm award Ysmay {typed}")
            self.assertTold(ysmay, f"You receive {told}")
        self.assertIn("Ysmay is already here.", self.telnet(ravenna, "gm summon Ysmay"))


class AwardingADistinction(JourneyCase):
    """Ravenna, a Junior GM, awards Ysmay a distinction for a story beat and takes a
    curse off her; Hobb, a Starting GM, and Ysmay herself may not; Marrow is staff."""

    def setUp(self) -> None:
        super().setUp()
        self.solar = self.make_room("The Solar")
        self.ysmay = self.make_player("Ysmay", room=self.solar)
        self.hobb = self.make_player("Hobb", room=self.solar)
        self.ravenna = self.make_player("Ravenna", room=self.solar)
        self.marrow = self.make_player("Marrow", room=self.solar)
        gm(self, self.ravenna, GMLevel.JUNIOR)
        gm(self, self.hobb, GMLevel.STARTING)
        staff(self, self.marrow)
        fund_xp(self, self.ysmay, 100)
        fund_xp(self, self.hobb, 0)
        self.silver_tongue = DistinctionFactory(
            name="Silver Tongue", slug="silver-tongue", cost_per_rank=10, max_rank=3
        )
        self.cursed = DistinctionFactory(
            name="Cursed", slug="cursed", cost_per_rank=-50, max_rank=1
        )
        DistinctionFactory(name="Retired", slug="retired", is_active=False)

    def held(self, character, distinction) -> CharacterDistinction | None:
        return CharacterDistinction.objects.filter(
            character=character.sheet_data, distinction=distinction
        ).first()

    def test_a_junior_gm_awards_a_distinction_and_ranks_it_up(self) -> None:
        self.assertIn(
            "GM trust required.", self.telnet(self.ysmay, "gm grant distinction Hobb=silver-tongue")
        )
        self.assertIn(
            "Requires Junior GM or higher.",
            self.telnet(self.hobb, "gm grant distinction Ysmay=silver-tongue"),
        )
        self.assertIn(
            "gm grant distinction[/remove] <target>=<distinction> [rank=<number>]",
            self.telnet(self.ravenna, "gm grant distinction Ysmay"),
        )
        self.assertIn(
            "'rank' must be a whole number of 1 or more.",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=silver-tongue rank=lots"),
        )
        self.assertIn(
            "'rank' must be a whole number of 1 or more.",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=silver-tongue rank=0"),
        )
        self.assertIn(
            "Silver Tongue has a maximum rank of 3.",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=silver-tongue rank=9"),
        )
        self.assertIn(
            "'golden-tongue' not found.",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=golden-tongue"),
        )
        self.assertIn(
            "'retired' not found.",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=retired"),
        )
        self.assertIn(
            "'Nobody' not found.",
            self.telnet(self.ravenna, "gm grant distinction Nobody=silver-tongue"),
        )
        self.assertIn(
            "'The Solar' not found.",
            self.telnet(self.ravenna, "gm grant distinction The Solar=silver-tongue"),
        )
        self.assertFalse(
            CharacterDistinction.objects.filter(character=self.ysmay.sheet_data).exists()
        )

        self.assertIn(
            "Awarded 'Silver Tongue' (rank 1) to Ysmay.",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=silver-tongue"),
        )
        held = self.held(self.ysmay, self.silver_tongue)
        self.assertEqual((held.rank, held.origin), (1, DistinctionOrigin.GM_AWARD))
        self.assertEqual(xp_spent(self, self.ysmay), 10)

        # A second award ranks the held distinction up; the typed rank is checked against
        # the ceiling and then each award advances one step (recorded on #3657).
        self.assertIn(
            "Awarded 'Silver Tongue' (rank 2) to Ysmay.",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=silver-tongue"),
        )
        self.assertIn(
            "Awarded 'Silver Tongue' (rank 3) to Ysmay.",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=SILVER-Tongue rank=3"),
        )
        self.assertEqual(self.held(self.ysmay, self.silver_tongue).rank, 3)
        self.assertEqual(xp_spent(self, self.ysmay), 30)

        # At the ceiling a further award is refused before any XP moves.
        self.assertIn(
            "Ysmay already holds Silver Tongue at its highest rank (3).",
            self.telnet(self.ravenna, "gm grant distinction Ysmay=silver-tongue"),
        )
        self.assertEqual(xp_spent(self, self.ysmay), 30)

        # XP is the character's to pay: a character with none is refused.
        self.assertIn(
            "You need 10 XP and have 0.",
            self.telnet(self.marrow, "gm grant distinction Hobb=silver-tongue"),
        )
        self.assertIsNone(self.held(self.hobb, self.silver_tongue))

    def test_a_curse_is_free_to_lay_and_costs_xp_to_lift(self) -> None:
        self.assertIn(
            "gm grant distinction[/remove] <target>=<distinction> [rank=<number>]",
            self.telnet(self.ravenna, "gm grant distinction/remove Ysmay"),
        )
        self.assertIn(
            "Ysmay does not have Cursed.",
            self.telnet(self.ravenna, "gm grant distinction/remove Ysmay=cursed"),
        )
        self.assertIn(
            "Awarded 'Cursed' (rank 1) to Ysmay.",
            self.telnet(self.marrow, "gm grant distinction Ysmay=cursed"),
        )
        self.assertEqual(xp_spent(self, self.ysmay), 0)
        self.assertIn(
            "Removed Cursed from Ysmay.",
            self.telnet(self.ravenna, "gm grant distinction/remove Ysmay=cursed"),
        )
        self.assertIsNone(self.held(self.ysmay, self.cursed))
        self.assertEqual(xp_spent(self, self.ysmay), 50)
        self.assertIn(
            "Requires Junior GM or higher.",
            self.telnet(self.hobb, "gm grant distinction/remove Ysmay=cursed"),
        )

    @tag("regression")
    def test_a_player_types_both_requests_as_the_help_writes_them(self) -> None:
        """Regression for ``sheet/request remove`` always asking for an id, and ``add``
        reading "slug justification" as the slug."""
        told = self.telnet(
            self.ysmay,
            "sheet/request add silver-tongue justification=She talked the siege down",
        )
        added = SheetUpdateRequest.objects.latest("pk")
        self.assertIn(f"Request #{added.pk} submitted", told)
        self.assertEqual(
            (added.target_distinction, added.justification),
            (self.silver_tongue, "She talked the siege down"),
        )

        self.assertIn(
            "You have no distinction 'cursed'.",
            self.telnet(self.ysmay, "sheet/request remove cursed justification=It lifted"),
        )
        self.telnet(self.marrow, "gm grant distinction Ysmay=cursed")
        told = self.telnet(self.ysmay, "sheet/request remove cursed justification=It lifted")
        removal = SheetUpdateRequest.objects.latest("pk")
        self.assertIn(f"Request #{removal.pk} submitted", told)
        self.assertEqual(
            (removal.target_character_distinction, removal.justification),
            (self.held(self.ysmay, self.cursed), "It lifted"),
        )

        self.assertEqual(
            self.telnet(self.ysmay, "sheet/request add silver-tongue").strip(),
            "Usage: sheet/request add <slug> justification=<text>",
        )
        self.assertEqual(
            self.telnet(self.ysmay, "sheet/request add silver-tongue,3 justification=More").strip(),
            "No distinction 'silver-tongue,3' was found.",
        )
        self.assertEqual(
            self.telnet(self.ysmay, "sheet/request remove cursed").strip(),
            "Usage: sheet/request remove <slug> justification=<text>",
        )

    def test_a_player_asks_for_a_change_and_staff_answer_it(self) -> None:
        """A request costs nothing until it is approved, and is answered once (#2628)."""

        def asked(by) -> int:
            self.web(
                by,
                "submit_sheet_update",
                request_type="distinction_add",
                distinction_slug="silver-tongue",
                justification="She talked the siege down",
            )
            made = SheetUpdateRequest.objects.latest("pk")
            self.assertEqual((made.xp_cost, made.character_sheet), (10, by.sheet_data))
            return made.pk

        denied = asked(self.ysmay)
        self.telnet(self.marrow, f"sheet/request deny {denied}")
        self.assertIn(f"#{denied} [Denied]", self.telnet(self.ysmay, "sheet/request"))
        self.assertEqual(
            SheetUpdateRequest.objects.get(pk=denied).reviewed_by, self.account_of(self.marrow)
        )
        self.assertIsNone(self.held(self.ysmay, self.silver_tongue))
        self.assertEqual(xp_spent(self, self.ysmay), 0)
        self.assertIn(
            f"Request #{denied} has already been processed.",
            self.telnet(self.marrow, f"sheet/request approve {denied}"),
        )

        cancelled = asked(self.ysmay)
        self.assertIn(
            f"Cancelled request #{cancelled}.",
            self.telnet(self.ysmay, f"sheet/request cancel {cancelled}"),
        )
        self.assertFalse(SheetUpdateRequest.objects.filter(pk=cancelled).exists())

        # Hobb has no XP: approval is refused and his request keeps waiting.
        waiting = SheetUpdateRequest.objects.get(pk=asked(self.hobb))
        self.assertIn(
            "You need 10 XP and have 0.",
            self.telnet(self.marrow, f"sheet/request approve {waiting.pk}"),
        )
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, SheetUpdateRequestStatus.PENDING)
        self.assertIsNone(self.held(self.hobb, self.silver_tongue))

        approved = asked(self.ysmay)
        self.telnet(self.marrow, f"sheet/request approve {approved}")
        held = self.held(self.ysmay, self.silver_tongue)
        self.assertEqual((held.rank, held.origin), (1, DistinctionOrigin.UNLOCK_PURCHASE))
        self.assertEqual(xp_spent(self, self.ysmay), 10)
        answered = SheetUpdateRequest.objects.get(pk=approved)
        self.assertEqual(answered.reviewed_by, self.account_of(self.marrow))
        self.assertIsNotNone(answered.reviewed_at)
        for again in ("approve", "deny"):
            self.assertIn(
                f"Request #{approved} has already been processed.",
                self.telnet(self.marrow, f"sheet/request {again} {approved}"),
            )
        self.assertIn(
            "Cannot cancel a request that has already been processed.",
            self.telnet(self.ysmay, f"sheet/request cancel {approved}"),
        )
        self.assertEqual(xp_spent(self, self.ysmay), 10)

    @tag("regression")
    def test_a_request_ruled_out_while_it_waited_costs_nothing(self) -> None:
        """Regression for #5828. The approval used to take the XP and then fail."""
        self.web(
            self.ysmay,
            "submit_sheet_update",
            request_type="distinction_add",
            distinction_slug="silver-tongue",
            justification="She talked the siege down",
        )
        waiting = SheetUpdateRequest.objects.latest("pk")
        self.silver_tongue.mutually_exclusive_with.add(self.cursed)
        self.telnet(self.marrow, "gm grant distinction Ysmay=cursed")

        told = self.telnet(self.marrow, f"sheet/request approve {waiting.pk}")

        self.assertIn("Unavailable because mutually exclusive with Cursed.", told)
        # Read as the game reads it, from the row it holds, and not refreshed from the table.
        held_row = ExperiencePointsData.objects.get(account=self.account_of(self.ysmay))
        self.assertEqual(held_row.total_spent, 0)
        self.assertIsNone(self.held(self.ysmay, self.silver_tongue))
        self.assertIn(f"#{waiting.pk} [Pending]", self.telnet(self.ysmay, "sheet/request"))


class InvitingToAMission(JourneyCase):
    """Ysmay holds a mission contract and brings Hobb along; Maud declines; nobody
    else may invite or answer for them."""

    def setUp(self) -> None:
        super().setUp()
        self.square = self.make_room("The Square")
        self.ysmay = self.make_player("Ysmay", room=self.square)
        self.hobb = self.make_player("Hobb", room=self.square)
        self.maud = self.make_player("Maud", room=self.square)
        template = MissionTemplateFactory(name="Carry a letter")
        MissionNodeFactory(template=template, key="entry", is_entry=True)
        self.run = staff_assign_mission(template, self.ysmay)

    def on_the_mission(self, character) -> bool:
        return MissionParticipant.objects.filter(
            instance=self.run, character_id=character.pk
        ).exists()

    def test_the_holder_invites_and_the_invitee_answers(self) -> None:
        self.assertIn(
            "mission invite <target> to <mission>", self.telnet(self.ysmay, "mission invite")
        )
        self.assertIn(
            "'letter' not found.", self.telnet(self.ysmay, "mission invite Hobb to letter")
        )
        self.assertIn(
            "mission invite <target> to <mission>",
            self.telnet(self.ysmay, f"mission invite {self.run.pk}"),
        )
        self.assertIn(
            "'Nobody' not found.",
            self.telnet(self.ysmay, f"mission invite Nobody to {self.run.pk}"),
        )
        # Someone not on the mission finds no such mission, as for a number nobody holds.
        self.assertIn(
            f"'{self.run.pk}' not found.",
            self.telnet(self.hobb, f"mission invite Ysmay to {self.run.pk}"),
        )
        self.assertFalse(MissionInvite.objects.filter(instance=self.run).exists())

        told = self.telnet(self.ysmay, f"mission invite Hobb to {self.run.pk}")
        invite = MissionInvite.objects.get(
            instance=self.run, target_persona__character_sheet_id=self.hobb.pk
        )
        self.assertIn(
            f"You invite Hobb to join mission #{self.run.pk} (invite #{invite.pk}).", told
        )
        self.assertEqual(invite.response, MissionInvite.Response.PENDING)

        told = self.telnet(self.hobb, "mission")
        self.assertIn(f"[invite #{invite.pk}] Carry a letter", told)
        self.assertIn("mission accept <invite>", self.telnet(self.hobb, "mission accept"))
        self.assertIn(
            f"'{invite.pk}' not found.", self.telnet(self.maud, f"mission accept {invite.pk}")
        )
        self.assertFalse(self.on_the_mission(self.hobb))

        self.assertIn(
            f"You accept the invitation to mission #{self.run.pk}.",
            self.telnet(self.hobb, f"mission accept {invite.pk}"),
        )
        self.assertTrue(self.on_the_mission(self.hobb))
        self.assertIn(
            "You have already responded to that invitation.",
            self.telnet(self.hobb, f"mission accept {invite.pk}"),
        )
        self.assertIn(
            "They are already part of that mission.",
            self.telnet(self.ysmay, f"mission invite Hobb to {self.run.pk}"),
        )
        self.assertNotIn("[invite #", self.telnet(self.hobb, "mission"))

        # A companion is on the mission but is not its holder.
        self.assertIn(
            "Only the contract holder may invite others.",
            self.telnet(self.hobb, f"mission invite Maud to {self.run.pk}"),
        )

    def test_an_invitation_declined_leaves_the_party_as_it_was(self) -> None:
        self.telnet(self.ysmay, f"mission invite Maud to {self.run.pk}")
        invite = MissionInvite.objects.get(instance=self.run)
        self.assertIn(
            f"You decline the invitation to mission #{self.run.pk}.",
            self.telnet(self.maud, f"mission decline {invite.pk}"),
        )
        invite.refresh_from_db()
        self.assertEqual(invite.response, MissionInvite.Response.DECLINED)
        self.assertFalse(self.on_the_mission(self.maud))
        self.assertIn(
            "You have already responded to that invitation.",
            self.telnet(self.maud, f"mission accept {invite.pk}"),
        )
        self.assertIn("'999999' not found.", self.telnet(self.maud, "mission decline 999999"))


class AnsweringAWrong(JourneyCase):
    """Ysmay learns that Hobb poisoned her sister and decides how it lands on her
    regard for him."""

    def setUp(self) -> None:
        super().setUp()
        self.square = self.make_room("The Square")
        self.ysmay = self.make_player("Ysmay", room=self.square)
        self.hobb = self.make_player("Hobb", room=self.square)
        self.poisoning = SecretFactory(
            subject_sheet=self.hobb.sheet_data, content="Hobb poisoned Ysmay's sister."
        )
        self.theft = SecretFactory(
            subject_sheet=self.hobb.sheet_data, content="Hobb stole her ring."
        )
        for secret in (self.poisoning, self.theft):
            SecretVictimFactory(
                secret=secret, organization=None, persona=self.ysmay.sheet_data.primary_persona
            )
        grant_secret_knowledge(roster_entry=entry_of(self.ysmay), secret=self.poisoning)
        self.unrelated = SecretFactory(content="Someone else's business.")
        self.furious = GrievanceOptionFactory(label="Furious Revelation", conflict_points=50)
        self.quiet = GrievanceOptionFactory(label="Quiet Hurt", conflict_points=10)

    def conflict(self) -> int:
        side = CharacterRelationship.objects.get(
            source=self.ysmay.sheet_data, target=self.hobb.sheet_data
        )
        side.refresh_from_db()
        return side.conflict

    def test_a_wronged_character_answers_each_secret_once(self) -> None:
        self.assertIn(
            "There are no secrets you may answer with a grievance right now.",
            self.telnet(self.hobb, "+grievance"),
        )
        told = self.telnet(self.ysmay, "+grievance")
        self.assertIn(f"[{self.poisoning.pk}] Hobb poisoned Ysmay's sister.", told)
        self.assertNotIn("Hobb stole her ring.", told)  # a wrong she has not learned of
        self.assertIn(f"[{self.furious.pk}] Furious Revelation", told)
        self.assertIn(f"[{self.quiet.pk}] Quiet Hurt", told)

        self.assertIn(
            "'the poisoning' not found.",
            self.telnet(self.ysmay, "+grievance the poisoning = Furious Revelation"),
        )
        self.assertIn(
            f"'{self.unrelated.pk}' not found.",
            self.telnet(self.ysmay, f"+grievance {self.unrelated.pk} = Furious Revelation"),
        )
        self.assertIn(
            f"'{self.theft.pk}' not found.",
            self.telnet(self.ysmay, f"+grievance {self.theft.pk} = Furious Revelation"),
        )
        self.assertIn(
            "'Shrug' not found.",
            self.telnet(self.ysmay, f"+grievance {self.poisoning.pk} = Shrug"),
        )
        self.assertFalse(
            CharacterRelationship.objects.filter(
                source=self.ysmay.sheet_data, target=self.hobb.sheet_data
            ).exists()
        )

        told = self.telnet(self.ysmay, f"+grievance {self.poisoning.pk} = Furious Revelation")
        self.assertIn("You answer the grievance:", told)
        self.assertIn("Furious Revelation", told)
        self.assertEqual(self.conflict(), 50)
        # The grievance is hers alone: his side of the tie is not touched.
        self.assertFalse(
            CharacterRelationship.objects.filter(
                source=self.hobb.sheet_data, target=self.ysmay.sheet_data
            ).exists()
        )

        # Answered once: it leaves the menu and cannot be answered again.
        self.assertIn(
            f"'{self.poisoning.pk}' not found.",
            self.telnet(self.ysmay, f"+grievance {self.poisoning.pk} = Quiet Hurt"),
        )
        self.assertIn(
            "There are no secrets you may answer with a grievance right now.",
            self.telnet(self.ysmay, "grievance"),
        )
        self.assertEqual(self.conflict(), 50)

        # Learning the second wrong offers it; the response may be named by number.
        grant_secret_knowledge(roster_entry=entry_of(self.ysmay), secret=self.theft)
        self.assertIn(
            f"[{self.theft.pk}] Hobb stole her ring.", self.telnet(self.ysmay, "+grievance")
        )
        told = self.telnet(self.ysmay, f"+grievance {self.theft.pk} = {self.quiet.pk}")
        self.assertIn("Quiet Hurt", told)
        self.assertEqual(self.conflict(), 60)


class RunningADomain(JourneyCase):
    """Ysmay leads House Westrock and runs its vale; Hobb, an outsider, is made its
    steward and runs it until she vacates the office; Maud looks on."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("Westrock Hall")
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.maud = self.make_player("Maud", room=self.hall)
        self.westrock = OrganizationFactory(name="House Westrock")
        self.vale = create_domain(area=AreaFactory(), name="Westrock Vale", owner_org=self.westrock)
        eastmarch = OrganizationFactory(name="House Eastmarch")
        create_domain(area=AreaFactory(), name="Eastmarch", owner_org=eastmarch)
        OrganizationMembershipFactory(
            organization=self.westrock, persona=self.ysmay.sheet_data.primary_persona, rank=1
        )
        self.farmland = HoldingKind.objects.create(
            name="Farmland", stream_kind="domain_tax", base_gross=1000
        )
        self.orchard = HoldingKind.objects.create(
            name="Orchard", stream_kind="domain_tax", base_gross=500, site_kind="land"
        )

    def test_the_leader_runs_the_vale_and_appoints_a_steward(self) -> None:
        self.assertIn(
            "That cannot be done now. You don't run any domains.", self.telnet(self.hobb, "domain")
        )
        told = self.telnet(self.ysmay, "domain")
        self.assertIn("Domains you run:", told)
        self.assertIn("  Westrock Vale  [prosperity", told)
        usage = self.telnet(self.ysmay, "domain plough")
        for line in (
            "domain offices <domain>",
            "domain holding <domain> kind=<kind> [name=<name>]",
            "domain appoint <domain> to <holder> [title=<title>] [check=<check>]",
            "domain transfer <source> to <destination> amount=<number>",
        ):
            self.assertIn(line, usage)

        # A holding.
        self.assertIn("Choose a target first.", self.telnet(self.ysmay, "domain holding"))
        self.assertIn(
            "'Vineyard' not found.",
            self.telnet(self.ysmay, "domain holding Westrock Vale kind=Vineyard"),
        )
        self.assertIn(
            "'Eastmarch' not found.",
            self.telnet(self.ysmay, "domain holding Eastmarch kind=Farmland"),
        )
        self.assertIn(
            "'Westrock Vale' not found.",
            self.telnet(self.hobb, "domain holding Westrock Vale kind=Farmland"),
        )
        self.assertIn(
            "Westrock Vale gains a new holding: South Fields.",
            self.telnet(self.ysmay, "domain holding Westrock Vale kind=Farmland name=South Fields"),
        )
        south_fields = DomainHolding.objects.get(domain=self.vale, name="South Fields")
        self.assertEqual(south_fields.kind, self.farmland)
        # The sole domain may go unnamed; a holding that needs ground cannot be sited from
        # telnet (recorded on #3657).
        self.assertIn(
            "This holding needs ground to stand on.",
            self.telnet(self.ysmay, "domain holding kind=Orchard"),
        )
        self.assertEqual(DomainHolding.objects.filter(domain=self.vale).count(), 1)

        # The steward's office.
        self.assertIn("House Westrock has no offices.", self.telnet(self.ysmay, "domain offices"))
        self.assertIn(
            "domain appoint <domain> to <holder> [title=<title>] [check=<check>]",
            self.telnet(self.ysmay, "domain appoint Hobb"),
        )
        self.assertIn(
            "'Nobody' not found.",
            self.telnet(self.ysmay, "domain appoint Westrock Vale to Nobody"),
        )
        self.assertIn(
            "'Bookkeeping' not found.",
            self.telnet(self.ysmay, "domain appoint Westrock Vale to Hobb check=Bookkeeping"),
        )
        self.assertIn(
            "Hobb is appointed Minister of the Domains.",
            self.telnet(
                self.ysmay, "domain appoint Westrock Vale to Hobb title=Minister of the Domains"
            ),
        )
        office = OrganizationOffice.objects.get(organization=self.westrock, slug="domain-steward")
        self.assertEqual(office.holder, self.hobb.sheet_data.primary_persona)
        told = self.telnet(self.ysmay, "domain offices")
        self.assertIn("Offices of House Westrock:", told)
        self.assertIn("  Minister of the Domains: Hobb", told)

        # The steward runs the vale but holds no rank.
        self.assertIn("  Westrock Vale  [prosperity", self.telnet(self.hobb, "domain"))
        self.assertIn(
            "Westrock Vale gains a new holding: North Fields.",
            self.telnet(self.hobb, "domain holding kind=Farmland name=North Fields"),
        )
        self.assertIn(
            "Only a house leader may appoint or vacate an office.",
            self.telnet(self.hobb, "domain appoint Westrock Vale to Maud"),
        )
        self.assertIn(
            "Only a house leader may appoint or vacate an office.",
            self.telnet(self.hobb, "domain vacate"),
        )
        self.assertEqual(
            OrganizationOffice.objects.get(pk=office.pk).holder,
            self.hobb.sheet_data.primary_persona,
        )

        self.assertIn(
            "The office of domain steward is now empty.", self.telnet(self.ysmay, "domain vacate")
        )
        self.assertIsNone(OrganizationOffice.objects.get(pk=office.pk).holder)
        self.assertIn(
            "That cannot be done now. You don't run any domains.", self.telnet(self.hobb, "domain")
        )
        self.assertIn(
            "  Minister of the Domains: vacant", self.telnet(self.ysmay, "domain offices")
        )

    def test_improvements_transfers_and_the_stature_panel(self) -> None:
        self.assertIn(
            "'cost' must be a whole number of 0 or more.", self.telnet(self.ysmay, "domain improve")
        )
        self.assertIn(
            "'cost' must be a whole number of 0 or more.",
            self.telnet(self.ysmay, "domain improve cost=lots"),
        )
        self.assertIn(
            "Choose which holding to improve.",
            self.telnet(self.ysmay, "domain improve cost=500 gross=50"),
        )
        self.assertFalse(Project.objects.filter(kind=ProjectKind.DOMAIN_IMPROVEMENT).exists())
        self.assertIn(
            "An improvement project for Westrock Vale begins.",
            self.telnet(self.ysmay, "domain improve Westrock Vale cost=500 prosperity=2"),
        )
        project = Project.objects.get(kind=ProjectKind.DOMAIN_IMPROVEMENT)
        self.assertEqual(project.threshold_target, 5)
        self.assertEqual(project.owner_persona, self.ysmay.sheet_data.primary_persona)
        self.telnet(self.ysmay, "domain holding kind=Farmland name=South Fields")
        holding = DomainHolding.objects.get(domain=self.vale)
        self.assertIn(
            "An improvement project for Westrock Vale begins.",
            self.telnet(self.ysmay, f"domain improve cost=200 gross=50 holding={holding.pk}"),
        )
        self.assertEqual(Project.objects.filter(kind=ProjectKind.DOMAIN_IMPROVEMENT).count(), 2)

        # Food moves between granaries; the vale has none yet.
        self.assertIn(
            "'amount' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "domain transfer Westrock Vale to Eastmarch"),
        )
        self.assertIn(
            "'amount' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "domain transfer Westrock Vale to Eastmarch amount=some"),
        )
        self.assertIn(
            "'Nowhere' not found.",
            self.telnet(self.ysmay, "domain transfer Westrock Vale to Nowhere amount=5"),
        )
        self.assertIn(
            "Westrock Vale has no food stockpile.",
            self.telnet(self.ysmay, "domain transfer Westrock Vale to Eastmarch amount=5"),
        )

        # The stature panel, before and after the house is reckoned.
        self.assertIn(
            "House Westrock has no stature yet.", self.telnet(self.ysmay, "domain stature")
        )
        band = StatureBand.objects.create(
            name="Formidable",
            rank=2,
            min_percentile=75,
            headline_template="PLACEHOLDER Few would move against {org}.",
        )
        HouseStature.objects.create(
            organization=self.westrock,
            perceived_total=9_000,
            true_total=10_000,
            renown_strength=5_000,
            military_strength=2_000,
            economic_strength=500,
            allied_strength=1_500,
            crisis_penalty=250,
            band=band,
            realm_rank=2,
            realm_cohort_size=7,
        )
        told = self.telnet(self.ysmay, "domain stature Westrock Vale")
        self.assertIn("Stature of House Westrock:", told)
        self.assertIn("Few would move against House Westrock.", told)
        self.assertIn("Held Formidable.", told)
        self.assertIn("The world reckons them at 9000 (in truth 10000).", told)
        self.assertIn("Renown 5000 / military 2000 / economy 500 / allies 1500", told)
        self.assertIn("Open troubles drag them by 250.", told)
        self.assertIn("Ranked 2 of 7 polities of the realm.", told)
        self.assertIn(
            "That cannot be done now. You don't run any domains.",
            self.telnet(self.maud, "domain stature"),
        )

        # Two domains need naming.
        create_domain(area=AreaFactory(), name="Westrock Mill", owner_org=self.westrock)
        self.assertIn("Choose a target first.", self.telnet(self.ysmay, "domain vacate"))
        self.assertIn(
            "'Nowhere' not found.",
            self.telnet(self.ysmay, "domain offices Nowhere"),
        )

"""Telnet ``sheet/<section>`` dispatch (#1334+) — the secrets section.

The sheet is the hub; ``sheet/secret`` is the first section, mirroring the web Secrets tab. Your
own secrets show in full; ``sheet/secret <character>`` shows the ones you've learned about them.
"""

from unittest.mock import MagicMock

from django.test import TestCase, tag

from commands.account.sheet import CmdSheet
from evennia_extensions.factories import AccountFactory
from world.roster.factories import RosterEntryFactory
from world.secrets.factories import SecretFactory
from world.secrets.services import grant_secret_knowledge
from world.stories.tests.played_by import play_as


class SheetSecretSectionTests(TestCase):
    def setUp(self) -> None:
        self.viewer_entry = RosterEntryFactory()
        self.viewer_sheet = self.viewer_entry.character_sheet
        self.account = AccountFactory()
        play_as(self.account, self.viewer_sheet, select=True)
        self.caller = MagicMock()
        self.caller.is_staff = False

    def _run(self, args: str = "", switches: list[str] | None = None) -> str:
        cmd = CmdSheet()
        cmd.caller = self.caller
        cmd.account = self.account
        cmd.args = args
        cmd.switches = switches if switches is not None else ["secret"]
        cmd.func()
        return self.caller.msg.call_args[0][0] if self.caller.msg.called else ""

    def test_secret_section_shows_your_own_secrets(self) -> None:
        SecretFactory(subject_sheet=self.viewer_sheet, content="I am the masked thief.")
        assert "I am the masked thief." in self._run("")

    def test_secret_section_shows_what_you_know_about_another(self) -> None:
        bob_entry = RosterEntryFactory()
        secret = SecretFactory(subject_sheet=bob_entry.character_sheet, content="Bob is a spy.")
        grant_secret_knowledge(roster_entry=self.viewer_entry, secret=secret)
        self.caller.search.return_value = bob_entry.character_sheet.character

        assert "Bob is a spy." in self._run(args="Bob")

    def test_secret_section_without_an_active_character(self) -> None:
        self.account = AccountFactory()
        assert "no active character" in self._run("").lower()

    def test_renown_section_shows_fame_and_prestige(self) -> None:
        out = self._run("", switches=["renown"])
        assert "Renown" in out
        assert "Fame:" in out
        assert "Prestige:" in out

    def test_renown_section_lists_society_standing(self) -> None:
        from world.societies.factories import SocietyReputationFactory

        SocietyReputationFactory(
            persona=self.viewer_sheet.primary_persona, society__name="The Compact", value=600
        )
        assert "The Compact" in self._run("", switches=["renown"])

    def test_relationships_section_lists_your_relationships(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.relationships.factories import (
            CharacterRelationshipFactory,
            RelationshipLabelFactory,
            RelationshipTypeFactory,
        )

        target = CharacterSheetFactory(character__db_key="Brennan")
        relationship = CharacterRelationshipFactory(source=self.viewer_sheet, target=target)
        friend = RelationshipTypeFactory(name="Friend")
        RelationshipLabelFactory(relationship=relationship, type=friend)
        out = self._run("", switches=["relationship"])
        assert "Brennan" in out
        assert "Friend" in out
        assert "depth" in out

    def test_relationships_section_empty(self) -> None:
        assert "no relationships" in self._run("", switches=["relationship"]).lower()

    def test_standing_section_lists_org_memberships_and_reputation(self) -> None:
        from world.societies.factories import (
            OrganizationFactory,
            OrganizationMembershipFactory,
            OrganizationReputationFactory,
        )

        persona = self.viewer_sheet.primary_persona
        OrganizationMembershipFactory(
            organization=OrganizationFactory(name="The Wardens"), persona=persona, rank=2
        )
        OrganizationReputationFactory(
            organization=OrganizationFactory(name="The Guild"), persona=persona, value=600
        )
        out = self._run("", switches=["standing"])
        assert "The Wardens" in out
        assert "The Guild" in out
        assert "Honored" in out

    def test_standing_section_empty(self) -> None:
        assert "no organizational standing" in self._run("", switches=["standing"]).lower()

    def test_covenant_section_lists_your_covenant(self) -> None:
        from world.covenants.factories import (
            CharacterCovenantRoleFactory,
            CovenantFactory,
            CovenantRoleFactory,
        )

        CharacterCovenantRoleFactory(
            character_sheet=self.viewer_sheet,
            covenant=CovenantFactory(name="The Ashen Circle"),
            covenant_role=CovenantRoleFactory(name="Vanguard"),
        )
        out = self._run("", switches=["covenant"])
        assert "The Ashen Circle" in out
        assert "Vanguard" in out

    def test_covenant_section_empty(self) -> None:
        assert "no covenant" in self._run("", switches=["covenant"]).lower()

    def test_titles_section_lists_earned_titles(self) -> None:
        from world.achievements.factories import RewardDefinitionFactory
        from world.achievements.models import PersonaTitle

        reward = RewardDefinitionFactory(name="Hot Flex But Okay")
        PersonaTitle.objects.create(persona=self.viewer_sheet.primary_persona, reward=reward)
        out = self._run("", switches=["titles"])
        assert "Hot Flex But Okay" in out

    def test_titles_section_lists_a_deed_branch_title_by_its_display_name(self) -> None:
        from world.achievements.models import PersonaTitle
        from world.societies.factories import LegendEntryFactory

        deed = LegendEntryFactory(persona=self.viewer_sheet.primary_persona, title="Slew the Wyrm")
        PersonaTitle.objects.create(persona=self.viewer_sheet.primary_persona, legend_entry=deed)
        out = self._run("", switches=["titles"])
        assert "Slew the Wyrm" in out

    def test_titles_section_empty(self) -> None:
        assert "no titles" in self._run("", switches=["titles"]).lower()


class SheetKnownSectionIdentityTests(TestCase):
    """``sheet/known <character>`` never reads through the face the character presents."""

    def setUp(self) -> None:
        from world.quirks.factories import QuirkFactory
        from world.secrets.constants import EntryVisibility, PublicReach
        from world.secrets.entry_visibility import VisibilityChoice, set_entry_visibility

        self.viewer_sheet = RosterEntryFactory().character_sheet
        self.account = AccountFactory()
        play_as(self.account, self.viewer_sheet, select=True)
        self.caller = MagicMock()
        self.caller.is_staff = False
        self.target_sheet = RosterEntryFactory().character_sheet
        self.owner = AccountFactory()
        play_as(self.owner, self.target_sheet, select=True)
        like = QuirkFactory(character=self.target_sheet, name="Being admired")
        set_entry_visibility(
            like,
            VisibilityChoice(
                visibility=EntryVisibility.PUBLIC, public_reach=PublicReach.WELL_KNOWN
            ),
        )
        self.caller.search.return_value = self.target_sheet.character

    def _known(self, account: object, args: str) -> str:
        cmd = CmdSheet()
        cmd.caller = self.caller
        cmd.account = account
        cmd.args = args
        cmd.switches = ["known"]
        self.caller.msg.reset_mock()
        cmd.func()
        return self.caller.msg.call_args[0][0] if self.caller.msg.called else ""

    @tag("regression")
    def test_known_section_is_empty_for_a_character_under_a_mask(self) -> None:
        """Regression for #5381. ``sheet/known <name>`` listed a character's well known
        entries while that character wore a mask the viewer had not seen through, so
        the list named the character behind the mask. The web sheet's list is empty
        there, and telnet now reads the same rule.
        """
        from world.scenes.services import create_mask

        assert "Being admired" in self._known(self.account, "Target")

        create_mask(self.target_sheet, name="Stag Mask")

        told = self._known(self.account, "Target")
        assert "Being admired" not in told
        assert "Nothing you know of." in told
        # The wearer still reads her own list.
        assert "Being admired" in self._known(self.owner, "")

    @tag("regression")
    def test_known_section_is_empty_for_a_hidden_alternate_identity(self) -> None:
        """Regression for #5381. A named alternate identity keeps its link to the
        character hidden, so ``sheet/known <name>`` lists nothing while it is worn.
        """
        from world.scenes.constants import PersonaType
        from world.scenes.services import create_persona, set_active_persona

        alias = create_persona(
            self.target_sheet, name="Mistress Vane", persona_type=PersonaType.ESTABLISHED
        )
        set_active_persona(self.target_sheet, alias)

        told = self._known(self.account, "Target")
        assert "Being admired" not in told
        assert "Nothing you know of." in told

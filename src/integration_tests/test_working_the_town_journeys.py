"""Journeys through the town (#3657, tranche 14): ``hire``, ``wager``, ``craft``,
``network``, ``identify`` and ``travel``.

Ysmay works the town; Hobb and Maud are the people she meets there. Each journey
types what a person types through the command handler and asserts what they were
told and what the rows hold.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from django.test import override_settings, tag
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.assets.factories import NPCAssetFactory
from world.assets.models import NPCAsset
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.clues.constants import ClueResolution
from world.consent.constants import ANTAGONISM_CATEGORY_KEY, ConsentMode
from world.consent.models import SocialConsentCategory, SocialConsentPreference
from world.consent.services import set_social_consent_category_rule
from world.currency.services import get_or_create_purse, transfer
from world.items.crafting.constants import BASE_MAX_QUALITY_RUNG, CraftingRecipeKind
from world.items.crafting.models import CraftingRecipe, CraftingSkillCap
from world.items.factories import (
    CraftingMaterialRequirementFactory,
    CraftingRecipeFactory,
    GemDetailsFactory,
    GemGradeFactory,
    GemInstanceDetailsFactory,
    ItemFacetFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    QualityTierFactory,
    StyleFactory,
    install_full_lab_station,
    wire_enchanting_crafting,
)
from world.items.gems.constants import GemAxis
from world.items.models import ItemFacet, ItemInstance, ItemStyle, QualityTier
from world.locations.factories import LocationOwnershipFactory
from world.magic.factories import FacetFactory, ThreadFactory
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.missions.models import MissionInstance
from world.npc_services.constants import OfferKind, SummonsStatus
from world.npc_services.factories import (
    FunctionaryFactory,
    MissionOfferDetailsFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
)
from world.npc_services.models import NPCStanding, OfferSummons
from world.npc_services.summons import create_summons
from world.scenes.factories import PersonaFactory, PlaceFactory, SceneFactory
from world.scenes.models import Interaction, PersonaDiscovery
from world.secrets.constants import SecretProvenance
from world.secrets.factories import SecretFactory
from world.secrets.models import SecretKnowledge
from world.secrets.services import author_secret
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.consent import seed_social_consent_categories
from world.seeds.investigation_checks import ensure_perception_check
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.tasking.constants import TaskStatus
from world.tasking.factories import TaskTemplateFactory
from world.tasking.listener_services import listener_sweep
from world.tasking.models import ListenerHarvest, ListenerPost, OrgTask
from world.tavern_games.constants import GameSessionState
from world.tavern_games.models import GameSession
from world.tavern_games.seeds import DICE_GAME_NAME, ensure_dice_game
from world.traits.factories import CharacterTraitValueFactory, CheckOutcomeFactory
from world.traits.models import Trait


def exit_between(name: str, room, destination):
    """An exit of the game's own typeclass from ``room`` to ``destination``."""
    exit_obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
    exit_obj.location = room
    exit_obj.destination = destination
    exit_obj.save()
    return exit_obj


def fund(character, coppers: int) -> None:
    transfer(
        amount=coppers,
        reason="a purse for the journey",
        to_purse=get_or_create_purse(character.sheet_data),
    )


def balance_of(character) -> int:
    return get_or_create_purse(character.sheet_data).balance


def mission_offer(role, *, label: str, risk_tier: int = 1):
    """A MISSION offer of ``role`` whose template can really be run."""
    offer = NPCServiceOfferFactory(role=role, kind=OfferKind.MISSION, label=label)
    details = MissionOfferDetailsFactory(
        offer=offer, mission_template=MissionTemplateFactory(name=label, risk_tier=risk_tier)
    )
    MissionNodeFactory(template=details.mission_template, is_entry=True)
    return offer


class HiringAnNPC(JourneyCase):
    """Ysmay walks up to Old Marta, the Lantern's barkeep, and takes her work."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.profile = RoomProfileFactory(objectdb=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.role = NPCRoleFactory(name="Barkeep")
        FunctionaryFactory(role=self.role, room=self.profile, name_override="Old Marta")
        self.letter = mission_offer(self.role, label="Carry a letter")
        self.watch(self.ysmay)

    def test_she_takes_the_barkeeps_work(self) -> None:
        told = self.telnet(self.ysmay, "hire")
        self.assertIn("No interaction in progress. Use 'hire <name>' to start one.", told)
        self.assertIn("Here: Old Marta", strip_ansi(told))
        for line, reply in (
            ("hire end", "That cannot be done now. You are not speaking with anyone."),
            (
                f"hire offer {self.letter.pk}",
                "That cannot be done now. You are not speaking with anyone.",
            ),
            ("hire Nobody", "'Nobody' not found."),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line))

        told = strip_ansi(self.telnet(self.ysmay, "hire Old Marta"))
        self.assertIn("You begin speaking with Old Marta.", told)
        self.assertIn(f"[#{self.letter.pk}] Carry a letter (final) [mission]", told)
        self.assertIn(
            "That cannot be done now. You are already speaking with someone; end that first.",
            self.telnet(self.ysmay, "hire Old Marta"),
        )
        told = strip_ansi(self.telnet(self.ysmay, "hire"))
        self.assertIn("You are speaking with Barkeep", told)
        self.assertIn("Rapport is 0.", told)
        self.assertIn("Carry a letter", told)
        self.assertIn("'soon' not found.", self.telnet(self.ysmay, "hire offer soon"))
        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "hire offer 99999"))
        # An offer of another role is not this barkeep's to give.
        elsewhere = mission_offer(NPCRoleFactory(name="Smith"), label="Shoe a horse")
        self.assertIn(
            "That offer is not available from this NPC.",
            self.telnet(self.ysmay, f"hire offer {elsewhere.pk}"),
        )
        # One the barkeep holds back until she likes you better is not listed, nor granted.
        guarded = mission_offer(self.role, label="Guard the cellar")
        guarded.rapport_requirement = 5
        guarded.save(update_fields=["rapport_requirement"])
        self.assertNotIn("Guard the cellar", strip_ansi(self.telnet(self.ysmay, "hire")))
        self.assertIn(
            "That offer is not currently available.",
            self.telnet(self.ysmay, f"hire offer {guarded.pk}"),
        )

        self.assertIn(
            "Mission 'Carry a letter' accepted.",
            self.telnet(self.ysmay, f"hire offer {self.letter.pk}"),
        )
        run = MissionInstance.objects.get(source_offer=self.letter)
        self.assertEqual(run.accepted_as_persona, self.ysmay.sheet_data.primary_persona)
        self.assertTrue(run.participants.filter(character=self.ysmay.sheet_data).exists())
        # A final offer closes the conversation.
        self.assertIn("No interaction in progress.", self.telnet(self.ysmay, "hire"))

    def test_a_dangerous_job_is_offered_twice(self) -> None:
        marsh = mission_offer(self.role, label="Cross the marsh", risk_tier=3)
        self.telnet(self.ysmay, "hire Old Marta")
        told = self.telnet(self.ysmay, f"hire offer {marsh.pk}")
        self.assertIn("This job is dangerous (risk tier 3). At stake:", told)
        self.assertIn("Accept again with the /confirm switch to take the job anyway.", told)
        self.assertFalse(MissionInstance.objects.filter(source_offer=marsh).exists())
        self.assertIn(
            "Mission 'Cross the marsh' accepted.",
            self.telnet(self.ysmay, f"hire/confirm offer {marsh.pk}"),
        )
        self.assertTrue(MissionInstance.objects.filter(source_offer=marsh).exists())

    def test_a_named_npc_remembers_her(self) -> None:
        gerald = PersonaFactory(name="Gerald")
        back_room = RoomProfileFactory(objectdb=self.make_room("The Back Room"))
        FunctionaryFactory(role=self.role, room=back_room, persona=gerald)
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "hire Barkeep as Nobody"))
        self.assertIn(
            "You begin speaking with Gerald.", self.telnet(self.ysmay, "hire Barkeep as Gerald")
        )
        self.assertIn("You conclude the conversation.", self.telnet(self.ysmay, "hire end"))
        standing = NPCStanding.objects.get(
            persona=self.ysmay.sheet_data.primary_persona, npc_persona=gerald
        )
        self.assertEqual(standing.affection, 0)

    def test_a_summons_is_answered(self) -> None:
        hobb = self.make_player("Hobb", room=self.lantern)
        summons = create_summons(
            self.letter, self.ysmay.sheet_data.primary_persona, message="Come at once."
        )
        for line, reply in (
            ("hire accept", "hire[/confirm] accept <summons>"),
            ("hire decline", "hire decline <summons>"),
            ("hire accept soon", "'soon' not found."),
            ("hire accept 99999", "'99999' not found."),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line))
        self.assertIn(
            f"'{summons.pk}' not found.",
            self.telnet(hobb, f"hire accept {summons.pk}"),
        )
        told = self.telnet(self.ysmay, f"hire accept {summons.pk}")
        run = MissionInstance.objects.get(source_offer=self.letter)
        self.assertIn(f"You accept the mission (run #{run.pk}).", told)
        self.assertEqual(run.accepted_as_persona, self.ysmay.sheet_data.primary_persona)
        self.assertEqual(OfferSummons.objects.get(pk=summons.pk).status, SummonsStatus.ACCEPTED)
        self.assertIn(
            "This summons is already accepted.",
            self.telnet(self.ysmay, f"hire decline {summons.pk}"),
        )

        other = mission_offer(self.role, label="Sweep the yard")
        declined = create_summons(other, self.ysmay.sheet_data.primary_persona)
        self.telnet(self.ysmay, f"hire decline {declined.pk}")
        self.assertEqual(OfferSummons.objects.get(pk=declined.pk).status, SummonsStatus.DECLINED)


class PlayingAtTheTable(JourneyCase):
    """Ysmay and Hobb sit at the Rowdy Table and roll for coppers."""

    def setUp(self) -> None:
        super().setUp()
        self.tavern = self.make_room("The Rowdy Tavern")
        self.profile = RoomProfileFactory(objectdb=self.tavern, is_social_hub=True)
        PlaceFactory(room=self.profile, name="The Rowdy Table")
        ensure_dice_game()
        self.ysmay = self.make_player("Ysmay", room=self.tavern)
        self.hobb = self.make_player("Hobb", room=self.tavern)
        fund(self.ysmay, 100)
        fund(self.hobb, 100)
        self.watch(self.ysmay, self.hobb)
        self.telnet(self.ysmay, "places join The Rowdy Table")
        self.telnet(self.hobb, "places join The Rowdy Table")

    def test_a_hand_is_played_and_the_pot_paid(self) -> None:
        self.assertIn("There's no open game here.", self.telnet(self.ysmay, "wager"))
        self.assertIn(
            "That cannot be done now. No game is open here.",
            self.telnet(self.hobb, "wager roll"),
        )
        self.assertIn(
            f"You open a game of {DICE_GAME_NAME} at The Rowdy Table (ante 10).",
            self.telnet(self.ysmay, f"wager open {DICE_GAME_NAME}=10"),
        )
        self.assertShownRow(self.hobb, f"opens a game of {DICE_GAME_NAME} at the table (ante 10")
        self.assertEqual(balance_of(self.ysmay), 90)
        self.assertIn(
            "You need another player at the table before you can roll.",
            self.telnet(self.ysmay, "wager roll"),
        )
        self.assertIn("You're already seated at that table.", self.telnet(self.ysmay, "wager join"))
        self.assertIn(
            "You ante 10 coppers and join the game.", self.telnet(self.hobb, "wager join")
        )
        self.assertEqual(balance_of(self.hobb), 90)
        told = strip_ansi(self.telnet(self.hobb, "wager"))
        self.assertIn(f"{DICE_GAME_NAME} at The Rowdy Table: ante 10, pot 20.", told)
        self.assertIn("Ysmay: waiting", told)
        self.assertIn("Hobb: waiting", told)

        rolls = iter([2, 6])
        with patch(
            "world.tavern_games.services._TABLE_RNG.randint", side_effect=lambda *_a: next(rolls)
        ):
            self.assertIn("You roll a 2!", self.telnet(self.ysmay, "wager roll"))
            self.assertIn("You've already rolled this hand.", self.telnet(self.ysmay, "wager roll"))
            self.assertIn("Ysmay: rolled 2", strip_ansi(self.telnet(self.hobb, "wager")))
            self.assertIn("You roll a 6!", self.telnet(self.hobb, "wager roll"))
        self.assertShownRow(self.ysmay, f"Hobb wins the pot of 20 coppers at {DICE_GAME_NAME}!")
        session = GameSession.objects.get()
        self.assertEqual(session.state, GameSessionState.RESOLVED)
        self.assertEqual(session.pot, 0)
        self.assertEqual(balance_of(self.ysmay), 90)
        self.assertEqual(balance_of(self.hobb), 110)
        self.assertIn("There's no open game here.", self.telnet(self.ysmay, "wager"))

    def test_leaving_refunds_and_the_table_has_its_rules(self) -> None:
        self.telnet(self.ysmay, f"wager open {DICE_GAME_NAME}=15")
        self.telnet(self.hobb, "wager join")
        self.assertEqual(balance_of(self.hobb), 85)
        self.assertIn(
            "You leave the table and take back your ante.", self.telnet(self.hobb, "wager leave")
        )
        self.assertEqual(balance_of(self.hobb), 100)
        self.assertIn("You aren't seated at that table.", self.telnet(self.hobb, "wager leave"))
        session = GameSession.objects.get()
        self.assertEqual(session.pot, 15)
        self.telnet(self.ysmay, "wager leave")
        self.assertEqual(GameSession.objects.get().state, GameSessionState.ABANDONED)
        self.assertEqual(balance_of(self.ysmay), 100)

        for line, reply in (
            ("wager open Not A Real Game=10", "'Not A Real Game' not found."),
            (f"wager open {DICE_GAME_NAME}=ten", "'ante' must be a whole number of 1 or more."),
            (f"wager open {DICE_GAME_NAME}", "wager open <game>=<ante>"),
            ("wager frob", "wager open <game>=<ante>"),
            (f"wager open {DICE_GAME_NAME}=900", "That ante is outside the game's allowed range."),
            ("wager join", "That cannot be done now. No game is open here."),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line))
        self.assertEqual(GameSession.objects.count(), 1)

        # The weekly loss cap counts every ante, refunded or not.
        fund(self.ysmay, 900)
        self.telnet(self.ysmay, f"wager open {DICE_GAME_NAME}=300")
        self.telnet(self.ysmay, "wager leave")
        self.assertEqual(balance_of(self.ysmay), 1000)
        self.assertIn(
            "That ante would push you past your weekly loss cap for the week.",
            self.telnet(self.ysmay, f"wager open {DICE_GAME_NAME}=300"),
        )

    @tag("regression")
    def test_an_ante_stays_in_the_pot_once_its_player_has_rolled(self) -> None:
        """Regression for #5700. Telnet and the web button follow one rule."""
        maud = self.make_player("Maud", room=self.tavern)
        fund(maud, 100)
        self.telnet(maud, "places join The Rowdy Table")
        self.telnet(self.ysmay, f"wager open {DICE_GAME_NAME}=10")
        self.telnet(self.hobb, "wager join")
        self.telnet(maud, "wager join")
        rolls = iter([5, 3])
        with patch(
            "world.tavern_games.services._TABLE_RNG.randint", side_effect=lambda *_a: next(rolls)
        ):
            self.telnet(self.ysmay, "wager roll")
            self.telnet(self.hobb, "wager roll")

        self.assertIn(
            "You leave the table. Your ante stays in the pot.",
            self.telnet(self.hobb, "wager leave"),
        )
        self.assertShownRow(
            self.ysmay, f"leaves the game of {DICE_GAME_NAME}. The ante stays in the pot."
        )
        self.assertEqual(balance_of(self.hobb), 90)

        # Maud has not rolled: the ante comes back, and the hand ends without a roll from her.
        session = GameSession.objects.get()
        left = self.api(maud.db_account).post(f"/api/tavern-games/sessions/{session.pk}/leave/")
        self.assertEqual((left.status_code, left.data["state"]), (200, GameSessionState.RESOLVED))
        self.assertShownRow(self.ysmay, f"Ysmay wins the pot of 20 coppers at {DICE_GAME_NAME}!")
        self.assertEqual([balance_of(who) for who in (self.ysmay, self.hobb, maud)], [110, 90, 100])

        # A new table, and this time the player who rolled leaves by the web button.
        self.telnet(self.ysmay, f"wager open {DICE_GAME_NAME}=10")
        self.telnet(self.hobb, "wager join")
        self.telnet(self.ysmay, "wager roll")
        table = GameSession.objects.get(state=GameSessionState.OPEN)
        left = self.api(self.ysmay.db_account).post(f"/api/tavern-games/sessions/{table.pk}/leave/")
        self.assertEqual((left.status_code, left.data["state"]), (200, GameSessionState.RESOLVED))
        self.assertEqual([balance_of(who) for who in (self.ysmay, self.hobb)], [100, 100])

    @tag("regression")
    def test_a_tie_starts_a_new_hand_for_the_whole_table(self) -> None:
        """Regression for #5700. Hobb tied and has not rolled again, so his ante comes back."""
        maud = self.make_player("Maud", room=self.tavern)
        fund(maud, 100)
        self.telnet(maud, "places join The Rowdy Table")
        self.telnet(self.ysmay, f"wager open {DICE_GAME_NAME}=10")
        self.telnet(self.hobb, "wager join")
        self.telnet(maud, "wager join")
        rolls = iter([4, 4, 2, 3, 6])
        with patch(
            "world.tavern_games.services._TABLE_RNG.randint", side_effect=lambda *_a: next(rolls)
        ):
            self.assertIn("You roll a 4!", self.telnet(self.ysmay, "wager roll"))
            self.assertIn("You roll a 4!", self.telnet(self.hobb, "wager roll"))
            self.telnet(maud, "wager roll")
            self.assertShownRow(self.hobb, f"rolls the dice for {DICE_GAME_NAME}: 2!")
            self.assertShownRow(self.hobb, "The dice tie at 4. The table rolls again.")
            table = strip_ansi(self.telnet(self.hobb, "wager"))
            for name in ("Ysmay", "Hobb", "Maud"):
                self.assertIn(f"{name}: waiting", table)
            self.assertEqual(
                [balance_of(who) for who in (self.ysmay, self.hobb, maud)], [90, 90, 90]
            )

            self.assertIn("You roll a 3!", self.telnet(self.ysmay, "wager roll"))
            self.assertIn(
                "You leave the table and take back your ante.",
                self.telnet(self.hobb, "wager leave"),
            )
            self.assertEqual(balance_of(self.hobb), 100)
            self.assertIn("You roll a 6!", self.telnet(maud, "wager roll"))
        self.assertShownRow(self.ysmay, f"Maud wins the pot of 20 coppers at {DICE_GAME_NAME}!")
        self.assertEqual([balance_of(who) for who in (self.ysmay, self.hobb, maud)], [90, 100, 110])

    def test_an_empty_purse_and_the_wrong_room(self) -> None:
        maud = self.make_player("Maud", room=self.tavern)
        self.assertIn(
            "That cannot be done now. You are not at a place.", self.telnet(maud, "wager")
        )
        self.telnet(maud, "places join The Rowdy Table")
        self.telnet(self.ysmay, f"wager open {DICE_GAME_NAME}=10")
        fund(maud, 5)
        self.assertIn(
            "You don't have the coppers to cover the ante.", self.telnet(maud, "wager join")
        )
        self.assertEqual(balance_of(maud), 5)
        self.assertEqual(GameSession.objects.get().pot, 10)

        parlour = self.make_room("The Quiet Parlour")
        PlaceFactory(room=RoomProfileFactory(objectdb=parlour), name="The Settle")
        self.hobb.location = parlour
        self.telnet(self.hobb, "places leave")
        self.telnet(self.hobb, "places join The Settle")
        self.assertIn(
            "There is no room here for a coin game - this isn't a social hub.",
            self.telnet(self.hobb, f"wager open {DICE_GAME_NAME}=10"),
        )


class CraftingAtTheBench(JourneyCase):
    """Ysmay works a facet, a style and a new blade at the workshop's bench."""

    def setUp(self) -> None:
        super().setUp()
        self.workshop = self.make_room("The Workshop")
        self.profile = RoomProfileFactory(objectdb=self.workshop)
        install_full_lab_station(self.profile)
        wire_enchanting_crafting(base_difficulty_level=0)
        self.ysmay = self.make_player("Ysmay", room=self.workshop)
        self.sheet = self.ysmay.sheet_data
        CharacterTraitValueFactory(
            character=self.sheet, trait=Trait.objects.get(name="Enchanting"), value=50
        )
        self.sword_object = ObjectDBFactory(
            db_key="plain sword", db_typeclass_path="typeclasses.objects.Object"
        )
        self.sword_object.location = self.ysmay
        self.sword_object.save()
        self.sword = ItemInstanceFactory(
            template=ItemTemplateFactory(name="plain sword", facet_capacity=1, style_capacity=1),
            holder_character_sheet=self.sheet,
            game_object=self.sword_object,
        )
        self.rock = ObjectDBFactory(db_key="rock", db_typeclass_path="typeclasses.objects.Object")
        self.rock.location = self.ysmay
        self.rock.save()
        # Lying on the floor, not in her hands.
        self.loose_stone = ObjectDBFactory(
            db_key="loose stone", db_typeclass_path="typeclasses.objects.Object"
        )
        self.loose_stone.location = self.workshop
        self.loose_stone.save()
        self.glow = FacetFactory(name="Glow")
        FacetFactory(name="Hum")
        StyleFactory(name="Sharp")
        self.ok = CheckOutcomeFactory(name="Ok", success_level=2)
        self.botch = CheckOutcomeFactory(name="Botch", success_level=-2)
        self.watch(self.ysmay)

    @tag("regression")
    def test_the_quote_names_the_limit_a_woven_thread_lifts(self) -> None:
        """Regression for a quote that promised a quality the craft could not reach: her skill
        allows Divine, and without a thread woven into it the work stops below that."""
        masterwork = QualityTier.objects.get(name="Masterwork")
        masterwork.numeric_max = 199
        masterwork.save(update_fields=["numeric_max"])
        divine = QualityTierFactory(
            name="Divine", numeric_min=200, numeric_max=9999, sort_order=BASE_MAX_QUALITY_RUNG + 1
        )
        cap = CraftingSkillCap.objects.get(
            recipe__kind=CraftingRecipeKind.FACET_ATTACH, min_skill_value=40
        )
        cap.max_quality_tier = divine
        cap.save(update_fields=["max_quality_tier"])

        def quoted() -> tuple[str, str]:
            told = self.telnet(self.ysmay, f"craft quote facet=Glow item=#{self.sword.pk}")
            page = self.api_as(self.ysmay).get(
                "/api/items/item-facets/quote/",
                {"item_instance": self.sword.pk, "facet": self.glow.pk},
            )
            self.assertEqual(page.status_code, 200, page.content)
            return told.partition("The best quality you can reach is ")[2], page.json()[
                "max_quality_tier"
            ]["name"]

        self.assertEqual(quoted(), ("Masterwork.", "Masterwork"))
        ThreadFactory(owner=self.sheet, target_trait=Trait.objects.get(name="Enchanting"))
        self.assertEqual(quoted(), ("Divine.", "Divine"))

    @tag("regression")
    def test_a_quote_names_its_costs_in_words(self) -> None:
        """Regression for ``craft quote``, which printed a Python object after "Cost:"."""
        recipe = CraftingRecipe.objects.get(kind=CraftingRecipeKind.FACET_ATTACH)
        recipe.action_point_cost = 3
        recipe.save(update_fields=["action_point_cost"])
        CraftingMaterialRequirementFactory(
            recipe=recipe, item_template=ItemTemplateFactory(name="Moon Silk"), quantity=2
        )
        told = self.telnet(self.ysmay, f"craft quote facet=Glow item=#{self.sword.pk}")
        self.assertIn("Cost: 3 action points (you have ", told)
        self.assertIn(" and 2 Moon Silk (you have 0). You can't do this yet.", told)

    def test_a_facet_is_worked_in_and_out(self) -> None:
        sword = f"#{self.sword.pk}"
        self.assertIn("craft facet <facet> on <item>", self.telnet(self.ysmay, "craft"))
        for line, reply in (
            ("craft bogus", "craft facet <facet> on <item>"),
            ("craft facet Glow", "craft facet <facet> on <item>"),
            ("craft facet Glow on nonesuch", "'nonesuch' not found."),
            ("craft facet Glow on loose stone", "'loose stone' not found."),
            ("craft facet Glow on rock", "'rock' not found."),
            (f"craft facet Nothing on {sword}", "'Nothing' not found."),
            (f"craft quote item={sword}", "Choose a target first."),
            (f"craft quote style=Nothing item={sword}", "'Nothing' not found."),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line))
        # A name that finds nothing is the one shared line, never Evennia's as well.
        self.assertNotTold(self.ysmay, "Could not find")
        self.assertIn(
            "This costs nothing. The best quality you can reach is Fine.",
            self.telnet(self.ysmay, f"craft quote facet=Glow item={sword}"),
        )

        with force_check_outcome(self.botch):
            self.assertIn(
                "The work fails and Glow does not take.",
                self.telnet(self.ysmay, f"craft facet Glow on {sword}"),
            )
        self.assertFalse(ItemFacet.objects.filter(item_instance=self.sword).exists())
        with force_check_outcome(self.ok):
            self.assertIn(
                "You work Glow into plain sword (Common quality).",
                self.telnet(self.ysmay, f"craft facet Glow on {sword}"),
            )
        attached = ItemFacet.objects.get(item_instance=self.sword, facet=self.glow)
        self.assertEqual(attached.attachment_quality_tier.name, "Common")
        self.assertIn(
            "That facet is already attached to this item.",
            self.telnet(self.ysmay, f"craft facet Glow on {sword}"),
        )
        self.assertIn(
            "This item has no remaining facet slots.",
            self.telnet(self.ysmay, f"craft facet Hum on {sword}"),
        )

        inherent = ItemFacetFactory(item_instance=self.sword, facet=FacetFactory(name="Steel"))
        inherent.is_inherent = True
        inherent.save(update_fields=["is_inherent"])
        for line, reply in (
            ("craft removefacet", "craft removefacet <facet>"),
            ("craft removefacet 99999", "'99999' not found."),
            (
                f"craft removefacet {inherent.pk}",
                "That facet is part of what this item is, and cannot be removed.",
            ),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line))
        self.assertIn(
            "You strip Glow from plain sword.",
            self.telnet(self.ysmay, f"craft removefacet {attached.pk}"),
        )
        self.assertIsNotNone(ItemFacet.objects.get(pk=attached.pk).removed_at)
        self.assertIn(
            f"'{attached.pk}' not found.",
            self.telnet(self.ysmay, f"craft removefacet {attached.pk}"),
        )

    def test_a_style_a_new_blade_and_a_cut_stone(self) -> None:
        sword = f"#{self.sword.pk}"
        with force_check_outcome(self.ok):
            self.assertIn(
                "You work Sharp into plain sword (Common quality).",
                self.telnet(self.ysmay, f"craft style Sharp on {sword}"),
            )
        self.assertTrue(
            ItemStyle.objects.filter(item_instance=self.sword, style__name="Sharp").exists()
        )
        self.assertIn(
            "That style is already attached to this item.",
            self.telnet(self.ysmay, f"craft style Sharp on {sword}"),
        )
        self.assertIn(
            "This costs nothing. The best quality you can reach is Fine.",
            self.telnet(self.ysmay, f"craft quote style=Sharp item={sword}"),
        )

        self.assertIn(
            "'Nothing' not found.",
            self.telnet(self.ysmay, "craft create Nothing"),
        )
        with force_check_outcome(self.ok):
            self.assertIn(
                "You craft Fang (Common quality).",
                self.telnet(
                    self.ysmay, "craft create Craftable Dagger name=Fang description=A thin blade"
                ),
            )
        fang = ItemInstance.objects.get(custom_name="Fang")
        self.assertEqual(fang.holder_character_sheet, self.sheet)
        self.assertEqual(fang.custom_description, "A thin blade")
        self.assertEqual(fang.template.name, "Craftable Dagger")
        # A making never fails to make (#2886): a botched blade lands at the floor tier.
        with force_check_outcome(self.botch):
            self.assertIn(
                "You craft Splinter (Common quality).",
                self.telnet(self.ysmay, "craft create Craftable Dagger name=Splinter"),
            )
        self.assertEqual(
            ItemInstance.objects.get(custom_name="Splinter").quality_tier.name, "Common"
        )

        # Until staff author the gem-cut recipe, there is no cutting at all.
        self.assertIn(
            "Crafting is not available yet.", self.telnet(self.ysmay, f"craft cut {sword}")
        )
        CraftingRecipeFactory(
            kind=CraftingRecipeKind.GEM_CUT,
            check_type=CheckTypeFactory(name="Enchanting"),
            skill_trait=Trait.objects.get(name="Enchanting"),
        )
        self.assertIn("That is not a gem.", self.telnet(self.ysmay, f"craft cut {sword}"))
        rough = GemGradeFactory(axis=GemAxis.CUT, label="Rough", sort_order=0)
        GemGradeFactory(axis=GemAxis.CUT, label="Brilliant", sort_order=1)
        stone_object = ObjectDBFactory(
            db_key="garnet", db_typeclass_path="typeclasses.objects.Object"
        )
        stone_object.location = self.ysmay
        stone_object.save()
        stone_template = ItemTemplateFactory(name="garnet", value=40)
        GemDetailsFactory(item_template=stone_template)
        stone = ItemInstanceFactory(
            template=stone_template, holder_character_sheet=self.sheet, game_object=stone_object
        )
        GemInstanceDetailsFactory(item_instance=stone, cut_grade=rough)
        with force_check_outcome(self.ok):
            told = self.telnet(self.ysmay, "craft cut garnet")
        self.assertIn("The cut improves to Brilliant. The stone is now worth", told)
        self.assertEqual(stone.gem_or_none.cut_grade.label, "Brilliant")
        with force_check_outcome(self.botch):
            self.assertIn(
                "The stone shatters! You lose",
                self.telnet(self.ysmay, "craft cut garnet"),
            )
        # A bare stone carries no prose or provenance, so the shattering removes it outright.
        self.assertFalse(ItemInstance.objects.filter(pk=stone.pk).exists())

    def test_no_bench_no_work(self) -> None:
        self.ysmay.location = self.make_room("The Lane")
        self.assertIn(
            "This crafting requires an installed workspace here.",
            self.telnet(self.ysmay, f"craft facet Glow on #{self.sword.pk}"),
        )
        self.assertFalse(ItemFacet.objects.filter(item_instance=self.sword).exists())


class RunningASpyNetwork(JourneyCase):
    """Ysmay leads the Ledger, posts Wren to listen at the docks; Hobb works against her."""

    def setUp(self) -> None:
        super().setUp()
        seed_social_consent_categories()
        for name in ("Intimidation", "Seduction", "Perception"):
            CheckTypeFactory(name=name)
        self.docks = self.make_room("The Docks")
        self.profile = RoomProfileFactory(objectdb=self.docks)
        self.ysmay = self.make_player("Ysmay", room=self.docks)
        self.hobb = self.make_player("Hobb", room=self.docks)
        self.maud = self.make_player("Maud", room=self.docks)
        self.persona = self.ysmay.sheet_data.primary_persona
        self.ledger = OrganizationFactory(name="The Ledger")
        OrganizationMembershipFactory(organization=self.ledger, persona=self.persona, rank=1)
        self.wren = NPCAssetFactory(
            promoter_persona=self.persona, asset_persona=PersonaFactory(name="Wren")
        )
        self.watch_template = CheckTypeFactory(name="Watchfulness")
        self.watch_the_docks = TaskTemplateFactory(
            name="Watch the docks", check_type=self.watch_template
        )
        errand = MissionTemplateFactory(name="Run the message")
        MissionNodeFactory(template=errand, is_entry=True)
        self.run_the_message = TaskTemplateFactory(
            name="Run the message", check_type=self.watch_template, mission_template=errand
        )
        self.win = CheckOutcomeFactory(name="Win", success_level=2)
        self.lose = CheckOutcomeFactory(name="Lose", success_level=-1)
        self.watch(self.ysmay, self.hobb, self.maud)

    def test_tasks_are_issued_dispatched_and_taken(self) -> None:
        self.assertIn("Your networks report nothing.", self.telnet(self.ysmay, "network"))
        for line, reply in (
            ("network issue", "network issue <template> org=<organization>"),
            ("network issue Nothing org=The Ledger", "'Nothing' not found."),
            ("network issue Watch the docks org=Nowhere", "'Nowhere' not found."),
            ("network accept soon", "'soon' not found."),
            ("network accept 99999", "'99999' not found."),
            ("network assign x", "network assign <task>=<agent>"),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line))
        self.assertIn(
            "Only the organization's leadership can issue tasks.",
            self.telnet(self.hobb, "network issue Watch the docks org=The Ledger"),
        )
        self.assertFalse(OrgTask.objects.exists())

        told = self.telnet(self.ysmay, "network issue Watch the docks org=The Ledger")
        task = OrgTask.objects.get(template=self.watch_the_docks)
        self.assertIn(f"Task #{task.pk} issued: Watch the docks.", told)
        self.assertIn(
            f"#{task.pk} [open] Watch the docks (The Ledger)",
            strip_ansi(self.telnet(self.ysmay, "network")),
        )
        self.assertIn(
            "'Nobody' not found.", self.telnet(self.ysmay, f"network assign {task.pk} = Nobody")
        )
        with force_check_outcome(self.win):
            told = self.telnet(self.ysmay, f"network assign {task.pk} = Wren")
        self.assertIn(f"Wren slips away on task #{task.pk}. They report back by", told)
        self.assertEqual(OrgTask.objects.get(pk=task.pk).status, TaskStatus.ASSIGNED)
        self.assertIn(
            "This task already has an assignment or is closed.",
            self.telnet(self.ysmay, f"network assign {task.pk} = Wren"),
        )
        self.assertIn(
            "This task already has an assignment or is closed.",
            self.telnet(self.ysmay, f"network accept {task.pk}"),
        )
        # A task with no mission behind it is an agent's work, not a member's.
        self.telnet(self.ysmay, "network issue Watch the docks org=The Ledger")
        second = OrgTask.objects.filter(template=self.watch_the_docks).exclude(pk=task.pk).get()
        self.assertIn(
            "That task is not ready to resolve.",
            self.telnet(self.ysmay, f"network accept {second.pk}"),
        )

        self.telnet(self.ysmay, "network issue Run the message org=The Ledger")
        errand = OrgTask.objects.get(template=self.run_the_message)
        self.assertIn(
            "Only members of the issuing organization can handle its tasks.",
            self.telnet(self.hobb, f"network accept {errand.pk}"),
        )
        told = self.telnet(self.ysmay, f"network accept {errand.pk}")
        run = MissionInstance.objects.get(template__name="Run the message")
        self.assertIn(
            f"You take task #{errand.pk} yourself. See `mission` for your new run (#{run.pk}).",
            told,
        )
        self.assertEqual(OrgTask.objects.get(pk=errand.pk).status, TaskStatus.ASSIGNED)
        # She runs it herself, so no deadline hangs over it.
        self.assertIsNone(OrgTask.objects.get(pk=errand.pk).deadline)

    def test_a_listener_is_posted_worked_against_and_ushered_out(self) -> None:
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "network post Nobody"))
        told = self.telnet(self.ysmay, "network post Wren")
        post = ListenerPost.objects.get()
        self.assertIn(f"Wren settles in here, ears open (post #{post.pk}).", told)
        self.assertIn(
            "That listener post cannot be created.", self.telnet(self.ysmay, "network post Wren")
        )
        # The room holds one listener, whoever sent the next one.
        NPCAssetFactory(
            promoter_persona=self.hobb.sheet_data.primary_persona,
            asset_persona=PersonaFactory(name="Finch"),
        )
        self.assertIn(
            "That listener post cannot be created.", self.telnet(self.hobb, "network post Finch")
        )
        self.assertIn(
            f"post #{post.pk}: Wren listening (buzz 0/100)",
            strip_ansi(self.telnet(self.ysmay, "network")),
        )
        self.assertIn(
            "There is nothing to collect here.", self.telnet(self.ysmay, "network collect")
        )
        ListenerHarvest.objects.create(
            post=post, secret=SecretFactory(subject_sheet=self.hobb.sheet_data)
        )
        self.assertIn("1 to collect", strip_ansi(self.telnet(self.ysmay, "network")))
        self.assertIn(
            "There is nothing to collect here.", self.telnet(self.hobb, "network collect")
        )
        self.assertIn(
            "Your agent leans close: An Agent's Whisper.",
            self.telnet(self.ysmay, "network collect"),
        )
        self.assertIsNotNone(ListenerHarvest.objects.get().collected_at)
        self.assertIn(
            "There is nothing to collect here.", self.telnet(self.ysmay, "network collect")
        )

        with force_check_outcome(self.lose):
            self.assertIn("You spot nothing out of place.", self.telnet(self.hobb, "network sweep"))
        with force_check_outcome(self.win):
            self.assertIn(
                "Someone here is listening: Wren.", self.telnet(self.hobb, "network sweep")
            )
        self.assertIn(
            "That move is not possible here.", self.telnet(self.ysmay, "network suppress")
        )
        # Working against a player's network is consent-gated, and closed by default.
        self.assertIn(
            "They are not open to that kind of play.", self.telnet(self.hobb, "network suppress")
        )
        self.telnet(self.ysmay, "consent category espionage=everyone")
        with force_check_outcome(self.lose):
            self.assertIn("They don't scare.", self.telnet(self.hobb, "network suppress"))
        self.assertIsNone(ListenerPost.objects.get().suppressed_until)
        with force_check_outcome(self.win):
            self.assertIn("They go pale, and quiet.", self.telnet(self.hobb, "network suppress"))
        self.assertIsNotNone(ListenerPost.objects.get().suppressed_until)

        with force_check_outcome(self.lose):
            self.assertIn("They resist your charms.", self.telnet(self.hobb, "network flip"))
        with force_check_outcome(self.win):
            self.assertIn(
                "They secretly work for you now.",
                self.telnet(self.hobb, "network flip"),
            )
        self.assertEqual(
            ListenerPost.objects.get().flipped_controller, self.hobb.sheet_data.primary_persona
        )
        self.assertTrue(
            NPCAsset.objects.filter(
                promoter_persona=self.hobb.sheet_data.primary_persona,
                asset_persona=self.wren.asset_persona,
            ).exists()
        )
        for line, reply in (
            ("network plant", "network plant <post> about <subject>=<content>"),
            (f"network plant {post.pk} about Nobody = She sold the key", "'Nobody' not found."),
        ):
            self.assertIn(reply, self.telnet(self.hobb, line))
        self.assertIn(
            "That move is not possible here.",
            self.telnet(self.ysmay, f"network plant {post.pk} about Hobb = He sold the key"),
        )
        # A lie about a player asks her All Antagonism setting, friends only until she opens it.
        lie = f"network plant {post.pk} about Ysmay = She sold the key"
        self.assertIn("They are not open to that kind of play.", self.telnet(self.hobb, lie))
        self.assertIsNone(ListenerPost.objects.get().pending_plant)
        tenure = self.ysmay.sheet_data.roster_entry.current_tenure
        set_social_consent_category_rule(
            SocialConsentPreference.objects.get(tenure=tenure),
            SocialConsentCategory.objects.get(key=ANTAGONISM_CATEGORY_KEY),
            ConsentMode.EVERYONE,
        )
        self.assertIn(
            "You plant the lie. The next report they collect will include it.",
            self.telnet(self.hobb, lie),
        )
        self.assertIsNotNone(ListenerPost.objects.get().pending_plant)

        LocationOwnershipFactory(
            on_room=True,
            room_profile=self.profile,
            holder_persona=self.maud.sheet_data.primary_persona,
        )
        self.assertIn("That move is not possible here.", self.telnet(self.hobb, "network clear"))
        self.assertIn(
            "You clear the room (1 ushered out).", self.telnet(self.maud, "network clear")
        )
        self.assertIn("No hangers-on to usher out.", self.telnet(self.maud, "network clear"))
        self.assertIn(
            "No one here seems to be listening.", self.telnet(self.hobb, "network suppress")
        )
        self.assertIn("Your networks report nothing.", self.telnet(self.ysmay, "network"))
        # With Wren gone there is room for another.
        self.assertIn("Finch settles in here", self.telnet(self.hobb, "network post Finch"))

    def seat_wren(self, *, threshold: int = 100, **fields: Any) -> ListenerPost:
        self.telnet(self.ysmay, "network post Wren")
        post = ListenerPost.objects.get()
        post.threshold = threshold
        for field, value in fields.items():
            setattr(post, field, value)
        post.save()
        return post

    @staticmethod
    def a_week_passes(post: ListenerPost) -> int:
        """The weekly sweep runs; returns the post's meter."""
        listener_sweep()
        post.refresh_from_db()
        return post.buzz

    def knows(self, secret: Any) -> bool:
        return SecretKnowledge.objects.filter(
            roster_entry=self.ysmay.sheet_data.roster_entry, secret=secret
        ).exists()

    def test_a_listener_hears_what_happened_there_and_tells_her_in_person(self) -> None:
        """The meter fills from what happened in the room since the last sweep: a little for a
        quiet week (5), more for a scene held there (10) and more for a secret made there (25).
        A full meter spends its threshold on what was caught."""
        post = self.seat_wren(threshold=30)
        self.assertEqual(self.a_week_passes(post), 5)
        self.assertIn(
            "There is nothing to collect here.", self.telnet(self.ysmay, "network collect")
        )

        scene = SceneFactory(location=self.profile)
        secret = author_secret(
            subject_sheet=self.hobb.sheet_data,
            provenance=SecretProvenance.GM_AUTHORED,
            level=2,
            content="<what was said at the docks>",
            scene=scene,
        )
        self.assertEqual(self.a_week_passes(post), 5 + 5 + 10 + 25 - 30)
        self.assertEqual(post.harvests.get().secret, secret)
        # What he has heard once he does not hear again.
        self.assertEqual(self.a_week_passes(post), 15 + 5)

        # She has to go to him: from anywhere else there is nothing to collect.
        self.ysmay.move_to(self.make_room("Far Away"), quiet=True)
        page = self.api(self.account_of(self.ysmay))
        refused = page.post(f"/api/tasking/posts/{post.pk}/collect/")
        self.assertEqual(refused.status_code, 400, refused.data)
        self.assertEqual(
            refused.data["detail"], "You must go to your agent to collect what they hold."
        )
        self.assertFalse(self.knows(secret))
        self.assertIsNone(post.harvests.get().collected_at)
        self.ysmay.move_to(self.docks, quiet=True)
        self.assertIn("Your agent leans close", self.telnet(self.ysmay, "network collect"))
        self.assertTrue(self.knows(secret))
        self.assertFalse(post.harvests.filter(collected_at__isnull=True).exists())

    def test_a_listener_who_is_clumsy_or_scared_hears_nothing(self) -> None:
        post = self.seat_wren(check_type=self.watch_template)
        with force_every_check_outcome(self.lose):
            self.assertEqual(self.a_week_passes(post), 0)  # clumsy
        self.telnet(self.ysmay, "consent category espionage=everyone")
        with force_every_check_outcome(self.win):
            self.telnet(self.hobb, "network suppress")
            # What happens there while he is frightened is lost, not heard late.
            SceneFactory(location=self.profile)
            self.assertEqual(self.a_week_passes(post), 0)  # scared
            post.suppressed_until = None  # the fright has worn off
            post.save(update_fields=["suppressed_until"])
            self.assertEqual(self.a_week_passes(post), 5)

    def test_a_turned_listener_brings_her_the_lie_and_never_the_truth(self) -> None:
        """She cannot tell a planted lie from a real catch: she learns it whatever kind of
        clue it is, on the visit, as she would the truth."""
        post = self.seat_wren(threshold=1)
        truth = author_secret(
            subject_sheet=self.hobb.sheet_data,
            provenance=SecretProvenance.GM_AUTHORED,
            level=2,
            content="<the truth>",
            scene=SceneFactory(location=self.profile),
        )
        self.telnet(self.ysmay, "consent category espionage=everyone")
        # A lie about a player needs that player's All Antagonism setting (#5034).
        self.telnet(self.maud, f"consent category {ANTAGONISM_CATEGORY_KEY}=everyone")
        with force_every_check_outcome(self.win):
            self.telnet(self.hobb, "network flip")
        for mode in (ClueResolution.AUTOMATIC, ClueResolution.RESEARCH):
            with self.subTest(mode):
                self.telnet(
                    self.hobb, f"network plant {post.pk} about Maud = She sold the key ({mode})"
                )
                post.refresh_from_db()
                lie = post.pending_plant
                self.assertEqual(lie.target_secret.provenance, SecretProvenance.ACCUSATION)
                lie.resolution_mode = mode
                lie.save(update_fields=["resolution_mode"])
                self.a_week_passes(post)
                self.telnet(self.ysmay, "network collect")
                self.assertTrue(self.knows(lie.target_secret))
        self.assertFalse(self.knows(truth))


CANT_PLACE = "You can't place who is underneath."


@override_settings(SEED_SAMPLE_CONTENT=True)
class SeeingWhoIsUnderTheMask(JourneyCase):
    """Ysmay wears a stag mask; Hobb, Maud and Wat try to place who is under it."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ensure_perception_check()
        self.lantern = self.make_room("The Lantern")
        self.profile = RoomProfileFactory(objectdb=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.maud = self.make_player("Maud", room=self.lantern)
        self.wat = self.make_player("Wat", room=self.lantern)
        self.success = CheckOutcomeFactory(name="Placed", success_level=2)
        # A bare false name is Trivial at her level, a level under the look's Normal, so a
        # roll at 0 sees through it (#5423); a miss is a level under that.
        self.miss = CheckOutcomeFactory(name="Missed", success_level=-1)
        self.botch = CheckOutcomeFactory(name="Botched", success_level=-2)
        self.watch(self.ysmay, self.hobb, self.maud, self.wat)

    def test_a_mask_is_seen_through_or_not(self) -> None:
        for line, reply in (
            ("identify", "identify[/discreet][/tell] <target>"),
            ("identify Nobody", "'Nobody' not found."),
            ("identify Ysmay", "They wear no mask."),
        ):
            self.assertIn(reply, self.telnet(self.hobb, line))
        self.telnet(self.ysmay, "persona mask Stag Mask")
        self.assertIn("You wear no mask.", self.telnet(self.ysmay, "identify Ysmay"))

        with force_check_outcome(self.miss) as capture:
            self.assertIn(CANT_PLACE, self.telnet(self.hobb, "identify Stag Mask"))
        # Identify reads the look's one roll, Perception (#5423).
        self.assertEqual(capture.check_type.name, "Perception")
        self.assertEqual(PersonaDiscovery.objects.count(), 0)
        # One roll against a face: asking again, or guessing a wrong name, tells the same miss.
        with force_check_outcome(self.success) as capture:
            self.assertIn(CANT_PLACE, self.telnet(self.hobb, "identify Stag Mask"))
            self.assertIn(CANT_PLACE, self.telnet(self.hobb, "identify Stag Mask=Maud"))
        self.assertEqual(capture.calls, [])
        self.assertEqual(PersonaDiscovery.objects.count(), 0)
        # Naming the right person reads the same roll a level higher, which places her.
        with force_check_outcome(self.success) as capture:
            self.assertIn("That is Ysmay.", self.telnet(self.wat, "identify Stag Mask=Ysmay"))
        # Wat's roll, and Ysmay's to notice him studying her face.
        self.assertEqual(len(capture.calls), 2)
        self.assertEqual(PersonaDiscovery.objects.count(), 1)

        # A scene gives each of them a new roll.
        self.telnet(self.hobb, "scene start The Second Hour")
        with force_check_outcome(self.success):
            self.assertIn("That is Ysmay.", self.telnet(self.hobb, "identify Stag Mask"))
        self.assertEqual(PersonaDiscovery.objects.count(), 2)
        self.assertIn("You already know this face.", self.telnet(self.hobb, "identify Stag Mask"))
        self.assertEqual(PersonaDiscovery.objects.count(), 2)

        FunctionaryFactory(
            role=NPCRoleFactory(name="Barkeep"), room=self.profile, name_override="Old Marta"
        )
        # A botch names the wrong person exactly as a success names the right one.
        with force_check_outcome(self.botch):
            self.assertIn("That is Old Marta.", self.telnet(self.maud, "identify Stag Mask"))
        # The repeat of a botch names nobody.
        with force_check_outcome(self.success):
            told = self.telnet(self.maud, "identify Stag Mask")
        self.assertIn(CANT_PLACE, told)
        self.assertNotIn("Old Marta", told)
        self.assertEqual(PersonaDiscovery.objects.count(), 2)

    def test_the_attempt_puts_no_line_in_the_room(self) -> None:
        """The owner ruled out a room line for studying a face (PR #5508): only the masked
        target may notice, privately."""
        self.telnet(self.ysmay, "persona mask Stag Mask")
        self.telnet(self.hobb, "scene start The Masked Hour")
        before = Interaction.objects.count()
        # Hobb's roll, then Ysmay's notice roll: both miss, so nobody is told anything.
        with force_check_outcome(self.miss, self.miss):
            self.telnet(self.hobb, "identify Stag Mask")
        self.assertEqual(Interaction.objects.count(), before)
        self.assertNotIn("Hobb", self.said(self.maud))


class FakeClock:
    """Stands in for ``evennia.utils.delay``: hops run when the test ticks."""

    def __init__(self) -> None:
        self.pending: list[tuple] = []
        self.cancelled = 0

    def delay(self, _seconds, func, *args, **_kwargs):
        self.pending.append((func, args))
        return self

    def cancel(self) -> None:
        self.cancelled += 1
        self.pending.clear()

    def tick(self) -> None:
        func, args = self.pending.pop(0)
        func(*args)


class WalkingAcrossTown(JourneyCase):
    """Ysmay walks from the square to wherever Hobb is, one hop a tick."""

    def setUp(self) -> None:
        super().setUp()
        self.square = self.make_room("The Square")
        self.lane = self.make_room("Tanner's Lane")
        self.market = self.make_room("The Market")
        self.cellar = self.make_room("A Cellar")
        for room in (self.square, self.lane, self.market):
            RoomProfileFactory(objectdb=room, is_public=True)
        self.cellar_profile = RoomProfileFactory(objectdb=self.cellar, is_public=False)
        exit_between("east", self.square, self.lane)
        exit_between("west", self.lane, self.square)
        exit_between("east", self.lane, self.market)
        exit_between("west", self.market, self.lane)
        exit_between("down", self.market, self.cellar)
        exit_between("up", self.cellar, self.market)
        self.ysmay = self.make_player("Ysmay", room=self.square)
        self.hobb = self.make_player("Hobb", room=self.market)
        self.clock = FakeClock()
        patcher = patch("actions.definitions.movement.delay", self.clock.delay)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.watch(self.ysmay, self.hobb)

    def test_she_walks_to_hobb(self) -> None:
        for line, reply in (
            ("travel", "travel stop\ntravel <person>"),
            ("travel Nobody", "'Nobody' not found."),
            ("travel stop", "You aren't traveling anywhere."),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line))
        self.assertIn("You set off.", self.telnet(self.ysmay, "travel Hobb"))
        self.assertEqual(self.ysmay.location, self.square)
        self.clock.tick()
        self.assertEqual(self.ysmay.location, self.lane)
        self.assertNotIn("You arrive.", self.said(self.ysmay))
        self.clock.tick()
        self.assertEqual(self.ysmay.location, self.market)
        self.assertTold(self.ysmay, "You arrive.")
        self.assertEqual(self.clock.pending, [])
        self.assertIn("You're already there.", self.telnet(self.ysmay, "travel Hobb"))

        self.hobb.location = self.cellar
        self.assertIn("There's no clear public path there.", self.telnet(self.ysmay, "travel Hobb"))
        self.assertEqual(self.ysmay.location, self.market)

    def test_she_stops_and_the_way_can_close(self) -> None:
        self.telnet(self.ysmay, "travel Hobb")
        self.assertIn("You stop where you are.", self.telnet(self.ysmay, "travel stop"))
        self.assertEqual(self.clock.cancelled, 1)
        self.assertEqual(self.ysmay.location, self.square)
        self.assertIn("You aren't traveling anywhere.", self.telnet(self.ysmay, "travel stop"))

        self.telnet(self.ysmay, "travel Hobb")
        self.clock.tick()
        self.assertEqual(self.ysmay.location, self.lane)
        market_profile = self.market.room_profile
        market_profile.is_public = False
        market_profile.save(update_fields=["is_public"])
        self.clock.tick()
        self.assertEqual(self.ysmay.location, self.lane)
        self.assertTold(self.ysmay, "Your route stops here: That path is no longer open.")
        self.assertEqual(self.clock.pending, [])
        self.assertIn("You aren't traveling anywhere.", self.telnet(self.ysmay, "travel stop"))

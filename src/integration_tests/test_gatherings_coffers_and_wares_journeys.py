"""Journeys for the actions tranche (#3657, tranche 2, step 2): hosting a gathering,
rising and falling in a covenant, keeping a vault, banking with the house, and
trading in the market square. Each types what a player types or sends what the
web client sends, and asserts what the player was told."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from commands.evennia_overrides.builder import write_description
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from flows.object_states.character_state import CharacterState
from flows.object_states.item_state import ItemState
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.inventory import steal
from integration_tests.harness import JourneyCase
from integration_tests.test_handling_your_things_journeys import effect_pool, wearable
from world.action_points.models import ActionPointPool
from world.areas.factories import AreaFactory
from world.buildings.factories import DecorationKindFactory
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionTemplate
from world.conditions.services import has_condition
from world.consent.constants import ConsentMode
from world.consent.factories import SocialConsentCategoryFactory
from world.covenants.constants import BattleBinding, CovenantType
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantManagerRankFactory,
    CovenantRankFactory,
    CovenantRoleFactory,
)
from world.covenants.models import CharacterCovenantRole
from world.covenants.treasury import covenant_treasury
from world.currency.models import CharacterPurse, OrganizationTreasury
from world.currency.services import get_or_create_purse, get_or_create_treasury, transfer
from world.events.constants import EventStatus, InvitationResponse
from world.events.models import Event, EventGrandeurContribution, EventInvitation
from world.events.services import create_event
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
)
from world.game_clock.factories import GameClockFactory
from world.gm.constants import GMLevel, GMTableStatus
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.gm.models import GMTableMembership
from world.items.crafting.constants import CostConsumption, CraftingRecipeKind
from world.items.crafting.models import (
    CraftedItemRecipe,
    CraftingMaterialRequirement,
    CraftingRecipe,
    LabStationDetails,
)
from world.items.exceptions import DesignAlreadyWritten
from world.items.factories import (
    CraftingRecipeConsequenceFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    MaterialBucketFactory,
    MaterialCategoryFactory,
    install_full_lab_station,
    wire_enchanting_crafting,
)
from world.items.market.models import (
    CraftingServiceOffer,
    FinishingPass,
    MarketSquare,
    MarketStall,
    WareListing,
)
from world.items.market.services import FENCE_RATE_PCT, MATERIAL_SALE_RATE_PCT
from world.items.models import (
    EquippedItem,
    ItemInstance,
    ItemTemplate,
    ItemTemplateAppearanceEffect,
    QualityTier,
)
from world.items.org_vault_models import VaultHolding, VaultTransit
from world.items.services.materialize import set_item_name
from world.items.services.org_vault import get_or_create_org_vault
from world.locations.factories import LocationOwnershipFactory
from world.magic.factories import CharacterAnimaFactory, FacetFactory
from world.mechanics.factories import PropertyFactory
from world.mechanics.models import ObjectProperty
from world.room_features.constants import VAULT_MAX_ITEMS_PER_LEVEL, RoomFeatureServiceStrategy
from world.room_features.factories import RoomFeatureInstanceFactory, RoomFeatureKindFactory
from world.room_features.models import VaultDetails
from world.scenes.models import Interaction, Scene, SceneParticipation
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.stories.constants import GroupStoryRequestStatus, StoryOwner
from world.stories.models import GroupStoryProgress, GroupStoryRequest
from world.traits.factories import CheckOutcomeFactory
from world.vitals.factories import CharacterVitalsFactory

#: What a buyer reads when the crafter has too few action points or too little anima (#5775).
CRAFTER_SPENT = "The crafter has too little energy left for this work. You have not been charged."


def persona_of(character):
    return character.sheet_data.primary_persona


def sheet_of(character):
    return character.sheet_data


def profile_of(room):
    return room.room_profile


def held_item(character, name: str, **template_fields) -> ItemInstance:
    """An item in *character*'s hands as play makes one: a game object in their inventory
    and a row they hold (#4474; an item with no game object never reaches the deposit's
    object branch)."""
    return ItemInstanceFactory(
        template=ItemTemplateFactory(name=name, **template_fields),
        game_object=ObjectDBFactory(db_key=name, location=character),
        holder_character_sheet=sheet_of(character),
    )


def give_coppers(character, amount: int) -> None:
    transfer(
        amount=amount, reason="journey seed", to_purse=get_or_create_purse(sheet_of(character))
    )


def purse_balance(character) -> int:
    purse = get_or_create_purse(sheet_of(character))
    purse.refresh_from_db()
    return purse.balance


class HostingAGathering(JourneyCase):
    """Ysmay hosts the Grand Gala; Hobb is invited, answers, and the evening runs its course."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Feast Hall")
        self.ysmay = self.make_player("Ysmay", room=self.hall)
        self.hobb = self.make_player("Hobb", room=self.hall)
        self.watch(self.hobb)
        self.gala = create_event(
            name="The Grand Gala",
            location_id=profile_of(self.hall).pk,
            scheduled_real_time=timezone.now() + timedelta(days=7),
            host_persona=persona_of(self.ysmay),
        )

    def invitation_for(self, character) -> EventInvitation:
        return EventInvitation.objects.get(event=self.gala, target_persona=persona_of(character))

    @tag("regression")
    def test_an_invitation_in_a_browser_names_the_page_and_no_command(self) -> None:
        """Regression for #6110. The browser was told to type 'event rsvp'."""
        browser = MagicMock(protocol_key="websocket")
        with patch.object(self.hobb.sessions, "all", return_value=[browser]):
            self.telnet(self.ysmay, f"event invite {self.gala.pk} persona=Hobb")
        told = self.said(self.hobb)
        self.assertIn(
            "Ysmay invites you to 'The Grand Gala'. Accept or decline on the event's page.", told
        )
        self.assertNotIn("event rsvp", told)

    def test_an_evening_from_invitation_to_the_last_guest_leaving(self) -> None:
        self.connect_telnet(self.hobb)
        told = self.telnet(self.ysmay, f"event invite {self.gala.pk} persona=Hobb")
        self.assertIn("You invite Hobb to 'The Grand Gala'.", told)
        invitation = self.invitation_for(self.hobb)
        self.assertTold(
            self.hobb,
            f"Ysmay invites you to 'The Grand Gala'. "
            f"To accept, type 'event rsvp {invitation.pk} answer=accept'. "
            f"To decline, type 'event rsvp {invitation.pk} answer=decline'.",
        )

        told = self.telnet(self.hobb, f"event show {self.gala.pk}")
        self.assertIn(f"Event #{self.gala.pk}: The Grand Gala", told)
        self.assertIn(f"[#{invitation.pk}] Persona Hobb", told)
        self.assertIn("pending", told)

        told = self.telnet(self.hobb, f"event rsvp {invitation.pk} answer=accept")
        self.assertIn("You accept the invitation to 'The Grand Gala'.", told)
        invitation.refresh_from_db()
        self.assertEqual(invitation.response, InvitationResponse.ACCEPTED)

        told = self.telnet(self.ysmay, f"event schedule {self.gala.pk}")
        self.assertIn("'The Grand Gala' is now scheduled.", told)
        # A line spoken before the event begins once left the room remembering "no
        # scene", so nothing said after the start was recorded in the event's scene.
        self.telnet(self.hobb, "say Is it time yet?")
        told = self.telnet(self.ysmay, f"event start {self.gala.pk}")
        self.assertIn("'The Grand Gala' has started.", told)
        gala_scene = Scene.objects.get(event=self.gala, is_active=True)
        self.telnet(self.hobb, "say Welcome, all of you.")
        self.assertTrue(
            Interaction.objects.filter(scene=gala_scene, content="Welcome, all of you.").exists()
        )

        # Grandeur comes out of the host's own purse; an empty purse buys none.
        self.assertIn(
            "'category' must be one of: venue, entertainment, favors, decor.",
            self.telnet(self.ysmay, f"event grandeur {self.gala.pk} category=bogus amount=1"),
        )
        self.assertIn(
            "You cannot afford that much grandeur investment.",
            self.telnet(self.ysmay, f"event grandeur {self.gala.pk} category=venue amount=4000"),
        )
        self.assertFalse(EventGrandeurContribution.objects.filter(event=self.gala).exists())
        give_coppers(self.ysmay, 10_000)
        self.assertIn(
            "You invest in the venue of 'The Grand Gala'.",
            self.telnet(self.ysmay, f"event grandeur {self.gala.pk} category=venue amount=4000"),
        )
        spent = EventGrandeurContribution.objects.get(event=self.gala)
        self.assertEqual((spent.category, spent.amount_spent), ("venue", 4000))
        self.assertEqual(spent.contributed_by, persona_of(self.ysmay))
        self.assertEqual(purse_balance(self.ysmay), 6000)

        told = self.telnet(self.hobb, f"event rsvp {invitation.pk} answer=decline")
        self.assertIn("Cannot RSVP to an invitation for an active or finished event.", told)

        told = self.telnet(self.ysmay, f"event complete {self.gala.pk}")
        self.assertIn("'The Grand Gala' is complete.", told)
        self.assertFalse(Scene.objects.filter(event=self.gala, is_active=True).exists())

    def test_the_host_creates_the_event_by_typing_it(self) -> None:
        when = timezone.localtime(timezone.now() + timedelta(days=12)).strftime("%Y-%m-%d %H:%M")
        told = self.telnet(
            self.ysmay, f"event create name=Midwinter Salon room=The Feast Hall when={when}"
        )
        salon = Event.objects.get(name="Midwinter Salon")
        self.assertIn(f"You create the event 'Midwinter Salon' (#{salon.pk}, draft).", told)
        self.assertTrue(
            salon.hosts.filter(persona=persona_of(self.ysmay), is_primary=True).exists()
        )

        told = self.telnet(self.ysmay, "event create name=Nowhere room=The Feast Hall when=soon")
        self.assertIn("Cannot read when='soon' as a time.", told)

    def _type_an_event(self, name: str, *, days: int) -> Event:
        when = timezone.localtime(timezone.now() + timedelta(days=days)).strftime("%Y-%m-%d %H:%M")
        told = self.telnet(self.ysmay, f"event create name={name} room=The Feast Hall when={when}")
        event = Event.objects.get(name=name)
        self.assertIn(f"You create the event '{name}' (#{event.pk}, draft).", told)
        return event

    def _in_game_date(self, event: Event) -> str:
        """The in-game date the event's page shows Ysmay."""
        page = self.api(self.account_of(self.ysmay)).get(f"/api/events/{event.pk}/")
        self.assertEqual(page.status_code, 200, page.content)
        return page.json()["scheduled_ic_display"]

    @tag("regression")
    def test_an_event_made_while_the_clock_is_paused_takes_the_date_it_shows(self) -> None:
        """Regression for #5712. The event's in-game date was the real one."""
        clockless = self._type_an_event("Harvest Table", days=20)
        self.assertEqual(clockless.scheduled_ic_time, clockless.scheduled_real_time)
        GameClockFactory(anchor_ic_time=datetime(1012, 1, 14, 20, tzinfo=UTC), paused=True)

        paused = self._type_an_event("Midwinter Salon", days=12)

        self.assertEqual(self._in_game_date(paused), "Dreaming 14 (1/14/1012)")

        # Running again, ten real days are thirty in-game days at three to one.
        staff = self.api(AccountFactory(is_staff=True))
        self.assertEqual(staff.post("/api/clock/unpause/").status_code, 200)
        running = self._type_an_event("Thawing Supper", days=10)
        self.assertEqual(self._in_game_date(running), "Choosing 13 (2/13/1012)")

    @tag("regression")
    def test_an_event_moved_to_another_day_takes_the_date_of_that_day(self) -> None:
        """Regression for #5712. It kept the in-game date of the day it was moved from."""
        GameClockFactory(anchor_ic_time=datetime(1012, 1, 14, 20, tzinfo=UTC))
        event = self._type_an_event("Midwinter Salon", days=10)
        self.assertEqual(self._in_game_date(event), "Choosing 13 (2/13/1012)")
        host = self.api(self.account_of(self.ysmay))

        moved = host.patch(
            f"/api/events/{event.pk}/",
            {"scheduled_real_time": (event.scheduled_real_time + timedelta(days=2)).isoformat()},
            format="json",
        )
        self.assertEqual(moved.status_code, 200, moved.content)
        self.assertEqual(self._in_game_date(event), "Choosing 19 (2/19/1012)")

        # Another change leaves the date alone.
        host.patch(f"/api/events/{event.pk}/", {"description": "Bring a coat."}, format="json")
        self.assertEqual(self._in_game_date(event), "Choosing 19 (2/19/1012)")

    def test_a_guest_cannot_run_the_host_s_event(self) -> None:
        told = self.telnet(self.hobb, f"event schedule {self.gala.pk}")
        self.assertIn("Only the event host or staff can do that.", told)
        told = self.telnet(self.hobb, f"event invite {self.gala.pk} persona=Ysmay")
        self.assertIn("Only the event host or staff can invite.", told)
        told = self.telnet(self.hobb, f"event cancel {self.gala.pk}")
        self.assertIn("Only the event host or staff can do that.", told)
        self.gala.refresh_from_db()
        self.assertEqual(self.gala.status, EventStatus.DRAFT)

        told = self.telnet(self.ysmay, f"event cancel {self.gala.pk}")
        self.assertIn("'The Grand Gala' has been cancelled.", told)
        told = self.telnet(self.ysmay, f"event cancel {self.gala.pk}")
        self.assertIn("Cannot cancel a completed or already-cancelled event.", told)

    def test_an_invitation_is_only_its_invitee_s_to_answer(self) -> None:
        self.telnet(self.ysmay, f"event invite {self.gala.pk} persona=Hobb")
        invitation = self.invitation_for(self.hobb)
        told = self.telnet(self.ysmay, f"event rsvp {invitation.pk} answer=accept")
        self.assertIn("That invitation is not yours to respond to.", told)
        invitation.refresh_from_db()
        self.assertEqual(invitation.response, InvitationResponse.PENDING)
        told = self.telnet(self.ysmay, f"event invite {self.gala.pk} persona=Hobb")
        self.assertIn("This target is already invited.", told)

        # A guild's invitation is nobody's to answer, and an invitation that is not there
        # is named back.
        guild = OrganizationFactory(name="The Lantern Guild")
        told = self.telnet(self.ysmay, f"event invite {self.gala.pk} org={guild.pk}")
        self.assertIn("You invite The Lantern Guild to 'The Grand Gala'.", told)
        guild_invitation = EventInvitation.objects.get(event=self.gala, target_organization=guild)
        told = self.telnet(self.hobb, f"event rsvp {guild_invitation.pk} answer=accept")
        self.assertIn("Only persona invitations can be RSVP'd.", told)
        told = self.telnet(self.hobb, "event rsvp 999999 answer=accept")
        self.assertIn("Which invitation? Give its number.", told)

    def test_staff_and_the_scene_s_gm_may_run_it_too(self) -> None:
        marrow = self.make_player("Marrow", room=self.hall)
        staff = self.account_of(marrow)
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        told = self.telnet(marrow, f"event schedule {self.gala.pk}")
        self.assertIn("'The Grand Gala' is now scheduled.", told)

        self.telnet(self.ysmay, f"event start {self.gala.pk}")
        gala_scene = Scene.objects.get(event=self.gala, is_active=True)
        told = self.telnet(self.hobb, f"event complete {self.gala.pk}")
        self.assertIn("Only the host, a scene GM, or staff can do that.", told)
        SceneParticipation.objects.update_or_create(
            scene=gala_scene, account=self.account_of(self.hobb), defaults={"is_gm": True}
        )
        told = self.telnet(self.hobb, f"event complete {self.gala.pk}")
        self.assertIn("'The Grand Gala' is complete.", told)
        self.gala.refresh_from_db()
        self.assertEqual(self.gala.status, EventStatus.COMPLETED)

    def test_an_unknown_event_is_named_back(self) -> None:
        told = self.telnet(self.ysmay, "event show 999999")
        self.assertIn("No event #999999 found.", told)
        told = self.telnet(self.ysmay, "event schedule 999999")
        self.assertIn("Which event? Give its number.", told)
        told = self.telnet(self.ysmay, "event schedule")
        self.assertIn("event schedule <event>", told)

    def test_the_web_rsvp_is_the_same_action(self) -> None:
        self.telnet(self.ysmay, f"event invite {self.gala.pk} persona=Hobb")
        invitation = self.invitation_for(self.hobb)
        result = self.web(
            self.hobb,
            "respond_invitation",
            invitation_id=invitation.pk,
            response=InvitationResponse.DECLINED,
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("You decline the invitation to 'The Grand Gala'.", result.detail.message)
        invitation.refresh_from_db()
        self.assertEqual(invitation.response, InvitationResponse.DECLINED)


class RisingAndFallingInACovenant(JourneyCase):
    """Ysmay commands the Iron Banner; Hobb serves in it, rises, and is cast out."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Mustering Yard")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.banner = CovenantFactory(
            name="The Iron Banner",
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
            is_dormant=False,
        )
        self.role = CovenantRoleFactory(name="Shieldbearer", covenant_type=CovenantType.BATTLE)
        self.commander = CovenantManagerRankFactory(covenant=self.banner, name="Commander", tier=1)
        self.veteran = CovenantRankFactory(covenant=self.banner, name="Veteran", tier=2)
        self.soldier = CovenantRankFactory(covenant=self.banner, name="Soldier", tier=3)
        self.ysmay_vow = CharacterCovenantRoleFactory(
            character_sheet=sheet_of(self.ysmay),
            covenant=self.banner,
            covenant_role=self.role,
            rank=self.commander,
        )
        self.hobb_vow = CharacterCovenantRoleFactory(
            character_sheet=sheet_of(self.hobb),
            covenant=self.banner,
            covenant_role=self.role,
            rank=self.soldier,
        )

    def rank_of(self, character) -> str | None:
        row = CharacterCovenantRole.objects.filter(
            character_sheet=sheet_of(character), covenant=self.banner, left_at__isnull=True
        ).first()
        return None if row is None else row.rank.name

    def test_a_soldier_rises_and_is_cast_out(self) -> None:
        told = self.telnet(self.hobb, "covenant")
        self.assertIn("The Iron Banner", told)
        self.assertIn("[Rank: Soldier]", told)

        told = self.telnet(self.hobb, "covenant rank Ysmay=Soldier")
        self.assertIn("You are not able to do that.", told)
        self.assertEqual(self.rank_of(self.ysmay), "Commander")

        told = self.telnet(self.ysmay, "covenant rank Hobb=Veteran")
        self.assertIn("Rank assigned.", told)
        self.assertEqual(self.rank_of(self.hobb), "Veteran")

        told = self.telnet(self.ysmay, "covenant rank Hobb=Marshal")
        self.assertIn("'Marshal' not found.", told)

        told = self.telnet(self.hobb, "covenant kick Ysmay")
        self.assertIn("You are not able to do that.", told)

        told = self.telnet(self.ysmay, "covenant kick Hobb")
        self.assertIn("You remove them from the covenant.", told)
        self.assertIsNone(self.rank_of(self.hobb))
        told = self.telnet(self.hobb, "covenant")
        self.assertIn("You are not a member of any covenant.", told)

    def test_command_passes_before_the_commander_may_leave(self) -> None:
        told = self.telnet(self.ysmay, "covenant leave")
        self.assertIn("The covenant must keep at least one member who can manage ranks.", told)
        self.assertEqual(self.rank_of(self.ysmay), "Commander")

        told = self.telnet(self.ysmay, "covenant transfer Hobb")
        self.assertIn("The top rank passes to them.", told)
        self.assertEqual(self.rank_of(self.hobb), "Commander")
        self.assertEqual(self.rank_of(self.ysmay), "Soldier")

        told = self.telnet(self.ysmay, "covenant leave")
        self.assertIn("You leave the covenant.", told)
        self.assertIsNone(self.rank_of(self.ysmay))

    def test_the_banners_are_raised_and_lowered(self) -> None:
        told = self.telnet(self.ysmay, "covenant engage")
        self.assertIn("You engage your covenant role.", told)
        told = self.telnet(self.ysmay, "covenant disengage")
        self.assertIn("You disengage your covenant role.", told)
        told = self.telnet(self.ysmay, "covenant standdown")
        self.assertIn("The banners are lowered; the covenant stands down.", told)
        told = self.telnet(self.ysmay, "covenant engage")
        self.assertIn("This battle covenant is dormant", told)

    def test_the_coffers_take_from_anyone_and_pay_out_by_rank(self) -> None:
        give_coppers(self.hobb, 500)
        told = self.telnet(self.hobb, "covenant deposit 200")
        self.assertIn("You add your coin to the covenant's coffers.", told)
        self.assertEqual(purse_balance(self.hobb), 300)
        treasury = covenant_treasury(self.banner)
        treasury.refresh_from_db()
        self.assertEqual(treasury.balance, 200)

        told = self.telnet(self.hobb, "covenant withdraw 100")
        self.assertIn(
            "Your rank does not carry the authority to spend from the covenant treasury.", told
        )
        told = self.telnet(self.ysmay, "covenant withdraw 100")
        self.assertIn("You draw coin from the covenant's coffers.", told)
        self.assertEqual(purse_balance(self.ysmay), 100)

        told = self.telnet(self.hobb, "covenant deposit 900")
        self.assertIn("The covenant treasury transfer could not be completed.", told)
        self.assertEqual(purse_balance(self.hobb), 300)
        told = self.telnet(self.hobb, "covenant deposit a-purse")
        self.assertIn("'amount' must be a whole number of 1 or more.", told)

        result = self.web(
            self.hobb, "deposit_covenant_funds", covenant_id=self.banner.pk, amount=50
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(purse_balance(self.hobb), 250)

    def test_an_outsider_has_no_covenant_to_act_in(self) -> None:
        tam = self.make_player("Tam", room=self.room)
        told = self.telnet(tam, "covenant")
        self.assertIn("You are not a member of any covenant.", told)
        told = self.telnet(tam, "covenant deposit 10")
        self.assertIn("You are not a member of any covenant.", told)
        give_coppers(tam, 50)
        result = self.web(tam, "deposit_covenant_funds", covenant_id=self.banner.pk, amount=10)
        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, f"'{self.banner.pk}' not found.")
        self.assertEqual(purse_balance(tam), 50)

    def test_the_web_names_the_covenant_and_never_the_vow(self) -> None:
        # The web client sends only the covenant and the amount; a vow named on the wire
        # (as the telnet path passes it) is not trusted, since a forged POST could name
        # anyone's.
        treasury = covenant_treasury(self.banner)
        treasury.balance = 500
        treasury.save(update_fields=["balance"])
        result = self.web(
            self.ysmay, "withdraw_covenant_funds", covenant_id=self.banner.pk, amount=25
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(purse_balance(self.ysmay), 25)
        treasury.refresh_from_db()
        self.assertEqual(treasury.balance, 475)

        # A vow named on the wire is ignored: the act is the actor's own, never Hobb's.
        hobbs_purse = purse_balance(self.hobb)
        for key in ("deposit_covenant_funds", "withdraw_covenant_funds"):
            result = self.web(self.ysmay, key, membership=self.hobb_vow.pk, amount=10)
            self.assertTrue(result.detail.success, key)
        self.assertEqual(purse_balance(self.hobb), hobbs_purse)
        treasury.refresh_from_db()
        self.assertEqual(treasury.balance, 475)

    def test_the_covenant_asks_for_a_gm_and_one_answers(self) -> None:
        self.assertIn(
            "Your covenant rank does not let you request a GM.",
            self.telnet(self.hobb, "covenant request-gm We need a GM"),
        )
        told = self.telnet(self.ysmay, "covenant request-gm We need a GM to run our story")
        request = GroupStoryRequest.objects.get(covenant=self.banner)
        self.assertIn(f"Your covenant's request for a GM has been posted (#{request.pk}).", told)
        self.assertEqual(request.status, GroupStoryRequestStatus.PENDING)
        self.assertEqual(request.message, "We need a GM to run our story")
        self.assertEqual(request.requested_by_account_id, self.ysmay.db_account.pk)
        self.assertIn(
            "Only the person who posted this request or a member whose rank can request a GM "
            "can withdraw it.",
            self.telnet(self.hobb, "covenant withdraw-gm-request"),
        )

        # Every GM sees the open ask in the queue; one with an active table answers it.
        ravenna = self.make_player("Ravenna", room=self.room)
        table = GMTableFactory(
            gm=GMProfileFactory(account=ravenna.db_account), status=GMTableStatus.ACTIVE
        )
        queue = self.api(ravenna.db_account).get("/api/stories/gm-queue/")
        self.assertEqual(queue.status_code, 200, queue.content)
        self.assertIn(request.pk, [row["request_id"] for row in queue.data["open_group_requests"]])
        # The same queue on the line: the dashboard counts the open ask and names the banner.
        told = strip_ansi(self.telnet(ravenna, "gm dashboard"))
        self.assertIn("GM Dashboard:", told)
        self.assertIn(f"[{table.pk}] {table.name}", told)
        self.assertIn("Open group requests: 1", told)
        self.assertIn(f"[{request.pk}] The Iron Banner", told)
        self.assertIn("gm claim <request>", self.telnet(ravenna, "gm frobnicate"))
        self.assertIn("gm claim <request>", self.telnet(ravenna, "gm claim"))
        tam = self.make_player("Tam", room=self.room)
        self.assertIn(
            "You must have a GM profile to use this command.", self.telnet(tam, "gm dashboard")
        )
        # Staff see which tables sit idle; a player has no such verb.
        self.assertIn("is not available", self.telnet(tam, "gm idle"))
        marrow = self.make_player("Marrow", room=self.room)
        staff = self.account_of(marrow)
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        # The verb's lock reads the account's permissions ahead of the character's.
        staff.permissions.add("Admin")
        self.assertIn(f"[{table.pk}] {table.name}", strip_ansi(self.telnet(marrow, "gm idle")))
        self.assertIn(
            "You must have a GM profile to claim a group story request.",
            self.telnet(tam, f"gm claim {request.pk}"),
        )
        self.assertIn(
            "'request' must be a whole number of 1 or more.",
            self.telnet(ravenna, "gm claim abc"),
        )
        told = self.telnet(ravenna, f"gm claim {request.pk}")
        self.assertIn("You claim The Iron Banner's request;", told)
        request.refresh_from_db()
        self.assertEqual(request.status, GroupStoryRequestStatus.ACCEPTED)
        self.assertEqual(request.claimed_by_id, table.gm_id)
        story = request.created_story
        self.assertEqual((story.owner, story.primary_table_id), (StoryOwner.GROUP, table.pk))
        self.assertTrue(GroupStoryProgress.objects.filter(story=story, gm_table=table).exists())
        seated = set(
            GMTableMembership.objects.filter(table=table, left_at__isnull=True).values_list(
                "persona_id", flat=True
            )
        )
        self.assertIn(persona_of(self.ysmay).pk, seated)
        self.assertIn(persona_of(self.hobb).pk, seated)

        # A later ask can be taken back by whoever posted it, and only while it is open.
        self.telnet(self.ysmay, "covenant request-gm Round two")
        self.assertIn(
            "You withdraw The Iron Banner's request for a GM.",
            self.telnet(self.ysmay, "covenant withdraw-gm-request"),
        )
        self.assertEqual(
            GroupStoryRequest.objects.filter(
                covenant=self.banner, status=GroupStoryRequestStatus.WITHDRAWN
            ).count(),
            1,
        )
        self.assertIn(
            "That covenant has no open request for a GM.",
            self.telnet(self.ysmay, "covenant withdraw-gm-request"),
        )

    def test_an_equal_is_not_hers_to_remove(self) -> None:
        self.hobb_vow.rank = self.commander
        self.hobb_vow.save(update_fields=["rank"])
        told = self.telnet(self.ysmay, "covenant kick Hobb")
        self.assertIn("You can only remove members ranked below you.", told)
        self.assertEqual(self.rank_of(self.hobb), "Commander")

    def test_the_lines_that_go_nowhere(self) -> None:
        self.assertIn("covenant engage <covenant>", self.telnet(self.ysmay, "covenant frobnicate"))
        self.assertIn(
            "'The Velvet Hand' not found.",
            self.telnet(self.ysmay, "covenant engage The Velvet Hand"),
        )
        self.assertIn(
            "covenant kick <target> [in <covenant>]", self.telnet(self.ysmay, "covenant kick")
        )
        self.assertIn(
            "covenant rank <target>=<rank> [in <covenant>]",
            self.telnet(self.ysmay, "covenant rank"),
        )
        self.assertIn(
            "covenant transfer <target> [in <covenant>]",
            self.telnet(self.ysmay, "covenant transfer"),
        )
        # Sworn to two banners, she must say which one she means.
        second = CovenantFactory(
            name="The Second Banner",
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
            is_dormant=False,
        )
        CharacterCovenantRoleFactory(
            character_sheet=sheet_of(self.ysmay),
            covenant=second,
            covenant_role=self.role,
            rank=CovenantRankFactory(covenant=second, name="Marcher", tier=3),
        )
        self.assertIn(
            "Choose a target first.",
            self.telnet(self.ysmay, "covenant engage"),
        )
        self.assertIn(
            "You engage your covenant role.",
            self.telnet(self.ysmay, "covenant engage The Second Banner"),
        )
        self.assertTrue(
            CharacterCovenantRole.objects.filter(
                character_sheet=sheet_of(self.ysmay), covenant=second, engaged=True
            ).exists()
        )

    def test_a_dormant_banner_cannot_be_raised(self) -> None:
        self.banner.is_dormant = True
        self.banner.save(update_fields=["is_dormant"])
        told = self.telnet(self.ysmay, "covenant engage")
        self.assertIn("This battle covenant is dormant", told)
        engaged = CharacterCovenantRole.objects.filter(pk=self.ysmay_vow.pk).values_list(
            "engaged", flat=True
        )
        self.assertEqual(list(engaged), [False])


class KeepingAVault(JourneyCase):
    """Ysmay founded the vault in her own strongroom; who may open it is hers to say."""

    def setUp(self) -> None:
        super().setUp()
        self.strongroom = self.make_room("The Strongroom")
        self.ysmay = self.make_player("Ysmay", room=self.strongroom)
        self.hobb = self.make_player("Hobb", room=self.strongroom)
        LocationOwnershipFactory(
            on_room=True,
            room_profile=profile_of(self.strongroom),
            holder_persona=persona_of(self.ysmay),
        )
        kind = RoomFeatureKindFactory(service_strategy=RoomFeatureServiceStrategy.VAULT)
        instance = RoomFeatureInstanceFactory(
            room_profile=profile_of(self.strongroom), feature_kind=kind, level=1
        )
        self.vault = VaultDetails.objects.create(
            feature_instance=instance,
            founder_persona=persona_of(self.ysmay),
            max_items=VAULT_MAX_ITEMS_PER_LEVEL,
        )
        self.guild = OrganizationFactory(name="The Lantern Guild")

    def test_the_founder_grants_and_revokes_access(self) -> None:
        told = self.telnet(self.ysmay, "vault status")
        self.assertIn("Vault (Level 1): 0/20 items. Founder: Ysmay.", told)

        told = self.telnet(self.ysmay, "vault access add Hobb")
        self.assertIn("Access granted to Hobb.", told)
        told = self.telnet(self.ysmay, "vault access add/org The Lantern Guild")
        self.assertIn("Access granted to The Lantern Guild.", told)
        told = self.telnet(self.ysmay, "vault access list")
        self.assertIn("Vault access list (2 entries):", told)

        told = self.telnet(self.ysmay, "vault access remove Hobb")
        self.assertIn("Access revoked from Hobb.", told)
        told = self.telnet(self.ysmay, "vault access remove Hobb")
        self.assertIn("That is not a valid target. Hobb is not on the access list.", told)
        told = self.telnet(self.ysmay, "vault access add Nobody")
        self.assertIn("'Nobody' not found.", told)

    def test_only_the_room_s_holder_controls_the_vault(self) -> None:
        told = self.telnet(self.hobb, "vault access add Hobb")
        self.assertIn("You are not able to do that.", told)
        told = self.telnet(self.hobb, "vault access list")
        self.assertIn("You are not able to do that.", told)

    def test_a_room_without_a_vault_says_so(self) -> None:
        parlour = self.make_room("The Parlour")
        self.hobb.location = parlour
        told = self.telnet(self.hobb, "vault status")
        self.assertIn("That cannot be done now. There is no vault here.", told)
        told = self.telnet(self.hobb, "vault access add Ysmay")
        self.assertIn("That cannot be done now. There is no vault here.", told)


class BankingWithTheHouse(JourneyCase):
    """House Coffers keeps its vault and treasury behind a bank; rank decides who draws.

    These actions have no telnet verb; the web client dispatches them.
    """

    def setUp(self) -> None:
        super().setUp()
        self.bank = self.make_room("The Counting House")
        self.parlour = self.make_room("The Parlour")
        self.ysmay = self.make_player("Ysmay", room=self.bank)
        self.hobb = self.make_player("Hobb", room=self.bank)
        self.house = OrganizationFactory(name="House Coffers")
        OrganizationMembershipFactory(
            organization=self.house, persona=persona_of(self.ysmay), rank=1
        )
        OrganizationMembershipFactory(
            organization=self.house, persona=persona_of(self.hobb), rank=5
        )
        kind = RoomFeatureKindFactory(
            name="Bank Access", service_strategy=RoomFeatureServiceStrategy.BANK
        )
        RoomFeatureInstanceFactory(room_profile=profile_of(self.bank), feature_kind=kind, level=1)
        self.ring = held_item(self.ysmay, "Signet Ring")

    def test_an_item_goes_into_the_vault_and_comes_back_out_by_rank(self) -> None:
        self.ysmay.location = self.parlour
        result = self.web(
            self.ysmay,
            "vault_deposit",
            organization_id=self.house.pk,
            item_instance_id=self.ring.pk,
        )
        self.assertFalse(result.detail.success)
        self.assertIn("There is no bank access here.", result.detail.message)

        self.ysmay.location = self.bank
        result = self.web(
            self.ysmay,
            "vault_deposit",
            organization_id=self.house.pk,
            item_instance_id=self.ring.pk,
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("is now in House Coffers's vault.", result.detail.message)
        self.ring.refresh_from_db()
        self.assertIsNone(self.ring.holder_character_sheet)
        self.assertIsNone(self.ring.game_object)  # custody is the row; the ring is still there
        self.assertEqual(list(self.ysmay.carried_items), [])

        result = self.web(
            self.hobb,
            "vault_withdraw",
            organization_id=self.house.pk,
            item_instance_id=self.ring.pk,
        )
        self.assertFalse(result.detail.success)
        self.assertIn(
            "You do not have the standing to withdraw from this vault.", result.detail.message
        )

        result = self.web(
            self.ysmay,
            "vault_withdraw",
            organization_id=self.house.pk,
            item_instance_id=self.ring.pk,
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("from House Coffers's vault.", result.detail.message)
        self.ring.refresh_from_db()
        self.assertEqual(self.ring.holder_character_sheet_id, sheet_of(self.ysmay).pk)
        self.assertEqual(self.ring.game_object.location, self.ysmay)  # back in her hands
        self.assertEqual(list(self.ysmay.carried_items), [self.ring])

    def test_the_treasury_pays_out_to_the_head_of_house_only(self) -> None:
        transfer(amount=500, reason="journey seed", to_treasury=get_or_create_treasury(self.house))
        result = self.web(self.hobb, "treasury_withdraw", organization_id=self.house.pk, amount=100)
        self.assertFalse(result.detail.success)
        self.assertIn(
            "You do not have the standing to spend from this treasury.", result.detail.message
        )

        result = self.web(
            self.ysmay, "treasury_withdraw", organization_id=self.house.pk, amount=100
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("from House Coffers's treasury.", result.detail.message)
        self.assertEqual(purse_balance(self.ysmay), 100)

        result = self.web(self.ysmay, "treasury_withdraw", organization_id=self.house.pk, amount=-5)
        self.assertFalse(result.detail.success)
        self.assertIn("amount must be a positive whole number.", result.detail.message)
        result = self.web(
            self.ysmay, "treasury_withdraw", organization_id=self.house.pk, amount=5000
        )
        self.assertFalse(result.detail.success)
        self.assertIn("Insufficient funds", result.detail.message)
        for bad_amount in ("abc", None):
            result = self.web(
                self.ysmay, "treasury_withdraw", organization_id=self.house.pk, amount=bad_amount
            )
            self.assertFalse(result.detail.success, bad_amount)
            self.assertIn("amount must be a positive whole number.", result.detail.message)

        self.ysmay.location = self.parlour
        result = self.web(self.ysmay, "treasury_withdraw", organization_id=self.house.pk, amount=10)
        self.assertFalse(result.detail.success)
        self.assertIn("There is no bank access here.", result.detail.message)
        self.assertEqual(purse_balance(self.ysmay), 100)

    def test_only_what_she_holds_goes_into_the_vault(self) -> None:
        stranger_ring = ItemInstanceFactory(template=ItemTemplateFactory(name="Stranger's Ring"))
        result = self.web(
            self.ysmay,
            "vault_deposit",
            organization_id=self.house.pk,
            item_instance_id=stranger_ring.pk,
        )
        self.assertFalse(result.detail.success)
        self.assertIn("You can only deposit an item you hold.", result.detail.message)
        result = self.web(
            self.ysmay, "vault_deposit", organization_id=self.house.pk, item_instance_id=999999
        )
        self.assertFalse(result.detail.success)
        self.assertIn("No such item.", result.detail.message)
        result = self.web(
            self.ysmay, "vault_deposit", organization_id=999999, item_instance_id=self.ring.pk
        )
        self.assertFalse(result.detail.success)
        self.assertIn("No such organization.", result.detail.message)
        self.assertFalse(VaultHolding.objects.exists())

    def open_transit(self, carrier, name: str) -> ItemInstance:
        """A stone the house's collector carries home, owed to its vault."""
        stone = held_item(carrier, name)
        VaultTransit.objects.create(
            vault=self.vault, item_instance=stone, carrier_character_sheet=sheet_of(carrier)
        )
        return stone

    def open_transits(self):
        return VaultTransit.objects.filter(vault=self.vault, resolved_at__isnull=True)

    def deliver(self, carrier, **kwargs):
        return self.web(carrier, "deliver_collection", organization_id=self.house.pk, **kwargs)

    def test_the_collector_brings_the_take_home(self) -> None:  # noqa: PLR0915
        self.vault = get_or_create_org_vault(self.house)
        self.ysmay.location = self.parlour
        result = self.deliver(self.ysmay)
        self.assertFalse(result.detail.success)
        self.assertIn("There is no bank access here.", result.detail.message)

        self.ysmay.location = self.bank
        result = self.deliver(self.ysmay)
        self.assertFalse(result.detail.success)
        self.assertIn("You carry nothing owed to House Coffers.", result.detail.message)

        first = self.open_transit(self.ysmay, "Garnet")
        second = self.open_transit(self.ysmay, "Jasper")
        result = self.deliver(self.ysmay)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("You deliver 2 item(s) to House Coffers's vault.", result.detail.message)
        self.assertEqual(VaultHolding.objects.filter(vault=self.vault).count(), 2)
        self.assertFalse(self.open_transits().exists())
        first.refresh_from_db()
        self.assertIsNone(first.holder_character_sheet)
        self.assertIsNone(first.game_object)  # the stone survives as a row in the vault

        # Keeping a stone back needs the house's consent as well as her own nerve; with no
        # embezzlement consent category seeded, nobody can give it.
        kept = self.open_transit(self.ysmay, "Opal")
        honest = self.open_transit(self.ysmay, "Agate")
        result = self.deliver(self.ysmay, keep_item_ids=[kept.pk])
        self.assertFalse(result.detail.success)
        self.assertIn(
            "Skimming this house's collection is not on the table.", result.detail.message
        )
        self.assertEqual(self.open_transits().count(), 2)

        # The carrier never answers for herself: the highest-ranked piloted member
        # besides her decides, and that is Hobb. His list is empty, so he refuses until he
        # puts her on it.
        SocialConsentCategoryFactory(key="embezzlement", default_mode=ConsentMode.ALLOWLIST)
        result = self.deliver(self.ysmay, keep_item_ids=[kept.pk])
        self.assertFalse(result.detail.success)
        self.assertIn(
            "Skimming this house's collection is not on the table.", result.detail.message
        )
        told = self.telnet(self.hobb, "consent whitelist add Ysmay to embezzlement")
        self.assertIn("Ysmay", told)
        result = self.deliver(self.ysmay, keep_item_ids=[second.pk])
        self.assertFalse(result.detail.success)
        self.assertIn("You can keep only items that you carry", result.detail.message)
        self.assertEqual(self.open_transits().count(), 2)
        result = self.deliver(self.ysmay, keep_item_ids=[kept.pk])
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("You deliver 1 item(s) to House Coffers's vault.", result.detail.message)
        kept.refresh_from_db()
        self.assertEqual(kept.holder_character_sheet_id, sheet_of(self.ysmay).pk)
        honest.refresh_from_db()
        self.assertIsNone(honest.holder_character_sheet)
        self.assertEqual(VaultHolding.objects.filter(vault=self.vault).count(), 3)

        # A stone sold on the way home is not yanked out of the buyer's hands.
        sold = self.open_transit(self.ysmay, "Beryl")
        sold.holder_character_sheet = sheet_of(self.hobb)
        sold.save(update_fields=["holder_character_sheet"])
        result = self.deliver(self.ysmay)
        self.assertFalse(result.detail.success)
        self.assertIn("You must still be carrying all of the take", result.detail.message)
        self.assertEqual(self.open_transits().count(), 1)
        sold.holder_character_sheet = sheet_of(self.ysmay)
        sold.save(update_fields=["holder_character_sheet"])

        # A plain deposit before the delivery leaves the transit to close cleanly.
        result = self.web(
            self.ysmay, "vault_deposit", organization_id=self.house.pk, item_instance_id=sold.pk
        )
        self.assertTrue(result.detail.success, result.detail.message)
        result = self.deliver(self.ysmay)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(VaultHolding.objects.filter(item_instance=sold).count(), 1)
        self.assertFalse(self.open_transits().exists())


class TradingInTheSquare(JourneyCase):
    """Lantern Square: Ysmay buys nails from the ironmonger and sells a ring of her own make."""

    def setUp(self) -> None:
        super().setUp()
        self.square_room = self.make_room("Lantern Square")
        profile = profile_of(self.square_room)
        profile.area = AreaFactory(level=20)
        profile.save()
        self.ysmay = self.make_player("Ysmay", room=self.square_room)
        self.hobb = self.make_player("Hobb", room=self.square_room)
        self.square = MarketSquare.objects.create(name="Lantern Square", area=profile.area)
        self.ironmonger = MarketStall.objects.create(square=self.square, name="The Ironmonger")
        self.nails = self.ironmonger.stock_listings.create(
            template=ItemTemplateFactory(name="Iron Nails"), price=30
        )

    def test_browsing_and_buying_stock(self) -> None:
        give_coppers(self.ysmay, 100)
        # The browse is coloured for telnet; read it as the player sees it.
        told = strip_ansi(self.telnet(self.ysmay, "market"))
        self.assertIn("Lantern Square", told)
        self.assertIn(f"The Ironmonger (stall #{self.ironmonger.pk})", told)
        self.assertIn(f"[{self.nails.pk}] Iron Nails", told)
        self.assertIn("30c", told)

        told = self.telnet(self.ysmay, f"market/buy {self.nails.pk}")
        self.assertIn("You buy Iron Nails for 30 coppers.", told)
        self.assertEqual(purse_balance(self.ysmay), 70)
        self.assertTrue(
            ItemInstance.objects.filter(
                holder_character_sheet=sheet_of(self.ysmay), template__name="Iron Nails"
            ).exists()
        )

        told = self.telnet(self.hobb, f"market/buy {self.nails.pk}")
        self.assertIn("Insufficient funds", told)
        told = self.telnet(self.hobb, "market/buy 999999")
        self.assertIn("'999999' not found.", told)
        told = self.telnet(self.hobb, "market/buy")
        self.assertIn("market buy <listing>", told)

    def test_a_ware_of_her_own_make_changes_hands(self) -> None:
        give_coppers(self.hobb, 100)
        bench = MarketStall.objects.create(
            square=self.square, name="Ysmay's Bench", owner_persona=persona_of(self.ysmay)
        )
        ring = held_item(self.ysmay, "Plain Ring")
        ring.crafter_character_sheet = sheet_of(self.ysmay)
        ring.save(update_fields=["crafter_character_sheet"])

        told = self.telnet(self.ysmay, f"market/list {bench.pk}=Plain Ring price=40")
        self.assertIn("Plain Ring listed at 40 coppers.", told)
        listing = bench.ware_listings.get(item_instance=ring)

        told = self.telnet(self.ysmay, f"market/buyware {listing.pk}")
        self.assertIn("It is already yours.", told)

        told = self.telnet(self.hobb, f"market/buyware {listing.pk}")
        self.assertIn("You buy Plain Ring for 40 coppers.", told)
        finishing_pass = FinishingPass.objects.get(listing=listing)
        self.assertIn(f"Finish it with 'market/finish {finishing_pass.pk} name=<name>", told)
        self.assertEqual(purse_balance(self.hobb), 60)
        self.assertEqual(purse_balance(self.ysmay), 40)

        told = self.telnet(
            self.hobb,
            f"market/finish {finishing_pass.pk} name=The Moth Ring "
            "description=A ring stamped with a moth.",
        )
        self.assertIn("The Moth Ring is finished.", told)
        ring.refresh_from_db()
        self.assertEqual(ring.custom_name, "The Moth Ring")
        self.assertEqual(ring.holder_character_sheet_id, sheet_of(self.hobb).pk)

        told = self.telnet(
            self.hobb, f"market/finish {finishing_pass.pk} name=Again description=Twice."
        )
        self.assertIn("That piece is already finished.", told)

    def test_there_is_no_market_in_the_parlour(self) -> None:
        parlour = self.make_room("The Parlour")
        self.hobb.location = parlour
        told = self.telnet(self.hobb, "market")
        self.assertIn("There is no market square here.", told)

    def test_bulk_materials_sell_from_anywhere(self) -> None:
        cordwood = MaterialCategoryFactory(name="Cordwood")
        MaterialBucketFactory(
            character_sheet=sheet_of(self.ysmay), material_category=cordwood, value=500
        )
        coins = 200 * MATERIAL_SALE_RATE_PCT // 100
        result = self.web(
            self.ysmay, "sell_materials", material_category_id=cordwood.pk, amount=200
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn(f"You sell 200 worth of Cordwood for {coins} coppers.", result.detail.message)
        self.assertEqual(purse_balance(self.ysmay), coins)

        result = self.web(
            self.ysmay, "sell_materials", material_category_id=cordwood.pk, amount=5000
        )
        self.assertFalse(result.detail.success)
        self.assertIn("There is not enough of that material.", result.detail.message)
        for bad_amount in (0, "lots", None):
            result = self.web(
                self.ysmay, "sell_materials", material_category_id=cordwood.pk, amount=bad_amount
            )
            self.assertFalse(result.detail.success, bad_amount)
            self.assertIn("Sell how much?", result.detail.message)
        result = self.web(self.ysmay, "sell_materials", amount=100)
        self.assertFalse(result.detail.success)
        self.assertIn("Sell what?", result.detail.message)
        self.assertEqual(purse_balance(self.ysmay), coins)


FED = "Fed"


class WhatIsBoughtArrives(JourneyCase):
    """One market, varied per test: Corwen the tailor has a bench in the square and a shop
    down the lane, a cookshop sells pies, and Linnet comes with 500 coppers (#5757)."""

    PURSE = 500
    PIE_PRICE = 30
    COAT_PRICE = 100
    CUT_PERCENT = 10
    FEE = 40

    keys: dict[str, int]

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        square_room = cls.make_room("Lantern Square")
        profile = profile_of(square_room)
        profile.area = AreaFactory(level=20)
        profile.save()
        corwen = cls.make_player("Corwen", room=square_room)
        linnet = cls.make_player("Linnet", room=square_room)
        give_coppers(linnet, cls.PURSE)
        square = MarketSquare.objects.create(name="Lantern Square", area=profile.area)

        cookshop = MarketStall.objects.create(square=square, name="The Cookshop")
        pie = cookshop.stock_listings.create(
            template=ItemTemplateFactory(
                name="Hot Pie", is_consumable=True, max_charges=2, on_use_pool=effect_pool(FED)
            ),
            price=cls.PIE_PRICE,
        )

        guild = OrganizationFactory(name="The Needle Guild")
        bench = MarketStall.objects.create(
            square=square,
            name="Corwen's Bench",
            owner_persona=persona_of(corwen),
            host_org=guild,
            cut_percent=cls.CUT_PERCENT,
        )
        coat = wearable(corwen, "Plain Coat")
        coat.crafter_character_sheet = sheet_of(corwen)
        coat.save(update_fields=["crafter_character_sheet"])

        shop = cls.make_room("Corwen's Shop")
        station = install_full_lab_station(profile_of(shop))
        recipe = wire_enchanting_crafting(base_difficulty_level=0)
        offer = CraftingServiceOffer.objects.create(
            crafter_persona=persona_of(corwen),
            recipe_kind=CraftingRecipeKind.FACET_ATTACH,
            shop_room=profile_of(shop),
            fee=cls.FEE,
        )
        belt = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Plain Belt", facet_capacity=1),
            game_object=ObjectDBFactory(db_key="Plain Belt", location=linnet),
            holder_character_sheet=sheet_of(linnet),
        )
        cls.keys = {
            "square": square.pk,
            "square_room": square_room.pk,
            "shop": shop.pk,
            "corwen": corwen.pk,
            "linnet": linnet.pk,
            "pie": pie.pk,
            "guild": guild.pk,
            "bench": bench.pk,
            "coat": coat.pk,
            "station": station.pk,
            "recipe": recipe.pk,
            "offer": offer.pk,
            "belt": belt.pk,
            "kestrel": FacetFactory(name="Kestrel").pk,
        }
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    # -- the scenario, read fresh ---------------------------------------------

    def thing(self, name: str) -> ObjectDB:
        """A room or a character of the scenario."""
        return ObjectDB.objects.get(pk=self.keys[name])

    def item(self, name: str) -> ItemInstance:
        return ItemInstance.objects.get(pk=self.keys[name])

    @staticmethod
    def pack(character: ObjectDB) -> list[str]:
        """What the web inventory lists for *character*, by name."""
        return sorted(item.display_name for item in character.carried_items)

    def list_the_coat(self) -> WareListing:
        told = self.telnet(
            self.thing("corwen"),
            f"market/list {self.keys['bench']}=Plain Coat price={self.COAT_PRICE}",
        )
        self.assertIn("Plain Coat listed", told)
        return WareListing.objects.get(item_instance_id=self.keys["coat"])

    def commission(self) -> str:
        with force_check_outcome(CheckOutcomeFactory(name="Ok", success_level=2)):
            return self.telnet(
                self.thing("linnet"),
                f"market/commission {self.keys['offer']}=Plain Belt target={self.keys['kestrel']}",
            )

    def assertPurse(self, character: ObjectDB, amount: int) -> None:  # noqa: N802
        """The shared purse object and the stored row both hold ``amount``."""
        sheet_id = sheet_of(character).pk
        shared = get_or_create_purse(sheet_of(character)).balance
        stored = (
            CharacterPurse.objects.filter(character_sheet_id=sheet_id)
            .values_list("balance", flat=True)
            .get()
        )
        self.assertEqual((shared, stored), (amount, amount))

    def assertNothingWasPaid(self) -> None:  # noqa: N802
        """After a refusal both purses are as they were, and still are after the next payment."""
        linnet, corwen = self.thing("linnet"), self.thing("corwen")
        self.assertPurse(linnet, self.PURSE)
        self.assertPurse(corwen, 0)
        linnet.location = self.thing("square_room")
        self.assertIn("You buy Hot Pie", self.telnet(linnet, f"market/buy {self.keys['pie']}"))
        give_coppers(corwen, 5)
        self.assertPurse(linnet, self.PURSE - self.PIE_PRICE)
        self.assertPurse(corwen, 5)

    # -- goods that arrive ----------------------------------------------------

    @tag("regression")
    def test_a_pie_from_the_cookshop_is_in_her_pack_and_can_be_eaten(self) -> None:
        """Regression for #5757. A bought pie was in no inventory and had no uses."""
        linnet = self.thing("linnet")
        self.assertEqual(self.pack(linnet), ["Plain Belt"])
        told = self.telnet(linnet, f"market/buy {self.keys['pie']}")
        self.assertIn(f"You buy Hot Pie for {self.PIE_PRICE} coppers.", told)
        self.assertEqual(self.pack(linnet), ["Hot Pie", "Plain Belt"])
        self.assertIn("Hot Pie", self.telnet(linnet, "inventory"))

        self.telnet(linnet, "use Hot Pie")
        self.assertTrue(has_condition(linnet, ConditionTemplate.objects.get(name=FED)))
        self.assertEqual(ItemInstance.objects.get(template__name="Hot Pie").charges, 1)
        # The last bite uses it up.
        self.telnet(linnet, "use Hot Pie")
        self.assertEqual(self.pack(linnet), ["Plain Belt"])

        result = self.web(linnet, "market_buy_stock", listing_id=self.keys["pie"])
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.pack(linnet), ["Hot Pie", "Plain Belt"])

    @tag("regression")
    def test_a_drink_and_a_dye_from_a_stall_have_all_their_uses(self) -> None:
        """Regression for #5757. A bought drink or dye was in no inventory and had no uses."""
        linnet = self.thing("linnet")
        hair = FormTraitFactory(name="hair_color", is_cosmetic=True)
        black, red = (FormTraitOptionFactory(trait=hair, name=name) for name in ("black", "red"))
        form = CharacterFormFactory(character=sheet_of(linnet))
        worn = CharacterFormValueFactory(form=form, trait=hair, option=black)
        cider = ItemTemplateFactory(
            name="Mulled Cider",
            is_consumable=True,
            max_charges=3,
            on_use_pool=effect_pool("Warmed"),
        )
        dye = ItemTemplateFactory(name="Madder Dye", is_consumable=True, max_charges=2)
        ItemTemplateAppearanceEffect.objects.create(
            item_template=dye, trait=hair, target_option=red
        )

        stall = MarketStall.objects.get(name="The Cookshop")
        for template, uses in ((cider, 3), (dye, 2)):
            listing = stall.stock_listings.create(template=template, price=self.PIE_PRICE)
            told = self.telnet(linnet, f"market/buy {listing.pk}")
            self.assertIn(f"You buy {template.name} for {self.PIE_PRICE} coppers.", told)
            self.assertIn(template.name, self.telnet(linnet, "inventory"))
            for left in range(uses - 1, 0, -1):
                self.assertIn(
                    f"You use {template.name}.", self.telnet(linnet, f"use {template.name}")
                )
                self.assertEqual(ItemInstance.objects.get(template=template).charges, left)
            # The last use empties it, and nothing is left to use.
            self.assertIn(f"You use {template.name}.", self.telnet(linnet, f"use {template.name}"))
            self.assertEqual(self.pack(linnet), ["Plain Belt"])
            self.assertIn(
                f"'{template.name}' not found.", self.telnet(linnet, f"use {template.name}")
            )
        self.assertTrue(has_condition(linnet, ConditionTemplate.objects.get(name="Warmed")))
        worn.refresh_from_db()
        self.assertEqual(worn.option, red)

    @tag("regression")
    def test_a_coat_bought_from_its_maker_leaves_him_and_dresses_her(self) -> None:
        """Regression for #5757. The seller kept a sold piece and could still wear it."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        self.telnet(corwen, "wear Plain Coat")
        listing = self.list_the_coat()
        self.assertEqual(self.pack(corwen), ["Plain Coat"])
        result = self.web(linnet, "market_buy_ware", listing_id=listing.pk)
        self.assertTrue(result.detail.success, result.detail.message)

        self.assertEqual(self.pack(corwen), [])
        self.assertFalse(EquippedItem.objects.filter(item_instance=self.item("coat")).exists())
        self.assertIn("'Plain Coat' not found.", self.telnet(corwen, "wear Plain Coat"))
        self.assertEqual(self.pack(linnet), ["Plain Belt", "Plain Coat"])
        self.telnet(linnet, "wear Plain Coat")
        self.assertTrue(EquippedItem.objects.filter(character=sheet_of(linnet)).exists())
        cut = self.COAT_PRICE * self.CUT_PERCENT // 100
        self.assertPurse(linnet, self.PURSE - self.COAT_PRICE)
        self.assertPurse(corwen, self.COAT_PRICE - cut)
        self.assertEqual(
            OrganizationTreasury.objects.get(organization_id=self.keys["guild"]).balance, cut
        )

    @tag("regression")
    def test_a_sold_bag_leaves_what_the_seller_keeps_in_it(self) -> None:
        """Regression for #5757. The ring in the seller's bag went to the buyer with the bag."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        satchel = held_item(corwen, "Satchel", is_container=True, container_capacity=5)
        satchel.is_open = True
        satchel.crafter_character_sheet = sheet_of(corwen)
        satchel.save(update_fields=["is_open", "crafter_character_sheet"])
        ring = held_item(corwen, "Ring")
        self.telnet(corwen, "put Ring in Satchel")
        self.assertEqual(ring.contained_in, satchel)
        self.telnet(corwen, f"market/list {self.keys['bench']}=Satchel price={self.COAT_PRICE}")
        listing = WareListing.objects.get(item_instance=satchel)

        told = self.telnet(linnet, f"market/buyware {listing.pk}")
        self.assertIn("You buy Satchel", told)
        self.assertEqual(self.pack(linnet), ["Plain Belt", "Satchel"])
        self.assertEqual(self.pack(corwen), ["Plain Coat", "Ring"])
        self.assertIsNone(ring.contained_in)
        self.assertEqual(ring.holder_character_sheet_id, sheet_of(corwen).pk)
        self.assertIn("You drop Ring.", self.telnet(corwen, "drop Ring"))

    @tag("regression")
    def test_what_the_buyer_keeps_in_a_sold_bag_goes_along(self) -> None:
        """Regression for a sold bag that emptied out the buyer's own things. Linnet's belt in
        Corwen's bag landed in Corwen's pack when she bought the bag."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        satchel = held_item(corwen, "Satchel", is_container=True, container_capacity=5)
        satchel.is_open = True
        satchel.crafter_character_sheet = sheet_of(corwen)
        satchel.save(update_fields=["is_open", "crafter_character_sheet"])
        self.telnet(corwen, "drop Satchel")
        self.telnet(linnet, "put Plain Belt in Satchel")
        self.telnet(corwen, "get Satchel")
        self.assertEqual(self.item("belt").contained_in, satchel)
        self.telnet(corwen, f"market/list {self.keys['bench']}=Satchel price={self.COAT_PRICE}")
        listing = WareListing.objects.get(item_instance=satchel)

        self.assertIn("You buy Satchel", self.telnet(linnet, f"market/buyware {listing.pk}"))
        self.assertEqual(self.item("belt").contained_in, satchel)
        self.assertEqual(self.pack(corwen), ["Plain Coat"])
        told = self.telnet(linnet, "get Plain Belt from Satchel")
        self.assertIn("You take Plain Belt out.", told)

    @tag("regression")
    def test_a_sale_waits_for_a_trade_of_the_same_piece(self) -> None:
        """Regression for #5757. The sale locks the piece's row, as a trade does, before it asks
        whose it is. One connection runs a test, so this reads the lock itself."""
        listing = self.list_the_coat()
        with CaptureQueriesContext(connection) as asked:
            told = self.telnet(self.thing("linnet"), f"market/buyware {listing.pk}")
        self.assertIn("You buy Plain Coat", told)
        locks = [
            query["sql"]
            for query in asked
            if 'FROM "arxii_iteminstance"' in query["sql"] and "FOR UPDATE" in query["sql"]
        ]
        self.assertIn(f'"arxii_iteminstance"."id" = {self.keys["coat"]}', " ".join(locks))

    @tag("regression")
    def test_what_a_recycled_coat_gives_back_can_be_given_away(self) -> None:
        """Regression for #5757. The materials of a recycled piece were in no inventory."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        recipe = CraftingRecipe.objects.get(pk=self.keys["recipe"])
        CraftingMaterialRequirement.objects.create(
            recipe=recipe, item_template=ItemTemplateFactory(name="Wool Bolt"), quantity=4
        )
        CraftedItemRecipe.objects.create(
            item_instance=self.item("coat"),
            recipe=recipe,
            quality_tier=QualityTier.objects.get(name="Common"),
        )
        self.assertEqual(self.pack(corwen), ["Plain Coat"])
        client = self.api(self.account_of(corwen))
        answer = client.post(f"/api/items/inventory/{self.keys['coat']}/recycle/")
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual([name for name, _amount in answer.json()["salvaged"]], ["Wool Bolt"])
        self.assertEqual(self.pack(corwen), ["Wool Bolt"])
        self.telnet(corwen, "give Wool Bolt to Linnet")
        self.assertEqual(self.pack(corwen), [])
        self.assertEqual(self.pack(linnet), ["Plain Belt", "Wool Bolt"])

    @tag("regression")
    def test_a_keepsake_a_gm_grants_is_in_her_pack(self) -> None:
        """Regression for #5757. A granted item was in no inventory and had no uses."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        self.assertEqual(self.pack(linnet), ["Plain Belt"])
        GMProfileFactory(account=self.account_of(corwen), level=GMLevel.JUNIOR)
        result = self.web(corwen, "grant_item", target_name="Linnet", template_name="Hot Pie")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.pack(linnet), ["Hot Pie", "Plain Belt"])
        self.telnet(linnet, "use Hot Pie")
        self.assertTrue(has_condition(linnet, ConditionTemplate.objects.get(name=FED)))

    @tag("regression")
    def test_a_stolen_coat_leaves_the_list_of_the_one_it_was_taken_from(self) -> None:
        """Regression for #5757. The robbed character's inventory still listed the piece.

        Taken from a downed body, which ``steal`` allows and no typed line or web wire can
        name yet, so this one calls the service.
        """
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        self.assertEqual(self.pack(corwen), ["Plain Coat"])
        SocialConsentCategoryFactory(key="theft", default_mode=ConsentMode.EVERYONE)
        with patch("world.vitals.services.can_act", return_value=False):
            steal(
                CharacterState(linnet, context=SceneDataManager()),
                ItemState(self.item("coat"), context=SceneDataManager()),
            )
        self.assertEqual(self.pack(corwen), [])
        self.assertEqual(self.pack(linnet), ["Plain Belt", "Plain Coat"])

    @tag("regression")
    def test_a_piece_placed_in_a_room_leaves_the_pack(self) -> None:
        """Regression for #5757. The placed piece stayed in the inventory of its owner."""
        corwen = self.thing("corwen")
        self.telnet(corwen, "wear Plain Coat")
        LocationOwnershipFactory(
            on_room=True,
            room_profile=profile_of(self.thing("square_room")),
            holder_persona=persona_of(corwen),
        )
        DecorationKindFactory(
            name="Hung Coat", crafted_item_template=ItemTemplate.objects.get(name="Plain Coat")
        )
        result = self.web(
            corwen, "place_room_fixture", kind="Hung Coat", item_instance_id=self.keys["coat"]
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.pack(corwen), [])
        self.assertEqual(list(corwen.equipped_items), [])

    @tag("regression")
    def test_a_worn_coat_comes_off_when_it_goes_into_a_bag(self) -> None:
        """Regression for #5757. A coat packed into a bag was still worn."""
        corwen = self.thing("corwen")
        sack = held_item(corwen, "Sack").template
        sack.is_container = True
        sack.container_capacity = 5
        sack.save(update_fields=["is_container", "container_capacity"])
        corwen.carried_items.invalidate()
        self.telnet(corwen, "wear Plain Coat")
        self.assertEqual(len(list(corwen.equipped_items)), 1)
        self.telnet(corwen, "put Plain Coat in Sack")
        self.assertEqual(self.item("coat").contained_in.template.name, "Sack")
        self.assertFalse(EquippedItem.objects.filter(item_instance=self.item("coat")).exists())
        self.assertEqual(list(corwen.equipped_items), [])

    # -- work ordered in the shop ---------------------------------------------

    @tag("regression")
    def test_the_shop_takes_an_order_while_its_crafter_is_away(self) -> None:
        """Regression for #5757. The station was looked for where the crafter was."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        linnet.location = self.thing("shop")
        for away in (self.thing("square_room"), None):
            with self.subTest(away=away):
                corwen.location = away
                station = LabStationDetails.objects.get(pk=self.keys["station"])
                worn_from = station.durability
                before = get_or_create_purse(sheet_of(linnet)).balance
                self.item("belt").item_facets.all().delete()
                self.assertIn(f"for {self.FEE} coppers", self.commission())
                self.assertEqual(station.durability, worn_from - 1)
                self.assertTrue(self.item("belt").item_facets.filter(facet__name="Kestrel"))
                self.assertPurse(linnet, before - self.FEE)

    @tag("regression")
    def test_work_that_goes_wrong_spares_a_crafter_nobody_is_playing(self) -> None:
        """Regression for #5757. A botch in the shop struck down a crafter who was offline. It
        still wears the station, spends the material and marks the shop."""
        corwen, linnet, shop = self.thing("corwen"), self.thing("linnet"), self.thing("shop")
        linnet.location = shop
        CharacterVitalsFactory(character_sheet=sheet_of(corwen), health=50, base_max_health=50)
        botch = CheckOutcomeFactory(name="Botch", success_level=-2)
        mishap = ConsequenceFactory(
            outcome_tier=botch, label="It catches fire", character_loss=True
        )
        burned = ConditionTemplateFactory(name="Burned")
        ConsequenceEffectFactory(
            consequence=mishap,
            effect_type=EffectType.APPLY_CONDITION,
            target=EffectTarget.SELF,
            condition_template=burned,
        )
        scorched = PropertyFactory(name="Scorched")
        ConsequenceEffectFactory(
            consequence=mishap,
            effect_type=EffectType.ADD_PROPERTY,
            target=EffectTarget.LOCATION,
            property=scorched,
            property_value=1,
        )
        recipe = CraftingRecipe.objects.get(kind=CraftingRecipeKind.FACET_ATTACH)
        CraftingRecipeConsequenceFactory(
            recipe=recipe, consequence=mishap, cost_consumption=CostConsumption.FULL
        )
        wool = ItemTemplateFactory(name="Wool Bolt")
        CraftingMaterialRequirement.objects.create(recipe=recipe, item_template=wool, quantity=1)
        station = LabStationDetails.objects.get(pk=self.keys["station"])

        def order_it() -> None:
            held_item(linnet, "Wool Bolt")
            linnet.carried_items.invalidate()
            worn_from = station.durability
            with force_check_outcome(botch):
                told = self.telnet(
                    linnet,
                    f"market/commission {self.keys['offer']}=Plain Belt "
                    f"target={self.keys['kestrel']}",
                )
            self.assertIn(f"{self.FEE} coppers", told)
            self.assertEqual(station.durability, worn_from - 1)
            self.assertNotIn("Wool Bolt", self.pack(linnet))
            self.assertTrue(ObjectProperty.objects.filter(object=shop, property=scorched).exists())

        corwen.location = None
        order_it()
        vitals = sheet_of(corwen).vitals
        self.assertEqual(vitals.health, 50)
        self.assertFalse(has_condition(corwen, burned))

        # With Corwen's player at the keyboard the same botch lands on him.
        ObjectProperty.objects.filter(object=shop).delete()
        corwen.location = shop
        with patch.object(corwen.sessions, "count", return_value=1):
            order_it()
        self.assertLess(vitals.health, 50)
        self.assertTrue(has_condition(corwen, burned))

    @tag("regression")
    def test_work_offered_for_nothing_can_be_ordered(self) -> None:
        """Regression for #5757. An offer with no fee refused every order."""
        linnet = self.thing("linnet")
        linnet.location = self.thing("shop")
        offer = CraftingServiceOffer.objects.get(pk=self.keys["offer"])
        offer.fee = 0
        offer.save(update_fields=["fee"])
        self.assertIn("for 0 coppers", self.commission())
        self.assertTrue(self.item("belt").item_facets.filter(facet__name="Kestrel"))
        self.assertPurse(linnet, self.PURSE)

    @tag("regression")
    def test_a_refused_order_costs_nothing(self) -> None:
        """Regression for #5757. A refused order left the fee paid in memory."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        linnet.location = corwen.location = self.thing("shop")
        station = LabStationDetails.objects.get(pk=self.keys["station"])
        station.durability = 0
        station.save(update_fields=["durability"])
        self.assertIn("needs repair first", self.commission())
        self.assertNothingWasPaid()

    @tag("regression")
    def test_an_order_short_of_material_costs_nothing(self) -> None:
        """Regression for #5757. The materials were checked after the fee was paid."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        linnet.location = corwen.location = self.thing("shop")
        CraftingMaterialRequirement.objects.create(
            recipe_id=self.keys["recipe"],
            item_template=ItemTemplateFactory(name="Wool Bolt"),
            quantity=1,
        )
        self.assertIn("You do not have the required materials.", self.commission())
        self.assertNothingWasPaid()

    @tag("regression")
    def test_an_order_beyond_the_crafters_means_says_whose_they_are(self) -> None:
        """Regression for #5775. The buyer read the crafter's points as if they were theirs."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        linnet.location = corwen.location = self.thing("shop")
        pool = ActionPointPool.get_or_create_for_character(corwen)
        pool.current = 3
        pool.save(update_fields=["current"])
        CharacterAnimaFactory(character=sheet_of(corwen), current=2)
        for cost, own_line in (
            ({"action_point_cost": 10}, "You need 10 action points but only have 3."),
            ({"action_point_cost": 0, "anima_cost": 5}, "You need 5 anima but only have 2."),
        ):
            with self.subTest(cost=cost):
                recipe = CraftingRecipe.objects.get(pk=self.keys["recipe"])
                for field, value in cost.items():
                    setattr(recipe, field, value)
                recipe.save(update_fields=list(cost))
                self.assertEqual(self.commission().strip(), CRAFTER_SPENT)
                self.assertFalse(self.item("belt").item_facets.exists())
                self.assertPurse(linnet, self.PURSE)
                # Corwen at his own bench reads his own numbers, ordering from himself too.
                self.assertEqual(self.crafts_for_himself(corwen), [own_line, own_line])
        self.assertNothingWasPaid()

    def crafts_for_himself(self, corwen: ObjectDB) -> list[str]:
        """What Corwen reads for work on his own coat: at his bench, then as his own buyer."""
        template = self.item("coat").template
        template.facet_capacity = 1
        template.save(update_fields=["facet_capacity"])
        coat, kestrel = self.keys["coat"], self.keys["kestrel"]
        bench = self.web(corwen, "craft_attach_facet", item_instance=coat, facet=kestrel)
        order = self.web(
            corwen,
            "market_service_craft",
            offer_id=self.keys["offer"],
            item_instance_id=coat,
            target_id=kestrel,
        )
        return [bench.detail.message, order.detail.message]

    @tag("regression")
    def test_an_order_for_work_nobody_set_up_costs_nothing(self) -> None:
        """Regression for #5757. An order with no recipe behind it raised after the fee."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        linnet.location = corwen.location = self.thing("shop")
        CraftingRecipe.objects.filter(kind=CraftingRecipeKind.FACET_ATTACH).delete()
        self.assertIn("Crafting is not available yet.", self.commission())
        self.assertNothingWasPaid()

    @tag("regression")
    def test_a_name_too_long_to_keep_costs_nothing(self) -> None:
        """Regression for #5757. The name was refused by the database, after the fee."""
        linnet = self.thing("linnet")
        linnet.location = self.thing("shop")
        refusal = "A name can be at most 255 characters long."
        with force_check_outcome(CheckOutcomeFactory(name="Ok", success_level=2)):
            result = self.web(
                linnet,
                "market_service_craft",
                offer_id=self.keys["offer"],
                item_instance_id=self.keys["belt"],
                target_id=self.keys["kestrel"],
                name="x" * 256,
            )
        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, refusal)
        self.assertEqual(self.item("belt").custom_name, "")
        self.assertNothingWasPaid()

        listing = self.list_the_coat()
        self.web(linnet, "market_buy_ware", listing_id=listing.pk)
        right = FinishingPass.objects.get(listing=listing)
        result = self.web(linnet, "market_finish_ware", finishing_pass_id=right.pk, name="x" * 256)
        self.assertEqual(result.detail.message, refusal)
        self.assertEqual(self.item("coat").custom_name, "")

    @tag("regression")
    def test_a_late_name_does_not_write_over_the_next_owners_words(self) -> None:
        """Regression for the right to name a bought coat. Linnet gave the coat away unnamed,
        Corwen wrote its name and description, and her late name replaced his words."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        listing = self.list_the_coat()
        self.telnet(linnet, f"market/buyware {listing.pk}")
        right = FinishingPass.objects.get(listing=listing)
        self.telnet(linnet, "give Plain Coat to Corwen")
        self.order_words(name="Kestrel Coat", description="Grey wool, and a bird at the collar.")

        for words in ({"name": "Rag"}, {"description": "A rag."}):
            result = self.web(linnet, "market_finish_ware", finishing_pass_id=right.pk, **words)
            coat = self.item("coat")
            self.assertEqual(
                (coat.custom_name, coat.custom_description),
                ("Kestrel Coat", "Grey wool, and a bird at the collar."),
            )
            self.assertFalse(result.detail.success)
            self.assertEqual(result.detail.message, DesignAlreadyWritten.user_message)
        self.assertEqual(self.item("coat").designer_character_sheet, sheet_of(corwen))
        self.assertEqual(self.waiting(linnet), [])

    @tag("regression")
    def test_a_late_finish_does_not_take_the_next_owners_credit(self) -> None:
        """Regression for the designer of a bought coat. Corwen wrote only its name, and
        Linnet's late description made her its designer and locked him out of his words."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        listing = self.list_the_coat()
        self.telnet(linnet, f"market/buyware {listing.pk}")
        right = FinishingPass.objects.get(listing=listing)
        self.telnet(linnet, "give Plain Coat to Corwen")
        self.assertEqual([row["id"] for row in self.waiting(linnet)], [right.pk])
        self.order_words(name="Kestrel Coat")

        self.assertEqual(self.waiting(linnet), [])
        told = self.telnet(linnet, f"market/finish {right.pk} description=A rag.")
        self.assertIn(DesignAlreadyWritten.user_message, told)
        coat = self.item("coat")
        self.assertEqual(coat.custom_description, "")
        self.assertEqual(coat.designer_character_sheet, sheet_of(corwen))

    @tag("regression")
    def test_a_piece_with_no_blank_left_stops_waiting_for_a_name(self) -> None:
        """Regression for a piece listed as waiting when its buyer could write neither field.
        Staff had named and described it, which credits no designer."""
        linnet = self.thing("linnet")
        listing = self.list_the_coat()
        self.web(linnet, "market_buy_ware", listing_id=listing.pk)
        set_item_name(self.item("coat"), "Kestrel Coat")
        self.assertEqual(len(self.waiting(linnet)), 1)
        write_description(self.item("coat").game_object, "Grey wool.", edited_by=None)
        self.assertEqual(self.waiting(linnet), [])

    def order_words(self, **words: str) -> None:
        """Corwen, holding the coat, orders work on it at his shop and writes on it."""
        corwen = self.thing("corwen")
        template = self.item("coat").template
        template.facet_capacity = 1
        template.save(update_fields=["facet_capacity"])
        corwen.location = self.thing("shop")
        give_coppers(corwen, self.FEE)
        with force_check_outcome(CheckOutcomeFactory(name="Ok", success_level=2)):
            result = self.web(
                corwen,
                "market_service_craft",
                offer_id=self.keys["offer"],
                item_instance_id=self.keys["coat"],
                target_id=self.keys["kestrel"],
                **words,
            )
        self.assertTrue(result.detail.success, result.detail.message)

    def waiting(self, character: ObjectDB) -> list[dict]:
        """The pieces the Market page lists for *character* as waiting for a name."""
        client = self.api(self.account_of(character))
        answer = client.get(
            "/api/items/finishing-passes/", headers={"X-Character-ID": str(character.pk)}
        )
        self.assertEqual(answer.status_code, 200, answer.content)
        return answer.json()["results"]

    @tag("regression")
    def test_a_piece_is_not_used_up_as_its_own_material(self) -> None:
        """Regression for #5757. The belt being worked on was consumed, after the fee."""
        linnet = self.thing("linnet")
        linnet.location = self.thing("shop")
        CraftingMaterialRequirement.objects.create(
            recipe_id=self.keys["recipe"],
            item_template=ItemTemplate.objects.get(name="Plain Belt"),
            quantity=1,
        )
        self.assertIn("You do not have the required materials.", self.commission())
        self.assertEqual(self.pack(linnet), ["Plain Belt"])
        self.assertNothingWasPaid()

    # -- sales that are refused -----------------------------------------------

    @tag("regression")
    def test_a_stall_whose_host_takes_the_whole_price_still_sells(self) -> None:
        """Regression for #5757. The seller's share of nothing was refused after the hand-over."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        bench = MarketStall.objects.get(pk=self.keys["bench"])
        bench.cut_percent = 100
        bench.save(update_fields=["cut_percent"])
        listing = self.list_the_coat()
        self.assertIn("You buy Plain Coat", self.telnet(linnet, f"market/buyware {listing.pk}"))
        self.assertEqual(self.pack(linnet), ["Plain Belt", "Plain Coat"])
        self.assertPurse(linnet, self.PURSE - self.COAT_PRICE)
        self.assertPurse(corwen, 0)

    @tag("regression")
    def test_a_listing_with_no_price_moves_nothing(self) -> None:
        """Regression for #5757. The piece changed hands in memory before it was refused."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        listing = self.list_the_coat()
        listing.price = 0
        listing.save(update_fields=["price"])
        self.telnet(linnet, f"market/buyware {listing.pk}")
        self.assertEqual(self.pack(corwen), ["Plain Coat"])
        self.assertEqual(self.item("coat").holder_character_sheet, sheet_of(corwen))
        self.assertNothingWasPaid()

    @tag("regression")
    def test_a_coat_she_can_pay_for_only_in_part_costs_nothing(self) -> None:
        """Regression for #5757. The seller's share was paid before the stall's cut was refused."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        listing = self.list_the_coat()
        # Enough for the seller's share (90 of 100) and not for the guild's cut.
        listing.price = self.PURSE + 20
        listing.save(update_fields=["price"])
        told = self.telnet(linnet, f"market/buyware {listing.pk}")
        self.assertIn("Insufficient funds", told)
        self.assertEqual(self.pack(corwen), ["Plain Coat"])
        self.assertIsNone(WareListing.objects.get(pk=listing.pk).sold_at)
        self.assertNothingWasPaid()

    @tag("regression")
    def test_a_coat_its_maker_no_longer_has_is_not_sold(self) -> None:
        """Regression for #5757. A piece the seller had dropped or given away could be sold."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        listing = self.list_the_coat()
        refusal = "The seller no longer has that piece."
        self.telnet(corwen, "drop Plain Coat")
        self.assertIn(refusal, self.telnet(linnet, f"market/buyware {listing.pk}"))
        self.telnet(corwen, "get Plain Coat")
        hobb = self.make_player("Hobb", room=self.thing("square_room"))
        self.telnet(corwen, "give Plain Coat to Hobb")
        self.assertIn(refusal, self.telnet(linnet, f"market/buyware {listing.pk}"))
        self.assertEqual(self.pack(hobb), ["Plain Coat"])
        self.assertNothingWasPaid()

    @tag("regression")
    def test_a_coat_has_one_listing(self) -> None:
        """Regression for #5757. Listing a listed piece again ended in an error."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        listing = self.list_the_coat()
        again = f"market/list {self.keys['bench']}=Plain Coat price=5"
        self.assertIn("That piece is already listed.", self.telnet(corwen, again))
        self.telnet(linnet, f"market/buyware {listing.pk}")
        self.telnet(linnet, "give Plain Coat to Corwen")
        self.assertIn("That piece has already sold.", self.telnet(corwen, again))
        self.assertEqual(WareListing.objects.count(), 1)

    # -- naming what she bought -----------------------------------------------

    @tag("regression")
    def test_a_piece_that_waits_for_a_name_is_listed_until_it_has_one(self) -> None:
        """Regression for #5757. The web had no way to find or name an unfinished piece."""
        corwen, linnet = self.thing("corwen"), self.thing("linnet")
        listing = self.list_the_coat()
        self.web(linnet, "market_buy_ware", listing_id=listing.pk)

        row = {
            "id": FinishingPass.objects.get(listing=listing).pk,
            "listing": listing.pk,
            "item_instance": self.keys["coat"],
            "item_name": "Plain Coat",
        }
        self.assertEqual(self.waiting(linnet), [row])
        self.assertEqual(self.waiting(corwen), [])
        result = self.web(
            linnet, "market_finish_ware", finishing_pass_id=row["id"], name="The Grey Rider"
        )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.waiting(linnet), [])
        self.assertIn("The Grey Rider", self.pack(linnet))
        self.assertEqual(self.api().get("/api/items/finishing-passes/").status_code, 403)

    # -- the fence ------------------------------------------------------------

    @tag("regression")
    def test_the_fence_buys_only_where_it_stands(self) -> None:
        """Regression for #5757. The fence bought from anywhere in the world."""
        linnet = self.thing("linnet")
        # The area's second market square, which the room's first one must not hide.
        dock = MarketSquare.objects.create(
            name="Shadow Dock", area=MarketSquare.objects.get(pk=self.keys["square"]).area
        )
        fence = MarketStall.objects.create(
            square=dock,
            name="The Back Door",
            stall_kind=MarketStall.StallKind.FENCE,
        )
        belt = ItemTemplate.objects.get(name="Plain Belt")
        belt.value = 50
        belt.save(update_fields=["value"])
        linnet.location = self.thing("shop")
        for sent in ({}, {"stall_id": fence.pk}):
            result = self.web(linnet, "market_sell_fence", item_id=self.keys["belt"], **sent)
            self.assertFalse(result.detail.success, sent)
            self.assertIn("Nobody here buys stolen goods.", result.detail.message)
        self.assertIn(
            "Nobody here buys stolen goods.", self.telnet(linnet, "market/fence Plain Belt")
        )
        self.assertPurse(linnet, self.PURSE)
        self.assertEqual(self.pack(linnet), ["Plain Belt"])

        linnet.location = self.thing("square_room")
        paid = 50 * FENCE_RATE_PCT // 100
        told = self.telnet(linnet, "market/fence Plain Belt")
        self.assertIn(f"The fence counts out {paid} coppers for Plain Belt.", told)
        self.assertPurse(linnet, self.PURSE + paid)
        self.assertEqual(self.pack(linnet), [])

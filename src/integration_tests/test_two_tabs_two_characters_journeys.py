"""A player with two characters open acts as each one from its own tab (#5593).

One account plays Kestrel and Marlow, and Kestrel is its saved selection. Each browser tab
sends its own character in the ``X-Character-ID`` header. The ships page is the page the
player opens here, because each character owns one ship.

Expected values come from ADR-0302 ("two tabs reading as two characters get two answers
from one account", "falls back to the column when absent") and from the maintainer's ruling
on #5593 that a forged header must never act for a character the account does not play.
Who an account can act as is the Hall's rule (#2287): played now, on an active roster, and
not a dead character who has been released. A lent NPC is played by its borrower, and not by
its owner while it is lent (#4418). Staff act as the characters they play, like anyone else
(#5593, call 11 of the spec), and may still name any sheet on the anima ritual pages.
"""

from __future__ import annotations

from django.test import tag
from django.utils import timezone
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory, CharacterFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.combat.constants import CauseKind, CombatManeuver, OpponentTier
from world.combat.duels import create_pvp_duel
from world.combat.factories import (
    CombatOpponentFactory,
    CombatRoundActionFactory,
    ComboDefinitionFactory,
    CreatureTemplateFactory,
    PendingSelectionFactory,
    seed_scaling_defaults,
)
from world.combat.models import CombatEncounter, CombatParticipant, CombatRoundAction
from world.combat.test_helpers import make_fight
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.magic.constants import LedgerOp, ParticipantState, ParticipationRule, PowerStage
from world.magic.factories import (
    CovenantFormationRitualFactory,
    CovenantInductionRitualFactory,
    RitualFactory,
    RitualSessionFactory,
    RitualSessionParticipantFactory,
    TechniqueFactory,
)
from world.magic.models.sessions import RitualSession, RitualSessionParticipant
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory, RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import SelectionError
from world.scenes.factories import InteractionFactory, SceneFactory
from world.scenes.models import InteractionPowerLedgerEntry, InteractionPowerPart
from world.ships.factories import ShipDetailsFactory
from world.standoffs.factories import restamp_from_templates
from world.standoffs.services.state import open_standoff
from world.vitals.constants import CharacterLifeState
from world.vitals.factories import CharacterVitalsFactory

SHIPS_URL = "/api/ships/ships/"
JOURNALS_URL = "/api/journals/entries/"
RITUAL_PICKS_URL = "/api/magic/anima-ritual/resonances/"
SESSIONS_URL = "/api/magic/rituals/sessions/"


class TwoTabsTwoCharactersJourney(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Lantern")
        kestrel = cls.make_player("Kestrel", room=room)
        account = cls.account_of(kestrel)
        marlow = CharacterFactory(db_key="Marlow", location=room)
        marlow_sheet = CharacterSheetFactory(character=marlow)
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=marlow_sheet),
            player_data=account.player_data,
            end_date=None,
        )
        stranger = cls.make_player("Stranger", room=room)

        cls.account_pk = account.pk
        cls.kestrel_pk = kestrel.pk
        cls.marlow_pk = marlow.pk
        cls.stranger_pk = stranger.pk
        cls.kestrel_ship_pk = ShipDetailsFactory(
            building__owner_persona=kestrel.sheet_data.primary_persona
        ).pk
        cls.marlow_ship_pk = ShipDetailsFactory(
            building__owner_persona=marlow_sheet.primary_persona
        ).pk
        flush_cache()

    def ships_as(self, character_id: object | None, account: AccountDB | None = None) -> Response:
        """The ships page as one tab asks for it. ``None`` is a tab with no identity yet."""
        client = self.api(account or AccountDB.objects.get(pk=self.account_pk))
        if character_id is None:
            return client.get(SHIPS_URL)
        return client.get(SHIPS_URL, headers={"X-Character-ID": str(character_id)})

    def listed(self, response: Response) -> list[int]:
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return [row["id"] for row in response.data["results"]]

    def test_each_tab_lists_its_own_characters_ships(self) -> None:
        self.assertEqual(self.listed(self.ships_as(self.marlow_pk)), [self.marlow_ship_pk])
        self.assertEqual(self.listed(self.ships_as(self.kestrel_pk)), [self.kestrel_ship_pk])

    def test_a_tab_with_no_identity_acts_as_the_saved_selection(self) -> None:
        self.assertEqual(self.listed(self.ships_as(None)), [self.kestrel_ship_pk])

    def test_a_header_for_a_character_the_account_does_not_play_is_refused(self) -> None:
        unknown_pk = self.stranger_pk + 100_000
        for character_id in (self.stranger_pk, unknown_pk, "\u00b2", "abc"):
            with self.subTest(character_id=character_id):
                response = self.ships_as(character_id)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertEqual(response.data["detail"], SelectionError.user_message)

    def test_a_journal_is_written_by_the_character_of_its_tab(self) -> None:
        """Kestrel is the saved selection, so the mistake would be her signing Marlow's page."""
        client = self.api(AccountDB.objects.get(pk=self.account_pk))
        written = client.post(
            JOURNALS_URL,
            {"title": "Word from the quay", "body": "The cog is loaded.", "is_public": False},
            format="json",
            headers={"X-Character-ID": str(self.marlow_pk)},
        )
        self.assertEqual(written.status_code, status.HTTP_201_CREATED, written.data)

        for character_id, titles in (
            (self.marlow_pk, ["Word from the quay"]),
            (self.kestrel_pk, []),
        ):
            with self.subTest(character_id=character_id):
                own = client.get(
                    f"{JOURNALS_URL}mine/", headers={"X-Character-ID": str(character_id)}
                )
                self.assertEqual(own.status_code, status.HTTP_200_OK)
                self.assertEqual([entry["title"] for entry in own.data["results"]], titles)

    def test_a_lent_character_acts_for_the_borrower_and_not_for_the_owner(self) -> None:
        owner = AccountDB.objects.get(pk=self.account_pk)
        borrower = AccountFactory()
        NPCLoanFactory(
            roster_entry=CharacterSheet.objects.get(pk=self.marlow_pk).roster_entry,
            borrower=borrower,
            offered_by=owner,
            status=NPCLoanStatus.ACTIVE,
        )

        self.assertEqual(
            self.listed(self.ships_as(self.marlow_pk, borrower)), [self.marlow_ship_pk]
        )
        refused = self.ships_as(self.marlow_pk, owner)
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(refused.data["detail"], SelectionError.user_message)

    def test_staff_act_only_as_a_character_they_play(self) -> None:
        """Naming a sheet to look at is still open to staff; acting as its character is not."""
        staff = AccountFactory(is_staff=True)

        refused = self.ships_as(self.kestrel_pk, staff)
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(refused.data["detail"], SelectionError.user_message)

        picks = self.api(staff).get(RITUAL_PICKS_URL, {"character_sheet": self.kestrel_pk})
        self.assertEqual(picks.status_code, status.HTTP_200_OK)

    def test_an_account_that_plays_nobody_gets_an_empty_list(self) -> None:
        """A new account has no character to act as: list pages load and are empty."""
        response = self.api(AccountFactory()).get(SHIPS_URL)

        self.assertEqual(self.listed(response), [])

    def test_a_released_dead_character_is_neither_offered_nor_accepted(self) -> None:
        """Marlow dies and is released. The account stops being offered her, so no tab sends
        her; a tab that still does is refused like any character the account cannot act as."""
        marlow_sheet = CharacterSheet.objects.get(pk=self.marlow_pk)
        # Set on the row, not through the factory: it reuses a row the sheet already has.
        vitals = CharacterVitalsFactory(character_sheet=marlow_sheet)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.retired_at = timezone.now()
        vitals.save(update_fields=["life_state", "retired_at"])

        account = AccountDB.objects.get(pk=self.account_pk)
        offered = self.api(account).get("/api/user/").json()["available_characters"]

        self.assertEqual([character["id"] for character in offered], [self.kestrel_pk])
        refused = self.ships_as(self.marlow_pk)
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(refused.data["detail"], SelectionError.user_message)

    def test_a_tab_with_no_identity_acts_as_nobody_once_the_saved_character_is_released(
        self,
    ) -> None:
        """The saved selection is Kestrel. She dies and is released, so a tab that names
        nobody has no character to act as: its list is empty, never a refusal."""
        kestrel_sheet = CharacterSheet.objects.get(pk=self.kestrel_pk)
        vitals = CharacterVitalsFactory(character_sheet=kestrel_sheet)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.retired_at = timezone.now()
        vitals.save(update_fields=["life_state", "retired_at"])

        self.assertEqual(self.listed(self.ships_as(None)), [])


class _TwoCharactersActing(JourneyCase):
    """Kestrel (the saved selection) and Marlow, one account; Stranger is another player."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Lantern")
        kestrel = cls.make_player("Kestrel", room=room)
        account = cls.account_of(kestrel)
        marlow = CharacterFactory(db_key="Marlow", location=room)
        marlow_sheet = CharacterSheetFactory(character=marlow)
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=marlow_sheet),
            player_data=account.player_data,
            end_date=None,
        )
        stranger = cls.make_player("Stranger", room=room)
        cls.room_pk = room.pk
        cls.account_pk = account.pk
        cls.kestrel_pk = kestrel.pk
        cls.marlow_pk = marlow.pk
        cls.stranger_pk = stranger.pk
        cls.stranger_account_pk = cls.account_of(stranger).pk

    def sheet(self, pk: int) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=pk)

    def owner(self) -> AccountDB:
        return AccountDB.objects.get(pk=self.account_pk)

    def lend_marlow(self) -> AccountDB:
        """Lend Marlow to another account, which also plays a character of its own."""
        borrower = AccountFactory()
        own = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=own),
            player_data__account=borrower,
            end_date=None,
        )
        NPCLoanFactory(
            roster_entry=self.sheet(self.marlow_pk).roster_entry,
            borrower=borrower,
            offered_by=self.owner(),
            status=NPCLoanStatus.ACTIVE,
        )
        return borrower

    def post(
        self, account: AccountDB, character_id: int | None, url: str, body: dict | None = None
    ) -> Response:
        headers = {} if character_id is None else {"X-Character-ID": str(character_id)}
        return self.api(account).post(url, body or {}, format="json", headers=headers)


class TwoTabsInOneFightJourney(_TwoCharactersActing):
    def fight(self, *character_pks: int, **fields: int) -> int:
        """A fight in the room, with these characters seated in this order."""
        room = ObjectDB.objects.get(pk=self.room_pk)
        fight = make_fight(
            pcs=[self.sheet(pk) for pk in character_pks],
            room=room,
            scene=SceneFactory(location=RoomProfile.objects.get_or_create(objectdb=room)[0]),
            **fields,
        )
        return fight.encounter.pk

    def fleeing(self, encounter_pk: int) -> list[int]:
        return list(
            CombatRoundAction.objects.filter(
                participant__encounter_id=encounter_pk, maneuver=CombatManeuver.FLEE
            ).values_list("participant__character_sheet_id", flat=True)
        )

    @tag("regression")
    def test_a_click_in_one_tab_acts_for_that_tabs_fighter(self) -> None:
        """Regression for a fight acting for the first of an account's two fighters."""
        for tab in (self.kestrel_pk, self.marlow_pk):
            with self.subTest(tab=tab):
                fight = self.fight(self.kestrel_pk, self.marlow_pk)

                fled = self.post(self.owner(), tab, f"/api/combat/{fight}/flee/")

                self.assertEqual(fled.status_code, status.HTTP_200_OK, fled.data)
                self.assertEqual(self.fleeing(fight), [tab])

    @tag("regression")
    def test_a_tab_whose_character_is_not_in_the_fight_cannot_act_in_it(self) -> None:
        """Regression for a second tab acting for a fighter it does not play."""
        fight = self.fight(self.kestrel_pk)

        refused = self.post(self.owner(), self.marlow_pk, f"/api/combat/{fight}/flee/")

        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.fleeing(fight), [])

    def read(self, account: AccountDB, character_id: int, url: str, **params: object) -> Response:
        response = self.api(account).get(url, params, headers={"X-Character-ID": str(character_id)})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        return response

    def sees_a_seat(self, account: AccountDB, character_id: int, fight: int) -> bool:
        return self.read(account, character_id, f"/api/combat/{fight}/").data["is_participant"]

    @tag("regression")
    def test_the_fight_page_shows_turn_controls_to_the_fighters_tab_only(self) -> None:
        """Regression for turn controls shown to a tab whose character is not in the fight."""
        fight = self.fight(self.kestrel_pk)

        self.assertTrue(self.sees_a_seat(self.owner(), self.kestrel_pk, fight))
        self.assertFalse(self.sees_a_seat(self.owner(), self.marlow_pk, fight))

    @tag("regression")
    def test_the_borrower_reads_what_the_lent_fighter_did(self) -> None:
        """Regression for the borrower of a lent NPC reading nothing of its own action."""
        fight = self.fight(self.stranger_pk, self.marlow_pk)
        seat = CombatParticipant.objects.get(encounter_id=fight, character_sheet_id=self.marlow_pk)
        line = InteractionFactory(
            scene=seat.encounter.scene, persona=self.sheet(self.marlow_pk).primary_persona
        )
        combo = ComboDefinitionFactory(name="Pincer")
        CombatRoundActionFactory(
            participant=seat,
            combo_upgrade=combo,
            interaction=line,
            interaction_timestamp=line.timestamp,
        )
        InteractionPowerLedgerEntry.objects.create(
            interaction=line,
            stage=PowerStage.BASE,
            source_label="channeled intensity",
            op=LedgerOp.SET,
            amount=18,
            running_total=18,
        )
        InteractionPowerPart.objects.create(interaction=line, label="Technique", value=18)
        roll = ConsequenceOutcome.objects.create(
            character_id=self.marlow_pk,
            check_type=CheckTypeFactory(),
            combat_interaction=line,
            combat_interaction_timestamp=line.timestamp,
        )
        borrower = self.lend_marlow()

        details = self.read(
            borrower,
            self.marlow_pk,
            "/api/combat/action-outcome-details/",
            action_interaction_ids=str(line.pk),
        )
        rolls = self.read(borrower, self.marlow_pk, "/api/checks/consequence-outcomes/")

        self.assertEqual([row["label"] for row in details.data[0]["effects"]], ["Combo: Pincer"])
        self.assertEqual(details.data[0]["power_total"], 18)
        self.assertEqual(
            [(row["id"], row["character"]) for row in rolls.data["results"]],
            [(roll.pk, self.marlow_pk)],
        )

    @tag("regression")
    def test_a_standoff_shows_its_own_side_to_the_tab_of_one_who_stands_in_it(self) -> None:
        """Regression for a standoff's moves offered to a tab whose character is not in it."""
        seed_scaling_defaults()
        fight = self.fight(self.kestrel_pk, round_number=0, opponents=0)
        encounter = CombatEncounter.objects.get(pk=fight)
        CombatOpponentFactory(
            encounter=encounter,
            creature_template=CreatureTemplateFactory(tier=OpponentTier.MOOK, cause=CauseKind.NONE),
        )
        restamp_from_templates(encounter)
        open_standoff(encounter)

        in_it = self.read(self.owner(), self.kestrel_pk, f"/api/combat/{fight}/").data
        beside_it = self.read(self.owner(), self.marlow_pk, f"/api/combat/{fight}/").data

        self.assertEqual(len(in_it["standoff"]["groups"]), 1)
        self.assertIsNone(in_it["standoff_summary"])
        self.assertIsNone(beside_it["standoff"])
        self.assertIsNotNone(beside_it["standoff_summary"])

    @tag("regression")
    def test_the_absent_duelist_is_named_in_the_other_duelists_tab_only(self) -> None:
        """Regression for "End the duel" offered to a tab whose character does not duel."""
        room = ObjectDB.objects.get(pk=self.room_pk)
        kestrel, stranger = self.sheet(self.kestrel_pk), self.sheet(self.stranger_pk)
        for sheet in (kestrel, stranger):
            CharacterVitalsFactory(character_sheet=sheet, health=100, max_health=100)
        duel = create_pvp_duel(kestrel, stranger, room).pk

        # Nobody has the Stranger open, so the Stranger's player is away.
        for tab, told in ((self.kestrel_pk, True), (self.marlow_pk, False)):
            with self.subTest(tab=tab):
                page = self.read(self.owner(), tab, f"/api/combat/{duel}/")
                self.assertIs(page.data["other_duelist_away"], told)

    @tag("regression")
    def test_a_specialist_choice_is_listed_in_its_fighters_tab_only(self) -> None:
        """Regression for a second tab shown the choice of the account's other fighter."""
        fight = self.fight(self.kestrel_pk)
        choice = PendingSelectionFactory(
            participant=CombatParticipant.objects.get(encounter_id=fight)
        )

        for tab, listed in ((self.kestrel_pk, [choice.pk]), (self.marlow_pk, [])):
            with self.subTest(tab=tab):
                page = self.read(self.owner(), tab, f"/api/combat/{fight}/")
                self.assertEqual([row["id"] for row in page.data["pending_selections"]], listed)

    @tag("regression")
    def test_the_borrower_reads_what_is_hidden_on_the_lent_fighter(self) -> None:
        """Regression for the borrower of a lent NPC not reading a condition it bears."""
        fight = self.fight(self.marlow_pk)
        seat = CombatParticipant.objects.get(encounter_id=fight)
        technique = TechniqueFactory()
        marlow = ObjectDB.objects.get(pk=self.marlow_pk)
        ConditionInstanceFactory(
            target=marlow,
            source_character=marlow,
            source_technique=technique,
            condition=ConditionTemplateFactory(name="Kept Close", is_visible_to_others=False),
        )
        line = InteractionFactory(
            scene=seat.encounter.scene, persona=self.sheet(self.marlow_pk).primary_persona
        )
        CombatRoundActionFactory(
            participant=seat,
            focused_action=technique,
            interaction=line,
            interaction_timestamp=line.timestamp,
        )
        borrower = self.lend_marlow()

        details = self.read(
            borrower,
            self.marlow_pk,
            "/api/combat/action-outcome-details/",
            action_interaction_ids=str(line.pk),
        )

        labels = [row["label"] for row in details.data[0]["effects"]]
        self.assertTrue([label for label in labels if "Kept Close" in label], labels)

    @tag("regression")
    def test_the_borrower_of_a_lent_character_joins_and_acts_and_the_owner_cannot(self) -> None:
        """Regression for the borrower of a lent NPC being kept out of its fight."""
        fight = self.fight(self.stranger_pk)
        borrower = self.lend_marlow()
        CharacterVitalsFactory(character_sheet=self.sheet(self.marlow_pk))

        joined = self.post(borrower, self.marlow_pk, f"/api/combat/{fight}/join/")
        self.assertEqual(joined.status_code, status.HTTP_200_OK, joined.data)
        mine = next(
            row
            for row in joined.data["participants"]
            if row["character_sheet_id"] == self.marlow_pk
        )
        self.assertIsNotNone(mine["health"])
        self.assertTrue(
            CombatParticipant.objects.filter(
                encounter_id=fight, character_sheet_id=self.marlow_pk
            ).exists()
        )

        # The fight page reads what the fighter carries, and fails whole when that is refused.
        carried = self.api(borrower).get(
            "/api/items/inventory/",
            {"character": self.marlow_pk},
            headers={"X-Character-ID": str(self.marlow_pk)},
        )
        self.assertEqual(carried.status_code, status.HTTP_200_OK)

        for character_id in (self.kestrel_pk, self.marlow_pk):
            with self.subTest(owner_tab=character_id):
                refused = self.post(self.owner(), character_id, f"/api/combat/{fight}/flee/")
                self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.fleeing(fight), [])

        self.assertTrue(self.sees_a_seat(borrower, self.marlow_pk, fight))
        self.assertFalse(self.sees_a_seat(self.owner(), self.kestrel_pk, fight))

        fled = self.post(borrower, self.marlow_pk, f"/api/combat/{fight}/flee/")
        self.assertEqual(fled.status_code, status.HTTP_200_OK, fled.data)
        self.assertEqual(self.fleeing(fight), [self.marlow_pk])


class TwoTabsAndAGroupRitualJourney(_TwoCharactersActing):
    def session(self, initiator_pk: int, *invited_pks: int) -> int:
        """An induction begun by one character with these invited. It outlives one refusal."""
        ritual = CovenantInductionRitualFactory()
        session = RitualSessionFactory(ritual=ritual, initiator=self.sheet(initiator_pk))
        for pk in (initiator_pk, *invited_pks):
            RitualSessionParticipantFactory(
                session=session,
                character_sheet=self.sheet(pk),
                state=ParticipantState.ACCEPTED if pk == initiator_pk else ParticipantState.INVITED,
            )
        return session.pk

    def states(self, session_pk: int) -> dict[int, str]:
        return dict(
            RitualSessionParticipant.objects.filter(session_id=session_pk).values_list(
                "character_sheet_id", "state"
            )
        )

    @tag("regression")
    def test_the_invitation_answered_is_the_one_for_the_tabs_character(self) -> None:
        """Regression for an invitation answered for the account's other character."""
        for answer, state in (
            ("accept", ParticipantState.ACCEPTED),
            ("decline", ParticipantState.DECLINED),
        ):
            with self.subTest(answer=answer):
                session = self.session(self.stranger_pk, self.kestrel_pk, self.marlow_pk)

                answered = self.post(
                    self.owner(), self.marlow_pk, f"{SESSIONS_URL}{session}/{answer}/"
                )

                self.assertLess(answered.status_code, 300, answered.data)
                states = self.states(session)
                self.assertEqual(states[self.marlow_pk], state)
                self.assertEqual(states[self.kestrel_pk], ParticipantState.INVITED)

    @tag("regression")
    def test_only_the_tab_of_the_character_who_began_it_can_cancel(self) -> None:
        """Regression for a ritual cancelled from the tab of another character."""
        session = self.session(self.marlow_pk, self.stranger_pk)
        url = f"{SESSIONS_URL}{session}/"

        refused = self.api(self.owner()).delete(
            url, headers={"X-Character-ID": str(self.kestrel_pk)}
        )
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN, refused.data)
        self.assertTrue(RitualSession.objects.filter(pk=session).exists())

        cancelled = self.api(self.owner()).delete(
            url, headers={"X-Character-ID": str(self.marlow_pk)}
        )
        self.assertEqual(cancelled.status_code, status.HTTP_204_NO_CONTENT)

    @tag("regression")
    def test_only_the_tab_of_the_character_who_began_it_can_fire_it(self) -> None:
        """Regression for a ritual performed from the tab of another character."""
        ritual = RitualFactory(
            service_function_path="behaviors.tests.test_packages.dummy_hook",
            participation_rule=ParticipationRule.INDUCTION,
        )
        session = RitualSessionFactory(ritual=ritual, initiator=self.sheet(self.marlow_pk))
        for pk in (self.marlow_pk, self.stranger_pk):
            RitualSessionParticipantFactory(
                session=session, character_sheet=self.sheet(pk), state=ParticipantState.ACCEPTED
            )
        url = f"{SESSIONS_URL}{session.pk}/fire/"

        refused = self.post(self.owner(), self.kestrel_pk, url)
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN, refused.data)
        self.assertTrue(RitualSession.objects.filter(pk=session.pk).exists())

        fired = self.post(self.owner(), self.marlow_pk, url)
        self.assertEqual(fired.status_code, status.HTTP_200_OK, fired.data)
        self.assertFalse(RitualSession.objects.filter(pk=session.pk).exists())

    def test_staff_cancel_any_ritual_and_answer_no_invitation_but_their_own(self) -> None:
        """Staff may stop a ritual they are not in. An answer is a character's own."""
        staff = AccountFactory(is_staff=True)
        session = self.session(self.marlow_pk, self.stranger_pk)

        answered = self.post(staff, None, f"{SESSIONS_URL}{session}/accept/")
        self.assertEqual(answered.status_code, status.HTTP_403_FORBIDDEN, answered.data)
        self.assertEqual(self.states(session)[self.stranger_pk], ParticipantState.INVITED)

        cancelled = self.api(staff).delete(f"{SESSIONS_URL}{session}/")
        self.assertEqual(cancelled.status_code, status.HTTP_204_NO_CONTENT)

    def begin(self, account: AccountDB, character_id: int | None) -> Response:
        ritual = CovenantFormationRitualFactory()
        body = {"ritual_id": ritual.pk, "invitee_ids": [self.stranger_pk]}
        return self.post(account, character_id, SESSIONS_URL, body)

    @tag("regression")
    def test_a_ritual_begun_on_a_borrowed_character_is_that_characters(self) -> None:
        """Regression for a borrowed NPC's ritual begun by the borrower's own character."""
        borrower = self.lend_marlow()

        begun = self.begin(borrower, self.marlow_pk)

        self.assertEqual(begun.status_code, status.HTTP_201_CREATED, begun.data)
        session = RitualSession.objects.get()
        self.assertEqual(session.initiator_id, self.marlow_pk)
        headers = {"X-Character-ID": str(self.marlow_pk)}
        inbox = self.api(borrower).get(SESSIONS_URL, {"as_initiator": "me"}, headers=headers)
        self.assertEqual([row["id"] for row in inbox.data], [session.pk])
        self.assertEqual(inbox.data[0]["my_role"]["role"], "initiator")
        cancelled = self.api(borrower).delete(f"{SESSIONS_URL}{session.pk}/", headers=headers)
        self.assertEqual(cancelled.status_code, status.HTTP_204_NO_CONTENT)

    @tag("regression")
    def test_a_ritual_is_not_begun_when_no_character_is_chosen(self) -> None:
        """Regression for a ritual begun by a character nobody chose."""
        account = AccountFactory()
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=CharacterSheetFactory()),
            player_data__account=account,
            end_date=None,
        )

        refused = self.begin(account, None)

        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.data)
        self.assertIn("Choose a character before you begin this ritual.", str(refused.data))
        self.assertFalse(RitualSession.objects.exists())

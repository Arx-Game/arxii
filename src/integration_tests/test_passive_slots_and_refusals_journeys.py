"""Journeys for the passive slots and the fight's refusal sentences (#5848).

One open fight at "The Weir", with a GM and two players (the shared scenario of
``test_fight_panel_journeys``). Mira knows a physical strike and a mental passive; Tomas
stands beside her. Each test changes one piece: the slot a technique is sent to, the moment
the fight is at, or what has happened to Mira.

The expected sentences come from the issue and the pull request, never from the code.
"""

from __future__ import annotations

from functools import partial

from django.test import tag
from evennia.accounts.models import AccountDB

from integration_tests.test_fight_panel_journeys import _AtTheWeir
from world.combat.constants import ParticipantStatus
from world.combat.models import CombatOpponent, CombatParticipant, CombatRoundAction
from world.combat.services import (
    begin_declaration_phase,
    declare_action,
    declare_charge,
    declare_cover,
    declare_demoralize,
    declare_flee,
    declare_interpose,
    declare_joust,
    declare_mark,
    declare_parley,
    declare_rally,
    declare_strike,
    declare_strike_thing,
    declare_succor,
    declare_taunt,
    declare_use_item,
    join_and_declare_taunt,
    leave_encounter,
    resolve_round,
)
from world.combat.services.encounter.participant import remove_participant
from world.combat.tests.test_capability_gating import _make_unconscious_condition
from world.conditions.services import apply_condition
from world.fatigue.constants import EffortLevel
from world.items.factories import ItemInstanceFactory
from world.magic.models import Technique
from world.scenes.constants import RoundStatus

TAKING_DECLARATIONS = "The fight is taking declarations right now."
BEING_RESOLVED = "The round is being resolved right now."
BETWEEN_ROUNDS = "The fight is between rounds."
FIGHT_OVER = "The fight is over."
ALREADY_LEFT = "You have already left this fight."
GM_REMOVED = "A GM removed you from this fight."
NO_STATE = "You are in no state to act."


class _Weir(_AtTheWeir):
    def seat(self, pk: int) -> CombatParticipant:
        return CombatParticipant.objects.get(pk=pk)

    def mira_seat(self) -> CombatParticipant:
        return self.seat(self.mira_seat_pk)

    def bandit(self) -> CombatOpponent:
        return CombatOpponent.objects.get(pk=self.bandit_pk)

    def technique(self, pk: int) -> Technique:
        return Technique.objects.get(pk=pk)

    def request(self, technique_pk: int, slot: str, **kwargs: object):
        """One of the page's submit requests, answered whatever it says."""
        mira = self.mira()
        return self.api_as(mira).post(
            f"/api/actions/characters/{mira.pk}/dispatch/",
            {
                "ref": {"backend": "combat", "technique_id": technique_pk, "action_slot": slot},
                "kwargs": {"effort_level": EffortLevel.MEDIUM, **kwargs},
            },
            format="json",
        )


class APassiveSlotTakesItsOwnCategory(_Weir):
    def assertWrongSlot(self, response, sentence: str) -> None:  # noqa: N802 - unittest style
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["detail"], sentence)

    @tag("regression")
    def test_a_physical_technique_is_refused_in_the_social_slot(self) -> None:
        """Regression for #5848. The server stored it as the social passive."""
        self.cast()
        name = self.technique(self.strike_pk).name

        response = self.request(self.strike_pk, "passive-social")

        self.assertWrongSlot(
            response, f"{name} is a physical technique, so it cannot be your social passive."
        )
        self.assertIsNone(self.declared().social_passive_id)
        self.assertEqual(self.declared().focused_action_id, self.strike_pk)

    @tag("regression")
    def test_a_mental_technique_is_refused_in_the_physical_slot(self) -> None:
        """Regression for #5848. The server stored it as the physical passive."""
        name = self.technique(self.passive_pk).name

        response = self.request(self.passive_pk, "passive-physical")

        self.assertWrongSlot(
            response, f"{name} is a mental technique, so it cannot be your physical passive."
        )
        self.assertFalse(
            CombatRoundAction.objects.filter(participant_id=self.mira_seat_pk).exists()
        )

    def test_a_passive_an_old_row_holds_is_left_alone(self) -> None:
        self.cast()
        action = self.declared()
        action.social_passive = self.technique(self.strike_pk)
        action.save(update_fields=["social_passive"])

        self.cast()
        self.passive()

        self.assertEqual(self.declared().social_passive_id, self.strike_pk)
        self.assertEqual(self.declared().mental_passive_id, self.passive_pk)

    def test_a_typed_secondary_cast_goes_to_the_technique_s_own_slot(self) -> None:
        self.telnet(self.mira(), f"cast/secondary {self.technique(self.passive_pk).name}")

        self.assertEqual(self.declared().mental_passive_id, self.passive_pk)


class ARefusalSaysWhatTheFightIsDoing(_Weir):
    def declarations(self) -> dict[str, partial]:
        """Every declaration and round step that refuses on the fight's state."""
        mine = self.mira_seat()
        ally = self.seat(self.tomas_seat_pk)
        bandit = self.bandit()
        strike = self.technique(self.strike_pk)
        item = ItemInstanceFactory()
        return {
            "declare": partial(declare_action, mine, effort_level=EffortLevel.MEDIUM),
            "charge": partial(declare_charge, mine, strike, bandit),
            "cover": partial(declare_cover, mine, ally),
            "demoralize": partial(declare_demoralize, mine, bandit),
            "flee": partial(declare_flee, mine),
            "interpose": partial(declare_interpose, mine, ally),
            "joust": partial(declare_joust, mine, strike),
            "mark": partial(declare_mark, mine, bandit),
            "parley": partial(declare_parley, mine, bandit),
            "rally": partial(declare_rally, mine, ally),
            "strike": partial(declare_strike, mine, bandit),
            "strike a thing": partial(declare_strike_thing, mine, self.mira()),
            "succor": partial(declare_succor, mine, ally),
            "taunt": partial(declare_taunt, mine, bandit),
            "use item": partial(declare_use_item, mine, item),
        }

    @tag("regression")
    def test_every_declaration_names_the_moment_the_fight_is_at(self) -> None:
        """Regression for #5848. Each read "Cannot <verb>: encounter status is ..."."""
        moments = (
            (RoundStatus.BETWEEN_ROUNDS, BETWEEN_ROUNDS),
            (RoundStatus.RESOLVING, BEING_RESOLVED),
            (RoundStatus.COMPLETED, FIGHT_OVER),
        )
        for status, sentence in moments:
            self.set_status(status)
            for name, declaration in self.declarations().items():
                with self.subTest(declaration=name, status=status):
                    with self.assertRaises(ValueError) as caught:
                        declaration()
                    self.assertEqual(str(caught.exception), sentence)

    @tag("regression")
    def test_a_taunt_from_outside_between_rounds_names_the_moment(self) -> None:
        """Regression for #5848. It read "Cannot taunt: encounter status is ..."."""
        sefa = self.make_player("Sefa", room=self.mira().location)
        self.set_status(RoundStatus.BETWEEN_ROUNDS)

        with self.assertRaises(ValueError) as caught:
            join_and_declare_taunt(self.encounter(), sefa.sheet_data, self.bandit())

        self.assertEqual(str(caught.exception), BETWEEN_ROUNDS)

    @tag("regression")
    def test_a_round_step_out_of_turn_names_the_moment(self) -> None:
        """Regression for #5848. It read "Cannot begin declaration phase: ..."."""
        gm = self.api(AccountDB.objects.get(pk=self.gm_pk))
        steps = (
            (RoundStatus.DECLARING, "begin_round", begin_declaration_phase, TAKING_DECLARATIONS),
            (RoundStatus.RESOLVING, "begin_round", begin_declaration_phase, BEING_RESOLVED),
            (RoundStatus.BETWEEN_ROUNDS, "resolve_round", resolve_round, BETWEEN_ROUNDS),
            (RoundStatus.COMPLETED, "resolve_round", resolve_round, FIGHT_OVER),
        )
        for status, verb, step, sentence in steps:
            with self.subTest(verb=verb, status=status):
                self.set_status(status)
                response = gm.post(f"/api/combat/{self.encounter_pk}/{verb}/")
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["detail"], sentence)
                with self.assertRaises(ValueError) as caught:
                    step(self.encounter())
                self.assertEqual(str(caught.exception), sentence)

    @tag("regression")
    def test_a_player_who_rallies_a_fighter_between_rounds_is_told_so(self) -> None:
        """Regression for #5848. It read "Cannot rally: encounter status is ..."."""
        sefa = self.make_player("Sefa", room=self.mira().location)
        self.set_status(RoundStatus.BETWEEN_ROUNDS)

        self.assertIn(BETWEEN_ROUNDS, self.telnet(sefa, "rally Tomas"))

    @tag("regression")
    def test_a_leave_while_the_round_is_open_names_the_moment(self) -> None:
        """Regression for #5848. It read that she was in no encounter she could leave."""
        self.assertIn(TAKING_DECLARATIONS, self.telnet(self.mira(), "combat leave"))
        self.set_status(RoundStatus.RESOLVING)
        self.assertEqual(self.web(self.mira(), "combat_leave").detail.message, BEING_RESOLVED)
        with self.assertRaises(ValueError) as caught:
            leave_encounter(self.mira_seat())
        self.assertEqual(str(caught.exception), BEING_RESOLVED)


class WhatAFighterReadsAtTheDoor(_Weir):
    @tag("regression")
    def test_a_typed_maneuver_between_rounds_names_the_moment(self) -> None:
        """Regression for #5848. It read "You are not in an active combat round."."""
        self.set_status(RoundStatus.BETWEEN_ROUNDS)

        for line in ("combat flee", "combat digdeep", "taunt Bandit"):
            with self.subTest(line=line):
                self.assertIn(BETWEEN_ROUNDS, self.telnet(self.mira(), line))

    @tag("regression")
    def test_a_cast_from_the_page_while_the_round_resolves_names_the_moment(self) -> None:
        """Regression for #5848. It read "That action is no longer available."."""
        self.set_status(RoundStatus.RESOLVING)

        response = self.request(self.strike_pk, "focused")

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["detail"], BEING_RESOLVED)

    @tag("regression")
    def test_a_gm_resolve_action_between_rounds_names_the_moment(self) -> None:
        """Regression for #5848. It read "The encounter is not gathering declarations."."""
        self.set_status(RoundStatus.BETWEEN_ROUNDS)
        gm = self.make_player("Orsolo", room=self.mira().location)
        account = self.account_of(gm)
        account.is_staff = True
        account.save()

        result = self.web(gm, "resolve_encounter_round")

        self.assertEqual(result.detail.message, BETWEEN_ROUNDS)


class AFighterWhoHasLeftAlready(_Weir):
    def flee(self) -> None:
        seat = self.mira_seat()
        seat.status = ParticipantStatus.FLED
        seat.save(update_fields=["status"])

    @tag("regression")
    def test_a_fled_fighter_who_leaves_is_told_they_have_left(self) -> None:
        """Regression for #5848. The leave read "participant status is 'fled'"."""
        self.set_status(RoundStatus.BETWEEN_ROUNDS)
        self.flee()

        self.assertIn(ALREADY_LEFT, self.telnet(self.mira(), "combat leave"))
        self.assertEqual(self.web(self.mira(), "combat_leave").detail.message, ALREADY_LEFT)
        with self.assertRaises(ValueError) as caught:
            leave_encounter(self.mira_seat())
        self.assertEqual(str(caught.exception), ALREADY_LEFT)

    @tag("regression")
    def test_a_fighter_who_left_reads_the_same_on_a_second_leave(self) -> None:
        """Regression for #5848. It read that they were in no encounter they could leave."""
        self.set_status(RoundStatus.BETWEEN_ROUNDS)
        self.telnet(self.mira(), "combat leave")

        self.assertIn(ALREADY_LEFT, self.telnet(self.mira(), "combat leave"))

    @tag("regression")
    def test_a_fighter_a_gm_took_out_is_told_so_on_leave(self) -> None:
        """Regression for #5848. The leave read "participant status is 'removed_by_gm'"."""
        self.set_status(RoundStatus.BETWEEN_ROUNDS)
        remove_participant(self.mira_seat(), by_gm=True)

        self.assertIn(GM_REMOVED, self.telnet(self.mira(), "combat leave"))
        with self.assertRaises(ValueError) as caught:
            leave_encounter(self.mira_seat())
        self.assertEqual(str(caught.exception), GM_REMOVED)

    @tag("regression")
    def test_a_fight_left_in_another_room_is_not_spoken_of(self) -> None:
        """Regression for #5848. A fight elsewhere is not the one being left."""
        self.set_status(RoundStatus.BETWEEN_ROUNDS)
        self.flee()
        mira = self.mira()
        mira.location = self.make_room("The Ford")
        mira.save()

        self.assertIn(
            "You are not in a fight that you can leave.",
            self.telnet(mira, "combat leave"),
        )

    def test_a_fled_player_s_typed_rally_brings_them_back(self) -> None:
        self.flee()

        told = self.telnet(self.mira(), "rally Tomas")

        self.assertIn("You join the fight. You rally your ally.", told)


class ACharacterWhoCannotAct(_Weir):
    @tag("regression")
    def test_an_unconscious_character_reads_a_plain_sentence(self) -> None:
        """Regression for #5848. It read "character is dead or incapacitated"."""
        apply_condition(self.mira(), _make_unconscious_condition())
        mine = self.mira_seat()
        strike = self.technique(self.strike_pk)

        self.assertIn(NO_STATE, self.telnet(self.mira(), "combat strike Bandit"))
        declarations = {
            "declare": partial(declare_action, mine, effort_level=EffortLevel.MEDIUM),
            "charge": partial(declare_charge, mine, strike, self.bandit()),
            "joust": partial(declare_joust, mine, strike),
            "strike": partial(declare_strike, mine, self.bandit()),
            "strike a thing": partial(declare_strike_thing, mine, self.mira()),
        }
        for name, declaration in declarations.items():
            with self.subTest(declaration=name):
                with self.assertRaises(ValueError) as caught:
                    declaration()
                self.assertEqual(str(caught.exception), NO_STATE)

    @tag("regression")
    def test_an_unconscious_character_cannot_help_or_sway_anyone(self) -> None:
        """Regression for #ISSUE_TBD. She read "You stand ready to interpose."."""
        apply_condition(self.mira(), _make_unconscious_condition())
        mine = self.mira_seat()
        ally = self.seat(self.tomas_seat_pk)
        bandit = self.bandit()

        told = self.web(self.mira(), "combat_interpose", ally_participant_id=self.tomas_seat_pk)
        self.assertEqual(told.detail.message, NO_STATE)
        self.assertIn(NO_STATE, self.telnet(self.mira(), "rally Tomas"))
        declarations = {
            "cover": partial(declare_cover, mine, ally),
            "demoralize": partial(declare_demoralize, mine, bandit),
            "interpose": partial(declare_interpose, mine, ally),
            "parley": partial(declare_parley, mine, bandit),
            "rally": partial(declare_rally, mine, ally),
            "succor": partial(declare_succor, mine, ally),
            "taunt": partial(declare_taunt, mine, bandit),
            "use item": partial(declare_use_item, mine, ItemInstanceFactory()),
        }
        for name, declaration in declarations.items():
            with self.subTest(declaration=name):
                with self.assertRaises(ValueError) as caught:
                    declaration()
                self.assertEqual(str(caught.exception), NO_STATE)
        self.assertFalse(
            CombatRoundAction.objects.filter(participant_id=self.mira_seat_pk).exists()
        )

    @tag("regression")
    def test_an_unconscious_bystander_is_not_brought_into_the_fight(self) -> None:
        """Regression for #ISSUE_TBD. She read "You join the fight. You rally your ally."."""
        sefa = self.make_player("Sefa", room=self.mira().location)
        apply_condition(sefa, _make_unconscious_condition())

        self.assertIn(NO_STATE, self.telnet(sefa, "rally Tomas"))
        with self.assertRaises(ValueError) as caught:
            join_and_declare_taunt(self.encounter(), sefa.sheet_data, self.bandit())
        self.assertEqual(str(caught.exception), NO_STATE)
        self.assertFalse(CombatParticipant.objects.filter(character_sheet_id=sefa.pk).exists())

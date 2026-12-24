"""Fuzz: whom a player is sent to meet each week, and what meeting them pays.

The rules come from the docstrings of ``world/progression/services/random_scene.py`` and from
``docs/systems/progression.md`` ("Tuning fixed awards"):

- Five targets a week. "Slots 1-3: prefer personas the player has NEVER completed RS with.
  Slots 4-5: prefer personas with an existing CharacterRelationship. Falls back to general
  active pool when not enough candidates." Active is a character somebody plays now, and a
  player's own characters are never their targets.
- A claim needs evidence that the two "shared a scene or interaction this week": both in one
  scene, or both writing in one. It pays each of them 5 XP, and the claimer 10 more the first
  time they claim that person. A target is claimed once.
- "One reroll per week", never of a claimed target, never onto a current target.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.game_clock.week_services import get_current_game_week
from world.progression.models import (
    ExperiencePointsData,
    RandomSceneCompletion,
    RandomSceneTarget,
    XPTransaction,
)
from world.progression.services.random_scene import (
    claim_random_scene,
    generate_random_scene_targets,
    reroll_random_scene_target,
)
from world.progression.types import ProgressionError, ProgressionReason
from world.relationships.factories import CharacterRelationshipFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import InteractionFactory, PersonaFactory, SceneFactory
from world.scenes.models import Interaction, Persona, SceneParticipation


def _flush() -> None:
    """Drop the rows an earlier example left in memory; its database rows are gone."""
    for model in (
        ExperiencePointsData,
        Interaction,
        RandomSceneCompletion,
        RandomSceneTarget,
        SceneParticipation,
        XPTransaction,
    ):
        model.flush_instance_cache()


def _played(player_data=None, *, left: bool = False) -> Persona:
    """The primary face of a character somebody plays, or whose player has left."""
    persona = PersonaFactory()
    entry = RosterEntryFactory(character_sheet=persona.character_sheet)
    RosterTenureFactory(
        roster_entry=entry,
        player_data=player_data or PlayerDataFactory(account=AccountFactory()),
        end_date=timezone.now() - timedelta(days=1) if left else None,
    )
    return persona.character_sheet.primary_persona


def _complete(account, own: Persona, target: Persona) -> None:
    RandomSceneCompletion.objects.create(
        account=account,
        claimer_entry=own.character_sheet.roster_entry,
        target_persona=target,
    )


@dataclass(frozen=True)
class Other:
    """Another character: whether the player has met them, has a tie to them, or cannot."""

    met: bool
    tied: bool
    left: bool


others_in_the_game = st.lists(
    st.builds(
        Other, met=st.booleans(), tied=st.booleans(), left=st.sampled_from([False] * 4 + [True])
    ),
    max_size=8,
)
STRANGER = Other(met=False, tied=False, left=False)
MET = Other(met=True, tied=False, left=False)
FRIEND = Other(met=True, tied=True, left=False)
GONE = Other(met=False, tied=True, left=True)


class WhomTheWeekSendsAPlayerTo(HypothesisTestCase):
    @settings(max_examples=40, deadline=None)
    @given(others=others_in_the_game)
    @example(others=[STRANGER] * 6)
    @example(others=[MET] * 3 + [STRANGER] * 3)
    @example(others=[FRIEND] * 2 + [STRANGER] * 5)
    @example(others=[STRANGER] + [MET] * 4)
    @example(others=[STRANGER] * 5)
    @example(others=[GONE] * 3 + [MET])
    def test_strangers_come_first_and_ties_after(self, others: list[Other]) -> None:
        """Given any others, some met before, some tied to her and some whose player has left:
        the week holds five of the characters played now, or all of them when there are fewer,
        each once and none her own, numbered from 1. The first three slots hold strangers for
        as long as there are strangers. The last two hold people she has a tie to for as long
        as there are any not already in the first three. A target is marked a first time when
        she has never met them."""
        _flush()
        player_data = PlayerDataFactory(account=AccountFactory())
        own = [_played(player_data), _played(player_data)]
        people = {}
        for other in others:
            persona = _played(left=other.left)
            people[persona.pk] = other
            if other.met:
                _complete(player_data.account, own[0], persona)
            if other.tied:
                CharacterRelationshipFactory(
                    source=own[0].character_sheet, target=persona.character_sheet
                )
        here = {pk for pk, other in people.items() if not other.left}

        targets = generate_random_scene_targets(player_data.account, get_current_game_week())

        picked = [target.target_persona_id for target in targets]
        self.assertEqual(len(picked), min(5, len(here)))
        self.assertEqual(len(set(picked)), len(picked))
        self.assertLessEqual(set(picked), here)
        self.assertEqual(
            [target.slot_number for target in targets], list(range(1, len(picked) + 1))
        )
        for target in targets:
            self.assertEqual(target.first_time, not people[target.target_persona_id].met)
            self.assertFalse(target.claimed)

        first, last = picked[:3], picked[3:]
        strangers = {pk for pk in here if not people[pk].met}
        self.assertEqual(len(strangers & set(first)), min(3, len(strangers)))
        ties = {pk for pk in here - set(first) if people[pk].tied}
        self.assertEqual(len(ties & set(last)), min(2, len(ties)))


#: What passed between the two players, and whether it is evidence they met this week.
EVIDENCE = {
    "nothing": False,
    "both joined one scene": True,
    "both joined one scene last week": False,
    "both joined one scene, the other last week": False,
    "each joined a scene of their own": False,
    "both wrote in one scene": True,
    "both wrote in one scene last week": False,
    "both wrote in one scene, the other last week": False,
    "each wrote in a scene of their own": False,
}


class MeetingATargetPays(HypothesisTestCase):
    def _happen(self, what: str, account, own: Persona, target: Persona, target_account) -> None:
        """Write the rows of ``what``, in this week or the one before. "The other last week"
        is a scene the target was in the week before and the claimer in this one."""
        if what == "nothing":
            return
        week = get_current_game_week()
        last_week = week.started_at - timedelta(days=1)
        hers = week.started_at if "the other" in what or "last week" not in what else last_week
        theirs = last_week if "last week" in what else week.started_at
        shared = SceneFactory()
        scenes = [shared, shared] if "one scene" in what else [shared, SceneFactory()]
        for scene, person, face, when in zip(
            scenes, (account, target_account), (own, target), (hers, theirs), strict=True
        ):
            if "joined" in what:
                row = SceneParticipation.objects.create(scene=scene, account=person)
                stamp = {"joined_at": when}
            else:
                row = InteractionFactory(persona=face, scene=scene)
                stamp = {"timestamp": when}
            type(row).objects.filter(pk=row.pk).update_with_reason(
                reason="test fixture: when it happened", **stamp
            )

    @settings(max_examples=40, deadline=None)
    @given(what=st.sampled_from(sorted(EVIDENCE)), met_before=st.booleans())
    @example(what="both joined one scene", met_before=True)
    @example(what="both joined one scene", met_before=False)
    @example(what="both wrote in one scene", met_before=False)
    @example(what="both joined one scene last week", met_before=False)
    @example(what="both wrote in one scene last week", met_before=False)
    @example(what="both joined one scene, the other last week", met_before=False)
    @example(what="both wrote in one scene, the other last week", met_before=False)
    @example(what="each wrote in a scene of their own", met_before=False)
    @example(what="nothing", met_before=False)
    def test_a_claim_with_evidence_pays_both_once(self, what: str, met_before: bool) -> None:
        """Given anything that did or did not pass between the two: a claim is taken when they
        shared a scene this week and pays the claimer 5, or 15 the first time, and the other
        player 5. Any other claim is refused, pays nobody and stays open. A second claim is
        refused and pays nothing more. The two have met from then on."""
        _flush()
        player_data = PlayerDataFactory(account=AccountFactory())
        account = player_data.account
        own = _played(player_data)
        target_player = PlayerDataFactory(account=AccountFactory())
        persona = _played(target_player)
        if met_before:
            _complete(account, own, persona)
        target = RandomSceneTarget.objects.create(
            account=account,
            target_persona=persona,
            game_week=get_current_game_week(),
            slot_number=1,
            first_time=not met_before,
        )
        self._happen(what, account, own, persona, target_player.account)
        _flush()
        entry = own.character_sheet.roster_entry

        if EVIDENCE[what]:
            claim_random_scene(account, target.pk, entry)
            refusal = ProgressionError.RS_ALREADY_CLAIMED
        else:
            refusal = ProgressionError.RS_NO_EVIDENCE
        with self.assertRaises(ProgressionError) as refused:
            claim_random_scene(account, target.pk, entry)

        self.assertEqual(refused.exception.user_message, refusal)
        owed = [
            (account.pk, own.character_sheet_id, 5 if met_before else 15),
            (target_player.account.pk, persona.character_sheet_id, 5),
        ]
        self.assertCountEqual(
            XPTransaction.objects.filter(reason=ProgressionReason.RANDOM_SCENE).values_list(
                "account_id", "character_id", "amount"
            ),
            owed if EVIDENCE[what] else [],
        )
        row = RandomSceneTarget.objects.get(pk=target.pk)
        self.assertEqual((row.claimed, row.claimed_at is not None), (EVIDENCE[what],) * 2)
        self.assertEqual(
            RandomSceneCompletion.objects.filter(account=account, target_persona=persona).count(),
            1 if met_before or EVIDENCE[what] else 0,
        )


class OneTargetAWeekIsRerolled(HypothesisTestCase):
    @settings(max_examples=30, deadline=None)
    @given(
        claimed=st.booleans(),
        others=st.lists(st.booleans(), max_size=3),
        tries=st.lists(st.sampled_from([1, 2]), min_size=1, max_size=3),
    )
    @example(claimed=False, others=[False], tries=[1, 2])
    @example(claimed=False, others=[True], tries=[2, 2])
    @example(claimed=True, others=[False], tries=[1, 2])
    @example(claimed=False, others=[], tries=[1])
    def test_the_first_open_slot_rerolled_is_the_last(
        self, claimed: bool, others: list[bool], tries: list[int]
    ) -> None:
        """Given two targets, the first perhaps claimed, some others she has or has not met,
        and any tries: the first try on an open slot with anybody left to draw moves it to one
        of them, marked a first time when she has not met them. Every other try is refused and
        moves nothing: a claimed slot, a second reroll of the week, or nobody left, which her
        own characters and her current targets do not count against."""
        _flush()
        player_data = PlayerDataFactory(account=AccountFactory())
        account = player_data.account
        own = _played(player_data)
        week = get_current_game_week()
        slots = {
            number: RandomSceneTarget.objects.create(
                account=account,
                target_persona=_played(),
                game_week=week,
                slot_number=number,
                claimed=claimed and number == 1,
            ).target_persona_id
            for number in (1, 2)
        }
        met = {}
        for has_met in others:
            persona = _played()
            met[persona.pk] = has_met
            if has_met:
                _complete(account, own, persona)

        used = False
        for number in tries:
            refusal = None
            if claimed and number == 1:
                refusal = ProgressionError.RS_CLAIMED_REROLL
            elif used:
                refusal = ProgressionError.RS_ALREADY_REROLLED
            elif not met:
                refusal = ProgressionError.RS_NO_CANDIDATES
            if refusal:
                with self.assertRaises(ProgressionError) as refused:
                    reroll_random_scene_target(account, number, week)
                self.assertEqual(refused.exception.user_message, refusal)
            else:
                moved = reroll_random_scene_target(account, number, week)
                self.assertIn(moved.target_persona_id, met)
                self.assertEqual(moved.first_time, not met[moved.target_persona_id])
                slots[number] = moved.target_persona_id
                used = True
            _flush()
            self.assertEqual(
                dict(
                    RandomSceneTarget.objects.filter(account=account).values_list(
                        "slot_number", "target_persona_id"
                    )
                ),
                slots,
            )

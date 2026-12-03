"""Journeys for which stored rolls a player can read (#5373).

A scene's players read the rolls recorded against the scene's lines, a fight's players read the
fight's rolls, the players of a challenge's scene read its rolls, and everyone reads their own
character's rolls. A roll on a line the feed hides from a player stays hidden from them.

The stored-roll endpoints answer from one query. ``previous_readable_ids`` below is the query
they ran before it was restructured to avoid a planner estimate large enough to start JIT
compilation (about 30 seconds for one roll on PostgreSQL 17). The restructured query must find
the same rolls for every player and for staff.
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.filters import ephemeral_fight_rolls
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.services import record_consequence_outcome
from world.checks.types import ModifierBreakdown
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.mechanics.factories import (
    ChallengeApproachFactory,
    ChallengeInstanceFactory,
    SituationInstanceFactory,
)
from world.mechanics.models import CharacterChallengeRecord
from world.scenes.constants import InteractionVisibility, ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.models import Interaction, SceneParticipation

OUTCOMES = "/api/checks/consequence-outcomes/"


def previous_readable_ids(user, persona_ids: list[int]) -> set[int]:
    """The ids of the rolls ``user`` could read before the query was restructured."""
    readable_interaction_ids = Interaction.objects.readable_by(
        user,
        persona_ids=persona_ids,
        in_scenes=SceneParticipation.objects.filter(account=user).values("scene_id"),
    ).values("pk")
    return set(
        ConsequenceOutcome.objects.filter(
            Q(character__character__db_account=user)
            | Q(combat_interaction__scene__participations__account=user)
            | ephemeral_fight_rolls(encounter__scene__participations__account=user)
            | Q(
                action_interaction__scene__participations__account=user,
                action_interaction_id__in=readable_interaction_ids,
            )
            | Q(
                challenge_record__challenge_instance__situation_instance__scene__participations__account=user
            )
        )
        .distinct()
        .values_list("pk", flat=True)
    )


class RollsReadByTheSceneTheyWereMadeIn(JourneyCase):
    """Ysmay, Hobb and Wren play in the Lantern scene; Bram plays elsewhere alone."""

    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Lantern")
        elsewhere = self.make_room("The Quarry")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        self.wren = self.make_player("Wren", room=room)
        self.bram = self.make_player("Bram", room=elsewhere)
        self.lantern = SceneFactory(room=room, privacy_mode=ScenePrivacyMode.PUBLIC)
        for player in (self.ysmay, self.hobb, self.wren):
            SceneParticipationFactory(scene=self.lantern, account=self.account_of(player))
        quarry = SceneFactory(room=elsewhere, privacy_mode=ScenePrivacyMode.PUBLIC)
        SceneParticipationFactory(scene=quarry, account=self.account_of(self.bram))
        self.check = CheckTypeFactory(name="<Climb>")
        persona = self.ysmay.sheet_data.primary_persona

        # A line everyone in the scene reads, and the roll recorded against it.
        self.shared = self.roll(
            self.ysmay, action_interaction=InteractionFactory(persona=persona, scene=self.lantern)
        )
        # A whisper only Ysmay's own account is party to: Hobb and Wren take part in the scene
        # but the feed does not show it to them.
        self.hidden = self.roll(
            self.ysmay,
            action_interaction=InteractionFactory(
                persona=persona,
                scene=self.lantern,
                visibility=InteractionVisibility.VERY_PRIVATE,
            ),
        )
        # A fight's roll, recorded against a line of the scene.
        self.fight = self.roll(
            self.ysmay, combat_interaction=InteractionFactory(persona=persona, scene=self.lantern)
        )
        # Bram's own roll in the quarry, which nobody in the Lantern reads.
        bram_persona = self.bram.sheet_data.primary_persona
        self.bram_roll = self.roll(
            self.bram, action_interaction=InteractionFactory(persona=bram_persona, scene=quarry)
        )
        # A challenge roll in the Lantern scene, with no line.
        situation = SituationInstanceFactory(scene=self.lantern)
        instance = ChallengeInstanceFactory(situation_instance=situation)
        approach = ChallengeApproachFactory(challenge_template=instance.template)
        record = CharacterChallengeRecord.objects.create(
            character=self.ysmay.sheet_data, challenge_instance=instance, approach=approach
        )
        self.challenge = self.roll(self.ysmay, challenge_record=record)
        # A fight in an ephemeral scene Wren watches: a roll of Hobb's, linked to no line.
        ephemeral = SceneFactory(room=None, privacy_mode=ScenePrivacyMode.EPHEMERAL)
        SceneParticipationFactory(scene=ephemeral, account=self.account_of(self.wren))
        encounter = CombatEncounterFactory(scene=ephemeral)
        CombatParticipantFactory(encounter=encounter, character_sheet=self.hobb.sheet_data)
        self.ephemeral = ConsequenceOutcome.objects.create(
            character=self.hobb.sheet_data,
            check_type=self.check,
            combat_interaction_timestamp=timezone.now() + timedelta(seconds=1),
        )

    def roll(self, player, **source: object) -> ConsequenceOutcome:
        return record_consequence_outcome(
            player.sheet_data, self.check, None, None, ModifierBreakdown(), **source
        )

    def read_by(self, player) -> set[int]:
        listed = self.api(self.account_of(player)).get(OUTCOMES, {"page_size": 100})
        self.assertEqual(listed.status_code, 200, listed.content)
        return {row["outcome_id"] for row in listed.json()["results"]}

    def previously_read_by(self, player) -> set[int]:
        account = self.account_of(player)
        return previous_readable_ids(account, account.cached_persona_ids)

    def test_each_player_reads_the_rolls_their_scenes_and_characters_allow(self) -> None:
        everyone_in_the_lantern = {
            self.shared.pk,
            self.fight.pk,
            self.challenge.pk,
        }
        self.assertEqual(self.read_by(self.ysmay), everyone_in_the_lantern | {self.hidden.pk})
        self.assertEqual(self.read_by(self.hobb), everyone_in_the_lantern | {self.ephemeral.pk})
        self.assertEqual(self.read_by(self.wren), everyone_in_the_lantern | {self.ephemeral.pk})
        self.assertEqual(self.read_by(self.bram), {self.bram_roll.pk})

    def test_the_query_finds_the_rolls_the_previous_one_found(self) -> None:
        for player in (self.ysmay, self.hobb, self.wren, self.bram):
            with self.subTest(player=player.key):
                self.assertEqual(self.read_by(player), self.previously_read_by(player))

    def test_one_roll_is_read_when_its_player_may_read_it_and_not_otherwise(self) -> None:
        hobb = self.api(self.account_of(self.hobb))
        self.assertEqual(hobb.get(f"{OUTCOMES}{self.shared.pk}/").status_code, 200)
        self.assertEqual(hobb.get(f"{OUTCOMES}{self.hidden.pk}/").status_code, 404)
        self.assertEqual(hobb.get(f"{OUTCOMES}{self.bram_roll.pk}/").status_code, 404)

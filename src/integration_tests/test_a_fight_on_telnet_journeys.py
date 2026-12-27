"""Journeys for somebody who plays a fight on telnet alone.

The rules:

- Each fighter reads that the fight has begun, and reads each new round as it opens. A browser
  shows both already, so it is sent no line, and somebody who only watches is sent none.
- A player whom the opening cast struck is not in the fight yet, and reads how to join it.
- A challenger reads that the duel was accepted, under the face that was challenged.
- Somebody unconscious hears nothing of the waking room, but reads the line they wrote.
- ``look`` marks a beaten opponent as fallen while the fight goes on. Its body leaves the room
  when the fight ends, whether or not somebody looked at it.
"""

from __future__ import annotations

from django.db import connection
from django.test import override_settings, tag
from django.test.utils import CaptureQueriesContext

from integration_tests.test_a_fight_goes_on_journeys import _TheYard
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import EncounterOutcome, OpponentStatus, ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatEncounter, CombatOpponent
from world.conditions.services import apply_condition
from world.magic.factories import CharacterAnimaFactory, CharacterTechniqueFactory
from world.scenes.constants import RoundStatus
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.services import set_active_persona
from world.scenes.tests.cast_test_helpers import make_hostile_castable_technique
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.seeds import ensure_unconscious_condition

FIGHT_BEGINS = "The fight begins. Type 'combat' to see what you can do."
FIGHT_BEGINS_JOIN = "The fight begins. Type 'combat join' to take part."
ROUND_TWO = "Round 2 begins."


class AFightOnTelnet(_TheYard):
    """Wynn plays on telnet. Orla is staff and runs the fight against two of the Yard's enemies."""

    def setUp(self) -> None:
        super().setUp()
        self.connect_telnet(self.wynn)
        self.watch(self.wynn, self.tobias, self.orla)

    def open_fight(self) -> CombatEncounter:
        """Wynn and Tobias against a Grunt that one blow fells and a Brute that stands."""
        staff = self.account_of(self.orla)
        staff.is_staff = True
        staff.save()
        fight = CombatEncounterFactory(
            room=self.yard, status=RoundStatus.BETWEEN_ROUNDS, round_number=0
        )
        CombatOpponentFactory(encounter=fight, name="Grunt", health=1, max_health=1)
        CombatOpponentFactory(encounter=fight, name="Brute", health=90000, max_health=90000)
        for fighter in (self.wynn, self.tobias):
            CombatParticipantFactory(
                encounter=fight,
                character_sheet=fighter.sheet_data,
                status=ParticipantStatus.ACTIVE,
            )
        self.type(self.orla, "encounter begin")
        return fight

    def type(self, character, line: str) -> str:
        with self.commits():
            return self.telnet(character, line)

    def fell_the_grunt(self) -> None:
        self.type(self.wynn, "strike Grunt")
        with force_every_check_outcome(ensure_canonical_check_outcome("Success")):
            self.type(self.orla, "encounter resolve")
        grunt = CombatOpponent.objects.get(name="Grunt")
        self.assertEqual(grunt.status, OpponentStatus.DEFEATED)

    def beat_tobias(self, fight: CombatEncounter) -> None:
        """A player's own body can be beaten too."""
        CombatOpponentFactory(
            encounter=fight,
            name="Tobias",
            objectdb_id=self.tobias.pk,
            objectdb_is_ephemeral=False,
            status=OpponentStatus.DEFEATED,
        )

    @tag("regression")
    def test_each_fighter_on_telnet_reads_that_a_round_has_opened(self) -> None:
        """Regression for #5998. No line said that the fight or a round had begun."""
        fight = self.open_fight()

        self.assertEqual(self.said(self.wynn).count(FIGHT_BEGINS), 1)
        # Tobias has no telnet session: a browser's page shows the round itself. Orla watches.
        for other in (self.tobias, self.orla):
            self.assertNotTold(other, FIGHT_BEGINS)

        # Struck by a cast in a fight that was already running, Orla has not joined it.
        self.connect_telnet(self.orla)
        CombatOpponentFactory(
            encounter=fight, name="Orla", objectdb_id=self.orla.pk, objectdb_is_ephemeral=False
        )
        self.type(self.orla, "encounter resolve")
        self.type(self.orla, "encounter begin")

        self.assertEqual(self.said(self.wynn).count(ROUND_TWO), 1)
        self.assertNotTold(self.orla, ROUND_TWO)
        self.assertEqual(self.said(self.wynn).count(FIGHT_BEGINS), 1)

    @tag("regression")
    def test_a_player_whom_a_cast_struck_reads_how_to_join(self) -> None:
        """Regression for #5998. The fight waited for the target, who was told nothing of it."""
        self.connect_telnet(self.tobias)
        SceneFactory(room=self.yard, is_active=True)
        technique = make_hostile_castable_technique()
        CharacterTechniqueFactory(character=self.wynn.sheet_data, technique=technique)
        CharacterAnimaFactory(character=self.wynn.sheet_data, current=20, maximum=20)
        # A scene cast is aimed at somebody who has taken part in the scene.
        for speaker in (self.wynn, self.tobias):
            self.type(speaker, "say Good evening.")

        self.type(self.wynn, f"cast {technique.name} at Tobias")

        self.assertEqual(self.said(self.tobias).count(FIGHT_BEGINS_JOIN), 1)
        self.assertNotTold(self.tobias, FIGHT_BEGINS)
        self.assertEqual(self.said(self.wynn).count(FIGHT_BEGINS), 1)
        self.assertIn("You join the fight.", self.type(self.tobias, "combat join"))

    @tag("regression")
    def test_a_challenger_on_telnet_reads_that_the_duel_was_accepted(self) -> None:
        """Regression for #5998. The challenger was told nothing when the duel was accepted.

        The line names the face that was challenged, never the character behind it."""
        mask = PersonaFactory(
            character_sheet=self.tobias.sheet_data, name="the Grey Fox", is_fake_name=True
        )
        set_active_persona(self.tobias.sheet_data, mask)
        self.type(self.wynn, "duel challenge the Grey Fox")

        with self.commits():
            accepted = self.web(self.tobias, "accept")

        self.assertTrue(accepted.detail.success, accepted.detail.message)
        told = self.said(self.wynn)
        self.assertEqual(
            told.count("A person wearing the Grey Fox accepts your duel challenge."), 1, told
        )
        self.assertLess(told.index("accepts your duel challenge"), told.index(FIGHT_BEGINS))
        self.assertNotIn("Tobias", told)
        self.assertNotTold(self.tobias, "accepts your duel challenge")

    @tag("regression")
    def test_somebody_unconscious_reads_the_line_they_wrote(self) -> None:
        """Regression for #5998. The room heard the line and its writer saw nothing."""
        with override_settings(SEED_SAMPLE_CONTENT=True):
            apply_condition(self.wynn, ensure_unconscious_condition())

        for line, own in (
            ("say hello", 'You say "hello"'),
            ("pose stirs.", "Wynn stirs."),
            ("emit A hand twitches.", "A hand twitches."),
        ):
            with self.subTest(line=line):
                self.assertIn(own, self.type(self.wynn, line))
        self.assertTold(self.tobias, 'Wynn says "hello"')

        # The waking room still does not reach them.
        self.type(self.tobias, "say Can you hear me")
        self.assertNotTold(self.wynn, "Can you hear me")

    @tag("regression")
    def test_a_beaten_opponent_has_fallen_and_is_gone_after_the_fight(self) -> None:
        """Regression for #5998. ``look`` listed a beaten opponent as if it still stood. Looking
        at an opponent also gave it a sheet, and the fight's end keeps a body that has one."""
        fight = self.open_fight()
        self.assertIn("Grunt", self.type(self.wynn, "look"))

        self.fell_the_grunt()
        # How a player is doing shows on the character.
        self.beat_tobias(fight)

        seen = self.type(self.wynn, "look")
        self.assertIn("Grunt (fallen)", seen)
        self.assertNotIn("Brute (fallen)", seen)
        self.assertNotIn("Tobias (fallen)", seen)
        self.assertIn("Grunt (fallen)", self.type(self.wynn, "look Grunt"))
        self.assertNotIn("(fallen)", self.type(self.wynn, "look Brute"))

        self.type(self.orla, "encounter end")

        fight.refresh_from_db()
        self.assertEqual(fight.outcome, EncounterOutcome.ABANDONED)
        seen = self.type(self.wynn, "look")
        self.assertNotIn("Grunt", seen)
        self.assertNotIn("Brute", seen)

    def test_a_second_look_reads_nothing_about_fights_again(self) -> None:
        """Who has fallen is kept in memory: the second look asks no table of the fight, with a
        fight and without one. A blow, or a GM who mends the row, shows on the next look."""
        self.assert_a_second_look_is_free("Tobias")

        fight = self.open_fight()
        self.assert_a_second_look_is_free("Grunt")
        self.fell_the_grunt()
        self.beat_tobias(fight)
        self.assert_a_second_look_is_free("Grunt")
        self.assertIn("Grunt (fallen)", self.type(self.wynn, "look"))

        grunt = CombatOpponent.objects.get(name="Grunt")
        grunt.status = OpponentStatus.ACTIVE
        grunt.save()
        self.assertNotIn("(fallen)", self.type(self.wynn, "look"))
        self.assertNotIn("(fallen)", self.type(self.wynn, "look Grunt"))

    def assert_a_second_look_is_free(self, name: str) -> None:
        for line in ("look", f"look {name}"):
            self.type(self.wynn, line)
            with CaptureQueriesContext(connection) as queries:
                self.type(self.wynn, line)
            read = [
                query["sql"]
                for query in queries.captured_queries
                if '"arxii_combat' in query["sql"] or '"arxii_roster' in query["sql"]
            ]
            with self.subTest(line=line):
                self.assertEqual(read, [])

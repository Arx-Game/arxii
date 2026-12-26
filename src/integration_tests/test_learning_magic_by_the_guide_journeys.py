"""Journeys through the help pages on magic and combat, typed the way the pages type them.

The pages call people and enemies by one word: ``cast harbor gate at thief``, ``combat
interpose bram``, ``combat mark thug``. A character's face is often two words, and so is an
enemy's name, so one word has to be enough wherever it names one of them.

- A cast outside a fight finds a person of the scene by one word of their name.
- In a fight an ally and an enemy are found the same way. A word two enemies share gets the
  numbered list, and a whole name still wins over a word of another.
- A pull that does nothing on a cast says so, and a pull short of anima names the anima.
- A cast that opens a fight says that a fight began.
- A yielded duel names the one winner, and a showy cast in a duel shakes neither player.
"""

from __future__ import annotations

from django.test import tag
from evennia.objects.models import ObjectDB

from actions.constants import ActionTargetType
from integration_tests.harness import ComesAndGoes, JourneyCase
from integration_tests.test_shaking_morale_journeys import every_check_at
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.combat.constants import OpponentStatus, ParticipantStatus
from world.combat.duels import create_pvp_duel
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    SpectacleConfigFactory,
)
from world.combat.models import CombatEncounter, CombatRoundAction
from world.combat.services import resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.magic.constants import TargetKind
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    ThreadFactory,
    ThreadPullCostFactory,
)
from world.magic.models import CharacterAnima, CharacterResonance
from world.scenes.constants import RoundStatus
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.tests.cast_test_helpers import (
    attach_behavior_altering_condition,
    grant_technique,
    make_benign_castable_technique,
    make_hostile_castable_technique,
    stand_in_room,
)
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.vitals.models import CharacterVitals

NOT_FOUND = "not found"


class OnTheDocks(JourneyCase):
    """Tessaly Marsh and Bram Holloway, both able to cast, with a scene running."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.docks = self.make_room("The Docks")
        self.scene = SceneFactory(room=self.docks)
        self.tessaly = self.caster("Tessaly Marsh")
        self.bram = self.caster("Bram Holloway")
        self.comfort = make_benign_castable_technique()
        self.comfort.name = "Hearth Comfort"
        self.comfort.save()
        attach_behavior_altering_condition(self.comfort)
        self.gate = make_hostile_castable_technique()
        self.gate.name = "Harbor Gate"
        self.gate.save()
        for technique in (self.comfort, self.gate):
            check_type = CheckTypeFactory()
            CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
            technique.action_template.check_type = check_type
            technique.action_template.save()
            for who in (self.tessaly, self.bram):
                grant_technique(who.sheet_data.primary_persona, technique)

    def caster(self, name: str) -> ObjectDB:
        character = self.make_player(name, room=self.docks)
        sheet = character.sheet_data
        CharacterAnimaFactory(character=sheet, current=30, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=500, max_health=500, base_max_health=500
        )
        return character

    def both_pose(self) -> None:
        self.telnet(self.tessaly, "pose checks the mooring lines.")
        self.telnet(self.bram, "pose looks up at her.")


@tag("regression")
class CastingAtAFriend(OnTheDocks):
    def lamplight_thread(self) -> CharacterResonance:
        """Bram's thread to Hearth Comfort, and the 10 points he holds to pull it with."""
        sheet = self.bram.sheet_data
        row = CharacterResonanceFactory(character_sheet=sheet, balance=10, lifetime_earned=10)
        ThreadFactory(
            owner=sheet,
            resonance=row.resonance,
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=self.comfort,
            level=0,
            name="Lamplight",
        )
        return row

    def test_a_first_name_finds_a_person_of_the_scene(self) -> None:
        """Regression for a cast that knew its target by the whole name only."""
        self.both_pose()

        with every_check_at("Success"):
            told = self.telnet(self.bram, "cast hearth comfort at tessaly")

        self.assertNotIn(NOT_FOUND, told)
        self.assertIn("Your technique resolves.", told)

    def test_somebody_who_has_not_posed_is_still_not_found(self) -> None:
        """Regression for the same line: one word finds nobody a whole name does not find."""
        self.telnet(self.bram, "pose waits alone.")

        for name in ("tessaly", "Tessaly Marsh"):
            with self.subTest(name=name):
                self.assertIn(NOT_FOUND, self.telnet(self.bram, f"cast hearth comfort at {name}"))

    def test_a_mask_hides_the_first_name_too(self) -> None:
        """Regression for the same line: a word of a real name does not see through a mask."""
        mask = PersonaFactory(
            character_sheet=self.tessaly.sheet_data, name="Stag Mask", is_fake_name=True
        )
        stand_in_room(mask, self.docks)
        self.both_pose()

        self.assertIn(NOT_FOUND, self.telnet(self.bram, "cast hearth comfort at tessaly"))
        with every_check_at("Success"):
            told = self.telnet(self.bram, "cast hearth comfort at stag")
        self.assertIn("Your technique resolves.", told)

    def test_a_pull_that_does_nothing_says_so(self) -> None:
        """Regression for a pull that was refused with "Invalid imbue amount."."""
        self.both_pose()
        row = self.lamplight_thread()
        ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=0)

        told = self.telnet(self.bram, "cast hearth comfort at Tessaly Marsh pull=Lamplight tier=1")

        self.assertIn("This pull would have no effect on that action.", told)
        self.assertNotIn("imbue", told)
        self.assertEqual(CharacterResonance.objects.get(pk=row.pk).balance, 10)

    def test_a_pull_without_the_anima_names_the_anima(self) -> None:
        """Regression for a pull short of anima that said the resonance was too little."""
        self.both_pose()
        self.lamplight_thread()
        ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=5)
        anima = CharacterAnima.objects.get(character=self.bram.sheet_data)
        anima.current = 2
        anima.save()

        told = self.telnet(self.bram, "cast hearth comfort at tessaly pull=Lamplight tier=1")

        self.assertIn("You do not have enough anima for this pull.", told)
        self.assertNotIn("resonance", told)

    def test_a_cast_that_opens_a_fight_says_a_fight_began(self) -> None:
        """Regression for a hostile cast that said it had resolved when it opened a fight."""
        self.both_pose()

        told = self.telnet(self.bram, "cast harbor gate at Tessaly Marsh")

        self.assertTrue(CombatEncounter.objects.filter(status=RoundStatus.DECLARING).exists())
        self.assertIn("You are in a fight now.", told)
        self.assertNotIn("resolves", told)


@tag("regression")
class NamingFightersByOneWord(OnTheDocks):
    def setUp(self) -> None:
        super().setUp()
        self.fight = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.docks, scene=self.scene
        )
        for who in (self.tessaly, self.bram):
            CombatParticipantFactory(
                encounter=self.fight,
                character_sheet=who.sheet_data,
                status=ParticipantStatus.ACTIVE,
            )
        self.thug = CombatOpponentFactory(encounter=self.fight, name="Wharf Thug")
        self.axe = CombatOpponentFactory(encounter=self.fight, name="Axe Man")

    def declared(self) -> CombatRoundAction:
        return CombatRoundAction.objects.get(
            participant__character_sheet=self.bram.sheet_data, round_number=1
        )

    def test_an_enemy_is_marked_and_attacked_by_one_word(self) -> None:
        """Regression for a fight that knew an enemy by the whole name only."""
        self.assertIn("You mark Wharf Thug.", self.telnet(self.bram, "combat mark thug"))

        self.assertNotIn(NOT_FOUND, self.telnet(self.bram, "cast harbor gate at thug"))
        self.assertEqual(self.declared().focused_opponent_target_id, self.thug.pk)

    def test_an_ally_is_guarded_by_one_word(self) -> None:
        """Regression for a fight that knew an ally by the whole name only."""
        told = self.telnet(self.bram, "combat interpose tessaly")

        self.assertNotIn(NOT_FOUND, told)
        self.assertEqual(
            self.declared().focused_ally_target.character_sheet_id, self.tessaly.sheet_data.pk
        )

    def test_a_word_two_enemies_share_asks_which(self) -> None:
        """Regression for the same lines: a word that fits two names gets the numbered list."""
        CombatOpponentFactory(encounter=self.fight, name="Dock Thug")

        told = self.telnet(self.bram, "combat mark thug")

        self.assertIn("More than one match for 'thug'", told)
        self.assertNotIn("You mark", told)
        self.assertIn("You mark Dock Thug.", self.telnet(self.bram, "combat mark dock thug"))

    def test_a_whole_name_wins_over_a_word_of_another(self) -> None:
        """Regression for the same lines: an enemy called Thug is the one ``thug`` names."""
        CombatOpponentFactory(encounter=self.fight, name="Thug")

        self.assertIn("You mark Thug.", self.telnet(self.bram, "combat mark thug"))


@tag("regression")
class ADuelBetweenFriends(ComesAndGoes, OnTheDocks):
    def setUp(self) -> None:
        super().setUp()
        self.duel = create_pvp_duel(self.bram.sheet_data, self.tessaly.sheet_data, self.docks)
        for who in (self.bram, self.tessaly):
            self.arrive(who)
        self.watch(self.tessaly)

    def test_a_yielded_duel_names_the_one_winner(self) -> None:
        """Regression for a yielded duel that called both players victorious."""
        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.bram, "combat yield")

        ending = "\n".join([self.said(self.tessaly), *self.mailbox(self.tessaly).rows])
        self.assertIn("Tessaly Marsh stands victorious.", ending)
        self.assertNotIn("Bram Holloway stand", ending)
        self.assertNotIn("Bram Holloway and", ending)

    def test_a_showy_cast_shakes_neither_player(self) -> None:
        """Regression for a duel line that said both players falter before the caster's spell."""
        SpectacleConfigFactory(
            critical_technique_min_intensity=1, critical_technique_min_success_level=1
        )
        self.gate.target_type = ActionTargetType.SINGLE
        self.gate.save()
        morale = [each.morale for each in self.duel.opponents.order_by("pk")]
        self.telnet(self.bram, "cast harbor gate at Tessaly Marsh")
        self.duel.refresh_from_db()

        with self.captureOnCommitCallbacks(execute=True), every_check_at("Critical Success"):
            resolve_round(self.duel)

        told = "\n".join([self.said(self.tessaly), *self.mailbox(self.tessaly).rows])
        self.assertIn("Harbor Gate", told)
        for word in ("falter", "shaken", "break before"):
            self.assertNotIn(word, told)
        after = self.duel.opponents.order_by("pk")
        self.assertEqual([each.morale for each in after], morale)
        self.assertTrue(all(each.status == OpponentStatus.ACTIVE for each in after))

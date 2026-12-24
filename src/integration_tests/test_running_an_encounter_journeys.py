"""Journeys for ``encounter`` (#1494, #3388, #5350): a scene's GM runs a combat encounter by
typing each line through the real command handler.

The rules the lines are held to:

- The GM of the scene (or staff) creates an encounter in the room, begins its rounds, resolves
  them, pauses and resumes it, and ends it. A player who does not run the fight is refused.
- ``add`` takes its options (``tier=``, ``pool=``, ``level=``) anywhere before the name, and the
  name takes the rest of the line. A position is named before an equals sign and found by its
  exact name in the room; a position that is not in the room is refused with the shared
  not-found line and adds nobody.
- ``addnamed`` stands a named character as the opponent under that character's own name; a
  name nobody answers to is refused with the shared not-found line.
- ``curve`` names an escalation curve, which may hold spaces, or ``none`` to clear it.

Orla runs the fight; Kit is a player in it. The Hall has a position called Gate.
"""

from __future__ import annotations

from django.test import tag
from evennia.utils.ansi import strip_ansi

from integration_tests.harness import JourneyCase
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.models import ObjectPosition
from world.combat.constants import (
    EncounterOutcome,
    OpponentTier,
    PaceMode,
    ParticipantStatus,
    RiskLevel,
    StakesLevel,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    EscalationCurveFactory,
    ThreatPoolFactory,
    seed_scaling_defaults,
)
from world.combat.models import CombatEncounter, CombatOpponent, DuelChallenge
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, seed_default_gm_level_caps
from world.scenes.constants import RoundStatus
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.vitals.models import CharacterVitals


class _TheHall(JourneyCase):
    """The Hall, a scene with Orla as its GM and Kit as a player, and a threat pool."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Hall")
        self.orla = self.make_player("Orla", room=self.hall)
        self.kit = self.make_player("Kit", room=self.hall)
        self.scene = SceneFactory(room=self.hall, is_active=True)
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.orla), is_gm=True)
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.kit))
        seed_scaling_defaults()
        self.pool = ThreatPoolFactory(name="soldiers")


class RunningAnEncounter(_TheHall):
    """A fight between rounds with one Grunt and Kit in it."""

    def setUp(self) -> None:
        super().setUp()
        # Staff may set any risk and opponent level; a GM's rank caps both.
        self.account_of(self.orla).is_staff = True
        self.account_of(self.orla).save()
        self.encounter = CombatEncounterFactory(
            room=self.hall,
            scene=self.scene,
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            risk_level=RiskLevel.MODERATE,
            stakes_level=StakesLevel.LOCAL,
        )
        CombatOpponentFactory(encounter=self.encounter, name="Grunt", tier=OpponentTier.MOOK)
        CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.kit.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        CharacterVitals.objects.get_or_create(
            character_sheet=self.kit.sheet_data,
            defaults={"health": 50, "max_health": 50, "base_max_health": 50},
        )

    def encounter_now(self) -> CombatEncounter:
        self.encounter.refresh_from_db()
        return self.encounter

    def add_line(self, name: str, *, position: str = "", extra: str = "") -> str:
        spoken = f"{position}={name}" if position else name
        return f"encounter add tier=mook pool={self.pool.pk} {extra}{spoken}"

    def test_the_gm_begins_resolves_pauses_and_ends_the_fight(self) -> None:
        self.assertIn("round begins", self.telnet(self.orla, "encounter begin").lower())
        self.assertEqual(self.encounter_now().status, RoundStatus.DECLARING)
        self.assertEqual(self.encounter_now().round_number, 1)

        told = self.telnet(self.orla, self.add_line("Soldier"))
        self.assertIn("Opponent 'Soldier' added to the encounter.", told)
        added = CombatOpponent.objects.get(encounter=self.encounter, name="Soldier")
        self.assertEqual((added.tier, added.threat_pool_id), (OpponentTier.MOOK, self.pool.pk))

        self.assertIn("The round resolves.", self.telnet(self.orla, "encounter resolve"))
        self.assertEqual(self.encounter_now().status, RoundStatus.BETWEEN_ROUNDS)

        self.assertIn("Encounter paused.", self.telnet(self.orla, "encounter pause"))
        self.assertTrue(self.encounter_now().is_paused)
        self.assertIn("Encounter resumed.", self.telnet(self.orla, "encounter pause"))
        self.assertFalse(self.encounter_now().is_paused)

        self.assertIn("Encounter ended.", self.telnet(self.orla, "encounter end"))
        self.assertEqual(self.encounter_now().status, RoundStatus.COMPLETED)
        self.assertEqual(self.encounter_now().outcome, EncounterOutcome.ABANDONED)

    def test_every_setting_is_read_from_its_word(self) -> None:
        self.assertIn(
            "encounter create <timed|ready|manual>",
            strip_ansi(self.telnet(self.orla, "encounter")),
        )
        self.assertIn(
            "encounter stakes <local|regional|national|continental|world>",
            strip_ansi(self.telnet(self.orla, "encounter stakes")),
        )
        self.assertIn(
            "'stakes' must be one of: local, regional, national, continental, world.",
            self.telnet(self.orla, "encounter stakes bogus"),
        )
        for line in (
            "stakes regional",
            "risk high",
            "pace manual",
            "timer 5",
            "curve none",
        ):
            with self.subTest(line=line):
                self.assertIn(
                    "Encounter settings updated.", self.telnet(self.orla, f"encounter {line}")
                )
        fight = self.encounter_now()
        self.assertEqual(
            (fight.stakes_level, fight.risk_level, fight.pace_mode, fight.pace_timer_minutes),
            (StakesLevel.REGIONAL, RiskLevel.HIGH, "manual", 5),
        )
        self.assertIn("Tier: ", self.telnet(self.orla, "encounter default boss"))

    def test_a_curve_is_named_with_spaces_and_cleared_with_none(self) -> None:
        curve = EscalationCurveFactory(name="Slow Burn Of Dread")

        told = self.telnet(self.orla, "encounter curve slow burn of dread")

        self.assertIn("Encounter settings updated.", told)
        self.assertEqual(self.encounter_now().escalation_curve, curve)
        self.assertIn(
            "No escalation curve named 'Slow Burn'.",
            self.telnet(self.orla, "encounter curve Slow Burn"),
        )
        self.assertEqual(self.encounter_now().escalation_curve, curve)
        self.telnet(self.orla, "encounter curve none")
        self.assertIsNone(self.encounter_now().escalation_curve)

    def test_a_new_opponent_takes_its_options_first_and_its_name_the_rest_of_the_line(self) -> None:
        self.assertIn(
            "Name, tier, and threat pool are required.",
            self.telnet(self.orla, "encounter add Gorehorn"),
        )
        self.assertIn(
            "Opponent 'Gorehorn the Old' added",
            self.telnet(self.orla, self.add_line("Gorehorn the Old")),
        )
        self.assertIn(
            "Opponent 'Wolf' added", self.telnet(self.orla, self.add_line("Wolf", extra="level=2 "))
        )
        self.assertEqual(CombatOpponent.objects.get(name="Wolf").level, 2)

    @tag("regression")
    def test_an_opponent_is_added_at_a_position_found_by_its_exact_name_in_the_room(self) -> None:
        """Regression for #5350. A position the room does not hold fell through to the plain
        name form, which added an opponent named 'Nowhere=Brigand'."""
        gate = PositionFactory(room=self.hall, name="Gate")
        PositionFactory(room=self.make_room("Elsewhere"), name="Cellar")

        self.assertIn(
            "Opponent 'Gorehorn' added",
            self.telnet(self.orla, self.add_line("Gorehorn", position="gate")),
        )
        placed = ObjectPosition.objects.get(
            objectdb=CombatOpponent.objects.get(name="Gorehorn").objectdb
        )
        self.assertEqual(placed.position, gate)

        for unfound in ("Nowhere", "Cellar"):
            with self.subTest(position=unfound):
                told = self.telnet(self.orla, self.add_line("Brigand", position=unfound))
                self.assertIn(f"'{unfound}' not found.", told)
        self.assertFalse(CombatOpponent.objects.filter(name__icontains="Brigand").exists())
        self.assertFalse(CombatOpponent.objects.filter(name__icontains="=").exists())

    def test_a_named_character_stands_as_an_opponent_under_her_own_name(self) -> None:
        persona = PersonaFactory(name="Lord Vane")

        told = self.telnet(
            self.orla, f"encounter addnamed tier=elite pool={self.pool.pk} Lord Vane"
        )

        self.assertIn("Opponent 'Lord Vane' added to the encounter.", told)
        self.assertEqual(CombatOpponent.objects.get(name="Lord Vane").persona, persona)
        self.assertIn(
            "'Nobody' not found.",
            self.telnet(self.orla, f"encounter addnamed tier=elite pool={self.pool.pk} Nobody"),
        )
        self.assertFalse(CombatOpponent.objects.filter(name="Nobody").exists())

    def test_fighters_are_removed_and_added_by_name(self) -> None:
        self.telnet(self.orla, self.add_line("Wolf"))

        self.assertIn(
            "Opponent 'Wolf' removed from the encounter.",
            self.telnet(self.orla, "encounter removenpc Wolf"),
        )
        self.assertIn("'Wolf' not found.", self.telnet(self.orla, "encounter removenpc Wolf"))
        self.assertIn(
            "Kit removed from the encounter.", self.telnet(self.orla, "encounter removepc Kit")
        )
        self.assertIn("Kit added to the encounter.", self.telnet(self.orla, "encounter addpc Kit"))
        self.assertIn("'Nobody' not found.", self.telnet(self.orla, "encounter addpc Nobody"))

    def test_a_lethal_duel_is_proposed_to_a_player(self) -> None:
        told = self.telnet(self.orla, f"encounter duel tier=boss pool={self.pool.pk} Kit=Warlord")

        self.assertIn("You propose a lethal duel: Warlord vs Kit.", told)

    @tag("regression")
    def test_a_lethal_duel_needs_a_gm_whose_danger_limit_reaches_it(self) -> None:
        """Regression for #5729. The scene's GM is refused, and the player hears of no duel."""
        gm = self.account_of(self.orla)
        gm.is_staff = False
        gm.save()
        seed_default_gm_level_caps()
        profile = GMProfileFactory(account=gm, level=GMLevel.STARTING)
        line = f"encounter duel tier=boss pool={self.pool.pk} Kit=Warlord"

        self.assertIn("does not permit danger above low", self.telnet(self.orla, line))
        self.assertFalse(DuelChallenge.objects.exists())

        profile.level = GMLevel.EXPERIENCED
        profile.save()
        self.assertIn("You propose a lethal duel: Warlord vs Kit.", self.telnet(self.orla, line))

    def test_a_player_who_does_not_run_the_fight_is_told_nothing_is_found(self) -> None:
        self.assertIn(
            "Only the scene's GM or staff can do that.", self.telnet(self.kit, "encounter pause")
        )
        self.assertIn("'Grunt' not found.", self.telnet(self.kit, "encounter removenpc Grunt"))
        self.assertIn("'Orla' not found.", self.telnet(self.kit, "encounter addpc Orla"))


class CreatingAnEncounter(_TheHall):
    """A room with a scene and no encounter yet."""

    def test_the_gm_creates_an_encounter_and_then_adds_to_it(self) -> None:
        told = self.telnet(self.orla, "encounter create ready").lower()
        self.assertIn("encounter #", told)
        self.assertIn("ready", told)

        encounter = CombatEncounter.objects.get(room=self.hall)
        self.assertEqual(encounter.scene_id, self.scene.pk)
        self.assertEqual(encounter.pace_mode, PaceMode.READY)

        told = self.telnet(self.orla, f"encounter add tier=mook pool={self.pool.pk} Soldier")
        self.assertIn("Opponent 'Soldier' added to the encounter.", told)
        self.assertTrue(CombatOpponent.objects.filter(encounter=encounter, name="Soldier").exists())

    def test_a_player_who_does_not_run_the_scene_cannot_create_one(self) -> None:
        told = self.telnet(self.kit, "encounter create")

        self.assertTrue(told)
        self.assertFalse(CombatEncounter.objects.filter(room=self.hall).exists())

"""Journeys for rooms with a magical charge (#3771).

The Ashen Chapel is charged with Dread (Abyssal) at 100; the Cold Crypt holds Dread at 30; the
Quiet Shrine holds Prayer (Celestial) at 20. The charge steps are the starter rows
(``seed_resonance_charge_tuning``): Faint from 1, Marked from 25, Heavy from 60, Overwhelming
from 100.

Maren is Celestial-led (80 percent), Isolde Celestial-led with a weaker aura (40), Tobias
Primal-led (60) and Vesna Abyssal-led with a strong aura (90). Names are invented.
"""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
from unittest.mock import PropertyMock, patch

from django.test import override_settings
from django.urls import reverse
from rest_framework import status

from actions.factories import (
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.test_refused_admin_saves_journeys import RefusedAdminSaveCase
from typeclasses.characters import Character as PlayedCharacter
from world.checks.constants import EffectType, PrimumRevealScope
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.models import ConditionInstance
from world.dreams.services import start_dreamwalk
from world.magic.constants import (
    AffinityInteractionAggressor,
    AffinityInteractionKind,
    ResonanceValence,
)
from world.magic.factories import (
    AffinityInteractionFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    ResonanceFactory,
    ensure_canonical_affinities,
    seed_resonance_charge_tuning,
)
from world.magic.models import Affinity, CharacterResonance, PrimumSighting
from world.magic.services.gain import tag_room_resonance
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin
from world.scenes.factories import SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique, make_benign_castable_technique
from world.traits.factories import CheckOutcomeFactory, CheckSystemSetupFactory
from world.vitals.models import CharacterVitals


class _ChargedRooms(ResonanceCacheIsolationMixin, RefusedAdminSaveCase):
    """The chapel, the crypt and the shrine, and four visitors with different auras."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        Affinity.objects.clear_cache()
        self.celestial, self.primal, self.abyssal = ensure_canonical_affinities()
        seed_resonance_charge_tuning()
        self.dread = ResonanceFactory(name="Dread", affinity=self.abyssal)
        self.ember = ResonanceFactory(name="Ember", affinity=self.primal)
        self.prayer = ResonanceFactory(name="Prayer", affinity=self.celestial)
        self._pairings()

        self.chapel = self.charged_room("The Ashen Chapel", self.dread, 100)
        self.crypt = self.charged_room("The Cold Crypt", self.dread, 30)
        self.shrine = self.charged_room("The Quiet Shrine", self.prayer, 20)
        self.yard = self.make_room("The Yard")
        self.exit_between("chapel", self.yard, self.chapel)
        self.exit_between("out", self.chapel, self.yard)

        self.maren = self.visitor("Maren", celestial=80, primal=10, abyssal=10)
        self.isolde = self.visitor("Isolde", celestial=40, primal=30, abyssal=30)
        self.tobias = self.visitor("Tobias", celestial=20, primal=60, abyssal=20)
        self.vesna = self.visitor("Vesna", celestial=5, primal=5, abyssal=90)
        self.watch(self.maren, self.isolde, self.tobias, self.vesna)

    # -- the world ------------------------------------------------------------------

    def _pairings(self) -> None:
        """The seeded pairings that matter here (caster affinity, place affinity)."""
        env = AffinityInteractionAggressor.ENVIRONMENT
        rows = (
            (self.celestial, self.abyssal, "opposed", "reject", env, False),
            (self.primal, self.abyssal, "opposed", "corrupt", env, False),
            (self.abyssal, self.abyssal, "aligned", "amplify", env, False),
            (self.abyssal, self.celestial, "opposed", "reject", env, True),
        )
        for source, place, valence, kind, aggressor, defiles in rows:
            AffinityInteractionFactory(
                source_affinity=source,
                environment_affinity=place,
                valence=ResonanceValence(valence),
                kind=AffinityInteractionKind(kind),
                aggressor=aggressor,
                severity_multiplier=Decimal("1.00"),
                caster_dominance_defiles=defiles,
            )

    @staticmethod
    def exit_between(name: str, room, destination):
        """An exit of the game's own typeclass from ``room`` to ``destination``."""
        exit_obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
        exit_obj.location = room
        exit_obj.destination = destination
        exit_obj.save()
        return exit_obj

    def charged_room(self, name: str, resonance, value: int):
        room = self.make_room(name)
        row = tag_room_resonance(room.room_profile, resonance)
        row.value = value
        row.save(update_fields=["value"])
        return room

    def visitor(self, name: str, *, celestial: int, primal: int, abyssal: int):
        character = self.make_player(name, room=self.yard)
        CharacterAuraFactory(
            character=character.sheet_data,
            celestial=Decimal(celestial),
            primal=Decimal(primal),
            abyssal=Decimal(abyssal),
        )
        return character

    # -- seams ------------------------------------------------------------------------

    def enter(self, who, room) -> None:
        """Move ``who`` into ``room`` through the real move, as walking through an exit does."""
        self.assertTrue(who.move_to(room, quiet=True))

    def carried(self, who) -> set[str]:
        return set(
            ConditionInstance.objects.filter(target=who).values_list("condition__name", flat=True)
        )

    def corruption(self, who, resonance) -> int:
        row = CharacterResonance.objects.filter(
            character_sheet=who.sheet_data, resonance=resonance
        ).first()
        return row.corruption_current if row is not None else 0

    @contextmanager
    def sockets_open(self):
        """Every character is on a web session while the block runs, so room frames are sent.

        Work done on commit (a frame pushed after a round resolves) runs when the block ends.
        """
        with patch.object(PlayedCharacter, "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            with self.captureOnCommitCallbacks(execute=True):
                yield

    def pushed_charge_blocks(self, who) -> list[dict]:
        """The ``charge`` block of every ``room_state`` frame the game has sent ``who`` so far."""
        blocks = []
        for _args, kwargs in self.mailbox(who).calls:
            if "room_state" not in kwargs:
                continue
            frame_args, payload = kwargs["room_state"]
            self.assertEqual(frame_args, ())
            blocks.append(payload["charge"])
        return blocks

    def charge_block(self, who) -> dict:
        """The ``charge`` block of a fresh ``room_state`` frame sent to ``who`` now."""
        with self.sockets_open():
            who.send_room_state()
        return self.pushed_charge_blocks(who)[-1]


class ArrivingInAChargedRoom(_ChargedRooms):
    def test_arriving_names_no_resonance_to_someone_who_cannot_sense_it(self) -> None:
        self.enter(self.isolde, self.chapel)

        self.assertNotTold(self.isolde, "Dread")
        self.assertEqual(self.charge_block(self.isolde)["sensed"], [])

    def test_a_primal_visitor_gains_no_corruption_by_arriving(self) -> None:
        self.enter(self.tobias, self.chapel)

        self.assertEqual(self.corruption(self.tobias, self.dread), 0)

    def test_a_strong_abyssal_visitor_overpowers_a_celestial_place_and_feels_nothing(self) -> None:
        self.enter(self.vesna, self.shrine)

        self.assertEqual(self.carried(self.vesna), set())
        self.assertEqual(self.said(self.vesna).strip(), "")

    def test_walking_in_through_a_real_exit_reaches_the_place(self) -> None:
        self.telnet(self.maren, "chapel")

        self.assertEqual(self.maren.location, self.chapel)

    def test_somebody_already_in_the_room_is_told_nothing_of_her_arrival(self) -> None:
        wick = self.make_player("Wick", room=self.chapel)
        self.watch(wick)

        self.enter(self.maren, self.chapel)

        # A bystander reads no resonance, no condition, no charge.
        self.assertNotTold(wick, "Dread")
        self.assertEqual(self.carried(wick), set())
        self.assertEqual(self.charge_block(wick), {"sensed": [], "line": ""})
        self.assertNotIn("You sense", self.telnet(wick, "look"))

    def test_nobody_is_ever_blocked_from_leaving(self) -> None:
        self.enter(self.maren, self.chapel)

        self.telnet(self.maren, "out")

        self.assertEqual(self.maren.location, self.yard)


@override_settings(SEED_SAMPLE_CONTENT=True)
class WakingFromADreamIntoAnotherRoom(_ChargedRooms):
    """The dream's escape lever puts a waking dreamer in her host's room without a move.

    The location is written directly, so no arrival hook runs: what a place lays on a visitor
    has to be reconciled on that path too.
    """

    def setUp(self) -> None:
        super().setUp()
        from world.vitals.seeds import (
            ensure_dream_room,
            ensure_foundational_capabilities,
            ensure_sleeping_condition,
        )

        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        ensure_dream_room()
        self.host = self.make_player("Host", room=self.yard)

    def sleep_and_wake_at(self, sleeper, host_room) -> None:
        self.host.move_to(host_room, quiet=True)
        self.assertTrue(self.web(sleeper, "sleep").detail.success)
        start_dreamwalk(dreamer=sleeper.sheet_data, host=self.host.sheet_data)
        self.assertTrue(self.web(sleeper, "wake").detail.success)
        self.assertEqual(sleeper.location, host_room)

    def test_she_wakes_in_her_hosts_room_and_not_the_one_she_fell_asleep_in(self) -> None:
        self.enter(self.maren, self.chapel)

        self.sleep_and_wake_at(self.maren, self.yard)

    def test_she_wakes_in_a_charged_room_her_host_stands_in(self) -> None:
        self.sleep_and_wake_at(self.maren, self.chapel)


class ReadingARoomsCharge(_ChargedRooms):
    """Maren holds Dread; Tobias holds nothing the chapel is charged with until Magesight."""

    def setUp(self) -> None:
        super().setUp()
        CharacterResonanceFactory(
            character_sheet=self.maren.sheet_data,
            resonance=self.dread,
            balance=5,
            lifetime_earned=5,
        )
        CharacterAnimaFactory(character=self.tobias.sheet_data, current=40, maximum=40)
        CharacterVitals.objects.create(
            character_sheet=self.tobias.sheet_data, health=50, max_health=50, base_max_health=50
        )
        self.scene = SceneFactory(room=self.chapel)
        self.magesight = self._magesight_technique()
        self.enter(self.maren, self.chapel)
        self.enter(self.tobias, self.chapel)

    def _magesight_technique(self):
        pool = ConsequencePoolFactory(name="Magesight")
        tier = CheckOutcomeFactory(name="Success", success_level=1)
        consequence = ConsequenceFactory(outcome_tier=tier, label="Sense one")
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.REVEAL_PRIMUM,
            primum_reveal=PrimumRevealScope.STRONGEST,
        )
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        technique = make_benign_castable_technique()
        technique.name = "Magesight"
        technique.anima_cost = 1
        technique.save()
        template = technique.action_template
        template.consequence_pool = pool
        template.save(update_fields=["consequence_pool"])
        grant_technique(self.tobias.sheet_data.primary_persona, technique)
        return technique

    def cast_magesight(self) -> None:
        with force_check_outcome(CheckOutcomeFactory(name="Success")):
            response = self.api(self.account_of(self.tobias)).post(
                reverse("sceneactionrequest-cast"),
                {
                    "scene": self.scene.pk,
                    "initiator_persona": self.tobias.sheet_data.primary_persona.pk,
                    "technique_id": self.magesight.pk,
                },
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)

    def test_a_character_who_holds_the_resonance_reads_a_band_word_and_no_number(self) -> None:
        block = self.charge_block(self.maren)

        self.assertEqual(block["line"], "You sense Dread here: Overwhelming.")
        (row,) = block["sensed"]
        self.assertEqual(row["step_name"], "Overwhelming")
        self.assertNotIn("100", str(block))
        self.assertIn("You sense Dread here: Overwhelming.", self.telnet(self.maren, "look"))

    def test_a_character_who_holds_nothing_reads_no_line_and_no_heading(self) -> None:
        self.assertEqual(self.charge_block(self.tobias), {"sensed": [], "line": ""})
        self.assertNotIn("You sense", self.telnet(self.tobias, "look"))

    def test_a_magesight_check_shows_it_until_she_leaves(self) -> None:
        wick = self.make_player("Wick", room=self.chapel)
        self.watch(wick)
        self.cast_magesight()

        self.assertEqual(
            self.charge_block(self.tobias)["line"], "You sense Dread here: Overwhelming."
        )
        self.assertTrue(self.charge_block(self.tobias)["sensed"][0]["from_sighting"])
        # What Tobias's check showed him is his alone: Wick, in the same room, reads nothing.
        self.assertEqual(self.charge_block(wick), {"sensed": [], "line": ""})
        self.assertNotIn("You sense", self.telnet(wick, "look"))
        self.enter(self.tobias, self.yard)
        self.enter(self.tobias, self.chapel)
        self.assertEqual(self.charge_block(self.tobias)["sensed"], [])
        self.assertFalse(PrimumSighting.objects.filter(resonance__isnull=False).exists())

    def test_renaming_a_band_changes_the_word_on_the_next_look(self) -> None:
        from world.magic.models import ResonanceChargeStep

        step = ResonanceChargeStep.objects.get(rank=4)
        step.name = "Smothering"
        step.save(update_fields=["name"])

        self.assertEqual(self.charge_block(self.maren)["line"], "You sense Dread here: Smothering.")

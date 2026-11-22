"""Journeys for rooms with a magical charge (#3771).

The Ashen Chapel is charged with Dread (Abyssal) at 100; the Cold Crypt holds Dread at 30; the
Quiet Shrine holds Prayer (Celestial) at 20. The charge steps are the starter rows
(``seed_resonance_charge_tuning``): Faint from 1, Marked from 25, Heavy from 60, Overwhelming
from 100, each worth its rank in match power and in corruption per round.

Maren is Celestial-led (80 percent), Isolde Celestial-led with a weaker aura (40), Tobias
Primal-led (60) and Vesna Abyssal-led with a strong aura (90). Staff authored two hindrance
tiers for a Celestial visitor in an Abyssal place (from 1 and from 60) and one for a Primal
visitor. Names are invented.

Staff author all of it in the admin: the hindrance tiers (and the refusals the form gives), the
charge steps and the cap, and the Required content page lists a pairing that has no tier yet.
"""

from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
from unittest.mock import PropertyMock, patch

from django.test import override_settings
from django.urls import reverse
from rest_framework import status

from actions.constants import ActionBackend, ActionTargetType
from actions.factories import (
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.test_refused_admin_saves_journeys import RefusedAdminSaveCase
from integration_tests.test_shaking_morale_journeys import every_check_at
from typeclasses.characters import Character as PlayedCharacter
from world.checks.constants import EffectType, PrimumRevealScope
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.dreams.services import start_dreamwalk
from world.magic.constants import (
    AffinityInteractionAggressor,
    AffinityInteractionKind,
    ResonanceValence,
    TargetKind,
)
from world.magic.factories import (
    AffinityInteractionFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadResonanceFactory,
    ensure_canonical_affinities,
    seed_resonance_charge_tuning,
)
from world.magic.models import Affinity, CharacterResonance, PrimumSighting, Thread
from world.magic.models.resonance_environment import ResonanceAlignmentBoonTier
from world.magic.services.gain import tag_room_resonance
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin
from world.scenes.constants import RoundStatus, SceneRoundMode, SceneRoundStartReason
from world.scenes.factories import SceneFactory, SceneRoundFactory, SceneRoundParticipantFactory
from world.scenes.tests.cast_test_helpers import grant_technique, make_benign_castable_technique
from world.traits.factories import CheckOutcomeFactory, CheckSystemSetupFactory
from world.vitals.models import CharacterVitals

HEAVY_LINE = "The chapel bears down on you like a hand on the neck."
LIGHT_LINE = "A chill follows you in."
PRIMAL_LINE = "The place is working on you. Staying will change you."


class _ChargedRooms(ResonanceCacheIsolationMixin, RefusedAdminSaveCase):
    """The chapel, the crypt and the shrine, four visitors with different auras, and staff.

    Staff are signed in to the admin through ``self.client`` (``RefusedAdminSaveCase``).
    """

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
        self._tiers()

        self.chapel = self.charged_room("The Ashen Chapel", self.dread, 100)
        self.crypt = self.charged_room("The Cold Crypt", self.dread, 30)
        self.shrine = self.charged_room("The Quiet Shrine", self.prayer, 20)
        self.yard = self.make_room("The Yard")
        self.through_the_door = self.exit_between("chapel", self.yard, self.chapel)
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

    def _tiers(self) -> None:
        """Hindrance tiers staff authored: a heavy and a light one, and one for a Primal visitor."""
        from world.magic.models import AffinityInteraction

        def tier(source, place, minimum: int, name: str, line: str) -> None:
            row = ResonanceAlignmentBoonTier(
                affinity_interaction=AffinityInteraction.objects.get(
                    source_affinity=source, environment_affinity=place
                ),
                min_magnitude=minimum,
                condition_template=ConditionTemplateFactory(name=name, player_description=line),
            )
            row.full_clean()
            row.save()

        tier(self.celestial, self.abyssal, 1, "Chilled by Dread", LIGHT_LINE)
        tier(self.celestial, self.abyssal, 60, "Crushed by Dread", HEAVY_LINE)
        tier(self.primal, self.abyssal, 1, "Worked on by Dread", PRIMAL_LINE)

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
    def test_an_opposed_visitor_reads_the_tier_her_aura_reaches(self) -> None:
        self.enter(self.maren, self.chapel)
        self.enter(self.isolde, self.chapel)

        self.assertEqual(self.carried(self.maren), {"Crushed by Dread"})
        self.assertIn(HEAVY_LINE, self.said(self.maren))
        self.assertEqual(self.carried(self.isolde), {"Chilled by Dread"})
        self.assertIn(LIGHT_LINE, self.said(self.isolde))

    def test_a_lighter_charge_reads_a_lighter_tier(self) -> None:
        self.enter(self.maren, self.crypt)

        self.assertEqual(self.carried(self.maren), {"Chilled by Dread"})
        self.assertIn(LIGHT_LINE, self.said(self.maren))
        self.assertNotIn(HEAVY_LINE, self.said(self.maren))

    def test_the_line_names_no_resonance_to_someone_who_cannot_sense_it(self) -> None:
        self.enter(self.isolde, self.chapel)

        self.assertNotTold(self.isolde, "Dread")
        self.assertEqual(self.charge_block(self.isolde)["sensed"], [])

    def test_a_primal_visitor_is_told_the_place_works_on_her_and_gains_no_corruption(self) -> None:
        self.enter(self.tobias, self.chapel)

        self.assertEqual(self.carried(self.tobias), {"Worked on by Dread"})
        self.assertIn(PRIMAL_LINE, self.said(self.tobias))
        self.assertEqual(self.corruption(self.tobias, self.dread), 0)

    def test_a_strong_abyssal_visitor_overpowers_a_celestial_place_and_feels_nothing(self) -> None:
        self.enter(self.vesna, self.shrine)

        self.assertEqual(self.carried(self.vesna), set())
        self.assertEqual(self.said(self.vesna).strip(), "")

    def test_logging_back_in_to_the_place_meets_it_again(self) -> None:
        self.enter(self.maren, self.chapel)
        self.maren.at_post_unpuppet()
        self.assertEqual(self.carried(self.maren), set())
        self.maren.location = self.chapel

        with patch.object(type(self.maren), "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            self.maren.at_post_puppet()

        self.assertEqual(self.carried(self.maren), {"Crushed by Dread"})
        self.assertIn(HEAVY_LINE, self.said(self.maren))

    def test_walking_in_through_a_real_exit_meets_the_place_too(self) -> None:
        self.assertEqual(self.carried(self.maren), set())

        self.telnet(self.maren, "chapel")

        self.assertEqual(self.maren.location, self.chapel)
        self.assertEqual(self.carried(self.maren), {"Crushed by Dread"})
        self.assertTold(self.maren, HEAVY_LINE)

    def test_somebody_already_in_the_room_is_told_nothing_of_her_arrival(self) -> None:
        wick = self.make_player("Wick", room=self.chapel)
        self.watch(wick)

        self.enter(self.maren, self.chapel)

        self.assertIn(HEAVY_LINE, self.said(self.maren))
        # The line is the visitor's own: a bystander reads no line, no condition, no charge.
        self.assertNotTold(wick, HEAVY_LINE)
        self.assertNotTold(wick, "Dread")
        self.assertEqual(self.carried(wick), set())
        self.assertEqual(self.charge_block(wick), {"sensed": [], "line": ""})
        self.assertNotIn("You sense", self.telnet(wick, "look"))

    def test_leaving_clears_the_condition_and_nobody_is_ever_blocked(self) -> None:
        self.enter(self.maren, self.chapel)
        self.assertEqual(self.carried(self.maren), {"Crushed by Dread"})

        self.telnet(self.maren, "out")

        self.assertEqual(self.maren.location, self.yard)
        self.assertEqual(self.carried(self.maren), set())
        # The hindrance was told once, on arrival; leaving it says nothing more of it.
        self.assertEqual(self.said(self.maren).count(HEAVY_LINE), 1)

    def test_leaving_clears_her_condition_after_staff_swapped_the_tier_and_keeps_a_spells(
        self,
    ) -> None:
        """Staff change the tier's condition while she stands in the chapel carrying the old one.

        The old condition is no longer one any tier names, so only where it came from says it
        is the place's: she still sheds it on leaving, and a ward a spell put on her stays.
        """
        from world.conditions.services import apply_condition

        self.enter(self.maren, self.chapel)
        ward = ConditionTemplateFactory(name="Sun Ward", player_description="A warm light.")
        apply_condition(self.maren, ward, source_description="a ward spell")
        swapped = ConditionTemplateFactory(name="Crushing Weight", player_description="Heavier.")
        tier = ResonanceAlignmentBoonTier.objects.get(min_magnitude=60)
        data = self.change_post(
            reverse("admin:arxii_resonancealignmentboontier_change", args=[tier.pk])
        )
        data["condition_template"] = str(swapped.pk)
        self.assertEqual(
            self.client.post(
                reverse("admin:arxii_resonancealignmentboontier_change", args=[tier.pk]), data
            ).status_code,
            302,
        )
        self.assertEqual(self.carried(self.maren), {"Crushed by Dread", "Sun Ward"})

        self.enter(self.maren, self.yard)

        self.assertEqual(self.carried(self.maren), {"Sun Ward"})


@override_settings(SEED_SAMPLE_CONTENT=True)
class WakingFromADreamIntoAnotherRoom(_ChargedRooms):
    """The dream's escape lever puts a waking dreamer in her host's room without a move.

    The location is written directly, so no arrival hook runs: the place's condition has to be
    reconciled on that path too, or the old room's hindrance stays and the new room's is
    never laid.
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

    def test_the_hindrance_of_the_room_she_fell_asleep_in_does_not_follow_her(self) -> None:
        self.enter(self.maren, self.chapel)
        self.assertEqual(self.carried(self.maren), {"Crushed by Dread"})

        self.sleep_and_wake_at(self.maren, self.yard)

        self.assertEqual(self.carried(self.maren), set())

    def test_the_room_she_wakes_in_lays_its_hindrance_and_tells_her(self) -> None:
        self.sleep_and_wake_at(self.maren, self.chapel)

        self.assertEqual(self.carried(self.maren), {"Crushed by Dread"})
        self.assertIn(HEAVY_LINE, self.said(self.maren))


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


class CastingWhereTheRoomAnswers(_ChargedRooms):
    """Tobias works an Ember gift (his thread at level 100); the hall holds Ember."""

    def setUp(self) -> None:
        super().setUp()
        from world.magic.factories import _make_resist_corruption_check_type

        _make_resist_corruption_check_type()
        # A cast in a scene awards kudos through ``accrue``; this journey is about the power
        # line, so the award is stubbed (its own journeys cover it).
        accrue = patch("world.scenes.action_services.accrue")
        accrue.start()
        self.addCleanup(accrue.stop)
        self.sheet = self.tobias.sheet_data
        CharacterAnimaFactory(character=self.sheet, current=30, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=50, max_health=50, base_max_health=50
        )
        gift = GiftFactory(name="Pyrecraft")
        gift.resonances.add(self.ember)
        ThreadFactory(
            owner=self.sheet,
            target_kind=TargetKind.GIFT,
            target_trait=None,
            target_gift=gift,
            resonance=self.ember,
            level=100,
            developed_points=100,
        )
        CharacterResonanceFactory(
            character_sheet=self.sheet, resonance=self.ember, balance=10, lifetime_earned=10
        )
        self.technique = make_benign_castable_technique()
        self.technique.name = "Gout of Cinders"
        self.technique.gift = gift
        self.technique.anima_cost = 4
        self.technique.intensity = 6
        self.technique.control = 6
        self.technique.save()
        grant_technique(self.sheet.primary_persona, self.technique)
        self.tobias.threads.invalidate()
        self.hall = self.charged_room("The Forge Hall", self.ember, 30)
        self.cold = self.make_room("The Bare Hall")
        self.scene_hall = SceneFactory(room=self.hall)
        self.scene_cold = SceneFactory(room=self.cold)

    def card(self) -> list[tuple[str, str, int]]:
        response = self.api(self.account_of(self.tobias)).get(
            reverse("sceneactionrequest-castable-techniques"),
            {"initiator_persona": self.sheet.primary_persona.pk},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        (row,) = [r for r in response.json() if r["id"] == self.technique.pk]
        return [
            (line["kind"], line["text"], line["amount"])
            for line in row["cast_preview"]["surroundings"]
        ]

    def cast(self, scene, *, worked_in=None) -> dict[str, int]:
        body = {
            "scene": scene.pk,
            "initiator_persona": self.sheet.primary_persona.pk,
            "technique_id": self.technique.pk,
        }
        if worked_in is not None:
            body["preferred_resonance_id"] = worked_in.pk
        response = self.api(self.account_of(self.tobias)).post(
            reverse("sceneactionrequest-cast"), body, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        return {
            entry["source_label"]: entry["amount"]
            for entry in response.json()["result"]["power_ledger"]["entries"]
            if entry["stage"] == "environment"
        }

    def test_the_card_and_the_ledger_agree_and_an_uncharged_room_has_neither(self) -> None:
        self.enter(self.tobias, self.hall)
        label = "Your Ember answers the place"

        self.assertEqual(self.card(), [("match", label, 2)])
        self.assertEqual(self.cast(self.scene_hall), {label: 2})

        row = tag_room_resonance(self.hall.room_profile, self.ember)
        row.value = 100  # a higher band gives more power
        row.save(update_fields=["value"])
        self.assertEqual(self.card(), [("match", label, 4)])

        self.enter(self.tobias, self.cold)
        self.assertEqual(self.card(), [])
        self.assertEqual(self.cast(self.scene_cold), {})

    def test_staff_retune_a_step_and_the_cap_and_the_next_cast_card_follows(self) -> None:
        """Staff edit the charge steps and the cap on the config page; a later card reads both.

        The hall holds Ember at 30, which reads as the second step (worth 2 power). Staff make
        that step worth 5 and cap what a cast can gain at 4, on the one page, and the same
        card then shows 4: the step edit and the cap both reached it.
        """
        from world.magic.models import ResonanceChargeStep
        from world.magic.services.resonance_environment import get_resonance_environment_config

        self.enter(self.tobias, self.hall)
        label = "Your Ember answers the place"
        self.assertEqual(self.card(), [("match", label, 2)])
        url = reverse(
            "admin:arxii_resonanceenvironmentconfig_change",
            args=[get_resonance_environment_config().pk],
        )
        page = self.client.get(url)
        for heading in (
            "Resonance charge steps",
            "Corruption per round",
            "Most match power a cast can gain",
        ):
            self.assertContains(page, heading)
        steps = next(
            inline.formset
            for inline in page.context["inline_admin_formsets"]
            if inline.formset.model is ResonanceChargeStep
        )
        data = self.change_post(url)
        marked = [form.instance.rank for form in steps.forms].index(2)
        data[f"{steps.prefix}-{marked}-match_power"] = "5"
        data["resonance_match_power_cap"] = "4"

        self.assertEqual(self.client.post(url, data).status_code, 302)

        self.assertEqual(self.card(), [("match", label, 4)])
        self.assertEqual(self.cast(self.scene_hall), {label: 4})

    def test_a_rejecting_pairing_backfires_only_while_the_place_is_the_one_acting(self) -> None:
        """A reject row with the environment acting backfires the cast; with the caster, never.

        Tobias (Primal) casts in a Celestial hall. The Primal-in-Celestial row rejects him and
        carries a backfire pool. With the environment acting, a cast that meets a failed
        endurance check leaves him burned. Staff then make the caster the one acting on the same
        row (the interaction form's help text says this): the same cast, the same failed
        check, burns nobody.
        """
        from world.checks.factories import CheckTypeFactory
        from world.conditions.services import remove_condition
        from world.magic.constants import ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME
        from world.magic.models import AffinityInteraction

        failure = CheckOutcomeFactory(name="Failure", success_level=-1)
        burn = ConditionTemplateFactory(name="Hallowed Burn")
        consequence = ConsequenceFactory(outcome_tier=failure, label="Burned by hallowed ground")
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.APPLY_CONDITION,
            condition_template=burn,
        )
        pool = ConsequencePoolFactory(name="Hallowed backfire")
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        CheckTypeFactory(name=ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME)
        pairing = AffinityInteractionFactory(
            source_affinity=self.primal,
            environment_affinity=self.celestial,
            valence=ResonanceValence.OPPOSED,
            kind=AffinityInteractionKind.REJECT,
            aggressor=AffinityInteractionAggressor.ENVIRONMENT,
            severity_multiplier=Decimal("1.00"),
            consequence_pool=pool,
        )
        bright = self.charged_room("The Bright Hall", self.prayer, 100)
        scene = SceneFactory(room=bright)
        self.enter(self.tobias, bright)

        with force_check_outcome(failure):
            self.cast(scene)
        self.assertIn("Hallowed Burn", self.carried(self.tobias))

        remove_condition(self.tobias, burn)
        pairing.aggressor = AffinityInteractionAggressor.CASTER
        pairing.save(update_fields=["aggressor"])
        AffinityInteraction.objects.clear_cache()
        with force_check_outcome(failure):
            self.cast(scene)
        self.assertNotIn("Hallowed Burn", self.carried(self.tobias))

    def test_a_cast_worked_in_the_other_resonance_on_her_thread_gets_no_line(self) -> None:
        """A cast is worked in ONE resonance (ADR-5231): the hall's Ember answers only that one.

        Tobias's thread on the gift holds Ember and Prayer. The hall is charged with Ember, so
        the line is "Your Ember answers the place" for a cast worked in Ember (his usual) and
        there is none for a cast worked in Prayer: he does not collect power tied to a
        resonance he did not work the cast in.
        """
        thread = Thread.objects.get(owner=self.sheet, target_gift=self.technique.gift)
        ThreadResonanceFactory(thread=thread, resonance=self.prayer, amount=100)
        CharacterResonanceFactory(
            character_sheet=self.sheet, resonance=self.prayer, balance=10, lifetime_earned=10
        )
        self.tobias.threads.invalidate()
        self.enter(self.tobias, self.hall)
        label = "Your Ember answers the place"
        response = self.api(self.account_of(self.tobias)).get(
            reverse("sceneactionrequest-castable-techniques"),
            {"initiator_persona": self.sheet.primary_persona.pk},
        )
        (row,) = [r for r in response.json() if r["id"] == self.technique.pk]
        options = {o["name"]: o for o in row["resonance_options"]}

        # The picker shows what each choice is worth here: the line for Ember, none for Prayer.
        self.assertEqual(set(options), {"Ember", "Prayer"})
        self.assertEqual(options["Ember"]["place_match"]["text"], label)
        self.assertEqual(options["Ember"]["place_match"]["amount"], 2)
        self.assertIsNone(options["Prayer"]["place_match"])
        # The card prices the usual resonance (Ember, the thread's own), the same line.
        self.assertEqual(self.card(), [("match", label, 2)])
        # The cast takes the line only in the resonance it is worked in.
        self.assertEqual(self.cast(self.scene_hall, worked_in=self.ember), {label: 2})
        self.assertNotIn(label, self.cast(self.scene_hall, worked_in=self.prayer))


class LingeringInACorruptingPlace(_ChargedRooms):
    """Scene rounds in the chapel (Dread 100, Overwhelming: 4 a round) and the crypt (30: 2).

    Tobias is Primal at 60 percent: ceil(4 x 0.6) = 3 in the chapel, ceil(2 x 0.6) = 2 in the
    crypt, each for a round he takes part in.
    """

    def setUp(self) -> None:
        super().setUp()
        self.pip = self.visitor("Pip", celestial=20, primal=60, abyssal=20)
        self.wren = self.visitor("Wren", celestial=20, primal=60, abyssal=20)
        self.watch(self.pip, self.wren)

    def strict_round(self, room, *who):
        rnd = SceneRoundFactory(
            room=room.room_profile,
            status=RoundStatus.DECLARING,
            round_number=1,
            mode=SceneRoundMode.STRICT,
            start_reason=SceneRoundStartReason.OPT_IN,
            advance_quorum_pct=100,
        )
        for character in who:
            self.enter(character, room)
            SceneRoundParticipantFactory(scene_round=rnd, character_sheet=character.sheet_data)
        return rnd

    def test_only_the_character_who_took_part_gains_corruption_and_more_in_a_heavier_band(
        self,
    ) -> None:
        self.strict_round(self.chapel, self.tobias, self.pip, self.wren, self.vesna)
        self.enter(self.wren, self.yard)  # left the room: she reads a different place

        with self.sockets_open():
            self.web(self.tobias, "pass_round")
            self.web(self.vesna, "pass_round")
            self.web(self.vesna, "force_resolve_round")

        self.assertEqual(self.corruption(self.tobias, self.dread), 3)
        # The tick itself pushed Tobias a fresh room frame: corruption made him a holder of
        # Dread, so he now reads the chapel's charge (the recorded exception to sensing, and
        # his panel was not left on the old, empty block). Pip, who took none, was pushed none.
        self.assertEqual(
            self.pushed_charge_blocks(self.tobias)[-1]["line"],
            "You sense Dread here: Overwhelming.",
        )
        self.assertEqual(self.pushed_charge_blocks(self.pip), [])
        self.assertEqual(
            self.charge_block(self.tobias)["line"], "You sense Dread here: Overwhelming."
        )
        self.assertEqual(self.charge_block(self.pip)["sensed"], [])
        # Told on arrival that the place works on him; the rising corruption itself is silent
        # until it reaches a stage (Decision 7: she learns the resonance by being changed).
        self.assertTold(self.tobias, PRIMAL_LINE)
        self.assertNotTold(self.tobias, "Dread")
        self.assertEqual(self.corruption(self.pip, self.dread), 0)  # did not declare
        self.assertNotTold(self.pip, "Dread")
        self.assertEqual(self.corruption(self.wren, self.dread), 0)  # left
        self.assertEqual(self.corruption(self.vesna, self.dread), 0)  # her own place
        self.assertNotTold(self.vesna, "Dread")

    def test_a_lighter_band_costs_less(self) -> None:
        self.strict_round(self.crypt, self.tobias, self.pip)

        self.web(self.tobias, "pass_round")
        self.web(self.pip, "force_resolve_round")

        self.assertEqual(self.corruption(self.tobias, self.dread), 2)

    def test_an_open_round_ticks_only_the_character_whose_action_drove_it(self) -> None:
        rnd = SceneRoundFactory(
            room=self.chapel.room_profile,
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            mode=SceneRoundMode.OPEN,
            start_reason=SceneRoundStartReason.OPT_IN,
        )
        for character in (self.tobias, self.pip):
            self.enter(character, self.chapel)
            SceneRoundParticipantFactory(scene_round=rnd, character_sheet=character.sheet_data)

        self.web(self.tobias, "pass_round")

        self.assertEqual(self.corruption(self.tobias, self.dread), 3)
        self.assertEqual(self.corruption(self.pip, self.dread), 0)
        self.assertNotTold(self.pip, "Dread")


class StayingInAChargedPlace(_ChargedRooms):
    """What the place lays on her on arrival lasts until she leaves, however long she stays.

    The spec gives the arrival condition no duration of its own: it is cleared on every move
    and on logout, so a tier's condition template may carry a three-round duration for other
    uses and the place still holds her for as long as she is in it.
    """

    def test_the_hindrance_outlasts_the_templates_own_duration_and_goes_when_she_leaves(
        self,
    ) -> None:
        heavy = ResonanceAlignmentBoonTier.objects.get(min_magnitude=60).condition_template
        self.assertEqual((heavy.default_duration_type, heavy.default_duration_value), ("rounds", 3))
        rnd = SceneRoundFactory(
            room=self.chapel.room_profile,
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            mode=SceneRoundMode.OPEN,
            start_reason=SceneRoundStartReason.OPT_IN,
        )
        self.enter(self.maren, self.chapel)
        SceneRoundParticipantFactory(scene_round=rnd, character_sheet=self.maren.sheet_data)

        for _ in range(4):
            self.web(self.maren, "pass_round")

        rnd.refresh_from_db()
        self.assertEqual(rnd.round_number, 4)
        self.assertEqual(self.carried(self.maren), {"Crushed by Dread"})

        self.enter(self.maren, self.yard)

        self.assertEqual(self.carried(self.maren), set())


class FightingInACorruptingPlace(_ChargedRooms):
    """Tobias takes part in a combat round in the chapel: a fight never runs the dwell tick."""

    def setUp(self) -> None:
        super().setUp()
        from actions.factories import ActionTemplateFactory as TemplateFactory
        from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
        from world.combat.constants import ActionCategory, OpponentTier, ParticipantStatus
        from world.combat.factories import (
            CombatEncounterFactory,
            CombatOpponentFactory,
            CombatParticipantFactory,
            SpectacleConfigFactory,
        )
        from world.magic.factories import (
            CharacterTechniqueFactory,
            EffectTypeFactory,
            TechniqueFactory,
        )
        from world.traits.factories import StatTraitFactory

        SpectacleConfigFactory()
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.chapel
        )
        self.strike = TechniqueFactory(
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            target_type=ActionTargetType.SINGLE,
            action_category=ActionCategory.PHYSICAL,
            action_template=TemplateFactory(check_type=check_type),
        )
        sheet = self.tobias.sheet_data
        CharacterTechniqueFactory(character=sheet, technique=self.strike)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=500, max_health=500, base_max_health=500
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        self.guard = CombatOpponentFactory(
            encounter=self.encounter, name="Chapel Guard", tier=OpponentTier.MOOK, morale=70
        )
        self.enter(self.tobias, self.chapel)

    def test_taking_part_in_a_combat_round_gains_no_dwelling_corruption(self) -> None:
        from world.combat.services import resolve_round
        from world.fatigue.constants import EffortLevel

        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=self.strike.pk, action_slot="focused"
        )
        declared = dispatch_player_action(
            self.tobias,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": self.guard.pk},
        )
        self.assertTrue(declared.deferred, declared)

        with every_check_at("Success"), self.sockets_open():
            resolve_round(self.encounter)

        self.assertEqual(self.corruption(self.tobias, self.dread), 0)
        self.assertFalse(
            CharacterResonance.objects.filter(
                character_sheet=self.tobias.sheet_data, resonance=self.dread
            ).exists()
        )
        self.assertNotTold(self.tobias, "Dread")


class _NoTiersYet(_ChargedRooms):
    """The same world with no hindrance tier authored: staff author them on the admin page."""

    def _tiers(self) -> None:
        """Nothing authored yet."""

    def setUp(self) -> None:
        super().setUp()
        self.add_url = reverse("admin:arxii_resonancealignmentboontier_add")

    def pairing(self, source, place):
        from world.magic.models import AffinityInteraction

        return AffinityInteraction.objects.get(source_affinity=source, environment_affinity=place)

    def post_tier(self, source, place, template, minimum: int = 1):
        """Staff save a tier on the add page, as a browser posts it."""
        return self.client.post(
            self.add_url,
            {
                "affinity_interaction": self.pairing(source, place).pk,
                "min_magnitude": minimum,
                "condition_template": template.pk,
            },
        )


class StaffAuthorAHindranceTier(_NoTiersYet):
    """The tier form refuses a hindrance that takes control from a player or says nothing."""

    def refused(self, template, refusal: str) -> None:
        response = self.post_tier(self.celestial, self.abyssal, template)

        self.assertContains(response, refusal)
        self.assertFalse(ResonanceAlignmentBoonTier.objects.exists())
        # Nothing was saved, so a visitor walking in is hindered by nothing.
        self.enter(self.maren, self.chapel)
        self.assertEqual(self.carried(self.maren), set())

    def test_the_form_lists_the_charge_steps_beside_min_magnitude(self) -> None:
        page = self.client.get(self.add_url)

        self.assertContains(page, "Compared with: the room's charge in the place's")
        self.assertContains(page, "Faint from 1 · Marked from 25 · Heavy from 60")
        self.assertContains(page, "Min magnitude")

    def test_a_condition_that_changes_how_she_behaves_is_refused(self) -> None:
        from world.conditions.factories import ConditionCategoryFactory

        self.refused(
            ConditionTemplateFactory(
                name="Dread Compulsion",
                player_description="You cannot help but run.",
                category=ConditionCategoryFactory(name="Compulsion", alters_behavior=True),
            ),
            "A hindrance cannot use a condition that takes control from a player",
        )

    def test_a_condition_with_a_loss_of_control_trigger_is_refused(self) -> None:
        from world.conditions.factories import ControlLossTriggerFactory

        template = ConditionTemplateFactory(
            name="Terror", player_description="Your knees give way."
        )
        ControlLossTriggerFactory(vulnerability=template)

        self.refused(template, "A hindrance cannot use a condition that takes control")

    def test_a_condition_with_no_line_for_the_visitor_is_refused(self) -> None:
        self.refused(
            ConditionTemplateFactory(name="Silent Chill", player_description=""),
            "A hindrance needs a player description",
        )

    def test_a_harmless_condition_is_saved_and_the_next_visitor_meets_it(self) -> None:
        response = self.post_tier(
            self.celestial,
            self.abyssal,
            ConditionTemplateFactory(name="Chilled by Dread", player_description=LIGHT_LINE),
        )

        self.assertEqual(response.status_code, 302)
        self.enter(self.maren, self.chapel)
        self.assertEqual(self.carried(self.maren), {"Chilled by Dread"})
        self.assertTold(self.maren, LIGHT_LINE)


class StaffSeeAPairingWithNoHindranceYet(_NoTiersYet):
    """The Required content page lists each opposed pairing where the place acts, until authored."""

    DETAIL = "No arrival hindrance is authored for"

    def page(self) -> str:
        response = self.client.get(reverse("admin_ops_required_content"))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_pairing_is_listed_until_staff_author_its_tier(self) -> None:
        listed = self.page()
        self.assertIn(self.DETAIL, listed)
        for pairing in ("Celestial in Abyssal", "Primal in Abyssal", "Abyssal in Celestial"):
            self.assertIn(pairing, listed)

        for source, place in (
            (self.celestial, self.abyssal),
            (self.primal, self.abyssal),
        ):
            template = ConditionTemplateFactory(
                name=f"{source.name} dread", player_description="The place bears on you."
            )
            self.assertEqual(self.post_tier(source, place, template).status_code, 302)
        after_two = self.page()
        self.assertNotIn("Celestial in Abyssal", after_two)
        self.assertNotIn("Primal in Abyssal", after_two)
        self.assertIn("Abyssal in Celestial", after_two)

        template = ConditionTemplateFactory(
            name="Abyssal hallowed", player_description="The light rejects you."
        )
        self.assertEqual(self.post_tier(self.abyssal, self.celestial, template).status_code, 302)
        self.assertNotIn(self.DETAIL, self.page())

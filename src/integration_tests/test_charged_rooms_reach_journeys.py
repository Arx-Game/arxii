"""Journeys for the other ways a place reaches a player (#3771).

The companion of ``test_charged_rooms_journeys``, whose world, casters and fight these build
on: arriving by waking and by dreaming, a thread pull on a social action and in a fight, a
refused declaration, a joust, a compelled fighter, the limits on Break Free and Rally, what
the web payloads carry, a condition its bearer does not know of, and what staff pages
refuse.

Expected lines and numbers come from the spec, its demo page and the review rulings, never
from what the code returns.
"""

from __future__ import annotations

from typing import ClassVar

from django.test import override_settings, tag
from django.urls import reverse

from actions.constants import ActionTargetType
from actions.models import ActionEnhancement
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import AdminJourneyCase, untouched_fields, untouched_post
from integration_tests.test_cast_resonance_journeys import _author_a_tier_one_pull, _strand_on
from integration_tests.test_charged_rooms_journeys import (
    BREAK_FREE_SPENT,
    CARD_ADDS,
    CARD_DANGEROUS,
    CARD_FORTIFIED,
    CARD_HARMS,
    FORCED,
    HARMED,
    HARMED_BY,
    PRIMAL_WARNING,
    RALLY_MISSED,
    RALLY_SPENT,
    UNCHANGED,
    UNCHANGED_GRACE,
    WORSENS,
    _AbyssalPlace,
    _GettingClearCase,
    _PlaceFightCase,
    _PlaceWorld,
    broke_free,
    resisted,
)
from integration_tests.test_losing_control_journeys import _CompelledMira
from world.checks.factories import create_consent_tagged_social_action_templates
from world.checks.test_helpers import force_check_outcome
from world.combat.constants import (
    EncounterType,
    OpponentStatus,
    ParticipantStatus,
    RiskLevel,
    SurgeTriggerKind,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    SocialManeuverConfigFactory,
    SurgeDegreeBandFactory,
    SurgeTuningFactory,
)
from world.combat.models import CombatParticipant, CombatPull, CombatRoundAction
from world.combat.services import (
    add_participant,
    begin_declaration_phase,
    remove_participant,
    resolve_round,
)
from world.combat.tests.test_mounted_combat import _equip_weapon, _mount_with_companion
from world.companions.mount_content import ensure_mount_conditions
from world.conditions.constants import (
    BreakFreeMode,
    ConditionInteractionOutcome,
    ConditionInteractionTrigger,
)
from world.conditions.factories import (
    ConditionConditionInteractionFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionTemplate
from world.conditions.services import apply_condition
from world.covenants.perks.constants import Situation
from world.dreams.models import DreamReflection
from world.dreams.services import start_dreamwalk
from world.items.constants import GearArchetype
from world.magic.constants import EffectKind, TargetKind
from world.magic.factories import (
    CharacterResonanceFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPullCostFactory,
    ThreadPullEffectFactory,
)
from world.magic.models import TechniqueAppliedCondition
from world.magic.tests._cache_isolation import ResonanceCacheIsolationMixin
from world.scenes.constants import RoundStatus
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.constants import SLEEPING_CONDITION_NAME
from world.vitals.factories import grant_dreamside_opening
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_foundational_capabilities, ensure_sleeping_condition

RESPOND_URL = "sceneactionrequest-respond"


# Arriving -----------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)
class ArrivingByWakingOrDreaming(_AbyssalPlace):
    """Waking, descending and ascending arrive in a place as walking in does."""

    def setUp(self) -> None:
        super().setUp()
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        self.sleeping = ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)

    def asleep(self, who) -> None:
        """Asleep and dreaming: a sleeper needs a condition that opens the dream side (#5381)."""
        apply_condition(target=who, condition=self.sleeping)
        grant_dreamside_opening(who)

    def reflect(self, *, waking, dream, deep) -> None:
        DreamReflection.objects.create(
            waking_room=waking.room_profile,
            dream_room=dream.room_profile,
            descent_target=deep.room_profile,
        )

    def dream_room(self, name: str):
        return RoomProfileFactory(objectdb=self.make_room(name)).objectdb

    def assertArrived(self, who, since: int) -> None:  # noqa: N802 - unittest style
        self.assertEqual(who.location, self.reliquary)
        self.assertHeard(who, since, PRIMAL_WARNING)
        self.assertEqual(self.stage_of(who, self.pulled), 1)
        self.assertEqual((self.health(who), self.corruption(who)), (50, 0))
        self.assertEqual(self.fatigue(who), 0)

    def test_waking_where_a_dream_carried_her_reads_the_warning(self) -> None:
        sefa = self.sefa()
        hollis = self.hollis(room=self.reliquary)
        self.asleep(sefa)
        start_dreamwalk(dreamer=sefa.sheet_data, host=hollis.sheet_data)
        since = self.listen(sefa)

        self.telnet(sefa, "wake")

        self.assertArrived(sefa, since)

    def test_descending_into_the_place_warns_her_and_ascending_clears_it(self) -> None:
        sefa = self.sefa()
        self.reflect(waking=self.yard, dream=self.dream_room("The Mist"), deep=self.reliquary)
        self.asleep(sefa)
        since = self.listen(sefa)

        down = self.web(sefa, "descend")

        self.assertTrue(down.detail.success, down.detail.message)
        self.assertArrived(sefa, since)

        up = self.web(sefa, "ascend")

        self.assertTrue(up.detail.success, up.detail.message)
        self.assertIsNone(self.stage_of(sefa, self.pulled))

    def test_ascending_into_the_place_warns_her(self) -> None:
        deep = self.dream_room("The Deep")
        self.reflect(waking=self.yard, dream=self.reliquary, deep=deep)
        sefa = self.sefa(room=deep)
        self.asleep(sefa)
        since = self.listen(sefa)

        up = self.web(sefa, "ascend")

        self.assertTrue(up.detail.success, up.detail.message)
        self.assertArrived(sefa, since)


# Thread pulls on a social action ---------------------------------------------------------


class PayingASocialPullInAPlace(_AbyssalPlace):
    """Orrin persuades Vesna in the Reliquary and pays a thread pull as he asks."""

    def setUp(self) -> None:
        super().setUp()
        self.seed_social_engagement()
        templates = create_consent_tagged_social_action_templates()
        persuade = next(t for t in templates if t.name == "Persuade")
        self.stat = persuade.check_type.traits.first().trait
        self.scene = self.run_a_scene()
        self.target = self.vesna(room=self.reliquary)
        self.orrin_here = self.orrin()
        self.enter(self.orrin_here)
        ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=0)

    def thread_paid_by(self, resonance):
        """A thread on the stat persuading rolls, paid by ``resonance``."""
        sheet = self.orrin_here.sheet_data
        ThreadPullEffectFactory(
            target_kind=TargetKind.TRAIT,
            resonance=resonance,
            tier=1,
            min_thread_level=0,
            effect_kind=EffectKind.FLAT_BONUS,
            flat_bonus_amount=3,
        )
        CharacterResonanceFactory(character_sheet=sheet, resonance=resonance, balance=10)
        return ThreadFactory(
            owner=sheet,
            resonance=resonance,
            target_kind=TargetKind.TRAIT,
            target_trait=self.stat,
            level=10,
            name="Candour",
        )

    def ask_paying(self, thread, resonance, technique=None) -> int:
        """Orrin asks to persuade Vesna with the pull declared; the request's id."""
        orrin = self.orrin_here
        body = {
            "scene": self.scene.pk,
            "initiator_persona": orrin.sheet_data.primary_persona.pk,
            "target_persona": self.target.sheet_data.primary_persona.pk,
            "action_key": "persuade",
            "pull": {"resonance_id": resonance.pk, "tier": 1, "thread_ids": [thread.pk]},
        }
        if technique is not None:
            ActionEnhancement.objects.create(
                base_action_key="persuade",
                variant_name="Radiant Persuasion",
                source_type="technique",
                technique=technique,
            )
            body["technique_id"] = technique.pk
        created = self.api(self.account_of(orrin)).post(
            reverse("sceneactionrequest-list"),
            body,
            format="json",
            headers={"X-Character-ID": str(orrin.pk)},
        )
        self.assertEqual(created.status_code, 201, created.data)
        return created.data["id"]

    def accepted(self, request_id: int) -> dict:
        """Vesna accepts; the result she is answered with."""
        with self.captureOnCommitCallbacks(execute=True):
            accepted = self.api(self.account_of(self.target)).post(
                reverse(RESPOND_URL, args=[request_id]),
                {"decision": "accept"},
                format="json",
                headers={"X-Character-ID": str(self.target.pk)},
            )
        self.assertEqual(accepted.status_code, 200, accepted.data)
        self.assertIsNone(accepted.json()["result"]["fizzle_note"])
        return accepted.json()["result"]

    def test_a_pull_with_no_cast_harms_at_once_and_weakens_nothing(self) -> None:
        orrin = self.orrin_here
        self.cast_resisting(orrin, self.rebuke, "Critical Failure")
        thread = self.thread_paid_by(self.lantern_light)
        asked = self.ask_paying(thread, self.lantern_light)
        self.force(orrin, "Failure")
        since, before = self.listen(orrin), self.fatigue(orrin)

        self.accepted(asked)

        self.assertPlaceLines(orrin, since, resisted("Failure", HARMED))
        self.assertEqual(self.health(orrin), 40)
        self.assertEqual(self.corruption(orrin), 0)
        self.assertEqual(self.fatigue(orrin) - before, 3)

    @tag("regression")
    def test_a_pull_that_worsens_her_warns_of_no_harm_with_no_harm_condition(self) -> None:
        """Regression for #3771. A pull that moved a character to the second stage said a
        failed resist would harm them with no harm condition on the pairing."""
        self.celestial_pairing.harm_condition = None
        self.celestial_pairing.save()
        orrin = self.orrin_here
        thread = self.thread_paid_by(self.lantern_light)
        asked = self.ask_paying(thread, self.lantern_light)
        self.force(orrin, "Critical Failure")
        since = self.listen(orrin)

        self.accepted(asked)

        self.assertEqual(self.stage_of(orrin, self.beset), 2)
        self.assertNotIn("a failed resist harms you", "\n".join(self.heard(orrin, since)))

    def test_a_pull_the_cast_follows_in_its_own_affinity_rolls_once_then_harms(self) -> None:
        orrin = self.orrin_here
        self.cast_resisting(orrin, self.rebuke, "Critical Failure")
        thread = self.thread_paid_by(self.lantern_light)
        asked = self.ask_paying(thread, self.lantern_light, technique=self.rebuke)
        self.force(orrin, "Failure")
        since, before = self.listen(orrin), self.fatigue(orrin)

        with self.rolls() as seen:
            self.accepted(asked)

        self.assertEqual(len(self.resists(seen)), 1)
        self.assertPlaceLines(orrin, since, resisted("Failure", HARMED))
        self.assertEqual(self.health(orrin), 40)
        self.assertEqual(self.fatigue(orrin) - before, 3)

    def test_a_primal_pull_on_a_celestial_cast_forces_the_abyss_into_that_cast(self) -> None:
        """The pull's roll is the cast's roll for its affinity: its failed second stage forces
        the place's Dread into the Celestial cast as a burn part (#5347)."""
        orrin = self.orrin_here
        self.cast_resisting(orrin, self.briar, "Critical Failure")
        thread = self.thread_paid_by(self.yearning)
        asked = self.ask_paying(thread, self.yearning, technique=self.rebuke)
        self.force(orrin, "Failure")
        since, corrupted = self.listen(orrin), self.corruption(orrin)

        self.accepted(asked)

        told = self.heard(orrin, since)
        self.assertIn(FORCED, told)
        self.assertGreater(self.corruption(orrin) - corrupted, 0)
        # The pull's roll forces the Abyss; the Celestial cast rolls its own first stage.
        expected = [*resisted("Failure"), *resisted("Failure", UNCHANGED_GRACE)]
        self.assertPlaceLines(orrin, since, expected)
        self.assertEqual(self.health(orrin), 50)


# Fights ----------------------------------------------------------------------------------

#: In a fight the level tables are seeded, so a flat harm meets the caster's toughness like any
#: hit (#5424). Harm of 10 reads back as level 1, and a level 20 caster is far past the 2 levels
#: of gap where mitigation tops out at 80 percent, so 10 less 80 percent is 2.
HARMED_IN_A_FIGHT = f"{HARMED_BY} 2 damage."


class _OrrinAtTheSecondStageInAFight(_PlaceFightCase):
    """Orrin, Celestial at the second stage, in the fight with a strand on Lantern Rebuke."""

    def setUp(self) -> None:
        super().setUp()
        self.orrin_here = self.orrin()
        self.enter(self.orrin_here)
        self.cast_resisting(self.orrin_here, self.rebuke, "Critical Failure")
        _author_a_tier_one_pull(self.lantern_light)
        self.strand = _strand_on(self.orrin_here.sheet_data, self.lantern_light, self.rebuke)
        CharacterResonanceFactory(
            character_sheet=self.orrin_here.sheet_data, resonance=self.lantern_light, balance=10
        )
        self.fight(self.orrin_here, self.helper)

    def pulls(self) -> int:
        return CombatPull.objects.filter(encounter=self.encounter).count()


class PayingACombatPullInAPlace(_OrrinAtTheSecondStageInAFight):
    def test_a_failed_second_stage_pull_harms_as_it_is_declared(self) -> None:
        orrin = self.orrin_here
        self.force(orrin, "Failure")
        since = self.listen(orrin)

        with self.captureOnCommitCallbacks(execute=True):
            result = self.web(orrin, "combat_pull", pull_tier=1, pull_thread_ids=[self.strand.pk])

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertPlaceLines(orrin, since, resisted("Failure", HARMED_IN_A_FIGHT))
        self.assertEqual(self.health(orrin), 50 - 2)
        self.encounter.refresh_from_db()
        self.assertEqual(self.encounter.status, RoundStatus.DECLARING)

    def declare_rebuke_with_the_pull(self):
        """The web's combat declaration: Lantern Rebuke at Gristle with the strand pulled."""
        orrin = self.orrin_here
        with self.captureOnCommitCallbacks(execute=True):
            return self.api(self.account_of(orrin)).post(
                f"/api/actions/characters/{orrin.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "combat",
                        "technique_id": self.rebuke.pk,
                        "action_slot": "focused",
                    },
                    "kwargs": {
                        "effort_level": "medium",
                        "focused_opponent_target_id": self.gristle.pk,
                        "pull_tier": 1,
                        "pull_thread_ids": [self.strand.pk],
                    },
                },
                format="json",
            )

    def set_gristle(self, status: str) -> None:
        self.gristle.status = status
        self.gristle.save(update_fields=["status"])

    def test_a_refused_declaration_rolls_nothing_and_says_nothing(self) -> None:
        orrin = self.orrin_here
        self.set_gristle(OpponentStatus.DEFEATED)
        self.force(orrin, "Critical Failure")
        since, before = self.listen(orrin), self.fatigue(orrin)

        with self.rolls() as seen:
            response = self.declare_rebuke_with_the_pull()

        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(self.resists(seen), [])
        self.assertPlaceLines(orrin, since, [])
        self.assertEqual(self.fatigue(orrin), before)
        self.assertEqual(self.health(orrin), 50)
        self.assertEqual(self.pulls(), 0)

        # The same declaration at a target still standing is accepted, and rolls.
        self.set_gristle(OpponentStatus.ACTIVE)
        self.force(orrin, "Critical Failure")
        with self.rolls() as seen:
            accepted = self.declare_rebuke_with_the_pull()

        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(len(self.resists(seen)), 1)
        # The Critical Failure's harm of 20 meets the same 80 percent: 20 less 80 percent is 4.
        self.assertEqual(self.health(orrin), 50 - 4)
        self.assertEqual(self.pulls(), 1)


class RallyingSomeoneInAFight(_PlaceFightCase):
    """Helping someone in a fight is the combat Rally, and puts the helper in the fight."""

    def ordinary_rally(self, ally, condition):
        with self.captureOnCommitCallbacks(execute=True):
            return self.web(
                self.helper,
                "rally",
                target_persona_id=ally.sheet_data.primary_persona.pk,
                condition_id=condition.pk,
            )

    def seat(self, who):
        return CombatParticipant.objects.filter(
            encounter=self.encounter, character_sheet=who.sheet_data
        )

    def declared_rally(self):
        return CombatRoundAction.objects.get(
            participant__character_sheet=self.helper.sheet_data,
            round_number=self.encounter.round_number,
        )

    def test_a_fighter_who_rallies_declares_the_combat_rally(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.fight(sefa, self.helper)
        self.force(self.helper, "Success")

        with self.rolls() as seen:
            result = self.ordinary_rally(sefa, self.pulled)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, "You rally your ally.")
        self.assertEqual(self.declared_rally().rally_target, self.seat(sefa).get())
        self.assertEqual(self.resists(seen), [])
        self.assertEqual(self.stage_of(sefa, self.pulled), 2)
        self.resolve()
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)

    def test_a_helper_outside_the_fight_joins_it_and_declares(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.fight(sefa)
        self.force(self.helper, "Success")

        told = self.telnet(self.helper, "rally Sefa")

        self.assertIn("You join the fight. You rally your ally.", told)
        self.assertEqual(self.declared_rally().rally_target, self.seat(sefa).get())
        self.resolve()
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)

    def test_a_refused_rally_joins_nobody(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.fight(sefa)
        self.encounter.status = RoundStatus.BETWEEN_ROUNDS
        self.encounter.save(update_fields=["status"])

        result = self.ordinary_rally(sefa, self.pulled)

        self.assertFalse(result.detail.success)
        self.assertEqual(
            result.detail.message,
            "Cannot rally: encounter status is 'Between Rounds', expected 'Declaring'.",
        )
        self.assertFalse(self.seat(self.helper).exists())

    def test_a_helper_a_gm_removed_reads_that_refusal(self) -> None:
        sefa = self.sefa()
        self.conflicted_at_the_second_stage(sefa)
        self.fight(sefa, self.helper)
        remove_participant(self.seat(self.helper).get(), by_gm=True)

        result = self.ordinary_rally(sefa, self.pulled)

        self.assertEqual(result.detail.message, "A GM removed you from this fight.")
        self.assertEqual(self.seat(self.helper).get().status, ParticipantStatus.REMOVED_BY_GM)
        self.assertFalse(
            CombatRoundAction.objects.filter(participant__in=self.seat(self.helper)).exclude(
                rally_target=None
            )
        )


class AJoustInAPlace(_AbyssalPlace):
    """Each side of a joust is a deliberate cast: the resist, the penalty and what a failed
    second stage brings."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = self.run_a_scene()
        self.orrin_here = self.orrin()
        self.hollis_here = self.hollis()
        for who in (self.orrin_here, self.hollis_here):
            self.enter(who)
        # One cast each first, so both carry the same fatigue into the pass.
        self.cast_resisting(self.orrin_here, self.rebuke, "Critical Failure")
        self.cast_resisting(self.hollis_here, self.briar, "Success")
        ensure_mount_conditions()
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            risk_level=RiskLevel.MODERATE,
            encounter_type=EncounterType.DUEL,
            room=self.reliquary,
            # The room's own scene, as a duel takes (``_scene_for_duel``), not a second one.
            scene=self.scene,
        )
        for who in (self.orrin_here, self.hollis_here):
            seat = add_participant(self.encounter, who.sheet_data)
            mirror = CombatOpponentFactory(encounter=self.encounter, health=500, max_health=500)
            mirror.mirrors_participant = seat
            mirror.save(update_fields=["mirrors_participant"])
            _mount_with_companion(who.sheet_data)
            _equip_weapon(who, archetype=GearArchetype.LANCE)
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()

    def test_both_duelists_resist_and_the_second_stage_one_is_harmed(self) -> None:
        orrin, hollis = self.orrin_here, self.hollis_here
        self.telnet(orrin, "combat joust with Lantern Rebuke")
        self.telnet(hollis, "combat joust with Briar Snare")
        self.force(orrin, "Failure")
        marks = {who.pk: self.listen(who) for who in (orrin, hollis)}

        with self.rolls() as seen, self.captureOnCommitCallbacks(execute=True):
            resolve_round(self.encounter)

        self.assertCountEqual([roll.roller for roll in self.resists(seen)], [orrin.pk, hollis.pk])
        penalties = {
            roll.roller: roll.extra_modifiers
            for roll in seen
            if roll.check_type == self.cast_check.pk
        }
        # Celestial at its second stage, Primal at its first.
        self.assertEqual(penalties, {orrin.pk: -15, hollis.pk: -5})
        self.assertPlaceLines(orrin, marks[orrin.pk], resisted("Failure", HARMED))
        self.assertPlaceLines(hollis, marks[hollis.pk], resisted("Failure", UNCHANGED))
        self.assertEqual((self.health(orrin), self.health(hollis)), (40, 50))


class _CompelledMiraInAPlace(ResonanceCacheIsolationMixin, _PlaceWorld, _CompelledMira):
    """Mira, Primal and compelled by Berserk, fighting in a charged Road."""

    def setUp(self) -> None:
        super().setUp()
        self.author_place_world()
        self.charge(self.road, self.dread, 60)
        self.claw.gift.resonances.add(self.yearning)
        self.penalise(self.claw.action_template.check_type)
        self.give_aura(self.mira, celestial=0, primal=100, abyssal=0)
        self.raise_to_level(self.mira, 20)
        self.walk_in(self.mira)

    def walk_in(self, who) -> None:
        elsewhere = self.make_room("The Verge")
        self.assertTrue(who.move_to(elsewhere, quiet=True))
        self.assertTrue(who.move_to(self.road, quiet=True))


class ACompelledStrikeIsNotTested(_CompelledMiraInAPlace):
    def test_the_strike_the_rage_declares_rolls_no_resist(self) -> None:
        self.force(self.mira, "Critical Failure")
        since = self.listen(self.mira)

        with self.rolls() as seen:
            self.resolve()

        self.assertTrue(self.declared().declared_by_compulsion)
        self.assertEqual(self.declared().focused_action, self.claw)
        self.assertEqual(self.resists(seen), [])
        self.assertPlaceLines(self.mira, since, [])
        self.assertEqual(self.fatigue(self.mira), 0)
        self.assertEqual(self.stage_of(self.mira, self.pulled), 1)

    def test_the_same_strike_she_declares_herself_is_tested(self) -> None:
        self.telnet(self.mira, "cast Claw at Bandit Captain")
        self.force(self.mira, "Success")
        since = self.listen(self.mira)

        with self.rolls() as seen:
            self.resolve()

        self.assertEqual(len(self.resists(seen)), 1)
        self.assertPlaceLines(self.mira, since, resisted("Success", UNCHANGED))


class ARallyUnderCompulsion(_CompelledMiraInAPlace):
    """Mira declares only a Rally for Wynn: the compulsion costs and penalises the Rally."""

    def setUp(self) -> None:
        super().setUp()
        self.wynn = self.make_player("Wynn", room=self.road)
        CharacterVitals.objects.create(
            character_sheet=self.wynn.sheet_data, health=100, max_health=100, base_max_health=100
        )
        self.give_aura(self.wynn, celestial=0, primal=100, abyssal=0)
        self.walk_in(self.wynn)
        CombatParticipantFactory(encounter=self.encounter, character_sheet=self.wynn.sheet_data)
        self.watch(self.wynn)
        tuning = SurgeTuningFactory(
            trigger_kind=SurgeTriggerKind.RALLIED, check_type=self.resist_check
        )
        SurgeDegreeBandFactory(
            tuning=tuning, outcome=ensure_canonical_check_outcome("Success"), intensity=1
        )
        SocialManeuverConfigFactory(
            rally_success_condition=ConditionTemplateFactory(name="Heartened")
        )
        told = self.telnet(self.mira, "combat rally Wynn")
        self.assertIsNotNone(self.declared().rally_target, told)

    def test_a_strained_resist_penalises_the_rally_roll(self) -> None:
        with self.resist_rolls() as spy, force_check_outcome(self.partial):
            self.resolve()

        self.assertRoomRow("Mira tries to rally against Berserk.")
        self.assertRoomRow("Berserk drags at Mira: -4 to this action, Control -2.")
        (rally_roll,) = self.rolled_on(spy, self.resist_check)
        self.assertEqual(rally_roll.kwargs["extra_modifiers"], -4)
        self.assertEqual(self.declared().compulsion_penalty, 4)

    def test_a_failed_resist_attacks_instead_and_rallies_nobody(self) -> None:
        with force_check_outcome(self.failure):
            self.resolve()

        self.assertRoomRow("Berserk wins out: Mira attacks Bandit Captain.")
        action = CombatRoundAction.objects.get(participant=self.seat, round_number=1)
        self.assertIsNone(action.rally_target)
        self.assertTrue(action.declared_by_compulsion)
        self.assertEqual(self.stage_of(self.wynn, self.pulled), 1)
        self.assertNotTold(self.wynn, "rallies you")
        self.assertNotTold(self.mira, RALLY_MISSED)
        self.assertEqual(self.fatigue(self.mira), 0)


# Limits on getting clear -------------------------------------------------------------------


class _RallyingHere(_GettingClearCase):
    def rally(self, helper, ally, result: str):
        self.force(helper, result)
        with self.captureOnCommitCallbacks(execute=True):
            return self.web(
                helper,
                "rally",
                target_persona_id=ally.sheet_data.primary_persona.pk,
                condition_id=self.pulled.pk,
            ).detail


class OneRallyASceneRound(_RallyingHere):
    """A scene round gives each helper one Rally, whomever she aims it at (assumption 20)."""

    def setUp(self) -> None:
        super().setUp()
        self.hollis_here = self.vesna("Hollis", room=self.reliquary)
        self.wren = self.vesna("Wren", room=self.reliquary)
        self.sefa_here, self.brin = self.sefa(), self.sefa("Brin")
        for who in (self.sefa_here, self.brin):
            self.enter(who)
        started = self.web(self.hollis_here, "start_round")
        self.assertEqual(started.detail.message, "A round begins.")
        for who in (self.wren, self.sefa_here, self.brin):
            self.assertTrue(self.web(who, "join_round").detail.success)

    def assertOneRallyEachThisRound(self) -> None:  # noqa: N802 - unittest style
        hollis = self.hollis_here
        self.assertEqual(self.rally(hollis, self.sefa_here, "Failure").message, RALLY_MISSED)

        again = self.rally(hollis, self.brin, "Success")

        self.assertFalse(again.success, again.message)
        self.assertEqual(
            again.message, "That cannot be done now. Rally has already been tried this turn."
        )
        self.assertEqual(self.stage_of(self.brin, self.pulled), 1)
        # The other helper still has hers.
        self.assertEqual(self.rally(self.wren, self.sefa_here, "Failure").message, RALLY_MISSED)

    def test_the_first_round_gives_each_helper_one_rally(self) -> None:
        self.assertOneRallyEachThisRound()

    def test_a_later_round_gives_each_helper_one_rally_again(self) -> None:
        self.assertTrue(self.web(self.hollis_here, "force_resolve_round").detail.success)
        self.assertOneRallyEachThisRound()

        self.assertTrue(self.web(self.hollis_here, "force_resolve_round").detail.success)
        landed = self.rally(self.hollis_here, self.brin, "Success")

        self.assertTrue(landed.success, landed.message)
        self.assertEqual(
            landed.message,
            "Your Rally succeeds. Brin is Fortified against Pulled Instincts "
            "for the rest of the scene.",
        )


class WaitsLastThroughLeaving(_RallyingHere):
    """Going out and coming back in the same scene resets neither wait (rules 10 and 21)."""

    def setUp(self) -> None:
        super().setUp()
        self.helper = self.vesna("Hollis", room=self.reliquary)
        self.sefa_here = self.sefa()
        self.enter(self.sefa_here)

    def out_and_back(self) -> None:
        self.telnet(self.sefa_here, "yard")
        self.assertEqual(self.carried(self.sefa_here), set())
        self.telnet(self.sefa_here, "reliquary")
        self.assertEqual(self.stage_of(self.sefa_here, self.pulled), 1)

    def test_break_free_is_still_spent(self) -> None:
        sefa = self.sefa_here
        self.assertEqual(
            self.break_free_resisting(sefa, "Failure"), broke_free("Failure", UNCHANGED)
        )

        self.out_and_back()

        self.assertRegex(self.break_free(sefa), BREAK_FREE_SPENT)
        with self.minutes_later(2):
            self.assertEqual(
                self.break_free_resisting(sefa, "Critical Failure"),
                broke_free("Critical Failure", WORSENS),
            )

    def test_rally_is_still_spent(self) -> None:
        sefa = self.sefa_here
        self.assertEqual(self.rally(self.helper, sefa, "Failure").message, RALLY_MISSED)

        self.out_and_back()

        self.assertRegex(self.rally(self.helper, sefa, "Success").message, RALLY_SPENT)
        self.assertEqual(self.stage_of(sefa, self.pulled), 1)
        with self.minutes_later(2):
            self.assertTrue(self.rally(self.helper, sefa, "Success").success)


# What the web is sent -----------------------------------------------------------------------


class WhatThePayloadsCarry(_PlaceFightCase):
    """Orrin, Primal at the first stage and Celestial at the second: the stage each warning
    carries, and what a Rally on him would ease."""

    def setUp(self) -> None:
        super().setUp()
        self.orrin_here = self.orrin()
        self.enter(self.orrin_here)
        self.cast_resisting(self.orrin_here, self.rebuke, "Critical Failure")

    def castable(self, technique) -> dict:
        orrin = self.orrin_here
        response = self.api(self.account_of(orrin)).get(
            "/api/action-requests/castable-techniques/",
            {"initiator_persona": orrin.sheet_data.primary_persona.pk},
        )
        self.assertEqual(response.status_code, 200, response.content)
        return next(row for row in response.json() if row["id"] == technique.pk)

    def warnings(self, technique) -> list[tuple[str, str]]:
        lines = self.castable(technique)["cast_preview"]["surroundings"]
        return [(line["text"], line["stage"]) for line in lines if line["kind"] == "hint"]

    def options(self, technique) -> list[tuple[list[str], str | None]]:
        return [
            (row["place_hints"], row["place_hint_stage"])
            for row in self.castable(technique)["resonance_options"]
        ]

    def test_the_cast_card_and_its_picker_carry_each_warnings_stage(self) -> None:
        second = "Celestial casting has grown even more dangerous here."

        self.assertEqual(self.warnings(self.rebuke), [(second, "second"), (CARD_HARMS, "second")])
        self.assertEqual(self.warnings(self.briar), [(CARD_DANGEROUS, "first")])
        self.assertEqual(self.warnings(self.grip), [])
        self.assertEqual(self.options(self.rebuke), [([second, CARD_HARMS], "second")])
        self.assertEqual(self.options(self.briar), [([CARD_DANGEROUS], "first")])
        self.assertEqual(self.options(self.grip), [([], None)])

        self.break_free_resisting(self.orrin_here, "Success")
        with self.minutes_later(2):
            self.force(self.orrin_here, "Critical Success")
            self.cast(self.orrin_here, self.briar)

        self.assertEqual(self.warnings(self.briar), [(CARD_FORTIFIED, "fortified")])
        self.assertEqual(self.options(self.briar), [([CARD_FORTIFIED], "fortified")])
        self.assertNotIn((CARD_ADDS, "second"), self.warnings(self.briar))

    def test_the_pull_picker_warns_by_the_resonance_that_pays(self) -> None:
        sheet = self.orrin_here.sheet_data
        _author_a_tier_one_pull(self.lantern_light)
        strand = _strand_on(sheet, self.lantern_light, self.rebuke)
        for resonance in (self.lantern_light, self.yearning, self.dread):
            CharacterResonanceFactory(character_sheet=sheet, resonance=resonance, balance=10)

        response = self.api(self.account_of(self.orrin_here)).post(
            f"{reverse('magic:thread-pull-preview')}?character_sheet={sheet.pk}",
            {"tier": 1, "thread_ids": [strand.pk]},
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        (pulled,) = response.json()["per_thread"]
        self.assertEqual(
            {
                row["resonance_name"]: (row["place_hint"], row["place_hint_stage"])
                for row in pulled["options"]
            },
            {
                "Lantern": (
                    f"Celestial casting has grown even more dangerous here. {CARD_HARMS}",
                    "second",
                ),
                "Yearning": (CARD_DANGEROUS, "first"),
                "Dread": ("", None),
            },
        )

    def test_the_fight_names_what_a_rally_would_ease(self) -> None:
        self.fight(self.orrin_here, self.helper)

        response = self.api(self.account_of(self.helper)).get(f"/api/combat/{self.encounter.pk}/")

        self.assertEqual(response.status_code, 200, response.content)
        eases = {
            row["character_name"]: row["rally_eases"] for row in response.json()["participants"]
        }
        # The worse of his two place conditions; nothing grips the Abyssal helper.
        self.assertEqual(sorted(eases.values(), key=str), ["Beset Grace", None])


class AConditionSheDoesNotKnowOf(_AbyssalPlace):
    def test_neither_look_nor_the_condition_list_shows_it_to_her(self) -> None:
        sefa = self.sefa()
        watcher = self.vesna(room=self.reliquary)
        self.enter(sefa)
        whisper = "a whisper moving under the skin"
        chill = "a chill that will not lift"
        for name, seen_as, aware in (
            ("Whisper in the Marrow", whisper, False),
            ("Chilled", chill, True),
        ):
            template = ConditionTemplateFactory(
                name=name, is_visible_to_others=True, observer_description=seen_as
            )
            ConditionInstanceFactory(target=sefa, condition=template, is_aware=aware)
        sefa.conditions.invalidate()

        hers = self.telnet(sefa, "look Sefa")
        theirs = self.telnet(watcher, "look Sefa")

        # Others see it on her, and her own look still shows what she does know of.
        self.assertIn(whisper, theirs)
        self.assertIn(chill, hers)
        self.assertNotIn(whisper, hers)
        self.assertCountEqual(
            [row["name"] for row in self.conditions_listed(sefa)],
            ["Pulled Instincts", "Chilled"],
        )


# Staff pages ------------------------------------------------------------------------------


class StaffPagesRefuse(_PlaceWorld, AdminJourneyCase):
    PLACE_FIELDS: ClassVar[tuple[str, str]] = ("place_condition_id", "fortified_condition_id")

    def setUp(self) -> None:
        super().setUp()
        self.author_place_world()
        self.url = reverse("admin:arxii_affinityinteraction_change", args=[self.primal_pairing.pk])

    def save_pairing(self, place, fortified):
        data = self.change_post(self.url)
        data["place_condition"] = str(place.pk)
        data["fortified_condition"] = str(fortified.pk)
        return self.client.post(self.url, data)

    def errors(self, response) -> dict:
        self.assertEqual(response.status_code, 200)
        return response.context["adminform"].form.errors

    def assertPairingUnchanged(self) -> None:  # noqa: N802 - unittest style
        row = type(self.primal_pairing).objects.filter(pk=self.primal_pairing.pk)
        self.assertEqual(
            row.values_list(*self.PLACE_FIELDS)[0],
            (self.pulled.pk, self.fortified_instincts.pk),
        )

    def test_a_condition_that_would_move_without_a_cast_is_refused(self) -> None:
        changes = (
            ("Stirred Blood", {"break_free_mode": BreakFreeMode.PERIODIC}),
            ("Cooling Blood", {"passive_decay_per_day": 1}),
        )
        for name, change in changes:
            with self.subTest(change=change):
                place, fortified = self.place_condition(
                    name, f"{name} worse", PRIMAL_WARNING, f"Fortified {name}"
                )
                for field, value in change.items():
                    setattr(place, field, value)
                place.save(update_fields=list(change))

                errors = self.errors(self.save_pairing(place, fortified))

                self.assertEqual(list(errors), ["place_condition"])
                self.assertIn(f"{name} cannot be a place condition:", errors["place_condition"][0])
                self.assertPairingUnchanged()

    def test_one_fortified_condition_cannot_serve_two_pairings(self) -> None:
        # Fortified Grace is given the rows it would need against Pulled Instincts too, so
        # only its other pairing stands in the way.
        for trigger, outcome in (
            (ConditionInteractionTrigger.ON_SELF_APPLIED, ConditionInteractionOutcome.REMOVE_OTHER),
            (
                ConditionInteractionTrigger.ON_OTHER_APPLIED,
                ConditionInteractionOutcome.PREVENT_OTHER,
            ),
        ):
            ConditionConditionInteractionFactory(
                condition=self.fortified_grace,
                other_condition=self.pulled,
                trigger=trigger,
                outcome=outcome,
            )

        errors = self.errors(self.save_pairing(self.pulled, self.fortified_grace))

        self.assertEqual(list(errors), ["fortified_condition"])
        (error,) = errors["fortified_condition"]
        self.assertIn("Fortified Grace", error)
        self.assertIn("Celestial", error)
        self.assertPairingUnchanged()

    def test_a_technique_cannot_grant_a_fortified_condition(self) -> None:
        technique = TechniqueFactory(
            name="Steady Heart", damage_profile=False, target_type=ActionTargetType.SINGLE
        )
        url = reverse("admin:arxii_technique_change", args=[technique.pk])

        def save_granting(condition):
            page = self.client.get(url)
            data = untouched_post(page)
            for inline in page.context["inline_admin_formsets"]:
                formset = inline.formset
                if formset.model is not TechniqueAppliedCondition:
                    continue
                index = len(formset.forms)
                data[f"{formset.prefix}-TOTAL_FORMS"] = str(index + 1)
                for name, value in untouched_fields(formset.empty_form).items():
                    data[name.replace("__prefix__", str(index))] = value
                data[f"{formset.prefix}-{index}-condition"] = str(condition.pk)
            return self.client.post(url, data)

        refused = save_granting(self.fortified_instincts)

        self.assertContains(refused, "A technique cannot grant a Fortified condition.")
        self.assertFalse(TechniqueAppliedCondition.objects.filter(technique=technique).exists())

        saved = save_granting(ConditionTemplateFactory(name="Steadied"))

        self.assertEqual(saved.status_code, 302, saved.content[:600])

    def test_the_vow_pickers_leave_out_the_place_situation(self) -> None:
        def offered(form, field: str) -> set[str]:
            return {value for value, _label in form.fields[field].choices}

        pickers = []
        for name in ("vowaddedeffect", "vowsituationalperk"):
            page = self.client.get(reverse(f"admin:arxii_{name}_add"))
            self.assertEqual(page.status_code, 200)
            forms = [page.context["adminform"].form]
            forms += [row.formset.empty_form for row in page.context["inline_admin_formsets"]]
            pickers += [
                offered(form, field)
                for form in forms
                for field in ("situation", "extra_situation")
                if field in form.fields
            ]
        self.assertGreaterEqual(len(pickers), 3)
        for choices in pickers:
            self.assertIn(Situation.TARGET_IS_BOSS, choices)
            self.assertNotIn(Situation.PLACE_CHARGED, choices)

        # A kindling row keeps it.
        page = self.client.get(reverse("admin:arxii_affinity_change", args=[self.abyssal.pk]))
        (kindling,) = [
            row.formset.empty_form
            for row in page.context["inline_admin_formsets"]
            if "situation" in row.formset.empty_form.fields
        ]
        self.assertIn(Situation.PLACE_CHARGED, offered(kindling, "situation"))

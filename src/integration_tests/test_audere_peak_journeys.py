"""Journeys for when a fight may offer Audere, and for the damage deadly Soulfray deals.

Ysmay is always at her own limit here: at Ripping, casting at 20 intensity where the offer asks
for 15. Whether the offer opens is then the fight's doing. The fight must reach 20: an ally's
fall and a GM's dramatic beat are worth 6 each, and the fight that decides the story starts
from 14.
"""

from __future__ import annotations

from django.test import override_settings, tag
from django.utils import timezone

from integration_tests.test_any_damage_can_kill_journeys import every_roll_fails
from integration_tests.test_audere_control_journeys import (
    RIPPING_SEVERITY,
    _HighControlOpensAudere,
)
from integration_tests.test_player_harm_never_kills_players_journeys import connect, seed_dying
from world.battles.factories import BattleFactory
from world.combat.constants import EncounterOutcome, StakesLevel, SurgeTriggerKind
from world.combat.duels import create_pvp_duel
from world.combat.escalation import (
    apply_dramatic_surge,
    fight_intensity,
    install_escalation_room_triggers,
)
from world.combat.factories import (
    BossOpponentFactory,
    BossPhaseFactory,
    CombatEncounterFactory,
    EscalationCurveFactory,
    wire_escalation_content,
)
from world.combat.models import StakesEscalationModifier, ThreatPoolEntry
from world.combat.services import (
    add_participant,
    apply_damage_to_participant,
    begin_declaration_phase,
    check_and_advance_boss_phase,
    complete_encounter,
    resolve_round,
    update_encounter_settings,
)
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionDamageOverTimeFactory, DamageTypeFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.magic.constants import AUDERE_MAJORA_SEED_TEMPLATE_NAME, AUDERE_SEED_TEMPLATE_NAME
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.factories import PropertyFactory
from world.missions.factories import MissionDeedRecordFactory
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneParticipationFactory
from world.societies.constants import RenownRisk, StakeSeverity
from world.stories.constants import (
    AssistantClaimStatus,
    BeatKind,
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
)
from world.stories.factories import (
    AssistantGMClaimFactory,
    BeatFactory,
    EpisodeFactory,
    StakeFactory,
    StakeResolutionFactory,
)
from world.stories.models import Beat, StakeContractActivation, StakeResolution
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals
from world.vitals.peril_designations import bleed_out_condition_id
from world.vitals.services import is_dead, tick_round_for_targets

PEAK = 20
MOMENT = 6


@override_settings(SEED_SAMPLE_CONTENT=True)
class _AFightThatMayPeak(_HighControlOpensAudere):
    """Ysmay at her own limit, with Hobb and Wren beside her, in a fight that notices drama."""

    def setUp(self) -> None:
        super().setUp()
        self.gate.threshold.minimum_fight_intensity = PEAK
        self.gate.threshold.save(update_fields=["minimum_fight_intensity"])
        self.encounter.escalation_curve = EscalationCurveFactory(
            start_round=50, spike_intensity_amount=MOMENT, peril_spike_intensity_amount=0
        )
        self.encounter.save(update_fields=["escalation_curve"])
        wire_escalation_content()
        install_escalation_room_triggers(self.encounter)
        self.room.trigger_handler.refresh()  # the cache waits for a commit no test makes
        self.hobb, self.hobb_fighting = self.joins("Hobb")
        self.wren, self.wren_fighting = self.joins("Wren")
        self.frayed_at(self.ripping, RIPPING_SEVERITY)

    def joins(self, name: str):
        player = self.make_player(name, room=self.room)
        CharacterVitals.objects.create(
            character_sheet=player.sheet_data, health=100, max_health=100
        )
        return player, add_participant(self.encounter, player.sheet_data)

    def falls(self, participant) -> None:
        """A blow that takes them from full health to 15 of 100."""
        apply_damage_to_participant(participant, 85)

    def intensity_of(self, character) -> int:
        return CharacterEngagement.objects.get(character=character.sheet_data).intensity_modifier

    def finale(self) -> Beat:
        """The fight becomes the last beat of the story's ending, stakes written both ways."""
        beat = BeatFactory(
            episode=EpisodeFactory(is_ending=True),
            risk=RenownRisk.HIGH,
            target_level=1,
            predicate_type=BeatPredicateType.OUTCOME_TIER,
        )
        stake = StakeFactory(beat=beat, severity=StakeSeverity.DIRE)
        StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WIN)
        StakeResolutionFactory(
            stake=stake,
            column=StakeResolutionColumn.LOSS,
            narrative_summary="The Ash Yard falls and Ysmay's house with it.",
        )
        self.encounter.story_beat = beat
        self.encounter.save(update_fields=["story_beat"])
        return beat

    def fight(self) -> int:
        return fight_intensity(self.encounter, self.gate.threshold)

    def assert_offered(self) -> None:
        self.cast_in_the_round(self.spark)
        self.assertIn("[surge]", self.prompts())

    def assert_not_offered(self) -> None:
        self.cast_in_the_round(self.spark)
        self.assertNotIn("[surge]", self.prompts())
        self.assertIsNone(self.offer())


class AnOrdinaryFight(_AFightThatMayPeak):
    """A fight in the middle of a story with much to lose."""

    def setUp(self) -> None:
        super().setUp()
        BeatFactory(episode=self.finale().episode)

    @tag("regression")
    def test_disasters_mean_nothing_where_nothing_serious_can_be_lost(self) -> None:
        """Regression for #6145. Two falls reached the peak in a brawl that no story hangs on."""
        self.gate.threshold.minimum_fight_intensity = 2 * MOMENT
        self.gate.threshold.save(update_fields=["minimum_fight_intensity"])
        beat = self.encounter.story_beat
        stake = beat.stakes.get()
        loss = stake.resolutions.get(column=StakeResolutionColumn.LOSS)
        self.falls(self.hobb_fighting)
        self.falls(self.wren_fighting)
        self.assertEqual(self.fight(), 2 * MOMENT)

        for row, field, harmless in (
            (stake, "severity", StakeSeverity.SETBACK),
            (beat, "risk", RenownRisk.NONE),
            (loss, "narrative_summary", " "),
            (self.encounter, "story_beat", None),
        ):
            with self.subTest(field):
                serious = getattr(row, field)
                setattr(row, field, harmless)
                row.save(update_fields=[field])
                self.assertEqual(self.fight(), 0)
                if row is not self.encounter:
                    setattr(row, field, serious)
                    row.save(update_fields=[field])
        self.assert_not_offered()

    @tag("regression")
    def test_a_battle_or_a_mission_can_hold_the_story_of_its_fights(self) -> None:
        """Regression for #6145. Only the battle or the mission's run names the beat there."""
        beat = self.encounter.story_beat
        self.falls(self.hobb_fighting)
        self.encounter.story_beat = None
        self.assertEqual(self.fight(), 0)

        self.encounter.scenario_deed = MissionDeedRecordFactory(instance__source_beat=beat)
        self.assertEqual(self.fight(), MOMENT)

        self.encounter.scenario_deed = None
        battle = BattleFactory(story_beat=beat)
        self.encounter.scene = battle.scene
        self.assertEqual(self.fight(), MOMENT)

        battle.story_beat = None
        battle.campaign_story = beat.episode.chapter.story
        battle.save(update_fields=["story_beat", "campaign_story"])
        self.assertEqual(self.fight(), MOMENT)

    def test_her_own_limit_is_not_enough(self) -> None:
        self.assert_not_offered()

    def test_what_a_player_does_to_themselves_never_counts(self) -> None:
        apply_dramatic_surge(
            encounter=self.encounter,
            participant=self.encounter.participants.get(character_sheet=self.sheet),
            amount=100,
            trigger_kind=SurgeTriggerKind.DUG_DEEP,
            repeat_round=1,
            outcome=CheckOutcome.objects.first(),
            potency=1,
        )
        self.assert_not_offered()

    def test_a_fall_lifts_everyone_still_standing_and_one_fall_is_not_enough(self) -> None:
        self.falls(self.hobb_fighting)

        self.assertEqual(self.intensity_of(self.ysmay), MOMENT)
        self.assertEqual(self.intensity_of(self.wren), MOMENT)
        self.assertEqual(self.intensity_of(self.hobb), 0)
        self.assert_not_offered()

    @tag("regression")
    def test_somebody_who_falls_in_another_fight_lifts_nobody_here(self) -> None:
        """Regression for #6136. Another fight goes on in the same room, and Tam falls in it."""
        tam = self.make_player("Tam", room=self.room)
        CharacterVitals.objects.create(character_sheet=tam.sheet_data, health=100, max_health=100)
        theirs = CombatEncounterFactory(room=self.room, status=RoundStatus.DECLARING)
        self.falls(add_participant(theirs, tam.sheet_data))

        self.assertEqual(self.intensity_of(self.ysmay), 0)
        self.assertEqual(self.fight(), 0)

    def test_only_higher_stakes_give_a_fight_its_curve(self) -> None:
        StakesEscalationModifier.objects.create(
            stakes_level=StakesLevel.REGIONAL, default_curve=self.encounter.escalation_curve
        )
        self.encounter.stakes_level = StakesLevel.WORLD
        self.encounter.escalation_curve = None
        self.encounter.save(update_fields=["stakes_level", "escalation_curve"])
        update_encounter_settings(self.encounter, stakes_level=StakesLevel.REGIONAL)
        self.assertIsNone(self.encounter.escalation_curve)

        update_encounter_settings(self.encounter, stakes_level=StakesLevel.LOCAL)
        update_encounter_settings(self.encounter, stakes_level=StakesLevel.REGIONAL)
        self.assertIsNotNone(self.encounter.escalation_curve)

    def test_a_run_of_disasters_gets_there(self) -> None:
        self.gate.threshold.minimum_fight_intensity = 2 * MOMENT
        self.gate.threshold.save(update_fields=["minimum_fight_intensity"])
        self.falls(self.hobb_fighting)
        self.falls(self.wren_fighting)
        self.assert_offered()

    @tag("regression")
    def test_beating_a_boss_down_is_no_disaster(self) -> None:
        """Regression for #6145. The party is winning: two phases gone, and nobody hurt."""
        curve = self.encounter.escalation_curve
        curve.boss_phase_spike_intensity_amount = PEAK
        curve.boss_enrage_spike_intensity_amount = PEAK
        curve.save(
            update_fields=[
                "boss_phase_spike_intensity_amount",
                "boss_enrage_spike_intensity_amount",
            ]
        )
        boss = BossOpponentFactory(
            encounter=self.encounter, health=40, max_health=100, current_phase=1
        )
        BossPhaseFactory(opponent=boss, phase_number=2, health_trigger_percentage=0.5)
        BossPhaseFactory(
            opponent=boss, phase_number=3, health_trigger_percentage=0.4, damage_multiplier=2
        )
        check_and_advance_boss_phase(boss)
        check_and_advance_boss_phase(boss)

        self.assertEqual(self.intensity_of(self.ysmay), 2 * PEAK)
        self.assertEqual(self.fight(), 0)
        self.assert_not_offered()

        self.finale()
        self.assertGreaterEqual(self.fight(), 2 * PEAK)


class TheFightThatDecidesTheStory(_AFightThatMayPeak):
    def test_one_disaster_opens_the_offer(self) -> None:
        self.finale()
        self.falls(self.hobb_fighting)
        self.assert_offered()

    def test_it_still_has_to_go_badly(self) -> None:
        self.finale()
        self.assert_not_offered()

    def test_a_loss_nobody_wrote_makes_it_an_ordinary_fight(self) -> None:
        beat = self.finale()
        loss = StakeResolution.objects.get(stake__beat=beat, column=StakeResolutionColumn.LOSS)
        loss.narrative_summary = "  "
        loss.save(update_fields=["narrative_summary"])
        self.falls(self.hobb_fighting)
        self.assert_not_offered()

    def test_it_decides_nothing_while_the_episode_has_more_to_play(self) -> None:
        beat = self.finale()
        BeatFactory(episode=beat.episode)
        self.falls(self.hobb_fighting)
        self.assert_not_offered()

    @tag("regression")
    def test_its_gm_reads_what_keeps_it_ordinary_before_it_starts(self) -> None:
        """Regression for #6145. Another open beat made the last fight ordinary in silence."""
        beat = self.finale()
        beat.kind = BeatKind.ENCOUNTER
        beat.risk = RenownRisk.NONE
        beat.save(update_fields=["kind", "risk"])
        crypt = BeatFactory(episode=beat.episode, internal_description="Search the crypt")
        silent = StakeFactory(beat=beat, player_summary="The well runs dry")
        missing = [
            f'Beat #{crypt.pk} ("Search the crypt") is still open in this episode.',
            "The beat has no risk set.",
            'The stake "The well runs dry" has no loss written.',
            "This story has no beat with a risk and a written loss worse than a Setback.",
        ]
        self.encounter.round_number = 0
        self.encounter.save(update_fields=["round_number"])
        leader = self.account_of(self.make_player("Ravenna", room=self.room))
        table = GMTableFactory(gm=GMProfileFactory(account=leader))
        beat.episode.chapter.story.primary_table = table
        beat.episode.chapter.story.save(update_fields=["primary_table"])
        helper = self.account_of(self.make_player("Osric", room=self.room))
        for account in (leader, helper):
            SceneParticipationFactory(scene=self.encounter.scene, account=account, is_gm=True)

        def seen_by(account) -> dict | None:
            return self.api(account).get(f"/api/combat/{self.encounter.pk}/").json()["gm_climax"]

        readiness = f"/api/beats/{beat.pk}/readiness/"
        self.assertEqual(seen_by(leader), {"scope": None, "missing": missing})
        self.assertEqual(self.api(leader).get(readiness).json()["climax"], seen_by(leader))
        self.assertIsNone(seen_by(helper), "a scene GM who does not run the story")
        AssistantGMClaimFactory(
            beat=beat,
            assistant_gm=GMProfileFactory(account=helper),
            status=AssistantClaimStatus.APPROVED,
        )
        self.assertEqual(
            seen_by(helper),
            {"scope": None, "missing": ["The story's Lead GM can see what is missing."]},
        )
        self.assertIsNone(seen_by(self.account_of(self.ysmay)), "a player")

        crypt.outcome = BeatOutcome.EXPIRED
        crypt.save(update_fields=["outcome"])
        silent.delete()
        beat.risk = RenownRisk.HIGH
        beat.save(update_fields=["risk"])
        self.assertEqual(seen_by(leader), {"scope": "story", "missing": []})

    def test_a_story_that_has_already_cost_much_starts_higher(self) -> None:
        beat = self.finale()
        lost = BeatFactory(episode=beat.episode, outcome=BeatOutcome.FAILURE)
        StakeFactory(beat=lost, severity=PEAK - 14)
        StakeContractActivation.objects.create(
            beat=lost,
            party_average_level=1,
            is_ready=True,
            declared_risk=RenownRisk.HIGH,
            effective_risk=RenownRisk.HIGH,
            resolved_at=timezone.now(),
        )
        self.assert_offered()

    def test_a_chapter_ending_is_worth_more_than_an_episodes(self) -> None:
        self.gate.threshold.minimum_fight_intensity = 10 + MOMENT
        self.gate.threshold.save(update_fields=["minimum_fight_intensity"])
        episode = self.finale().episode
        episode.is_ending = False
        episode.save(update_fields=["is_ending"])
        later = EpisodeFactory(chapter=episode.chapter, order=episode.order + 1)
        self.falls(self.hobb_fighting)
        self.assertEqual(self.fight(), 5 + MOMENT)

        later.delete()
        self.assertEqual(self.fight(), 10 + MOMENT)
        self.assert_offered()


class AGameMasterAtTheTable(_AFightThatMayPeak):
    def setUp(self) -> None:
        super().setUp()
        self.ravenna = self.make_player("Ravenna", room=self.room)
        account = self.account_of(self.ravenna)
        account.is_staff = True
        account.save()

    def test_neither_audere_can_be_handed_out(self) -> None:
        for name in (AUDERE_SEED_TEMPLATE_NAME, AUDERE_MAJORA_SEED_TEMPLATE_NAME):
            with self.subTest(name):
                refused = self.web(
                    self.ravenna,
                    "gm_apply_condition",
                    target=self.ysmay.pk,
                    condition_ref=name,
                    note="Because I say so.",
                )
                self.assertFalse(refused.detail.success)
                self.assertIn("comes from the fight", refused.detail.message)
                self.assertFalse(
                    ConditionInstance.objects.filter(
                        target=self.ysmay, condition__name=name
                    ).exists()
                )

    def test_a_dramatic_beat_lifts_everyone_and_brings_the_finale_to_its_peak(self) -> None:
        self.finale()
        beat = self.web(
            self.ravenna,
            "gm_trigger_dramatic_beat",
            target=self.hobb.pk,
            reason="His brother steps out of the ash.",
        )
        self.assertTrue(beat.detail.success, beat.detail.message)
        for character in (self.ysmay, self.hobb, self.wren):
            self.assertEqual(self.intensity_of(character), MOMENT)
        self.assert_offered()


class DeadlySoulfray(_AFightThatMayPeak):
    """Ripping wounds her for 30 a round, through the damage every other harm takes."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        connect(self, self.ysmay)
        ThreatPoolEntry.objects.filter(pool=self.hound.threat_pool).delete()
        audere = self.gate.threshold.audere_condition
        audere.default_duration_type = DurationType.UNTIL_END_OF_COMBAT
        audere.save(update_fields=["default_duration_type"])
        audere.properties.add(PropertyFactory(name="death_deferred"))
        self.ripping.severity_multiplier = 1
        self.ripping.save(update_fields=["severity_multiplier"])
        ConditionDamageOverTimeFactory(
            condition=None,
            stage=self.ripping,
            damage_type=DamageTypeFactory(name="Psychic"),
            base_damage=30,
            scales_with_severity=False,
            scales_with_stacks=False,
            scales_with_level=True,
        )
        vitals = CharacterVitals.objects.get(character_sheet=self.sheet)
        vitals.health, vitals.max_health = 50, 100
        vitals.save(update_fields=["health", "max_health"])

    def rounds(self, count: int) -> None:
        """Play ``count`` rounds of the fight in which nobody but her own Soulfray hurts her."""
        with every_roll_fails():
            for _ in range(count):
                resolve_round(self.encounter)
                begin_declaration_phase(self.encounter)

    def health(self) -> int:
        return CharacterVitals.objects.get(character_sheet=self.sheet).health

    def is_bleeding_out(self) -> bool:
        return ConditionInstance.objects.filter(
            target=self.ysmay, condition_id=bleed_out_condition_id()
        ).exists()

    def test_it_wears_her_down_and_then_kills_her(self) -> None:
        self.rounds(1)
        self.assertLess(self.health(), 50)
        self.assertFalse(self.is_bleeding_out())
        self.rounds(12)
        self.assertTrue(is_dead(self.sheet))

    def test_it_wounds_deeper_at_a_higher_level(self) -> None:
        self.rounds(1)
        at_level_one = 50 - self.health()

        CharacterVitals.objects.get(character_sheet=self.sheet).delete()
        CharacterVitals.objects.create(character_sheet=self.sheet, health=500, max_health=500)
        soulfray = ConditionInstance.objects.get(
            target=self.ysmay, condition=self.ripping.condition
        )
        soulfray.modifier_level = 6
        soulfray.save(update_fields=["modifier_level"])
        self.rounds(1)
        self.assertGreater(500 - self.health(), at_level_one)

    def test_audere_holds_the_death_off_until_it_ends(self) -> None:
        apply_condition(self.ysmay, self.gate.threshold.audere_condition)
        self.rounds(20)
        self.assertFalse(is_dead(self.sheet))
        self.assertTrue(self.is_bleeding_out())

        complete_encounter(self.encounter, outcome=EncounterOutcome.VICTORY)
        self.assertFalse(is_dead(self.sheet))
        self.assertTrue(self.is_bleeding_out())
        with every_roll_fails():  # the danger round that goes on around a dying character
            for _ in range(3):
                tick_round_for_targets([self.ysmay])
        self.assertTrue(is_dead(self.sheet))

    def test_the_cast_warns_of_death(self) -> None:
        told = self.web(self.ysmay, "combat_status").detail.message
        self.assertIn("death risk", told)

    def test_it_never_kills_in_a_duel_between_players(self) -> None:
        complete_encounter(self.encounter, outcome=EncounterOutcome.VICTORY)
        duel = create_pvp_duel(self.sheet, self.hobb.sheet_data, self.room)
        with every_roll_fails():
            for _ in range(5):
                if duel.status == RoundStatus.BETWEEN_ROUNDS:
                    begin_declaration_phase(duel)
                if duel.status == RoundStatus.COMPLETED:
                    break
                resolve_round(duel)
                duel.refresh_from_db()

        self.assertEqual(duel.status, RoundStatus.COMPLETED)
        self.assertEqual(self.health(), 50)
        self.assertFalse(is_dead(self.sheet))

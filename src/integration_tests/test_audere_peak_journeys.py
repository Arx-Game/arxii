"""Journeys for when a fight may offer Audere, and for the damage deadly Soulfray deals.

Ysmay is always at her own limit here: at Ripping, casting at 20 intensity where the offer asks
for 15. Whether the offer opens is then the fight's doing. The fight must reach 20. An ally
knocked out, an ally struck down and a GM's dramatic beat are worth 6 each. A round is worth what
the fight's curve says: 1 in an ordinary fight, 2 with a boss, 4 in the fight that decides the
story. Rounds, knockouts and bosses stop at the curve's ceiling: 10 in an ordinary fight, 14 where
an episode is decided, 20 where the story is. An ally struck down or bleeding out and a GM's beat
go past it and raise it. Which curve a fight has comes from what it is, until its GM picks another.
"""

from __future__ import annotations

from django.test import override_settings, tag

from integration_tests.test_any_damage_can_kill_journeys import every_roll_fails
from integration_tests.test_audere_control_journeys import (
    RIPPING_SEVERITY,
    _HighControlOpensAudere,
)
from integration_tests.test_player_harm_never_kills_players_journeys import connect, seed_dying
from world.areas.services import get_room_profile
from world.combat.constants import (
    EncounterOutcome,
    EncounterType,
    FightKind,
    OpponentStatus,
    StakesLevel,
    SurgeTriggerKind,
)
from world.combat.duels import create_pvp_duel
from world.combat.escalation import (
    apply_dramatic_surge,
    apply_escalation_tick,
    install_escalation_room_triggers,
    lift_the_fight,
)
from world.combat.factories import (
    BossOpponentFactory,
    BossPhaseFactory,
    CombatEncounterFactory,
    EscalationCurveFactory,
    wire_escalation_content,
)
from world.combat.models import EscalationCurve, StakesEscalationModifier, ThreatPoolEntry
from world.combat.services import (
    add_participant,
    apply_damage_to_participant,
    begin_declaration_phase,
    check_and_advance_boss_phase,
    complete_encounter,
    resolve_round,
)
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionDamageOverTimeFactory, DamageTypeFactory
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import apply_condition
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.magic.constants import AUDERE_MAJORA_SEED_TEMPLATE_NAME, AUDERE_SEED_TEMPLATE_NAME
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.factories import PropertyFactory
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.societies.constants import RenownRisk, StakeSeverity
from world.stories.constants import (
    BeatKind,
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
)
from world.stories.factories import (
    BeatFactory,
    EpisodeFactory,
    StakeFactory,
    StakeResolutionFactory,
)
from world.stories.models import Beat, StakeResolution
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals
from world.vitals.peril_designations import bleed_out_condition_id
from world.vitals.services import is_dead, tick_round_for_targets

PEAK = 20
CEILING = 10
MOMENT = 6


@override_settings(SEED_SAMPLE_CONTENT=True)
class _AFightThatMayPeak(_HighControlOpensAudere):
    """Ysmay at her own limit, with Hobb and Wren beside her, in a fight that notices drama."""

    def setUp(self) -> None:
        super().setUp()
        self.gate.threshold.minimum_fight_intensity = PEAK
        self.gate.threshold.save(update_fields=["minimum_fight_intensity"])
        self.ordinary = self.curve("Ordinary", 1)
        self.curve("Boss", 2, suggested_for=FightKind.BOSS)
        self.curve("Duel", 3, suggested_for=FightKind.DUEL)
        self.curve("Episode", 2, suggested_for=FightKind.EPISODE, ceiling=PEAK - MOMENT)
        self.curve("Chapter", 3, suggested_for=FightKind.CHAPTER, ceiling=15)
        self.curve("Story", 4, suggested_for=FightKind.STORY, ceiling=PEAK)
        StakesEscalationModifier.objects.create(
            stakes_level=StakesLevel.LOCAL, default_curve=self.ordinary
        )
        wire_escalation_content()
        install_escalation_room_triggers(self.encounter)
        self.room.trigger_handler.refresh()  # the cache waits for a commit no test makes
        self.hobb, self.hobb_fighting = self.joins("Hobb")
        self.wren, self.wren_fighting = self.joins("Wren")
        self.frayed_at(self.ripping, RIPPING_SEVERITY)

    def curve(self, name: str, step: int, **kind):
        return EscalationCurveFactory(
            name=name,
            start_round=1,
            intensity_step=step,
            spike_intensity_amount=MOMENT,
            peril_spike_intensity_amount=0,
            **{"ceiling": CEILING, **kind},
        )

    def joins(self, name: str):
        player = self.make_player(name, room=self.room)
        CharacterVitals.objects.create(
            character_sheet=player.sheet_data, health=100, max_health=100
        )
        return player, add_participant(self.encounter, player.sheet_data)

    def falls(self, participant) -> None:
        """A blow that takes them from full health to 15 of 100."""
        apply_damage_to_participant(participant, 85)

    def struck_down(self, participant) -> None:
        """A blow that takes them past 0, from full health or from 15."""
        apply_damage_to_participant(participant, 130)

    def intensity_of(self, character) -> int:
        return CharacterEngagement.objects.get(character=character.sheet_data).intensity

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
        self.encounter.refresh_from_db()
        return self.encounter.intensity

    def climbs(self, rounds: int) -> None:
        for _ in range(rounds):
            apply_escalation_tick(self.encounter)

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

    def test_every_round_lifts_everyone_alike_until_the_ceiling(self) -> None:
        self.climbs(3)
        for character in (self.ysmay, self.hobb, self.wren):
            self.assertEqual(self.intensity_of(character), 3)
        self.climbs(40)
        self.assertEqual(self.fight(), CEILING)
        self.assert_not_offered()

    def test_whoever_comes_late_shares_what_the_fight_has_reached(self) -> None:
        self.climbs(5)
        tam, _ = self.joins("Tam")
        self.assertEqual(self.intensity_of(tam), 5)

    def test_knockouts_do_not_take_it_past_the_ceiling(self) -> None:
        for participant in (self.hobb_fighting, self.wren_fighting):
            self.falls(participant)
        self.assertEqual(self.fight(), CEILING)
        self.climbs(10)
        self.assertEqual(self.fight(), CEILING)
        self.assert_not_offered()

    def test_an_ally_struck_down_early_still_counts_at_the_end(self) -> None:
        self.struck_down(self.hobb_fighting)
        self.assertEqual(self.fight(), MOMENT)
        self.climbs(40)
        self.assertEqual(self.fight(), CEILING + MOMENT)
        self.assert_not_offered()

    def test_a_killing_blow_counts_on_top_of_the_knockout_before_it(self) -> None:
        self.falls(self.hobb_fighting)
        self.struck_down(self.hobb_fighting)
        self.struck_down(self.hobb_fighting)
        self.assertEqual(self.fight(), 2 * MOMENT)
        self.climbs(40)
        self.assertEqual(self.fight(), CEILING + MOMENT)

    def test_one_death_counts_the_bigger_of_its_two_moments_in_either_order(self) -> None:
        seed_dying()
        self.ordinary.peril_spike_intensity_amount = MOMENT + 2
        self.ordinary.save(update_fields=["peril_spike_intensity_amount"])
        bleeding_out = ConditionTemplate.objects.get(pk=bleed_out_condition_id())
        self.climbs(40)

        lift_the_fight(
            self.encounter,
            self.encounter.curve,
            amount=MOMENT,
            trigger_kind=SurgeTriggerKind.ALLY_STRUCK_DOWN,
            subject_sheet=self.hobb.sheet_data,
            bystanders_of=self.hobb.sheet_data,
        )
        self.assertEqual(self.fight(), CEILING + MOMENT)
        apply_condition(self.hobb, bleeding_out)
        self.assertEqual(self.fight(), CEILING + MOMENT + 2)

        apply_condition(self.wren, bleeding_out)
        self.assertEqual(self.fight(), CEILING + 2 * (MOMENT + 2))
        self.struck_down(self.wren_fighting)
        self.climbs(1)
        self.assertEqual(self.fight(), CEILING + 2 * (MOMENT + 2))

    def test_her_own_limit_is_not_enough(self) -> None:
        self.assert_not_offered()

    def test_what_a_player_does_to_themselves_is_theirs_alone(self) -> None:
        apply_dramatic_surge(
            encounter=self.encounter,
            participant=self.encounter.participants.get(character_sheet=self.sheet),
            amount=100,
            trigger_kind=SurgeTriggerKind.DUG_DEEP,
            repeat_round=1,
            outcome=CheckOutcome.objects.first(),
            potency=1,
        )
        self.assertEqual(self.intensity_of(self.ysmay), 100)
        self.assertEqual(self.intensity_of(self.hobb), 0)
        self.assertEqual(self.fight(), 0)
        self.assert_not_offered()

    def test_a_fall_lifts_everyone_in_the_fight(self) -> None:
        self.falls(self.hobb_fighting)

        self.assertEqual(self.intensity_of(self.ysmay), MOMENT)
        self.assertEqual(self.intensity_of(self.wren), MOMENT)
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

    @tag("regression")
    def test_beating_a_boss_down_is_no_climax(self) -> None:
        """Regression for #6145. The party is winning: two phases gone, and nobody hurt."""
        curve = EscalationCurve.objects.get(suggested_for=FightKind.BOSS)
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

        self.assertEqual(self.intensity_of(self.ysmay), CEILING)
        self.assert_not_offered()


class TheFightThatDecidesTheStory(_AFightThatMayPeak):
    def test_it_climbs_faster_and_a_disaster_takes_it_to_the_peak(self) -> None:
        self.finale()
        self.climbs(4)
        self.assertEqual(self.fight(), 4 * 4)
        self.assertLess(self.fight(), PEAK)

        self.falls(self.hobb_fighting)
        self.assertEqual(self.fight(), PEAK)
        self.assert_offered()

    def test_an_episode_reaches_the_peak_only_when_somebody_is_struck_down(self) -> None:
        episode = self.finale().episode
        episode.is_ending = False
        episode.save(update_fields=["is_ending"])
        EpisodeFactory(chapter=episode.chapter, order=episode.order + 1)
        self.climbs(40)
        self.falls(self.hobb_fighting)
        self.assertEqual(self.fight(), PEAK - MOMENT)

        self.struck_down(self.hobb_fighting)
        self.assertEqual(self.fight(), PEAK)
        self.assert_offered()

    def test_a_loss_nobody_wrote_makes_it_an_ordinary_fight(self) -> None:
        beat = self.finale()
        loss = StakeResolution.objects.get(stake__beat=beat, column=StakeResolutionColumn.LOSS)
        loss.narrative_summary = "  "
        loss.save(update_fields=["narrative_summary"])
        self.falls(self.hobb_fighting)
        self.climbs(20)
        self.assertEqual(self.fight(), CEILING)
        self.assert_not_offered()

    def test_it_decides_nothing_while_the_episode_has_more_to_play(self) -> None:
        beat = self.finale()
        BeatFactory(episode=beat.episode)
        self.falls(self.hobb_fighting)
        self.climbs(20)
        self.assertEqual(self.fight(), CEILING)
        self.assert_not_offered()

    @tag("regression")
    def test_its_gm_reads_what_keeps_it_ordinary_before_it_starts(self) -> None:
        """Regression for #6145. Another open beat made the last fight ordinary in silence."""
        beat = self.finale()
        beat.kind = BeatKind.ENCOUNTER
        beat.risk = RenownRisk.NONE
        beat.save(update_fields=["kind", "risk"])
        story = beat.episode.chapter.story
        story.is_non_lethal = True
        story.save(update_fields=["is_non_lethal"])
        crypt = BeatFactory(episode=beat.episode, internal_description="Search the crypt")
        silent = StakeFactory(beat=beat, player_summary="The well runs dry")
        ordinary = [
            "This counts as an ordinary fight.",
            f'Beat #{crypt.pk} ("Search the crypt") is still open in this episode.',
            "The beat has no risk set.",
            'The stake "The well runs dry" has no loss written.',
            "This story is marked as non-lethal.",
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

        def seen_by(account) -> str | None:
            return self.api(account).get(f"/api/combat/{self.encounter.pk}/").json()["gm_climax"]

        readiness = f"/api/beats/{beat.pk}/readiness/"
        self.assertEqual(seen_by(leader), " ".join(ordinary))
        self.assertIn(seen_by(leader), self.api(leader).get(readiness).json()["advisories"])
        self.assertIsNone(seen_by(helper), "a scene GM who does not lead the story")
        self.assertIsNone(seen_by(self.account_of(self.ysmay)), "a player")

        crypt.outcome = BeatOutcome.EXPIRED
        crypt.save(update_fields=["outcome"])
        silent.delete()
        beat.risk = RenownRisk.HIGH
        beat.save(update_fields=["risk"])
        story.is_non_lethal = False
        story.save(update_fields=["is_non_lethal"])
        self.assertEqual(seen_by(leader), "This fight decides the story.")

        picked = self.api(leader).patch(
            f"/api/combat/{self.encounter.pk}/settings/",
            {"escalation_curve": EscalationCurve.objects.get(name="Duel").pk},
            format="json",
        )
        self.assertEqual(picked.status_code, 200, picked.content)
        self.assertIsNone(seen_by(leader), "the GM has chosen how the fight climbs")

    def test_a_chapter_ending_climbs_faster_than_an_episodes(self) -> None:
        episode = self.finale().episode
        episode.is_ending = False
        episode.save(update_fields=["is_ending"])
        later = EpisodeFactory(chapter=episode.chapter, order=episode.order + 1)
        self.climbs(1)
        self.assertEqual(self.fight(), 2)

        later.delete()
        self.climbs(1)
        self.assertEqual(self.fight(), 2 + 3)


class WhatKindOfFightItIs(_AFightThatMayPeak):
    """The game suggests a curve from what the fight is, and a GM has the last word."""

    def setUp(self) -> None:
        super().setUp()
        self.ravenna = self.account_of(self.make_player("Ravenna", room=self.room))
        GMProfileFactory(account=self.ravenna)
        SceneParticipationFactory(scene=self.encounter.scene, account=self.ravenna, is_gm=True)

    def seen_by(self, account) -> dict:
        return self.api(account).get(f"/api/combat/{self.encounter.pk}/").json()

    def picks(self, name: str | None) -> None:
        curve = EscalationCurve.objects.get(name=name).pk if name else None
        answer = self.api(self.ravenna).patch(
            f"/api/combat/{self.encounter.pk}/settings/", {"escalation_curve": curve}, format="json"
        )
        self.assertEqual(answer.status_code, 200, answer.content)

    def test_the_suggestion_follows_what_happens_to_the_fight(self) -> None:
        def suggested() -> str | None:
            seen = self.seen_by(self.ravenna)
            self.assertIsNone(seen["escalation_curve"])
            return seen["escalation_curve_name"]

        self.assertEqual(suggested(), "Ordinary")
        self.encounter.encounter_type = EncounterType.DUEL
        self.encounter.save(update_fields=["encounter_type"])
        self.assertEqual(suggested(), "Duel")
        boss = BossOpponentFactory(encounter=self.encounter)
        self.assertEqual(suggested(), "Boss")
        boss.status = OpponentStatus.DEFEATED
        boss.save(update_fields=["status"])
        self.assertEqual(suggested(), "Boss", "a beaten boss was still the point of it")
        boss.status = OpponentStatus.REMOVED
        boss.save(update_fields=["status"])
        self.assertEqual(suggested(), "Duel", "a boss the GM took out was never faced")
        self.finale()
        self.assertEqual(suggested(), "Story")

    def test_a_duel_years_in_the_making_can_be_as_big_as_a_climax(self) -> None:
        self.encounter.encounter_type = EncounterType.DUEL
        self.encounter.save(update_fields=["encounter_type"])
        self.climbs(1)
        self.assertEqual(self.fight(), 3)

        self.picks("Story")
        self.climbs(5)
        self.assertEqual(self.fight(), PEAK)
        self.assert_offered()

    def test_the_gm_can_calm_a_climax_and_take_the_suggestion_back(self) -> None:
        self.finale()
        self.picks("Ordinary")
        self.climbs(1)
        self.assertEqual(self.fight(), 1)
        self.picks(None)
        self.climbs(1)
        self.assertEqual(self.fight(), 1 + 4)

    def test_no_pick_brings_a_non_lethal_story_to_its_peak(self) -> None:
        beat = self.finale()
        story = beat.episode.chapter.story
        story.is_non_lethal = True
        story.save(update_fields=["is_non_lethal"])
        self.picks("Story")
        self.climbs(20)
        self.assertEqual(self.fight(), PEAK - 1)
        self.struck_down(self.hobb_fighting)
        lifted = lift_the_fight(
            self.encounter,
            self.encounter.curve,
            amount=MOMENT,
            trigger_kind=SurgeTriggerKind.GM_MANUAL,
            subject_sheet=self.wren.sheet_data,
        )
        self.assertTrue(lifted)
        self.assertEqual(self.fight(), PEAK - 1)
        self.assert_not_offered()

    def test_only_a_gm_starts_a_fight_on_a_curve_of_their_choice(self) -> None:
        player = self.account_of(self.ysmay)
        scene = SceneFactory(location=get_room_profile(self.room))
        SceneParticipationFactory(scene=scene, account=player, is_owner=True)
        SceneParticipationFactory(scene=scene, account=self.ravenna, is_gm=True)
        story = EscalationCurve.objects.get(name="Story").pk

        def starts(account, **settings) -> int:
            body = {"scene": scene.pk, **settings}
            return self.api(account).post("/api/combat/", body, format="json").status_code

        self.assertEqual(starts(player, escalation_curve=story), 400)
        self.assertEqual(starts(player), 201)
        self.assertEqual(starts(self.ravenna, escalation_curve=story), 201)

    def test_a_player_is_not_told_what_the_fight_decides(self) -> None:
        self.finale()
        seen = self.seen_by(self.account_of(self.ysmay))
        self.assertIsNone(seen["escalation_curve_name"])
        self.assertEqual(seen["escalation_start_round"], 1)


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
        self.climbs(4)
        beat = self.web(
            self.ravenna,
            "gm_trigger_dramatic_beat",
            target=self.hobb.pk,
            reason="His brother steps out of the ash.",
        )
        self.assertTrue(beat.detail.success, beat.detail.message)
        for character in (self.ysmay, self.hobb, self.wren):
            self.assertEqual(self.intensity_of(character), 4 * 4 + MOMENT)

        again = self.web(
            self.ravenna, "gm_trigger_dramatic_beat", target=self.wren.pk, reason="So does hers."
        )
        self.assertFalse(again.detail.success)
        self.assertEqual(again.detail.message, "This fight has already had its dramatic beat.")
        self.assertEqual(self.fight(), 4 * 4 + MOMENT)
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

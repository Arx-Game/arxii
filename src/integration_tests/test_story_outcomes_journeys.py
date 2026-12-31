"""Journeys for what a GM decides before a story is played (#6146).

The rules, from the maintainer's words on the issue:

- A story can kill unless its GM marks it as non-lethal. In a non-lethal story nobody dies and
  nothing pays Legend, but characters can still lose things: its stakes stay Personal.
- Whether a story can kill is settled before it is played.
- Any GM may say what a win and a loss lead to. A beat whose outcomes matter and are not
  written is marked for its GM, and still saves and runs.

Ravenna runs the story. Ysmay plays in it.
"""

from __future__ import annotations

from django.test import tag

from integration_tests.harness import JourneyCase
from world.battles.factories import BattleFactory, BattleParticipantFactory, BattleSideFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import RiskLevel
from world.combat.factories import BossOpponentFactory, CombatEncounterFactory
from world.combat.legend_settlement import settle_notable_foes
from world.combat.services import add_participant
from world.combat.services.damage.damage import apply_damage_to_participant
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, seed_default_gm_level_caps
from world.missions.constants import DeedRewardKind, DeedRewardSink, MissionStatus
from world.missions.factories import (
    MissionDeedRecordFactory,
    MissionDeedRewardLineFactory,
    MissionInstanceFactory,
    MissionParticipantFactory,
    MissionRewardQueueFactory,
    MissionTemplateFactory,
)
from world.missions.services.cron import apply_mission_reward_batch
from world.scenes.factories import SceneFactory
from world.societies.constants import ImpactTier, RenownRisk, StakeSeverity
from world.societies.models import LegendEntry
from world.stories.constants import BeatKind, BeatPredicateType, StakeSubjectKind
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    EpisodeSceneFactory,
    RiskCalibrationFactory,
    StakeFactory,
    StoryFactory,
)
from world.stories.models import Stake, Story
from world.vitals.models import CharacterVitals
from world.vitals.peril_resolution import death_is_permitted

FULL_HEALTH = 100
A_KILLING_BLOW = 250


class _RavennasStory(JourneyCase):
    """A story Ravenna leads, with one fight in it, and a scene that runs that fight."""

    def setUp(self) -> None:
        super().setUp()
        seed_default_gm_level_caps()
        self.room = self.make_room("The Ash Yard")
        self.leader = self.account_of(self.make_player("Ravenna", room=self.room))
        self.table = GMTableFactory(gm=GMProfileFactory(account=self.leader, level=GMLevel.GM))
        self.story = StoryFactory(primary_table=self.table, scope=ImpactTier.LOCAL)
        self.episode = EpisodeFactory(chapter=ChapterFactory(story=self.story))
        self.beat = BeatFactory(
            episode=self.episode,
            kind=BeatKind.ENCOUNTER,
            predicate_type=BeatPredicateType.OUTCOME_TIER,
            risk=RenownRisk.MODERATE,
            target_level=1,
        )
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.vitals = CharacterVitals.objects.create(
            character_sheet=self.sheet, health=FULL_HEALTH, max_health=FULL_HEALTH
        )

    def mark(self, *, non_lethal: bool):
        return self.api(self.leader).post(
            f"/api/stories/{self.story.pk}/set-non-lethal/",
            {"is_non_lethal": non_lethal},
            format="json",
        )

    def is_non_lethal(self) -> bool:
        return Story.objects.get(pk=self.story.pk).is_non_lethal

    def may_die(self) -> bool:
        """Harm with somebody behind it, so an unconnected player is not what spares her."""
        return death_is_permitted(
            victim_sheet=self.sheet, source_character=self.make_monster().character
        )

    def make_monster(self):
        return CharacterSheetFactory()

    def scene_running(self, beat):
        return SceneFactory(room=self.room, is_active=True, running_beat=beat)


class WhetherAStoryCanKill(_RavennasStory):
    def fight(self):
        encounter = CombatEncounterFactory(
            room=self.room,
            scene=self.scene_running(self.beat),
            story_beat=self.beat,
            risk_level=RiskLevel.HIGH,
        )
        return encounter, add_participant(encounter, self.sheet)

    def test_a_story_can_kill_unless_its_gm_says_otherwise(self) -> None:
        self.assertFalse(self.is_non_lethal())
        _, seat = self.fight()

        apply_damage_to_participant(seat, A_KILLING_BLOW)

        self.assertLess(self.vitals.health, 0)
        self.assertTrue(self.may_die())

    def test_a_killing_blow_leaves_her_standing_on_her_last_point(self) -> None:
        self.assertEqual(self.mark(non_lethal=True).status_code, 200)
        _, seat = self.fight()

        dealt = apply_damage_to_participant(seat, A_KILLING_BLOW)

        self.assertEqual(self.vitals.health, 1)
        self.assertEqual(dealt.damage_dealt, A_KILLING_BLOW)
        self.assertFalse(dealt.death_eligible)
        self.assertTrue(dealt.knockout_eligible, "the fight can still be lost")
        self.assertFalse(self.may_die())

    def test_a_great_foe_pays_legend_only_where_she_could_have_died(self) -> None:
        CharacterClassLevelFactory(character=self.sheet, level=3)
        for non_lethal, deeds in ((True, 0), (False, 1)):
            with self.subTest(non_lethal=non_lethal):
                self.mark(non_lethal=non_lethal)
                encounter, _ = self.fight()
                BossOpponentFactory(encounter=encounter, level=5, health=0, max_health=50)
                [report] = settle_notable_foes(encounter)
                self.assertEqual(
                    LegendEntry.objects.filter(persona__character_sheet=self.sheet).count(),
                    deeds,
                    report.reason,
                )
                encounter.scene.finish_scene()

    def test_a_battle_and_a_mission_answer_for_their_own_story(self) -> None:
        self.mark(non_lethal=True)
        self.assertTrue(self.may_die(), "she plays nothing yet")

        run = MissionInstanceFactory(source_beat=self.beat)
        MissionParticipantFactory(instance=run, character=self.sheet)
        self.assertFalse(self.may_die())

        battle = BattleFactory(campaign_story=StoryFactory())
        BattleParticipantFactory(
            battle=battle, side=BattleSideFactory(battle=battle), character_sheet=self.sheet
        )
        self.assertTrue(self.may_die(), "the battle belongs to a story that can kill")

        battle.campaign_story = self.story
        battle.save(update_fields=["campaign_story"])
        self.assertFalse(self.may_die())

    def test_it_is_settled_before_anybody_plays(self) -> None:
        self.scene_running(self.beat)

        refused = self.mark(non_lethal=True)

        self.assertEqual(refused.status_code, 400)
        self.assertIn("while the story is being played", str(refused.json()))
        self.assertFalse(self.is_non_lethal())

    @tag("regression")
    def test_a_foe_of_a_non_lethal_fight_pays_nobody_who_left_it(self) -> None:
        """Regression for #6146. Whoever had left the room was judged by the next one."""
        CharacterClassLevelFactory(character=self.sheet, level=3)
        self.mark(non_lethal=True)
        encounter, _ = self.fight()
        BossOpponentFactory(encounter=encounter, level=5, health=0, max_health=50)

        self.ysmay.move_to(self.make_room("The Quiet Lane"), quiet=True)
        settle_notable_foes(encounter)

        self.assertFalse(LegendEntry.objects.filter(persona__character_sheet=self.sheet).exists())

    @tag("regression")
    def test_a_deadly_missions_legend_is_kept_wherever_she_is_when_it_pays(self) -> None:
        """Regression for #6146. It was lost for good if she stood in a non-lethal scene."""
        CharacterClassLevelFactory(character=self.sheet, level=3)
        run = MissionInstanceFactory(
            template=MissionTemplateFactory(risk_tier=5, level_band_min=3, level_band_max=20),
            status=MissionStatus.COMPLETE,
        )
        line = MissionDeedRewardLineFactory(
            deed=MissionDeedRecordFactory(instance=run, actor=self.sheet),
            recipient=self.sheet,
            sink=DeedRewardSink.LEGEND_POINTS,
            kind=DeedRewardKind.POST_CRON,
            amount=5_000,
        )
        MissionRewardQueueFactory(line=line)
        self.mark(non_lethal=True)
        self.scene_running(self.beat)

        apply_mission_reward_batch()

        self.assertTrue(LegendEntry.objects.filter(persona__character_sheet=self.sheet).exists())

    @tag("regression")
    def test_it_stays_settled_during_its_missions_and_every_scene_that_tells_it(self) -> None:
        """Regression for #6146. Only a running beat and an open contract locked it."""
        run = MissionInstanceFactory(source_beat=self.beat)
        MissionParticipantFactory(instance=run, character=self.sheet)
        self.assertEqual(self.mark(non_lethal=True).status_code, 400, "a mission of it is running")
        run.status = MissionStatus.COMPLETE
        run.save(update_fields=["status"])

        scene = EpisodeSceneFactory(
            episode=self.episode, scene=SceneFactory(room=self.room, is_active=True)
        ).scene
        self.assertEqual(self.mark(non_lethal=True).status_code, 400, "a scene of it is running")

        scene.finish_scene()
        self.assertEqual(self.mark(non_lethal=True).status_code, 200)


class WhatAStoryPutsAtStake(_RavennasStory):
    def add_stake(self, **fields):
        return self.api(self.leader).post(
            "/api/stakes/",
            {
                "beat": self.beat.pk,
                "subject_kind": StakeSubjectKind.CUSTOM,
                "subject_label": "The Rose Knives",
                "severity": StakeSeverity.COSTLY,
                "player_summary": "Her mother's knives",
                **fields,
            },
            format="json",
        )

    def unwritten(self, account=None) -> bool:
        listed = self.api(account or self.leader).get(f"/api/beats/?episode={self.episode.pk}")
        [beat] = listed.json()["results"]
        return beat["outcomes_unwritten"]

    def test_a_non_lethal_story_can_still_cost_her_something_of_her_own(self) -> None:
        self.mark(non_lethal=True)

        refused = self.add_stake(scope=ImpactTier.LOCAL)
        self.assertEqual(refused.status_code, 400, "a whole town is not hers to lose")

        added = self.add_stake()
        self.assertEqual(added.status_code, 201, added.content)
        self.assertEqual(added.json()["scope"], ImpactTier.PERSONAL)

    def test_a_story_with_a_town_at_stake_has_to_let_go_of_it_first(self) -> None:
        town = StakeFactory(beat=self.beat, scope=ImpactTier.LOCAL)
        refused = self.mark(non_lethal=True)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("only Personal stakes", str(refused.json()))

        town.delete()
        self.assertEqual(self.mark(non_lethal=True).status_code, 200)

    def test_any_gm_writes_the_win_and_the_loss_with_the_stake(self) -> None:
        self.assertTrue(self.unwritten())

        self.assertEqual(self.add_stake(win_summary="She keeps them.").status_code, 201)
        self.assertTrue(self.unwritten(), "the loss is still open")

        Stake.objects.all().delete()
        self.add_stake(win_summary="She keeps them.", loss_summary="They go in the river.")
        self.assertFalse(self.unwritten())

    def test_only_a_beat_that_matters_is_marked_and_only_for_its_gm(self) -> None:
        self.assertFalse(self.unwritten(self.account_of(self.ysmay)))

        self.beat.risk = RenownRisk.NONE
        self.beat.save(update_fields=["risk"])
        self.assertFalse(self.unwritten(), "a small scene may stay open")

        self.episode.is_ending = True
        self.episode.save(update_fields=["is_ending"])
        self.assertTrue(self.unwritten(), "an ending may not")

        self.mark(non_lethal=True)
        self.assertFalse(self.unwritten())

    @tag("regression")
    def test_an_ending_at_high_risk_can_be_ready(self) -> None:
        """Regression for #6146. It had to lead to a removal in a later episode."""
        RiskCalibrationFactory(
            risk=RenownRisk.HIGH,
            severity_floor_total=1,
            severity_ceiling=StakeSeverity.DIRE,
            max_fuse_hops=1,
        )
        self.beat.risk = RenownRisk.HIGH
        self.beat.save(update_fields=["risk"])
        self.add_stake(win_summary="She keeps them.", loss_summary="They go in the river.")

        def readiness() -> dict:
            return self.api(self.leader).get(f"/api/beats/{self.beat.pk}/readiness/").json()

        self.assertIn("removal-from-play is not reachable", str(readiness()["problems"]))

        self.episode.is_ending = True
        self.episode.save(update_fields=["is_ending"])
        ready = readiness()
        self.assertEqual(ready["problems"], [])
        self.assertIn("changes nothing in the game yet", str(ready["advisories"]))

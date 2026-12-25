"""Journeys for a story beat that awards legend and is ended by play (#5849).

One situation: a covenant has a running story at Ravenna's table. Ysmay and Hobb sit at the
table. Wick does not, and fights beside them. Each test ends the story's beat a different way
(a fight, a decisive check, a battle, a mission, a GM's mark) and asserts what ended, what the
beat reads and whose sheet holds the legend."""

from __future__ import annotations

from django.test import override_settings, tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from integration_tests.harness import JourneyCase
from world.battles.constants import BattleOutcome, BattleSideRole
from world.battles.factories import BattleFactory, BattleParticipantFactory, BattleSideFactory
from world.battles.models import BattleOutcomeMapping
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectType
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.beat_wiring import wire_encounter_beat_triggers
from world.combat.constants import (
    EncounterOutcome,
    OpponentStatus,
    ParticipantStatus,
    RiskLevel,
)
from world.combat.models import CombatEncounter, CombatParticipant, EncounterOutcomeMapping
from world.combat.test_helpers import make_fight
from world.covenants.factories import CharacterCovenantRoleFactory, CovenantFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, seed_default_gm_level_caps
from world.gm.models import GMTable
from world.gm.services import join_table
from world.missions.constants import MissionStatus
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionInstance
from world.missions.services.run import gm_assign_mission
from world.npc_services.models import NpcRegard
from world.scenes.constants import PersonaType, RoundStatus
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import Scene
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.social_actions import ensure_social_action_templates
from world.societies.constants import RenownRisk
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import LegendEntry
from world.stories.constants import (
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
    StakeSubjectKind,
    StoryOwner,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    EpisodeSceneFactory,
    GlobalStoryProgressFactory,
    GroupStoryProgressFactory,
    StakeFactory,
    StakeResolutionFactory,
    StoryFactory,
    StoryParticipationFactory,
    StoryProgressFactory,
    seed_default_risk_calibrations,
)
from world.stories.models import (
    Beat,
    BeatCompletion,
    Episode,
    Stake,
    StakeContractActivation,
    StakeOutcome,
    Story,
)
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome

DEED = "Held the gate at Ashfall"
NO_LEGEND = "completes without its legend"


def _legend_pool(tier):
    consequence = ConsequenceFactory(outcome_tier=tier)
    ConsequenceEffectFactory(
        consequence=consequence,
        effect_type=EffectType.LEGEND_AWARD,
        legend_base_value=5,
        legend_source_type=LegendSourceTypeFactory(),
        legend_description_template=DEED,
    )
    pool = ConsequencePoolFactory()
    ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
    return pool


@tag("regression")
class ABeatThatAwardsLegendIsEndedByPlay(JourneyCase):
    """Regression for #5849. What ends in play ends, and the right characters get the legend."""

    hall_pk: int
    ysmay_pk: int
    hobb_pk: int
    wick_pk: int
    ravenna_pk: int
    table_pk: int
    story_pk: int
    episode_pk: int
    won_pk: int
    scene_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        seed_check_resolution_tables()
        seed_default_risk_calibrations()
        seed_default_gm_level_caps()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            wire_encounter_beat_triggers()
        hall = cls.make_room("The Gatehouse")
        ysmay = cls.make_player("Ysmay", room=hall)
        hobb = cls.make_player("Hobb", room=hall)
        wick = cls.make_player("Wick", room=hall)
        ravenna = cls.make_player("Ravenna", room=hall)
        for player in (ysmay, hobb, wick):
            CharacterClassLevelFactory(
                character=player.sheet_data, character_class=CharacterClassFactory(), level=5
            )
            player.sheet_data.invalidate_class_level_cache()
        gm = GMProfileFactory(account=ravenna.db_account, level=GMLevel.SENIOR)
        table = GMTableFactory(gm=gm, name="Ravenna's Table")
        covenant = CovenantFactory()
        for member in (ysmay, hobb):
            join_table(table, member.sheet_data.primary_persona)
            CharacterCovenantRoleFactory(character_sheet=member.sheet_data, covenant=covenant)
        story = StoryFactory(
            title="The Ashfall Gate",
            owner=StoryOwner.GROUP,
            covenant=covenant,
            primary_table=table,
        )
        episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=1), order=1)
        GroupStoryProgressFactory(story=story, gm_table=table, current_episode=episode)
        won = CheckOutcome.objects.filter(success_level__gt=0).order_by("success_level").last()
        scene = SceneFactory(room=hall, is_active=True)
        SceneParticipationFactory(scene=scene, account=cls.account_of(ravenna), is_gm=True)

        cls.hall_pk = hall.pk
        cls.ysmay_pk, cls.hobb_pk = ysmay.pk, hobb.pk
        cls.wick_pk, cls.ravenna_pk = wick.pk, ravenna.pk
        cls.table_pk = table.pk
        cls.story_pk = story.pk
        cls.episode_pk = episode.pk
        cls.won_pk = won.pk
        cls.scene_pk = scene.pk
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    # -- re-fetching by key: the class holds no model instance -------------

    @property
    def hall(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hall_pk)

    @property
    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    @property
    def wick(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wick_pk)

    @property
    def ravenna(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ravenna_pk)

    @property
    def table(self) -> GMTable:
        return GMTable.objects.get(pk=self.table_pk)

    @property
    def story(self) -> Story:
        return Story.objects.get(pk=self.story_pk)

    @property
    def episode(self) -> Episode:
        return Episode.objects.get(pk=self.episode_pk)

    @property
    def won(self) -> CheckOutcome:
        return CheckOutcome.objects.get(pk=self.won_pk)

    @property
    def scene(self) -> Scene:
        return Scene.objects.get(pk=self.scene_pk)

    # -- the beats --------------------------------------------------------

    def _world_episode(self):
        story = StoryFactory(
            title="The Long Winter", owner=StoryOwner.GLOBAL, primary_table=self.table
        )
        episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=1), order=1)
        GlobalStoryProgressFactory(story=story, current_episode=episode)
        return episode

    def _beat(self, *, episode=None, tier=None, **fields) -> Beat:
        fields.setdefault("predicate_type", BeatPredicateType.OUTCOME_TIER)
        fields.setdefault("success_consequences", _legend_pool(tier or self.won))
        episode = episode or self.episode
        EpisodeSceneFactory(episode=episode, scene=self.scene)
        return BeatFactory(episode=episode, **fields)

    def _staked(self, beat: Beat, *sheets) -> None:
        """Lock a stakes contract on the beat for the given sheets."""
        activation = StakeContractActivation.objects.create(
            beat=beat,
            party_average_level=5,
            declared_target_level=5,
            declared_risk=RenownRisk.HIGH,
            effective_risk=RenownRisk.HIGH,
            is_ready=True,
        )
        for sheet in sheets:
            activation.participant_sheets.add(sheet)
        StakeFactory(beat=beat)

    # -- what the players see ---------------------------------------------

    def assert_ended(self, beat: Beat) -> None:
        self.assertEqual(Beat.objects.get(pk=beat.pk).outcome, BeatOutcome.SUCCESS)
        self.assertEqual(BeatCompletion.objects.filter(beat=beat).count(), 1)

    def assert_legend(self, *names: str) -> None:
        """One deed of the beat's on each of these sheets, and none on any other."""
        held = sorted(e.persona.name for e in LegendEntry.objects.filter(title=DEED))
        self.assertEqual(held, sorted(names))

    # -- a fight ----------------------------------------------------------

    def _fight(self, beat: Beat, *fighters, foe_down: bool = True) -> int:
        EncounterOutcomeMapping.objects.get_or_create(
            outcome=EncounterOutcome.VICTORY,
            risk_level=RiskLevel.HIGH,
            defaults={"check_outcome": self.won},
        )
        return make_fight(
            pcs=[fighter.sheet_data for fighter in fighters],
            room=self.hall,
            scene=self.scene,
            story_beat=beat,
            risk_level=RiskLevel.HIGH,
            opponent_fields=(
                {"status": OpponentStatus.DEFEATED, "health": 0, "level": 5}
                if foe_down
                else {"level": 5}
            ),
        ).encounter.pk

    def _last_round(self, fight_pk: int) -> None:
        """The GM types the command that resolves the fight's last round."""
        with self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.ravenna, "encounter resolve")
        self.assertIn("The round resolves.", told)
        self.assertEqual(CombatEncounter.objects.get(pk=fight_pk).status, RoundStatus.COMPLETED)

    def test_a_covenant_wins_a_fight_and_those_who_fought_get_the_legend(self) -> None:
        beat = self._beat()

        self._last_round(self._fight(beat, self.ysmay, self.wick))

        self.assert_ended(beat)
        self.assert_legend("Ysmay", "Wick")

    def test_a_fight_won_after_its_last_fighter_fled_pays_nobody(self) -> None:
        """The members stayed at home, so the fight's danger is not theirs."""
        beat = self._beat()
        fight_pk = self._fight(beat, self.wick)
        for seat in CombatParticipant.objects.filter(encounter_id=fight_pk):
            seat.status = ParticipantStatus.FLED
            seat.save(update_fields=["status"])

        self._last_round(fight_pk)

        self.assert_ended(beat)
        self.assert_legend()

    def test_a_characters_own_story_pays_its_legend_when_the_fight_is_won(self) -> None:
        story = StoryFactory(
            title="Ysmay's Oath",
            owner=StoryOwner.CHARACTER,
            character_sheet=self.ysmay.sheet_data,
            primary_table=self.table,
        )
        episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=1), order=1)
        StoryProgressFactory(
            story=story, character_sheet=self.ysmay.sheet_data, current_episode=episode
        )
        beat = self._beat(episode=episode)

        self._last_round(self._fight(beat, self.ysmay, self.wick))

        self.assert_ended(beat)
        self.assert_legend("Ysmay")

    def test_a_world_storys_fight_ends_and_the_rest_of_the_beat_happens(self) -> None:
        beat = self._beat(episode=self._world_episode())
        stake = StakeFactory(beat=beat)
        fight = self._fight(beat, self.ysmay, self.hobb)

        with self.assertLogs("world.stories.services.beats", "WARNING") as logged:
            self._last_round(fight)

        self.assert_ended(beat)
        self.assert_legend()
        self.assertTrue(StakeOutcome.objects.filter(stake=stake).exists())
        self.assertIn(NO_LEGEND, "".join(logged.output))

    def test_a_staked_fight_is_paid_by_its_contract_alone(self) -> None:
        """Nobody is paid twice, and a fighter the contract does not name is not added."""
        beat = self._beat()
        self._staked(beat, self.ysmay.sheet_data)

        self._last_round(self._fight(beat, self.ysmay, self.wick))

        self.assert_ended(beat)
        paid = [e.persona.name for e in LegendEntry.objects.all()]
        self.assertEqual(paid, ["Ysmay"])

    def _withdrawal_branch(self, beat: Beat) -> Stake:
        """Lock a contract whose walking-away branch awards legend."""
        self._staked(beat, self.ysmay.sheet_data)
        stake = beat.stakes.get()
        StakeResolutionFactory(
            stake=stake,
            column=StakeResolutionColumn.WITHDRAWAL,
            consequence_pool=_legend_pool(self.won),
        )
        return stake

    def test_a_fight_everyone_flees_ends_without_the_withdrawal_legend(self) -> None:
        beat = self._beat()
        stake = self._withdrawal_branch(beat)
        fight_pk = self._fight(beat, self.ysmay, foe_down=False)
        for seat in CombatParticipant.objects.filter(encounter_id=fight_pk):
            seat.status = ParticipantStatus.FLED
            seat.save(update_fields=["status"])

        self._last_round(fight_pk)

        self.assertEqual(Beat.objects.get(pk=beat.pk).outcome, BeatOutcome.UNSATISFIED)
        self.assertTrue(StakeOutcome.objects.filter(stake=stake).exists())
        self.assert_legend()

    def test_a_world_storys_abandoned_fight_ends_without_the_withdrawal_legend(self) -> None:
        beat = self._beat(episode=self._world_episode())
        stake = self._withdrawal_branch(beat)
        fight_pk = self._fight(beat, self.ysmay)

        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.ravenna, "encounter end")

        self.assertEqual(CombatEncounter.objects.get(pk=fight_pk).status, RoundStatus.COMPLETED)
        self.assertTrue(StakeOutcome.objects.filter(stake=stake).exists())
        self.assert_legend()

    # -- a decisive check -------------------------------------------------

    def _decisive_check(self, beat: Beat) -> None:
        CheckTypeFactory(name="Performance")
        ensure_social_action_templates()
        told = self.telnet(self.ravenna, f"scene decisive {beat.pk}")
        self.assertIn("Decisive check marked", told)
        with force_every_check_outcome(self.won), self.captureOnCommitCallbacks(execute=True):
            result = self.web(self.ysmay, "perform")
        self.assertTrue(result.detail.success, result.detail.message)

    def test_a_decisive_check_settles_a_covenants_beat(self) -> None:
        beat = self._beat(tier=self.won)

        self._decisive_check(beat)

        self.assert_ended(beat)

    def test_a_decisive_check_pays_only_the_member_whose_fight_prices_it(self) -> None:
        """A check names nobody. Hobb is in an unrelated fight, and Ysmay is not in it."""
        beat = self._beat(tier=self.won)
        make_fight(pcs=[self.hobb.sheet_data], opponent_fields={"level": 5})

        self._decisive_check(beat)

        self.assert_ended(beat)
        self.assert_legend("Hobb")

    def test_a_decisive_check_settles_a_world_storys_beat(self) -> None:
        beat = self._beat(episode=self._world_episode(), tier=self.won)

        self._decisive_check(beat)

        self.assert_ended(beat)

    # -- a battle ---------------------------------------------------------

    def _end_the_battle(self, beat: Beat) -> None:
        BattleOutcomeMapping.objects.create(
            outcome=BattleOutcome.DEFENDER_MARGINAL, check_outcome=self.won
        )
        battle = BattleFactory(scene=self.scene, story_beat=beat)
        self.scene.location = self.hall.room_profile
        self.scene.save(update_fields=["location"])
        side = BattleSideFactory(battle=battle, role=BattleSideRole.DEFENDER)
        BattleParticipantFactory(battle=battle, side=side, character_sheet=self.ysmay.sheet_data)
        with self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.ravenna, "battle conclude")
        self.assertIn("The battle concludes", told)

    def test_a_battle_ends_on_a_covenants_beat(self) -> None:
        beat = self._beat(tier=self.won)

        self._end_the_battle(beat)

        self.assert_ended(beat)

    def test_a_staked_battle_pays_its_beat_once(self) -> None:
        beat = self._beat(tier=self.won, risk=RenownRisk.HIGH, target_level=5)
        self._staked(beat, self.ysmay.sheet_data)

        self._end_the_battle(beat)

        self.assert_ended(beat)
        self.assertEqual([e.persona.name for e in LegendEntry.objects.all()].count("Ysmay"), 1)

    def test_a_battle_ends_on_a_world_storys_beat(self) -> None:
        beat = self._beat(episode=self._world_episode(), tier=self.won)

        self._end_the_battle(beat)

        self.assert_ended(beat)

    # -- a mission --------------------------------------------------------

    def _finish_mission(self, beat: Beat) -> None:
        template = MissionTemplateFactory(name="<The Ashfall Road>")
        node = MissionNodeFactory(template=template, key="road", is_entry=True)
        option = MissionOptionFactory(node=node, authored_ic_framing="[Walk the road]")
        MissionOptionRouteFactory(option=option, target_node=None)
        run = gm_assign_mission(template, self.ysmay, beat=beat)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.api(self.account_of(self.ysmay)).post(
                f"/api/missions/journal/{run.pk}/resolve/",
                {"option_id": option.pk},
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(MissionInstance.objects.get(pk=run.pk).status, MissionStatus.COMPLETE)

    def test_a_mission_ends_on_a_world_storys_beat(self) -> None:
        beat = self._beat(episode=self._world_episode())

        self._finish_mission(beat)

        self.assert_ended(beat)
        self.assert_legend()

    def test_a_mission_ends_on_a_world_storys_beat_a_gm_would_mark(self) -> None:
        beat = self._beat(episode=self._world_episode(), predicate_type=BeatPredicateType.GM_MARKED)

        self._finish_mission(beat)

        self.assert_ended(beat)
        self.assert_legend()

    def test_a_mission_ends_on_a_covenants_beat(self) -> None:
        beat = self._beat()

        self._finish_mission(beat)

        self.assert_ended(beat)

    # -- contributions ----------------------------------------------------

    def test_the_last_contribution_ends_a_world_storys_beat(self) -> None:
        episode = self._world_episode()
        StoryParticipationFactory(story=episode.chapter.story, character=self.ysmay.sheet_data)
        beat = self._beat(
            episode=episode, predicate_type=BeatPredicateType.AGGREGATE_THRESHOLD, required_points=3
        )

        with self.captureOnCommitCallbacks(execute=True):
            response = self.api(self.account_of(self.ysmay)).post(
                f"/api/beats/{beat.pk}/contribute/",
                {"character_sheet": self.ysmay.pk, "points": 3},
                format="json",
            )

        self.assertEqual(response.status_code, 201, response.content)
        self.assert_ended(beat)
        self.assert_legend()

    # -- two faces at one table -------------------------------------------

    def test_a_member_with_two_faces_at_the_table_is_credited_once(self) -> None:
        second = PersonaFactory(
            character_sheet=self.ysmay.sheet_data,
            name="The Grey Lady",
            persona_type=PersonaType.ESTABLISHED,
        )
        join_table(self.table, second)
        beat = self._beat(predicate_type=BeatPredicateType.GM_MARKED)
        castellan = CharacterSheetFactory()
        StakeResolutionFactory(
            stake=StakeFactory(
                beat=beat, subject_kind=StakeSubjectKind.NPC_FATE, subject_sheet=castellan
            ),
            column=StakeResolutionColumn.WIN,
            npc_regard_delta=5,
        )

        told = self.telnet(self.ravenna, f"story mark {beat.pk}=success danger=high")

        self.assertIn("Beat marked Success.", told)
        regard = NpcRegard.objects.filter(holder_persona=castellan.primary_persona)
        self.assertEqual(sorted(row.target_persona.name for row in regard), ["Hobb", "Ysmay"])
        self.assert_legend("Ysmay", "Hobb")

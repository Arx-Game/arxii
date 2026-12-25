"""Journeys for the Legend rework (#4599): a table earns Legend across a story, and a GM
declares danger afterwards.

Each sends what the GM's web client sends (the beat ``mark`` action) and reads the deeds
back from the Legend API a player reads them by. The expected numbers are worked out by
hand from the placeholder sizes in the maintainer's rules, never read from the code:

- Danger: Extreme pays 1500, High 250 (the ``RISK_LEGEND_AWARDS`` table).
- Worth: a held stake counts its scope size times its severity size. Dire is 68% and
  Local scope is 50%, so one held Dire stake at Local scope is 34% of the danger.
- Stage: a beat pays 10% of that, the story end pays all of it. A fight of the usual
  size is 100%.
- A notable foe pays the danger times 8% once wounded.
"""

from __future__ import annotations

from django.test import override_settings, tag

from integration_tests.harness import JourneyCase
from world.battles.constants import BattleOutcome, BattleSideRole
from world.battles.factories import BattleFactory, BattleParticipantFactory, BattleSideFactory
from world.battles.models import BattleOutcomeMapping
from world.battles.services import conclude_battle
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.constants import EncounterOutcome, OpponentTier, ParticipantStatus
from world.combat.factories import (
    BossFightScenarioFactory,
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    wire_flee_config,
)
from world.combat.models import CombatEncounter, CombatOpponent, CombatParticipant
from world.combat.services import complete_encounter, resolve_round
from world.combat.services.declarations.declaration_phase import begin_declaration_phase
from world.combat.test_helpers import seed_damage_levels
from world.fatigue.constants import EffortLevel
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, seed_default_gm_level_caps
from world.magic.models import CharacterTechnique
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.seeds.checks import seed_check_resolution_tables
from world.societies.constants import ImpactTier, RenownRisk, StakeSeverity
from world.stories.constants import (
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
    StoryOwner,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    EpisodeSceneFactory,
    GroupStoryProgressFactory,
    StakeFactory,
    StakeResolutionFactory,
    StoryFactory,
    StoryProgressFactory,
    TransitionFactory,
)
from world.stories.models import StakeContractActivation
from world.stories.services.beats import evaluate_auto_beats
from world.traits.models import CheckOutcome

PARTY_LEVEL = 3
BIG_LEVEL = 12
# One held Dire stake at Local scope: 68% x 50% of an Extreme danger of 1500 = 510.
STORY_END_PER_BEAT = 510
# A beat pays 10% of that.
BEAT_SHARE = 51
# A wounded notable foe pays 8% of Extreme.
WOUNDED_FOE = 120


def _leveled(name: str, level: int, room):
    """A played character with a class level, so a deed can stamp a station."""
    character = JourneyCase.make_player(name, room=room)
    CharacterClassLevelFactory(
        character=character.sheet_data, character_class=CharacterClassFactory(), level=level
    )
    character.sheet_data.invalidate_class_level_cache()
    return character


class _Village(JourneyCase):
    """A GM runs the staked village story for a table of players."""

    def setUp(self) -> None:
        super().setUp()
        seed_default_gm_level_caps()
        self.hall = self.make_room("The Village Hall")

    def _gm(self, name: str, level: str):
        gm = self.make_player(name, room=self.hall)
        profile = GMProfileFactory(account=gm.db_account, level=level)
        return gm, GMTableFactory(gm=profile, name=f"{name}'s Table")

    def _deeds_of(self, viewer, character):
        """The deeds a player reads for a character off the Legend API, newest first."""
        response = self.api(self.account_of(viewer)).get(
            "/api/societies/deeds/", {"persona": character.sheet_data.primary_persona.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.data["results"]

    def _staked_beat(  # noqa: PLR0913 - the beat's shape is the test's point
        self,
        episode,
        sheets,
        *,
        risk=RenownRisk.EXTREME,
        scope=ImpactTier.LOCAL,
        severity=StakeSeverity.DIRE,
        predicate_type=BeatPredicateType.GM_MARKED,
        **beat_fields,
    ):
        """A beat that locked a contract at ``risk`` holding one stake (GM-marked unless told)."""
        beat = BeatFactory(
            episode=episode,
            predicate_type=predicate_type,
            risk=risk,
            target_level=PARTY_LEVEL,
            outcome=BeatOutcome.UNSATISFIED,
            **beat_fields,
        )
        stake = StakeFactory(beat=beat, severity=severity, scope=scope)
        StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WIN)
        StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.LOSS)
        activation = StakeContractActivation.objects.create(
            beat=beat,
            party_average_level=PARTY_LEVEL,
            declared_target_level=PARTY_LEVEL,
            declared_risk=risk,
            effective_risk=risk,
            is_ready=True,
        )
        activation.participant_sheets.add(*sheets)
        return beat

    def _village_story(self, table, players):
        """Two episodes, the second the ending, each with one staked beat."""
        story = StoryFactory(
            title=f"The Village of {table.name}",
            owner=StoryOwner.GROUP,
            primary_table=table,
        )
        chapter = ChapterFactory(story=story, order=1, is_active=True)
        first = EpisodeFactory(chapter=chapter, order=1, is_active=True)
        last = EpisodeFactory(chapter=chapter, order=2, is_ending=True)
        TransitionFactory(source_episode=first, target_episode=last)
        sheets = [player.sheet_data for player in players]
        progress = GroupStoryProgressFactory(story=story, gm_table=table, current_episode=first)
        return (
            progress,
            self._staked_beat(first, sheets),
            self._staked_beat(last, sheets),
        )

    def _mark(self, gm, progress, beat, players, **extra):
        return self.api(self.account_of(gm)).post(
            f"/api/beats/{beat.pk}/mark/",
            {
                "outcome": BeatOutcome.SUCCESS,
                "progress_id": progress.pk,
                "participants": [p.sheet_data.primary_persona.pk for p in players],
                **extra,
            },
            format="json",
        )


class EarningLegendAcrossAStory(_Village):
    def test_a_table_earns_a_beat_a_foe_and_the_story_end(self) -> None:
        ravenna, table = self._gm("Ravenna", GMLevel.EXPERIENCED)
        ysmay = _leveled("Ysmay", PARTY_LEVEL, self.hall)
        hobb = _leveled("Hobb", PARTY_LEVEL, self.hall)
        brenna = _leveled("Brenna", BIG_LEVEL, self.hall)
        table_players = [ysmay, hobb, brenna]
        progress, first_beat, last_beat = self._village_story(table, table_players)

        # The first beat ends: the two level 3 characters earn the beat share. Brenna,
        # level 12, was never in danger from a level 3 threat, so she earns nothing.
        response = self._mark(ravenna, progress, first_beat, table_players)
        self.assertEqual(response.status_code, 201, response.content)
        for hero in (ysmay, hobb):
            (deed,) = self._deeds_of(ysmay, hero)
            self.assertEqual(deed["base_value"], BEAT_SHARE)
        self.assertEqual(self._deeds_of(ysmay, brenna), [])

        # A boss at the party's level fights the two of them and ends wounded: everyone
        # in the clash earns one deed for it, however the blows landed.
        encounter = CombatEncounterFactory(risk_level="extreme")
        boss = CombatOpponentFactory(
            encounter=encounter, tier=OpponentTier.BOSS, level=PARTY_LEVEL, health=30
        )
        boss.max_health = 100
        boss.save(update_fields=["max_health"])
        for hero in (ysmay, hobb):
            CombatParticipantFactory(encounter=encounter, character_sheet=hero.sheet_data)
        complete_encounter(encounter, outcome=EncounterOutcome.VICTORY)
        for hero in (ysmay, hobb):
            values = sorted(deed["base_value"] for deed in self._deeds_of(ysmay, hero))
            self.assertEqual(values, sorted([BEAT_SHARE, WOUNDED_FOE]))

        # The final beat of the ending episode pays the story end once, for both staked
        # beats the table held, on top of that beat's own share.
        response = self._mark(ravenna, progress, last_beat, table_players)
        self.assertEqual(response.status_code, 201, response.content)
        for hero in (ysmay, hobb):
            values = sorted(deed["base_value"] for deed in self._deeds_of(ysmay, hero))
            self.assertEqual(
                values,
                sorted([BEAT_SHARE, WOUNDED_FOE, BEAT_SHARE, 2 * STORY_END_PER_BEAT]),
            )
        self.assertEqual(self._deeds_of(ysmay, brenna), [])

        # A second table's own run of the same shape pays its own story end, once.
        petra, other_table = self._gm("Petra", GMLevel.EXPERIENCED)
        lowen = _leveled("Lowen", PARTY_LEVEL, self.hall)
        other_progress, other_first, other_last = self._village_story(other_table, [lowen])
        self._mark(petra, other_progress, other_first, [lowen])
        self._mark(petra, other_progress, other_last, [lowen])
        values = sorted(deed["base_value"] for deed in self._deeds_of(lowen, lowen))
        self.assertEqual(values, sorted([BEAT_SHARE, BEAT_SHARE, 2 * STORY_END_PER_BEAT]))
        self.assertEqual(len(self._deeds_of(lowen, lowen)), 3)


class DeclaringDangerAfterwards(_Village):
    def test_a_gm_declares_danger_nobody_wrote_down(self) -> None:
        gm, table = self._gm("Marta", GMLevel.GM)  # may author up to High
        ysmay = _leveled("Ysmay", PARTY_LEVEL, self.hall)
        story = StoryFactory(
            title="A Quiet Errand",
            owner=StoryOwner.CHARACTER,
            character_sheet=ysmay.sheet_data,
            primary_table=table,
        )
        chapter = ChapterFactory(story=story, order=1, is_active=True)
        episode = EpisodeFactory(chapter=chapter, order=1, is_active=True)
        progress = StoryProgressFactory(
            story=story, character_sheet=ysmay.sheet_data, current_episode=episode
        )
        quiet = BeatFactory(
            episode=episode,
            predicate_type=BeatPredicateType.GM_MARKED,
            target_level=PARTY_LEVEL,
            outcome=BeatOutcome.UNSATISFIED,
        )
        tense = BeatFactory(
            episode=episode,
            predicate_type=BeatPredicateType.GM_MARKED,
            target_level=PARTY_LEVEL,
            outcome=BeatOutcome.UNSATISFIED,
        )
        client = self.api(self.account_of(gm))

        # A beat with no written danger and none declared pays nothing.
        client.post(
            f"/api/beats/{quiet.pk}/mark/",
            {"outcome": BeatOutcome.SUCCESS, "progress_id": progress.pk},
            format="json",
        )
        self.assertEqual(self._deeds_of(ysmay, ysmay), [])

        # Danger above what her level may write is refused, and nothing is marked.
        refused = client.post(
            f"/api/beats/{tense.pk}/mark/",
            {
                "outcome": BeatOutcome.SUCCESS,
                "progress_id": progress.pk,
                "danger_declared_after": RenownRisk.EXTREME,
            },
            format="json",
        )
        self.assertEqual(refused.status_code, 400)
        tense.refresh_from_db()
        self.assertEqual(tense.outcome, BeatOutcome.UNSATISFIED)

        # Declared at High, it pays at Personal scope: 250 x 12% (Personal) x 10% (beat share).
        accepted = client.post(
            f"/api/beats/{tense.pk}/mark/",
            {
                "outcome": BeatOutcome.SUCCESS,
                "progress_id": progress.pk,
                "danger_declared_after": RenownRisk.HIGH,
            },
            format="json",
        )
        self.assertEqual(accepted.status_code, 201, accepted.content)
        (deed,) = self._deeds_of(ysmay, ysmay)
        self.assertEqual(deed["base_value"], 3)

        # The story log shows the declared danger to the GM.
        log = client.get(f"/api/stories/{story.pk}/log/")
        self.assertEqual(log.status_code, 200, log.content)
        declared = [
            entry.get("danger_declared_after")
            for entry in log.data["entries"]
            if entry.get("beat_id") == tense.pk
        ]
        self.assertEqual(declared, [RenownRisk.HIGH])

    @tag("regression")
    def test_a_gm_declares_danger_from_the_telnet_line(self) -> None:
        """Regression for #4599. Telnet `story mark` could not declare danger; now it can."""
        gm, table = self._gm("Marta", GMLevel.GM)  # may write down danger up to High
        ysmay = _leveled("Ysmay", PARTY_LEVEL, self.hall)
        story = StoryFactory(
            title="A Quiet Errand",
            owner=StoryOwner.CHARACTER,
            character_sheet=ysmay.sheet_data,
            primary_table=table,
        )
        episode = EpisodeFactory(
            chapter=ChapterFactory(story=story, order=1, is_active=True), order=1, is_active=True
        )
        StoryProgressFactory(story=story, character_sheet=ysmay.sheet_data, current_episode=episode)
        tense = BeatFactory(
            episode=episode,
            predicate_type=BeatPredicateType.GM_MARKED,
            target_level=PARTY_LEVEL,
            outcome=BeatOutcome.UNSATISFIED,
        )

        # A danger above her level is refused with the levels she may use, and nothing is marked.
        told = self.telnet(
            gm, f"story mark {tense.pk}=success danger=extreme notes=The bridge gives way"
        )
        self.assertIn("A GM's level does not permit danger above high", told)
        self.assertIn("Danger up to high is allowed.", told)
        tense.refresh_from_db()
        self.assertEqual(tense.outcome, BeatOutcome.UNSATISFIED)

        # A level the game does not know is named back with the ones it does.
        told = self.telnet(gm, f"story mark {tense.pk}=success danger=dire")
        self.assertIn("'danger' must be one of: none, low, moderate, high, extreme.", told)

        # Declared at High it pays what the web pays: 250 x 12% (Personal) x 10% (beat share).
        self.telnet(gm, f"story mark {tense.pk}=success danger=high notes=The bridge gives way")
        tense.refresh_from_db()
        self.assertEqual(tense.outcome, BeatOutcome.SUCCESS)
        (deed,) = self._deeds_of(ysmay, ysmay)
        self.assertEqual(deed["base_value"], 3)


class AnEncountersRiskIsCappedByTheGMLevel(_Village):
    """The risk a scene GM sets prices what the fight pays, so it stops where the GM's level
    does, the same as the danger a GM declares (a GM may write danger up to High)."""

    @tag("regression")
    def test_a_scene_gm_cannot_set_a_risk_above_the_level(self) -> None:
        """Regression for #4599. An encounter's risk had no GM-level cap on either door."""

        marta, _table = self._gm("Marta", GMLevel.GM)
        scene = SceneFactory(room=self.hall)
        SceneParticipationFactory(scene=scene, account=self.account_of(marta), is_gm=True)
        encounter = CombatEncounterFactory(scene=scene, room=self.hall, risk_level="moderate")

        # Telnet: Extreme and Lethal (which pays as Extreme) are refused; High is set.
        for refused in ("extreme", "lethal"):
            told = self.telnet(marta, f"encounter risk {refused}")
            self.assertIn("A GM's level does not permit danger above high", told)
            encounter.refresh_from_db()
            self.assertEqual(encounter.risk_level, "moderate")
        self.telnet(marta, "encounter risk high")
        encounter.refresh_from_db()
        self.assertEqual(encounter.risk_level, "high")

        # The web's settings form is the same door: Extreme is a 400, Low is accepted.
        client = self.api(self.account_of(marta))
        url = f"/api/combat/{encounter.pk}/settings/"
        refused = client.patch(url, {"risk_level": "extreme"}, format="json")
        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(client.patch(url, {"risk_level": "low"}, format="json").status_code, 200)
        encounter.refresh_from_db()
        self.assertEqual(encounter.risk_level, "low")


class DangerAndScopeSetTheValue(_Village):
    """A lesser danger pays less, a wider scope pays more, and no class level pays nothing."""

    def _one_beat_for(self, gm, table, hero, *, risk, scope):
        """A one-beat story for ``hero`` whose stake would remove a character at ``scope``."""
        story = StoryFactory(
            title=f"A {risk} tale at {scope} scope",
            owner=StoryOwner.CHARACTER,
            character_sheet=hero.sheet_data,
            primary_table=table,
            scope=ImpactTier.REGIONAL,
        )
        episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=1, is_active=True))
        progress = StoryProgressFactory(
            story=story, character_sheet=hero.sheet_data, current_episode=episode
        )
        beat = self._staked_beat(
            episode,
            [hero.sheet_data],
            risk=risk,
            scope=scope,
            severity=StakeSeverity.REMOVAL,
        )
        response = self.api(self.account_of(gm)).post(
            f"/api/beats/{beat.pk}/mark/",
            {"outcome": BeatOutcome.SUCCESS, "progress_id": progress.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_danger_reach_and_station_set_what_a_beat_pays(self) -> None:
        gm, table = self._gm("Marta", GMLevel.SENIOR)
        # Every beat holds a removal (100%) and pays a beat's 10% share. By hand:
        #   Moderate (50) at City (100%):     50 x 1.00 x 0.1 = 5
        #   Moderate (50) at Regional (200%): 50 x 2.00 x 0.1 = 10
        #   Moderate (50) at Personal (12%):  50 x 0.12 x 0.1 = 0.6, which pays 1
        #   Low (10) at Regional (200%):      10 x 2.00 x 0.1 = 2
        cases = [
            ("Ysmay", RenownRisk.MODERATE, ImpactTier.CITY, 5),
            ("Hobb", RenownRisk.MODERATE, ImpactTier.REGIONAL, 10),
            ("Wren", RenownRisk.MODERATE, ImpactTier.PERSONAL, 1),
            ("Lowen", RenownRisk.LOW, ImpactTier.REGIONAL, 2),
        ]
        for name, risk, scope, expected in cases:
            with self.subTest(f"{risk} danger at {scope} scope"):
                hero = _leveled(name, PARTY_LEVEL, self.hall)
                self._one_beat_for(gm, table, hero, risk=risk, scope=scope)
                (deed,) = self._deeds_of(hero, hero)
                self.assertEqual(deed["base_value"], expected)

        with self.subTest("a character with no class level earns nothing"):
            drifter = self.make_player("Drifter", room=self.hall)
            self._one_beat_for(
                gm, table, drifter, risk=RenownRisk.EXTREME, scope=ImpactTier.REGIONAL
            )
            self.assertEqual(self._deeds_of(drifter, drifter), [])


class EveryWayAStoryEndsPays(_Village):
    """A story ends by its final beat or by the complete-story button, and a beat is done by a
    marked outcome, an aggregate crossing or an auto-evaluated predicate. All of them pay the
    same: the beat's share, and the story end once."""

    @tag("regression")
    def test_the_complete_story_button_pays_the_story_end_once(self) -> None:
        """Regression for #4599. The complete-story button paid no story end."""

        ravenna, table = self._gm("Ravenna", GMLevel.EXPERIENCED)
        ysmay = _leveled("Ysmay", PARTY_LEVEL, self.hall)
        hobb = _leveled("Hobb", PARTY_LEVEL, self.hall)
        players = [ysmay, hobb]
        progress, first_beat, _last_beat = self._village_story(table, players)
        self._mark(ravenna, progress, first_beat, players)

        # The Lead GM ends the story by hand, with the final beat still open. The table
        # earned one staked beat, so the story end is one beat's 510, once.
        client = self.api(self.account_of(ravenna))
        self.assertEqual(
            client.post(f"/api/stories/{progress.story.pk}/complete/").status_code, 200
        )
        for hero in players:
            values = sorted(deed["base_value"] for deed in self._deeds_of(ysmay, hero))
            self.assertEqual(values, sorted([BEAT_SHARE, STORY_END_PER_BEAT]))

        # Pressing the button again pays nothing more.
        self.assertEqual(
            client.post(f"/api/stories/{progress.story.pk}/complete/").status_code, 200
        )
        self.assertEqual(len(self._deeds_of(ysmay, ysmay)), 2)

    @tag("regression")
    def test_an_aggregate_crossing_pays_a_share_and_counts_at_the_story_end(self) -> None:
        """Regression for #4599. An aggregate crossing paid no beat share and was not counted."""

        ravenna, table = self._gm("Ravenna", GMLevel.EXPERIENCED)
        ysmay = _leveled("Ysmay", PARTY_LEVEL, self.hall)
        hobb = _leveled("Hobb", PARTY_LEVEL, self.hall)
        players = [ysmay, hobb]
        story = StoryFactory(title="Raising the Wall", owner=StoryOwner.GROUP, primary_table=table)
        chapter = ChapterFactory(story=story, order=1, is_active=True)
        first = EpisodeFactory(chapter=chapter, order=1, is_active=True)
        last = EpisodeFactory(chapter=chapter, order=2, is_ending=True)
        TransitionFactory(source_episode=first, target_episode=last)
        sheets = [player.sheet_data for player in players]
        progress = GroupStoryProgressFactory(story=story, gm_table=table, current_episode=first)
        aggregate = self._staked_beat(
            first,
            sheets,
            predicate_type=BeatPredicateType.AGGREGATE_THRESHOLD,
            required_points=4,
        )
        final = self._staked_beat(last, sheets)

        # Each player adds two points; the second contribution crosses the threshold.
        for player in players:
            response = self.api(self.account_of(player)).post(
                f"/api/beats/{aggregate.pk}/contribute/",
                {"character_sheet": player.sheet_data.pk, "points": 2},
                format="json",
            )
            self.assertEqual(response.status_code, 201, response.content)
        aggregate.refresh_from_db()
        self.assertEqual(aggregate.outcome, BeatOutcome.SUCCESS)
        for hero in players:
            self.assertEqual([d["base_value"] for d in self._deeds_of(ysmay, hero)], [BEAT_SHARE])

        # The ending beat pays its own share, and the story end adds up both staked beats.
        self._mark(ravenna, progress, final, players)
        for hero in players:
            values = sorted(deed["base_value"] for deed in self._deeds_of(ysmay, hero))
            self.assertEqual(values, sorted([BEAT_SHARE, BEAT_SHARE, 2 * STORY_END_PER_BEAT]))

    @tag("regression")
    def test_an_auto_evaluated_beat_pays_a_share_and_ends_the_story(self) -> None:
        """Regression for #4599. An auto-evaluated beat paid nothing and never ended the story."""

        _ravenna, table = self._gm("Ravenna", GMLevel.EXPERIENCED)
        ysmay = _leveled("Ysmay", PARTY_LEVEL, self.hall)
        story = StoryFactory(
            title="A Level Earned",
            owner=StoryOwner.CHARACTER,
            character_sheet=ysmay.sheet_data,
            primary_table=table,
        )
        episode = EpisodeFactory(
            chapter=ChapterFactory(story=story, order=1, is_active=True),
            order=1,
            is_active=True,
            is_ending=True,
        )
        progress = StoryProgressFactory(
            story=story, character_sheet=ysmay.sheet_data, current_episode=episode
        )
        self._staked_beat(
            episode,
            [ysmay.sheet_data],
            predicate_type=BeatPredicateType.CHARACTER_LEVEL_AT_LEAST,
            required_level=PARTY_LEVEL,
        )

        # The world sees her reach the level the beat asked for; nobody marks anything.
        evaluate_auto_beats(progress)

        values = sorted(deed["base_value"] for deed in self._deeds_of(ysmay, ysmay))
        self.assertEqual(values, sorted([BEAT_SHARE, STORY_END_PER_BEAT]))


class ABattleOverAStakedBeatPaysOnce(_Village):
    @tag("regression")
    def test_the_battle_pays_its_beat_once_at_battle_size(self) -> None:
        """Regression for #4599. A battle routed to a staked beat paid it twice."""

        _ravenna, table = self._gm("Ravenna", GMLevel.EXPERIENCED)
        ysmay = _leveled("Ysmay", PARTY_LEVEL, self.hall)
        story = StoryFactory(
            title="The Salt Marsh",
            owner=StoryOwner.CHARACTER,
            character_sheet=ysmay.sheet_data,
            primary_table=table,
        )
        episode = EpisodeFactory(chapter=ChapterFactory(story=story, order=1, is_active=True))
        StoryProgressFactory(story=story, character_sheet=ysmay.sheet_data, current_episode=episode)
        beat = self._staked_beat(
            episode, [ysmay.sheet_data], predicate_type=BeatPredicateType.OUTCOME_TIER
        )
        battle = BattleFactory(name="Siege of the Salt Marsh", story_beat=beat)
        EpisodeSceneFactory(episode=episode, scene=battle.scene)
        side = BattleSideFactory(battle=battle, role=BattleSideRole.ATTACKER)
        BattleParticipantFactory(battle=battle, side=side, character_sheet=ysmay.sheet_data)
        BattleOutcomeMapping.objects.create(
            outcome=BattleOutcome.ATTACKER_DECISIVE,
            check_outcome=CheckOutcome.objects.create(name="Battle Victory", success_level=5),
        )

        conclude_battle(battle=battle, outcome=BattleOutcome.ATTACKER_DECISIVE)

        # One deed, at the size of a battle: 1500 x 34% held x 10% a beat x 200% a battle.
        # The routed beat's own share (51) is not paid on top of it.
        self.assertEqual([d["base_value"] for d in self._deeds_of(ysmay, ysmay)], [102])


class ANotableFoeSeenThroughRealRounds(_Village):
    """A party of three fights a boss at their level over real rounds, and one flees early.

    By the maintainer's rules (23 to 25) the foe's deed goes to everyone in the clash, sized
    by the best the party reached: the boss ended below full health, so wounded, 8% of an
    Extreme 1500 danger. The rule names no exception for a character who left the fight, so
    she earns the same deed as the two who stayed.
    """

    def _scenario(self):
        seed_check_resolution_tables()
        seed_damage_levels()
        players = [_leveled(name, PARTY_LEVEL, self.hall) for name in ("Ysmay", "Hobb", "Brenna")]
        scenario = BossFightScenarioFactory.create_full(
            sheets=[p.sheet_data for p in players], room=self.hall
        )
        encounter = scenario.encounter
        # A GM runs the scene, so the test opens and resolves each round itself (#5753).
        SceneParticipationFactory(
            scene=encounter.scene,
            account=self.account_of(self.make_player("Marta", room=self.hall)),
            is_gm=True,
        )
        encounter.risk_level = "extreme"
        encounter.save(update_fields=["risk_level"])
        boss = scenario.opponent
        boss.level = PARTY_LEVEL
        boss.save(update_fields=["level"])
        return players, encounter.pk, boss.pk

    def _strike(self, player, boss_pk: int) -> None:
        """The player declares her first known technique at the boss, as the web client does."""
        technique = CharacterTechnique.objects.filter(character=player.sheet_data).first().technique
        response = self.api(self.account_of(player)).post(
            f"/api/actions/characters/{player.pk}/dispatch/",
            {
                "ref": {
                    "backend": "combat",
                    "technique_id": technique.pk,
                    "action_slot": "focused",
                },
                "kwargs": {
                    "effort_level": EffortLevel.MEDIUM,
                    "focused_opponent_target_id": boss_pk,
                },
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def _round(self, encounter_pk: int) -> None:
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(CombatEncounter.objects.get(pk=encounter_pk))

    def _fight_and_flee(self, players, encounter_pk: int, foe_pk: int) -> None:
        """Round 1: two strike the foe and the third runs. Round 2: the other two run too."""
        ysmay, hobb, brenna = players
        with override_settings(SEED_SAMPLE_CONTENT=True):
            wire_flee_config()
        begin_declaration_phase(CombatEncounter.objects.get(pk=encounter_pk))
        self._strike(ysmay, foe_pk)
        self._strike(hobb, foe_pk)
        self.assertTrue(self.web(brenna, "combat_flee").detail.success)
        self._round(encounter_pk)
        self.assertEqual(
            CombatParticipant.objects.get(
                encounter_id=encounter_pk, character_sheet=brenna.sheet_data
            ).status,
            ParticipantStatus.FLED,
        )
        foe = CombatOpponent.objects.get(pk=foe_pk)
        self.assertLess(foe.health, foe.max_health)
        self.assertFalse(CombatEncounter.objects.get(pk=encounter_pk).completed_at)

        begin_declaration_phase(CombatEncounter.objects.get(pk=encounter_pk))
        self.assertTrue(self.web(ysmay, "combat_flee").detail.success)
        self.assertTrue(self.web(hobb, "combat_flee").detail.success)
        self._round(encounter_pk)
        encounter = CombatEncounter.objects.get(pk=encounter_pk)
        self.assertEqual(encounter.outcome, EncounterOutcome.FLED)

    def test_everyone_in_the_clash_gets_the_deed_even_one_who_fled_early(self) -> None:
        players, encounter_pk, boss_pk = self._scenario()
        self._fight_and_flee(players, encounter_pk, boss_pk)

        # One deed each, the same for all three, the one who left in round 1 included.
        for hero in players:
            self.assertEqual(
                [d["base_value"] for d in self._deeds_of(players[0], hero)], [WOUNDED_FOE]
            )

    def test_a_mook_fought_the_same_way_pays_no_foe_deed(self) -> None:
        """The same fight against a mook: wounded, the party runs, and nobody earns a deed."""
        players, encounter_pk, mook_pk = self._scenario()
        mook = CombatOpponent.objects.get(pk=mook_pk)
        mook.tier = OpponentTier.MOOK
        mook.save(update_fields=["tier"])
        self._fight_and_flee(players, encounter_pk, mook_pk)

        for hero in players:
            self.assertEqual(self._deeds_of(players[0], hero), [])

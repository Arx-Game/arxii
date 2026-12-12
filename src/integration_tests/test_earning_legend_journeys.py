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

from integration_tests.harness import JourneyCase
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.constants import EncounterOutcome, OpponentTier
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.services import complete_encounter
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory, seed_default_gm_level_caps
from world.societies.constants import ImpactTier, RenownRisk, StakeSeverity
from world.stories.constants import (
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
    StoryScope,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    GroupStoryProgressFactory,
    StakeFactory,
    StakeResolutionFactory,
    StoryFactory,
    StoryProgressFactory,
    TransitionFactory,
)
from world.stories.models import StakeContractActivation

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

    def _staked_beat(
        self,
        episode,
        sheets,
        *,
        risk=RenownRisk.EXTREME,
        scope=ImpactTier.LOCAL,
        severity=StakeSeverity.DIRE,
    ):
        """A GM-marked beat that locked a contract at ``risk`` holding one stake."""
        beat = BeatFactory(
            episode=episode,
            predicate_type=BeatPredicateType.GM_MARKED,
            risk=risk,
            target_level=PARTY_LEVEL,
            outcome=BeatOutcome.UNSATISFIED,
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
            scope=StoryScope.GROUP,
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
            scope=StoryScope.CHARACTER,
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


class DangerAndReachSetTheValue(_Village):
    """A lesser danger pays less, a wider reach pays more, and no class level pays nothing."""

    def _one_beat_for(self, gm, table, hero, *, risk, scope):
        """A one-beat story for ``hero`` whose stake would remove a character at ``scope``."""
        story = StoryFactory(
            title=f"A {risk} tale at {scope} reach",
            scope=StoryScope.CHARACTER,
            character_sheet=hero.sheet_data,
            primary_table=table,
            impact_tier=ImpactTier.REGIONAL,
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
        #   Moderate (50) at Family (25%):    50 x 0.25 x 0.1 = 1.25, which pays 1
        #   Low (10) at Regional (200%):      10 x 2.00 x 0.1 = 2
        cases = [
            ("Ysmay", RenownRisk.MODERATE, ImpactTier.CITY, 5),
            ("Hobb", RenownRisk.MODERATE, ImpactTier.REGIONAL, 10),
            ("Wren", RenownRisk.MODERATE, ImpactTier.FAMILY, 1),
            ("Lowen", RenownRisk.LOW, ImpactTier.REGIONAL, 2),
        ]
        for name, risk, scope, expected in cases:
            with self.subTest(f"{risk} danger at {scope} reach"):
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

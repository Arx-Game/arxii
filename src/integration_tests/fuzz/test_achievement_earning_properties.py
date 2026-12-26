"""Fuzz: who earns an achievement, who gets the discovery, and what it pays (#5697).

The rules, from ``world/achievements/CLAUDE.md`` and the docstrings it points at:

- A requirement compares a character's count with its threshold: at least, exactly, or at
  most. Every requirement of an achievement must be met, an earlier achievement in the chain
  must be held first, and an inactive achievement is never earned.
- Only a character a regular player plays right now earns anything (#3024). A count still
  grows for everyone else, and is judged once a player takes the character up.
- The first moment anyone earns an achievement makes its one Discovery. Everybody who crossed
  in that same moment shares the credit, and nobody who earns it later does (#3055, #3075).
  Which of them sits in the primary slot means nothing (#3319), so only the set is read here.
- Rewards are paid once, on earning. An unusable rank on a distinction reward advances one
  step instead of failing (#2037).
- A deed is titled when its worth reaches the threshold of the level it was earned at
  (#3466).
- Content a character can start play with never fires the first-discovery ceremony, and
  nothing fires it for a character no regular player plays (#2899, #3024).
"""

from __future__ import annotations

import itertools

from django.test import SimpleTestCase, TestCase
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.achievements.constants import AccessChangeSource, ComparisonType, RewardType
from world.achievements.discovery import announce_access_change
from world.achievements.factories import (
    AchievementFactory,
    AchievementRewardFactory,
    AchievementStatRequirementFactory,
    RewardDefinitionFactory,
    StatDefinitionFactory,
    StatTrackerFactory,
)
from world.achievements.models import (
    Achievement,
    AchievementStatRequirement,
    CharacterAchievement,
    Discovery,
    PersonaTitle,
    StatDefinition,
    StatTracker,
)
from world.achievements.services import (
    get_stat,
    grant_achievement,
    increment_stat,
    increment_stat_for_group,
    maybe_grant_deed_title,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.codex.factories import BeginningsCodexGrantFactory, CodexEntryFactory
from world.conditions.factories import CapabilityTypeFactory
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import CharacterDistinction
from world.distinctions.types import DistinctionOrigin
from world.magic.factories import PathGiftGrantFactory, TechniqueFactory
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import CharacterModifier
from world.mechanics.services import get_modifier_total
from world.narrative.constants import NarrativeCategory
from world.narrative.models import NarrativeMessageDelivery
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
    grant_test_tenure,
)
from world.societies.factories import LegendEntryFactory, LegendLevelCalibrationFactory

# Who plays a character: a regular player, a member of staff, nobody though the roster lists
# it, or nobody at all (an NPC).
PLAYED = "player"
BY_STAFF = "staff"
ON_THE_ROSTER = "listed"
NPC = "npc"
standings = st.sampled_from([PLAYED, BY_STAFF, ON_THE_ROSTER, NPC])

PARTY = 3
THRESHOLD = 10


def _set_standing(sheet: CharacterSheet, standing: str) -> None:
    if standing == PLAYED:
        grant_test_tenure(sheet)
    elif standing == BY_STAFF:
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=sheet),
            player_data=PlayerDataFactory(account=AccountFactory(is_staff=True)),
            end_date=None,
        )
    elif standing == ON_THE_ROSTER:
        RosterEntryFactory(character_sheet=sheet)


def _credited(achievement: Achievement) -> list[int]:
    """The characters credited with the discovery: the primary tenure, then the shared ones."""
    discovery = Discovery.objects.get(achievement=achievement)
    tenures = [discovery.discovered_by_tenure, *discovery.shared_with_tenures.all()]
    return [tenure.roster_entry.character_sheet_id for tenure in tenures]


class RequirementRules(SimpleTestCase):
    def test_a_requirement_compares_as_its_name_says(self) -> None:
        """One below the threshold, on it, and one above it."""
        for comparison, met in (
            (ComparisonType.GTE, (False, True, True)),
            (ComparisonType.EQ, (False, True, False)),
            (ComparisonType.LTE, (True, True, False)),
        ):
            for threshold in (10, 0, -4):
                requirement = AchievementStatRequirement(threshold=threshold, comparison=comparison)
                with self.subTest(comparison=comparison, threshold=threshold):
                    counts = (threshold - 1, threshold, threshold + 1)
                    self.assertEqual(tuple(requirement.is_met(count) for count in counts), met)


class EarningProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        stat = StatDefinitionFactory(key="group.wins", name="Wins")
        other = StatDefinitionFactory(key="group.quests", name="Quests")
        first = AchievementFactory(name="First Tier", slug="first-tier")
        AchievementStatRequirementFactory(achievement=first, stat=stat, threshold=THRESHOLD)
        # The chain: held only by someone who holds the first tier, and named so that it is
        # read before it. Its own bar is lower, so only the chain can keep it back.
        second = AchievementFactory(name="A Second Tier", slug="second-tier", prerequisite=first)
        AchievementStatRequirementFactory(achievement=second, stat=stat, threshold=1)
        # Two requirements, one on a count nobody here has.
        both = AchievementFactory(name="Both", slug="both")
        AchievementStatRequirementFactory(achievement=both, stat=stat, threshold=1)
        AchievementStatRequirementFactory(achievement=both, stat=other, threshold=1)
        retired = AchievementFactory(name="Retired", slug="retired", is_active=False)
        AchievementStatRequirementFactory(achievement=retired, stat=stat, threshold=1)
        cls.stat_pk = stat.pk
        cls.sheet_pks = [CharacterSheetFactory().pk for _ in range(PARTY)]
        flush_cache()

    def _scene(self) -> tuple[StatDefinition, list[CharacterSheet]]:
        flush_cache()
        sheets = [CharacterSheet.objects.get(pk=pk) for pk in self.sheet_pks]
        return StatDefinition.objects.get(pk=self.stat_pk), sheets

    def _held(self, slug: str) -> set[int]:
        rows = CharacterAchievement.objects.filter(achievement__slug=slug)
        return set(rows.values_list("character_sheet_id", flat=True))

    def _win(
        self, moment: list[CharacterSheet], stat: StatDefinition, amount: int, count: dict[int, int]
    ) -> None:
        """Everyone in ``moment`` wins ``amount`` at once, through the call their number uses."""
        for sheet in moment:
            count[sheet.pk] += amount
        if len(moment) == 1:
            self.assertEqual(increment_stat(moment[0], stat, amount), count[moment[0].pk])
        else:
            increment_stat_for_group(moment, stat, amount=amount)

    def _assert_credit(self, slug: str, discoverers: set[int]) -> None:
        """One discovery, credited to ``discoverers``, and each earner on their own tenure."""
        first = Achievement.objects.get(slug=slug)
        self.assertEqual(
            Discovery.objects.filter(achievement=first).count(), 1 if discoverers else 0
        )
        if discoverers:
            self.assertCountEqual(_credited(first), discoverers)
        for row in CharacterAchievement.objects.filter(achievement=first):
            self.assertEqual(
                row.earned_by_tenure.roster_entry.character_sheet_id, row.character_sheet_id
            )
            self.assertEqual(row.is_discoverer(), row.character_sheet_id in discoverers)

    @given(
        party=st.lists(
            st.tuples(standings, st.integers(0, THRESHOLD + 2)), min_size=PARTY, max_size=PARTY
        ),
        rounds=st.lists(st.integers(1, 4), min_size=1, max_size=3),
        taken_up=st.booleans(),
        together=st.booleans(),
    )
    # Two cross together, the third is one short and crosses alone a moment later.
    @example(
        party=[(PLAYED, 9), (PLAYED, 9), (PLAYED, 8)], rounds=[1, 1], taken_up=False, together=True
    )
    # An NPC past the threshold earns nothing until a player takes it up.
    @example(
        party=[(NPC, 12), (BY_STAFF, 12), (PLAYED, 0)], rounds=[1, 1], taken_up=True, together=True
    )
    # The same party, each counted a moment apart: only the first of them discovers it.
    @example(
        party=[(PLAYED, 9), (PLAYED, 9), (PLAYED, 8)], rounds=[1, 1], taken_up=False, together=False
    )
    @settings(max_examples=30, deadline=None)
    def test_a_party_earns_shares_and_chains(
        self, party: list[tuple[str, int]], rounds: list[int], taken_up: bool, together: bool
    ) -> None:
        flush_cache()
        stat = StatDefinition.objects.get(pk=self.stat_pk)
        never_counted = StatDefinition.objects.get(key="group.quests")
        sheets = [CharacterSheet.objects.get(pk=pk) for pk in self.sheet_pks]
        plays = {}
        count = {}
        for sheet, (standing, start) in zip(sheets, party, strict=True):
            sheet.stats.increment(stat, start, check_achievements=False)
            _set_standing(sheet, standing)
            plays[sheet.pk] = standing == PLAYED
            count[sheet.pk] = start

        earned: set[int] = set()
        discoverers: set[int] = set()
        for number, amount in enumerate(rounds):
            if number == 1 and taken_up and party[0][0] == NPC:
                grant_test_tenure(sheets[0])
                plays[sheets[0].pk] = True
            for moment in [sheets] if together else [[sheet] for sheet in sheets]:
                self._win(moment, stat, amount, count)
                now = {
                    sheet.pk for sheet in moment if plays[sheet.pk] and count[sheet.pk] >= THRESHOLD
                }
                discoverers = discoverers if earned else now
                earned |= now

        for sheet in sheets:
            self.assertEqual(get_stat(sheet, stat), count[sheet.pk])
            self.assertEqual(get_stat(sheet, never_counted), 0)
        self.assertEqual(self._held("first-tier"), earned)
        self.assertEqual(self._held("second-tier"), earned)
        self.assertEqual(self._held("both"), set())
        self.assertEqual(self._held("retired"), set())
        self._assert_credit("first-tier", discoverers)
        self._assert_credit("second-tier", discoverers)

    def test_a_count_starts_at_nothing_and_is_handed_back_as_it_grows(self) -> None:
        _, (fresh, old_hand, partner) = self._scene()
        quests = StatDefinition.objects.get(key="group.quests")
        StatTrackerFactory(character_sheet=old_hand, stat=quests, value=5)

        self.assertEqual(get_stat(fresh, quests), 0)
        self.assertEqual(get_stat(old_hand, quests), 5)

        # The first thing counted starts the count, and a larger amount adds to an old one.
        self.assertEqual(increment_stat(fresh, quests), 1)
        self.assertEqual(increment_stat(old_hand, quests, amount=3), 8)
        kept = StatTracker.objects.filter(stat=quests).values_list("character_sheet_id", "value")
        self.assertEqual(dict(kept), {fresh.pk: 1, old_hand.pk: 8})

        # Counted together, each of them gains the whole amount.
        increment_stat_for_group([fresh, partner], quests, amount=3)
        self.assertEqual([get_stat(sheet, quests) for sheet in (fresh, partner)], [4, 3])

    def test_an_achievement_is_earned_once_at_its_threshold(self) -> None:
        wins, (sheet, *_) = self._scene()
        grant_test_tenure(sheet)
        held = CharacterAchievement.objects.filter(character_sheet=sheet)
        StatTrackerFactory(character_sheet=sheet, stat=wins, value=8)

        # One short of the first tier. The second asks for one win only, but follows the first.
        increment_stat(sheet, wins)
        self.assertFalse(held.exists())

        # On the threshold, both tiers arrive at once, and the retired one never does.
        increment_stat(sheet, wins)
        self.assertCountEqual(
            held.values_list("achievement__slug", flat=True), ["first-tier", "second-tier"]
        )

        increment_stat(sheet, wins)
        self.assertEqual(held.filter(achievement__slug="first-tier").count(), 1)
        self.assertEqual(held.count(), 2)

    def test_one_alone_in_a_group_discovers_alone_and_a_later_earner_does_not(self) -> None:
        wins, (sheet, latecomer, _) = self._scene()
        for each in (sheet, latecomer):
            grant_test_tenure(each)
        first = Achievement.objects.get(slug="first-tier")

        increment_stat_for_group([sheet], wins, amount=THRESHOLD)
        self.assertEqual(_credited(first), [sheet.pk])

        result = grant_achievement(first, [latecomer])
        self.assertEqual(
            [row.character_sheet for row in result.character_achievements], [latecomer]
        )
        self.assertIsNone(result.created_discovery)
        self.assertNotIn(latecomer.pk, _credited(first))

    def test_a_count_earns_nothing_until_a_player_takes_the_character_up(self) -> None:
        for standing in (NPC, ON_THE_ROSTER, BY_STAFF):
            wins, _ = self._scene()
            sheet = CharacterSheetFactory()
            _set_standing(sheet, standing)
            earned = CharacterAchievement.objects.filter(character_sheet=sheet)
            with self.subTest(standing=standing):
                for _ in range(THRESHOLD + 2):
                    increment_stat(sheet, wins)

                self.assertEqual(get_stat(sheet, wins), 12)
                self.assertFalse(earned.exists())
                self.assertFalse(Discovery.objects.filter(achievement__slug="first-tier").exists())

        # Everything counted before a player came is judged on the next win.
        wins, (sheet, *_) = self._scene()
        increment_stat(sheet, wins, amount=THRESHOLD + 2)
        self.assertFalse(CharacterAchievement.objects.filter(character_sheet=sheet).exists())
        grant_test_tenure(sheet)
        increment_stat(sheet, wins)
        self.assertEqual(self._held("first-tier"), {sheet.pk})


class GrantProperties(HypothesisTestCase):
    @given(party=st.lists(standings, min_size=1, max_size=4))
    @example(party=[PLAYED])
    @example(party=[PLAYED, PLAYED])
    @example(party=[PLAYED, NPC])
    @example(party=[PLAYED, BY_STAFF])
    @example(party=[NPC])
    @example(party=[PLAYED, NPC, PLAYED])
    @settings(max_examples=25, deadline=None)
    def test_a_grant_passes_over_everyone_no_player_plays(self, party: list[str]) -> None:
        flush_cache()
        achievement = AchievementFactory()
        sheets = [CharacterSheetFactory() for _ in party]
        for sheet, standing in zip(sheets, party, strict=True):
            _set_standing(sheet, standing)
        eligible = [
            sheet.pk for sheet, standing in zip(sheets, party, strict=True) if standing == PLAYED
        ]

        result = grant_achievement(achievement, sheets)

        self.assertCountEqual(
            [row.character_sheet_id for row in result.character_achievements], eligible
        )
        held = CharacterAchievement.objects.filter(achievement=achievement)
        self.assertCountEqual(held.values_list("character_sheet_id", flat=True), eligible)
        self.assertEqual(result.created_discovery is not None, bool(eligible))
        if eligible:
            self.assertCountEqual(_credited(achievement), eligible)
        else:
            self.assertFalse(Discovery.objects.filter(achievement=achievement).exists())


class RewardProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        sheet = CharacterSheetFactory()
        grant_test_tenure(sheet)
        cls.sheet_pk = sheet.pk
        flush_cache()

    @given(
        rank_text=st.one_of(st.integers(-3, 5).map(str), st.sampled_from(["", "three", "2.5"])),
        bonus=st.integers(1, 20),
        prestige=st.integers(1, 9000),
        times=st.integers(1, 3),
    )
    @example(rank_text="-1", bonus=5, prestige=5000, times=1)
    @example(rank_text="-1", bonus=5, prestige=5000, times=2)
    @example(rank_text="3", bonus=5, prestige=5000, times=1)
    @settings(max_examples=25, deadline=None)
    def test_every_reward_is_paid_once_and_a_bad_rank_spoils_none_of_them(
        self, rank_text: str, bonus: int, prestige: int, times: int
    ) -> None:
        flush_cache()
        sheet = CharacterSheet.objects.get(pk=self.sheet_pk)
        before = sheet.primary_persona.total_prestige
        allure = ModifierTargetFactory(
            name="allure", category=ModifierCategoryFactory(name="roll_modifier")
        )
        tongue = DistinctionFactory(name="Silver Tongue", max_rank=5)
        achievement = AchievementFactory()
        for definition, value in (
            (
                RewardDefinitionFactory(reward_type=RewardType.DISTINCTION, distinction=tongue),
                rank_text,
            ),
            (RewardDefinitionFactory(reward_type=RewardType.TITLE), ""),
            (
                RewardDefinitionFactory(reward_type=RewardType.BONUS, modifier_target=allure),
                str(bonus),
            ),
            (RewardDefinitionFactory(reward_type=RewardType.PRESTIGE), str(prestige)),
        ):
            AchievementRewardFactory(achievement=achievement, reward=definition, reward_value=value)

        for _ in range(times):
            grant_achievement(achievement, [sheet])

        self.assertEqual(CharacterAchievement.objects.filter(achievement=achievement).count(), 1)
        held = CharacterDistinction.objects.get(character=sheet, distinction=tongue)
        # "a valid positive int sets that rank; blank, garbage, or non-positive advances one"
        usable = rank_text in {"1", "2", "3", "4", "5"}
        self.assertEqual(held.rank, int(rank_text) if usable else 1)
        self.assertEqual(held.origin, DistinctionOrigin.ACHIEVEMENT_AUTO_GRANT)
        self.assertEqual(PersonaTitle.objects.filter(persona=sheet.primary_persona).count(), 1)
        self.assertEqual(get_modifier_total(sheet, allure), bonus)
        modifier = CharacterModifier.objects.get(character=sheet, target=allure)
        self.assertEqual(modifier.source.source_type, "achievement_reward")
        sheet.primary_persona.refresh_from_db()
        self.assertEqual(sheet.primary_persona.total_prestige, before + prestige)

    def test_a_distinction_reward_sets_its_rank_or_advances_one(self) -> None:
        """A positive whole number is the rank; blank, garbage, zero or less advances one."""
        for rank_text, rank in (("3", 3), ("", 1), ("not-a-number", 1), ("0", 1), ("-1", 1)):
            with self.subTest(rank_text=rank_text):
                sheet = CharacterSheetFactory()
                grant_test_tenure(sheet)
                tongue = DistinctionFactory(max_rank=5)
                reward = RewardDefinitionFactory(
                    reward_type=RewardType.DISTINCTION, distinction=tongue
                )
                achievement = AchievementFactory()
                AchievementRewardFactory(
                    achievement=achievement, reward=reward, reward_value=rank_text
                )

                # Granted a second time, it pays nothing more.
                for _ in range(2):
                    grant_achievement(achievement, [sheet])
                    held = CharacterDistinction.objects.get(character=sheet, distinction=tongue)
                    self.assertEqual(held.rank, rank)
                self.assertEqual(held.origin, DistinctionOrigin.ACHIEVEMENT_AUTO_GRANT)

                # Another achievement with no rank named advances what is held by one step.
                another = AchievementFactory()
                AchievementRewardFactory(achievement=another, reward=reward, reward_value="")
                grant_achievement(another, [sheet])
                held.refresh_from_db()
                self.assertEqual(held.rank, rank + 1)


class DeedTitleProperties(HypothesisTestCase):
    @given(threshold=st.integers(2, 200), off_by=st.integers(-2, 2), times=st.integers(1, 3))
    @example(threshold=50, off_by=0, times=1)
    @example(threshold=50, off_by=-1, times=1)
    @example(threshold=50, off_by=0, times=2)
    @settings(max_examples=25, deadline=None)
    def test_a_deed_is_titled_once_when_it_reaches_its_levels_threshold(
        self, threshold: int, off_by: int, times: int
    ) -> None:
        flush_cache()
        LegendLevelCalibrationFactory(level=2, deed_title_threshold=threshold)
        deed = LegendEntryFactory(
            persona=CharacterSheetFactory().primary_persona,
            base_value=threshold + off_by,
            earned_at_level=2,
        )

        granted = [maybe_grant_deed_title(deed) for _ in range(times)]

        titled = off_by >= 0
        self.assertEqual(all(granted), titled)
        self.assertEqual(any(granted), titled)
        self.assertEqual(deed.persona.titles.filter(legend_entry=deed).count(), int(titled))
        self.assertEqual(deed.persona.titles.count(), int(titled))


class CeremonyRules(TestCase):
    def test_everyone_is_told_what_they_gained_and_lost(self) -> None:
        """Whoever plays them, and however they came by it."""
        gained = [TechniqueFactory(name="Ash Hymn"), CapabilityTypeFactory(name="phasewalk")]
        lost = [TechniqueFactory(name="Flame Lash")]
        for standing, source, lead in (
            (NPC, AccessChangeSource.ASSUMED_ALTERNATE_SELF, "assuming an alternate self"),
            (NPC, AccessChangeSource.CHARACTER_CREATION, "your origins"),
            (NPC, AccessChangeSource.COVENANT_ROLE_ENGAGED, "taking up your covenant role"),
            (PLAYED, AccessChangeSource.CHARACTER_CREATION, "your origins"),
            (BY_STAFF, AccessChangeSource.CHARACTER_CREATION, "your origins"),
        ):
            with self.subTest(standing=standing, source=source):
                sheet = CharacterSheetFactory()
                _set_standing(sheet, standing)

                announce_access_change(sheet, gained=gained, lost=lost, source=source)

                told = NarrativeMessageDelivery.objects.get(recipient_character_sheet=sheet)
                self.assertEqual(
                    told.message.body,
                    f"Through {lead}, you can now use: Ash Hymn, phasewalk. "
                    "You can no longer use: Flame Lash.",
                )
                self.assertEqual(told.message.category, NarrativeCategory.ABILITY)

    def test_the_first_ever_ceremony_fires_for_played_characters_and_rare_content(self) -> None:
        for standing, lore, starting_content, source in itertools.product(
            (PLAYED, BY_STAFF, ON_THE_ROSTER, NPC),
            (True, False),
            (True, False),
            (
                AccessChangeSource.CHARACTER_CREATION,
                AccessChangeSource.CODEX_LEARNING,
                AccessChangeSource.ASSUMED_ALTERNATE_SELF,
            ),
        ):
            with self.subTest(standing=standing, lore=lore, starting=starting_content, by=source):
                onlooker = CharacterSheetFactory()
                grant_test_tenure(onlooker)
                sheet = CharacterSheetFactory()
                _set_standing(sheet, standing)
                achievement = AchievementFactory(hidden=True)
                if lore:
                    gained = CodexEntryFactory(discovery_achievement=achievement)
                    if starting_content:
                        BeginningsCodexGrantFactory(entry=gained)
                else:
                    gained = TechniqueFactory(discovery_achievement=achievement)
                    if starting_content:
                        PathGiftGrantFactory(gift=gained.gift).starter_techniques.add(gained)

                announce_access_change(sheet, gained=[gained], lost=[], source=source)

                fires = standing == PLAYED and not starting_content
                holders = CharacterAchievement.objects.filter(achievement=achievement)
                self.assertEqual(
                    list(holders.values_list("character_sheet_id", flat=True)),
                    [sheet.pk] if fires else [],
                )
                self.assertEqual(Discovery.objects.filter(achievement=achievement).exists(), fires)
                # The whole game hears of a first, and the line does not say who.
                heard = NarrativeMessageDelivery.objects.filter(recipient_character_sheet=onlooker)
                line = f"A character has manifested {gained.name} for the first time."
                self.assertEqual(
                    [delivery.message.body for delivery in heard], [line] if fires else []
                )

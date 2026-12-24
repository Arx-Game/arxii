"""Fuzz: what a worship rite pays, and what calling on a being's favor costs and brings (#5697).

The rules come from ``docs/systems/worship.md`` ("Rite services", "Consecration services",
"Invocation") and the docstrings of ``world.worship.rite_services`` and
``invocation_services``:

    Cost: "charges rite_ap_cost (1 AP per tier, RiteActionPointsInsufficient when short) plus
        ... social fatigue before the roll".
    Award: the (tier, outcome) row times "FAVORED being resonance x2, is_feast_day_today x2,
        is_birth_favored_by x2, stacking", then times "100 + bonus" for the sites of the rite's
        own being. The shrine and temple bonuses are "summed, never max()'d", each from "the
        highest ConsecrationTier whose min_points the site has reached".
    Week: "favor from a given rite lands at most once per GameWeek per character; resonance is
        never capped".
    Growth: "every site gains rite.tier points". "A site of another being neither boosts nor
        grows."
    Difficulty: "base points ... minus the Chosen ease" (30), "the favor ease" (15 from 30
        favor, 30 from 60), "the favor invocation total" of the being's own and the any-being
        target, "never below Trivial".
    Invoking: "favor above zero, a use left this week (every invocation counts, failures too), a
        check type configured". "Favor is unchanged." "A missing INVOCATION row is no bonus."
        ``WorshippedBeing.invocation_check_type`` is an "optional per-being override".
"""

from __future__ import annotations

from datetime import UTC, datetime

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.fuzz.worship_rows import TIERS, forget_rows, make_tiers, tier
from world.action_points.factories import ActionPointPoolFactory
from world.action_points.models import ActionPointPool
from world.buildings.factories import BuildingFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome, set_size_worths
from world.fatigue.services import get_or_create_fatigue_pool
from world.game_clock.factories import GameClockFactory
from world.game_clock.week_services import advance_game_week
from world.magic.constants import GainSource
from world.magic.models import CharacterResonance, ResonanceGrant
from world.mechanics.constants import FAVOR_EARNING_CATEGORY_NAME, FAVOR_INVOCATION_CATEGORY_NAME
from world.mechanics.factories import CharacterModifierFactory
from world.mechanics.models import ModifierTarget
from world.roster.factories import grant_test_tenure
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import Scene
from world.tarot.factories import TarotCardFactory
from world.traits.factories import ensure_level_ladder
from world.worship.consecration_services import consecration_bonus_percent
from world.worship.constants import (
    BeingResonanceTier,
    ConsecrationScope,
    FavorAwardKind,
    RiteTier,
)
from world.worship.exceptions import FavorInvocationRefused, RiteActionPointsInsufficient
from world.worship.factories import (
    ConsecrationTierFactory,
    DevotionConfigFactory,
    FavorOutcomeAwardFactory,
    RiteKindFactory,
    ShrineDetailsFactory,
    TempleDedicationFactory,
    WorshipFeastDayFactory,
    WorshippedBeingFactory,
    WorshipRiteFactory,
    WorshipRiteTierAwardFactory,
    make_chosen,
)
from world.worship.favor_services import ensure_being_modifier_targets
from world.worship.invocation_services import (
    get_devotion_config,
    invocation_difficulty,
    invocation_options,
    invoke_favor,
)
from world.worship.models import (
    DevotionStanding,
    FavorInvocation,
    ShrineDetails,
    TempleDedication,
    WorshippedBeing,
    WorshipRite,
    WorshipRitePerformance,
)
from world.worship.rite_services import perform_worship_rite

TODAY = (9, 14)
#: Each site's authored ladder: (least points, bonus percent).
LADDER = {
    ConsecrationScope.SHRINE: ((0, 5), (10, 20)),
    ConsecrationScope.TEMPLE: ((0, 10), (10, 50)),
}
sites = st.one_of(st.none(), st.tuples(st.booleans(), st.integers(0, 12)))


def _bonus(scope: str, points: int) -> int:
    return next(bonus for least, bonus in reversed(LADDER[scope]) if points >= least)


class PerformingARite(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        make_tiers()
        GameClockFactory(anchor_ic_time=datetime(3, *TODAY, 12, tzinfo=UTC), paused=True)
        for scope, steps in LADDER.items():
            for least, bonus in steps:
                ConsecrationTierFactory(scope=scope, min_points=least, bonus_percent=bonus)
        building = BuildingFactory()
        room = ObjectDBFactory(db_key="Nave", db_typeclass_path="typeclasses.rooms.Room")
        cls.building = building.pk
        cls.profile = RoomProfileFactory(objectdb=room, area=building.area).pk
        sheet = CharacterSheetFactory()
        tenure = grant_test_tenure(sheet)
        sheet.character.db_location = room
        sheet.character.save(update_fields=["db_location"])
        scene = SceneFactory(room=room, is_active=True)
        SceneParticipationFactory(scene=scene, account=tenure.player_data.account)
        cls.scene = scene.pk
        cls.sheet = sheet.pk
        cls.being = WorshippedBeingFactory().pk
        cls.other = WorshippedBeingFactory().pk

    @staticmethod
    def _rite(
        being: WorshippedBeing, *, demanding: bool, favored: bool, award: tuple[int, int]
    ) -> WorshipRite:
        """A rite of the being, whose Success row is ``award`` and every other row far off."""
        rite_tier = RiteTier.DEMANDING if demanding else RiteTier.DEVOTIONAL
        for name in TIERS:
            resonance, favor = award if name == "Success" else (99, 99)
            WorshipRiteTierAwardFactory(
                tier=rite_tier,
                outcome_tier=tier(name),
                resonance_amount=resonance,
                favor_amount=favor,
            )
        rite = WorshipRiteFactory(being=being, kind=RiteKindFactory(tier=rite_tier))
        rite.resonance.tier = (
            BeingResonanceTier.FAVORED if favored else BeingResonanceTier.ASSOCIATED
        )
        rite.resonance.save(update_fields=["tier"])
        return rite

    @staticmethod
    def _mark_the_days(
        sheet: CharacterSheet, being: WorshippedBeing, *, feast: str | None, born: str | None
    ) -> None:
        """The being's feast day, and her birthday under a card that stands for the being."""
        days = {"today": TODAY, "another day": (3, 1)}
        if feast:
            month, day = days[feast]
            WorshipFeastDayFactory(being=being, ic_month=month, ic_day=day)
        if born:
            sheet.birthday_month, sheet.birthday_day = days[born]
            sheet.tarot_card = TarotCardFactory()
            sheet.save()
            being.tarot_cards.add(sheet.tarot_card)

    def _sites(self, shrine: tuple[bool, int] | None, temple: tuple[bool, int] | None) -> list:
        """The room's shrine and the temple over it: [scope, key, is the being's own, points]."""
        grounds = []
        for scope, site in ((ConsecrationScope.SHRINE, shrine), (ConsecrationScope.TEMPLE, temple)):
            if site is None:
                continue
            own, points = site
            common = {"being_id": self.being if own else self.other, "consecration_points": points}
            if scope == ConsecrationScope.SHRINE:
                row = ShrineDetailsFactory(feature_instance__room_profile_id=self.profile, **common)
            else:
                row = TempleDedicationFactory(building_id=self.building, **common)
            grounds.append([scope, row.pk, own, points])
        return grounds

    @settings(max_examples=30)
    @given(
        demanding=st.booleans(),
        award=st.tuples(st.integers(0, 20), st.integers(0, 10)),
        favored=st.booleans(),
        feast=st.sampled_from(["today", "another day", None]),
        born=st.sampled_from(["today", "another day", None]),
        shrine=sites,
        temple=sites,
        chosen=st.booleans(),
        ap=st.integers(0, 8),
    )
    @example(False, (4, 2), False, None, None, None, None, False, 8)
    @example(True, (8, 6), False, None, None, None, None, False, 5)
    @example(False, (4, 2), True, None, None, None, None, False, 8)
    @example(False, (4, 2), False, "today", None, None, None, False, 8)
    @example(False, (4, 2), True, "another day", "today", None, None, False, 8)
    @example(False, (4, 2), False, None, None, None, None, True, 8)
    @example(True, (10, 4), False, None, None, (True, 0), (True, 0), False, 8)
    @example(True, (10, 4), False, None, None, (True, 9), (True, 10), False, 8)
    @example(True, (10, 4), False, None, None, (False, 0), None, False, 8)
    @example(True, (10, 4), False, None, None, (False, 10), (False, 10), False, 8)
    @example(False, (4, 2), False, None, None, None, None, False, 0)
    def test_the_award_is_multiplied_and_the_site_it_is_done_at_grows(  # noqa: PLR0913 - one rite's whole situation
        self,
        demanding: bool,
        award: tuple[int, int],
        favored: bool,
        feast: str | None,
        born: str | None,
        shrine: tuple[bool, int] | None,
        temple: tuple[bool, int] | None,
        chosen: bool,
        ap: int,
    ) -> None:
        forget_rows()
        sheet = CharacterSheet.objects.get(pk=self.sheet)
        being = WorshippedBeing.objects.get(pk=self.being)
        cost = 2 if demanding else 1
        rite = self._rite(being, demanding=demanding, favored=favored, award=award)
        self._mark_the_days(sheet, being, feast=feast, born=born)
        if chosen:
            make_chosen(sheet, being)
        grounds = self._sites(shrine, temple)
        ActionPointPoolFactory(character=sheet, current=ap, maximum=10)

        blessed = 2 ** sum((favored, feast == "today", born == "today"))
        favor = resonance = performed = 0
        favor_landed = False
        for step in ("first", "again", "a new week"):
            if step == "a new week":
                advance_game_week()
                favor_landed = False
            tired = get_or_create_fatigue_pool(sheet).get_current("social")
            if ap < cost:
                with self.assertRaises(RiteActionPointsInsufficient):
                    self._perform(sheet, rite)
            else:
                outcome = self._perform(sheet, rite)
                ap -= cost
                performed += 1
                site_bonus = sum(_bonus(scope, held) for scope, _, own, held in grounds if own)
                percent = blessed * (100 + site_bonus)
                gained = award[0] * percent // 100
                earned = 0 if favor_landed else award[1] * percent // 100 * (2 if chosen else 1)
                assert outcome.consecration_bonus_percent == site_bonus
                assert (outcome.resonance_granted, outcome.favor_granted) == (gained, earned)
                assert outcome.favor_capped == favor_landed
                stored = WorshipRitePerformance.objects.latest("pk")
                assert (stored.resonance_granted, stored.favor_granted) == (gained, earned)
                assert stored.outcome_tier.name == "Success"
                assert (stored.rite_id, stored.scene_id) == (rite.pk, self.scene)
                favor_landed = favor_landed or earned > 0
                favor += earned
                resonance += gained
                assert get_or_create_fatigue_pool(sheet).get_current("social") > tired
                for ground in grounds:
                    ground[3] += cost if ground[2] else 0
            pool = ActionPointPool.objects.filter(character=sheet)
            assert pool.values_list("current", flat=True).get() == ap
            assert WorshipRitePerformance.objects.count() == performed
        self._everything_is_on_record(sheet, rite, favor=favor, resonance=resonance)
        self._sites_stand_at(grounds)
        # A place with no profile holds no site.
        assert consecration_bonus_percent(None, being) == 0

    @staticmethod
    def _everything_is_on_record(
        sheet: CharacterSheet, rite: WorshipRite, *, favor: int, resonance: int
    ) -> None:
        standings = DevotionStanding.objects.filter(character_sheet=sheet, being=rite.being)
        assert sum(standings.values_list("favor", flat=True)) == favor
        ledger = ResonanceGrant.objects.filter(
            character_sheet=sheet, resonance=rite.resonance.resonance
        )
        assert sum(ledger.values_list("amount", flat=True)) == resonance
        assert set(ledger.values_list("source", flat=True)) <= {GainSource.WORSHIP_RITE}
        assert not ledger.exclude(source_worship_rite_performance__rite=rite).exists()
        held = CharacterResonance.objects.filter(
            character_sheet=sheet, resonance=rite.resonance.resonance
        )
        assert sum(held.values_list("balance", flat=True)) == resonance

    @staticmethod
    def _sites_stand_at(grounds: list) -> None:
        for scope, pk, _, points in grounds:
            model = ShrineDetails if scope == ConsecrationScope.SHRINE else TempleDedication
            held = model.objects.filter(pk=pk).values_list("consecration_points", flat=True)
            assert held.get() == points
            # The row the game server holds was told too.
            assert model.objects.get(pk=pk).consecration_points == points

    def _perform(self, sheet: CharacterSheet, rite: WorshipRite):
        with force_check_outcome(tier("Success")):
            return perform_worship_rite(sheet, rite, scene=Scene.objects.get(pk=self.scene))


INVOCATION_BONUS = {"Critical Success": 15, "Success": 10, "Partial Success": 5, "Failure": 0}


class CallingOnFavor(HypothesisTestCase):
    """The words are 10 points a rank at level 1, so Daunting is 40 and Trivial -40."""

    @classmethod
    def setUpTestData(cls) -> None:
        make_tiers()
        ensure_level_ladder()
        set_size_worths()
        config = DevotionConfigFactory(invocation_check_type=CheckTypeFactory(name="Invocation"))
        for name, amount in INVOCATION_BONUS.items():
            FavorOutcomeAwardFactory(
                config=config,
                kind=FavorAwardKind.INVOCATION,
                outcome_tier=tier(name),
                amount=amount,
            )
        being, other = WorshippedBeingFactory(name="Ombrin"), WorshippedBeingFactory()
        ensure_being_modifier_targets(being)
        ensure_being_modifier_targets(other)
        cls.being, cls.other = being.pk, other.pk
        cls.sheet = CharacterSheetFactory().pk

    def _lever(self, sheet: CharacterSheet, value: int, **target) -> None:
        CharacterModifierFactory(
            character=sheet,
            value=value,
            source__distinction_effect__target=ModifierTarget.objects.get(**target),
        )

    def _pull_the_levers(
        self, sheet: CharacterSheet, being: WorshippedBeing, levers: tuple[int, int]
    ) -> None:
        """``levers``: the being's own ease and the any-being one."""
        of_her = {"category__name": FAVOR_INVOCATION_CATEGORY_NAME, "target_being": being}
        any_being = {
            "category__name": FAVOR_INVOCATION_CATEGORY_NAME,
            "target_being": None,
            "targets_patron": False,
        }
        self._lever(sheet, levers[0], **of_her)
        self._lever(sheet, levers[1], **any_being)
        # Neither another being's ease nor what raises her earning touches the roll.
        self._lever(sheet, 100, **{**of_her, "target_being": self.other})
        self._lever(sheet, 100, **{**of_her, "category__name": FAVOR_EARNING_CATEGORY_NAME})

    @settings(max_examples=30)
    @given(
        chosen=st.booleans(),
        favor=st.integers(-2, 90),
        levers=st.tuples(st.integers(-20, 40), st.integers(-20, 40)),
        results=st.lists(st.sampled_from(TIERS), min_size=1, max_size=4),
        setup=st.sampled_from(["game's check", "being's own check", "no check"]),
    )
    @example(True, 44, (0, 0), ["Success"], "game's check")
    @example(False, 12, (0, 0), list(TIERS)[:4], "game's check")
    @example(False, 8, (15, 0), ["Partial Success"], "being's own check")
    @example(False, 8, (15, 15), ["Critical Success"], "game's check")
    @example(True, 60, (0, 0), ["Critical Failure"], "game's check")
    @example(True, 60, (30, 0), ["Success"], "game's check")
    @example(False, 29, (0, 0), ["Success"], "game's check")
    @example(False, 0, (0, 0), ["Success"], "game's check")
    @example(False, 5, (0, 0), ["Success"], "no check")
    def test_favor_eases_the_roll_and_its_result_brings_the_bonus(
        self,
        chosen: bool,
        favor: int,
        levers: tuple[int, int],
        results: list[str],
        setup: str,
    ) -> None:
        forget_rows()
        sheet = CharacterSheet.objects.get(pk=self.sheet)
        being = WorshippedBeing.objects.get(pk=self.being)
        if chosen:
            make_chosen(sheet, being)
        DevotionStanding.objects.update_or_create(
            character_sheet=sheet, being=being, defaults={"favor": favor}
        )
        self._pull_the_levers(sheet, being, levers)
        rolls = "Invocation"
        if setup == "being's own check":
            rolls = "River Calling"
            being.invocation_check_type = CheckTypeFactory(name=rolls)
            being.save(update_fields=["invocation_check_type"])
        elif setup == "no check":
            config = get_devotion_config()
            config.invocation_check_type = None
            config.save(update_fields=["invocation_check_type"])

        ease = (30 if chosen else 0) + (30 if favor >= 60 else 15 if favor >= 30 else 0)
        points = max(40 - ease - sum(levers), -40)
        difficulty = invocation_difficulty(sheet, being, level=1)
        assert difficulty.points == points
        assert points != 40 or difficulty.band == "daunting"

        for used, result in enumerate(results):
            refusal = (
                "You have no favor with Ombrin to call on."
                if favor <= 0
                else "You have called on Ombrin 3 times this week already."
                if used >= 3
                else "Calling on favor is not set up yet; tell staff."
                if setup == "no check"
                else None
            )
            options = {option.being.pk: option for option in invocation_options(sheet)}
            assert options[being.pk].can_invoke == (refusal is None)
            with force_check_outcome(tier(result)) as capture:
                if refusal:
                    with self.assertRaises(FavorInvocationRefused) as refused:
                        invoke_favor(sheet, being, actor_name="Ysmay")
                    assert refused.exception.user_message == refusal
                    assert capture.check_type is None
                    assert FavorInvocation.objects.count() == used
                    break
                called = invoke_favor(sheet, being, actor_name="Ysmay", player_line=" [line] ")
            assert (capture.check_type.name, capture.target_difficulty) == (rolls, points)
            bonus = INVOCATION_BONUS.get(result, 0)
            assert called.bonus == bonus
            if bonus:
                added = called.contribution
                assert (added.value, added.source_kind) == (bonus, ModifierSourceKind.FAVOR)
                assert added.source_label == f"Ombrin's favor (invocation: {result})"
            else:
                assert called.contribution is None
            assert (called.call_line, called.outcome_line) == (
                "Ysmay calls on Ombrin: [line]",
                f"Ysmay's invocation: {result}.",
            )
            row = FavorInvocation.objects.latest("pk")
            assert (row.outcome_tier.name, row.bonus, row.player_line) == (result, bonus, "[line]")
            assert FavorInvocation.objects.count() == used + 1
        assert (
            DevotionStanding.objects.values_list("favor", flat=True).get(
                character_sheet=sheet, being=being
            )
            == favor
        )

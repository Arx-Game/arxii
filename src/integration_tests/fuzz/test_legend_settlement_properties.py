"""Fuzz: what a deed is worth, as properties (#4599).

The maintainer's rules, from the issue, each quoted where a property states it. A deed is
priced from the danger a character was in, what was held, and when the Legend is paid.
Every size is the staff-editable percent in ``LegendSize``; the properties that depend on a
number run against the placeholder defaults, so a retune is a decision, not a test failure
in disguise.
"""

from __future__ import annotations

from dataclasses import fields
from itertools import pairwise
from types import SimpleNamespace

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMLevelCapFactory, GMProfileFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import PersonaFactory
from world.societies.constants import (
    IMPACT_TIER_ORDER,
    FightSize,
    FoeResult,
    ImpactTier,
    LegendStage,
    RenownRisk,
    StakeSeverity,
    impact_tier_rank,
)
from world.societies.factories import LegendEntryFactory, LegendSourceTypeFactory
from world.societies.honors import CannotHonorOwnAccountError, refuse_own_characters
from world.societies.legend_settlement import (
    ClaimUnit,
    HeldStake,
    LegendClaim,
    LegendSizes,
    NotableFoe,
    SettlementParticipant,
    price_participant,
    raise_deed_by_honor,
    settle_legend_for,
)
from world.stories.constants import BeatOutcome, StoryMaturity
from world.stories.factories import (
    BeatFactory,
    EpisodeFactory,
    StoryFactory,
    TransitionFactory,
    seed_default_risk_calibrations,
)
from world.stories.models import TransitionRequiredOutcome
from world.stories.serializers import MarkBeatInputSerializer
from world.stories.services.stakes import scope_problem, worst_cascade_risk

RISKS = [r.value for r in RenownRisk]
DANGEROUS = RISKS[1:]
risk_steps = st.sampled_from(RISKS)
danger_steps = st.sampled_from(DANGEROUS)
scopes = st.sampled_from(IMPACT_TIER_ORDER)
severities = st.sampled_from([s.value for s in StakeSeverity])
stages = st.sampled_from([s.value for s in LegendStage])
fight_sizes = st.sampled_from([s.value for s in FightSize])
levels = st.integers(1, 20)


def _participant(level: int = 5, risk: str | None = None, pk: int = 1) -> SettlementParticipant:
    """A participant priced without a database row: pricing reads only the persona's pk."""
    return SettlementParticipant(
        persona=SimpleNamespace(pk=pk),
        level=level,
        personal_risk=risk,  # type: ignore[arg-type]
    )


def _claim(
    *,
    risk: str,
    stakes: list[HeldStake] | None,
    stage: str = LegendStage.STORY_END.value,
    fight_size: str | None = None,
    foe: NotableFoe | None = None,
) -> LegendClaim:
    return LegendClaim(
        participants=[_participant(risk=risk)],
        units=[ClaimUnit(effective_risk=risk, target_level=5, stakes=stakes)],
        source_type=None,  # type: ignore[arg-type]
        title="a deed",
        stage=None if foe else stage,
        foe=foe,
        fight_size=fight_size,
    )


def _price(claim: LegendClaim) -> float:
    return price_participant(claim, claim.participants[0], LegendSizes())


def _held(scope: str = ImpactTier.LOCAL.value, severity: int = StakeSeverity.DIRE) -> HeldStake:
    return HeldStake(scope=scope, severity=severity)


class WorthProperties(HypothesisTestCase):
    """What a deed is worth: danger, what was held, and how big it is."""

    @given(risk=risk_steps, stage=stages)
    def test_no_stakes_held_pays_nothing(self, risk: str, stage: str) -> None:
        """Rule 1. "Doing something hugely consequential but risk-free is not legendary."

        A source that held nothing prices at nothing, whatever the danger.
        """
        self.assertEqual(_price(_claim(risk=risk, stakes=[], stage=stage)), 0)

    @given(stakes=st.lists(st.tuples(scopes, severities), max_size=3), stage=stages)
    def test_no_danger_pays_nothing(self, stakes: list[tuple[str, int]], stage: str) -> None:
        """Rule 1. "Doing something risky but completely inconsequential is not legendary."

        The reverse of the above: no danger prices at nothing, however much was held.
        """
        held = [_held(scope, severity) for scope, severity in stakes]
        self.assertEqual(_price(_claim(risk=RenownRisk.NONE.value, stakes=held, stage=stage)), 0)

    @given(risk=danger_steps, scope=scopes, severity=severities, stage=stages)
    def test_any_real_danger_with_something_held_pays(
        self, risk: str, scope: str, severity: int, stage: str
    ) -> None:
        """Rule 2. "Any real chance of death qualifies."

        Danger above None with something held always pays more than nothing.
        """
        claim = _claim(risk=risk, stakes=[_held(scope, severity)], stage=stage)
        self.assertGreater(_price(claim), 0)

    @given(scope=scopes, severity=severities)
    def test_value_never_falls_as_danger_rises(self, scope: str, severity: int) -> None:
        """Rule 2. A higher danger step never pays less than the one below it."""
        prices = [_price(_claim(risk=r, stakes=[_held(scope, severity)])) for r in RISKS]
        for lower, higher in pairwise(prices):
            self.assertLessEqual(lower, higher)

    @given(scope=scopes, severity=severities)
    def test_each_danger_step_down_at_least_halves_the_value(
        self, scope: str, severity: int
    ) -> None:
        """Rule 10. "It should be scaled downward pretty rapidly for low risk."

        On the default sizes, each step down in danger at least halves the value.
        """
        prices = [_price(_claim(risk=r, stakes=[_held(scope, severity)])) for r in DANGEROUS]
        for lower, higher in pairwise(prices):
            self.assertLessEqual(lower * 2, higher)

    @given(risk=danger_steps, severity=severities)
    def test_value_never_falls_as_scope_widens_and_personal_pays_least(
        self, risk: str, severity: int
    ) -> None:
        """Rule 12. "Something that is only affecting you could still be legendary, but it's
        not very legendary."

        A wider scope never pays less, and Personal pays least of all.
        """
        prices = [_price(_claim(risk=risk, stakes=[_held(s, severity)])) for s in IMPACT_TIER_ORDER]
        for lower, higher in pairwise(prices):
            self.assertLessEqual(lower, higher)
        self.assertEqual(prices[0], min(prices))

    @given(
        risk=danger_steps,
        step=st.integers(1, len(IMPACT_TIER_ORDER) - 2),
        severity=st.sampled_from([s.value for s in StakeSeverity][2:]),
    )
    def test_a_wider_stake_at_lower_severity_is_about_equivalent(
        self, risk: str, step: int, severity: int
    ) -> None:
        """Rule 13. "A small village of stake with certain death on the line versus a whole
        city at stake with only modest danger ... more or less about equivalent."

        On the default sizes, one scope step up with two severity steps down stays within a
        quarter of the value. The check starts at Local: Personal to Local is a four-fold step
        at the placeholder sizes (12 and 50) since Family merged into Personal.
        """
        severity_order = [s.value for s in StakeSeverity]
        lowered = severity_order[severity_order.index(severity) - 2]
        narrow = _price(_claim(risk=risk, stakes=[_held(IMPACT_TIER_ORDER[step], severity)]))
        wide = _price(_claim(risk=risk, stakes=[_held(IMPACT_TIER_ORDER[step + 1], lowered)]))
        self.assertLessEqual(abs(narrow - wide), narrow / 4)

    @given(risk=danger_steps, scope=scopes, severity=severities)
    @example(risk="high", scope="local", severity=StakeSeverity.DIRE)
    def test_a_beat_share_never_exceeds_the_story_end_and_grows_with_the_fight(
        self, risk: str, scope: str, severity: int
    ) -> None:
        """Rule 14. "The bulk of it would happen when the story resolves", and a beat is
        "sized with the clash".

        For the same inputs a beat share never exceeds the story end, and a bigger fight never
        pays a beat share less.
        """
        stakes = [_held(scope, severity)]
        story_end = _price(_claim(risk=risk, stakes=stakes, stage=LegendStage.STORY_END.value))
        sizes = [s.value for s in FightSize]
        shares = [
            _price(
                _claim(
                    risk=risk,
                    stakes=stakes,
                    stage=LegendStage.BEAT_SHARE.value,
                    fight_size=size,
                )
            )
            for size in sizes
        ]
        self.assertLessEqual(max(shares), story_end)
        for lower, higher in pairwise(shares):
            self.assertLessEqual(lower, higher)


class ParticipantProperties(HypothesisTestCase):
    """Who is paid the same, and who is paid at all."""

    @given(
        risk=danger_steps,
        first=levels,
        second=levels,
        crucial=st.one_of(st.none(), st.integers(0, 6)),
    )
    @settings(deadline=None)
    def test_participants_get_the_same_value_and_each_their_own_station(
        self, risk: str, first: int, second: int, crucial: int | None
    ) -> None:
        """Rule 17. "We would treat everyone inside combat as being at equal risk."

        Two participants in one unit get one value, whatever their levels or what they did,
        apart from the solo deed a standout adds on top. Each is stamped with the lower of
        their own level and the level they faced, which is what the advancement gate reads
        (#3463 decision 8).
        """
        target = 5
        source_type = LegendSourceTypeFactory()
        personas = [PersonaFactory(), PersonaFactory()]
        claim = LegendClaim(
            participants=[
                SettlementParticipant(persona=personas[0], level=first, personal_risk=risk),
                SettlementParticipant(
                    persona=personas[1],
                    level=second,
                    personal_risk=risk,
                    crucial_success_level=crucial,
                ),
            ],
            units=[ClaimUnit(effective_risk=risk, target_level=target, stakes=[_held()])],
            stage=LegendStage.STORY_END.value,
            source_type=source_type,
            title="a deed",
        )
        report = settle_legend_for(claim)
        by_persona = {entry.persona_id: entry for entry in report.entries}
        self.assertEqual(len({entry.base_value for entry in by_persona.values()}), 1)
        for persona, level in zip(personas, (first, second), strict=True):
            self.assertEqual(by_persona[persona.pk].earned_at_level, min(level, target))

    @given(
        risk=danger_steps,
        result=st.sampled_from([r.value for r in FoeResult]),
        level=levels,
        count=st.integers(1, 4),
    )
    @settings(deadline=None)
    def test_a_notable_foe_deed_is_the_same_for_everyone_and_names_no_blow(
        self, risk: str, result: str, level: int, count: int
    ) -> None:
        """Rule 23. "It'd be collective, everyone", and "giving extra rewards for killshots is
        kind of problematic."

        A notable foe deed is one value for every participant at one level, and no claim input
        names damage or the killing blow.
        """
        source_type = LegendSourceTypeFactory()
        claim = LegendClaim(
            participants=[
                SettlementParticipant(persona=PersonaFactory(), level=level, personal_risk=risk)
                for _ in range(count)
            ],
            units=[ClaimUnit(effective_risk=risk, target_level=level)],
            foe=NotableFoe(name="the Warden", result=result),
            source_type=source_type,
            title="a deed",
        )
        report = settle_legend_for(claim)
        self.assertEqual(len({entry.base_value for entry in report.entries}), 1)
        names = {
            f.name.lower()
            for cls in (LegendClaim, SettlementParticipant, NotableFoe, ClaimUnit)
            for f in fields(cls)
        }
        for word in ("damage", "kill", "blow", "hit"):
            self.assertFalse([n for n in names if word in n])


class HonorProperties(HypothesisTestCase):
    """Honors raise a deed, never past double, and never between one player's characters."""

    @given(
        original=st.integers(1, 1000),
        honors=st.lists(st.integers(1, 800), min_size=1, max_size=8),
    )
    def test_a_deed_never_passes_double_its_original_and_the_first_honor_lands(
        self, original: int, honors: list[int]
    ) -> None:
        """Rule 34. "A cap of double the base amount", and "at least one person needs to be
        able to increase it."

        After any sequence of honors a deed stays at or below double its original value, and
        the first honor of a deed below that cap adds something.
        """
        deed = LegendEntryFactory(base_value=original, original_base_value=original)
        first = raise_deed_by_honor(deed, added=honors[0])
        self.assertGreater(first, 0)
        for added in honors[1:]:
            raise_deed_by_honor(deed, added=added)
        deed.refresh_from_db()
        self.assertLessEqual(deed.base_value, 2 * original)

    @given(shared=st.booleans())
    def test_an_honor_between_one_accounts_characters_is_refused(self, shared: bool) -> None:
        """Rule 35. "Your characters can't really interact in a way that benefits
        themselves."

        Two characters one account plays are always refused; two accounts' characters pass.
        """
        honorer, honoree = CharacterSheetFactory(), CharacterSheetFactory()
        first_player = PlayerDataFactory()
        second_player = first_player if shared else PlayerDataFactory()
        for sheet, player in ((honorer, first_player), (honoree, second_player)):
            RosterTenureFactory(
                roster_entry=RosterEntryFactory(character_sheet=sheet),
                player_data=player,
                end_date=None,
            )
        if shared:
            with self.assertRaises(CannotHonorOwnAccountError):
                refuse_own_characters(honorer, honoree)
        else:
            refuse_own_characters(honorer, honoree)


class AuthoringProperties(HypothesisTestCase):
    """What a GM may write down, and what a contract locks at."""

    @given(scope=scopes, story_scope=scopes, cap=st.one_of(st.none(), scopes))
    def test_a_stake_scope_never_exceeds_the_story_or_the_gm(
        self, scope: str, story_scope: str, cap: str | None
    ) -> None:
        """Rule 30. "That's not something we would ever permit low level GM's to tell."

        A scope is allowed only when it is within the story's scope and, for a GM who is not
        staff, within their level's cap.
        """
        problem = scope_problem(scope, story_scope=story_scope, cap=cap)
        allowed = impact_tier_rank(scope) <= impact_tier_rank(story_scope) and (
            cap is None or impact_tier_rank(scope) <= impact_tier_rank(cap)
        )
        self.assertEqual(problem is None, allowed)

    @given(declared=risk_steps, cap=risk_steps)
    def test_danger_declared_afterwards_never_exceeds_the_gms_cap(
        self, declared: str, cap: str
    ) -> None:
        """Rule 31. "We should allow the [GM] to say that was dangerous after the fact", within
        what their level may author.

        A GM who is not staff is refused a declared danger above their level's
        ``max_beat_risk``, and allowed anything at or below it.
        """
        from rest_framework import serializers

        profile = GMProfileFactory(level=GMLevel.JUNIOR)
        GMLevelCapFactory(level=GMLevel.JUNIOR, max_beat_risk=cap)
        request = SimpleNamespace(user=profile.account)
        field = MarkBeatInputSerializer(context={"request": request})
        if RISKS.index(declared) > RISKS.index(cap):
            with self.assertRaises(serializers.ValidationError):
                field.validate_danger_declared_after(declared)
        else:
            self.assertEqual(field.validate_danger_declared_after(declared), declared)

    @given(
        own=risk_steps,
        downstream=risk_steps,
        reachable=st.booleans(),
    )
    @settings(deadline=None)
    def test_a_locked_contract_is_at_least_the_worst_danger_on_its_failure_cascade(
        self, own: str, downstream: str, reachable: bool
    ) -> None:
        """Rule 9. "If a failure leads to a lethal fight, the roll's lethal risk even if it
        succeeds."

        The risk a contract locks at is never below the beat's own risk, and is never below
        the risk of a beat its failure leads to.
        """
        seed_default_risk_calibrations()
        story = StoryFactory()
        beat = BeatFactory(episode=EpisodeFactory(chapter__story=story), risk=own)
        episode = EpisodeFactory(chapter=beat.episode.chapter, maturity=StoryMaturity.OUTLINE)
        BeatFactory(episode=episode, risk=downstream)
        if reachable:
            transition = TransitionFactory(source_episode=beat.episode, target_episode=episode)
            TransitionRequiredOutcome.objects.create(
                transition=transition, beat=beat, required_outcome=BeatOutcome.FAILURE
            )
        locked = worst_cascade_risk(beat)
        self.assertGreaterEqual(RISKS.index(locked), RISKS.index(own))
        if reachable and own != RenownRisk.NONE.value:
            self.assertGreaterEqual(RISKS.index(locked), RISKS.index(downstream))


class StoryEndProperties(HypothesisTestCase):
    """The story end pays once, and is the sum of the table's beats."""

    @given(
        beats=st.lists(st.tuples(danger_steps, scopes, severities), min_size=1, max_size=4),
        level=levels,
    )
    @settings(deadline=None)
    def test_the_story_end_is_the_sum_of_the_runs_beats(
        self, beats: list[tuple[str, str, int]], level: int
    ) -> None:
        """Rule 19. "It'd be per-table": the story end is one deed for a table's run, the sum of
        that run's beats at the story-end size, and it is paid once.

        Settling a claim for the whole run mints one deed whose value equals the story-end
        price of its beats added together, and a second run priced alone is independent.
        """
        sizes = LegendSizes()
        units = [
            ClaimUnit(effective_risk=risk, target_level=level, stakes=[_held(scope, severity)])
            for risk, scope, severity in beats
        ]
        source_type = LegendSourceTypeFactory()
        persona = PersonaFactory()
        participant = SettlementParticipant(persona=persona, level=level)
        claim = LegendClaim(
            participants=[participant],
            units=units,
            stage=LegendStage.STORY_END.value,
            source_type=source_type,
            title="a story's end",
        )
        expected = sum(
            price_participant(
                LegendClaim(
                    participants=[participant],
                    units=[unit],
                    stage=LegendStage.STORY_END.value,
                    source_type=source_type,
                    title="a story's end",
                ),
                participant,
                sizes,
            )
            for unit in units
        )
        self.assertAlmostEqual(price_participant(claim, participant, sizes), expected)
        report = settle_legend_for(claim)
        self.assertEqual(len(report.entries), 1)
        self.assertEqual(report.entries[0].base_value, max(1, round(expected)))


class NotableFoeSelectionProperties(HypothesisTestCase):
    """Only a boss-tier foe at the party's level makes a deed."""

    @given(
        tier=st.sampled_from(["mook", "swarm", "elite", "boss", "hero_killer"]),
        foe_level=levels,
        party_levels=st.lists(levels, min_size=1, max_size=4),
    )
    @settings(deadline=None)
    def test_only_a_boss_at_the_partys_average_level_is_notable(
        self, tier: str, foe_level: int, party_levels: list[int]
    ) -> None:
        """Rule 23. "Random mooks are not": mooks, swarms and elites never make a notable foe
        deed, and nor does a boss below the party's average level.
        """
        from statistics import mean

        from world.combat.factories import (
            CombatEncounterFactory,
            CombatOpponentFactory,
        )
        from world.combat.legend_settlement import notable_foes

        encounter = CombatEncounterFactory()
        opponent = CombatOpponentFactory(encounter=encounter, tier=tier, level=foe_level)
        average = mean(party_levels)
        notable = notable_foes(encounter, average)
        expected = tier in {"boss", "hero_killer"} and foe_level >= average
        self.assertEqual(opponent in notable, expected)


class StandoutProperties(HypothesisTestCase):
    """A standout's solo deed is anchored to the event that priced it."""

    @given(risk=danger_steps, level=levels)
    @settings(deadline=None)
    def test_a_standout_deed_carries_the_event_that_priced_it(self, risk: str, level: int) -> None:
        """Regression for #3466: a standout must know its event, or it has no honor ceiling.

        Whoever clears the standout bar is paid a solo deed on top of the shared one, and
        that deed's event is the claim's event.
        """
        source_type = LegendSourceTypeFactory()
        claim = LegendClaim(
            participants=[
                SettlementParticipant(
                    persona=PersonaFactory(),
                    level=level,
                    personal_risk=risk,
                    crucial_success_level=99,
                )
            ],
            units=[ClaimUnit(effective_risk=risk, target_level=level, stakes=[_held()])],
            stage=LegendStage.STORY_END.value,
            source_type=source_type,
            title="a deed",
        )
        report = settle_legend_for(claim)
        for standout in report.standouts:
            self.assertEqual(standout.event_id, report.event.pk)

"""Fuzz: what a blow does to health and anima (#5664), whatever kind of harm it is (#5691).

The approved spec's rules: a blow lowers health to 0 first, and only what is left is lethal
damage. The character's anima blocks some of that, and what gets through takes health below 0.
They can never spend more anima than they have. A blow that does not pass 0 rolls nothing.

The share each result blocks and what it costs are staff rows, so the rows are drawn too.

``deal_harm`` owns the steps every harm shares, so a rule added there must meet every kind of
harm. ``EveryKindOfHarm`` finds the kinds by itself and fails on one it has no example of.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

from django.test import tag
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.areas.positioning.plummet import SparedFall
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.factories import CombatParticipantFactory
from world.combat.services import blow_at
from world.combat.services.damage.blow import Blow, FightHarm
from world.magic.factories import CharacterAnimaFactory, LethalDamageAnimaAwardFactory
from world.magic.models import CharacterAnima
from world.magic.services import anima_block
from world.traits.factories import CheckOutcomeFactory
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.harm import services as harm_services
from world.vitals.harm.services import deal_harm
from world.vitals.harm.types import Harm, HarmResult, SparingHarm
from world.vitals.models import Wound
from world.vitals.services import mend_wound

healths = st.integers(-60, 120)
amounts = st.integers(0, 200)
animas = st.integers(0, 150)
percents = st.integers(0, 100)
costs = st.integers(0, 30)


class ABlowOnACharacter(HypothesisTestCase):
    @settings(max_examples=80, deadline=None)
    @given(health=healths, amount=amounts, held=animas, percent=percents, per_ten=costs)
    @example(health=6, amount=14, held=15, percent=100, per_ten=5)
    @example(health=40, amount=50, held=2, percent=100, per_ten=5)
    @example(health=14, amount=14, held=50, percent=100, per_ten=5)
    @example(health=-5, amount=10, held=50, percent=100, per_ten=2)
    @example(health=0, amount=10, held=1, percent=100, per_ten=30)
    def test_blocked_and_got_through_add_up_to_what_passed_zero(
        self, health: int, amount: int, held: int, percent: int, per_ten: int
    ) -> None:
        flush_cache()
        sheet = CharacterSheetFactory()
        vitals = CharacterVitalsFactory(
            character_sheet=sheet, health=health, max_health=120, base_max_health=120
        )
        CharacterAnimaFactory(character=sheet, current=held, maximum=150)
        success = CheckOutcomeFactory(name="Success", success_level=1)
        LethalDamageAnimaAwardFactory(
            outcome_tier=success, percent_blocked=percent, anima_per_ten_blocked=per_ten
        )
        past = max(0, amount - max(health, 0))
        reports: list[anima_block.AnimaBlock] = []
        real_block = anima_block.block_lethal_damage

        def recording(*args):
            reports.append(real_block(*args))
            return reports[-1]

        with (
            patch.object(anima_block, "block_lethal_damage", recording),
            force_every_check_outcome(success) as capture,
        ):
            taken = deal_harm(sheet, Harm(amount=amount, damage_type=None, cause=None))

        anima_left = CharacterAnima.objects.get(character=sheet).current
        blocked = past - taken.got_through
        assert taken.damage_dealt == amount
        assert 0 <= blocked <= past
        assert vitals.health == health - (amount - blocked)
        assert 0 <= anima_left <= held
        assert (vitals.health < 0) == (taken.got_through > 0 or health < 0)
        assert len(capture.calls) == (1 if past > 0 and held > 0 else 0)
        spent = sum(report.spent for report in reports)
        assert anima_left == held - spent
        if blocked:
            assert spent > 0 or per_ten == 0
        else:
            # Anima is never taken for nothing.
            assert spent == 0

    @tag("regression")
    @settings(max_examples=60, deadline=None)
    @given(health=healths, amount=amounts, held=animas, percent=percents, per_ten=costs)
    @example(health=10, amount=70, held=150, percent=100, per_ten=2)
    @example(health=0, amount=70, held=150, percent=100, per_ten=2)
    @example(health=10, amount=70, held=0, percent=100, per_ten=2)
    def test_a_heal_never_gives_back_more_than_the_blow_took(
        self, health: int, amount: int, held: int, percent: int, per_ten: int
    ) -> None:
        """Regression for #ISSUE_TBD. A wound was the size of the whole blow, anima's part too.

        A wound's size is "the debit that caused the wound", and a party is "net-weaker for
        having fought" (ADR-0156). So the wounds of one blow are never bigger than the health it
        took, and the most generous heal leaves her weaker than she stood before it.
        """
        flush_cache()
        sheet = CharacterSheetFactory()
        vitals = CharacterVitalsFactory(
            character_sheet=sheet, health=health, max_health=120, base_max_health=120
        )
        CharacterAnimaFactory(character=sheet, current=held, maximum=150)
        success = CheckOutcomeFactory(name="Success", success_level=1)
        LethalDamageAnimaAwardFactory(
            outcome_tier=success, percent_blocked=percent, anima_per_ten_blocked=per_ten
        )

        with force_every_check_outcome(success):
            deal_harm(sheet, Harm(amount=amount, damage_type=None, cause=None))

        lost = health - vitals.health
        wounds = list(Wound.objects.filter(character_sheet=sheet))
        sizes = sum(wound.damage_taken for wound in wounds)
        for wound in wounds:
            mend_wound(sheet, sheet, wound, 1000)
        mended_to = vitals.health
        assert mended_to <= health, f"stood at {health}, lost {lost}, healed to {mended_to}"
        assert sizes <= lost, f"wounds of {sizes} from a blow that took {lost} health"
        if lost:
            assert mended_to < health


def kinds_of_harm(kind: type[Harm] = Harm) -> Iterator[type[Harm]]:
    """``Harm`` and every class made from it, however deep."""
    yield kind
    for made in kind.__subclasses__():
        yield from kinds_of_harm(made)


class EveryKindOfHarm(HypothesisTestCase):
    """A rule placed in ``deal_harm`` meets every kind of harm, once and in its place."""

    def an_example(self, kind: type[Harm], sheet, amount: int) -> Harm:
        plain = {"amount": amount, "damage_type": None, "cause": None}
        examples = {
            Harm: lambda: Harm(**plain),
            SparingHarm: lambda: SparingHarm(**plain),
            SparedFall: lambda: SparedFall(**plain),
            FightHarm: lambda: FightHarm(**plain),
            Blow: lambda: blow_at(CombatParticipantFactory(character_sheet=sheet), amount),
        }
        assert kind in examples, f"{kind.__name__} is a new kind of harm: add an example of it here"
        return examples[kind]()

    @settings(max_examples=15, deadline=None)
    @given(health=st.integers(1, 120), amount=st.integers(1, 200), share=percents)
    @example(health=120, amount=1, share=100)
    @example(health=5, amount=200, share=0)
    def test_a_rule_in_deal_harm_reaches_it(self, health: int, amount: int, share: int) -> None:
        """The rule here soaks ``share`` percent of any harm, as the anima rule soaks its part."""
        soaked = amount * share // 100
        for kind in set(kinds_of_harm()):
            with self.subTest(kind=kind.__name__):
                steps, lost = self.dealt_with_a_rule(kind, health, amount, soaked)

                assert steps == ["rule", "landed", "injuries", "settled"]
                can_lose = amount if kind.can_kill else health - 1
                assert lost == min(amount - soaked, can_lose)

    def dealt_with_a_rule(
        self, kind: type[Harm], health: int, amount: int, soaked: int
    ) -> tuple[list[str], int]:
        """The order of the steps, and the health lost, with a rule that soaks ``soaked``."""
        flush_cache()
        sheet = CharacterSheetFactory()
        CharacterVitalsFactory(
            character_sheet=sheet, health=health, max_health=120, base_max_health=120
        )
        harm = self.an_example(kind, sheet, amount)
        steps: list[str] = []
        real_injuries = harm_services.roll_injuries

        def rule(_sheet, asked: Harm, _past: int) -> int:
            assert asked is harm
            steps.append("rule")
            return soaked

        def injuries(*args):
            steps.append("injuries")
            return real_injuries(*args)

        with (
            patch.object(harm_services, "_absorb", rule),
            patch.object(harm_services, "roll_injuries", injuries),
            patch.object(kind, "landed", _noting(kind.landed, "landed", steps)),
            patch.object(kind, "settled", _noting(kind.settled, "settled", steps)),
        ):
            result = deal_harm(sheet, harm)
        # A wound is sized by this, so it is the health that went, for every kind.
        assert result.health_lost == health - result.health_after
        return steps, health - result.health_after


def _noting(hook, name: str, steps: list[str]):
    """``hook`` as it is, with its turn noted in ``steps``."""

    def noted(harm: Harm, result: HarmResult) -> None:
        steps.append(name)
        hook(harm, result)

    return noted

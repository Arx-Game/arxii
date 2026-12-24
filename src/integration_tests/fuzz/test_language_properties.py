"""Fuzz: how much of a tongue a listener follows, and where studying it stops (#5697).

The rules come from ``docs/systems/species.md`` ("Language Mechanics", #2993 and #4090) and the
docstrings of ``world.species.language_services`` and ``language_progression``:

    Bands: "1-29 broken, 30-69 conversational, 70+ fluent", and nothing at 0.
    ``garble_text``: words survive or become "...", the same way every time for one seed, so a
        live line and the scene log agree; the band used is the lower of the speaker's and the
        listener's ("a broken speaker is hard for everyone").
    ``comprehension_value``: "trained plus active-condition bonuses, floored at 0". Only
        conditions count: "CharacterModifier rows from distinctions or equipment do not",
        "through the one ModifierTarget that get_for_trait returns", and an expired one "is
        skipped and never torn down". "A condition grants understanding and never speech."
    A language "stops one rating below the lowest authored TraitRatingUnlock above" her value,
        surplus dissipates, and buying the breakthrough costs its XP once and "training resumes
        from zero toward the next rating". With no lock authored it never stops.
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.mechanics.factories import (
    CharacterModifierFactory,
    ModifierCategoryFactory,
    ModifierTargetFactory,
)
from world.mechanics.models import ModifierTarget
from world.progression.factories import ExperiencePointsDataFactory
from world.progression.models import TraitRatingUnlock, TraitXPCost, XPCostChart, XPCostEntry
from world.progression.models.rewards import DevelopmentPoints, ExperiencePointsData
from world.roster.factories import grant_test_tenure
from world.species.factories import LanguageFactory, make_language_with_target
from world.species.language_constants import Fluency, fluency_band
from world.species.language_progression import (
    language_lock_rating,
    languages_at_lock,
    purchase_language_breakthrough,
)
from world.species.language_services import (
    comprehension_value,
    condition_language_bonuses,
    fluency_value,
    render_speech,
)
from world.species.models import Language
from world.traits.factories import CharacterTraitValueFactory, TraitFactory
from world.traits.models import (
    CharacterTraitChange,
    CharacterTraitValue,
    TraitChangeSource,
    TraitType,
)

ORDER = [Fluency.NONE, Fluency.BROKEN, Fluency.CONVERSATIONAL, Fluency.FLUENT]
#: What one step of a trait costs, by the ten its starting value is in.
STEP = {1: 10, 2: 15, 3: 22, 4: 33, 5: 50, 6: 75}

words = st.lists(st.text(alphabet="abcdefgh", min_size=1, max_size=6), min_size=1, max_size=16)


def band_of(value: int) -> Fluency:
    """The sentence above."""
    if value <= 0:
        return Fluency.NONE
    return (
        Fluency.BROKEN if value < 30 else Fluency.CONVERSATIONAL if value < 70 else Fluency.FLUENT
    )


class HowMuchOfALineSurvives(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.language_id = LanguageFactory(name="Probe Khatic").pk

    @property
    def language(self) -> Language:
        return Language.objects.get(pk=self.language_id)

    @settings(max_examples=30)
    @given(value=st.integers(-5, 120))
    @example(value=0)
    @example(value=1)
    @example(value=29)
    @example(value=30)
    @example(value=69)
    @example(value=70)
    def test_a_value_reads_as_its_band(self, value: int) -> None:
        assert fluency_band(value) == band_of(value)

    @settings(max_examples=30)
    @given(words=words, speaker=st.integers(1, 100), listener=st.integers(0, 100))
    @example(words=["the", "caravan", "leaves"], speaker=100, listener=100)
    @example(words=["the", "caravan", "leaves"], speaker=100, listener=0)
    @example(words=["the", "caravan", "leaves", "at", "dawn"] * 3, speaker=20, listener=100)
    @example(words=["the", "caravan", "leaves", "at", "dawn"] * 3, speaker=100, listener=50)
    def test_the_worse_of_the_two_decides_and_the_log_agrees_with_the_room(
        self, words: list[str], speaker: int, listener: int
    ) -> None:
        text = " ".join(words)

        def heard(says: int, hears: int) -> str:
            return render_speech(
                text,
                language=self.language,
                speaker_band=fluency_band(says),
                listener_value=hears,
            )

        line = heard(speaker, listener)
        assert heard(speaker, listener) == line
        # Neither side counts for more: swapped, the same words are lost.
        assert heard(listener, speaker) == line
        band = min(band_of(speaker), band_of(listener), key=ORDER.index)
        if band == Fluency.FLUENT:
            assert line == text
        elif band == Fluency.NONE:
            assert line == "..."
        else:
            # Something always gets through, in its order, and no word she did not say.
            survived = [word for word in line.split() if word != "..."]
            spoken = iter(words)
            assert survived
            assert all(word in spoken for word in survived)
            # And something is lost, in any line long enough to say so.
            if len(words) >= 12:
                assert "..." in line.split()


condition = st.tuples(st.integers(-60, 60), st.sampled_from(["active", "expired", "other tongue"]))


class WhatAConditionLendsAListener(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ModifierTarget.clear_trait_cache()
        language, first = make_language_with_target("Probe Lent Tongue")
        other, other_target = make_language_with_target("Probe Other Tongue")
        second = ModifierTargetFactory(
            name="Probe Lent Alias",
            category=ModifierCategoryFactory(name="language"),
            target_trait=language.trait,
        )
        # Two rows name the tongue; the one ``get_for_trait`` returns is the one that counts.
        target = ModifierTarget.get_for_trait(language.trait)
        cls.language_id, cls.other_id = language.pk, other.pk
        cls.target_id, cls.other_target_id = target.pk, other_target.pk
        cls.ignored_id = second.pk if target == first else first.pk

    @property
    def language(self) -> Language:
        return Language.objects.get(pk=self.language_id)

    @property
    def other(self) -> Language:
        return Language.objects.get(pk=self.other_id)

    @property
    def target(self) -> ModifierTarget:
        return ModifierTarget.objects.get(pk=self.target_id)

    @property
    def other_target(self) -> ModifierTarget:
        return ModifierTarget.objects.get(pk=self.other_target_id)

    @property
    def ignored(self) -> ModifierTarget:
        return ModifierTarget.objects.get(pk=self.ignored_id)

    @settings(max_examples=30)
    @given(
        trained=st.integers(0, 100),
        lent=st.lists(condition, max_size=3),
        alias=st.integers(0, 50),
        distinction=st.integers(0, 60),
    )
    @example(trained=20, lent=[(40, "active")], alias=0, distinction=0)
    @example(trained=20, lent=[(-50, "active")], alias=30, distinction=60)
    @example(trained=20, lent=[(60, "expired"), (40, "other tongue")], alias=0, distinction=0)
    @example(trained=20, lent=[(40, "active")], alias=30, distinction=0)
    def test_only_a_living_condition_on_this_tongue_is_added_to_what_she_learned(
        self, trained: int, lent: list[tuple[int, str]], alias: int, distinction: int
    ) -> None:
        CharacterTraitValue.flush_instance_cache(force=True)
        sheet = CharacterSheetFactory()
        if trained:
            CharacterTraitValueFactory(character=sheet, trait=self.language.trait, value=trained)
        if distinction:
            CharacterModifierFactory(character=sheet, target=self.target, value=distinction)
        held = []
        rows = [(value, kind, self.target) for value, kind in lent]
        for value, kind, target in [*rows, (alias, "active", self.ignored)]:
            template = ConditionTemplateFactory(
                default_duration_type=DurationType.INGAME_TIME
                if kind == "expired"
                else DurationType.PERMANENT
            )
            ConditionModifierEffectFactory(
                condition=template,
                modifier_target=self.other_target if kind == "other tongue" else target,
                value=value,
            )
            expires = timezone.now() - timedelta(hours=1) if kind == "expired" else None
            held.append(
                ConditionInstanceFactory(
                    target=sheet.character, condition=template, expires_at=expires
                )
            )

        bonus = sum(value for value, kind in lent if kind == "active")
        elsewhere = sum(value for value, kind in lent if kind == "other tongue")
        assert comprehension_value(sheet, self.language) == max(0, trained + bonus)
        assert comprehension_value(sheet, self.other) == max(0, elsewhere)
        # Understanding is lent; what she can speak and teach is what she learned.
        assert fluency_value(sheet, self.language) == trained
        # The sheet's temporary rows say the same, and name where each came from.
        listed = condition_language_bonuses(sheet)
        assert {pk: row.total for pk, row in listed.items()} == {
            language.pk: total
            for language, total in ((self.language, bonus), (self.other, elsewhere))
            if total
        }
        if bonus:
            assert set(listed[self.language.pk].sources) == {
                instance.condition.name
                for instance, (value, kind) in zip(held, lent, strict=False)
                if kind == "active" and value
            }
        # Reading never tears an expired condition down.
        assert ConditionInstance.objects.filter(target=sheet.character).count() == len(held)


class WhereStudyingStops(HypothesisTestCase):
    @staticmethod
    def _ledger_at(value: int) -> int:
        return sum(STEP[step // 10] for step in range(10, value))

    @settings(max_examples=30)
    @given(
        start=st.integers(10, 50),
        locks=st.sets(st.integers(12, 55), max_size=3),
        points=st.integers(1, 900),
        purse=st.integers(0, 150),
    )
    @example(start=18, locks={20}, points=900, purse=60)
    @example(start=18, locks=set(), points=40, purse=60)
    @example(start=19, locks={20, 30}, points=900, purse=150)
    @example(start=29, locks={30}, points=5, purse=59)
    def test_it_parks_below_each_lock_until_the_lock_is_bought_once(
        self, start: int, locks: set[int], points: int, purse: int
    ) -> None:
        for model in (CharacterTraitValue, DevelopmentPoints, ExperiencePointsData):
            model.flush_instance_cache(force=True)
        trait = TraitFactory(trait_type=TraitType.LANGUAGE)
        language = LanguageFactory(name=trait.name, trait=trait)
        price = 60
        chart = XPCostChart.objects.create(name=f"{trait.name} chart")
        for lock in locks:
            XPCostEntry.objects.create(chart=chart, level=lock, xp_cost=price)
            TraitRatingUnlock.objects.create(trait=trait, target_rating=lock)
        TraitXPCost.objects.create(trait=trait, cost_chart=chart)
        account = AccountFactory()
        sheet = CharacterSheetFactory()
        grant_test_tenure(sheet, account)
        ExperiencePointsDataFactory(account=account, total_earned=purse, total_spent=0)
        CharacterTraitValue.objects.create(character=sheet, trait=trait, value=start)
        ledger = DevelopmentPoints.objects.create(
            character_sheet=sheet, trait=trait, total_earned=self._ledger_at(start)
        )

        def study(value: int, earned: int) -> tuple[int, int]:
            """Where ``points`` more take her, and what her ledger holds after."""
            earned += points
            stop = min((lock - 1 for lock in locks if lock > value), default=None)
            while (stop is None or value < stop) and self._ledger_at(value + 1) <= earned:
                value += 1
            return value, self._ledger_at(value) if value == stop else earned

        def holds() -> tuple[int, int]:
            row = CharacterTraitValue.objects.get(character=sheet, trait=trait)
            return row.value, DevelopmentPoints.objects.get(pk=ledger.pk).total_earned

        ledger.award_points(points)
        value, earned = study(start, self._ledger_at(start))
        assert holds() == (value, earned)

        parked = value + 1 in locks
        assert language_lock_rating(sheet, language) == (value + 1 if parked else None)
        assert [
            (row.language, row.next_rating, row.xp_cost) for row in languages_at_lock(sheet)
        ] == ([(language, value + 1, price)] if parked else [])

        changes = CharacterTraitChange.objects.filter(character_sheet=sheet, trait=trait).count()
        bought, line = purchase_language_breakthrough(sheet, language)
        assert bought == (parked and purse >= price)
        spent = ExperiencePointsData.objects.get(account=account).total_spent
        assert spent == (price if bought else 0)
        if not parked:
            assert line == f"Your {language.name} is not waiting at a breakthrough."
        elif not bought:
            assert "Insufficient XP" in line
        if not bought:
            assert holds() == (value, earned)
            return

        # The lock's own rating, one change on the record, and study starts from nothing there.
        assert holds() == (value + 1, self._ledger_at(value + 1))
        assert (
            CharacterTraitChange.objects.filter(character_sheet=sheet, trait=trait).count()
            == changes + 1
        )
        change = CharacterTraitChange.objects.filter(character_sheet=sheet, trait=trait).latest(
            "pk"
        )
        assert (change.old_value, change.new_value, change.source) == (
            value,
            value + 1,
            TraitChangeSource.XP_BREAKTHROUGH,
        )
        if value + 2 not in locks:
            # Asked for again at once, it is not sold twice.
            assert purchase_language_breakthrough(sheet, language) == (
                False,
                f"Your {language.name} is not waiting at a breakthrough.",
            )
            assert ExperiencePointsData.objects.get(account=account).total_spent == price
        DevelopmentPoints.objects.get(pk=ledger.pk).award_points(points)
        assert holds() == study(value + 1, self._ledger_at(value + 1))

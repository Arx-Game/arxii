"""Properties of held thread perks and of the rows that name a perk (#4458).

Rules from the spec:

    "A refunded row is not a held perk: it spends no points, applies nothing and does not
    meet another perk's ``requires``. One queryset method, ``held()``, leaves refunded rows
    out, and every reader of held perks goes through it."

    "``AbstractUnlockRequirement`` gains a fifth target, ``thread_perk``, beside its four
    existing ones."

    "A row with no role belongs to its ``focus_pick`` alone." ... "A check constraint requires
    a role or a perk."
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.achievements.factories import AchievementFactory
from world.classes.factories import CharacterClassFactory, PathFactory
from world.covenants.models import VowSituationalPerk
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind
from world.magic.factories import (
    TechniqueFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.models.perks import ThreadPerkHolding
from world.progression.models import AchievementRequirement, ClassLevelUnlock


def _class_level_unlock() -> ClassLevelUnlock:
    return ClassLevelUnlock.objects.create(character_class=CharacterClassFactory(), target_level=2)


class ThreadPerkHoldingHeldTests(HypothesisTestCase):
    """``held()`` never returns a refunded holding."""

    @given(refunded=st.lists(st.booleans(), min_size=0, max_size=6))
    @settings(max_examples=25, deadline=None)
    def test_held_never_returns_a_refunded_row(self, refunded: list[bool]) -> None:
        thread = ThreadFactory()
        expected_held: set[int] = set()
        for was_refunded in refunded:
            holding = ThreadPerkHoldingFactory(
                thread=thread,
                perk=ThreadPerkFactory(),
                refunded_at=timezone.now() if was_refunded else None,
            )
            if not was_refunded:
                expected_held.add(holding.pk)

        held = ThreadPerkHolding.objects.filter(thread=thread).held()

        assert all(row.refunded_at is None for row in held)
        assert {row.pk for row in held} == expected_held
        # A refund keeps the row, so every holding is still in the table.
        assert ThreadPerkHolding.objects.filter(thread=thread).count() == len(refunded)

    @given(refunded=st.lists(st.booleans(), min_size=1, max_size=4))
    @settings(max_examples=10, deadline=None)
    def test_the_manager_exposes_held_too(self, refunded: list[bool]) -> None:
        thread = ThreadFactory()
        for was_refunded in refunded:
            ThreadPerkHoldingFactory(
                thread=thread,
                perk=ThreadPerkFactory(),
                refunded_at=timezone.now() if was_refunded else None,
            )
        held_ids = set(ThreadPerkHolding.objects.held().values_list("pk", flat=True))
        for row in ThreadPerkHolding.objects.filter(thread=thread):
            assert (row.pk in held_ids) == (row.refunded_at is None)


class UnlockRequirementPerkTargetTests(HypothesisTestCase):
    """A requirement row names exactly one target, and ``thread_perk`` is one of them."""

    @given(extra=st.sampled_from(["technique", "path", "class_level_unlock"]))
    @settings(max_examples=6, deadline=None)
    def test_a_perk_target_plus_a_second_target_is_refused(self, extra: str) -> None:
        others = {
            "technique": TechniqueFactory,
            "path": PathFactory,
            "class_level_unlock": _class_level_unlock,
        }
        row = AchievementRequirement(
            achievement=AchievementFactory(),
            thread_perk=ThreadPerkFactory(),
            **{extra: others[extra]()},
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            row.save()

    @given(active=st.booleans())
    @settings(max_examples=4, deadline=None)
    def test_a_perk_target_alone_saves(self, active: bool) -> None:
        perk = ThreadPerkFactory()
        row = AchievementRequirement.objects.create(
            achievement=AchievementFactory(), thread_perk=perk, is_active=active
        )
        assert row.thread_perk_id == perk.pk

    def test_a_row_with_no_target_is_refused(self) -> None:
        row = AchievementRequirement(achievement=AchievementFactory())
        with self.assertRaises(IntegrityError), transaction.atomic():
            row.save()


class VowSituationalPerkOwnerTests(HypothesisTestCase):
    """A situational perk row has a role, a perk, or both, never neither."""

    @given(magnitude=st.integers(1, 40))
    @settings(max_examples=8, deadline=None)
    def test_a_row_with_neither_role_nor_perk_is_refused(self, magnitude: int) -> None:
        row = VowSituationalPerk(
            covenant_role=None,
            focus_pick=None,
            name=f"Owner-less {magnitude}",
            beneficiary=PerkBeneficiary.SELF,
            effect_kind=PerkEffectKind.POWER_BONUS,
            magnitude_tenths=magnitude,
            announce_template="{holder} is ready.",
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            row.save()

    @given(magnitude=st.integers(1, 40))
    @settings(max_examples=8, deadline=None)
    def test_a_row_with_only_a_perk_saves(self, magnitude: int) -> None:
        perk = ThreadPerkFactory()
        row = VowSituationalPerk.objects.create(
            covenant_role=None,
            focus_pick=perk,
            name=f"Perk-only {magnitude}",
            beneficiary=PerkBeneficiary.SELF,
            effect_kind=PerkEffectKind.POWER_BONUS,
            magnitude_tenths=magnitude,
            announce_template="{holder} is ready.",
        )
        assert row.covenant_role_id is None
        assert row.focus_pick_id == perk.pk

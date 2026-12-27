"""Fuzz: gaining, pricing and choosing distinctions.

The rules, from ``docs/systems/distinctions.md``:

- Acquisition: with no rank asked, a grant "advances one step: 1 for a brand-new grant;
  current.rank + 1 (clamped to distinction.max_rank ...) for an existing holder". An explicit
  rank "sets/raises only - never lowers". The origin "is never rewritten by a rank-up". Each
  change of rank re-reads the modifier and "tops off a rank-scaled flat seed", and "a rank-down
  never claws back". The condition a card gives comes once ("a rank-up gives nothing more").
- Exclusion: ``mutually_exclusive_with`` is symmetrical, and a parent marked
  ``variants_are_mutually_exclusive`` allows one of its variants. The in-play grant and the
  character-creation draft enforce the same two rules.
- Price of a sheet update: "adding a beneficial distinction (positive cost_per_rank) costs XP;
  adding a detrimental one (negative cost_per_rank) is free; removing is the inverse".
- Draft: a sync replaces "every CHOICE-arrival distinction on the draft in one call", each
  priced ``cost_per_rank * rank``.
- Card text (``_generate_effect_text``): a stat's number is divided by 10, a percentage has
  "%", several ranks are joined with "/".
"""

from __future__ import annotations

from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_creation.constants import OfferChapter
from world.character_creation.factories import CharacterDraftFactory, DistinctionOfferFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.distinctions.exceptions import DistinctionExclusionError
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.models import CharacterDistinction, SheetUpdateRequest
from world.distinctions.serializers import DistinctionListSerializer
from world.distinctions.services import (
    compute_sheet_update_xp_cost,
    create_sheet_update_request,
    grant_distinction,
)
from world.distinctions.types import (
    DistinctionOrigin,
    SheetUpdateRequestStatus,
    SheetUpdateRequestType,
)
from world.magic.factories import DistinctionResonanceGrantFactory, ResonanceFactory
from world.magic.models import CharacterResonance
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import CharacterModifier

_MAX_RANK = 4
_PER_RANK = 5
_SEED_PER_RANK = 10
_ORIGINS = st.sampled_from(
    [DistinctionOrigin.GM_AWARD, DistinctionOrigin.UNLOCK_PURCHASE, DistinctionOrigin.STAFF]
)


class GrantSequenceProperties(HypothesisTestCase):
    """Any run of grants of one card to one character lands where the ladder says."""

    @settings(max_examples=30)
    @given(
        grants=st.lists(
            st.tuples(st.none() | st.integers(1, _MAX_RANK), _ORIGINS), min_size=1, max_size=7
        )
    )
    @example(grants=[(None, DistinctionOrigin.GM_AWARD)])
    @example(grants=[(2, DistinctionOrigin.GM_AWARD), (1, DistinctionOrigin.STAFF)])
    @example(grants=[(4, DistinctionOrigin.GM_AWARD), (None, DistinctionOrigin.STAFF)])
    @example(
        grants=[
            (None, DistinctionOrigin.GM_AWARD),
            (None, DistinctionOrigin.STAFF),
            (4, DistinctionOrigin.STAFF),
        ]
    )
    def test_rank_origin_bonus_seed_and_condition(self, grants) -> None:
        sheet = CharacterSheetFactory()
        spotless = ConditionTemplateFactory()
        card = DistinctionFactory(max_rank=_MAX_RANK, granted_condition=spotless)
        target = ModifierTargetFactory()
        DistinctionEffectFactory(distinction=card, target=target, value_per_rank=_PER_RANK)
        resonance = ResonanceFactory()
        DistinctionResonanceGrantFactory(
            distinction=card, resonance=resonance, flat_amount_per_rank=_SEED_PER_RANK
        )

        rank = 0
        for asked, origin in grants:
            rank = min(rank + 1, _MAX_RANK) if asked is None else max(rank, asked)
            grant_distinction(sheet, card, origin=origin, rank=asked)

            held = CharacterDistinction.objects.get(character=sheet, distinction=card)
            self.assertEqual((held.rank, held.origin), (rank, grants[0][1]))
            modifier = CharacterModifier.objects.get(character=sheet, target=target)
            self.assertEqual(modifier.value, _PER_RANK * rank)
            pool = CharacterResonance.objects.get(character_sheet=sheet, resonance=resonance)
            self.assertEqual(pool.lifetime_earned, _SEED_PER_RANK * rank)
            self.assertEqual(
                ConditionInstance.objects.filter(
                    target=sheet.character, condition=spotless, resolved_at__isnull=True
                ).count(),
                1,
            )


class ExclusionProperties(HypothesisTestCase):
    """Two cards either share a character or do not, whichever comes first and by any door."""

    @settings(max_examples=30)
    @given(
        tie=st.sampled_from(["none", "mutual", "variants_exclusive", "variants_free"]),
        second_first=st.booleans(),
        named_by_second=st.booleans(),
    )
    @example(tie="mutual", second_first=False, named_by_second=False)
    @example(tie="mutual", second_first=True, named_by_second=False)
    @example(tie="variants_exclusive", second_first=False, named_by_second=False)
    @example(tie="variants_free", second_first=False, named_by_second=False)
    @example(tie="mutual", second_first=False, named_by_second=True)
    def test_the_same_pairs_are_refused_in_play_and_on_a_draft(
        self, tie, second_first, named_by_second
    ) -> None:
        parent = None
        if tie.startswith("variants"):
            parent = DistinctionFactory(
                variants_are_mutually_exclusive=(tie == "variants_exclusive")
            )
        alpha, beta = (DistinctionFactory(parent_distinction=parent, max_rank=2) for _ in range(2))
        if tie == "mutual":
            namer, named = (beta, alpha) if named_by_second else (alpha, beta)
            namer.mutually_exclusive_with.add(named)
        first, second = (beta, alpha) if second_first else (alpha, beta)
        refused = tie in {"mutual", "variants_exclusive"}
        words = "mutually exclusive with" if tie == "mutual" else "Can only select one"

        sheet = CharacterSheetFactory()
        grant_distinction(sheet, first, origin=DistinctionOrigin.GM_AWARD)
        if refused:
            with self.assertRaises(DistinctionExclusionError) as caught:
                grant_distinction(sheet, second, origin=DistinctionOrigin.GM_AWARD)
            self.assertIn(words, caught.exception.user_message)
        else:
            grant_distinction(sheet, second, origin=DistinctionOrigin.GM_AWARD)
        self.assertEqual(
            CharacterDistinction.objects.filter(character=sheet).count(), 1 if refused else 2
        )
        # The card already held may always rank up: it is not in its own way.
        self.assertEqual(grant_distinction(sheet, first, origin=DistinctionOrigin.GM_AWARD).rank, 2)

        desk = _DraftDesk()
        self.assertEqual(desk.add(first).status_code, 201)
        added = desk.add(second)
        self.assertEqual(added.status_code, 400 if refused else 201, added.content)
        if refused:
            self.assertIn(words, added.data["detail"])
            if tie == "mutual":
                # The one lock pattern (#4979): it names the pick that is in the way.
                self.assertEqual(
                    added.data["detail"],
                    f"Unavailable because mutually exclusive with {first.name}.",
                )
        synced = desk.sync([(first, 1), (second, 1)])
        self.assertEqual(synced.status_code, 400 if refused else 200, synced.content)
        if refused:
            self.assertIn(words, synced.data["detail"])
            # A swap is how a player crosses the wall: the old card leaves as the new arrives.
            swapped = desk.swap(first, second)
            self.assertEqual(swapped.status_code, 200, swapped.content)
            self.assertEqual(desk.held(), {second.pk: (1, second.cost_per_rank)})


class SheetUpdatePriceProperties(HypothesisTestCase):
    """What a request to add or drop a card is stamped to cost."""

    @settings(max_examples=30)
    @given(cost=st.integers(-60, 60), rank=st.integers(1, _MAX_RANK))
    @example(cost=10, rank=1)
    @example(cost=-50, rank=1)
    @example(cost=-5, rank=3)
    @example(cost=5, rank=3)
    def test_gains_cost_and_losses_are_free(self, cost, rank) -> None:
        sheet = CharacterSheetFactory()
        card = DistinctionFactory(cost_per_rank=cost, max_rank=_MAX_RANK)

        asked = create_sheet_update_request(
            sheet,
            SheetUpdateRequestType.DISTINCTION_ADD,
            justification="Story reason",
            target_distinction=card,
        )
        self.assertEqual(asked.xp_cost, max(0, cost))
        self.assertEqual(asked.status, SheetUpdateRequestStatus.PENDING)
        self.assertEqual(
            compute_sheet_update_xp_cost(SheetUpdateRequestType.DISTINCTION_ADD, card, rank),
            cost * rank if cost > 0 else 0,
        )

        held = grant_distinction(sheet, card, origin=DistinctionOrigin.GM_AWARD, rank=rank)
        dropped = create_sheet_update_request(
            sheet,
            SheetUpdateRequestType.DISTINCTION_REMOVE,
            justification="Story reason",
            target_character_distinction=held,
        )
        self.assertEqual(dropped.xp_cost, -cost * rank if cost < 0 else 0)
        self.assertEqual(SheetUpdateRequest.objects.filter(character_sheet=sheet).count(), 2)


class _DraftDesk:
    """One player's draft, worked through the REST endpoints character creation uses."""

    def __init__(self) -> None:
        account = AccountFactory()
        self.draft = CharacterDraftFactory(account=account, draft_data={})
        self.client = APIClient()
        self.client.force_authenticate(user=account)
        self.url = f"/api/distinctions/drafts/{self.draft.pk}/distinctions/"
        self._offers: dict[int, int] = {}

    def offer(self, card) -> int:
        if card.pk not in self._offers:
            self._offers[card.pk] = DistinctionOfferFactory(
                distinction=card, chapter=OfferChapter.APPEARANCE
            ).pk
        return self._offers[card.pk]

    def add(self, card, **extra):
        body = {"distinction_id": card.pk, "offer_id": self.offer(card), **extra}
        return self.client.post(self.url, body, format="json")

    def drop(self, card):
        return self.client.delete(f"{self.url}{card.pk}/")

    def swap(self, old, new):
        body = {"remove_id": old.pk, "add_id": new.pk, "offer_id": self.offer(new)}
        return self.client.post(f"{self.url}swap/", body, format="json")

    def sync(self, picks):
        body = {
            "distinctions": [
                {"id": card.pk, "rank": rank, "offer_id": self.offer(card)} for card, rank in picks
            ]
        }
        return self.client.put(f"{self.url}sync/", body, format="json")

    def held(self) -> dict[int, tuple[int, int]]:
        """What a fresh read of the draft lists: rank and price by card."""
        rows = self.client.get(self.url).data
        return {row["distinction_id"]: (row["rank"], row["cost"]) for row in rows}


_PICKS = st.dictionaries(st.integers(0, 2), st.integers(-1, _MAX_RANK + 1), max_size=3)


class DraftPicksProperties(HypothesisTestCase):
    """A draft lists exactly the last picks the server took, each at its price."""

    @settings(max_examples=30)
    @given(costs=st.tuples(*[st.integers(-20, 20)] * 3), syncs=st.lists(_PICKS, max_size=4))
    @example(costs=(10, 5, -5), syncs=[{0: 2, 1: 1}, {1: 1}, {}])
    @example(costs=(10, 5, -5), syncs=[{0: 1}, {0: _MAX_RANK + 1}, {1: 0}])
    def test_a_sync_replaces_the_list_or_changes_nothing(self, costs, syncs) -> None:
        cards = [DistinctionFactory(cost_per_rank=cost, max_rank=_MAX_RANK) for cost in costs]
        desk = _DraftDesk()
        self.assertEqual(desk.held(), {})
        expected: dict[int, tuple[int, int]] = {}
        for picks in syncs:
            response = desk.sync([(cards[index], rank) for index, rank in picks.items()])
            allowed = all(1 <= rank <= _MAX_RANK for rank in picks.values())
            self.assertEqual(response.status_code, 200 if allowed else 400, response.content)
            if allowed:
                expected = {
                    cards[index].pk: (rank, costs[index] * rank) for index, rank in picks.items()
                }
            self.assertEqual(desk.held(), expected)

    @settings(max_examples=30)
    @given(
        cost=st.integers(-20, 20),
        rank=st.none() | st.integers(-1, _MAX_RANK + 1),
        active=st.booleans(),
    )
    @example(cost=10, rank=None, active=True)
    @example(cost=10, rank=2, active=True)
    @example(cost=10, rank=5, active=True)
    @example(cost=10, rank=1, active=False)
    def test_one_card_is_added_once_and_taken_off(self, cost, rank, active) -> None:
        card = DistinctionFactory(cost_per_rank=cost, max_rank=_MAX_RANK, is_active=active)
        desk = _DraftDesk()
        self.assertEqual(desk.drop(card).status_code, 404)

        added = desk.add(card, **({} if rank is None else {"rank": rank}))
        taken = 1 if rank is None else rank
        if not active:
            self.assertEqual(added.status_code, 404)
            offer = desk.offer(card)
            for unusable in (card.pk, card.pk + 100_000):
                synced = desk.client.put(
                    f"{desk.url}sync/",
                    {"distinctions": [{"id": unusable, "rank": 1, "offer_id": offer}]},
                    format="json",
                )
                self.assertEqual(synced.status_code, 400)
                self.assertIn("not found or inactive", synced.data["detail"])
        elif not 1 <= taken <= _MAX_RANK:
            self.assertEqual(added.status_code, 400)
            self.assertIn("Rank must be between", added.data["detail"])
        else:
            self.assertEqual(added.status_code, 201, added.content)
            self.assertEqual(desk.held(), {card.pk: (taken, cost * taken)})
            again = desk.add(card)
            self.assertEqual(again.status_code, 400)
            self.assertIn("already on draft", again.data["detail"])
            self.assertEqual(desk.drop(card).status_code, 204)
        self.assertEqual(desk.held(), {})


class EffectWordsProperties(HypothesisTestCase):
    """The line a card prints for what it does."""

    @settings(max_examples=30)
    @given(
        category=st.sampled_from(
            [("stat", 10, ""), ("resonance", 1, ""), ("goal_percent", 1, "%")]
        ),
        shown=st.lists(st.integers(-30, 30), min_size=1, max_size=_MAX_RANK),
        max_rank=st.integers(1, _MAX_RANK),
        written=st.sampled_from(["", "Grants superhuman strength"]),
        as_floats=st.booleans(),
    )
    @example(
        category=("goal_percent", 1, "%"),
        shown=[100, 200, 300],
        max_rank=3,
        written="",
        as_floats=False,
    )
    @example(category=("stat", 10, ""), shown=[1, 2, 3], max_rank=3, written="", as_floats=True)
    @example(category=("stat", 10, ""), shown=[-1], max_rank=3, written="", as_floats=False)
    @example(category=("resonance", 1, ""), shown=[5], max_rank=3, written="", as_floats=False)
    @example(
        category=("stat", 10, ""),
        shown=[1],
        max_rank=1,
        written="Grants superhuman strength",
        as_floats=False,
    )
    def test_the_line_reads_as_the_rules_say(
        self, category, shown, max_rank, written, as_floats
    ) -> None:
        assume(len({value >= 0 for value in shown}) == 1)  # a card's ranks pull one way
        name, scale, suffix = category
        target = ModifierTargetFactory(name="Praedari", category=ModifierCategoryFactory(name=name))
        stored = [value * scale for value in shown]
        numbers = (
            {"value_per_rank": stored[0], "scaling_values": []}
            if len(stored) == 1
            else {
                "value_per_rank": None,
                "scaling_values": [float(value) for value in stored] if as_floats else stored,
            }
        )
        effect = DistinctionEffectFactory(
            distinction=DistinctionFactory(max_rank=max_rank),
            target=target,
            description=written,
            **numbers,
        )

        summary = DistinctionListSerializer(effect.distinction).data["effects_summary"]

        sign = "+" if shown[0] >= 0 else ""
        line = f"{sign}{'/'.join(str(value) for value in shown)}{suffix} Praedari"
        self.assertEqual([row["text"] for row in summary], [written or line])

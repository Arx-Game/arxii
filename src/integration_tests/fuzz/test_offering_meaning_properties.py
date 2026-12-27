"""Fuzz: what a thing given up, worn or carried means to a being (#5697).

The rules come from ``docs/systems/worship.md`` ("Sacrifices count by meaning", "Requested
items", "What she wears counts with her gods", "Keepsakes and a Relic ease the call"),
``docs/systems/items.md`` ("Item meaning") and the docstrings of ``worn_services``:

    Meaning: own work is 1 point; carried is "1 at sacrifice_min_carried_days" (14), "+1 per
        sacrifice_carried_days_per_point after" (90), "at most sacrifice_carried_max_points" (3),
        and "counts only with another signal", so a bought thing means nothing.
    Sacrifice: "An item with 0 points is given up with no roll, no favor, no pool grant and no
        use of the weekly limit." The roll is "eased by points x sacrifice_ease_per_point" (10),
        "never below Trivial". The awards are "6 / 4 / 2 / 0 / 0". "At most
        sacrifices_per_week" (3) "items with points count ... items past it are given up for
        nothing, and a Critical Failure closes the being's hand to that character until the next
        week." "Every counted item grants effective points x offering_pool_per_point" (5)
        "whatever the roll". A favored facet doubles the points.
    Requests: "an item fills a request only when its template's value is within that ceiling"
        (5); each request is filled "until its quantity is filled"; the item "rolls even with no
        history of its own, and a Critical Failure on that roll lands as Failure"; an item past
        the week's limit "counted for nothing, so it filled nothing".
    Rites: an item given up in a rite eases it by "rite_ease_per_point" (3) a point, "at most
        rite_items_counted" (3) "items, each using one of the week's sacrifice slots".
    Worn: points "capped at worn_item_max_points" times "the best matching facet's
        invocation_ease_points"; "At most worn_items_counted" (3) "pieces count, highest meaning
        first"; all ease "capped at invocation_meaning_ease_max"; "The same points times
        earning_bonus_percent raise earning_rate". A sacrifice does not read what is worn.
    Carried: a keepsake of the being is worth "the subject and the +2 match" (3) "once its wait
        has passed", a Relic its ``invocation_points``, each times
        ``invocation_ease_per_keepsake_point`` (3).
    Resonance fed: "One point per resonance_fed_per_point" (10) "fed in each resonance, doubled
        where the being favors it, up to resonance_fed_max_points" (3), only "to this holder's
        sheet on or after held_since", only "through facets still on the item", harvested or not,
        and "counted only alongside another signal besides carried".
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from integration_tests.fuzz.worship_rows import (
    SACRIFICE_AWARD,
    TIERS,
    carried_item,
    forget_rows,
    make_shrine,
    tier,
)
from world.ceremonies.models import CeremonyOffering
from world.ceremonies.services import sacrifice_items
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import (
    force_check_outcome,
    force_every_check_outcome,
    set_size_worths,
)
from world.game_clock.week_services import advance_game_week
from world.items.constants import BodyRegion, EquipmentLayer, KeepsakeSubject, MeaningSignalKind
from world.items.factories import (
    EquippedItemFactory,
    ItemFacetFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    KeepsakeFactory,
    TemplateSlotFactory,
)
from world.items.models import ItemInstance
from world.items.services.equip import unequip_item
from world.items.services.facets import remove_facet_from_item
from world.items.services.meaning import item_meaning
from world.magic.constants import GainSource, TrickleSource
from world.magic.factories import FacetFactory, ResonanceFactory, TrickleAccrualFactory
from world.magic.models import Facet, ResonanceGrant
from world.scenes.models import Scene
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.worship.constants import BeingResonanceTier
from world.worship.factories import (
    BeingFacetFactory,
    BeingResonanceFactory,
    DevotionConfigFactory,
    DevotionStandingFactory,
    RequestedItemFactory,
    WorshippedBeingFactory,
)
from world.worship.favor_services import earning_rate
from world.worship.invocation_services import (
    get_devotion_config,
    invocation_difficulty,
    invoke_favor,
)
from world.worship.models import (
    DevotionStanding,
    Pledge,
    Relic,
    WorshippedBeing,
    WorshipRite,
)
from world.worship.pledge_services import (
    earning_rate_breakdown,
    open_pledge_for,
    take_pledge,
)
from world.worship.request_services import request_lines
from world.worship.rite_services import perform_worship_rite
from world.worship.sacrifice_services import sacrifice_difficulty, sacrifice_slots_left
from world.worship.worn_services import worn_meaning

#: What each kind of offering means: bought is nothing, made is own work and carried, and a
#: favored facet doubles it.
POINTS = {"bought": 0, "made": 2, "made with silk": 4}
WEEKLY_LIMIT = 3
CHEAP = 5


class _AtTheShrine(HypothesisTestCase):
    """Ombrin's Chosen, who earns at 200%. The words are 10 points a rank at level 1, so
    Daunting is 40 and Trivial -40 (``set_size_worths``)."""

    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        cls.rows = make_shrine()
        set_size_worths()

    def _sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.rows.sheet)

    def _being(self) -> WorshippedBeing:
        return WorshippedBeing.objects.get(pk=self.rows.being)

    def _favor(self) -> int:
        return DevotionStanding.objects.values_list("favor", flat=True).get(
            character_sheet=self.rows.sheet, being=self.rows.being
        )

    def _pool(self) -> int:
        return WorshippedBeing.objects.values_list("resonance_pool", flat=True).get(
            pk=self.rows.being
        )

    def _sacrifice(self, item: ItemInstance, result: str):
        with force_check_outcome(tier(result)) as capture:
            sacrifice_items(self._sheet(), [item])
        assert ItemInstance.objects.get(pk=item.pk).destroyed_at is not None
        return CeremonyOffering.objects.latest("pk"), capture


class GivingThingsUp(_AtTheShrine):
    @settings(max_examples=25)
    @given(
        gifts=st.lists(
            st.one_of(
                st.just("a new week"),
                st.tuples(st.sampled_from(sorted(POINTS)), st.sampled_from(TIERS)),
            ),
            min_size=1,
            max_size=6,
        ),
        price=st.sampled_from([1, 9000]),
    )
    @example(gifts=[("bought", "Critical Success")] * 4 + [("made", "Success")], price=9000)
    @example(gifts=[("made", "Success")] * 4, price=1)
    @example(gifts=[("made", "Critical Failure"), ("made", "Critical Success")], price=1)
    @example(
        gifts=[("made", "Critical Failure"), "a new week", ("made", "Critical Success")], price=1
    )
    @example(gifts=[("made", "Partial Success"), ("made with silk", "Failure")], price=1)
    @example(gifts=[("made with silk", "Critical Success")] * 3, price=1)
    def test_meaning_rolls_and_pays_until_the_limit_or_a_botch(
        self, gifts: list[str | tuple[str, str]], price: int
    ) -> None:
        forget_rows()
        silk = Facet.objects.get(pk=self.rows.silk)
        favor, pool, slots = 0, self._pool(), WEEKLY_LIMIT
        for gift in gifts:
            if gift == "a new week":
                advance_game_week()
                slots = WEEKLY_LIMIT
                continue
            kind, result = gift
            item = carried_item(
                self._sheet(),
                made=kind != "bought",
                facet=silk if "silk" in kind else None,
                template__value=price,
            )
            offering, capture = self._sacrifice(item, result)
            counts = POINTS[kind] > 0 and slots > 0
            assert offering.counted == counts
            assert (capture.check_type is not None) == counts
            if counts:
                # Daunting 40, less the Chosen's 30, less her favor's 15 or 30, less 10 a point.
                eased = 30 + (30 if favor >= 60 else 15 if favor >= 30 else 0) + 10 * POINTS[kind]
                assert capture.target_difficulty == max(40 - eased, -40)
                assert offering.outcome_tier.name == result
                favor += 2 * SACRIFICE_AWARD[result]
                pool += 5 * POINTS[kind]
                slots = 0 if result == "Critical Failure" else slots - 1
            else:
                assert offering.outcome_tier is None
            assert offering.signals.exists() == (kind != "bought")
            assert (self._favor(), self._pool()) == (favor, pool)
            assert sacrifice_slots_left(self._sheet(), self._being()) == slots

    @settings(max_examples=25)
    @given(
        kinds=st.lists(st.sampled_from(sorted(POINTS)), min_size=1, max_size=5),
        result=st.sampled_from(TIERS),
    )
    @example(kinds=["bought", "made", "made", "made", "made"], result="Success")
    @example(kinds=["made", "made"], result="Critical Failure")
    def test_things_given_up_together_share_the_weeks_limit(
        self, kinds: list[str], result: str
    ) -> None:
        forget_rows()
        silk = Facet.objects.get(pk=self.rows.silk)
        items = [
            carried_item(
                self._sheet(), made=kind != "bought", facet=silk if "silk" in kind else None
            )
            for kind in kinds
        ]
        with force_every_check_outcome(tier(result)):
            given_up = sacrifice_items(self._sheet(), items)

        slots, counted = WEEKLY_LIMIT, []
        for kind in kinds:
            counted.append(POINTS[kind] > 0 and slots > 0)
            if counted[-1]:
                slots = 0 if result == "Critical Failure" else slots - 1
        paid = [2 * SACRIFICE_AWARD[result] if counts else 0 for counts in counted]
        assert [item.credited for item in given_up.items] == paid
        offered = CeremonyOffering.objects.order_by("pk")
        assert list(offered.values_list("counted", flat=True)) == counted
        assert self._favor() == sum(paid)

    @settings(max_examples=25)
    @given(
        by_template=st.booleans(),
        quantity=st.integers(1, 2),
        points=st.integers(1, 4),
        gifts=st.lists(
            st.one_of(
                st.just("a new week"),
                st.tuples(
                    st.booleans(),
                    st.sampled_from([2, CHEAP, CHEAP + 1]),
                    st.booleans(),
                    st.booleans(),
                ),
            ),
            min_size=1,
            max_size=5,
        ),
    )
    # (is what was asked for, its value, her own work, the roll botches)
    @example(True, 1, 3, [(True, 2, False, True), (True, 2, False, False)])
    @example(False, 2, 2, [(True, 6, False, False), (True, 5, False, False)])
    @example(True, 1, 3, [(True, 2, True, False), (False, 2, True, True)])
    @example(
        True,
        1,
        3,
        [(False, 2, True, False)] * 3
        + [(True, 2, False, False), "a new week", (True, 2, False, True)],
    )
    @example(True, 1, 3, [(False, 2, False, False)])
    @example(True, 1, 3, [(True, 50, False, False)])
    def test_what_the_pledge_asks_for_counts_until_it_is_filled_and_never_botches(
        self,
        by_template: bool,
        quantity: int,
        points: int,
        gifts: list[str | tuple[bool, int, bool, bool]],
    ) -> None:
        forget_rows()
        take_pledge(self._sheet(), Pledge.objects.get(pk=self.rows.pledge))
        wolf, asked = FacetFactory(name="Wolf"), ItemTemplateFactory(value=2)
        what = {"item_template": asked} if by_template else {"item_template": None, "facet": wolf}
        RequestedItemFactory(pledge_id=self.rows.pledge, quantity=quantity, points=points, **what)
        RequestedItemFactory(points=4, quantity=9, **what)  # another pledge's never eases hers
        given, slots = 0, WEEKLY_LIMIT
        for gift in gifts:
            if gift == "a new week":
                advance_game_week()
                slots = WEEKLY_LIMIT
                continue
            wanted, value, made, botches = gift
            template = asked if wanted and by_template else ItemTemplateFactory()
            template.value = value  # a template may grow dear after it was asked for
            template.save(update_fields=["value"])
            item = carried_item(
                self._sheet(),
                made=made,
                facet=wolf if wanted and not by_template else None,
                template=template,
            )
            favor = self._favor()
            offering, capture = self._sacrifice(item, "Critical Failure" if botches else "Success")
            assert offering.pledge_details_id == open_pledge_for(self._sheet()).pk
            fills = wanted and value <= CHEAP and given < quantity
            counts = (fills or made) and slots > 0
            assert offering.counted == counts
            assert (capture.check_type is not None) == counts
            if counts:
                # As in the property above: 10 off a point, the request's points among them.
                eased = 30 + (30 if favor >= 60 else 15 if favor >= 30 else 0)
                eased += 10 * ((2 if made else 0) + (points if fills else 0))
                assert capture.target_difficulty == max(40 - eased, -40)
                assert offering.difficulty_points == capture.target_difficulty
                signals = {s.kind: s.points for s in offering.signals.all()}
                assert signals == (
                    ({MeaningSignalKind.CARRIED: 1, MeaningSignalKind.OWN_WORK: 1} if made else {})
                    | ({MeaningSignalKind.REQUESTED: points} if fills else {})
                )
                landed = "Success" if not botches else "Failure" if fills else "Critical Failure"
                assert offering.outcome_tier.name == landed
                slots = 0 if landed == "Critical Failure" else slots - 1
                given += fills
            (line,) = request_lines(open_pledge_for(self._sheet()))
            assert (line.given, line.quantity, line.points) == (given, quantity, points)
            assert sacrifice_slots_left(self._sheet(), self._being()) == slots

    @settings(max_examples=25)
    @given(
        used=st.integers(0, 3),
        kinds=st.lists(st.sampled_from([*sorted(POINTS), "asked for"]), max_size=5),
        limit=st.sampled_from([WEEKLY_LIMIT, 6]),
    )
    @example(used=0, kinds=["made"] * 4, limit=3)
    # A rite reads three things, however many the week has room for.
    @example(used=0, kinds=["made"] * 4, limit=6)
    @example(used=0, kinds=["made"], limit=3)
    @example(used=0, kinds=["bought"], limit=3)
    @example(used=2, kinds=["bought", "made with silk", "made"], limit=3)
    @example(used=0, kinds=["asked for"], limit=3)
    @example(used=3, kinds=["asked for"], limit=3)
    def test_a_gift_eases_the_rite_it_is_given_up_in(
        self, used: int, kinds: list[str], limit: int
    ) -> None:
        forget_rows()
        config = get_devotion_config()
        config.sacrifices_per_week = limit
        config.save(update_fields=["sacrifices_per_week"])
        for _ in range(used):
            self._sacrifice(carried_item(self._sheet(), made=True), "Success")
        wolf = FacetFactory(name="Wolf")
        RequestedItemFactory(
            pledge=None,
            rite_id=self.rows.rite,
            item_template=None,
            facet=wolf,
            points=3,
            quantity=9,
        )
        facets = {"made with silk": Facet.objects.get(pk=self.rows.silk), "asked for": wolf}
        items = [
            carried_item(
                self._sheet(), made="made" in kind, facet=facets.get(kind), template__value=2
            )
            for kind in kinds
        ]
        worth = {**POINTS, "asked for": 3}
        pool = self._pool()
        names = tuple(str(item) for item in items)

        with force_check_outcome(tier("Critical Failure")):
            outcome = perform_worship_rite(
                self._sheet(),
                WorshipRite.objects.get(pk=self.rows.rite),
                scene=Scene.objects.get(pk=self.rows.scene),
                offered_items=items,
            )

        counted = [kind for kind in kinds if worth[kind]][: min(3, limit - used)]
        assert outcome.items_given == names
        assert outcome.items_ease == 3 * sum(worth[kind] for kind in counted)
        assert outcome.outcome_name == ("Failure" if "asked for" in counted else "Critical Failure")
        assert sacrifice_slots_left(self._sheet(), self._being()) == (limit - used - len(counted))
        assert self._pool() == pool + 5 * sum(worth[kind] for kind in counted)
        for item in items:
            assert ItemInstance.objects.get(pk=item.pk).destroyed_at is not None
        # A gift in a rite rolls no sacrifice of its own.
        offered = CeremonyOffering.objects.order_by("-pk")[: len(items)]
        assert all(offering.outcome_tier is None for offering in offered)
        assert sum(offering.counted for offering in offered) == len(counted)


_REGIONS = (
    BodyRegion.TORSO,
    BodyRegion.HEAD,
    BodyRegion.NECK,
    BodyRegion.WAIST,
    BodyRegion.FEET,
)
#: Days held to the points carrying gives.
CARRIED = {20: 1, 110: 2, 400: 3}
#: The being's facets: (ease a point, earning percent a point).
FACETS = {"Kestrel": (2, 1), "Iron": (5, 3)}


class WhatSheWearsAndCarries(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        set_size_worths()
        CheckOutcomeFactory(name="Success", success_level=1)
        DevotionConfigFactory(invocation_check_type=CheckTypeFactory(name="Invocation"))
        being = WorshippedBeingFactory(name="Highwind")
        cls.being = being.pk
        cls.stranger = WorshippedBeingFactory().pk
        for name, (ease, earning) in FACETS.items():
            BeingFacetFactory(
                being=being,
                facet=FacetFactory(name=name),
                invocation_ease_points=ease,
                earning_bonus_percent=earning,
            )
        FacetFactory(name="Plain")
        cls.resonances = {}
        for name, value in (
            ("favored", BeingResonanceTier.FAVORED),
            ("associated", BeingResonanceTier.ASSOCIATED),
            ("unlisted", None),
        ):
            resonance = ResonanceFactory(name=name)
            cls.resonances[name] = resonance.pk
            if value:
                BeingResonanceFactory(being=being, resonance=resonance, tier=value)
        sheet = CharacterSheetFactory()
        cls.sheet = sheet.pk
        DevotionStandingFactory(character_sheet=sheet, being=being, favor=10)

    def _limits(self, **values: int) -> None:
        config = get_devotion_config()
        for name, value in values.items():
            setattr(config, name, value)
        config.save()

    def _wear(
        self, sheet: CharacterSheet, facets: list[str], *, days: int, made: bool, region: str
    ):
        item = ItemInstanceFactory(
            holder_character_sheet=sheet,
            crafter_character_sheet=sheet if made else None,
            held_since=timezone.now() - timedelta(days=days),
            template=ItemTemplateFactory(value=1 if made else 9999),
        )
        TemplateSlotFactory(
            template=item.template, body_region=region, equipment_layer=EquipmentLayer.BASE
        )
        EquippedItemFactory(
            character=sheet,
            item_instance=item,
            body_region=region,
            equipment_layer=EquipmentLayer.BASE,
        )
        for name in facets:
            ItemFacetFactory(item_instance=item, facet=Facet.objects.get(name=name))
        sheet.character.equipped_items.invalidate()
        return item

    @settings(max_examples=25)
    @given(
        pieces=st.lists(
            st.tuples(
                st.lists(st.sampled_from(["Kestrel", "Iron", "Plain"]), unique=True, max_size=3),
                st.sampled_from(sorted(CARRIED)),
                st.booleans(),
            ),
            max_size=5,
        ),
        piece_cap=st.sampled_from([1, 3, 8]),
        ease_cap=st.sampled_from([5, 40]),
    )
    @example([], 8, 40)
    @example([(["Kestrel"], 20, True)], 8, 40)
    @example([(["Kestrel"], 400, False)], 8, 40)
    @example([(["Plain"], 400, True)], 8, 40)
    @example([(["Kestrel"], days, True) for days in (20, 20, 110, 400)], 8, 40)
    @example([(["Kestrel", "Iron"], 20, True)], 8, 40)
    @example([(["Kestrel"], 400, True)], 3, 40)
    @example([(["Kestrel"], 400, True)], 8, 5)
    def test_worn_pieces_ease_one_call_and_raise_what_she_earns(
        self, pieces: list[tuple[list[str], int, bool]], piece_cap: int, ease_cap: int
    ) -> None:
        forget_rows()
        self._limits(worn_item_max_points=piece_cap, invocation_meaning_ease_max=ease_cap)
        sheet = CharacterSheet.objects.get(pk=self.sheet)
        being = WorshippedBeing.objects.get(pk=self.being)
        read = []
        for (facets, days, made), region in zip(pieces, _REGIONS, strict=False):
            self._wear(sheet, facets, days=days, made=made, region=region)
            favored = [FACETS[name] for name in facets if name in FACETS]
            if favored:
                points = min(1 + CARRIED[days], piece_cap) if made else 0
                read.append((points, *max(favored)))
        ranked = sorted((row for row in read if row[0]), reverse=True)
        # "Highest meaning first" does not say which of two equal pieces is left out.
        assume(len(ranked) < 4 or ranked[2][0] > ranked[3][0] or ranked[2] == ranked[3])
        counted = ranked[:3]
        ease = min(sum(points * rate for points, rate, _ in counted), ease_cap)
        earning = sum(points * percent for points, _, percent in counted)

        worn = worn_meaning(sheet, being)
        assert len(worn.pieces) == len(read)
        assert (worn.ease, worn.earning_percent) == (ease, earning)
        assert earning_rate(sheet, being) == 100 + earning
        # A being that favors no facet reads nothing.
        assert worn_meaning(sheet, WorshippedBeing.objects.get(pk=self.stranger)).pieces == ()
        shown = earning_rate_breakdown(sheet, being)
        assert (shown.worn_bonus, shown.total) == (earning, 100 + earning)
        difficulty = invocation_difficulty(sheet, being, level=1)
        assert difficulty.points == 40 - ease
        lines = [row.points for row in difficulty.eases if row.label.startswith("What you wear")]
        assert lines == ([ease] if ease else [])
        # The item given up at a sacrifice is its own ease.
        assert sacrifice_difficulty(sheet, being, 0) == 40

        with force_check_outcome(tier("Success")) as capture:
            called = invoke_favor(sheet, being, actor_name="Linnet")
        assert capture.target_difficulty == 40 - ease
        assert called.invocation.worn_ease == ease
        kept = called.invocation.pieces.values_list("points", "ease_per_point")
        assert sorted(kept, reverse=True) == [row[:2] for row in counted]

        for equipped in list(sheet.character.equipped_items):
            unequip_item(equipped_item=equipped)
        assert worn_meaning(sheet, being).pieces == ()  # still hers, no longer worn
        assert earning_rate(sheet, being) == 100

    @settings(max_examples=25)
    @given(
        relic=st.integers(0, 4),
        keepsake=st.sampled_from([None, "of her", "still waiting", "of another", "left at home"]),
        ease_cap=st.sampled_from([10, 40]),
    )
    @example(relic=0, keepsake="of her", ease_cap=40)
    @example(relic=4, keepsake="of her", ease_cap=10)
    @example(relic=0, keepsake="still waiting", ease_cap=40)
    @example(relic=0, keepsake="of another", ease_cap=40)
    @example(relic=0, keepsake="left at home", ease_cap=40)
    @example(relic=2, keepsake=None, ease_cap=40)
    @example(relic=0, keepsake=None, ease_cap=40)
    def test_a_keepsake_of_the_being_and_its_relic_ease_the_call_while_she_carries_them(
        self, relic: int, keepsake: str | None, ease_cap: int
    ) -> None:
        forget_rows()
        self._limits(invocation_meaning_ease_max=ease_cap)
        sheet = CharacterSheet.objects.get(pk=self.sheet)
        being = WorshippedBeing.objects.get(pk=self.being)
        Relic.objects.create(
            being=being, item_instance=carried_item(sheet, made=False), invocation_points=relic
        )
        if keepsake:
            item = carried_item(sheet, made=False)
            KeepsakeFactory(
                item_instance=item,
                subject_kind=KeepsakeSubject.BEING,
                subject_label="",
                subject_being=WorshippedBeingFactory() if keepsake == "of another" else being,
                declared_days_ago=2 if keepsake == "still waiting" else 30,
            )
            if keepsake == "left at home":
                item.game_object.db_location = ObjectDBFactory(
                    db_key="Home", db_typeclass_path="typeclasses.rooms.Room"
                )
                item.game_object.save(update_fields=["db_location"])

        ease = min(3 * relic + (9 if keepsake == "of her" else 0), ease_cap)
        worn = worn_meaning(sheet, being)
        assert (worn.ease, worn.earning_percent) == (ease, 0)
        # A keepsake still waiting is listed; one of another being or left at home is not.
        assert len(worn.pieces) == (relic > 0) + (keepsake in {"of her", "still waiting"})
        assert len(worn.counted) == (relic > 0) + (keepsake == "of her")
        assert invocation_difficulty(sheet, being, level=1).points == 40 - ease

    @settings(max_examples=25)
    @given(
        made=st.booleans(),
        stripped=st.booleans(),
        fed=st.lists(
            st.tuples(
                st.sampled_from(["favored", "associated", "unlisted"]),
                st.integers(1, 35),
                st.sampled_from(["waiting", "harvested", "old ledger", "too early", "another's"]),
            ),
            max_size=4,
        ),
    )
    @example(True, False, [("favored", 10, "waiting")])
    @example(True, False, [("favored", 25, "waiting")])
    @example(True, False, [("associated", 20, "waiting"), ("unlisted", 35, "waiting")])
    @example(True, False, [("associated", 10, "harvested"), ("associated", 10, "old ledger")])
    @example(True, False, [("favored", 30, "too early"), ("favored", 30, "another's")])
    @example(True, True, [("favored", 30, "waiting")])
    @example(False, False, [("favored", 30, "waiting")])
    def test_what_a_piece_has_fed_her_counts_in_what_the_being_values(
        self, made: bool, stripped: bool, fed: list[tuple[str, int, str]]
    ) -> None:
        forget_rows()
        self._limits(worn_item_max_points=8, invocation_meaning_ease_max=40)
        sheet = CharacterSheet.objects.get(pk=self.sheet)
        being = WorshippedBeing.objects.get(pk=self.being)
        item = self._wear(sheet, ["Kestrel"], days=30, made=made, region=BodyRegion.TORSO)
        row = item.item_facets.get()
        totals = {"favored": 0, "associated": 0, "unlisted": 0}
        for name, amount, how in fed:
            holder = sheet if how != "another's" else CharacterSheetFactory()
            common = {
                "character_sheet": holder,
                "resonance_id": self.resonances[name],
                "amount": amount,
                "outfit_item_facet": row,
            }
            if how == "old ledger":
                ResonanceGrant.objects.create(source=GainSource.OUTFIT_TRICKLE, **common)
            else:
                accrual = TrickleAccrualFactory(
                    source=TrickleSource.OUTFIT_TRICKLE, room_profile=None, **common
                )
                if how == "harvested":
                    accrual.harvested_at = timezone.now()
                if how == "too early":
                    accrual.accrued_at = item.held_since - timedelta(days=1)
                accrual.save()
            if how not in {"too early", "another's"}:
                totals[name] += amount
        if stripped:
            remove_facet_from_item(item_facet=row)
            sheet.character.equipped_items.invalidate()

        points = min(2 * (totals["favored"] // 10) + totals["associated"] // 10, 3)
        points = points if made and not stripped else 0
        config = get_devotion_config()
        meaning = item_meaning(item, sheet, config=config, being=being)
        found = {signal.kind: signal.points for signal in meaning.signals}
        assert found.get(MeaningSignalKind.RESONANCE_FED, 0) == points
        assert meaning.points == (2 + points if made else 0)
        without = item_meaning(item, sheet, config=config)
        assert MeaningSignalKind.RESONANCE_FED not in {s.kind for s in without.signals}
        assert worn_meaning(sheet, being).ease == (2 * (2 + points) if made and not stripped else 0)

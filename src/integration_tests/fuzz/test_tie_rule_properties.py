"""Fuzz: the rules a tie between two characters keeps, as properties (#5697, group D).

The rules, from the docstrings of ``world.relationships`` (#1696, #1697, #1699, #2021, #3957):

- "Both sides hold counterpart labels at Clandestine or Public": a label counts while it is
  open, was declared by a player still on the character, and sits on a side that is not
  frozen. A third party reads the same rule with both sides at Public. Two rivals are
  hostile to each other by the same rule over hostile labels.
- "A frozen side stops earning but keeps the depth it already earned."
- A warm moment adds affection and a cold one adds conflict; neither takes from the other. One
  consequence counts once in a scene, each granted boon counts on its own, and an NPC's changes
  of regard add up.
- The perceived's allure counts "once per gating condition" the perceiver holds toward them.
  A temporary condition counts while unexpired, and giving it again refreshes it in place.
- A bond lends its tier's bonus for each active ally in the fight, from the configured tier up.
- Standing AP is refused below zero, past what the pool holds today, and past the week's budget
  shared with every other tie and with training. "The weekly turn: every allocation the pool
  can pay becomes depth", once a week.
"""

from __future__ import annotations

from datetime import timedelta
from itertools import count, product

from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.action_points.models import ActionPointConfig, ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget, EffectType, ModifierSourceKind
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.combat.constants import ParticipantStatus
from world.combat.test_helpers import make_fight
from world.mechanics.factories import CharacterModifierFactory
from world.npc_services.constants import NpcRegardEventReason
from world.npc_services.regard import record_npc_regard_event
from world.relationships.constants import LabelAwareness, TypeFamily, TypeValence
from world.relationships.exceptions import (
    AllocationTooLargeError,
    LabelAlreadyDeclaredError,
    TieError,
)
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipConditionFactory,
    RelationshipTierFactory,
    RelationshipTypeFactory,
)
from world.relationships.helpers import get_relationship_tier
from world.relationships.models import (
    AffectionShift,
    BondCombatConfig,
    CharacterRelationship,
    RelationshipAllocation,
    RelationshipDepthTransaction,
    RelationshipType,
    TemporaryRelationshipCondition,
)
from world.relationships.reads import build_tie_page
from world.relationships.services import (
    add_relationship_condition,
    apply_affection_shift,
    bond_bonus,
    bond_combat_bonus,
    declare_label,
    end_label,
    get_or_create_side,
    is_mutual,
    mutual_hostile,
    process_weekly_relationship_allocations,
    relationship_gated_contributions,
    set_allocation,
)
from world.roster.factories import RosterTenureFactory, grant_test_tenure
from world.scenes.action_constants import BoonKind
from world.scenes.boon_models import Boon
from world.scenes.factories import SceneActionRequestFactory, SceneFactory
from world.skills.factories import TrainingAllocationFactory

_numbers = count()

#: The pinned examples hold every boundary; each drawn one builds characters, so few are drawn.
few = settings(max_examples=25, deadline=None)

#: What the other side of a tie may see, and what a stranger may: typed from the rule above.
KNOWN, PUBLIC = ("clandestine", "public"), ("public",)


def drawn_label(names: list[str | None]) -> st.SearchStrategy:
    """One side's label: its type, how known it is, and whether anything stops it counting."""
    return st.fixed_dictionaries(
        {
            "type": st.sampled_from(names),
            "awareness": st.sampled_from(LabelAwareness.values),
            "ended": st.booleans(),
            "player_left": st.booleans(),
            "frozen": st.booleans(),
            "tier": st.integers(0, 3),
        }
    )


def label(  # noqa: PLR0913 - the six things a drawn label varies
    type_name: str | None,
    awareness: str = "public",
    *,
    ended: bool = False,
    player_left: bool = False,
    frozen: bool = False,
    tier: int = 2,
) -> dict:
    return {
        "type": type_name,
        "awareness": awareness,
        "ended": ended,
        "player_left": player_left,
        "frozen": frozen,
        "tier": tier,
    }


#: A side its holder has put no name to.
UNNAMED = label(None)


class MutualLabels(HypothesisTestCase):
    NAMES = ["Rival", "Mentor", "Student", "Friend", None]
    #: What the other side must call it: a mentor's counterpart is a student.
    COUNTERPART = {"Rival": "Rival", "Friend": "Friend", "Mentor": "Student", "Student": "Mentor"}

    @classmethod
    def setUpTestData(cls) -> None:
        types = {
            "Rival": RelationshipTypeFactory(name="Rival", valence=TypeValence.HOSTILE),
            "Friend": RelationshipTypeFactory(name="Friend", valence=TypeValence.WARM),
            "Mentor": RelationshipTypeFactory(name="Mentor", family=TypeFamily.TEACHING),
        }
        types["Student"] = RelationshipTypeFactory(
            name="Student", family=TypeFamily.TEACHING, counterpart=types["Mentor"]
        )
        types["Mentor"].counterpart = types["Student"]
        types["Mentor"].save(update_fields=["counterpart"])
        flush_cache()

    @staticmethod
    def _type(name: str) -> RelationshipType:
        return RelationshipType.objects.get(name=name)

    def _side(self, holder, other, drawn: dict) -> CharacterRelationship:
        side = get_or_create_side(source=holder.primary_persona, target=other.primary_persona)
        side.tier = drawn["tier"]
        side.save()
        tenure = grant_test_tenure(holder)
        if drawn["player_left"]:
            tenure = RosterTenureFactory(roster_entry=holder.roster_entry)
            tenure.end_date = tenure.start_date
            tenure.save(update_fields=["end_date"])
        if drawn["type"] is not None:
            row = declare_label(
                side=side,
                type=self._type(drawn["type"]),
                awareness=drawn["awareness"],
                tenure=tenure,
            )
            if drawn["ended"]:
                end_label(label=row)
        if drawn["frozen"]:
            side.is_active = False
            side.save(update_fields=["is_active"])
        side.refresh_from_db()
        return side

    def _mutual(self, one: dict, other: dict, awareness: tuple[str, ...]) -> bool:
        """The rule as the docstring above states it."""
        return self.COUNTERPART.get(one["type"]) == other["type"] and all(
            drawn["awareness"] in awareness
            and not (drawn["ended"] or drawn["player_left"] or drawn["frozen"])
            for drawn in (one, other)
        )

    @given(mine=drawn_label(NAMES), theirs=drawn_label(NAMES))
    @example(label("Rival"), UNNAMED)
    @example(label("Rival"), label("Rival", "private"))
    @example(label("Rival"), label("Rival", "clandestine"))
    @example(label("Rival"), label("Rival"))
    @example(label("Rival", ended=True), label("Rival"))
    @example(label("Rival"), label("Rival", player_left=True))
    @example(label("Rival"), label("Rival", frozen=True))
    @example(label("Friend"), label("Friend"))
    @example(label("Mentor"), label("Student"))
    @example(label("Mentor"), label("Mentor"))
    @few
    def test_a_label_is_mutual_when_both_sides_know_it_and_still_mean_it(self, mine, theirs):
        a, b = CharacterSheetFactory(), CharacterSheetFactory()
        side, reverse = self._side(a, b, mine), self._side(b, a, theirs)
        for read, held, answer in ((side, mine, theirs), (reverse, theirs, mine)):
            if held["type"] is None:
                continue
            kind = self._type(held["type"])
            self.assertIs(is_mutual(read, kind), self._mutual(held, answer, KNOWN))
            self.assertIs(
                is_mutual(read, kind, public_only=True), self._mutual(held, answer, PUBLIC)
            )
        rivals = mine["type"] == "Rival" and self._mutual(mine, theirs, KNOWN)
        self.assertIs(mutual_hostile(a, b), rivals)
        self.assertIs(mutual_hostile(b, a), rivals)

    @given(mine=drawn_label(NAMES), theirs=drawn_label(NAMES))
    @example(label("Friend"), label("Friend"))
    @example(label("Friend"), label("Friend", "clandestine"))
    @example(label("Friend"), label("Friend", player_left=True))
    @example(label("Friend"), label("Friend", frozen=True))
    @example(label("Rival"), label("Rival"))
    @few
    def test_the_page_calls_a_label_mutual_by_the_same_rule(self, mine, theirs) -> None:
        """The page works the rule out from rows it already holds, for each reader."""
        a, b = CharacterSheetFactory(), CharacterSheetFactory()
        side, reverse = self._side(a, b, mine), self._side(b, a, theirs)
        for read, holder, other, held, answer in (
            (side, a, b, mine, theirs),
            (reverse, b, a, theirs, mine),
        ):
            for reader, seen, counted in (
                (holder, tuple(LabelAwareness.values), KNOWN),
                (other, KNOWN, KNOWN),
                (None, PUBLIC, PUBLIC),
            ):
                row = build_tie_page([read], viewer_sheet=reader, is_staff=False)[0]
                shown = held["type"] is not None and held["awareness"] in seen
                self.assertEqual(
                    [line["is_mutual"] for line in row["labels"]],
                    [self._mutual(held, answer, counted)] if shown else [],
                )

    @given(mine=drawn_label(NAMES), theirs=drawn_label(NAMES))
    @example(label("Mentor", tier=2), label("Student", tier=1))
    @example(label("Mentor", tier=2), label(None, tier=1))
    @example(label("Friend"), label("Friend"))
    @few
    def test_teaching_reads_the_lower_tier_of_a_mutual_mentor_and_student(
        self, mine, theirs
    ) -> None:
        a, b = CharacterSheetFactory(), CharacterSheetFactory()
        self._side(a, b, mine)
        self._side(b, a, theirs)
        teaching = mine["type"] in ("Mentor", "Student") and self._mutual(mine, theirs, KNOWN)
        self.assertEqual(
            get_relationship_tier(a.character, b.character),
            min(mine["tier"], theirs["tier"]) if teaching else 0,
        )


depths = st.tuples(st.integers(0, 500), st.integers(0, 500))


class DepthOfAPair(HypothesisTestCase):
    @given(mine=depths, theirs=depths, frozen=st.booleans())
    @example((48, 184), (48, 60), False)
    @example((25, 0), (40, 0), True)
    @few
    def test_the_pair_is_as_deep_as_both_sides_together(self, mine, theirs, frozen) -> None:
        """A side's depth is its scenes and its AP; a frozen side keeps what it earned."""
        a, b = CharacterSheetFactory(), CharacterSheetFactory()
        side = CharacterRelationshipFactory(
            source=a, target=b, scene_depth=mine[0], invested_depth=mine[1]
        )
        reverse = CharacterRelationshipFactory(
            source=b,
            target=a,
            scene_depth=theirs[0],
            invested_depth=theirs[1],
            is_active=not frozen,
        )
        self.assertEqual((side.depth, reverse.depth), (sum(mine), sum(theirs)))
        both = sum(mine) + sum(theirs)
        self.assertEqual((side.pair_depth(), reverse.pair_depth()), (both, both))
        row = build_tie_page([side], viewer_sheet=a, is_staff=False)[0]
        self.assertEqual(row["depth"], both)
        self.assertEqual(row["breakdown"]["their_added_depth"], sum(theirs))


amounts = st.integers(-20, 20).filter(bool)


class WarmthAndConflict(HypothesisTestCase):
    @given(
        shifts=st.lists(st.tuples(st.integers(0, 1), st.integers(0, 2)), max_size=6),
        sizes=st.lists(amounts, min_size=3, max_size=3),
        boons=st.lists(amounts, max_size=3),
    )
    @example([(0, 0)], [5, 1, 1], [])
    @example([(0, 0)], [-10, 1, 1], [])
    @example([(0, 0), (0, 0)], [5, -5, 1], [])
    @example([(0, 0), (1, 0)], [5, -5, 1], [])
    @example([], [1, 1, 1], [-15, -15])
    @few
    def test_each_consequence_counts_once_a_scene_and_each_boon_on_its_own(
        self, shifts, sizes, boons
    ) -> None:
        moved, toward = CharacterSheetFactory(), CharacterSheetFactory()
        scenes = [SceneFactory(), SceneFactory()]
        effects = [
            ConsequenceEffectFactory(
                consequence=ConsequenceFactory(),
                effect_type=EffectType.SHIFT_AFFECTION,
                target=EffectTarget.TARGET,
                affection_amount=size,
            )
            for size in sizes
        ]
        who = {"source": moved.primary_persona, "target": toward.primary_persona}
        counted: list[int] = []
        seen: set[tuple[int, int]] = set()
        for scene, effect in shifts:
            shift = apply_affection_shift(
                **who, scene=scenes[scene], effect=effects[effect], amount=sizes[effect]
            )
            self.assertIs(shift is None, (scene, effect) in seen)
            if (scene, effect) not in seen:
                counted.append(sizes[effect])
            seen.add((scene, effect))
        for amount in boons:
            request = SceneActionRequestFactory(scene=scenes[0], action_key="boon")
            boon = Boon.objects.create(action_request=request, kind=BoonKind.DEED, deed_text="x")
            shift = apply_affection_shift(
                **who, scene=scenes[0], effect=None, boon=boon, amount=amount
            )
            self.assertIsNotNone(shift)
            counted.append(amount)

        self.assertEqual(AffectionShift.objects.count(), len(counted))
        self._assert_gauges(moved, toward, counted)
        self.assertFalse(CharacterRelationship.objects.filter(source=toward).exists())

    @given(changes=st.lists(amounts, max_size=5))
    @example([-10])
    @example([8])
    @example([-5, -5])
    @few
    def test_an_npcs_changes_of_regard_add_up_on_the_characters_side(self, changes) -> None:
        npc, pc = CharacterSheetFactory(), CharacterSheetFactory()
        for amount in changes:
            record_npc_regard_event(
                holder_persona=npc.primary_persona,
                target=pc.primary_persona,
                amount=amount,
                reason=NpcRegardEventReason.GM_MANUAL_ADJUSTMENT,
            )
        self._assert_gauges(pc, npc, changes)

    def _assert_gauges(self, holder, other, counted: list[int]) -> None:
        side = CharacterRelationship.objects.filter(source=holder, target=other).first()
        if not counted:
            self.assertIsNone(side)
            return
        side.refresh_from_db()
        self.assertEqual(side.affection, sum(n for n in counted if n > 0))
        self.assertEqual(side.conflict, -sum(n for n in counted if n < 0))


held_conditions = st.lists(
    st.fixed_dictionaries(
        {
            "gates": st.booleans(),
            # How many hours each grant lasts; None is for good. The last grant decides.
            "hours": st.one_of(
                st.just([None]), st.lists(st.integers(-5, 5).filter(bool), min_size=1, max_size=2)
            ),
        }
    ),
    max_size=3,
)
ATTRACTED = {"gates": True, "hours": [None]}


class AttractionLendsAllure(HypothesisTestCase):
    def test_a_condition_is_held_for_good_or_until_it_lapses(self) -> None:
        """One granted for good never waits to lapse; one granted for a while does, and
        granting it again moves its end rather than adding a second."""
        for grants in ([None], [2], [1, 5]):
            with self.subTest(grants=grants):
                holder, other = CharacterSheetFactory(), CharacterSheetFactory()
                condition = RelationshipConditionFactory(name=f"<condition {next(_numbers)}>")
                for hours in grants:
                    add_relationship_condition(
                        source=holder.primary_persona,
                        target=other.primary_persona,
                        condition=condition,
                        duration=None if hours is None else timedelta(hours=hours),
                    )
                side = CharacterRelationship.objects.get(source=holder, target=other)
                waiting = TemporaryRelationshipCondition.objects.filter(condition=condition)
                if grants == [None]:
                    self.assertEqual(list(side.conditions.all()), [condition])
                    self.assertFalse(waiting.exists())
                    continue
                self.assertEqual(list(side.conditions.all()), [])
                self.assertEqual(waiting.get().relationship, side)
                self.assertAlmostEqual(
                    waiting.get().expires_at,
                    timezone.now() + timedelta(hours=grants[-1]),
                    delta=timedelta(minutes=5),
                )

    @given(held=held_conditions, frozen=st.booleans())
    @example([], False)
    @example([ATTRACTED], False)
    @example([ATTRACTED, ATTRACTED], False)
    @example([{"gates": True, "hours": [1]}], False)
    @example([ATTRACTED, {"gates": True, "hours": [2]}], False)
    @example([{"gates": True, "hours": [-1]}], False)
    @example([{"gates": True, "hours": [1, 5]}], False)
    @example([{"gates": False, "hours": [None]}], False)
    @example([ATTRACTED], True)
    @few
    def test_allure_counts_once_for_each_live_condition_that_opens_it(self, held, frozen) -> None:
        # Not checked: a lapsed condition beside a live one, both temporary and both opening
        # the same modifier. The game then counts none or two (a bug, reported on #5702).
        lasting = [d["hours"][-1] > 0 for d in held if d["gates"] and d["hours"][-1] is not None]
        assume(len(set(lasting)) < 2)
        # SQLite hands a rolled-back example's keys out again, and a condition keeps the
        # modifiers it was read with, so the last example's rows are dropped first.
        flush_cache()
        perceiver, perceived = CharacterSheetFactory(), CharacterSheetFactory()
        allure = CharacterModifierFactory(character=perceived, value=10).target
        for drawn in held:
            condition = RelationshipConditionFactory(name=f"<condition {next(_numbers)}>")
            if drawn["gates"]:
                condition.gates_modifiers.add(allure)
            for hours in drawn["hours"]:
                add_relationship_condition(
                    source=perceiver.primary_persona,
                    target=perceived.primary_persona,
                    condition=condition,
                    duration=None if hours is None else timedelta(hours=hours),
                )
        if frozen:
            CharacterRelationship.objects.filter(source=perceiver).update_with_reason(
                reason="a frozen side for this example", is_active=False
            )

        live = [d for d in held if d["gates"] and (d["hours"][-1] is None or d["hours"][-1] > 0)]
        lent = relationship_gated_contributions(perceiver=perceiver, perceived=perceived)
        self.assertEqual([c.value for c in lent], [] if frozen else [10] * len(live))
        self.assertTrue(all(c.source_kind == ModifierSourceKind.RELATIONSHIP for c in lent))
        # It is the perceiver's attraction alone: the other way round there is none.
        self.assertEqual(
            relationship_gated_contributions(perceiver=perceived, perceived=perceiver), []
        )


allies = st.lists(
    st.fixed_dictionaries(
        {
            "tier": st.one_of(st.none(), st.integers(0, 3)),
            "frozen": st.booleans(),
            "status": st.sampled_from(ParticipantStatus.values),
        }
    ),
    max_size=3,
)
BONDED = {"tier": 3, "frozen": False, "status": ParticipantStatus.ACTIVE}


class BondsInAFight(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        for tier in (1, 2, 3):
            RelationshipTierFactory(tier_number=tier, combat_bonus=tier * 2)
        BondCombatConfig.objects.update_or_create(pk=1, defaults={"min_tier": 2})

    @given(drawn=allies)
    @example([])
    @example([{**BONDED, "tier": None}])
    @example([BONDED])
    @example([{**BONDED, "tier": 1}])
    @example([BONDED, BONDED])
    @example([{**BONDED, "tier": 2}, {**BONDED, "tier": 1}])
    @example([{**BONDED, "status": ParticipantStatus.FLED}])
    @example([{**BONDED, "frozen": True}])
    @few
    def test_each_active_ally_at_the_tier_or_above_lends_its_bonus(self, drawn) -> None:
        sheet = CharacterSheetFactory()
        others = [CharacterSheetFactory() for _ in drawn]
        fight = make_fight(pcs=[sheet, *others], opponents=0)
        expected = []
        for other, ally in zip(others, drawn, strict=True):
            participant = fight.encounter.participants.get(character_sheet=other)
            participant.status = ally["status"]
            participant.save(update_fields=["status"])
            if ally["tier"] is not None:
                CharacterRelationshipFactory(
                    source=sheet, target=other, tier=ally["tier"], is_active=not ally["frozen"]
                )
            bonded = ally["tier"] in (2, 3) and not ally["frozen"]
            if bonded and ally["status"] == ParticipantStatus.ACTIVE:
                expected.append((f"Bond: {other.primary_persona.name}", ally["tier"] * 2))

        lent = bond_combat_bonus(sheet, fight.encounter)

        # Nobody here is soul-tethered, so no bonus is doubled.
        self.assertCountEqual([(c.source_label, c.value) for c in lent], expected)

    def test_guarding_someone_reads_the_same_bond(self) -> None:
        for tier, frozen in product((None, 0, 1, 2, 3), (False, True)):
            with self.subTest(tier=tier, frozen=frozen):
                guard, ward = CharacterSheetFactory(), CharacterSheetFactory()
                if tier is not None:
                    CharacterRelationshipFactory(
                        source=guard, target=ward, tier=tier, is_active=not frozen
                    )
                bonus = tier * 2 if tier in (2, 3) and not frozen else 0
                self.assertEqual(bond_bonus(guard.character, ward.character), bonus)


class StandingActionPoints(HypothesisTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.assertEqual(ActionPointConfig.get_weekly_regen(), 100)

    @staticmethod
    def _sides() -> tuple[CharacterRelationship, CharacterRelationship]:
        """Two ties of one character."""
        holder = CharacterSheetFactory().primary_persona
        one, other = (
            get_or_create_side(source=holder, target=CharacterSheetFactory().primary_persona)
            for _ in range(2)
        )
        return one, other

    @staticmethod
    def _fill(side: CharacterRelationship, amount: int) -> None:
        purse = ActionPointPool.get_or_create_for_character(side.source.character)
        purse.current = amount
        purse.save(update_fields=["current"])

    @given(
        pool=st.integers(0, 200),
        elsewhere=st.integers(0, 100),
        training=st.integers(0, 100),
        wanted=st.integers(-2, 120),
    )
    @example(40, 0, 0, 9)
    @example(3, 0, 0, 9)
    @example(200, 95, 0, 5)
    @example(200, 95, 0, 6)
    @example(200, 0, 96, 4)
    @example(200, 0, 96, 5)
    @example(40, 0, 0, -1)
    @few
    def test_a_promise_fits_the_purse_and_the_week(self, pool, elsewhere, training, wanted) -> None:
        side, other_side = self._sides()
        self._fill(side, 200)
        if training:
            TrainingAllocationFactory(character=side.source, ap_amount=training)
        elsewhere = min(elsewhere, 100 - training)
        set_allocation(side=other_side, ap_amount=elsewhere)
        self._fill(side, pool)

        if wanted < 0 or wanted > pool or wanted + elsewhere + training > 100:
            refusal = TieError if wanted < 0 else AllocationTooLargeError
            with self.assertRaises(refusal):
                set_allocation(side=side, ap_amount=wanted)
            self.assertFalse(RelationshipAllocation.objects.filter(relationship=side).exists())
            return
        # Each new promise takes the place of the last, which is not counted against it.
        for amount in (wanted, wanted, wanted // 2):
            set_allocation(side=side, ap_amount=amount)
            standing = RelationshipAllocation.objects.get(relationship=side)
            self.assertEqual(standing.ap_amount, amount)

    @given(promised=st.integers(0, 100), left=st.integers(0, 200))
    @example(9, 40)
    @example(9, 9)
    @example(9, 2)
    @few
    def test_the_week_pays_once_for_each_promise_the_purse_can_meet(self, promised, left) -> None:
        """Each AP paid is 5 depth. What the purse cannot meet is not paid in part."""
        side, _ = self._sides()
        self._fill(side, 200)
        set_allocation(side=side, ap_amount=promised)
        self._fill(side, left)

        paid = promised if 0 < promised <= left else 0
        self.assertEqual(process_weekly_relationship_allocations(), 1 if paid else 0)
        # Asked again in the same week, it pays nothing more.
        self.assertEqual(process_weekly_relationship_allocations(), 0)
        side.refresh_from_db()
        self.assertEqual(side.invested_depth, paid * 5)
        awards = RelationshipDepthTransaction.objects.filter(relationship=side)
        self.assertEqual(
            list(awards.values_list("source", "amount")), [("allocation", paid * 5)] if paid else []
        )
        self.assertEqual(ActionPointPool.objects.get(character=side.source).current, left - paid)


class LabelsAreOpenOnce(HypothesisTestCase):
    def test_a_side_holds_one_open_label_of_a_type_and_an_ended_one_frees_it(self) -> None:
        """Every run of three declarations, each followed or not by an ending."""
        friend = RelationshipTypeFactory(name="Friend")
        for ends in product((False, True), repeat=3):
            with self.subTest(ends=ends):
                side = get_or_create_side(
                    source=CharacterSheetFactory().primary_persona,
                    target=CharacterSheetFactory().primary_persona,
                )
                open_label = None
                for ended in ends:
                    if open_label is None:
                        open_label = declare_label(side=side, type=friend)
                        self.assertEqual(open_label.awareness, "private")
                        self.assertFalse(open_label.is_former)
                    else:
                        with self.assertRaises(LabelAlreadyDeclaredError):
                            declare_label(side=side, type=friend)
                    if ended:
                        end_label(label=open_label)
                        self.assertTrue(open_label.is_former)
                        open_label = None
                    self.assertEqual(list(side.open_labels()), [open_label] if open_label else [])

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
from itertools import count

from django.utils import timezone
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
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
from world.relationships.constants import (
    KNOWN_AWARENESS,
    LabelAwareness,
    TypeFamily,
    TypeValence,
)
from world.relationships.exceptions import AllocationTooLargeError, TieError
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipConditionFactory,
    RelationshipTierFactory,
    RelationshipTypeFactory,
)
from world.relationships.helpers import get_relationship_tier
from world.relationships.models import (
    BondCombatConfig,
    CharacterRelationship,
    RelationshipLabel,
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
    get_growth_config,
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
few = settings(max_examples=20, deadline=None)


def drawn_label(names: list[str]) -> st.SearchStrategy:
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


def known(awareness: str, ended: bool = False, player_left: bool = False, frozen: bool = False):
    return {
        "type": "Rival",
        "awareness": awareness,
        "ended": ended,
        "player_left": player_left,
        "frozen": frozen,
        "tier": 2,
    }


class MutualLabels(HypothesisTestCase):
    NAMES = ["Rival", "Mentor", "Student", "Friend"]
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

    def _side(self, holder, other, label: dict, depth: int) -> CharacterRelationship:
        side = get_or_create_side(source=holder.primary_persona, target=other.primary_persona)
        side.invested_depth, side.tier = depth, label["tier"]
        side.save()
        tenure = grant_test_tenure(holder)
        if label["player_left"]:
            tenure = RosterTenureFactory(roster_entry=holder.roster_entry)
            tenure.end_date = tenure.start_date
            tenure.save(update_fields=["end_date"])
        row = declare_label(
            side=side,
            type=self._type(label["type"]),
            awareness=label["awareness"],
            tenure=tenure,
        )
        if label["ended"]:
            end_label(label=row)
        if label["frozen"]:
            side.is_active = False
            side.save(update_fields=["is_active"])
        side.refresh_from_db()
        return side

    @given(mine=drawn_label(NAMES), theirs=drawn_label(NAMES))
    @example(known("public"), known("public"))
    @example(known("public"), known("clandestine"))
    @example(known("public"), known("private"))
    @example(known("public"), known("public", ended=True))
    @example(known("public"), known("public", player_left=True))
    @example(known("public"), known("public", frozen=True))
    @example({**known("public"), "type": "Mentor"}, {**known("public"), "type": "Student"})
    @example({**known("public"), "type": "Mentor"}, {**known("public"), "type": "Mentor"})
    @few
    def test_a_label_is_mutual_when_both_sides_know_it_and_still_mean_it(self, mine, theirs):
        a, b = CharacterSheetFactory(), CharacterSheetFactory()
        side = self._side(a, b, mine, 30)
        reverse = self._side(b, a, theirs, 12)

        def counts(label: dict, awareness: tuple) -> bool:
            stopped = label["ended"] or label["player_left"] or label["frozen"]
            return label["awareness"] in awareness and not stopped

        answers = self.COUNTERPART[mine["type"]] == theirs["type"]
        both_known = counts(mine, KNOWN_AWARENESS) and counts(theirs, KNOWN_AWARENESS)
        public = (LabelAwareness.PUBLIC,)
        both_public = counts(mine, public) and counts(theirs, public)
        type_of_mine = self._type(mine["type"])
        self.assertIs(is_mutual(side, type_of_mine), both_known and answers)
        self.assertIs(is_mutual(side, type_of_mine, public_only=True), both_public and answers)
        rivals = both_known and mine["type"] == theirs["type"] == "Rival"
        self.assertIs(mutual_hostile(a, b), rivals)
        self.assertIs(mutual_hostile(b, a), rivals)

        # Teaching reads the lower of the two claimed tiers of a mutual mentor and student.
        teaching = both_known and {mine["type"], theirs["type"]} == {"Mentor", "Student"}
        self.assertEqual(
            get_relationship_tier(a.character, b.character),
            min(mine["tier"], theirs["tier"]) if teaching else 0,
        )

        # The page works the same rule out from rows it already holds, for each reader, and a
        # frozen side keeps the depth it earned.
        for reader, expected in ((a, both_known), (b, both_known), (None, both_public)):
            row = build_tie_page([side], viewer_sheet=reader, is_staff=False)[0]
            for shown in row["labels"]:
                self.assertIs(shown["is_mutual"], expected and answers)
        own_row = build_tie_page([side], viewer_sheet=a, is_staff=False)[0]
        self.assertEqual(own_row["depth"], 42)
        self.assertEqual(own_row["breakdown"]["their_added_depth"], 12)
        self.assertEqual((side.pair_depth(), reverse.pair_depth()), (42, 42))


amounts = st.integers(-20, 20).filter(bool)


class WarmthAndConflict(HypothesisTestCase):
    @given(
        shifts=st.lists(st.tuples(st.integers(0, 1), st.integers(0, 2)), max_size=6),
        sizes=st.lists(amounts, min_size=3, max_size=3),
        boons=st.lists(amounts, max_size=3),
    )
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

        self._assert_gauges(moved, toward, counted)
        self.assertFalse(CharacterRelationship.objects.filter(source=toward).exists())

    @given(changes=st.lists(amounts, max_size=5))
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
    @given(held=held_conditions, frozen=st.booleans())
    @example([ATTRACTED], False)
    @example([ATTRACTED, {"gates": True, "hours": [2]}], False)
    @example([{"gates": True, "hours": [-1]}], False)
    @example([{"gates": True, "hours": [1, 5]}], False)
    @example([{"gates": False, "hours": [None]}], False)
    @example([ATTRACTED], True)
    @few
    def test_allure_counts_once_for_each_live_condition_that_opens_it(self, held, frozen) -> None:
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
            waiting = TemporaryRelationshipCondition.objects.filter(condition=condition)
            self.assertEqual(waiting.count(), 0 if drawn["hours"] == [None] else 1)
            if drawn["hours"][-1] is not None:
                expected_end = timezone.now() + timedelta(hours=drawn["hours"][-1])
                self.assertAlmostEqual(
                    waiting.get().expires_at, expected_end, delta=timedelta(minutes=5)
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
            bonus = ally["tier"] * 2 if bonded else 0
            # Guarding someone reads the same bond, whether or not they are in the fight.
            self.assertEqual(bond_bonus(sheet.character, other.character), bonus)
            if bonded and ally["status"] == ParticipantStatus.ACTIVE:
                expected.append((f"Bond: {other.primary_persona.name}", bonus))

        lent = bond_combat_bonus(sheet, fight.encounter)

        self.assertCountEqual([(c.source_label, c.value) for c in lent], expected)


class StandingActionPoints(HypothesisTestCase):
    @given(
        pool=st.integers(0, 200),
        elsewhere=st.integers(0, 60),
        training=st.integers(0, 60),
        wanted=st.integers(-2, 120),
        left=st.integers(0, 200),
    )
    @example(200, 40, 0, 60, 200)
    @example(200, 40, 0, 61, 200)
    @example(200, 0, 40, 61, 200)
    @example(3, 0, 0, 9, 3)
    @example(40, 0, 0, 9, 40)
    @example(40, 0, 0, 9, 2)
    @example(40, 0, 0, -1, 40)
    @settings(max_examples=30, deadline=None)
    def test_a_promise_fits_the_week_and_is_paid_once(
        self, pool, elsewhere, training, wanted, left
    ) -> None:
        budget = ActionPointConfig.get_weekly_regen()
        self.assertEqual(budget, 100)
        sheet = CharacterSheetFactory()
        side, other_side = (
            get_or_create_side(
                source=sheet.primary_persona, target=CharacterSheetFactory().primary_persona
            )
            for _ in range(2)
        )
        purse = ActionPointPool.get_or_create_for_character(sheet.character)

        def fill(amount: int) -> None:
            purse.current = amount
            purse.save(update_fields=["current"])

        fill(200)
        if training:
            TrainingAllocationFactory(character=sheet, ap_amount=training)
        elsewhere = min(elsewhere, budget - training)
        set_allocation(side=other_side, ap_amount=elsewhere)
        fill(pool)

        if wanted < 0 or wanted > pool or wanted + elsewhere + training > budget:
            refusal = TieError if wanted < 0 else AllocationTooLargeError
            with self.assertRaises(refusal):
                set_allocation(side=side, ap_amount=wanted)
            return
        set_allocation(side=side, ap_amount=wanted)
        self.assertEqual(side.allocation.ap_amount, wanted)

        # The week turns twice: each promise the purse can still pay is paid once.
        set_allocation(side=other_side, ap_amount=0)
        fill(left)
        paid = wanted if 0 < wanted <= left else 0
        self.assertEqual(process_weekly_relationship_allocations(), 1 if paid else 0)
        # A promise that could not be paid is tried again, and still cannot be.
        self.assertEqual(process_weekly_relationship_allocations(), 0)
        side.refresh_from_db()
        self.assertEqual(side.invested_depth, paid * get_growth_config().depth_per_ap)
        self.assertEqual(ActionPointPool.objects.get(character=sheet).current, left - paid)


class LabelsAreOpenOnce(HypothesisTestCase):
    @given(ends=st.lists(st.booleans(), max_size=4))
    @few
    def test_a_side_holds_one_open_label_of_a_type_and_an_ended_one_frees_it(self, ends) -> None:
        a, b = CharacterSheetFactory(), CharacterSheetFactory()
        friend = RelationshipTypeFactory(name="Friend")
        side = get_or_create_side(source=a.primary_persona, target=b.primary_persona)
        is_open = False
        for ended in ends:
            if is_open:
                with self.assertRaises(TieError):
                    declare_label(side=side, type=friend)
            else:
                self.assertEqual(
                    declare_label(side=side, type=friend).awareness, LabelAwareness.PRIVATE
                )
                is_open = True
            if ended:
                end_label(label=side.open_labels().get())
                is_open = False
            self.assertEqual(side.open_labels().count(), int(is_open))
        self.assertEqual(
            RelationshipLabel.objects.filter(relationship=side, ended_at__isnull=True).count(),
            int(is_open),
        )

"""A combat action with a check context: declared now, rolled when the round resolves
(#5381 step 3).

The rules, in the owner's words and the coordinator's rulings on them:

    30. "Every check a player chooses to make carries that list: a scene action, a plain
        roll, a mission step, a combat action and a cast."
    35. "A reverie is spent before the roll."
    36. "One reverie can be spent on a roll. It lifts the final result one tier."

* One stored action is one tagged check, on its first roll.
* A redeclare replaces the context.
* A compelled or forced action carries no context.
* A round that ends without the action rolling releases the stored context.
* A declaration that names no goal, no quirk and no reverie behaves exactly as before.

Ysmay declares Ember Lash at Gristle through the web's dispatch
(``dispatch_player_action``, backend ``combat``, slot ``focused``) and the round resolves
with every roll forced to one tier, so the only difference between two rounds is the check
context. The journey of the same thing is
``integration_tests/test_tagged_check_journeys.py``, which runs on PostgreSQL only.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from django.test import TestCase

from actions.constants import ActionBackend
from actions.errors import ActionDispatchError
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from evennia_extensions.factories import AccountFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.outcome_models import ConsequenceOutcome
from world.checks.test_helpers import force_every_check_outcome, seed_doubling_ladder
from world.combat.compulsion import _compulsion_acts
from world.combat.constants import (
    CONCENTRATION_CHECK_TYPE_NAME,
    ActionCategory,
    EncounterOutcome,
    OpponentTier,
    ParticipantStatus,
    RiskLevel,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatRoundAction, SustainedAction
from world.combat.services import (
    add_participant,
    begin_declaration_phase,
    complete_encounter,
    declare_flee,
    resolve_round,
)
from world.goals.factories import CharacterGoalFactory
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.magic.seeds_cast import ensure_technique_cast_content
from world.magic.services.magic_skills import resolve_cast_check
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import StoredCheckContext, TaggedCheck
from world.quirks.services import reveries_held
from world.quirks.tests.roll_setup import hold, make_player, make_room, outcome_tiers
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneParticipationFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.traits.factories import CheckSystemSetupFactory
from world.vitals.models import CharacterVitals


class CombatCheckContextCase(TestCase):
    """Ysmay, with a goal worth 10 points, a like and a struggle, fights Gristle."""

    def setUp(self) -> None:
        # A rank at level 1 is 20 points here, so 10 goal points (10%) are worth 2 (#6099).
        seed_doubling_ladder()
        CheckSystemSetupFactory.create()
        self.tiers = outcome_tiers()
        self.room = make_room("The Lantern")
        self.ysmay = make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        CharacterAnimaFactory(character=self.sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=50, max_health=50, base_max_health=50
        )
        self.goal = CharacterGoalFactory(character=self.sheet, points=10)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE)
        self.struggle = QuirkFactory(character=self.sheet, kind=QuirkKind.STRUGGLE)
        self.strike = TechniqueFactory(
            name="Ember Lash",
            gift=GiftFactory(),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=EffectTypeFactory(name="Ember Lash effect", base_power=5),
            action_category=ActionCategory.PHYSICAL,
            action_template=ensure_technique_cast_content(),
        )
        grant_technique(self.sheet.primary_persona, self.strike)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            risk_level=RiskLevel.MODERATE,
            room=self.room,
        )
        # A GM runs the scene, so each test opens the next round itself (#5753).
        SceneParticipationFactory(scene=self.encounter.scene, account=AccountFactory(), is_gm=True)
        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool)
        self.gristle = CombatOpponentFactory(
            encounter=self.encounter,
            name="Gristle",
            tier=OpponentTier.MOOK,
            health=5000,
            max_health=5000,
            threat_pool=pool,
        )
        self.participant = add_participant(self.encounter, self.sheet)
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()
        self.offense_check = resolve_cast_check(self.ysmay, self.strike).check_type

    def declare(self, technique=None, slot: str = "focused", **kwargs):
        """Send one declaration as the web's declaration card does."""
        technique = technique or self.strike
        with self.captureOnCommitCallbacks(execute=True):
            return dispatch_player_action(
                self.ysmay,
                ActionRef(
                    backend=ActionBackend.COMBAT,
                    technique_id=technique.pk,
                    action_slot=slot,
                ),
                {
                    "effort_level": "medium",
                    "focused_opponent_target_id": self.gristle.pk,
                    **kwargs,
                },
            )

    def declared(self) -> CombatRoundAction:
        return CombatRoundAction.objects.get(
            participant=self.participant, round_number=self.encounter.round_number
        )

    def stored(self) -> StoredCheckContext | None:
        return StoredCheckContext.objects.filter(
            combat_round_action__participant=self.participant
        ).first()

    def resolve(self, landing: str = "Success"):
        """Resolve the round with every roll landing on ``landing``; the offense roll's
        inputs come back."""
        with (
            force_every_check_outcome(self.tiers[landing]) as capture,
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(self.encounter)
        return next(call for call in capture.calls if call.check_type == self.offense_check)

    def next_round(self) -> None:
        self.encounter.refresh_from_db()
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()


class ATaggedCombatAction(CombatCheckContextCase):
    """The context is kept with the declaration and used when the round rolls it."""

    def test_a_declaration_with_no_context_stores_nothing_and_rolls_as_before(self) -> None:
        result = self.declare()

        assert result.deferred
        assert self.stored() is None
        self.resolve()
        assert not TaggedCheck.objects.exists()
        assert reveries_held(self.sheet) == 0

    def test_a_tagged_action_draws_the_goal_bonus_and_writes_one_record(self) -> None:
        self.declare()
        plain = self.resolve()
        self.next_round()

        self.declare(tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk)

        # Declared: kept with the round's row, and nothing drawn or written yet.
        kept = self.stored()
        assert kept is not None
        assert (kept.goal, kept.quirk, kept.spend_reverie) == (self.goal, self.like, False)
        assert kept.combat_round_action == self.declared()
        assert not TaggedCheck.objects.exists()

        tagged = self.resolve()

        assert tagged.extra_modifiers == plain.extra_modifiers + 2
        assert tagged.target_difficulty == plain.target_difficulty
        record = TaggedCheck.objects.get()
        assert (record.goal, record.quirk) == (self.goal, self.like)
        assert record.goal_bonus == 2
        assert record.reverie_spent is False
        assert record.outcome == self.tiers["Success"]
        # The record points at the row the action printed and the roll stored against it.
        action = self.declared()
        assert action.interaction_id is not None
        assert record.interaction_id == action.interaction_id
        stored_roll = ConsequenceOutcome.objects.get(
            combat_interaction_id=action.interaction_id, character=self.sheet
        )
        assert record.consequence_outcome == stored_roll
        # Opened once: the row is gone, and the like's success earned a reverie.
        assert self.stored() is None
        assert reveries_held(self.sheet) == 1

    def test_a_spent_reverie_is_taken_at_the_roll_and_lifts_the_result_one_tier(self) -> None:
        hold(self.sheet, 2)

        self.declare(spend_reverie=True)

        assert reveries_held(self.sheet) == 2
        assert self.stored().spend_reverie is True

        self.resolve("Success")

        record = TaggedCheck.objects.get()
        assert record.reverie_spent is True
        assert record.outcome == self.tiers["Critical Success"]
        assert record.consequence_outcome.outcome == self.tiers["Critical Success"]
        assert reveries_held(self.sheet) == 1

    def test_with_no_reverie_held_at_the_roll_the_action_goes_ahead_unlifted(self) -> None:
        hold(self.sheet, 1)
        self.declare(tag_quirk_id=self.struggle.pk, spend_reverie=True)
        # She spends it elsewhere before the round resolves.
        hold(self.sheet, 0)

        self.resolve("Partial Success")

        record = TaggedCheck.objects.get()
        assert record.reverie_spent is False
        assert record.outcome == self.tiers["Partial Success"]
        assert reveries_held(self.sheet) == 0

    def test_a_tagged_failure_crashes_out_once(self) -> None:
        self.declare(tag_quirk_id=self.struggle.pk)

        with mock.patch("world.quirks.check_context.run_crashout") as crashout:
            self.resolve("Failure")

        record = TaggedCheck.objects.get()
        (call,) = crashout.call_args_list
        assert call.args[0] == self.sheet
        assert call.args[1] == record
        assert reveries_held(self.sheet) == 0

    def test_another_characters_entry_is_refused_before_anything_is_declared(self) -> None:
        hobb = make_player("Hobb", room=self.room)
        theirs = QuirkFactory(character=hobb.sheet_data)

        with self.assertRaises(ActionDispatchError) as refused:
            self.declare(tag_quirk_id=theirs.pk)

        assert refused.exception.code == ActionDispatchError.CHECK_CONTEXT_REFUSED
        assert refused.exception.user_message == "No such like or struggle found."
        assert not CombatRoundAction.objects.exists()
        assert not StoredCheckContext.objects.exists()


class RedeclaringACombatAction(CombatCheckContextCase):
    """The round's row is rewritten by every declaration, and the context with it."""

    def test_a_redeclare_replaces_the_context(self) -> None:
        hold(self.sheet, 1)
        self.declare(tag_goal_id=self.goal.pk, spend_reverie=True)

        self.declare(tag_quirk_id=self.struggle.pk)

        kept = self.stored()
        assert (kept.goal, kept.quirk, kept.spend_reverie) == (None, self.struggle, False)
        assert StoredCheckContext.objects.count() == 1

        self.resolve("Success")

        record = TaggedCheck.objects.get()
        assert (record.goal, record.quirk) == (None, self.struggle)
        assert record.reverie_spent is False
        assert record.outcome == self.tiers["Success"]
        # The reverie she first asked to spend was never taken; the struggle's success paid one.
        assert reveries_held(self.sheet) == 2

    def test_a_redeclare_with_no_context_leaves_the_action_carrying_none(self) -> None:
        hold(self.sheet, 1)
        self.declare(tag_goal_id=self.goal.pk, spend_reverie=True)

        self.declare()

        assert self.stored() is None
        self.resolve()
        assert not TaggedCheck.objects.exists()
        assert reveries_held(self.sheet) == 1

    def test_a_different_action_declared_after_drops_the_context(self) -> None:
        self.declare(tag_goal_id=self.goal.pk)

        declare_flee(self.participant)

        assert self.declared().focused_action is None
        assert self.stored() is None

    def test_a_passive_declared_after_keeps_the_focused_actions_context(self) -> None:
        calm = TechniqueFactory(
            name="Steady Breath",
            gift=GiftFactory(),
            intensity=1,
            control=5,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_category=ActionCategory.MENTAL,
            action_template=ensure_technique_cast_content(),
        )
        grant_technique(self.sheet.primary_persona, calm)
        self.declare(tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk, spend_reverie=True)

        self.declare(calm, "passive-mental")

        action = self.declared()
        assert (action.focused_action, action.mental_passive) == (self.strike, calm)
        kept = self.stored()
        assert (kept.goal, kept.quirk, kept.spend_reverie) == (self.goal, self.like, True)
        assert kept.combat_round_action == action


class AnActionThePlayerDidNotChoose(CombatCheckContextCase):
    """A context is given to the action the player declared, never to one forced on her."""

    def test_a_compelled_strike_carries_no_context(self) -> None:
        hold(self.sheet, 1)
        self.declare(tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk, spend_reverie=True)
        berserk = SimpleNamespace(condition=SimpleNamespace(name="Berserk"))

        # The compulsion wins its resist roll: her declaration is deleted and the
        # compulsion declares its own attack in its place.
        with self.captureOnCommitCallbacks(execute=True):
            _compulsion_acts(self.participant, self.declared(), berserk, name="Ysmay")

        forced = self.declared()
        assert forced.declared_by_compulsion is True
        assert not StoredCheckContext.objects.exists()
        self.resolve()
        assert not TaggedCheck.objects.exists()
        assert reveries_held(self.sheet) == 1


class ARoundThatEndsWithoutTheRoll(CombatCheckContextCase):
    """Nothing is taken until the roll, so an action that never rolls only loses its tag."""

    def test_an_action_whose_caster_cannot_act_releases_its_context(self) -> None:
        hold(self.sheet, 1)
        self.declare(tag_goal_id=self.goal.pk, spend_reverie=True)
        # She is taken out before her action resolves: it never rolls.
        self.participant.status = ParticipantStatus.REMOVED
        self.participant.save(update_fields=["status"])

        with self.captureOnCommitCallbacks(execute=True):
            resolve_round(self.encounter)

        assert not StoredCheckContext.objects.exists()
        assert not TaggedCheck.objects.exists()
        assert reveries_held(self.sheet) == 1

    def test_a_fight_that_ends_while_she_is_declaring_releases_its_context(self) -> None:
        hold(self.sheet, 1)
        self.declare(tag_quirk_id=self.like.pk, spend_reverie=True)

        with self.captureOnCommitCallbacks(execute=True):
            complete_encounter(self.encounter, outcome=EncounterOutcome.ABANDONED)

        assert not StoredCheckContext.objects.exists()
        assert not TaggedCheck.objects.exists()
        assert reveries_held(self.sheet) == 1


class ATechniqueHeldOverRounds(CombatCheckContextCase):
    """A technique that winds up is declared in one round and rolls in a later one."""

    def setUp(self) -> None:
        super().setUp()
        CheckTypeFactory(
            name=CONCENTRATION_CHECK_TYPE_NAME,
            category=CheckCategoryFactory(name="composure checks"),
        )
        self.strike.windup_rounds = 1
        self.strike.save(update_fields=["windup_rounds"])
        # Gristle plans no attack (no threat pool), so nothing hits her while she holds
        # the cast and what becomes of it is the test's to decide, not the dice's.
        self.gristle.threat_pool = None
        self.gristle.save(update_fields=["threat_pool"])

    def hold_through_the_declaring_round(self) -> SustainedAction:
        """She declares the tagged cast and the declaring round resolves around her."""
        self.declare(tag_goal_id=self.goal.pk)
        held = SustainedAction.objects.get()
        declaring_row = self.declared()
        with (
            force_every_check_outcome(self.tiers["Success"]),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(self.encounter)
        # The declaring round rolls nothing for her, and the held action keeps its tag.
        assert self.stored().combat_round_action == declaring_row
        assert not TaggedCheck.objects.exists()
        self.next_round()
        return held

    def test_the_context_goes_with_the_action_to_the_round_it_rolls_in(self) -> None:
        held = self.hold_through_the_declaring_round()

        self.resolve()

        assert not SustainedAction.objects.filter(pk=held.pk).exists()
        record = TaggedCheck.objects.get()
        assert record.goal == self.goal
        assert record.goal_bonus == 2
        assert record.interaction_id == self.declared().interaction_id
        assert self.stored() is None

    def test_a_held_cast_that_breaks_releases_its_context(self) -> None:
        held = self.hold_through_the_declaring_round()
        # She was hit more often than she could absorb: the cast breaks at maturation.
        held.downgrades = held.absorption_budget + 1
        held.save(update_fields=["downgrades"])

        with (
            force_every_check_outcome(self.tiers["Success"]),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(self.encounter)

        assert not SustainedAction.objects.exists()
        assert not StoredCheckContext.objects.exists()
        assert not TaggedCheck.objects.exists()

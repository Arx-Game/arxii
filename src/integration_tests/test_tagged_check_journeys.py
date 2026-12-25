"""Journeys for saying a roll is about a goal or a quirk, and spending a reverie (#5381).

Ysmay holds a goal worth 10 points, a like and a struggle. In the Lantern, with Hobb
looking on and Wren running the scene:

- She rolls a plain check and says it is about her goal and her like, with a reverie.
  The owner's rules, from the issue: "The bonus on a check is the points of the one goal
  the player names" (44); "One reverie can be spent on a roll. It lifts the final result
  one tier" (36); "one for the first roll tagged with a like that succeeds" (38); "A
  success bought with a reverie also counts toward earning a reverie" (40).
- She rolls about her goal twice in a scene that stores nothing. The second roll gets no
  bonus: "The goal limit should not be tied to the fact it is in an interaction, but that
  a check was done using it" (the owner, 2026-12-06).
- She fails a roll about her struggle: "When a check tagged with a goal, a like or a
  struggle fails, the character takes extra fatigue" (25), and the roll reaches the
  crashout once.
- She tags a roll and crashes out (rulings 25, 26, 28 and 65, call 96). A failed social
  check about her struggle costs "a flat 10" of social fatigue and 2 Dismay, and she alone
  reads "You become more socially fatigued. <New state>." A Partial Success "neither
  earns nor costs". With Insufferably Smug "every crashout is three times as bad"; with
  Hubris a failed goal check adds 10 more Dismay; any other check pays from the mental
  pool.
- Each reader's feed row follows rulings 27 and 42: the tag for her and for staff, "a
  reverie was spent" also for the scene's GM, nothing for Hobb, and nothing in the frame
  pushed to the room.
- She intimidates Hobb through the request API. "The result (and the crashout, the
  record's outcome) exists only after the target's player has answered" (the roll set-up
  ruling of 2026-12-05), and the reverie is taken then.
- She declares a strike at Gristle in a fight, from the web's declaration card. The
  context waits with the declaration until the round resolves; declaring again replaces
  it.
- She poses with a tag and no roll (call 95), reads her record of the like and writes a
  note on one use (ruling 16).
- Hobb nominates a roll she said was about her struggle, and the week turns (rulings 50
  and 53, ruling 50 as the owner corrected it on 2026-12-06): she is paid the week's
  second nomination award, the one for a goal or a quirk, in full beside the regular one
  and, holding Real Winners Quit, development on the skill she rolled; Hobb is paid and
  told nothing.

Results are forced to a named tier, so nothing here depends on a chart or on the dice.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch
import uuid

from evennia.utils.ansi import strip_ansi

from actions.constants import ActionCategory, ActionTargetType
from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_the_wheel_journeys import persona_of
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.constants import (
    ActionCategory as CombatActionCategory,
    OpponentTier,
    RiskLevel,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatRoundAction
from world.combat.services import add_participant, begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import ConditionStageFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.consent.factories import SocialConsentCategoryFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import DistinctionCrashoutCondition
from world.fatigue.models import FatiguePool
from world.game_clock.tasks import weekly_rollover_task
from world.game_clock.week_services import get_current_game_week
from world.goals.factories import CharacterGoalFactory
from world.goals.services import goal_bonuses_used_today
from world.magic.factories import (
    CharacterAnimaFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.magic.seeds_cast import ensure_technique_cast_content
from world.mechanics.constants import (
    CRASHOUT_CATEGORY_NAME,
    CRASHOUT_FATIGUE_PERCENT_TARGET_NAME,
    TAGGED_DEVELOPMENT_CATEGORY_NAME,
    TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.narrative.models import NarrativeMessageDelivery
from world.progression.constants import NominationTargetType
from world.progression.models import DevelopmentTransaction, XPTransaction
from world.progression.types import DevelopmentSource, ProgressionReason
from world.quirks.constants import QuirkKind
from world.quirks.factories import QuirkFactory
from world.quirks.models import (
    SINGLETON_PK,
    QuirkConfig,
    ReveriePool,
    StoredCheckContext,
    TaggedCheck,
)
from world.quirks.services import reveries_held
from world.scenes.action_models import SceneActionRequest
from world.scenes.constants import RoundStatus, ScenePrivacyMode
from world.scenes.factories import SceneFactory, SceneGMParticipationFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.skills.factories import SkillFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS, LIFTED_OUTCOME_LEVELS
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CharacterTraitValue, ResultChart, TraitCategory
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.models import CharacterVitals

GOAL_TITLE = "Take the seat on the council"
LIKE_NAME = "A good argument"
STRUGGLE_NAME = "Being laughed at"

CRASHOUT = "world.quirks.check_context.run_crashout"
#: Dismay's three texts (#5560, ruled 2026-12-15): the long text read on looking it up,
#: the line told when it lands, and the line told when its first level is reached.
ALL_ABOUT_DISMAY = "<all about Dismay>"
DISMAY_LANDS = "<Dismay lands on her>"
ALAS_IS_REACHED = "<Alas is reached>"


class _TheLanternWithEntries(JourneyCase):
    """Ysmay, Hobb and Wren in the Lantern; Wren runs the scene."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ResultChart.clear_cache()
        self.addCleanup(ResultChart.clear_cache)
        self.seed_social_engagement()
        self.tiers = {
            name: ensure_canonical_check_outcome(name)
            for name in (*CANONICAL_OUTCOME_LEVELS, *LIFTED_OUTCOME_LEVELS)
        }
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        self.scene = SceneFactory(room=self.room)
        SceneGMParticipationFactory(scene=self.scene, account=self.account_of(self.wren))
        self.sheet = self.ysmay.sheet_data
        self.goal = CharacterGoalFactory(character=self.sheet, title=GOAL_TITLE, points=10)
        self.like = QuirkFactory(character=self.sheet, kind=QuirkKind.LIKE, name=LIKE_NAME)
        self.struggle = QuirkFactory(
            character=self.sheet, kind=QuirkKind.STRUGGLE, name=STRUGGLE_NAME
        )
        self.check = CheckTypeFactory(name="<Test check>")

    def hold(self, count: int) -> None:
        ReveriePool.objects.update_or_create(character=self.sheet, defaults={"held": count})

    def roll(self, landing: str, *, check: Any = None, **kwargs: Any) -> Any:
        with force_check_outcome(self.tiers[landing]) as capture:
            result = self.web(
                self.ysmay,
                "scene_self_check",
                check_type_ref=(check or self.check).pk,
                difficulty="normal",
                **kwargs,
            )
        self.assertTrue(result.detail.success, result.detail.message)
        return capture

    def feed_row(self, account: Any, interaction_id: int) -> dict[str, Any]:
        response = self.api(account).get("/api/interactions/", {"scene": self.scene.pk})
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        rows = data["results"] if isinstance(data, dict) else data
        (row,) = [row for row in rows if row["id"] == interaction_id]
        return row

    def as_ysmay(self) -> Any:
        client = self.api(self.account_of(self.ysmay))
        client.credentials(HTTP_X_CHARACTER_ID=str(self.ysmay.pk))
        return client


class ARollAboutAGoalAndALike(_TheLanternWithEntries):
    def test_the_goal_adds_its_points_the_reverie_lifts_and_the_like_pays(self) -> None:
        self.hold(1)
        plain = self.roll("Success")

        tagged = self.roll(
            "Success", tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk, spend_reverie=True
        )

        # The goal's 10 points, on top of whatever the untagged roll carried.
        self.assertEqual(tagged.extra_modifiers, plain.extra_modifiers + 10)
        self.assertEqual(tagged.target_difficulty, plain.target_difficulty)
        record = TaggedCheck.objects.get()
        self.assertEqual((record.goal, record.quirk), (self.goal, self.like))
        self.assertEqual(record.goal_bonus, 10)
        self.assertTrue(record.reverie_spent)
        # A Success lifted one tier.
        self.assertEqual(record.outcome, self.tiers["Critical Success"])
        self.assertEqual(record.consequence_outcome.outcome, self.tiers["Critical Success"])
        # One spent, and the like's first success of the week paid one back.
        self.assertEqual(reveries_held(self.sheet), 1)

    def test_a_second_roll_about_the_goal_the_same_day_adds_nothing(self) -> None:
        self.roll("Success", tag_goal_id=self.goal.pk)
        plain = self.roll("Success")

        second = self.roll("Success", tag_goal_id=self.goal.pk)

        self.assertEqual(second.extra_modifiers, plain.extra_modifiers)
        self.assertEqual(
            list(TaggedCheck.objects.order_by("pk").values_list("goal_bonus", flat=True)),
            [10, 0],
        )

    def test_a_roll_in_an_ephemeral_scene_uses_the_days_bonus_too(self) -> None:
        # The owner, 2026-12-06: "we need to care about it being used, even if the
        # interaction is not recorded."
        # An ephemeral scene can be held only in a room that is not publicly listed.
        profile = self.room.room_profile
        profile.is_public = False
        profile.save(update_fields=["is_public"])
        self.scene.privacy_mode = ScenePrivacyMode.EPHEMERAL
        self.scene.save()
        plain = self.roll("Success")

        first = self.roll("Success", tag_goal_id=self.goal.pk)
        second = self.roll("Success", tag_goal_id=self.goal.pk)

        self.assertEqual(first.extra_modifiers, plain.extra_modifiers + 10)
        self.assertEqual(second.extra_modifiers, plain.extra_modifiers)
        # Nothing of either roll is stored there, and the day's bonus is used all the same.
        self.assertFalse(TaggedCheck.objects.exists())
        self.assertEqual(goal_bonuses_used_today(self.sheet), 1)

    def test_a_failed_roll_about_a_struggle_reaches_the_crashout_once(self) -> None:
        with patch(CRASHOUT) as crashout:
            self.roll("Failure", tag_quirk_id=self.struggle.pk)
            # A Partial Success neither earns nor costs (ruling 28).
            self.roll("Partial Success", tag_quirk_id=self.struggle.pk)

        self.assertEqual(crashout.call_count, 1)
        self.assertEqual(crashout.call_args.args[0], self.sheet)
        self.assertEqual(reveries_held(self.sheet), 0)

    def test_someone_elses_entry_is_refused_and_nothing_rolls(self) -> None:
        theirs = QuirkFactory(character=self.hobb.sheet_data)
        self.hold(1)

        with force_check_outcome(self.tiers["Success"]) as capture:
            result = self.web(
                self.ysmay,
                "scene_self_check",
                check_type_ref=self.check.pk,
                difficulty="normal",
                tag_quirk_id=theirs.pk,
                spend_reverie=True,
            )

        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, "No such like or struggle found.")
        self.assertEqual(capture.calls, [])
        self.assertEqual(reveries_held(self.sheet), 1)


class ATaggedRollThatCrashesOut(_TheLanternWithEntries):
    """She fails a roll she said was about her struggle, in front of Hobb and Wren.

    Staff have marked the test check's category as social (call 96) and linked Dismay on
    the settings row, with its three levels at 10, 30 and 90 points. Her composure and
    her stability are 2000, far above any character's, so each pool holds 2000 or more
    (10 for each 10 points of the stat) and every amount here leaves her in the first
    zone: the line's new state is "Fresh" whatever else a level adds to her capacity.
    What a plain roll costs is measured from an untagged roll first, and the crashout is
    what a tagged roll costs on top of it.
    """

    def setUp(self) -> None:
        super().setUp()
        category = self.check.category
        category.is_social = True
        category.save()
        self.lore = CheckTypeFactory(name="<Lore check>", category=CheckCategoryFactory())
        for stat, stat_category in (
            ("composure", TraitCategory.SOCIAL),
            ("stability", TraitCategory.MENTAL),
        ):
            CharacterTraitValue.objects.update_or_create(
                character=self.sheet,
                trait=StatTraitFactory(name=stat, category=stat_category),
                defaults={"value": 2000},
            )
        self.dismay = ConditionTemplateFactory(
            name="Dismay",
            description=ALL_ABOUT_DISMAY,
            player_description=DISMAY_LANDS,
        )
        self.alas, _alack, _woe = (
            ConditionStageFactory(
                condition=self.dismay,
                stage_order=order,
                name=name,
                description=f"<{name} is reached>",
                severity_threshold=threshold,
                rounds_to_next=None,
            )
            for order, name, threshold in ((1, "Alas", 10), (2, "Alack", 30), (3, "Woe", 90))
        )
        QuirkConfig.objects.update_or_create(
            pk=SINGLETON_PK, defaults={"dismay_condition": self.dismay}
        )
        for character in (self.ysmay, self.hobb, self.wren):
            self.watch(character)
            self.connect_telnet(character)

    def fail(self, landing: str = "Failure", **kwargs: Any) -> None:
        """A roll that lands on ``landing``, with the lines its commit sends sent too."""
        with self.captureOnCommitCallbacks(execute=True):
            self.roll(landing, **kwargs)

    def fatigue(self) -> tuple[int, int, int]:
        """Ysmay's (social, mental, physical) fatigue. A character with no row has none."""
        return (
            FatiguePool.objects.filter(character_sheet=self.sheet)
            .values_list("social_current", "mental_current", "physical_current")
            .first()
        ) or (0, 0, 0)

    def cost_of(self, landing: str = "Failure", **kwargs: Any) -> tuple[int, int, int]:
        """What one roll adds to each of her pools."""
        before = self.fatigue()
        self.fail(landing, **kwargs)
        after = self.fatigue()
        return (after[0] - before[0], after[1] - before[1], after[2] - before[2])

    def dismay_points(self) -> int | None:
        return (
            ConditionInstance.objects.filter(target=self.ysmay, condition=self.dismay)
            .values_list("severity", flat=True)
            .first()
        )

    def lines_told(self, character: Any, line: str) -> int:
        """How many times ``character`` has been told exactly ``line`` in this test."""
        return self.mailbox(character).lines.count(line)

    def fatigue_lines(self, character: Any) -> list[str]:
        """The crashout lines stored for ``character``'s player, oldest first."""
        return [
            body
            for body in NarrativeMessageDelivery.objects.filter(
                recipient_character_sheet=character.sheet_data
            )
            .order_by("pk")
            .values_list("message__body", flat=True)
            if "fatigued" in body
        ]

    def test_a_failed_social_roll_about_her_struggle_costs_her_and_tells_her_alone(self) -> None:
        plain = self.cost_of("Failure")
        self.assertEqual(self.fatigue_lines(self.ysmay), [])
        self.assertIsNone(self.dismay_points())

        tagged = self.cost_of("Failure", tag_quirk_id=self.struggle.pk)

        # A flat 10 into the social pool, on top of what the roll itself costs.
        self.assertEqual(tagged, (plain[0] + 10, plain[1], plain[2]))
        self.assertEqual(self.dismay_points(), 2)
        # Two points are below Alas's 10, so she is at no level of Dismay yet.
        first = ConditionInstance.objects.get(target=self.ysmay, condition=self.dismay)
        self.assertIsNone(first.current_stage)
        # #5560: Dismay has landed on her, so she is told its line. She has reached no
        # level, so she is told no level's line. Nobody else is told either.
        self.assertEqual(self.lines_told(self.ysmay, DISMAY_LANDS), 1)
        self.assertNotTold(self.ysmay, ALAS_IS_REACHED)
        for onlooker in (self.hobb, self.wren):
            self.assertNotTold(onlooker, DISMAY_LANDS)
        # #5560: what she reads on looking Dismay up is its long description.
        listed = self.api(self.account_of(self.ysmay)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.ysmay.pk)
        )
        self.assertEqual(
            [row["description"] for row in listed.json() if row["name"] == "Dismay"],
            [ALL_ABOUT_DISMAY],
        )
        self.assertEqual(
            self.fatigue_lines(self.ysmay), ["You become more socially fatigued. Fresh."]
        )
        self.assertTold(self.ysmay, "You become more socially fatigued. Fresh.")
        # Nobody else is sent it, stored or live, and no row pushed to the room says so.
        for onlooker in (self.hobb, self.wren):
            self.assertEqual(self.fatigue_lines(onlooker), [])
            self.assertNotTold(onlooker, "fatigued")
            self.assertNotShownRow(onlooker, "fatigued")

        # A Partial Success neither earns nor costs (ruling 28).
        partial = self.cost_of("Partial Success", tag_quirk_id=self.struggle.pk)

        self.assertEqual(partial, self.cost_of("Partial Success"))
        self.assertEqual(self.dismay_points(), 2)
        self.assertEqual(len(self.fatigue_lines(self.ysmay)), 1)
        self.assertEqual(reveries_held(self.sheet), 0)

    def test_cards_make_it_worse_and_any_other_check_pays_from_the_mental_pool(self) -> None:
        # Insufferably Smug: "Every crashout is three times as bad."
        grant_lever(self.sheet, CRASHOUT_CATEGORY_NAME, CRASHOUT_FATIGUE_PERCENT_TARGET_NAME, 200)
        # Hubris: "Any failed goal check adds a large flat amount of Dismay, 10".
        hubris = DistinctionFactory(name="Hubris")
        CharacterDistinctionFactory(character=self.sheet, distinction=hubris)
        DistinctionCrashoutCondition.objects.create(
            distinction=hubris, condition=self.dismay, amount=10, needs_goal_tag=True
        )
        plain_social = self.cost_of("Failure")
        plain_lore = self.cost_of("Failure", check=self.lore)

        about_her_goal = self.cost_of(
            "Failure", tag_goal_id=self.goal.pk, tag_quirk_id=self.struggle.pk
        )

        self.assertEqual(about_her_goal, (plain_social[0] + 30, plain_social[1], plain_social[2]))
        # The crashout's 2 and Hubris's 10, which is past Alas's 10 points.
        self.assertEqual(self.dismay_points(), 12)
        instance = ConditionInstance.objects.get(target=self.ysmay, condition=self.dismay)
        self.assertEqual(instance.current_stage, self.alas)
        # #5560: "First time, then each stage". Dismay landed and reached Alas in one
        # roll, so she is told Dismay's line and then Alas's.
        told = self.mailbox(self.ysmay).lines
        self.assertLess(told.index(DISMAY_LANDS), told.index(ALAS_IS_REACHED))

        # A check whose category is not social: the mental pool, and no goal this time,
        # so Hubris adds nothing.
        about_her_struggle = self.cost_of("Failure", check=self.lore, tag_quirk_id=self.struggle.pk)

        self.assertEqual(about_her_struggle, (plain_lore[0], plain_lore[1] + 30, plain_lore[2]))
        self.assertEqual(self.dismay_points(), 14)
        # #5560: two more points leave her at Alas, so neither line is told again.
        self.assertEqual(self.lines_told(self.ysmay, DISMAY_LANDS), 1)
        self.assertEqual(self.lines_told(self.ysmay, ALAS_IS_REACHED), 1)
        self.assertEqual(
            self.fatigue_lines(self.ysmay),
            [
                "You become more socially fatigued. Fresh.",
                "You become more mentally fatigued. Fresh.",
            ],
        )
        self.assertEqual(self.fatigue_lines(self.hobb), [])
        self.assertNotTold(self.hobb, "fatigued")


class WhoIsShownTheTag(_TheLanternWithEntries):
    def test_each_reader_gets_what_the_rulings_allow(self) -> None:
        self.hold(1)
        # Everyone has entered the scene, so its rows are theirs to read.
        for character in (self.ysmay, self.hobb, self.wren):
            self.telnet(character, "say Hello.")
        hobb_box = self.mailbox(self.hobb)

        with self.captureOnCommitCallbacks(execute=True):
            self.roll(
                "Success", tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk, spend_reverie=True
            )

        record = TaggedCheck.objects.get()
        row_id = record.interaction_id

        mine = self.feed_row(self.account_of(self.ysmay), row_id)["check_context"]
        self.assertEqual(mine["tagged_check_id"], record.pk)
        self.assertEqual([tag["name"] for tag in mine["tags"]], [GOAL_TITLE, LIKE_NAME])
        self.assertTrue(mine["reverie_spent"])

        gm = self.feed_row(self.account_of(self.wren), row_id)["check_context"]
        self.assertEqual(gm, {"tagged_check_id": None, "tags": [], "reverie_spent": True})

        hobbs_row = self.feed_row(self.account_of(self.hobb), row_id)
        self.assertIsNone(hobbs_row["check_context"])
        self.assertNotIn(GOAL_TITLE, str(hobbs_row))
        self.assertNotIn(LIKE_NAME, str(hobbs_row))

        # The frame pushed to everyone in the room carries none of it.
        frames = [
            kwargs["interaction"][1] for _args, kwargs in hobb_box.calls if "interaction" in kwargs
        ]
        self.assertTrue(frames)
        for frame in frames:
            self.assertNotIn("check_context", frame)
            self.assertNotIn(GOAL_TITLE, str(frame))
            self.assertNotIn(LIKE_NAME, str(frame))


class ASceneActionWaitsForItsAnswer(_TheLanternWithEntries):
    def setUp(self) -> None:
        super().setUp()
        template = ActionTemplateFactory(
            name="Intimidate",
            category=ActionCategory.SOCIAL,
            target_type=ActionTargetType.SINGLE,
            check_type=CheckTypeFactory(name="<Intimidation>"),
            consent_category=SocialConsentCategoryFactory(key="antagonism", name="<Antagonism>"),
        )
        template.category = ActionCategory.SOCIAL
        template.save(update_fields=["category"])

    def ask(self, **fields: Any) -> Any:
        return self.api(self.account_of(self.ysmay)).post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": persona_of(self.ysmay).pk,
                "target_persona": persona_of(self.hobb).pk,
                "action_key": "intimidate",
                **fields,
            },
            format="json",
        )

    def answer(self, request_id: int, decision: str, landing: str = "Success") -> Any:
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(self.tiers[landing]):
            return self.api(self.account_of(self.hobb)).post(
                f"/api/action-requests/{request_id}/respond/",
                {"decision": decision},
                format="json",
            )

    def test_nothing_is_taken_until_hobb_answers_and_then_one_roll_is_recorded(self) -> None:
        self.hold(1)

        asked = self.ask(tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk, spend_reverie=True)

        self.assertEqual(asked.status_code, 201, asked.content)
        self.assertEqual(reveries_held(self.sheet), 1)
        self.assertFalse(TaggedCheck.objects.exists())
        self.assertEqual(StoredCheckContext.objects.count(), 1)

        answered = self.answer(asked.json()["id"], "accept")

        self.assertEqual(answered.status_code, 200, answered.content)
        record = TaggedCheck.objects.get()
        self.assertEqual((record.goal, record.quirk), (self.goal, self.like))
        self.assertEqual(record.goal_bonus, 10)
        self.assertTrue(record.reverie_spent)
        self.assertEqual(record.outcome, self.tiers["Critical Success"])
        self.assertIsNotNone(record.interaction_id)
        self.assertFalse(StoredCheckContext.objects.exists())
        # One spent at the roll, one earned by the like's success.
        self.assertEqual(reveries_held(self.sheet), 1)

    def test_a_refusal_takes_nothing_and_records_nothing(self) -> None:
        self.hold(1)
        asked = self.ask(tag_goal_id=self.goal.pk, spend_reverie=True)

        answered = self.answer(asked.json()["id"], "deny")

        self.assertLess(answered.status_code, 300, answered.content)
        self.assertEqual(reveries_held(self.sheet), 1)
        self.assertFalse(TaggedCheck.objects.exists())

    def test_a_goal_that_is_not_hers_is_refused_before_any_request_exists(self) -> None:
        theirs = CharacterGoalFactory(character=self.hobb.sheet_data)

        asked = self.ask(tag_goal_id=theirs.pk)

        self.assertEqual(asked.status_code, 400, asked.content)
        self.assertEqual(asked.json()["detail"], ["No such goal found."])
        self.assertFalse(SceneActionRequest.objects.exists())


class ACombatActionWaitsForTheRound(_TheLanternWithEntries):
    """She declares Ember Lash at Gristle from the web's declaration card, and the round
    resolves later. The context is kept with the declaration and used when the round rolls
    it: "a combat action" is one of the checks ruling 30 lists."""

    def setUp(self) -> None:
        super().setUp()
        seed_damage_levels()
        CharacterAnimaFactory(character=self.sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=50, max_health=50, base_max_health=50
        )
        self.strike = TechniqueFactory(
            name="Ember Lash",
            gift=GiftFactory(),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=EffectTypeFactory(name="Ember Lash effect", base_power=5),
            action_category=CombatActionCategory.PHYSICAL,
            action_template=ensure_technique_cast_content(),
        )
        grant_technique(persona_of(self.ysmay), self.strike)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            risk_level=RiskLevel.MODERATE,
            room=self.room,
        )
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
        add_participant(self.encounter, self.sheet)
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()

    def declare(self, **kwargs: Any) -> Any:
        with self.captureOnCommitCallbacks(execute=True):
            return self.api(self.account_of(self.ysmay)).post(
                f"/api/actions/characters/{self.ysmay.pk}/dispatch/",
                {
                    "ref": {
                        "backend": "combat",
                        "technique_id": self.strike.pk,
                        "action_slot": "focused",
                    },
                    "kwargs": {
                        "effort_level": "medium",
                        "focused_opponent_target_id": self.gristle.pk,
                        **kwargs,
                    },
                },
                format="json",
            )

    def resolve(self, landing: str) -> None:
        with (
            force_every_check_outcome(self.tiers[landing]),
            self.captureOnCommitCallbacks(execute=True),
        ):
            resolve_round(self.encounter)

    def test_nothing_is_taken_until_the_round_rolls_and_then_one_roll_is_recorded(self) -> None:
        self.hold(1)

        declared = self.declare(
            tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk, spend_reverie=True
        )

        self.assertEqual(declared.status_code, 200, declared.content)
        self.assertEqual(declared.json()["message"], "Action declared for round resolution.")
        self.assertEqual(reveries_held(self.sheet), 1)
        self.assertFalse(TaggedCheck.objects.exists())
        self.assertEqual(StoredCheckContext.objects.count(), 1)

        self.resolve("Success")

        record = TaggedCheck.objects.get()
        self.assertEqual((record.goal, record.quirk), (self.goal, self.like))
        self.assertEqual(record.goal_bonus, 10)
        self.assertTrue(record.reverie_spent)
        self.assertEqual(record.outcome, self.tiers["Critical Success"])
        action = CombatRoundAction.objects.get(participant__character_sheet=self.sheet)
        self.assertIsNotNone(action.interaction_id)
        self.assertEqual(record.interaction_id, action.interaction_id)
        self.assertFalse(StoredCheckContext.objects.exists())
        # One spent at the roll, one earned by the like's success.
        self.assertEqual(reveries_held(self.sheet), 1)

    def test_declaring_again_replaces_what_the_action_is_about(self) -> None:
        self.hold(1)
        self.declare(tag_goal_id=self.goal.pk, spend_reverie=True)

        again = self.declare(tag_quirk_id=self.struggle.pk)

        self.assertEqual(again.status_code, 200, again.content)
        self.resolve("Success")
        record = TaggedCheck.objects.get()
        self.assertEqual((record.goal, record.quirk), (None, self.struggle))
        self.assertFalse(record.reverie_spent)
        self.assertEqual(record.outcome, self.tiers["Success"])
        # The reverie she first asked to spend was never taken; the struggle's success paid one.
        self.assertEqual(reveries_held(self.sheet), 2)

    def test_a_quirk_that_is_not_hers_is_refused_and_nothing_is_declared(self) -> None:
        theirs = QuirkFactory(character=self.hobb.sheet_data)

        declared = self.declare(tag_quirk_id=theirs.pk)

        self.assertEqual(declared.status_code, 400, declared.content)
        self.assertEqual(declared.json()["detail"], "No such like or struggle found.")
        self.assertFalse(CombatRoundAction.objects.exists())
        self.assertFalse(StoredCheckContext.objects.exists())


class ATagOnAPoseAndTheRecord(_TheLanternWithEntries):
    def test_she_tags_a_pose_reads_her_record_and_writes_a_note(self) -> None:
        self.roll("Success", tag_quirk_id=self.like.pk)
        posed = self.as_ysmay().post(
            "/api/interactions/submit-pose/",
            {
                "client_request_id": str(uuid.uuid4()),
                "persona_id": persona_of(self.ysmay).pk,
                "scene_id": self.scene.pk,
                "content": "Ysmay leans in, delighted to be contradicted.",
                "tag_goal_id": self.goal.pk,
                "tag_quirk_id": self.like.pk,
            },
            format="json",
        )
        self.assertEqual(posed.status_code, 201, posed.content)
        self.assertEqual(
            [tag["name"] for tag in posed.json()["check_context"]["tags"]], [GOAL_TITLE, LIKE_NAME]
        )

        record = self.as_ysmay().get(
            "/api/quirks/tagged-checks/",
            {"quirk": self.like.pk, "character_sheet": self.ysmay.pk},
        )

        self.assertEqual(record.status_code, 200, record.content)
        newest, oldest = record.json()["results"]
        # The pose: no roll, so no result. The roll: a Success.
        self.assertEqual(newest["interaction"], posed.json()["id"])
        self.assertIsNone(newest["outcome_name"])
        self.assertEqual(oldest["outcome_name"], "Success")
        self.assertEqual(oldest["scene_id"], self.scene.pk)
        # The pose alone was about the goal as well, so the goal's record holds it alone.
        of_the_goal = self.as_ysmay().get(
            "/api/quirks/tagged-checks/",
            {"goal": self.goal.pk, "character_sheet": self.ysmay.pk},
        )
        self.assertEqual([row["id"] for row in of_the_goal.json()["results"]], [newest["id"]])
        # A tag with no roll earned nothing more: the roll's one reverie is all she holds.
        self.assertEqual(reveries_held(self.sheet), 1)

        noted = self.as_ysmay().patch(
            f"/api/quirks/tagged-checks/{oldest['id']}/?character_sheet={self.ysmay.pk}",
            {"note": "The first time she enjoyed losing."},
            format="json",
        )

        self.assertEqual(noted.status_code, 200, noted.content)
        self.assertEqual(noted.json()["note"], "The first time she enjoyed losing.")
        cleared = self.as_ysmay().patch(
            f"/api/quirks/tagged-checks/{oldest['id']}/?character_sheet={self.ysmay.pk}",
            {"note": ""},
            format="json",
        )
        self.assertEqual((cleared.status_code, cleared.json()["note"]), (200, ""))
        # Hobb reads none of it, and cannot write on it.
        hobb = self.api(self.account_of(self.hobb))
        about_hobb = f"?character_sheet={self.hobb.pk}"
        self.assertEqual(hobb.get(f"/api/quirks/tagged-checks/{about_hobb}").json()["results"], [])
        refused = hobb.patch(
            f"/api/quirks/tagged-checks/{oldest['id']}/{about_hobb}",
            {"note": "Mine."},
            format="json",
        )
        self.assertEqual(refused.status_code, 404, refused.content)

    def test_she_reads_her_record_and_writes_a_note_from_telnet(self) -> None:
        """``like record`` lists each use with the number ``note`` takes (ruling 16);
        the note is hers alone to write, and another player's record lists nothing."""
        self.roll("Success", tag_goal_id=self.goal.pk, tag_quirk_id=self.like.pk)
        use = TaggedCheck.objects.get(character=self.sheet)

        told = strip_ansi(self.telnet(self.ysmay, "like record 1"))
        self.assertIn("Record", told)
        self.assertIn(f"[{use.pk}] Goal: {GOAL_TITLE}, Like: {LIKE_NAME} - ", told)
        self.assertIn(": Success", told)
        # Her struggle has never been used.
        self.assertIn("No uses recorded.", strip_ansi(self.telnet(self.ysmay, "struggle record 1")))

        self.assertIn(
            "Note written.",
            self.telnet(self.ysmay, f"like note {use.pk}=The first time she enjoyed losing."),
        )
        use.refresh_from_db()
        self.assertEqual(use.note, "The first time she enjoyed losing.")
        # The goal's command lists the same use, with the note under it.
        of_all = strip_ansi(self.telnet(self.ysmay, "goal record"))
        self.assertIn(f"[{use.pk}] Goal: {GOAL_TITLE}", of_all)
        self.assertIn("The first time she enjoyed losing.", of_all)

        # Hobb reads none of it and cannot write on it.
        self.assertIn("No uses recorded.", strip_ansi(self.telnet(self.hobb, "quirk record")))
        self.assertIn(
            f"'{use.pk}' not found.", self.telnet(self.hobb, f"quirk note {use.pk}=Mine.")
        )
        use.refresh_from_db()
        self.assertEqual(use.note, "The first time she enjoyed losing.")

        self.assertIn("goal note <record>=<note>", self.telnet(self.ysmay, "goal note"))
        self.assertIn("Note cleared.", self.telnet(self.ysmay, f"goal note {use.pk}="))
        use.refresh_from_db()
        self.assertEqual(use.note, "")


class ANominatedTaggedRollPaysAtTheWeeklyRun(_TheLanternWithEntries):
    """Hobb nominates the roll Ysmay said was about her struggle, and the week turns.

    The owner's rules: "A nominated interaction that carries a tagged check earns
    additional XP that tapers off. The XP is counted from the players who nominate it"
    (50); "a regular nomination (ie an old school vote) that for any interaction, vs one
    for a goal or a quirk, are separate xp awards, with different diminishing returns ...
    that's their 51st interaction nom, but first quirk/goal nom, so tiny + full"
    (2026-12-06); and Real Winners Quit, "Each interaction gives 20 times (its nominations
    plus 1)", paid "in the weekly run and never at the roll" (53). Hobb is the first
    person to nominate her this week on either curve, so each award is its first step, 3.
    Hobb, who nominated, learns nothing of the tag.
    """

    def setUp(self) -> None:
        super().setUp()
        # The week exists before anything is written in it: only this week's prose can be
        # nominated.
        get_current_game_week()
        self.skill = SkillFactory(name="Persuasion (tagged check journey)")
        CheckTypeTraitFactory(check_type=self.check, trait=self.skill)
        # Everyone has entered the scene, so its rows are theirs to read.
        for character in (self.ysmay, self.hobb, self.wren):
            self.telnet(character, "say Hello.")

    def test_the_weekly_run_pays_her_for_the_struggle_and_tells_hobb_nothing(self) -> None:
        grant_lever(
            self.sheet,
            TAGGED_DEVELOPMENT_CATEGORY_NAME,
            TAGGED_DEVELOPMENT_STRUGGLE_TARGET_NAME,
            20,
        )
        self.roll("Success", tag_quirk_id=self.struggle.pk)
        record = TaggedCheck.objects.get()
        hobb = self.account_of(self.hobb)
        ysmay = self.account_of(self.ysmay)

        nominated = self.api(hobb).post(
            "/api/progression/nominations/",
            {"target_type": NominationTargetType.INTERACTION, "target_id": record.interaction_id},
            format="json",
        )

        self.assertEqual(nominated.status_code, 201, nominated.content)
        self.assertNotIn(STRUGGLE_NAME, nominated.content.decode())
        # Nothing is paid at the roll or at the nomination.
        self.assertFalse(XPTransaction.objects.filter(account=ysmay).exists())
        self.assertFalse(
            DevelopmentTransaction.objects.filter(
                character_sheet=self.sheet, source=DevelopmentSource.TAGGED_CHECK
            ).exists()
        )

        weekly_rollover_task()

        # The regular award, and the award for a goal or a quirk on its own curve: Hobb is
        # the first person on each, so each pays its first step.
        self.assertEqual(
            list(
                XPTransaction.objects.filter(
                    account=ysmay, reason=ProgressionReason.NOMINATION
                ).values_list("amount", flat=True)
            ),
            [3],
        )
        self.assertEqual(
            list(
                XPTransaction.objects.filter(
                    account=ysmay, reason=ProgressionReason.TAGGED_NOMINATION
                ).values_list("amount", "description")
            ),
            [(3, "Nominated for good RP about a struggle")],
        )
        # Real Winners Quit: 20 times (one nomination plus 1), to the skill the roll checked.
        self.assertEqual(
            list(
                DevelopmentTransaction.objects.filter(
                    character_sheet=self.sheet, source=DevelopmentSource.TAGGED_CHECK
                ).values_list("trait__name", "amount")
            ),
            [(self.skill.name, 40)],
        )
        # Hobb is paid nothing for nominating, and his row of the roll still says nothing.
        self.assertFalse(
            XPTransaction.objects.filter(
                account=hobb,
                reason__in=[
                    ProgressionReason.NOMINATION,
                    ProgressionReason.MOST_NOMINATED_PROSE,
                    ProgressionReason.BEST_IN_SCENE,
                    ProgressionReason.TAGGED_NOMINATION,
                ],
            ).exists()
        )
        hobbs_row = self.feed_row(hobb, record.interaction_id)
        self.assertIsNone(hobbs_row["check_context"])
        self.assertNotIn(STRUGGLE_NAME, str(hobbs_row))

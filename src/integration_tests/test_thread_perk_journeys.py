"""Journeys for buying, refunding and renaming a thread perk (#4458).

Ysmay holds one thread, "Strand", at level 22. The perk points table gives a thread 6 points
at level 10 and 12 points from level 20, so Strand has earned 12. The perks below carry values
with no limits, so each costs its value:

* "<perk one>" costs 4 and "<perk two>" costs 5, both open from level 10.
* "<upgrade>" costs 3, opens at level 20 and requires "<perk one>".
* "<perk high>" opens at level 25, above Strand, so the list never shows it.
* "<perk foreign>" is made for a resonance Strand has no points of, so the list never shows it.
* "<perk resonant>" needs 20 points of Strand's own resonance and Strand has 12, so the list
  shows it with both numbers and no buy.

Strand's 12 points buy "<perk one>", "<perk two>" and "<upgrade>" together (4 + 5 + 3).
These journeys run on the Postgres tier, so CI runs them.
"""

from __future__ import annotations

from evennia.utils.ansi import strip_ansi

from actions.constants import ActionBackend
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from commands import pending_actions
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointConfig, ActionPointPool
from world.checks.constants import ModifierLane
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.modifier_models import ModifierLevelBaseline
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassFactory
from world.classes.services import set_primary_class_level
from world.conditions.factories import ConditionModifierEffectFactory, ConditionTemplateFactory
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ImbuingRitualFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPerkFactory,
)
from world.magic.models import ThreadLevelUnlock
from world.magic.models.perks import ThreadPerkConfig, ThreadPerkHolding
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.factories import ModifierTargetFactory
from world.scenes.factories import SceneFactory
from world.scenes.interaction_services import invalidate_active_scene_cache
from world.scenes.tests.cast_test_helpers import grant_technique
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

LIST_URL = "/api/magic/thread-perks/"
HELD_URL = "/api/magic/thread-perks/held/"
BUY_URL = "/api/magic/thread-perks/buy/"
PREVIEW_URL = "/api/magic/thread-perks/preview/"
IN_A_SCENE_LINE = "A perk cannot be refunded during a scene."
BRACES_LINE = (
    "Braces are reserved for keywords. Valid keywords: {name}, {they}, {them}, {their}, "
    "a verb such as {touches}"
)
NOT_HELD_LINE = "This perk is not held."


class ThreadPerkJourneyCase(JourneyCase):
    """Ysmay, her thread and the perks it is offered."""

    def setUp(self) -> None:
        super().setUp()
        # One row per thread level, as the lane is authored: nothing fills in a level between
        # two rows. 6 points from level 10 and 12 from level 20.
        for level in range(31):
            ModifierLevelBaseline.objects.update_or_create(
                lane=ModifierLane.THREAD_PERK_POINTS,
                level=level,
                defaults={"baseline": 12 if level >= 20 else 6 if level >= 10 else 0},
            )
        ThreadPerkConfig.objects.update_or_create(pk=1, defaults={"refund_ap_cost": 1})
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        self.pool.current = 5
        self.pool.maximum = 5
        self.pool.save()
        self.resonance = ResonanceFactory(name="Warmth")
        self.thread = ThreadFactory(
            owner=self.sheet, resonance=self.resonance, level=22, name="Strand"
        )
        self.perk_one = ThreadPerkFactory(name="<perk one>", value=4, min_thread_level=10)
        self.perk_two = ThreadPerkFactory(name="<perk two>", value=5, min_thread_level=10)
        self.upgrade = ThreadPerkFactory(
            name="<upgrade>", value=3, min_thread_level=20, requires=self.perk_one
        )
        self.perk_high = ThreadPerkFactory(name="<perk high>", value=1, min_thread_level=25)
        self.perk_foreign = ThreadPerkFactory(
            name="<perk foreign>", resonance=ResonanceFactory(name="Chill"), min_thread_level=10
        )
        self.perk_resonant = ThreadPerkFactory(
            name="<perk resonant>",
            resonance=self.resonance,
            required_resonance_points=20,
            min_thread_level=10,
        )

    def read_list(self) -> dict:
        response = self.api(self.account_of(self.ysmay)).get(
            LIST_URL, {"thread": self.thread.pk, "character_sheet": self.ysmay.pk}
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def buy_on_web(self, perk, **text):
        return self.web(
            self.ysmay, "buy_thread_perk", thread_id=self.thread.pk, perk_id=perk.pk, **text
        ).detail

    def holding_of(self, perk) -> ThreadPerkHolding:
        return ThreadPerkHolding.objects.get(thread=self.thread, perk=perk)


class BuyRenameAndRefundOnTheWebTests(ThreadPerkJourneyCase):
    """Ysmay buys a perk with her own words, renames it, then refunds it."""

    def test_buy_rename_and_refund_move_the_points_and_keep_her_words(self) -> None:
        bought = self.buy_on_web(
            self.perk_one, custom_name="<her name>", custom_description="<her words>"
        )

        self.assertTrue(bought.success, bought.message)
        self.assertEqual(bought.message, "Bought <her name>.")
        listed = self.read_list()
        self.assertEqual(listed["points"], {"earned": 12, "spent": 4, "free": 8})
        [owned] = listed["owned"]
        self.assertEqual(owned["staff_name"], "<perk one>")
        self.assertEqual(owned["custom_name"], "<her name>")
        self.assertEqual(owned["custom_description"], "<her words>")
        self.assertEqual(owned["points_spent"], 4)
        self.assertTrue(owned["active"])

        renamed = self.web(
            self.ysmay,
            "rename_thread_perk",
            holding_id=owned["holding_id"],
            custom_name="<her second name>",
            custom_description="<her second words>",
        ).detail
        self.assertTrue(renamed.success, renamed.message)
        self.assertEqual(renamed.message, "Saved <her second name>.")
        self.assertEqual(self.read_list()["points"]["free"], 8)
        self.assertEqual(self.holding_of(self.perk_one).custom_name, "<her second name>")

        # A rename that sends the name alone keeps the description she wrote.
        name_only = self.web(
            self.ysmay,
            "rename_thread_perk",
            holding_id=owned["holding_id"],
            custom_name="<her third name>",
        ).detail
        self.assertTrue(name_only.success, name_only.message)
        self.assertEqual(name_only.message, "Saved <her third name>.")
        kept = self.holding_of(self.perk_one)
        self.assertEqual(kept.custom_name, "<her third name>")
        self.assertEqual(kept.custom_description, "<her second words>")

        refunded = self.web(self.ysmay, "refund_thread_perk", holding_id=owned["holding_id"]).detail
        self.assertTrue(refunded.success, refunded.message)
        self.assertEqual(refunded.message, "You get 4 perk points back.")
        after = self.read_list()
        self.assertEqual(after["points"], {"earned": 12, "spent": 0, "free": 12})
        self.assertEqual(after["owned"], [])
        holding = self.holding_of(self.perk_one)
        self.assertIsNotNone(holding.refunded_at)
        self.assertEqual(holding.custom_name, "<her third name>")

    def test_a_perk_another_character_owns_a_thread_for_is_refused_like_a_hidden_one(self) -> None:
        stranger = self.make_player("Hobb", room=self.room)

        refused = self.web(
            stranger, "buy_thread_perk", thread_id=self.thread.pk, perk_id=self.perk_one.pk
        ).detail

        self.assertFalse(refused.success)
        self.assertEqual(refused.message, f"'{self.thread.pk}' not found.")
        self.assertFalse(ThreadPerkHolding.objects.filter(thread=self.thread).exists())


class BuyRenameAndRefundOnTelnetTests(ThreadPerkJourneyCase):
    """The same three changes typed as telnet lines, and the list the screen prints."""

    def test_the_lines_buy_rename_and_refund_and_the_list_shows_each_step(self) -> None:
        self.watch(self.ysmay)

        before = self.telnet(self.ysmay, "threads perks Strand")
        self.assertIn("12 perk points earned, 0 perk points spent, 12 perk points free", before)
        self.assertIn("Owned", before)
        self.assertIn("Available", before)
        self.assertIn(f"<perk one> [number {self.perk_one.pk}] - 4 perk points", before)
        self.assertIn("This perk needs 20 points of Warmth. This thread has 12 points.", before)
        self.assertNotIn("<perk high>", before)
        self.assertNotIn("<perk foreign>", before)

        bought = self.telnet(self.ysmay, "threads perk buy Strand = <perk one> name=<her name>")
        self.assertIn("Bought <her name>.", bought)
        after_buy = self.telnet(self.ysmay, "threads perks Strand")
        self.assertIn("8 perk points free", after_buy)
        self.assertIn("<her name> (<perk one>)", after_buy)

        renamed = self.telnet(
            self.ysmay, "threads perk rename Strand = <perk one> name=<her second name>"
        )
        self.assertIn("Saved <her second name>.", renamed)
        self.assertEqual(self.holding_of(self.perk_one).custom_name, "<her second name>")

        refunded = self.telnet(self.ysmay, "threads perk refund Strand = <perk one>")
        self.assertIn("You get 4 perk points back", refunded)
        self.assertIn("12 perk points free", self.telnet(self.ysmay, "threads perks Strand"))

    def test_an_unknown_perk_is_refused_in_words(self) -> None:
        self.watch(self.ysmay)

        told = self.telnet(self.ysmay, "threads perk buy Strand = <perk high>")

        self.assertIn("'<perk high>' not found.", told)
        self.assertFalse(ThreadPerkHolding.objects.filter(thread=self.thread).exists())


class RefundCostsActionPointsTests(ThreadPerkJourneyCase):
    """A refund spends the action points the config names (the case sets 1) and is refused
    when she has fewer."""

    def pool_now(self) -> int:
        return ActionPointPool.objects.get(pk=self.pool.pk).current

    def test_a_refund_spends_the_configured_action_points(self) -> None:
        self.assertTrue(self.buy_on_web(self.perk_one).success)
        self.assertEqual(self.pool_now(), 5)

        refunded = self.web(
            self.ysmay, "refund_thread_perk", holding_id=self.holding_of(self.perk_one).pk
        ).detail

        self.assertTrue(refunded.success, refunded.message)
        self.assertEqual(self.pool_now(), 4)

    def test_a_refund_with_too_few_action_points_is_refused_in_the_services_words(self) -> None:
        ThreadPerkConfig.objects.update_or_create(pk=1, defaults={"refund_ap_cost": 2})
        self.assertTrue(self.buy_on_web(self.perk_one).success)
        self.pool.current = 0
        self.pool.save()

        refused = self.web(
            self.ysmay, "refund_thread_perk", holding_id=self.holding_of(self.perk_one).pk
        ).detail

        self.assertFalse(refused.success)
        self.assertEqual(
            refused.message, "Refunding a perk takes 2 action points. 0 are available."
        )
        self.assertIsNone(self.holding_of(self.perk_one).refunded_at)
        self.assertEqual(self.pool_now(), 0)

    def test_a_refund_costs_nothing_when_the_config_says_zero(self) -> None:
        ThreadPerkConfig.objects.update_or_create(pk=1, defaults={"refund_ap_cost": 0})
        self.assertTrue(self.buy_on_web(self.perk_one).success)
        self.pool.current = 3
        self.pool.save()

        refunded = self.web(
            self.ysmay, "refund_thread_perk", holding_id=self.holding_of(self.perk_one).pk
        ).detail

        self.assertTrue(refunded.success, refunded.message)
        self.assertEqual(self.pool_now(), 3)


class RefundIsRefusedInASceneTests(ThreadPerkJourneyCase):
    """A perk is never refunded while a scene runs in the room."""

    def test_refund_is_refused_in_a_scene_on_every_seam_and_allowed_after(self) -> None:
        self.watch(self.ysmay)
        self.assertTrue(self.buy_on_web(self.perk_one).success)
        holding = self.holding_of(self.perk_one)
        scene = SceneFactory(room=self.room)

        web = self.web(self.ysmay, "refund_thread_perk", holding_id=holding.pk).detail
        self.assertFalse(web.success)
        self.assertEqual(web.message, IN_A_SCENE_LINE)
        telnet = self.telnet(self.ysmay, "threads perk refund Strand = <perk one>")
        self.assertIn(IN_A_SCENE_LINE, telnet)
        api = self.api(self.account_of(self.ysmay)).post(
            f"{LIST_URL}{holding.pk}/refund/?character_sheet={self.ysmay.pk}",
            {},
            format="json",
        )
        self.assertEqual(api.status_code, 400)
        self.assertEqual(api.json(), {"detail": IN_A_SCENE_LINE})
        holding.refresh_from_db()
        self.assertIsNone(holding.refunded_at)

        scene.finish_scene()
        invalidate_active_scene_cache(self.room)
        done = self.web(self.ysmay, "refund_thread_perk", holding_id=holding.pk).detail
        self.assertTrue(done.success, done.message)


class UpgradeNeedsItsRequiredPerkTests(ThreadPerkJourneyCase):
    """An upgrade waits for the perk it requires, and that perk waits for the upgrade."""

    def test_upgrade_is_refused_until_its_required_perk_is_held(self) -> None:
        listed = {row["perk_id"]: row for row in self.read_list()["available"]}
        upgrade = listed[self.upgrade.pk]
        self.assertEqual(upgrade["requires_name"], "<perk one>")
        self.assertFalse(upgrade["requires_held"])
        self.assertFalse(upgrade["can_buy"])

        refused = self.buy_on_web(self.upgrade)
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "Requires <perk one>.")

        self.assertTrue(self.buy_on_web(self.perk_one, custom_name="<her name>").success)
        again = {row["perk_id"]: row for row in self.read_list()["available"]}
        # Once she holds the required perk, the row names it as she named it.
        self.assertEqual(again[self.upgrade.pk]["requires_name"], "<her name>")
        self.assertTrue(again[self.upgrade.pk]["requires_held"])
        self.assertTrue(again[self.upgrade.pk]["can_buy"])
        self.assertTrue(self.buy_on_web(self.upgrade).success)

    def test_the_required_perk_cannot_be_refunded_while_the_upgrade_is_held(self) -> None:
        self.assertTrue(self.buy_on_web(self.perk_one).success)
        self.assertTrue(self.buy_on_web(self.upgrade).success)

        refused = self.web(
            self.ysmay, "refund_thread_perk", holding_id=self.holding_of(self.perk_one).pk
        ).detail

        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "<upgrade> requires this perk. Refund <upgrade> first.")
        self.assertIsNone(self.holding_of(self.perk_one).refunded_at)

        self.assertTrue(
            self.web(
                self.ysmay, "refund_thread_perk", holding_id=self.holding_of(self.upgrade).pk
            ).detail.success
        )
        self.assertTrue(
            self.web(
                self.ysmay, "refund_thread_perk", holding_id=self.holding_of(self.perk_one).pk
            ).detail.success
        )


class RefundThenRebuyBringsTheTextBackTests(ThreadPerkJourneyCase):
    """The words she wrote survive a refund, and a rebuy with none sent brings them back."""

    def test_rebuy_shows_the_kept_text_and_restores_it(self) -> None:
        self.assertTrue(
            self.buy_on_web(
                self.perk_one, custom_name="<her name>", custom_description="<her words>"
            ).success
        )
        holding = self.holding_of(self.perk_one)
        self.assertTrue(
            self.web(self.ysmay, "refund_thread_perk", holding_id=holding.pk).detail.success
        )

        offered = {row["perk_id"]: row for row in self.read_list()["available"]}[self.perk_one.pk]
        self.assertEqual(offered["refunded_custom_name"], "<her name>")
        self.assertEqual(offered["refunded_custom_description"], "<her words>")

        self.assertTrue(self.buy_on_web(self.perk_one).success)
        [owned] = self.read_list()["owned"]
        self.assertEqual(owned["holding_id"], holding.pk)
        self.assertEqual(owned["custom_name"], "<her name>")
        self.assertEqual(owned["custom_description"], "<her words>")
        self.assertEqual(self.read_list()["points"]["spent"], 4)

    def test_a_text_she_clears_on_a_rebuy_stays_cleared(self) -> None:
        self.assertTrue(
            self.buy_on_web(
                self.perk_one, custom_name="<her name>", custom_description="<her words>"
            ).success
        )
        holding = self.holding_of(self.perk_one)
        self.assertTrue(
            self.web(self.ysmay, "refund_thread_perk", holding_id=holding.pk).detail.success
        )

        bought = self.api(self.account_of(self.ysmay)).post(
            f"{BUY_URL}?character_sheet={self.ysmay.pk}",
            {"thread": self.thread.pk, "perk": self.perk_one.pk, "custom_description": ""},
            format="json",
        )

        self.assertEqual(bought.status_code, 201, bought.content)
        [owned] = self.read_list()["owned"]
        # The name was not sent and stays; the description was sent blank and is gone.
        self.assertEqual((owned["custom_name"], owned["custom_description"]), ("<her name>", ""))


class TheListForALevelTwentyTwoThreadTests(ThreadPerkJourneyCase):
    """What the thread is offered at level 22, 12 points earned."""

    def test_the_list_hides_what_does_not_apply_and_explains_what_is_short(self) -> None:
        listed = self.read_list()

        offered = {row["staff_name"]: row for row in listed["available"]}
        self.assertEqual(set(offered), {"<perk one>", "<perk two>", "<upgrade>", "<perk resonant>"})
        self.assertEqual(offered["<perk one>"]["cost"], 4)
        self.assertEqual(offered["<perk two>"]["cost"], 5)
        resonant = offered["<perk resonant>"]
        self.assertEqual(resonant["resonance_points_needed"], 20)
        self.assertEqual(resonant["resonance_points_have"], 12)
        self.assertFalse(resonant["can_buy"])
        self.assertEqual(resonant["resonance"]["name"], "Warmth")

    def test_a_perk_line_reads_staffs_words_for_what_it_changes(self) -> None:
        """The line of a perk whose condition changes a modifier target (#5654).

        It names the target as the code spells it until staff write words for it.
        """
        target = ModifierTargetFactory(name="steady_hands")
        steadied = ConditionTemplateFactory(name="Steadied")
        ConditionModifierEffectFactory(condition=steadied, modifier_target=target, value=2)
        self.perk_one.condition_template = steadied
        self.perk_one.save()

        def line() -> list[str]:
            (row,) = [
                row for row in self.read_list()["available"] if row["staff_name"] == "<perk one>"
            ]
            return row["effects"]

        self.assertEqual(line(), ["steady hands +2"])

        target.player_words = "a steady hand"
        target.save()

        self.assertEqual(line(), ["a steady hand +2"])

    def test_the_points_run_out_and_the_shortfall_is_stated(self) -> None:
        self.assertTrue(self.buy_on_web(self.perk_two).success)
        self.assertTrue(self.buy_on_web(self.perk_one).success)

        listed = {row["staff_name"]: row for row in self.read_list()["available"]}
        self.assertEqual(self.read_list()["points"], {"earned": 12, "spent": 9, "free": 3})
        self.assertEqual(listed["<upgrade>"]["points_short"], 0)
        refused = self.buy_on_web(self.perk_resonant)
        self.assertFalse(refused.success)
        self.assertEqual(
            refused.message, "This perk needs 20 points of Warmth. This thread has 12 points."
        )

    def test_a_name_over_the_limit_is_a_field_error_and_a_hidden_perk_is_refused(self) -> None:
        client = self.api(self.account_of(self.ysmay))
        buy = f"{BUY_URL}?character_sheet={self.ysmay.pk}"

        long_name = client.post(
            buy,
            {"thread": self.thread.pk, "perk": self.perk_one.pk, "custom_name": "x" * 81},
            format="json",
        )
        hidden = client.post(
            buy, {"thread": self.thread.pk, "perk": self.perk_high.pk}, format="json"
        )

        self.assertEqual(long_name.status_code, 400)
        self.assertEqual(set(long_name.json()), {"custom_name"})
        self.assertEqual(hidden.status_code, 400)
        self.assertEqual(hidden.json(), {"detail": f"'{self.perk_high.pk}' not found."})
        self.assertFalse(ThreadPerkHolding.objects.filter(thread=self.thread).exists())

    def test_the_list_of_a_thread_that_is_not_hers_is_not_found(self) -> None:
        stranger = self.make_player("Hobb", room=self.room)

        response = self.api(self.account_of(stranger)).get(
            LIST_URL, {"thread": self.thread.pk, "character_sheet": stranger.pk}
        )

        self.assertEqual(response.status_code, 404)

    def test_a_list_that_names_no_thread_is_refused(self) -> None:
        response = self.api(self.account_of(self.ysmay)).get(
            LIST_URL, {"character_sheet": self.ysmay.pk}
        )

        self.assertEqual(response.status_code, 400)


class TheSheetReadsEveryHeldPerkInOneGoTests(ThreadPerkJourneyCase):
    """The held read lists the perks across Ysmay's threads, for her and no one else."""

    def test_held_read_groups_perks_by_thread_for_the_owner_only(self) -> None:
        self.assertTrue(self.buy_on_web(self.perk_one, custom_name="<her name>").success)
        other = ThreadFactory(owner=self.sheet, level=22, name="Ribbon")
        self.assertTrue(
            self.web(
                self.ysmay, "buy_thread_perk", thread_id=other.pk, perk_id=self.perk_two.pk
            ).detail.success
        )

        owner = self.api(self.account_of(self.ysmay)).get(
            HELD_URL, {"character_sheet": self.sheet.pk}
        )
        stranger = self.make_player("Hobb", room=self.room)
        denied = self.api(self.account_of(stranger)).get(
            HELD_URL, {"character_sheet": self.sheet.pk}
        )
        malformed = self.api(self.account_of(self.ysmay)).get(HELD_URL, {"character_sheet": "x"})

        self.assertEqual(owner.status_code, 200, owner.content)
        groups = {group["thread_name"]: group for group in owner.json()}
        self.assertEqual(set(groups), {"Strand", "Ribbon"})
        self.assertEqual(groups["Strand"]["owned"][0]["custom_name"], "<her name>")
        self.assertEqual(groups["Ribbon"]["owned"][0]["staff_name"], "<perk two>")
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(malformed.status_code, 400)


class APerkShowsOnAFaceTests(ThreadPerkJourneyCase):
    """Ysmay writes how a perk looks, then switches it on for her face (#5403).

    "<perk one>" has staff look and sight text and "<upgrade>" staff text of its own. Wren
    reads what shows: ``look Ysmay``, then a cast of a sight that reads perks and a second
    look.
    """

    def setUp(self) -> None:
        super().setUp()
        self.perk_one.look_text = "<staff look> follows {their} hands."
        self.perk_one.sight_text = "{name} {carries} <staff sight>."
        self.perk_one.save(update_fields=["look_text", "sight_text"])
        self.upgrade.look_text = "<staff upgrade look> follows {them}."
        self.upgrade.save(update_fields=["look_text"])
        self.face = self.sheet.primary_persona
        self.wren = self.make_player("Wren", room=self.room)
        self.sight = self.give_wren_a_perk_sight()

    def give_wren_a_perk_sight(self):
        """A technique that puts a sight reading perks on Wren, who stands in a scene."""
        CheckSystemSetupFactory.create()
        # A look reads its sights on the scene's one Perception roll (#5423).
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        SceneFactory(room=self.room)
        sheet = self.wren.sheet_data
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        technique = TechniqueFactory(
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueAppliedConditionFactory(
            technique=technique,
            condition=ConditionTemplateFactory(name="<perk sight>", sight_reads_perks=True),
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=0,
        )
        grant_technique(sheet.primary_persona, technique)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        # The scene's anti-spam memory is process-wide and keyed by sheet pk.
        self.addCleanup(pending_actions._LAST_ACTED.clear)
        return technique

    def wren_reads(self) -> tuple[list[str], list[dict]]:
        """The lines ``look Ysmay`` tells Wren, then the perks a look with the sight sends.

        The sight stays up once cast (#5423), so the look rolls succeed: a look reads the
        scene's one roll against her face, and a failed one would read no perk.
        """
        success = CheckOutcome.objects.get(name="Success")
        with force_every_check_outcome(success):
            looked = strip_ansi(self.telnet(self.wren, "look Ysmay")).splitlines()
            pending_actions._LAST_ACTED.clear()
            cast = dispatch_player_action(
                self.wren,
                ActionRef(backend=ActionBackend.SCENE_ADAPTIVE, registry_key="cast_technique"),
                {"technique_id": self.sight.pk},
            ).detail
            self.assertTrue(cast.success, cast.message)
            result = self.web(self.wren, "look", target_persona_id=self.face.pk).detail
        self.assertTrue(result.success, result.message)
        return looked, result.data["character_look"]["perks"]

    def switch(self, holding, shown: bool, *, actor=None):
        return self.web(
            actor or self.ysmay,
            "show_thread_perk",
            holding_id=holding.pk,
            persona_id=self.face.pk,
            shown=shown,
        ).detail

    def test_her_words_show_only_while_switched_on_and_sight_reads_the_staff_name(self) -> None:
        bought = self.buy_on_web(
            self.perk_one,
            custom_name="<her name>",
            custom_look_text="<her look> covers whatever {they} {touches}.",
        )
        self.assertTrue(bought.success, bought.message)
        holding = self.holding_of(self.perk_one)
        look_line = "<her look> covers whatever they touch."
        looked, perks = self.wren_reads()
        self.assertNotIn(look_line, looked)
        self.assertEqual(perks, [])

        self.assertTrue(self.switch(holding, True).success)

        looked, perks = self.wren_reads()
        self.assertIn("Oddities", looked)
        self.assertIn(look_line, looked)
        self.assertEqual(
            perks, [{"name": "<perk one>", "line": f"{self.face.name} carries <staff sight>."}]
        )
        # The sight reads the staff name, never the name she gave the perk.
        self.assertNotIn("<her name>", str(perks))
        [owned] = self.read_list()["owned"]
        self.assertEqual(owned["shown_persona_ids"], [self.face.pk])

        self.assertTrue(self.switch(holding, False).success)
        looked, perks = self.wren_reads()
        self.assertNotIn(look_line, looked)
        self.assertEqual(perks, [])

    def test_a_shown_upgrade_replaces_the_lines_and_keeps_the_words_she_wrote(self) -> None:
        self.buy_on_web(self.perk_one, custom_look_text="<her look>")
        self.buy_on_web(self.upgrade)
        self.switch(self.holding_of(self.perk_one), True)
        self.switch(self.holding_of(self.upgrade), True)

        looked, perks = self.wren_reads()

        # Her text for the perk under the upgrade stands in before staff's upgrade text, once.
        self.assertEqual(looked.count("<her look>"), 1)
        self.assertNotIn("<staff upgrade look>", "\n".join(looked))
        self.assertEqual(perks, [{"name": "<upgrade>", "line": ""}])

    def test_bad_braces_and_another_characters_face_are_refused(self) -> None:
        refused = self.buy_on_web(self.perk_one, custom_look_text="{name.__class__}")
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, BRACES_LINE)
        self.assertFalse(ThreadPerkHolding.objects.filter(thread=self.thread).exists())

        self.buy_on_web(self.perk_one)
        holding = self.holding_of(self.perk_one)
        stranger = self.make_player("Hobb", room=self.room)
        other_face = self.web(
            self.ysmay,
            "show_thread_perk",
            holding_id=holding.pk,
            persona_id=stranger.sheet_data.primary_persona.pk,
            shown=True,
        ).detail
        self.assertFalse(other_face.success)
        self.assertEqual(other_face.message, "That isn't one of this character's identities.")
        theirs = self.switch(holding, True, actor=stranger)
        self.assertFalse(theirs.success)
        self.assertEqual(theirs.message, NOT_HELD_LINE)
        looked, perks = self.wren_reads()
        self.assertNotIn("<staff look>", "\n".join(looked))
        self.assertEqual(perks, [])

    def test_the_preview_fills_her_typed_text_and_hides_a_hidden_perk(self) -> None:
        client = self.api(self.account_of(self.ysmay))
        body = {
            "thread": self.thread.pk,
            "perk": self.perk_one.pk,
            "custom_look_text": "{name} {finds} <typed>.",
        }

        preview_url = f"{PREVIEW_URL}?character_sheet={self.ysmay.pk}"

        preview = client.post(preview_url, body, format="json")

        self.assertEqual(preview.status_code, 200, preview.content)
        name = self.face.name
        self.assertEqual(
            preview.json(),
            {
                "persona_name": name,
                "look_line": f"{name} finds <typed>.",
                "sight_line": f"{name} carries <staff sight>.",
            },
        )
        hidden = client.post(
            preview_url,
            {"thread": self.thread.pk, "perk": self.perk_high.pk},
            format="json",
        )
        self.assertEqual(hidden.status_code, 400)
        self.assertEqual(hidden.json(), {"detail": "This perk does not fit this thread."})


class NewPerksOpenAfterAnImbueTests(JourneyCase):
    """Imbuing a thread from 29 with 2000 points says so when a perk opens at 30.

    Ysmay types ``ritual Rite of Imbuing`` and then ``thread imbue thread=<id> amount=2000``. The
    points table gives 40 at level 29 and 50 from level 30 up, so the climb earns 10. The
    next level from 29 costs (29 - 9) x 100 = 2000 development points.
    """

    def imbue(self, perk_level: int) -> str:
        for level, baseline in ((29, 40), (30, 50)):
            ModifierLevelBaseline.objects.update_or_create(
                lane=ModifierLane.THREAD_PERK_POINTS, level=level, defaults={"baseline": baseline}
            )
        ActionPointConfig.objects.update_or_create(
            name="Default", defaults={"is_active": True, "weekly_regen": 80}
        )
        ImbuingRitualFactory()
        room = self.make_room("The Loom Room")
        ysmay = self.make_player("Ysmay", room=room)
        sheet = ysmay.sheet_data
        CharacterAuraFactory(character=sheet)
        resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=sheet, resonance=resonance, balance=2000)
        pool = ActionPointPool.get_or_create_for_character(ysmay)
        pool.current = 500
        pool.maximum = 500
        pool.save()
        set_primary_class_level(ysmay, CharacterClassFactory(), 3)
        thread = ThreadFactory(
            owner=sheet, resonance=resonance, level=29, developed_points=0, _trait_value=200
        )
        ThreadLevelUnlock.objects.create(thread=thread, unlocked_level=30, xp_spent=0)
        ThreadPerkFactory(value=2, min_thread_level=perk_level)
        self.telnet(ysmay, "ritual Rite of Imbuing")
        told = self.telnet(ysmay, f"thread imbue thread={thread.pk} amount=2000")
        thread.refresh_from_db()
        self.assertEqual(thread.level, 30)
        return told

    def test_she_is_told_new_perks_are_open_when_the_climb_crosses_a_perk_level(self) -> None:
        told = self.imbue(perk_level=30)

        self.assertIn("10 perk points earned. New perks are open on this thread.", told)

    def test_she_is_told_only_the_points_when_the_perk_opens_further_up(self) -> None:
        told = self.imbue(perk_level=45)

        self.assertIn("10 perk points earned.", told)
        self.assertNotIn("New perks are open", told)

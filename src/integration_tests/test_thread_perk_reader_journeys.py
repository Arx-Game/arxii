"""Journeys for what reads the perks a thread holds (#4458).

Two readers move from the older picks and signatures to the perks a thread holds:

* The cast. Ysmay's technique thread holds two perks and Hobb's holds none. Each casts the
  same technique on themself through the web cast endpoint. Ysmay's cast adds up both perks'
  intensity (3 and 4, so her cast opens 7 above Hobb's), lands both perks' conditions on
  her, and ends its pose with the staff snippet of the costlier perk (the one that cost 5
  points), never the other perk's snippet and never the words she wrote for her own perk.
  Hobb's cast is the technique's own intensity and carries no snippet.
* A vow's added effect. Ysmay and Hobb hold one Durance vow with a base row that dazes a held
  enemy and a row on the perk "Binding Grip" that also slows it. The row on the perk applies
  only while Ysmay's thread holds Binding Grip and it is active: the row is off while the
  perk it requires is not held, on once that perk is held, and off again once Binding Grip
  is refunded. The base row always applies.

Every expected number is worked by hand from the perks below. These journeys run on the
Postgres tier, so CI runs them.
"""

from __future__ import annotations

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_vow_added_effects_in_combat_journeys import every_check_succeeds
from integration_tests.test_vow_focus_picks_in_combat_journeys import VowHoldFixture
from world.checks.test_helpers import force_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.models import CombatParticipant
from world.combat.services import resolve_round
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.services import get_active_conditions
from world.magic.constants import TargetKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPerkAppliedConditionFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
    ensure_canonical_affinities,
)
from world.magic.models import Affinity
from world.magic.models.perks import ThreadPerkConfig
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.scenes.tests.cast_test_helpers import grant_technique
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

CAST_URL = "/api/action-requests/cast/"
BASE_LEDGER_LINE = "channeled intensity"


class TwoPerksOnOneTechniqueThreadEachReachACast(JourneyCase):
    """Ysmay's technique thread holds two perks; Hobb's holds none."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        Affinity.objects.clear_cache()
        _celestial, primal, _abyssal = ensure_canonical_affinities()
        self.warmth = ResonanceFactory(name="Warmth", affinity=primal)
        self.room = self.make_room("The Lantern")
        self.scene = SceneFactory(room=self.room)
        self.technique = TechniqueFactory(
            gift=GiftFactory(),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(),
        )
        self.ysmay = self.caster("Ysmay")
        self.hobb = self.caster("Hobb")

        self.mark_a = ConditionTemplateFactory(name="<mark a>", can_be_dispelled=True)
        self.mark_b = ConditionTemplateFactory(name="<mark b>", can_be_dispelled=True)
        thread = ThreadFactory(
            owner=self.ysmay.sheet_data,
            resonance=self.warmth,
            target_kind=TargetKind.TECHNIQUE,
            target_trait=None,
            target_technique=self.technique,
            level=10,
            name="Strand",
        )
        costly = self.perk("<costly perk>", delta=3, snippet="<costly snippet>", mark=self.mark_a)
        cheap = self.perk("<cheap perk>", delta=4, snippet="<cheap snippet>", mark=self.mark_b)
        ThreadPerkHoldingFactory(
            thread=thread,
            perk=costly,
            points_spent=5,
            custom_name="<her own name>",
            custom_description="<her own words>",
        )
        ThreadPerkHoldingFactory(thread=thread, perk=cheap, points_spent=2)
        self.ysmay.threads.invalidate()

    def caster(self, name: str):
        """A player who knows the technique, with anima and a true Primal aura."""
        character = self.make_player(name, room=self.room)
        sheet = character.sheet_data
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterAuraFactory(character=sheet, celestial="0", primal="100", abyssal="0")
        CharacterResonanceFactory(character_sheet=sheet, resonance=self.warmth, balance=10)
        grant_technique(sheet.primary_persona, self.technique)
        return character

    @staticmethod
    def perk(name: str, *, delta: int, snippet: str, mark):
        perk = ThreadPerkFactory(name=name, flat_intensity_delta=delta, narrative_snippet=snippet)
        ThreadPerkAppliedConditionFactory(
            perk=perk,
            condition=mark,
            target_kind=ConditionTargetKind.SELF,
            minimum_success_level=0,
            base_severity=1,
            stack_count=1,
        )
        return perk

    def cast(self, character) -> dict:
        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.api(self.account_of(character)).post(
                CAST_URL,
                {
                    "scene": self.scene.pk,
                    "initiator_persona": character.sheet_data.primary_persona.pk,
                    "technique_id": self.technique.pk,
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.data)
        return response.json()

    def test_both_perks_add_their_intensity_to_her_cast(self) -> None:
        shown = self.cast(self.ysmay)["result"]["power_ledger"]["entries"][0]
        unperked = self.cast(self.hobb)["result"]["power_ledger"]["entries"][0]

        self.assertEqual(shown["source_label"], BASE_LEDGER_LINE)
        self.assertEqual(unperked["source_label"], BASE_LEDGER_LINE)
        # The same technique worked by two casters: the perks' 3 and 4 are the whole gap.
        self.assertEqual(shown["amount"] - unperked["amount"], 3 + 4)

    def test_both_perks_land_their_condition_on_her(self) -> None:
        self.cast(self.ysmay)

        for mark in (self.mark_a, self.mark_b):
            self.assertTrue(
                get_active_conditions(self.ysmay, condition=mark).exists(),
                f"{mark.name} did not land on Ysmay",
            )
        self.cast(self.hobb)
        for mark in (self.mark_a, self.mark_b):
            self.assertFalse(get_active_conditions(self.hobb, condition=mark).exists())

    def test_the_pose_carries_the_costlier_perks_snippet_and_none_of_her_own_words(self) -> None:
        cast = self.cast(self.ysmay)
        pose = Interaction.objects.get(pk=cast["outcome_interaction"]).content

        self.assertIn("<costly snippet>", pose)
        self.assertNotIn("<cheap snippet>", pose)
        self.assertNotIn("<her own words>", pose)
        self.assertNotIn("<her own name>", pose)

        hobbs = Interaction.objects.get(pk=self.cast(self.hobb)["outcome_interaction"]).content
        self.assertNotIn("snippet>", hobbs)


class AVowEffectRowAppliesOnlyWhileItsPerkIsActive(VowHoldFixture):
    """Ysmay's Hold slows her bandit only while Binding Grip is held and active."""

    def setUp(self) -> None:
        super().setUp()
        self.bracing = ThreadPerkFactory(name="<bracing>")
        self.grip.requires = self.bracing
        self.grip.save()

    def hold_round(self) -> None:
        self.declare_hold(self.ysmay, self.ysmays_bandit)
        with every_check_succeeds():
            resolve_round(self.encounter)

    def test_the_row_is_off_while_the_perk_it_requires_is_not_held(self) -> None:
        self.hold_round()

        self.assertEqual(self.conditions_on(self.ysmays_bandit), {"Dazed"})

    def test_the_row_is_on_once_the_required_perk_is_held(self) -> None:
        ThreadPerkHoldingFactory(thread=self.ysmays_holding.thread, perk=self.bracing)

        self.hold_round()

        self.assertEqual(self.conditions_on(self.ysmays_bandit), {"Dazed", "Slowed"})

    def test_the_row_is_off_again_once_the_perk_is_refunded(self) -> None:
        ThreadPerkHoldingFactory(thread=self.ysmays_holding.thread, perk=self.bracing)
        ThreadPerkConfig.objects.update_or_create(pk=1, defaults={"refund_ap_cost": 0})
        # A refund is refused while she is in a fight or in a room where a scene runs, so
        # she steps out of the fight and the yard, refunds the way a player does, and comes
        # back for the round.
        fighter = CombatParticipant.objects.get(
            encounter=self.encounter, character_sheet=self.ysmay.sheet_data
        )
        fighter.status = ParticipantStatus.REMOVED
        fighter.save()
        self.ysmay.location = self.make_room("The Lane")
        refunded = self.web(
            self.ysmay, "refund_thread_perk", holding_id=self.ysmays_holding.pk
        ).detail
        self.assertTrue(refunded.success, refunded.message)
        self.ysmay.location = self.yard
        fighter.status = ParticipantStatus.ACTIVE
        fighter.save()

        self.hold_round()

        self.assertEqual(self.conditions_on(self.ysmays_bandit), {"Dazed"})

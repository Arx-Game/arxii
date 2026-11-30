"""Journeys for #5363: the pull picker and the cast answer one question one way.

Ysmay opens her cast panel on a technique. The panel's pull picker lists each thread as
usable or not (``/api/magic/applicable-pulls/``), and the cast then charges the pull. Both
used to decide separately whether a skill or stat thread belongs to the cast's roll.
"""

from __future__ import annotations

from django.test import tag
from django.urls import reverse

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome
from world.magic.constants import TargetKind
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPullCostFactory,
    ThreadPullEffectFactory,
)
from world.magic.models import CharacterResonance, Thread
from world.scenes.factories import SceneFactory
from world.scenes.models import Interaction
from world.scenes.tests.cast_test_helpers import (
    attach_behavior_altering_condition,
    grant_technique,
)
from world.skills.factories import SkillFactory
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

CAST_URL = "/api/action-requests/cast/"
APPLICABLE_URL = "/api/magic/applicable-pulls/"


class ChoosingAPullForACast(JourneyCase):
    """Ysmay's cast rolls one stat; she holds a thread on that stat and one on a skill it
    does not roll."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Lantern")
        self.scene = SceneFactory(room=self.room)
        self.rolled_stat = StatTraitFactory()
        self.unrelated_skill = SkillFactory()
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=self.rolled_stat, weight=1)
        self.technique = TechniqueFactory(
            name="Lantern Rebuke",
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        self.resonance = ResonanceFactory()
        ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=0)
        ThreadPullEffectFactory(
            target_kind=TargetKind.TRAIT, resonance=self.resonance, tier=1, flat_bonus_amount=3
        )
        self.ysmay = self.make_player("Ysmay", room=self.room)
        sheet = self.ysmay.sheet_data
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterResonanceFactory(
            character_sheet=sheet, resonance=self.resonance, balance=10, lifetime_earned=10
        )
        grant_technique(sheet.primary_persona, self.technique)
        self.stat_thread = self.weave_on(self.rolled_stat, "Rolled")
        self.skill_thread = self.weave_on(self.unrelated_skill, "Unrelated")

    def weave_on(self, trait, name: str):
        return ThreadFactory(
            owner=self.ysmay.sheet_data,
            resonance=self.resonance,
            target_kind=TargetKind.TRAIT,
            target_trait=trait,
            level=10,
            name=name,
        )

    def picker_rows(self) -> dict[int, dict]:
        """What the pull picker is told for each thread on this technique."""
        response = self.api(self.account_of(self.ysmay)).post(
            APPLICABLE_URL,
            {
                "character_sheet_id": self.ysmay.sheet_data.pk,
                "technique_id": self.technique.pk,
                "scene_id": self.scene.pk,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return {row["thread_id"]: row for row in response.json()}

    def cast_with_pull_on(self, thread):
        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            return self.api(self.account_of(self.ysmay)).post(
                CAST_URL,
                {
                    "scene": self.scene.pk,
                    "initiator_persona": self.ysmay.sheet_data.primary_persona.pk,
                    "technique_id": self.technique.pk,
                    "pull": {"tier": 1, "thread_ids": [thread.pk]},
                },
                format="json",
            )

    def balance(self) -> int:
        return CharacterResonance.objects.get(
            character_sheet=self.ysmay.sheet_data, resonance=self.resonance
        ).balance

    @tag("regression")
    def test_the_picker_marks_a_thread_the_roll_does_not_use_and_the_cast_refuses_it(
        self,
    ) -> None:
        """Regression for #5363. The picker listed the skill thread as usable and the cast
        refused it with the general "Invalid imbue amount." line."""
        sentence = "This thread is tied to a skill or stat this roll does not use."
        rows = self.picker_rows()
        self.assertTrue(rows[self.stat_thread.pk]["applicable"])
        row = rows[self.skill_thread.pk]
        self.assertFalse(row["applicable"])
        self.assertEqual(row["inapplicable_reason"], "anchored_on_other_trait")
        # The chip reads the same sentence the refusal below does.
        self.assertEqual(row["inapplicable_reason_label"], sentence)

        response = self.cast_with_pull_on(self.skill_thread)

        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["detail"], sentence)
        self.assertEqual(self.balance(), 10)

    @tag("regression")
    def test_a_caster_on_telnet_reads_the_same_refusal(self) -> None:
        """Regression for #5363. What Ysmay reads at the command line when the pull is refused."""
        self.watch(self.ysmay)

        told = self.telnet(self.ysmay, "cast Lantern Rebuke pull=Unrelated")

        self.assertIn("This thread is tied to a skill or stat this roll does not use.", told)
        self.assertEqual(self.balance(), 10)

    @tag("regression")
    def test_a_covenant_thread_she_is_not_fulfilling_is_refused_with_its_own_sentence(
        self,
    ) -> None:
        """Regression for #5363. The picker named no reason for the role thread that the
        charge refuses as an unfulfilled covenant role."""
        thread = ThreadFactory(
            owner=self.ysmay.sheet_data, resonance=self.resonance, as_covenant_role_thread=True
        )
        sentence = "You're not currently fulfilling this covenant role."

        row = self.picker_rows()[thread.pk]
        response = self.cast_with_pull_on(thread)

        self.assertFalse(row["applicable"])
        self.assertEqual(row["inapplicable_reason_label"], sentence)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(response.data["detail"], sentence)

    @tag("regression")
    def test_a_sanctum_thread_in_her_own_sanctum_is_offered_and_charged(self) -> None:
        """Regression for #5363. A sanctum thread in the caster's own room counted toward the
        cast's power, but the picker and the charge both left her room out of the action."""
        thread = self.sanctum_thread_in(self.room)

        row = self.picker_rows()[thread.pk]
        response = self.cast_with_pull_on(thread)

        self.assertTrue(row["applicable"])
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(self.balance(), 9)

    @tag("regression")
    def test_a_pull_refused_when_the_target_accepts_the_cast_says_why(self) -> None:
        """Regression for #5363. Hobb accepts Ysmay's cast, whose declared pull on a skill the
        roll does not use is then refused. The cast went off with a note that the pull's
        resonance was spent, which was false: nothing was charged."""
        self.seed_social_engagement()
        attach_behavior_altering_condition(self.technique)
        hobb = self.make_player("Hobb", room=self.room)
        created = self.api(self.account_of(self.ysmay)).post(
            CAST_URL,
            {
                "scene": self.scene.pk,
                "initiator_persona": self.ysmay.sheet_data.primary_persona.pk,
                "technique_id": self.technique.pk,
                "target_persona": hobb.sheet_data.primary_persona.pk,
                "pull": {"tier": 1, "thread_ids": [self.skill_thread.pk]},
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)

        with (
            force_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            accepted = self.api(self.account_of(hobb)).post(
                reverse("sceneactionrequest-respond", args=[created.data["id"]]),
                {"decision": "accept"},
                format="json",
                headers={"X-Character-ID": str(hobb.pk)},
            )

        self.assertEqual(accepted.status_code, 200, accepted.data)
        poses = " ".join(
            Interaction.objects.filter(scene=self.scene).values_list("content", flat=True)
        )
        self.assertIn("This thread is tied to a skill or stat this roll does not use.", poses)
        self.assertNotIn("committed resonance is spent", poses)
        self.assertEqual(self.balance(), 10)

    def sanctum_thread_in(self, room):
        from evennia_extensions.factories import RoomProfileFactory
        from world.magic.constants import SanctumSlotKind
        from world.magic.models import SanctumDetails, SanctumOwnerMode
        from world.room_features.constants import RoomFeatureServiceStrategy
        from world.room_features.factories import (
            RoomFeatureInstanceFactory,
            RoomFeatureKindFactory,
        )

        ThreadPullEffectFactory(
            target_kind=TargetKind.SANCTUM, resonance=self.resonance, tier=1, flat_bonus_amount=3
        )
        profile = RoomProfileFactory(objectdb=room)
        instance = RoomFeatureInstanceFactory(
            room_profile=profile,
            feature_kind=RoomFeatureKindFactory(
                service_strategy=RoomFeatureServiceStrategy.SANCTUM
            ),
        )
        sanctum = SanctumDetails.objects.create(
            feature_instance=instance,
            resonance_type=self.resonance,
            owner_mode=SanctumOwnerMode.PERSONAL,
        )
        return Thread.objects.create(
            owner=self.ysmay.sheet_data,
            resonance=self.resonance,
            target_kind=TargetKind.SANCTUM,
            target_sanctum_details=sanctum,
            target_trait=None,
            slot_kind=SanctumSlotKind.HELPER,
        )

    def test_a_thread_the_picker_offers_is_charged_by_the_cast(self) -> None:
        self.assertTrue(self.picker_rows()[self.stat_thread.pk]["applicable"])

        response = self.cast_with_pull_on(self.stat_thread)

        self.assertEqual(response.status_code, 201, response.data)
        balance = CharacterResonance.objects.get(
            character_sheet=self.ysmay.sheet_data, resonance=self.resonance
        )
        self.assertEqual(balance.balance, 9)

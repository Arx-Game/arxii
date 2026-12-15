"""Journeys for #5363: a healing cast and the treatment it performs.

Aldo knows a healing technique whose treatment tends Ilse's wound. He casts it in the
scene, on the web seam. These journeys read what Aldo and Ilse were told: the Soulfray
reveal a short-of-anima cast spins, and what a treatment that fails its roll says.
"""

from __future__ import annotations

from django.test import tag
from django.urls import reverse

from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory, ConsequenceFactory
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    SoulfrayTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.services import remove_condition
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    GiftFactory,
    TechniqueFactory,
    ensure_soulfray_config,
)
from world.magic.models import TechniqueTreatment
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneActionRequest
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.modifier_values import seed_level_seam_tables
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory, ensure_level_ladder
from world.traits.models import CheckOutcome
from world.vitals.constants import WoundKind
from world.vitals.models import CharacterVitals, Wound

TREATMENT_ANIMA = 5


class _AldoHealsIlseByCasting(JourneyCase):
    """Aldo casts a healing technique at Ilse, whose wound its treatment tends."""

    aldos_anima = 20

    def setUp(self) -> None:
        super().setUp()
        # A heal reads its amount from the healing range at its level (#5424).
        seed_level_seam_tables()
        ensure_level_ladder()  # and its level is its rating read on the check ladder
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Field Hospital")
        SceneFactory(room=self.room)
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        wound_condition = ConditionTemplateFactory(name="Torn Shoulder")
        self.binding = TreatmentTemplateFactory(
            name="Binding the Wound",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=wound_condition,
            check_type=CheckTypeFactory(),
            target_difficulty_level=0,
            scene_required=False,
            once_per_scene_per_helper=False,
            anima_cost=TREATMENT_ANIMA,
            mend_on_success=5,
        )
        self.technique = TechniqueFactory(
            name="Field Mend",
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueTreatment.objects.create(
            technique=self.technique,
            treatment_template=self.binding,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
        )
        self.ilse = self.player("Ilse", anima=20)
        self.aldo = self.player("Aldo", anima=self.aldos_anima)
        grant_technique(self.aldo.sheet_data.primary_persona, self.technique)
        wound = ConditionInstanceFactory(target=self.ilse, condition=wound_condition, severity=1)
        Wound.objects.create(
            character_sheet=wound.target.sheet_data,
            kind=WoundKind.MAJOR,
            condition_instance=wound,
            damage_taken=20,
        )
        self.watch(self.aldo, self.ilse)

    def player(self, name: str, *, anima: int):
        character = self.make_player(name, room=self.room)
        CharacterAnimaFactory(character=character.sheet_data, current=anima, maximum=40)
        CharacterVitals.objects.create(
            character_sheet=character.sheet_data, health=50, max_health=100, base_max_health=100
        )
        return character

    def aldo_casts_on_ilse(self):
        return self.web(
            self.aldo,
            "cast_technique",
            technique_id=self.technique.pk,
            target_persona_id=self.ilse.sheet_data.primary_persona.pk,
            confirm_soulfray_risk=True,
        )


@tag("regression")
class ACastShortOfAnimaThatTreats(_AldoHealsIlseByCasting):
    """Aldo has 3 anima. The cast costs 1 and the treatment 5, so he ends the cast empty and
    already carries Soulfray, whose stage spins a wheel when it is drawn."""

    aldos_anima = 3

    def setUp(self) -> None:
        super().setUp()
        success = CheckOutcome.objects.get(name="Success")
        template = SoulfrayTemplateFactory(has_progression=True)
        ensure_soulfray_config()
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(
            pool=pool,
            consequence=ConsequenceFactory(outcome_tier=success, label="PLACEHOLDER", theater=True),
        )
        stage = ConditionStageFactory(
            condition=template,
            stage_order=1,
            name="Fraying",
            severity_threshold=1,
            consequence_pool=pool,
        )
        ConditionInstanceFactory(
            target=self.aldo,
            condition=template,
            current_stage=stage,
            severity=1,
            rounds_remaining=None,
        )

    def soulfray_wheels_aldo_saw(self) -> list[str]:
        return [
            kwargs["roulette_result"][1].get("stage_label", "")
            for _args, kwargs in self.mailbox(self.aldo).calls
            if "roulette_result" in kwargs
        ]

    def test_the_cast_and_its_treatment_show_one_soulfray_reveal(self) -> None:
        """Regression for #5363. The cast drew the Soulfray stage once and the treatment drew
        it again, so a healing cast outside a fight spun two wheels. A fight cast spins one."""
        with (
            force_every_check_outcome(CheckOutcome.objects.get(name="Success")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            result = self.aldo_casts_on_ilse()

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(len(self.soulfray_wheels_aldo_saw()), 1, self.soulfray_wheels_aldo_saw())


@tag("regression")
class ATreatmentThatFailsItsRollInACast(_AldoHealsIlseByCasting):
    def setUp(self) -> None:
        super().setUp()
        # A treatment that mends heals on the cast's own roll (#5424), so only one that eases a
        # wound's severity and mends nothing still rolls a check of its own.
        self.binding.mend_on_success = 0
        self.binding.reduction_on_success = 1
        self.binding.save()

    def test_aldo_and_ilse_are_both_told_the_treatment_failed(self) -> None:
        """Regression for #5363. The cast landed and the treatment's roll failed, and neither
        of them read a word about the treatment."""
        success = CheckOutcome.objects.get(name="Success")
        failure = CheckOutcome.objects.get(name="Failure")
        with (
            force_check_outcome(success, failure),
            self.captureOnCommitCallbacks(execute=True),
        ):
            result = self.aldo_casts_on_ilse()

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertTold(self.aldo, "Your treatment fails.")
        self.assertTold(self.ilse, "Aldo treats you with Field Mend. The treatment fails.")


@tag("regression")
class TwoHealersOfferToTreatOneWound(JourneyCase):
    """Hollis and Orrin each offer to treat Sefa's wound by the telnet ``treat`` command.
    Then the wound is gone, so both offers have nothing left to treat."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Field Hospital")
        SceneFactory(room=self.room)
        self.wound_condition = ConditionTemplateFactory(name="Torn Shoulder")
        TreatmentTemplateFactory(
            name="Binding the Wound",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=self.wound_condition,
            check_type=CheckTypeFactory(),
            target_difficulty_level=0,
            scene_required=False,
            once_per_scene_per_helper=False,
        )
        self.hollis = self.make_player("Hollis", room=self.room)
        self.orrin = self.make_player("Orrin", room=self.room)
        self.sefa = self.make_player("Sefa", room=self.room)
        ConditionInstanceFactory(target=self.sefa, condition=self.wound_condition, severity=1)
        self.watch(self.hollis, self.orrin, self.sefa)

    def offer(self, healer) -> int:
        self.telnet(healer, "treat Sefa=1")
        request = SceneActionRequest.objects.get(
            initiator_persona__character_sheet=healer.sheet_data
        )
        return request.pk

    def test_each_healer_is_told_the_offer_lapsed_when_the_wound_goes(self) -> None:
        """Regression for #5363. Sefa's wound went and the healers whose offers were still
        open were never told they had lapsed."""
        hollis_offer = self.offer(self.hollis)
        orrin_offer = self.offer(self.orrin)

        with self.captureOnCommitCallbacks(execute=True):
            remove_condition(self.sefa, self.wound_condition)

        for offer in (hollis_offer, orrin_offer):
            self.assertEqual(
                SceneActionRequest.objects.get(pk=offer).status, ActionRequestStatus.EXPIRED
            )
        line = "Sefa's Torn Shoulder is gone, so your offer to treat it has ended."
        self.assertTold(self.hollis, line)
        self.assertTold(self.orrin, line)
        self.assertNotTold(self.sefa, "lapsed")


@tag("regression")
class OfferingToTreatACharacterWithATwoWordName(JourneyCase):
    """Hollis types ``treat`` for Sefa Marrow, whose name is two words."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Field Hospital")
        SceneFactory(room=self.room)
        wound_condition = ConditionTemplateFactory(name="Torn Shoulder")
        TreatmentTemplateFactory(
            name="Binding the Wound",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=wound_condition,
            check_type=CheckTypeFactory(),
            scene_required=False,
        )
        self.hollis = self.make_player("Hollis", room=self.room)
        self.sefa = self.make_player("Sefa Marrow", room=self.room)
        ConditionInstanceFactory(target=self.sefa, condition=wound_condition, severity=1)

    def test_the_full_name_lists_and_then_offers(self) -> None:
        """Regression for #5363. ``treat`` took the first word as the name, so a character
        with a two-word name could not be named."""
        listed = self.telnet(self.hollis, "treat Sefa Marrow")
        self.assertIn("Treatable conditions on Sefa Marrow:", listed)

        offered = self.telnet(self.hollis, "treat Sefa Marrow=1")

        self.assertIn("You offer to treat Sefa Marrow for Torn Shoulder", offered)
        self.assertEqual(SceneActionRequest.objects.count(), 1)


@tag("regression")
class AnAcceptedOfferTheTreatmentRefuses(JourneyCase):
    """Hollis offers twice to bind Sefa's wound, the same treatment, limited to once a scene.
    Sefa accepts the first, and then the second."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.room = self.make_room("The Field Hospital")
        SceneFactory(room=self.room)
        wound_condition = ConditionTemplateFactory(name="Torn Shoulder")
        TreatmentTemplateFactory(
            name="Binding the Wound",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=wound_condition,
            check_type=CheckTypeFactory(),
            scene_required=False,
            once_per_scene_per_helper=True,
        )
        self.hollis = self.make_player("Hollis", room=self.room)
        self.sefa = self.make_player("Sefa", room=self.room)
        ConditionInstanceFactory(target=self.sefa, condition=wound_condition, severity=5)
        self.seed_social_engagement()

    def accept(self, offer: SceneActionRequest):
        return self.api(self.account_of(self.sefa)).post(
            reverse("sceneactionrequest-respond", args=[offer.pk]),
            {"decision": "accept"},
            format="json",
            headers={"X-Character-ID": str(self.sefa.pk)},
        )

    def test_the_refusal_reaches_her_and_the_offer_stays_open(self) -> None:
        """Regression for #5363. The refused acceptance answered 500, and the offer was left
        marked accepted in memory, so a retry did nothing."""
        self.telnet(self.hollis, "treat Sefa=1")
        first = SceneActionRequest.objects.get()
        self.telnet(self.hollis, "treat Sefa=1")
        second = SceneActionRequest.objects.exclude(pk=first.pk).get()
        with force_every_check_outcome(CheckOutcome.objects.get(name="Failure")):
            self.assertEqual(self.accept(first).status_code, 200)

        refused = self.accept(second)

        self.assertEqual(refused.status_code, 400, refused.content)
        self.assertEqual(
            refused.json()["detail"],
            "You've already attempted this treatment on the target this scene.",
        )
        self.assertEqual(
            SceneActionRequest.objects.get(pk=second.pk).status, ActionRequestStatus.PENDING
        )
        self.assertEqual(self.accept(second).status_code, 400)

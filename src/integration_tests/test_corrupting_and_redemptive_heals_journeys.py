"""Corrupting and redemptive heals: the wound sets the edge, the patient answers the nudge (#5347).

Serafine is a Celestial healer. Her technique, Mending Light, is a Mend: it tends a wound up to 0.40
of its damage (the figure the mending journeys use), worked in her Gift's Mercy, a Celestial
resonance, at an intensity of 20. Her vow perk, Hands That Lift, rides her heal with a nudge,
Reaching for the Light: a condition that changes how its bearer behaves, and that pushes 2 Mercy
into the bearer's aura once, after it has held for 2 rounds, unless she shakes it off first.

The maintainer's rules this pins:

* Rule 30: "What I tend to think for healers is that their bonus comes from the affinity of the
  -wound-. Someone was damaged by primal magic, abyssals can corrupt/heal it easier. Someone was
  damaged by Abyssal magic/critters, celestials can heal it easier." A wound from steel carries no
  source and so no edge, and a beneficial cast never loses power to an edge (demo Screen 4, note A).
* Rule 43: asked whether a redemptive or corrupting heal's nudge needs the patient's agreement, he
  answered "Consent needed". Rule 48 makes it one rule for a vow perk, a technique and a signature,
  and the demo's note B reads: the heal lands at once, only a behaviour-changing nudge waits, and a
  declined nudge leaves the plain heal. An ally's vow perk riding her cast asks the same way. An
  NPC is a target, not a chooser, and a caster who picked her own vow perk has already agreed, so
  neither is held (Review Focus 4).
* Rules 18 and 57: a condition's push goes through the normal gain, so the affinity's earn rate
  applies, and Break Free (or a decline) ends it before it pays. The maintainer's rule: a condition
  pays once, so a bearer who stays in it gains nothing more ("Someone just AFKs and goes with it
  and gets infinite resonance").

Hand-worked numbers:

* The edge is a part's power times the edge percent times the worth roll: 20 x 25 percent x 100
  percent worth (no bonus check is configured, so the worth is 100) is 5. Celestial beats Abyssal
  and the demo's line reads "Edge against an Abyssal wound". A Primal wound is one Celestial does
  not beat, so it reads no line at all.
* The heal is Mending Light's share of the wound's damage: 0.40 x 5 = 2, so Ilse's health goes from
  10 to 12 whether or not a nudge rides it. The wound is small so the share is the limit: a level 1
  caster's own heal on the healing range is several points, more than the share allows.
* A push of 2 into a Celestial resonance at the default earn rate of 100 percent pays 2; at 150
  percent it pays 2 x 150 // 100 = 3.

What each journey asserts the player was told or saw: the healer's power ledger from the cast
endpoint, the patient's prompt line (what the heal did and which perk offers what), the dispatch
reply to an accept or decline, the typed ``nudge`` replies, the patient's condition list and her
``resonance`` listing and history.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from unittest.mock import patch

from django.test import tag
from evennia.objects.models import ObjectDB

from actions.factories import ActionTemplateFactory
from commands import pending_actions
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.services import resolve_round
from world.conditions.constants import DurationType, ResonanceEffectAction, TreatmentTargetKind
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import (
    ConditionInstance,
    ConditionResonanceEffect,
    ConditionTemplate,
    TreatmentAttempt,
)
from world.covenants.constants import CovenantType, VowEffectContext
from world.covenants.factories import (
    CovenantFactory,
    CovenantRoleFactory,
    VowAddedEffectAppliedConditionFactory,
    VowAddedEffectFactory,
    engage_vow_with_thread,
)
from world.covenants.perks.constants import PerkBeneficiary
from world.magic.constants import TechniqueFunction
from world.magic.factories import (
    AuraPowerConfigFactory,
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterResonanceFactory,
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    TechniqueFunctionTagFactory,
    ensure_conversion_pairs,
)
from world.magic.models import Affinity, Technique, TechniqueTreatment
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.factories import CharacterEngagementFactory
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.modifier_values import seed_level_seam_tables
from world.traits.factories import (
    CheckSystemSetupFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CheckOutcome
from world.vitals.constants import WoundKind
from world.vitals.models import CharacterVitals, Wound

CAST_URL = "/api/action-requests/cast/"
CONDITIONS_URL = "/api/conditions/character/"
DISPATCH_URL = "/api/actions/characters/{}/dispatch/"

EDGE_PERCENT = 25
TECHNIQUE_INTENSITY = 20
EDGE_AMOUNT = 5
EDGE_LINE = "Edge against an Abyssal wound"
WOUND_DAMAGE = 5
PATIENT_HEALTH = 10
HEALED = 2
DEEP_WOUND = 10_000
EXTRA_INTENSITY = 16
MERCY_BEFORE = 5


class _FixedTreatmentCheck:
    """Minimal stand-in for a ``CheckResult``: just what ``perform_treatment`` reads."""

    def __init__(self, outcome: CheckOutcome) -> None:
        self.outcome = outcome
        self.success_level = outcome.success_level


@contextmanager
def casting_well() -> Iterator[None]:
    """The cast's own check, and the treatment's check inside it, land at Success."""
    success = CheckOutcome.objects.get(name="Success")
    with (
        patch(
            "world.conditions.services.perform_check_with_modifiers",
            return_value=_FixedTreatmentCheck(success),
        ),
        force_check_outcome(success),
    ):
        yield


class _AHealerAndHerPatients(JourneyCase):
    """Serafine, a Celestial healer with Mending Light, in a field hospital with her patients."""

    def setUp(self) -> None:
        super().setUp()
        # A heal reads its amount from the healing range at its level (#5424).
        seed_level_seam_tables()
        # A heal's level reads the CHECK ladder, which a test database lacks.
        ensure_level_ladder()
        CheckSystemSetupFactory.create()
        self.celestial, self.primal, self.abyssal = ensure_conversion_pairs()
        AuraPowerConfigFactory(affinity_edge_percent=EDGE_PERCENT)
        self.mercy = ResonanceFactory(name="Mercy", affinity=self.celestial)
        self.room = self.make_room("The Field Hospital")
        self.scene = SceneFactory(room=self.room)

        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        self.action_template = ActionTemplateFactory(check_type=check_type)
        self.wound_condition = ConditionTemplateFactory(name="Torn Shoulder")
        # Offers far more than any share allows, so the technique's fraction decides.
        self.binding = TreatmentTemplateFactory(
            name="Binding the Wound",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=self.wound_condition,
            check_type=CheckTypeFactory(),
            target_difficulty_level=0,
            scene_required=False,
            once_per_scene_per_helper=False,
            reduction_on_crit=0,
            reduction_on_success=0,
            reduction_on_partial=0,
            mend_on_crit=50,
            mend_on_success=50,
            mend_on_partial=50,
        )
        self.mending_light = self.mend_technique("Mending Light")
        self.serafine = self.player("Serafine", knows=self.mending_light)

    # -- setup helpers ----------------------------------------------------------

    def mend_technique(self, name: str) -> Technique:
        """A castable Mend worked in Mercy: one ALLY treatment that tends up to 0.40."""
        gift = GiftFactory()
        gift.resonances.add(self.mercy)
        technique = TechniqueFactory(
            name=name,
            gift=gift,
            intensity=TECHNIQUE_INTENSITY,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=self.action_template,
        )
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.MEND)
        TechniqueTreatment.objects.create(
            technique=technique,
            treatment_template=self.binding,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
            mend_cap_fraction=Decimal("0.40"),
        )
        return technique

    def player(self, name: str, *, knows: Technique | None = None) -> ObjectDB:
        character = self.make_player(name, room=self.room)
        sheet = character.sheet_data
        if knows is not None:
            grant_technique(sheet.primary_persona, knows)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=PATIENT_HEALTH, max_health=100, base_max_health=100
        )
        return character

    def wounded(self, name: str, *, source: Affinity | None) -> ObjectDB:
        """A patient carrying a wound of WOUND_DAMAGE points whose source affinity is ``source``."""
        patient = self.player(name)
        wound = ConditionInstanceFactory(target=patient, condition=self.wound_condition, severity=1)
        Wound.objects.create(
            character_sheet=wound.target.sheet_data,
            kind=WoundKind.MAJOR,
            condition_instance=wound,
            damage_taken=WOUND_DAMAGE,
            source_affinity=source,
        )
        return patient

    # -- the cast and what it left ----------------------------------------------

    def cast_by_api(self, patient: ObjectDB) -> dict:
        """Serafine casts Mending Light at ``patient`` through the cast endpoint; the result."""
        pending_actions._LAST_ACTED.clear()
        with casting_well(), self.captureOnCommitCallbacks(execute=True):
            response = self.api(self.account_of(self.serafine)).post(
                CAST_URL,
                {
                    "scene": self.scene.pk,
                    "initiator_persona": self.serafine.sheet_data.primary_persona.pk,
                    "technique_id": self.mending_light.pk,
                    "target_persona": patient.sheet_data.primary_persona.pk,
                },
                format="json",
            )
        self.assertEqual(response.status_code, 201, response.data)
        return response.json()["result"]

    def cast(self, healer: ObjectDB, patient: ObjectDB, technique: Technique | None = None) -> None:
        """A healer casts at ``patient`` the way the web client does, with commit callbacks run."""
        pending_actions._LAST_ACTED.clear()
        with casting_well(), self.captureOnCommitCallbacks(execute=True):
            result = self.web(
                healer,
                "cast_technique",
                technique_id=(technique or self.mending_light).pk,
                target_persona_id=patient.sheet_data.primary_persona.pk,
            )
        self.assertTrue(result.detail.success, result.detail.message)

    @staticmethod
    def edge_lines(ledger: dict) -> list[tuple[str, int]]:
        """Every line of the ledger the cast was shown that names an edge."""
        return [
            (entry["source_label"], entry["amount"])
            for entry in ledger["entries"]
            if entry["source_label"].startswith("Edge against")
        ]

    def health_of(self, character: ObjectDB) -> int:
        vitals = CharacterVitals.objects.filter(character_sheet=character.sheet_data)
        return vitals.values_list("health", flat=True).get()

    def mended_by_serafine(self, patient: ObjectDB) -> int:
        return TreatmentAttempt.objects.get(
            helper=self.serafine.sheet_data, target=patient.sheet_data, treatment=self.binding
        ).health_mended


class ACelestialHealersEdgeFollowsTheWound(_AHealerAndHerPatients):
    """Serafine tends three patients: an Abyssal-sourced wound, a Primal one and one from steel."""

    def test_a_heal_of_an_abyssal_wound_carries_her_edge(self) -> None:
        ilse = self.wounded("Ilse", source=self.abyssal)

        result = self.cast_by_api(ilse)

        ledger = result["power_ledger"]
        # The ledger opens on the intensity she authored, and the edge is a quarter of it.
        self.assertEqual(ledger["entries"][0]["amount"], TECHNIQUE_INTENSITY)
        self.assertEqual(self.edge_lines(ledger), [(EDGE_LINE, EDGE_AMOUNT)])
        self.assertEqual(self.mended_by_serafine(ilse), HEALED)
        self.assertEqual(self.health_of(ilse), PATIENT_HEALTH + HEALED)

    def test_a_wound_from_steel_or_a_primal_one_gives_no_edge_and_loses_nothing(self) -> None:
        abyssal = self.cast_by_api(self.wounded("Ilse", source=self.abyssal))
        primal = self.cast_by_api(self.wounded("Wren", source=self.primal))
        steel = self.cast_by_api(self.wounded("Hobb", source=None))

        # Steel carries no source, so it reads no line. A Primal wound is one Celestial does not
        # beat, and a beneficial cast takes no penalty: it reads no line either.
        self.assertEqual(self.edge_lines(steel["power_ledger"]), [])
        self.assertEqual(self.edge_lines(primal["power_ledger"]), [])
        self.assertEqual(
            primal["power_ledger"]["total"],
            abyssal["power_ledger"]["total"] - EDGE_AMOUNT,
        )
        self.assertEqual(steel["power_ledger"]["total"], primal["power_ledger"]["total"])


class AHealersIntensityReachesHerHeal(_AHealerAndHerPatients):
    """Serafine tends a deep wound with nobody fighting, first calm and then wound up."""

    def deep_wound(self, name: str) -> ObjectDB:
        """A patient whose wound is deeper than any heal here, so the heal's level decides."""
        patient = self.wounded(name, source=None)
        vitals = CharacterVitals.objects.get(character_sheet=patient.sheet_data)
        vitals.max_health = vitals.base_max_health = DEEP_WOUND
        vitals.save()
        wound = Wound.objects.get(character_sheet=patient.sheet_data)
        wound.damage_taken = DEEP_WOUND
        wound.save()
        return patient

    @tag("regression")
    def test_intensity_held_outside_a_fight_mends_more(self) -> None:
        """Regression for #5671. Intensity she holds outside a fight, as Fury gives, strengthens
        her cast, so the heal mends more. Before, it mended the same."""
        calm, wound_up = self.deep_wound("Ilse"), self.deep_wound("Wren")
        engagement = CharacterEngagementFactory(character=self.serafine.sheet_data)

        self.cast(self.serafine, calm)
        engagement.intensity_modifier = EXTRA_INTENSITY
        engagement.save()
        self.cast(self.serafine, wound_up)

        self.assertGreater(self.mended_by_serafine(wound_up), self.mended_by_serafine(calm))


class _ANudgeRidesTheHeal(_AHealerAndHerPatients):
    """Serafine holds Hands That Lift: her vow rides her heal with the nudge Reaching for the Light.

    The nudge is in a behaviour-altering category (it changes how its bearer acts). It pushes 2
    Mercy into the bearer's aura once, after it has held for 2 rounds, and then it ends.
    """

    def setUp(self) -> None:
        super().setUp()
        self.covenant = CovenantFactory(covenant_type=CovenantType.DURANCE)
        self.hands_that_lift = self.role("Hands That Lift")
        engage_vow_with_thread(
            self.serafine.sheet_data, self.hands_that_lift, covenant=self.covenant, thread_level=20
        )
        self.nudge = self.behaviour_changing("Reaching for the Light")
        self.nudge_row = ConditionResonanceEffect.objects.create(
            condition=self.nudge,
            resonance=self.mercy,
            action=ResonanceEffectAction.PUSH_AURA,
            amount=2,
            rounds_to_take_hold=2,
        )
        self.ilse = self.wounded("Ilse", source=self.abyssal)
        self.watch(self.ilse)

    # -- setup helpers ----------------------------------------------------------

    @staticmethod
    def role(name: str):
        return CovenantRoleFactory(
            name=name, slug=name.lower().replace(" ", "-"), covenant_type=CovenantType.DURANCE
        )

    @staticmethod
    def behaviour_changing(name: str) -> ConditionTemplate:
        category = ConditionCategoryFactory(name="Pulls on her", alters_behavior=True)
        return ConditionTemplateFactory(
            name=name, category=category, default_duration_type=DurationType.UNTIL_CURED
        )

    def vow_row(self, role, nudge: ConditionTemplate, kind: ConditionTargetKind, **row: object):
        """A vow row on Mend that lands ``nudge`` on ``kind``: the holder's own, or the group's."""
        effect = VowAddedEffectFactory(
            covenant_role=role,
            function=TechniqueFunction.MEND,
            beneficiary=row.pop("beneficiary", PerkBeneficiary.SELF),
            cast_context=VowEffectContext.ANY,
            **row,
        )
        VowAddedEffectAppliedConditionFactory(
            effect=effect, condition=nudge, target_kind=kind, minimum_success_level=0
        )
        return effect

    # -- what is held and what the patient sees ---------------------------------

    def row_of(self, character: ObjectDB, condition: ConditionTemplate) -> tuple[bool, bool] | None:
        """``(is_suppressed, awaiting_consent)`` as the database holds it, None when absent."""
        rows = ConditionInstance.objects.filter(target=character, condition=condition)
        return rows.values_list("is_suppressed", "awaiting_consent").first()

    def conditions_listed(self, character: ObjectDB, **query: str) -> list[str]:
        """The names the web client's condition list shows ``character``."""
        response = self.api(self.account_of(character)).get(
            CONDITIONS_URL, query, HTTP_X_CHARACTER_ID=str(character.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        return sorted(row["name"] for row in response.json())

    def answer_by_api(self, character: ObjectDB, instance_pk: int, *, accept: bool) -> dict:
        """The patient answers through the dispatch endpoint, as the web client does."""
        response = self.api(self.account_of(character)).post(
            DISPATCH_URL.format(character.pk),
            {
                "ref": {"backend": "registry", "registry_key": "answer_condition_consent"},
                "kwargs": {"condition_instance_id": instance_pk, "accept": accept},
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def held_nudge_pk(self) -> int:
        return (
            ConditionInstance.objects.filter(target=self.ilse, condition=self.nudge)
            .values_list("pk", flat=True)
            .get()
        )


class AVowNudgeRidingAHealWaitsForThePatient(_ANudgeRidesTheHeal):
    """Serafine heals Ilse and her vow offers Reaching for the Light; Ilse answers."""

    def setUp(self) -> None:
        super().setUp()
        self.vow_row(self.hands_that_lift, self.nudge, ConditionTargetKind.ALLY)

    def test_the_heal_mends_at_once_and_only_the_nudge_waits(self) -> None:
        self.cast(self.serafine, self.ilse)

        # The heal landed: the technique's share of the wound, with no answer needed.
        self.assertEqual(self.mended_by_serafine(self.ilse), HEALED)
        self.assertEqual(self.health_of(self.ilse), PATIENT_HEALTH + HEALED)
        # The nudge is held, off her until she answers, and she is told what it is.
        self.assertEqual(self.row_of(self.ilse, self.nudge), (True, True))
        self.assertTold(self.ilse, "Serafine's Mending Light mended you.")
        self.assertTold(
            self.ilse, "Their vow perk Hands That Lift also offers Reaching for the Light."
        )
        self.assertTold(self.ilse, "nudge accept Reaching for the Light")
        self.assertTold(self.ilse, "Decline, and you keep the heal.")
        # What she is shown: the plain list hides the held nudge; the answer list shows it.
        self.assertEqual(self.conditions_listed(self.ilse), ["Torn Shoulder"])
        self.assertEqual(
            self.conditions_listed(self.ilse, awaiting_consent="true"), ["Reaching for the Light"]
        )

    def test_accepting_over_the_api_lets_the_nudge_take_hold(self) -> None:
        self.cast(self.serafine, self.ilse)

        answer = self.answer_by_api(self.ilse, self.held_nudge_pk(), accept=True)

        self.assertTrue(answer["success"], answer)
        self.assertEqual(
            answer["message"], "You accept Reaching for the Light. It takes hold of you."
        )
        self.assertEqual(self.row_of(self.ilse, self.nudge), (False, False))
        self.assertEqual(
            self.conditions_listed(self.ilse), ["Reaching for the Light", "Torn Shoulder"]
        )
        self.assertEqual(self.conditions_listed(self.ilse, awaiting_consent="true"), [])

    def test_declining_over_the_api_leaves_the_plain_heal(self) -> None:
        self.cast(self.serafine, self.ilse)

        answer = self.answer_by_api(self.ilse, self.held_nudge_pk(), accept=False)

        self.assertTrue(answer["success"], answer)
        self.assertEqual(
            answer["message"], "You decline Reaching for the Light, and keep the heal."
        )
        self.assertIsNone(self.row_of(self.ilse, self.nudge))
        self.assertEqual(self.conditions_listed(self.ilse), ["Torn Shoulder"])
        # She keeps the heal exactly as it landed.
        self.assertEqual(self.mended_by_serafine(self.ilse), HEALED)
        self.assertEqual(self.health_of(self.ilse), PATIENT_HEALTH + HEALED)

    def test_typing_nudge_lists_and_accepts_the_held_nudge(self) -> None:
        self.cast(self.serafine, self.ilse)

        listed = self.telnet(self.ilse, "nudge")
        self.assertIn("Nudges waiting for your answer:", listed)
        self.assertIn("- Reaching for the Light", listed)
        accepted = self.telnet(self.ilse, "nudge accept Reaching for the Light")

        self.assertIn("You accept Reaching for the Light. It takes hold of you.", accepted)
        self.assertEqual(self.row_of(self.ilse, self.nudge), (False, False))
        self.assertIn(
            "That cannot be done now. Nothing is waiting for your answer.",
            self.telnet(self.ilse, "nudge"),
        )

    def test_typing_nudge_decline_leaves_the_plain_heal(self) -> None:
        self.cast(self.serafine, self.ilse)

        declined = self.telnet(self.ilse, "nudge decline Reaching for the Light")

        self.assertIn("You decline Reaching for the Light, and keep the heal.", declined)
        self.assertIsNone(self.row_of(self.ilse, self.nudge))
        self.assertEqual(self.health_of(self.ilse), PATIENT_HEALTH + HEALED)

    def test_only_the_patient_can_answer_her_nudge(self) -> None:
        wren = self.player("Wren")
        self.cast(self.serafine, self.ilse)

        held = self.held_nudge_pk()
        answer = self.answer_by_api(wren, held, accept=True)

        # A nudge held for someone else reads like a number nobody has.
        self.assertFalse(answer["success"], answer)
        self.assertEqual(answer["message"], f"'{held}' not found.")
        self.assertEqual(self.row_of(self.ilse, self.nudge), (True, True))
        self.assertIn(
            "That cannot be done now. Nothing is waiting for your answer.",
            self.telnet(wren, "nudge"),
        )


class AnAllysVowNudgeRidingTheCastIsHeldTheSameWay(_ANudgeRidesTheHeal):
    """Wren holds Hands That Take, a covenant ally's vow; it rides Serafine's heal of Ilse."""

    def setUp(self) -> None:
        super().setUp()
        self.wren = self.player("Wren")
        self.hands_that_take = self.role("Hands That Take")
        engage_vow_with_thread(
            self.wren.sheet_data, self.hands_that_take, covenant=self.covenant, thread_level=20
        )
        self.hungry = self.behaviour_changing("Hungry for More")
        self.vow_row(
            self.hands_that_take,
            self.hungry,
            ConditionTargetKind.ALLY,
            beneficiary=PerkBeneficiary.WHOLE_GROUP,
        )

    def test_the_allys_nudge_waits_for_the_patient_and_the_heal_lands(self) -> None:
        self.cast(self.serafine, self.ilse)

        self.assertEqual(self.mended_by_serafine(self.ilse), HEALED)
        self.assertEqual(self.row_of(self.ilse, self.hungry), (True, True))
        self.assertTold(self.ilse, "Serafine's Mending Light mended you.")
        self.assertTold(self.ilse, "Their vow perk Hands That Take also offers Hungry for More.")
        self.assertEqual(self.conditions_listed(self.ilse), ["Torn Shoulder"])

        declined = self.telnet(self.ilse, "nudge decline Hungry for More")

        self.assertIn("You decline Hungry for More, and keep the heal.", declined)
        self.assertIsNone(self.row_of(self.ilse, self.hungry))
        self.assertEqual(self.health_of(self.ilse), PATIENT_HEALTH + HEALED)


class ANudgeOnAnNpcOrOnTheCasterLandsAtOnce(_ANudgeRidesTheHeal):
    """An NPC is a target, not a chooser, and Serafine already chose her own vow perk."""

    def test_a_nudge_on_an_npc_lands_at_once(self) -> None:
        self.vow_row(self.hands_that_lift, self.nudge, ConditionTargetKind.ALLY)
        vael = self.wounded("Captain Vael", source=self.abyssal)
        vael.sheet_data.roster_entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))
        self.watch(vael)

        self.cast(self.serafine, vael)

        self.assertEqual(self.row_of(vael, self.nudge), (False, False))
        self.assertNotTold(vael, "also offers")
        self.assertNotTold(self.serafine, "also offers")
        self.assertEqual(self.mended_by_serafine(vael), HEALED)

    def test_a_nudge_on_the_caster_herself_lands_at_once(self) -> None:
        self.vow_row(self.hands_that_lift, self.nudge, ConditionTargetKind.SELF)
        self.watch(self.serafine)

        self.cast(self.serafine, self.ilse)

        self.assertEqual(self.row_of(self.serafine, self.nudge), (False, False))
        self.assertNotTold(self.serafine, "also offers")
        # The heal is Ilse's, and nothing was offered her.
        self.assertIsNone(self.row_of(self.ilse, self.nudge))
        self.assertNotTold(self.ilse, "also offers")
        self.assertEqual(self.mended_by_serafine(self.ilse), HEALED)


class AnAcceptedNudgePaysItsMercyOnce(_ANudgeRidesTheHeal):
    """Reaching for the Light pays 2 Mercy into Ilse's aura once, at the end of its second round.

    It holds for 2 rounds, pays, and ends. A bearer who sits through further rounds earns no more,
    and one who declines or breaks free first earns nothing.
    """

    def setUp(self) -> None:
        super().setUp()
        self.vow_row(self.hands_that_lift, self.nudge, ConditionTargetKind.ALLY)
        CharacterResonanceFactory(
            character_sheet=self.ilse.sheet_data,
            resonance=self.mercy,
            balance=MERCY_BEFORE,
            lifetime_earned=MERCY_BEFORE,
        )
        self.cast(self.serafine, self.ilse)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.room, scene=self.scene
        )
        CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=self.ilse.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )
        CombatOpponentFactory(encounter=self.encounter, name="Bandit")

    def a_round_passes(self) -> None:
        """Ilse's fight resolves a round, which ends the round for her."""
        self.encounter.refresh_from_db()
        self.encounter.status = RoundStatus.DECLARING
        self.encounter.save(update_fields=["status"])
        with self.captureOnCommitCallbacks(execute=True):
            resolve_round(self.encounter)

    def mercy_listing(self) -> str:
        return self.telnet(self.ilse, "resonance")

    def test_it_pays_two_mercy_after_two_rounds_and_ends(self) -> None:
        self.telnet(self.ilse, "nudge accept Reaching for the Light")

        self.a_round_passes()
        self.assertIn(f"Mercy: {MERCY_BEFORE} (lifetime {MERCY_BEFORE})", self.mercy_listing())
        self.assertIsNotNone(self.row_of(self.ilse, self.nudge))

        self.a_round_passes()
        self.assertIn(
            f"Mercy: {MERCY_BEFORE + 2} (lifetime {MERCY_BEFORE + 2})", self.mercy_listing()
        )
        self.assertIn("Mercy +2 (Condition effect)", self.telnet(self.ilse, "resonance history"))
        self.assertTold(self.ilse, "Reaching for the Light takes hold. 2 Mercy enters your aura.")
        self.assertIsNone(self.row_of(self.ilse, self.nudge))

    def test_a_third_round_pays_nothing_more(self) -> None:
        self.telnet(self.ilse, "nudge accept Reaching for the Light")

        for _ in range(3):
            self.a_round_passes()

        self.assertIn(
            f"Mercy: {MERCY_BEFORE + 2} (lifetime {MERCY_BEFORE + 2})", self.mercy_listing()
        )

    def test_the_affinitys_earn_rate_scales_the_payout(self) -> None:
        self.celestial.earn_rate_percent = 150
        self.celestial.save(update_fields=["earn_rate_percent"])
        Affinity.objects.clear_cache()
        self.telnet(self.ilse, "nudge accept Reaching for the Light")

        self.a_round_passes()
        self.a_round_passes()

        # 2 x 150 // 100 = 3, so the payout goes through the earn rate like any other gain.
        self.assertIn(
            f"Mercy: {MERCY_BEFORE + 3} (lifetime {MERCY_BEFORE + 3})", self.mercy_listing()
        )

    def test_a_nudge_still_held_pays_nothing(self) -> None:
        self.a_round_passes()
        self.a_round_passes()

        self.assertIn(f"Mercy: {MERCY_BEFORE} (lifetime {MERCY_BEFORE})", self.mercy_listing())

    def test_a_declined_nudge_pays_nothing(self) -> None:
        self.telnet(self.ilse, "nudge decline Reaching for the Light")

        self.a_round_passes()
        self.a_round_passes()

        self.assertIn(f"Mercy: {MERCY_BEFORE} (lifetime {MERCY_BEFORE})", self.mercy_listing())

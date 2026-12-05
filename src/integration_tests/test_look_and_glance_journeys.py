"""Journeys for glance and look (#5403).

Wren looks at Rook, who wears a mask called the Stag that claims another species. The
expected readings are the spec's: glance shows the details box and health and never rolls;
one look rolls once and what it found stays; clothing hides a placed Mage Scar; a cast
sight answers the next chosen look and is then used up, while a glance and the room look
leave it.
"""

from __future__ import annotations

from decimal import Decimal

from evennia.utils.ansi import strip_ansi

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.forms.constants import MarkingKind
from world.forms.models import DetailsBox, HiddenFeature, LookOutcomeAward, LookResult
from world.forms.services.markings import grant_marking
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterAuraFactory,
    GiftFactory,
    MagicalAlterationTemplateFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.player_submissions.models import PlayerReport
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask
from world.scenes.tests.cast_test_helpers import grant_technique
from world.species.factories import SpeciesFactory
from world.traits.factories import (
    CheckSystemSetupFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

DESCRIPTION = "<the mask's description>"
REAL = "<real species>"
CLAIMED = "<claimed species>"
SCAR_EYE = "<scar eye line>"
SCAR_SIGHT = "<scar sight line>"
MARKING = "<hidden marking>"
SIGHT_TECHNIQUE = "<placeholder sight>"
AURA = "Primal (most), Abyssal (a fifth)."


class _LookCase(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        self.success = CheckOutcome.objects.get(name="Success")
        self.failure = CheckOutcome.objects.get(name="Failure")
        LookOutcomeAward.objects.create(outcome_tier=self.success, detail_chance_percent=100)

        self.room = self.make_room("The Lantern")
        self.wren = self.make_player("Wren", room=self.room)
        self.rook = self.make_player("Rook", room=self.room)
        self.rook_sheet = self.rook.sheet_data
        self.rook_sheet.species = SpeciesFactory(name=REAL)
        self.rook_sheet.save(update_fields=["species"])
        self.mask = create_mask(self.rook_sheet, name="Stag Mask")
        self.mask.description = DESCRIPTION
        self.mask.save(update_fields=["description"])
        DetailsBox.objects.create(persona=self.mask, shown_species=SpeciesFactory(name=CLAIMED))

    def told(self, line: str) -> str:
        return strip_ansi(self.telnet(self.wren, line))


class GlanceAndLookJourneyTests(_LookCase):
    def test_glance_shows_the_box_and_health_and_look_adds_the_description(self) -> None:
        glanced = self.told("glance Rook")
        self.assertIn("Physical characteristics", glanced)
        self.assertIn(f"Species: {CLAIMED}", glanced)
        self.assertIn("Health: unhurt", glanced)
        self.assertNotIn(DESCRIPTION, glanced)
        self.assertNotIn(REAL, glanced)
        self.assertFalse(LookResult.objects.exists())

        with force_every_check_outcome(self.failure):
            looked = self.told("look Rook")
        self.assertIn(f"Species: {CLAIMED}", looked)
        self.assertIn("Description, written by the player", looked)
        self.assertIn(DESCRIPTION, looked)
        self.assertNotIn(REAL, looked)

    def test_seeing_through_is_rolled_once_and_stays_for_the_scene(self) -> None:
        SceneFactory(room=self.room)
        seen = f"Species: {CLAIMED} ({REAL})"
        with force_every_check_outcome(self.success):
            self.assertIn(seen, self.told("look Rook"))
        with force_every_check_outcome(self.failure):
            self.assertIn(seen, self.told("look Rook"))
        self.assertIn(seen, self.told("glance Rook"))
        self.assertEqual(LookResult.objects.count(), 1)

        data = self.web(self.wren, "glance", target_persona_id=self.mask.pk).detail.data
        [species] = [line for line in data["character_look"]["box"] if line["label"] == "Species"]
        self.assertEqual((species["value"], species["real"]), (CLAIMED, REAL))

    def test_a_marking_the_mask_hides_is_found_by_a_good_look(self) -> None:
        SceneFactory(room=self.room)
        marking = grant_marking(
            self.rook_sheet, body_region=BodyRegion.NECK, kind=MarkingKind.TATTOO, name=MARKING
        )
        box = DetailsBox.objects.get(persona=self.mask)
        HiddenFeature.objects.create(box=box, marking=marking, how="<how>")
        self.assertNotIn(MARKING, self.told("glance Rook"))

        with force_every_check_outcome(self.success):
            self.assertIn(f"Markings: ({MARKING} (neck)).", self.told("look Rook"))
        self.assertEqual(LookResult.objects.count(), 1)

        # The web is told which marking was seen through, not left to read the brackets.
        data = self.web(self.wren, "look", target_persona_id=self.mask.pk).detail.data
        self.assertEqual(
            data["character_look"]["markings"],
            [{"text": f"{MARKING} (neck)", "revealed": True}],
        )

    def test_the_report_link_reports_the_face_looked_at(self) -> None:
        """The look window sends the face's id, since its name may be a description."""
        reporter = self.wren.sheet_data.primary_persona
        response = self.api(self.account_of(self.wren)).post(
            "/api/player-submissions/player-reports/",
            {
                "reporter_persona": reporter.pk,
                "reported_persona": self.mask.pk,
                "category": "harassment",
                "behavior_description": "<what happened>",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        report = PlayerReport.objects.get()
        self.assertEqual(report.reported_persona, self.mask)
        self.assertEqual(report.reported_account, self.account_of(self.rook))

    def test_a_collar_covers_a_scar_in_look_glance_and_status(self) -> None:
        scar = ConditionTemplateFactory(
            name="<covered scar>", is_visible_to_others=True, observer_description=SCAR_EYE
        )
        MagicalAlterationTemplateFactory(condition_template=scar, body_region=BodyRegion.NECK)
        ConditionInstanceFactory(target=self.rook, condition=scar)
        collar = ItemTemplateFactory(is_revealing=False)
        TemplateSlotFactory(
            template=collar, body_region=BodyRegion.NECK, equipment_layer=EquipmentLayer.BASE
        )
        worn = EquippedItemFactory(
            character=self.rook_sheet,
            item_instance=ItemInstanceFactory(
                template=collar, holder_character_sheet=self.rook_sheet
            ),
            body_region=BodyRegion.NECK,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.rook.equipped_items.invalidate()

        with force_every_check_outcome(self.success):
            self.assertNotIn(SCAR_EYE, self.told("look Rook"))
        self.assertNotIn(SCAR_EYE, self.told("glance Rook"))
        self.assertIn(SCAR_EYE, strip_ansi(self.telnet(self.rook, "look me")))

        worn.delete()
        self.rook.equipped_items.invalidate()
        self.assertIn(f"Oddities\n{SCAR_EYE}", self.told("glance Rook"))
        # Under Oddities only: the status line does not print it again.
        self.assertEqual(self.told("look Rook").count(SCAR_EYE), 1)


class CastSightJourneyTests(_LookCase):
    def setUp(self) -> None:
        super().setUp()
        SceneFactory(room=self.room)
        sheet = self.wren.sheet_data
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        sight = ConditionTemplateFactory(
            name="<sight condition>",
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=2,
            sight_reads_aura=True,
            sight_reads_scars=True,
        )
        self.technique = TechniqueFactory(
            name=SIGHT_TECHNIQUE,
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueAppliedConditionFactory(
            technique=self.technique, condition=sight, target_kind=ConditionTargetKind.SELF
        )
        grant_technique(sheet.primary_persona, self.technique)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )

        # A scar that marks no body: only a sight reads it.
        scar = ConditionTemplateFactory(
            name="<unmarked scar>",
            observer_description=SCAR_EYE,
            sight_text=f"{{name}} {SCAR_SIGHT}",
        )
        MagicalAlterationTemplateFactory(condition_template=scar, marks_body=False)
        ConditionInstanceFactory(target=self.rook, condition=scar)
        CharacterAuraFactory(
            character=self.rook_sheet,
            celestial=Decimal(0),
            primal=Decimal("75.00"),
            abyssal=Decimal("25.00"),
        )

    def look_on_the_web(self) -> dict:
        result = self.web(self.wren, "look", target_persona_id=self.mask.pk)
        self.assertTrue(result.detail.success, result.detail.message)
        return result.detail.data

    def test_a_cast_sight_answers_one_chosen_look_and_is_used_up(self) -> None:
        with force_every_check_outcome(self.failure):
            before = self.look_on_the_web()
        self.assertEqual(before["character_look"]["aura"], "")
        [choice] = before["sights"]
        self.assertEqual(choice["name"], SIGHT_TECHNIQUE)
        self.assertEqual(choice["chips"], [SIGHT_TECHNIQUE])
        self.assertNotIn(SCAR_SIGHT, self.told("look Rook"))
        rolls = LookResult.objects.count()

        with force_check_outcome(self.success):
            cast = self.web(self.wren, "cast_technique", technique_id=choice["technique_id"])
        self.assertTrue(cast.detail.success, cast.detail.message)

        # A glance and the look at the room leave the sight up.
        self.assertNotIn(SCAR_SIGHT, self.told("glance Rook"))
        self.told("look")

        seen = self.look_on_the_web()["character_look"]
        self.assertEqual(seen["aura"], AURA)
        self.assertEqual(
            seen["scars"], [{"eye_line": SCAR_EYE, "sight_line": f"Stag Mask {SCAR_SIGHT}"}]
        )
        self.assertEqual(LookResult.objects.count(), rolls)

        again = self.look_on_the_web()["character_look"]
        self.assertEqual((again["aura"], again["scars"]), ("", []))

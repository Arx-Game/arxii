"""Journeys for glance and look (#5403).

Wren looks at Rook, who wears a mask called the Stag that claims another species. The
expected readings are the spec's: glance shows the details box and health and never rolls;
one look rolls once and what it found stays; clothing hides a placed Mage Scar; a sight cast
through "Study with" stays up for every look while its condition lasts (#5423), and the cast
asks for consent when it would add to Soulfray. A face no
longer worn is refused, the room list follows a change of face or a kit, and the web sheet
of a masked character reads what the mask presents.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, PropertyMock, patch

from django.test import tag
from evennia.utils.ansi import strip_ansi

from actions.constants import ActionBackend
from actions.definitions.perception import LookAction
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.round_context import get_active_round_context
from actions.types import ActionRef
from commands import pending_actions
from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_cast_resonance_journeys import SOULFRAY_WARNING, _soulfray_warning_up
from world.character_sheets.factories import GenderFactory
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.fatigue.models import FatiguePool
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
from world.magic.models import CharacterAnima
from world.magic.models.techniques import ConditionTargetKind
from world.player_submissions.models import PlayerReport
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneActionDeclaration
from world.scenes.services import create_mask, record_persona_discovery
from world.scenes.tests.cast_test_helpers import grant_technique
from world.species.appetites import RAVENOUS_NAME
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
RESOLVES_LINE = "Your technique resolves."
#: #5563: what others see of a staged condition, and of its second stage.
DRINK_SEEN = "<is the worse for drink>"
DRUNK_SEEN = "<cannot stand straight>"
HUNGRY_SEEN = "<looks hungry>"
STARVING_SEEN = "<looks half starved>"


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
        glanced = self.told("glance Stag Mask")
        self.assertIn("Physical characteristics", glanced)
        self.assertIn(f"Species: {CLAIMED}", glanced)
        self.assertIn("Health: unhurt", glanced)
        self.assertNotIn(DESCRIPTION, glanced)
        self.assertNotIn(REAL, glanced)
        self.assertFalse(LookResult.objects.exists())

        with force_every_check_outcome(self.failure):
            looked = self.told("look Stag Mask")
        self.assertIn(f"Species: {CLAIMED}", looked)
        self.assertIn("Description, written by the player", looked)
        self.assertIn(DESCRIPTION, looked)
        self.assertNotIn(REAL, looked)

    def test_seeing_through_is_rolled_once_and_stays_for_the_scene(self) -> None:
        SceneFactory(room=self.room)
        seen = f"Species: {CLAIMED} ({REAL})"
        with force_every_check_outcome(self.success):
            self.assertIn(seen, self.told("look Stag Mask"))
        with force_every_check_outcome(self.failure):
            self.assertIn(seen, self.told("look Stag Mask"))
        self.assertIn(seen, self.told("glance Stag Mask"))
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
        self.assertNotIn(MARKING, self.told("glance Stag Mask"))

        with force_every_check_outcome(self.success):
            self.assertIn(f"Markings: ({MARKING} (neck)).", self.told("look Stag Mask"))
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
            self.assertNotIn(SCAR_EYE, self.told("look Stag Mask"))
        self.assertNotIn(SCAR_EYE, self.told("glance Stag Mask"))
        self.assertIn(SCAR_EYE, strip_ansi(self.telnet(self.rook, "look me")))

        worn.delete()
        self.rook.equipped_items.invalidate()
        self.assertIn(f"Oddities\n{SCAR_EYE}", self.told("glance Stag Mask"))
        # Under Oddities only: the status line does not print it again.
        self.assertEqual(self.told("look Stag Mask").count(SCAR_EYE), 1)


class AStageShowsItsOwnLineJourneyTests(_LookCase):
    """#5563: a look shows the line of the stage the bearer is in, when staff wrote one.

    Rook carries a condition of two stages. The condition has a line for onlookers. Its
    first stage has none of its own and its second stage has one.
    """

    def setUp(self) -> None:
        super().setUp()
        drink = ConditionTemplateFactory(
            name="<drink>", is_visible_to_others=True, observer_description=DRINK_SEEN
        )
        self.tipsy = ConditionStageFactory(condition=drink, stage_order=1, severity_threshold=1)
        self.drunk = ConditionStageFactory(
            condition=drink, stage_order=2, severity_threshold=5, observer_description=DRUNK_SEEN
        )
        self.carried = ConditionInstanceFactory(
            target=self.rook, condition=drink, current_stage=self.tipsy, severity=1
        )

    def reach(self, stage) -> None:
        self.carried.current_stage = stage
        self.carried.save(update_fields=["current_stage"])

    def looked(self) -> str:
        with force_every_check_outcome(self.success):
            return self.told("look Stag Mask")

    def seen_on_the_web(self) -> list[str]:
        """What the web shows Wren of the conditions on the face she looks at."""
        response = self.api(self.account_of(self.wren)).get(
            "/api/conditions/character/observed/",
            {"target_persona_id": self.mask.pk},
            HTTP_X_CHARACTER_ID=str(self.wren.pk),
        )
        self.assertEqual(response.status_code, 200, response.content)
        return [row["description"] for row in response.json()]

    def test_a_stage_with_no_line_of_its_own_shows_the_conditions_line(self) -> None:
        looked = self.looked()

        self.assertIn(DRINK_SEEN, looked)
        self.assertNotIn(DRUNK_SEEN, looked)
        self.assertEqual(self.seen_on_the_web(), [DRINK_SEEN])

    def test_a_stage_with_its_own_line_shows_that_line_in_place_of_the_conditions(self) -> None:
        self.reach(self.drunk)

        looked = self.looked()

        self.assertIn(DRUNK_SEEN, looked)
        self.assertNotIn(DRINK_SEEN, looked)
        self.assertIn(DRUNK_SEEN, strip_ansi(self.telnet(self.rook, "look me")))
        self.assertEqual(self.seen_on_the_web(), [DRUNK_SEEN])

    def test_falling_back_a_stage_shows_the_conditions_line_again(self) -> None:
        self.reach(self.drunk)
        self.reach(self.tipsy)

        looked = self.looked()

        self.assertIn(DRINK_SEEN, looked)
        self.assertNotIn(DRUNK_SEEN, looked)


class HungerShowsItsStagesLineJourneyTests(_LookCase):
    """#5563: the one clause for hunger and tiredness reads a stage's own line too.

    A look gives one clause for the tired and hungry family, and the worst wins (#2853):
    hunger at severity 3 or more outranks tiredness, and below that tiredness stays. Rook
    is Ravenous in a stage with its own line, and worn out.
    """

    def setUp(self) -> None:
        super().setUp()
        hunger = ConditionTemplateFactory(
            name=RAVENOUS_NAME, is_visible_to_others=True, observer_description=HUNGRY_SEEN
        )
        starving = ConditionStageFactory(
            condition=hunger,
            stage_order=1,
            severity_threshold=1,
            observer_description=STARVING_SEEN,
        )
        self.hunger = ConditionInstanceFactory(
            target=self.rook, condition=hunger, current_stage=starving, severity=4
        )

    def wear_rook_out(self) -> None:
        FatiguePool.objects.create(
            character_sheet=self.rook_sheet,
            physical_current=10_000,
            social_current=10_000,
            mental_current=10_000,
        )

    def looked(self) -> str:
        with force_every_check_outcome(self.success):
            return self.told("look Stag Mask")

    def test_deep_hunger_shows_its_stages_line_once_and_not_the_conditions(self) -> None:
        looked = self.looked()

        self.assertEqual(looked.count(STARVING_SEEN), 1)
        self.assertNotIn(HUNGRY_SEEN, looked)

    def test_deep_hunger_outranks_tiredness_with_its_stages_line(self) -> None:
        self.wear_rook_out()

        looked = self.looked()

        self.assertIn(STARVING_SEEN, looked)
        self.assertNotIn("exhausted", looked)

    def test_shallow_hunger_leaves_tiredness_in_the_clause(self) -> None:
        self.wear_rook_out()
        self.hunger.severity = 1
        self.hunger.save(update_fields=["severity"])

        looked = self.looked()

        self.assertIn("exhausted", looked)
        self.assertNotIn(STARVING_SEEN, looked)
        self.assertNotIn(HUNGRY_SEEN, looked)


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

    def study_with(self, technique_id: int, **kwargs):
        """The cast the look panel's "Study with" choice sends (#5423)."""
        # The scene's anti-spam memory is process-wide and keyed by sheet pk.
        pending_actions._LAST_ACTED.clear()
        self.addCleanup(pending_actions._LAST_ACTED.clear)
        with force_check_outcome(self.success):
            return self.web(
                self.wren,
                "study",
                target_persona_id=self.mask.pk,
                technique_id=technique_id,
                **kwargs,
            ).detail

    def test_a_sight_cast_with_a_study_stays_up_for_every_look(self) -> None:
        with force_every_check_outcome(self.success):
            before = self.look_on_the_web()
        self.assertEqual(before["character_look"]["aura"], None)
        [choice] = before["sights"]
        self.assertEqual(choice["name"], SIGHT_TECHNIQUE)
        self.assertEqual(choice["chips"], [SIGHT_TECHNIQUE])
        self.assertNotIn(SCAR_SIGHT, self.told("look Stag Mask"))
        rolls = LookResult.objects.count()

        cast = self.study_with(choice["technique_id"])
        self.assertIn(RESOLVES_LINE, cast.message)
        self.assertTrue(cast.data["sight_applied"])

        # The look reads the scene's one roll with the sight up, and rolls nothing new.
        seen = self.look_on_the_web()["character_look"]
        self.assertEqual(seen["aura"]["words"], AURA)
        self.assertEqual(
            seen["scars"], [{"eye_line": SCAR_EYE, "sight_line": f"Stag Mask {SCAR_SIGHT}"}]
        )
        self.assertEqual(LookResult.objects.count(), rolls)

        # No look uses the sight up: it lasts as long as its condition.
        again = self.look_on_the_web()["character_look"]
        self.assertEqual((again["aura"], again["scars"]), (seen["aura"], seen["scars"]))
        self.assertIn(f"Stag Mask {SCAR_SIGHT}", self.told("look Stag Mask"))

    def test_study_with_asks_before_adding_to_soulfray(self) -> None:
        _soulfray_warning_up(self.wren)
        sheet = self.wren.sheet_data
        with force_every_check_outcome(self.success):
            [choice] = self.look_on_the_web()["sights"]

        asked = self.study_with(choice["technique_id"])

        self.assertFalse(asked.success)
        warning = asked.data["soulfray_warning"]
        self.assertEqual(
            (warning["stage_name"], warning["stage_description"]), ("Fraying", SOULFRAY_WARNING)
        )
        # Nothing was cast or charged while the question stands.
        self.assertEqual(CharacterAnima.objects.get(character=sheet).current, 20)
        self.assertEqual(self.look_on_the_web()["character_look"]["aura"], None)

        accepted = self.study_with(choice["technique_id"], confirm_soulfray_risk=True)

        self.assertIn(RESOLVES_LINE, accepted.message)
        self.assertTrue(accepted.data["sight_applied"])
        self.assertEqual(self.look_on_the_web()["character_look"]["aura"]["words"], AURA)
        # The accepted cast is not left waiting to be cast a second time. The anti-spam
        # memory is cleared first, so a cast still waiting would resolve here.
        pending_actions._LAST_ACTED.clear()
        self.assertNotIn(RESOLVES_LINE, self.told("accept soulfray"))


class OldFaceJourneyTests(_LookCase):
    """Rook is remembered by two faces in the Lantern: his own and the Stag Mask."""

    def refused(self, persona) -> None:
        # A look and a glance name who they did not find by the label the client showed, the
        # one shared line.
        shown = {"target_persona_id": "Rook"}
        for key in ("look", "glance"):
            result = self.web(self.wren, key, target_persona_id=persona.pk, labels=shown).detail
            self.assertFalse(result.success)
            self.assertEqual(result.message, "'Rook' not found.")
            self.assertFalse(result.data)

    def answered(self, looker, persona) -> None:
        result = self.web(looker, "look", target_persona_id=persona.pk).detail
        self.assertTrue(result.success, result.message)

    def wear(self, persona) -> None:
        worn = self.web(self.rook, "set_active_persona", persona_id=persona.pk).detail
        self.assertTrue(worn.success, worn.message)

    def test_a_face_no_longer_worn_is_refused_to_one_who_cannot_connect_them(self) -> None:
        own = self.rook_sheet.primary_persona
        self.answered(self.wren, self.mask)
        self.refused(own)

        self.wear(own)

        self.answered(self.wren, own)
        self.refused(self.mask)
        # Rook, staff, and a viewer who knows the two are one are answered for either.
        self.answered(self.rook, self.mask)
        warden = self.make_player("Warden", room=self.room)
        account = self.account_of(warden)
        account.is_staff = True
        account.save()
        self.answered(warden, self.mask)
        record_persona_discovery(self.mask, own, self.wren.sheet_data)
        self.answered(self.wren, self.mask)


class RoomListFollowsTheFaceJourneyTests(_LookCase):
    """Wren's browser holds the room list while Rook changes face and puts on a kit."""

    def setUp(self) -> None:
        super().setUp()
        for patcher in (
            patch.object(self.wren.sessions, "all", return_value=[MagicMock()]),
            patch.object(
                type(self.wren), "has_account", new_callable=PropertyMock, return_value=True
            ),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.watch(self.wren)

    def rows_sent(self) -> list[dict]:
        """Rook's row in each room list Wren was sent since the last call."""
        box = self.mailbox(self.wren)
        frames = [kwargs["room_state"][1] for _args, kwargs in box.calls if "room_state" in kwargs]
        box.calls.clear()
        return [
            row
            for frame in frames
            for row in frame["characters"] + frame["objects"]
            if row["persona_id"] in {face.pk for face in self.rook.sheet_data.personas.all()}
        ]

    def wear(self, persona) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            worn = self.web(self.rook, "set_active_persona", persona_id=persona.pk).detail
        self.assertTrue(worn.success, worn.message)

    def test_the_list_follows_a_change_of_face_and_a_kit(self) -> None:
        own = self.rook_sheet.primary_persona
        self.rows_sent()

        self.wear(own)

        row = self.rows_sent()[-1]
        self.assertEqual((row["persona_id"], row["name"]), (own.pk, "Rook"))

        self.wear(self.mask)

        row = self.rows_sent()[-1]
        self.assertEqual(row["persona_id"], self.mask.pk)
        self.assertIn("Stag Mask", row["name"])
        self.assertNotIn("Rook", row["name"])

        template = ItemTemplateFactory(name="<Disguise Kit>")
        template.disguise_kit_effects.create()
        kit = ItemInstanceFactory(
            template=template,
            game_object=ObjectDBFactory(db_key="<Disguise Kit>", location=self.rook),
            holder_character_sheet=self.rook_sheet,
        )
        self.rows_sent()
        with self.captureOnCommitCallbacks(execute=True):
            used = self.api(self.account_of(self.rook)).post(
                f"/api/items/inventory/{kit.pk}/use/",
                {},
                format="json",
                HTTP_X_CHARACTER_ID=str(self.rook.pk),
            )

        self.assertEqual(used.status_code, 200, used.content)
        row = self.rows_sent()[-1]
        self.assertEqual(row["persona_id"], self.mask.pk)


def _names(shown: dict) -> list[str]:
    return [entry["name"] for entry in shown["worn"]]


class MaskedSheetJourneyTests(_LookCase):
    """Wren opens the web sheet of Rook, who wears the Stag Mask: it is Rook's own page."""

    def setUp(self) -> None:
        super().setUp()
        sheet = self.rook_sheet
        sheet.gender = GenderFactory(key="journey_real", display_name="<real gender>")
        sheet.matured_years = 47
        sheet.withered_years = 0
        sheet.save(update_fields=["gender", "matured_years", "withered_years"])

    def sheet_as(self, character) -> dict:
        response = self.api(self.account_of(character)).get(
            f"/api/character-sheets/{self.rook_sheet.pk}/",
            HTTP_X_CHARACTER_ID=str(character.pk),
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    @tag("regression")
    def test_a_worn_piece_is_never_on_the_page_for_another_viewer(self) -> None:
        """Regression for #5403. Worn pieces are seen in the room, never on the roster page."""
        charm = ItemInstanceFactory(
            template=ItemTemplateFactory(name="<charm>"),
            holder_character_sheet=self.rook_sheet,
            game_object=ObjectDBFactory(
                db_key="<charm>",
                db_typeclass_path="typeclasses.objects.Object",
                location=self.rook,
            ),
        )
        EquippedItemFactory(
            character=self.rook_sheet,
            item_instance=charm,
            body_region=BodyRegion.NECK,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.rook.equipped_items.invalidate()
        self.assertEqual(_names(self.sheet_as(self.wren)), [])
        self.telnet(self.rook, "persona Rook")
        self.assertEqual(_names(self.sheet_as(self.wren)), [])
        self.assertEqual(_names(self.sheet_as(self.rook)), ["<charm>"])

    def test_the_sheet_never_reads_the_mask(self) -> None:
        def facts(shown: dict) -> tuple:
            identity = shown["identity"]
            return identity["species"]["name"], identity["gender"]["name"], identity["age"]

        real = (REAL, "<real gender>", 47)
        shown = self.sheet_as(self.wren)
        self.assertEqual(facts(shown), real)
        unfilled = [line["label"] for line in shown["appearance"]["unknown_lines"]]
        self.assertNotIn("Gender", unfilled)
        self.assertNotIn("Age", unfilled)
        self.assertNotIn(CLAIMED, str(shown))
        self.assertEqual(facts(self.sheet_as(self.rook)), real)

        record_persona_discovery(self.mask, self.rook_sheet.primary_persona, self.wren.sheet_data)

        self.assertEqual(facts(self.sheet_as(self.wren)), real)


class InputCheckJourneyTests(_LookCase):
    """Wren names Charlotte, who hides in the room, from code and from a round (#5350)."""

    def setUp(self) -> None:
        super().setUp()
        self.charlotte = self.make_player("Charlotte", room=self.room)
        hidden = ConditionTemplateFactory(
            name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        ConditionInstanceFactory(target=self.charlotte, condition=hidden)
        self.action = LookAction()

    def test_flow_passing_a_concealed_object_is_refused(self) -> None:
        refused = self.action.run(self.wren, target=self.charlotte)
        self.assertFalse(refused.success)
        self.assertEqual(refused.message, "'Charlotte' not found.")
        self.assertTrue(self.action.run(self.wren, target=self.rook).success)

    def test_round_declaration_checks_inputs(self) -> None:
        started = self.web(self.wren, "start_round").detail
        self.assertTrue(started.success, started.message)
        self.assertIsNotNone(get_active_round_context(self.wren.sheet_data))
        ref = ActionRef(backend=ActionBackend.SCENE_ADAPTIVE, registry_key=self.action.key)

        refused = dispatch_player_action(self.wren, ref, {"target": self.charlotte})
        self.assertFalse(refused.deferred)
        self.assertFalse(refused.detail.success)
        self.assertEqual(refused.detail.message, "'Charlotte' not found.")
        self.assertFalse(SceneActionDeclaration.objects.exists())

        allowed = dispatch_player_action(self.wren, ref, {"target": self.rook})
        self.assertTrue(allowed.detail.success, allowed.detail.message)

"""Looking at the same person twice costs no query (#5403).

Owner's rule: "everything should be cached. Looking at the same person twice should never do
queries in the second look." The first look, and the first look after something changed, may
read the database; a look or glance that repeats with nothing changed reads nothing.

One shared scene, with variations. Wren and Rook stand in the Lantern while a scene runs.
Rook has a body with hair and a tail, words for his hair, a Mage Scar, a marking, three
garments, a perk he shows, and a mask whose details box hides the scar. Each variation looks
twice and glances twice, through the web dispatch and through the action, and pins the
second of each at zero queries. The write variations then change one fact at a time and
assert that the next look shows it: that is the proof each cache is cleared by its writer.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
import json
import re
import traceback
from typing import Any
from unittest.mock import patch

from django.core import serializers
from django.db import connection, transaction
from django.test import TestCase, tag
from django.utils import timezone
from evennia.utils.ansi import strip_ansi
from rest_framework.test import APIClient

from actions.constants import ActionBackend
from actions.player_interface import dispatch_player_action
from actions.registry import get_action
from actions.target_resolution import resolve_worn_menu_items
from actions.types import ActionRef
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from web.admin.constants import ImportAction
from web.admin.services import execute_import, save_deserialized
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.conditions.constants import DurationType as ConditionDurationType
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    SoulfrayTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionInstanceDetection
from world.conditions.services import apply_condition, register_detection, remove_condition
from world.forms.constants import MarkingKind
from world.forms.factories import (
    CharacterFormFactory,
    CharacterFormValueFactory,
    FormTraitFactory,
    FormTraitOptionFactory,
    SpeciesFormTraitFactory,
)
from world.forms.models import (
    DetailsBox,
    DurationType as FormDurationType,
    FormTraitOption,
    FormType,
    HiddenFeature,
    LookOutcomeAward,
    PersonaTraitDescriptor,
    SourceType,
    SpeciesFormTrait,
    TemporaryFormChange,
    TraitType,
)
from world.forms.services import apply_disguise, remove_disguise
from world.forms.services.looks import chance_for_success_level
from world.forms.services.markings import ensure_true_form, grant_marking
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.items.models import EquippedItem
from world.items.services.equip import unequip_item
from world.magic.constants import GainSource
from world.magic.factories import (
    CharacterAuraFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    MagicalAlterationTemplateFactory,
    ResonanceFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
    ensure_soulfray_config,
)
from world.magic.models import Affinity
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.perks import set_perk_shown
from world.magic.services.resonance import grant_resonance
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.factories import SceneFactory
from world.scenes.level_services import scene_for_character
from world.scenes.services import create_mask, record_persona_discovery, set_active_persona
from world.species.factories import SpeciesFactory
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.traits.models import CheckOutcome

HAIR_WORDS = "<windswept>"
FLUSH = "<flushed line>"
#: Where view and game code lives: a query run from here is the look's own.
VIEW_CODE = ("actions/", "world/", "flows/", "typeclasses/", "core/", "evennia_extensions/")
#: What the request machinery runs on a repeat request, outside any view code: the session
#: read, and the session save Django makes in a savepoint.
REQUEST_MACHINERY = [
    "django_session",
    'SAVEPOINT "',
    'UPDATE "django_session" SET "session_data" = %s, "expire_dat',
    'RELEASE SAVEPOINT "',
]
SCAR_EYE = "<scar eye line>"
PERK_LOOK = "<perk look line>"
GARMENT = "<cloak>"


class _Recorder:
    """Every query run inside the block, with the first-party frames that ran it."""

    def __init__(self) -> None:
        self.queries: list[tuple[str, list[str]]] = []

    def __call__(self, execute, sql, params, many, context):
        frames = [
            f"{frame.filename.split('/src/')[-1]}:{frame.lineno} {frame.name}"
            for frame in traceback.extract_stack()
            if "/src/" in frame.filename and "integration_tests" not in frame.filename
        ]
        match = re.search(r'FROM "(\w+)"', sql)
        self.queries.append((match.group(1) if match else sql[:60], frames))
        return execute(sql, params, many, context)

    def report(self) -> str:
        lines = []
        for table, frames in self.queries:
            lines.append(table)
            lines.extend(f"    {frame}" for frame in reversed(frames[-5:]))
        return "\n".join(lines)


def _make_player(name: str, room) -> Any:
    character = CharacterFactory(db_key=name, location=room)
    CharacterSheetFactory(character=character)
    entry = RosterEntryFactory(character_sheet__character=character)
    tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
    character.db_account = tenure.player_data.account
    character.save()
    set_selected_entry(tenure.player_data, entry)
    return character


class _TheLantern(TestCase):
    """Wren looks at Rook in the Lantern while a scene runs."""

    def setUp(self) -> None:
        CheckSystemSetupFactory.create()
        ensure_level_ladder()
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)
        self.success = CheckOutcome.objects.get(name="Success")
        self.failure = CheckOutcome.objects.get(name="Failure")
        LookOutcomeAward.objects.create(outcome_tier=self.success, detail_chance_percent=100)

        self.room = ObjectDBFactory(
            db_key="The Lantern", db_typeclass_path="typeclasses.rooms.Room"
        )
        self.scene = SceneFactory(room=self.room)
        self.wren = _make_player("Wren", self.room)
        self.rook = _make_player("Rook", self.room)
        self.sheet = self.rook.sheet_data
        self.sheet.species = SpeciesFactory(name="<species>")
        self.sheet.save(update_fields=["species"])

        # The body: hair, and a tail the species has.
        self.hair = FormTraitFactory(name="hair_color", display_name="<Hair>")
        self.red = FormTraitOptionFactory(trait=self.hair, name="q_red", display_name="<Red>")
        self.brown = FormTraitOptionFactory(trait=self.hair, name="q_brown", display_name="<Brown>")
        self.tail = FormTraitFactory(
            name="q_tail", display_name="<Tail>", trait_type=TraitType.FEATURE
        )
        barbed = FormTraitOptionFactory(trait=self.tail, name="q_barbed", display_name="<Barbed>")
        FormTraitOptionFactory(trait=self.tail, name="q_plain", display_name="<Plain>")
        SpeciesFormTraitFactory(species=self.sheet.species, trait=self.tail)
        self.body = ensure_true_form(self.sheet)
        self.hair_value = CharacterFormValueFactory(
            form=self.body, trait=self.hair, option=self.red
        )
        CharacterFormValueFactory(form=self.body, trait=self.tail, option=barbed)
        self.words = PersonaTraitDescriptor.objects.create(
            persona=self.sheet.primary_persona, trait=self.hair, text=HAIR_WORDS
        )

        # A Mage Scar and a marking.
        self.scar_condition = ConditionTemplateFactory(
            name="<scar>", observer_description=SCAR_EYE, is_visible_to_others=True
        )
        self.scar = MagicalAlterationTemplateFactory(condition_template=self.scar_condition)
        apply_condition(self.rook, self.scar_condition)
        grant_marking(
            self.sheet, body_region=BodyRegion.LEFT_HAND, kind=MarkingKind.SCAR, name="<mark>"
        )

        # Three garments.
        self.garments = []
        for number, region in enumerate([BodyRegion.TORSO, BodyRegion.HEAD, BodyRegion.FEET]):
            template = ItemTemplateFactory(name=f"{GARMENT}{number}")
            TemplateSlotFactory(
                template=template, body_region=region, equipment_layer=EquipmentLayer.OUTER
            )
            self.garments.append(
                EquippedItemFactory(
                    character=self.sheet,
                    item_instance=ItemInstanceFactory(
                        template=template,
                        game_object=ObjectDBFactory(
                            db_key=f"{GARMENT}{number}", location=self.rook
                        ),
                        holder_character_sheet=self.sheet,
                    ),
                    body_region=region,
                    equipment_layer=EquipmentLayer.OUTER,
                )
            )

        # A perk Rook shows on his own face.
        thread = ThreadFactory(owner=self.sheet, level=10)
        self.holding = ThreadPerkHoldingFactory(
            thread=thread, perk=ThreadPerkFactory(name="<perk>"), custom_look_text=PERK_LOOK
        )
        set_perk_shown(self.holding, self.sheet.primary_persona, shown=True)

        # The mask, whose box hides the scar.
        self.mask = create_mask(self.sheet, name="Stag Mask")
        self.box = DetailsBox.objects.create(persona=self.mask)
        HiddenFeature.objects.create(box=self.box, scar_template=self.scar, how="<how>")
        # Making a mask puts it on; Rook starts the scene bare-faced.
        set_active_persona(self.sheet, self.sheet.primary_persona)

    def give_an_aura(self) -> None:
        """Rook's aura, with two resonances in it and Soulfray, and Wren's sight for it."""
        CharacterAuraFactory(
            character=self.sheet,
            celestial=Decimal(0),
            primal=Decimal("75.00"),
            abyssal=Decimal("25.00"),
        )
        primal, abyssal = (Affinity.objects.get(name=name) for name in ("Primal", "Abyssal"))
        for name, affinity, earned in (("<devotion>", primal, 30), ("<malice>", abyssal, 10)):
            CharacterResonanceFactory(
                character_sheet=self.sheet,
                resonance=ResonanceFactory(name=name, affinity=affinity),
                lifetime_earned=earned,
            )
        self.soulfray = SoulfrayTemplateFactory()
        ensure_soulfray_config()
        self.stages = [
            ConditionStageFactory(
                condition=self.soulfray, stage_order=order, name=f"<tear {order}>"
            )
            for order in (1, 2)
        ]
        self.fray = ConditionInstanceFactory(
            target=self.rook, condition=self.soulfray, current_stage=self.stages[0]
        )
        apply_condition(self.wren, ConditionTemplateFactory(name="<sight>", sight_reads_aura=True))

    # -- the seams ----------------------------------------------------------------------

    def web(self, viewer, key: str, persona=None) -> dict:
        persona = persona or self.worn
        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key=key)
        result = dispatch_player_action(viewer, ref, {"target_persona_id": persona.pk}).detail
        self.assertTrue(result.success, result.message)
        return result.data["character_look"]

    def run_action(self, viewer, key: str) -> str:
        result = get_action(key).run(viewer, target=self.rook)
        self.assertTrue(result.success, result.message)
        return strip_ansi(result.message)

    @property
    def worn(self):
        from world.scenes.services import active_persona_for_sheet

        return active_persona_for_sheet(self.sheet)

    def assertFree(self, read: Callable[[], Any], what: str) -> Any:  # noqa: N802
        recorder = _Recorder()
        with connection.execute_wrapper(recorder):
            result = read()
        if recorder.queries:
            self.fail(f"{what}: {len(recorder.queries)} queries\n{recorder.report()}")
        return result

    def conceal(self, thing) -> ConditionInstance:
        """Hide ``thing`` (Rook, or a garment's object) behind a concealing condition."""
        template = ConditionTemplateFactory(
            category=ConditionCategoryFactory(conceals_from_perception=True)
        )
        apply_condition(thing, template)
        return ConditionInstance.objects.get(target=thing, condition=template)

    def worn_on_web(self, viewer=None) -> list[str]:
        """The worn rows a web look sends Wren (or ``viewer``): the item menu's rows, which
        leave out a concealed item she has not detected."""
        ref = ActionRef(backend=ActionBackend.REGISTRY, registry_key="look")
        with force_every_check_outcome(self.success):
            result = dispatch_player_action(
                viewer or self.wren, ref, {"target_persona_id": self.worn.pk}
            ).detail
        self.assertTrue(result.success, result.message)
        return [row["display_name"] for row in result.data["visible_worn_items"]]

    def look_result(self, viewer=None) -> Any:
        """Wren's (or ``viewer``'s) look at Rook, as the action returns it, refused or not."""
        with force_every_check_outcome(self.success):
            return get_action("look").run(viewer or self.wren, target=self.rook)

    def assert_repeats_are_free(self, viewer, label: str) -> None:
        """A look and a glance, each twice, through both seams: every repeat reads nothing."""
        for key in ("look", "glance"):
            self.web(viewer, key)
            self.assertFree(lambda key=key: self.web(viewer, key), f"{label}: second web {key}")
            self.run_action(viewer, key)
            self.assertFree(lambda key=key: self.run_action(viewer, key), f"{label}: second {key}")


class LookingTwiceScene(_TheLantern):
    """The second look and the second glance, in each scene, read nothing."""

    # -- repeats ------------------------------------------------------------------------

    def test_a_bare_face(self) -> None:
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "bare face")
        self.assertIn(PERK_LOOK, self.run_action(self.wren, "look"))

    def test_a_mask(self) -> None:
        set_active_persona(self.sheet, self.mask)
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "mask")

    def test_a_kit_disguise(self) -> None:
        set_active_persona(self.sheet, self.mask)
        kit = CharacterFormFactory(
            character=self.sheet, form_type=FormType.DISGUISE, persona=self.mask
        )
        CharacterFormValueFactory(form=kit, trait=self.hair, option=self.brown)
        apply_disguise(self.rook, kit)
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "kit")

    def test_a_viewer_who_fails_the_roll(self) -> None:
        set_active_persona(self.sheet, self.mask)
        with force_every_check_outcome(self.failure):
            self.assert_repeats_are_free(self.wren, "failer")

    def test_a_viewer_who_has_seen_through_the_mask(self) -> None:
        set_active_persona(self.sheet, self.mask)
        record_persona_discovery(self.mask, self.sheet.primary_persona, self.wren.sheet_data)
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "discovered")

    def test_looking_at_herself(self) -> None:
        set_active_persona(self.sheet, self.mask)
        self.assert_repeats_are_free(self.rook, "self")

    def test_a_staff_viewer(self) -> None:
        account = self.wren.db_account
        account.is_staff = True
        account.save()
        set_active_persona(self.sheet, self.mask)
        self.assert_repeats_are_free(self.wren, "staff")

    def test_a_viewer_with_a_sight_up(self) -> None:
        apply_condition(
            self.wren,
            ConditionTemplateFactory(
                name="<sight>", sight_reads_scars=True, sight_reads_perks=True
            ),
        )
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "sight")

    def test_a_viewer_whose_sense_reads_a_worn_enchantment(self) -> None:
        """#5423: a hidden thing a sense finds is read from cached rows on a repeat look."""
        ward = ConditionTemplateFactory(
            name="<ward>",
            is_visible_to_others=False,
            default_duration_type=ConditionDurationType.PERMANENT,
        )
        apply_condition(self.rook, ward, source_item=self.garments[0].item_instance)
        apply_condition(self.wren, ConditionTemplateFactory(name="<sight>", sight_reads_aura=True))
        with force_every_check_outcome(self.success):
            look = self.web(self.wren, "look")
            self.assertTrue(look["findings"], "the sense should read the enchantment")
            self.assert_repeats_are_free(self.wren, "a sense reads an enchantment")

    def test_a_viewer_whose_sight_reads_an_aura(self) -> None:
        """#5642: a repeat look at an aura reads nothing, masked or not, what is kindled in it
        included. ``test_an_aura_stays_current_e2e`` has every kind of kindling."""
        self.give_an_aura()
        with force_every_check_outcome(self.success):
            for persona in (self.sheet.primary_persona, self.mask):
                set_active_persona(self.sheet, persona)
                seen = self.web(self.wren, "look")
                self.assertEqual(
                    [color["name"] for color in seen["aura"]["picture"]["colors"]],
                    ["<devotion>", "<malice>"],
                )
                self.assert_repeats_are_free(self.wren, f"aura sight reads {persona}")

    @tag("regression")
    def test_a_viewer_who_knows_a_sight_technique(self) -> None:
        """Regression for #5403. Each repeat look read the Perception check type again."""
        sight = ConditionTemplateFactory(name="<cast sight>", sight_reads_scars=True)
        technique = TechniqueFactory(name="<sight technique>")
        TechniqueAppliedConditionFactory(
            technique=technique, condition=sight, target_kind=ConditionTargetKind.SELF
        )
        CharacterTechniqueFactory(character=self.wren.sheet_data, technique=technique)
        set_active_persona(self.sheet, self.mask)
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "knows a sight")

    def test_in_a_fight(self) -> None:
        encounter = CombatEncounterFactory(room=self.room, scene=self.scene)
        CombatParticipantFactory(encounter=encounter, character_sheet=self.wren.sheet_data)
        CombatParticipantFactory(encounter=encounter, character_sheet=self.sheet)
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "fight")

    def test_outside_a_scene(self) -> None:
        self.scene.is_active = False
        self.scene.date_finished = timezone.now()
        self.scene.save()
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "no scene")

    def test_the_http_request(self) -> None:
        """The REST dispatch request a browser sends, measured whole: its second run
        reads only what the request's own authentication reads."""
        client = APIClient()
        client.force_login(self.wren.db_account)
        url = f"/api/actions/characters/{self.wren.pk}/dispatch/"
        body = {
            "ref": {"backend": "registry", "registry_key": "look"},
            "kwargs": {"target_persona_id": self.worn.pk},
        }
        with force_every_check_outcome(self.success):
            first = client.post(url, body, format="json")
            self.assertEqual(first.status_code, 200, first.data)
            recorder = _Recorder()
            with connection.execute_wrapper(recorder):
                second = client.post(url, body, format="json")
        self.assertEqual(second.status_code, 200, second.data)
        # The request machinery (the session read, and its save) runs outside any view
        # code; everything the view and the look run is cached.
        in_the_view = [
            table
            for table, frames in recorder.queries
            if any(frame.startswith(VIEW_CODE) for frame in frames)
        ]
        self.assertEqual(in_the_view, [], recorder.report())
        machinery = [table for table, _frames in recorder.queries]
        self.assertEqual(len(machinery), len(REQUEST_MACHINERY), recorder.report())
        for ran, expected in zip(machinery, REQUEST_MACHINERY, strict=True):
            self.assertTrue(ran.startswith(expected), recorder.report())

    def test_a_concealed_person(self) -> None:
        hiding = self.conceal(self.rook)
        self.assertFalse(self.look_result().success)
        refused = self.assertFree(self.look_result, "concealed: second look")
        self.assertFalse(refused.success)
        hiding.detected_by.add(self.wren.sheet_data)
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "concealed, detected")

    def test_a_concealed_worn_item(self) -> None:
        self.conceal(self.garments[0].item_instance.game_object)
        staff = _make_player("Hobb", self.room)
        staff.db_account.is_staff = True
        staff.db_account.save()
        with force_every_check_outcome(self.success):
            self.assert_repeats_are_free(self.wren, "concealed item")
            self.assert_repeats_are_free(self.rook, "concealed item, the wearer")
            self.assert_repeats_are_free(staff, "concealed item, staff")
        self.assertNotIn(f"{GARMENT}0", self.worn_on_web())

    def test_a_second_viewer(self) -> None:
        hobb = _make_player("Hobb", self.room)
        with force_every_check_outcome(self.success):
            self.web(self.wren, "look")
            self.web(hobb, "look")
            self.assertFree(lambda: self.web(hobb, "look"), "second viewer")


class WritesShowOnTheNextLook(_TheLantern):
    """Each write a look reads, made after a look has filled every cache: the next look
    shows the new state. A cache its writer does not clear fails here."""

    def look(self, viewer=None) -> str:
        """A look Wren (or ``viewer``) makes, with every check a success."""
        with force_every_check_outcome(self.success):
            return self.run_action(viewer or self.wren, "look")

    def warm_then(self, write: Callable[[], Any], viewer=None) -> str:
        """Look, make ``write``, then look again: the second look's text."""
        self.look(viewer)
        write()
        return self.look(viewer)

    def test_the_aura_gains_a_resonance_and_soulfray_deepens(self) -> None:
        self.give_an_aura()
        first = self.look()
        self.assertIn("Soulfray: <tear 1> 1/2.", first)
        self.assertNotIn("<fury>", first)

        fury = ResonanceFactory(name="<fury>", affinity=Affinity.objects.get(name="Primal"))
        after = self.warm_then(
            lambda: grant_resonance(self.sheet, fury, 10, source=GainSource.STAFF_GRANT)
        )
        self.assertIn("<fury> (Primal)", after)

        def deepen() -> None:
            self.fray.current_stage = self.stages[1]
            self.fray.save(update_fields=["current_stage"])

        self.assertIn("Soulfray: <tear 2> 2/2.", self.warm_then(deepen))
        self.assertNotIn("Soulfray", self.warm_then(self.fray.delete))

    def test_equipping_and_unequipping(self) -> None:
        self.assertIn(f"{GARMENT}0", self.look())
        after = self.warm_then(lambda: unequip_item(equipped_item=self.garments[0]))
        self.assertNotIn(f"{GARMENT}0", after)
        # A bare queryset delete, as a shell or a cascade makes, drops the row too.
        after = self.warm_then(lambda: EquippedItem.objects.filter(pk=self.garments[1].pk).delete())
        self.assertNotIn(f"{GARMENT}1", after)
        # An admin-style save of a new row puts it on.
        item = self.garments[0].item_instance
        after = self.warm_then(
            lambda: EquippedItem.objects.create(
                character=self.sheet,
                item_instance=item,
                body_region=BodyRegion.TORSO,
                equipment_layer=EquipmentLayer.OUTER,
            )
        )
        self.assertIn(f"{GARMENT}0", after)

    def test_scars_and_conditions(self) -> None:
        self.assertIn(SCAR_EYE, self.look())
        after = self.warm_then(lambda: remove_condition(self.rook, self.scar_condition))
        self.assertNotIn(SCAR_EYE, after)
        after = self.warm_then(lambda: apply_condition(self.rook, self.scar_condition))
        self.assertIn(SCAR_EYE, after)

    def test_a_condition_running_out_by_time(self) -> None:
        flushed = ConditionTemplateFactory(
            name="<flushed>",
            observer_description=FLUSH,
            is_visible_to_others=True,
            default_duration_type=ConditionDurationType.INGAME_TIME,
        )
        apply_condition(self.rook, flushed)
        instance = ConditionInstance.objects.get(target=self.rook, condition=flushed)
        instance.expires_at = timezone.now() + timedelta(hours=1)
        instance.save(update_fields=["expires_at"])
        self.assertIn(FLUSH, self.look())
        # Nothing is written: the clock alone moves past the expiry.
        later = timezone.now() + timedelta(hours=2)
        with patch("world.conditions.handlers.timezone.now", return_value=later):
            self.assertNotIn(FLUSH, self.look())

    def test_a_hidden_part_and_the_details_box(self) -> None:
        set_active_persona(self.sheet, self.mask)
        hidden = HiddenFeature.objects.get(box=self.box)
        self.assertNotIn(SCAR_EYE, self.look_failing())
        hidden.delete()
        self.assertIn(SCAR_EYE, self.look_failing())
        HiddenFeature.objects.create(box=self.box, scar_template=self.scar, how="<how>")
        self.assertNotIn(SCAR_EYE, self.look_failing())
        self.box.shown_age = 99
        self.look_failing()
        self.box.save(update_fields=["shown_age"])
        self.assertIn("99", self.look_failing())

    def look_failing(self) -> str:
        with force_every_check_outcome(self.failure):
            return self.run_action(self.wren, "look")

    def test_changing_persona_and_putting_on_a_kit(self) -> None:
        self.assertNotIn("Stag Mask", self.look())
        self.assertIn(
            "Stag Mask", self.warm_then(lambda: set_active_persona(self.sheet, self.mask))
        )
        kit = CharacterFormFactory(
            character=self.sheet, form_type=FormType.DISGUISE, persona=self.mask
        )
        CharacterFormValueFactory(form=kit, trait=self.hair, option=self.brown)
        self.assertIn("<Brown>", self.warm_then(lambda: apply_disguise(self.rook, kit)))
        self.assertNotIn("<Brown>", self.warm_then(lambda: remove_disguise(self.rook)))

    def test_the_body_and_the_words_for_it(self) -> None:
        self.assertIn(HAIR_WORDS, self.look())

        def new_words() -> None:
            self.words.text = "<wild>"
            self.words.save(update_fields=["text"])

        self.assertIn("<wild>", self.warm_then(new_words))

        def dye() -> None:
            self.hair_value.option = self.brown
            self.hair_value.save(update_fields=["option"])

        self.assertIn("<Brown>", self.warm_then(dye))

        def tint() -> None:
            TemporaryFormChange.objects.create(
                character=self.sheet,
                trait=self.hair,
                option=self.red,
                source_type=SourceType.SYSTEM,
                duration_type=FormDurationType.UNTIL_REMOVED,
            )

        self.assertIn("<Red>", self.warm_then(tint))

    def test_perks_shown_and_their_words(self) -> None:
        self.assertIn(PERK_LOOK, self.look())

        def rewrite() -> None:
            self.holding.custom_look_text = "<new perk line>"
            self.holding.save(update_fields=["custom_look_text"])

        self.assertIn("<new perk line>", self.warm_then(rewrite))

        def staff_text() -> None:
            self.holding.custom_look_text = ""
            self.holding.save(update_fields=["custom_look_text"])
            self.holding.perk.look_text = "<staff perk line>"
            self.holding.perk.save(update_fields=["look_text"])

        self.assertIn("<staff perk line>", self.warm_then(staff_text))
        hide = lambda: set_perk_shown(  # noqa: E731
            self.holding, self.sheet.primary_persona, shown=False
        )
        self.assertNotIn("<staff perk line>", self.warm_then(hide))

    def test_a_discovery(self) -> None:
        set_active_persona(self.sheet, self.mask)
        self.assertNotIn("Rook", self.look())
        after = self.warm_then(
            lambda: record_persona_discovery(
                self.mask, self.sheet.primary_persona, self.wren.sheet_data
            )
        )
        self.assertIn("Rook", after)

    def test_moving_away(self) -> None:
        self.look()
        self.rook.move_to(ObjectDBFactory(db_typeclass_path="typeclasses.rooms.Room"), quiet=True)
        with force_every_check_outcome(self.success):
            result = get_action("look").run(self.wren, target=self.rook)
        self.assertFalse(result.success)

    def test_scene_end_start_and_joining_a_fight(self) -> None:
        wren_sheet = self.wren.sheet_data
        self.look()
        self.assertEqual(scene_for_character(self.wren), self.scene)
        self.scene.is_active = False
        self.scene.date_finished = timezone.now()
        self.scene.save()
        self.look()
        self.assertIsNone(scene_for_character(self.wren))
        fight_scene = SceneFactory(room=None)
        encounter = CombatEncounterFactory(room=self.room, scene=fight_scene)
        CombatParticipantFactory(encounter=encounter, character_sheet=wren_sheet)
        self.look()
        self.assertEqual(scene_for_character(self.wren), fight_scene)
        encounter.completed_at = timezone.now()
        encounter.save(update_fields=["completed_at"])
        self.assertIsNone(scene_for_character(self.wren))

    def test_detecting_a_concealed_person(self) -> None:
        wren_sheet = self.wren.sheet_data
        hiding = self.conceal(self.rook)
        self.assertFalse(self.look_result().success)
        hiding.detected_by.add(wren_sheet)
        self.assertTrue(self.look_result().success)
        hiding.detected_by.remove(wren_sheet)
        self.assertFalse(self.look_result().success)
        # The detection check's own writer, then a bare delete of the row as a shell makes.
        register_detection(wren_sheet, self.rook)
        self.assertTrue(self.look_result().success)
        ConditionInstanceDetection.objects.filter(conditioninstance=hiding).delete()
        self.assertFalse(self.look_result().success)
        # An admin inline's save of a new row, then ``set`` and ``clear``.
        ConditionInstanceDetection.objects.create(
            conditioninstance=hiding, charactersheet=wren_sheet
        )
        self.assertTrue(self.look_result().success)
        hiding.detected_by.clear()
        self.assertFalse(self.look_result().success)
        hiding.detected_by.set([wren_sheet])
        self.assertTrue(self.look_result().success)
        # The identity map may drop the detection rows (a cache flush) while the instance
        # keeps its list: the remove loads new copies, and the list must still be popped.
        ConditionInstanceDetection.flush_instance_cache()
        hiding.detected_by.remove(wren_sheet)
        self.assertFalse(self.look_result().success)

    def test_detecting_a_concealed_worn_item(self) -> None:
        wren_sheet = self.wren.sheet_data
        cloak = f"{GARMENT}0"
        hiding = self.conceal(self.garments[0].item_instance.game_object)
        self.assertIn(f"{GARMENT}1", self.worn_on_web())
        self.assertNotIn(cloak, self.worn_on_web())
        hiding.detected_by.add(wren_sheet)
        self.assertIn(cloak, self.worn_on_web())
        hiding.detected_by.remove(wren_sheet)
        self.assertNotIn(cloak, self.worn_on_web())
        register_detection(wren_sheet, self.garments[0].item_instance.game_object)
        self.assertIn(cloak, self.worn_on_web())
        # Deleting the concealing condition cascades its detections away with it.
        hiding.delete()
        self.assertIn(cloak, self.worn_on_web())

    @tag("regression")
    def test_a_concealed_worn_item_in_the_look_text(self) -> None:
        """Regression for #5403. The look's "Wearing:" line, which telnet shows, named a
        concealed garment to a viewer who had not detected it; only the web's worn rows
        left it out. Both now read one list. The wearer and staff still see it listed, and
        the wearer still cannot act on it before she detects it (#4184)."""
        cloak = f"{GARMENT}0"
        hiding = self.conceal(self.garments[0].item_instance.game_object)
        told = self.look()
        self.assertIn(f"{GARMENT}1", told)
        self.assertNotIn(cloak, told)
        self.assertNotIn(cloak, self.worn_on_web())

        self.assertIn(cloak, self.look(self.rook))
        self.assertIn(cloak, self.worn_on_web(self.rook))
        cloak_pk = self.garments[0].item_instance.pk
        self.assertEqual(resolve_worn_menu_items(self.rook, self.worn.pk, [cloak_pk]), {})

        staff = _make_player("Hobb", self.room)
        staff.db_account.is_staff = True
        staff.db_account.save()
        self.assertIn(cloak, self.look(staff))
        self.assertIn(cloak, self.worn_on_web(staff))

        hiding.detected_by.add(self.wren.sheet_data)
        self.assertIn(cloak, self.look())
        self.assertIn(cloak, self.worn_on_web())

    @tag("regression")
    def test_a_garment_over_three_places_is_named_once(self) -> None:
        """Regression for #5964. The look read "Wearing: Scholar Robe, Scholar Robe,
        Scholar Robe": one robe, once for the torso and once for each arm."""
        for region in (BodyRegion.LEFT_ARM, BodyRegion.RIGHT_ARM):
            EquippedItemFactory(
                character=self.sheet,
                item_instance=self.garments[0].item_instance,
                body_region=region,
                equipment_layer=EquipmentLayer.OUTER,
            )
        self.rook.equipped_items.invalidate()

        self.assertEqual(self.look().count(f"{GARMENT}0"), 1)


class _Rollback(Exception):
    """Raised to roll a block back."""


@tag("regression")
class CachedRowsSurviveEveryWriter(_TheLantern):
    """Writes that skip a row's own ``save()``/``delete()``, and blocks that roll back: the
    next look or read still shows what the database holds (#5403 cache review)."""

    def look(self) -> str:
        with force_every_check_outcome(self.success):
            return self.run_action(self.wren, "look")

    def scar_rows(self):
        return ConditionInstance.objects.filter(target=self.rook, condition=self.scar_condition)

    def test_a_condition_deleted_after_the_identity_map_dropped_it(self) -> None:
        """Regression for #5403. Rook's handler kept a condition that a queryset delete
        removed after the identity map had let go of the row."""
        self.assertIn(SCAR_EYE, self.look())
        ConditionInstance.flush_instance_cache(force=True)
        self.scar_rows().delete()
        self.assertNotIn(SCAR_EYE, self.look())

    def test_a_condition_delete_that_rolls_back(self) -> None:
        """Regression for #5403. A rolled-back delete left Rook's handler without a
        condition the database still holds."""
        self.assertIn(SCAR_EYE, self.look())
        with self.assertRaises(_Rollback), transaction.atomic():
            self.scar_rows().delete()
            raise _Rollback
        self.assertTrue(self.scar_rows().exists())
        self.assertIn(SCAR_EYE, self.look())

    def test_an_import_that_puts_a_garment_back_on(self) -> None:
        """Regression for #5403. A data import saves rows without their ``save()``, so
        Rook's worn list missed the row it created."""
        cloak = f"{GARMENT}0"
        [record] = json.loads(serializers.serialize("json", [self.garments[0]]))
        unequip_item(equipped_item=self.garments[0])
        self.assertNotIn(cloak, self.look())
        [built] = serializers.deserialize("json", json.dumps([{**record, "pk": None}]))
        save_deserialized(built)
        self.assertIn(cloak, self.look())

    def test_an_import_that_rolls_back_keeps_the_look_table(self) -> None:
        """Regression for #5403. A rolled-back import of the look-chance table left
        ``cached_all`` serving the row it saved."""
        self.look()
        better = CheckOutcome.objects.filter(success_level__gt=self.success.success_level).first()
        self.assertEqual(chance_for_success_level(better.success_level), 100)
        award_pk = LookOutcomeAward.objects.get().pk
        # A lower chance for a better outcome, then a record that fails, so all rolls back.
        fields = {"outcome_tier": better.pk, "detail_chance_percent": 5}
        record = {"model": "arxii.lookoutcomeaward", "fields": fields}
        broken = {**record, "fields": {"outcome_tier": self.failure.pk}}
        result = execute_import(
            json.dumps([record, broken]), {"arxii.lookoutcomeaward": ImportAction.ADD}
        )
        self.assertFalse(result.success)
        self.assertEqual(list(LookOutcomeAward.objects.values_list("pk", flat=True)), [award_pk])
        self.assertEqual(chance_for_success_level(better.success_level), 100)

    def test_allowed_options_written_by_an_import_or_a_seed(self) -> None:
        """Regression for #5403. ``cached_allowed_options`` kept an old list after a seed
        set the link's options. An import only writes them on a link it adds (#6192)."""
        link = SpeciesFormTrait.objects.get(species=self.sheet.species, trait=self.tail)
        barbed = FormTraitOption.objects.get(trait=self.tail, name="q_barbed")
        plain = FormTraitOption.objects.get(trait=self.tail, name="q_plain")
        self.assertEqual(link.cached_allowed_options, [])
        fixture = serializers.serialize(
            "json", [link], use_natural_foreign_keys=True, use_natural_primary_keys=True
        )
        records = json.loads(fixture)
        records[0]["fields"]["allowed_options"] = [list(plain.natural_key())]
        link.delete()
        result = execute_import(json.dumps(records), {"arxii.speciesformtrait": ImportAction.ADD})
        self.assertTrue(result.success, result.error_message)
        link = SpeciesFormTrait.objects.get(species=self.sheet.species, trait=self.tail)
        self.assertEqual(link.cached_allowed_options, [plain])
        link.set_allowed_options([barbed])
        self.assertEqual(link.cached_allowed_options, [barbed])

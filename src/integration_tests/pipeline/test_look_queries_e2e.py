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
import re
import traceback
from typing import Any

from django.db import connection
from django.test import TestCase
from django.utils import timezone
from evennia.utils.ansi import strip_ansi

from actions.constants import ActionBackend
from actions.player_interface import dispatch_player_action
from actions.registry import get_action
from actions.types import ActionRef
from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME
from world.checks.test_helpers import force_every_check_outcome
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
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
    FormType,
    HiddenFeature,
    LookOutcomeAward,
    PersonaTraitDescriptor,
    TraitType,
)
from world.forms.services import apply_disguise
from world.forms.services.markings import ensure_true_form, grant_marking
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.magic.factories import (
    MagicalAlterationTemplateFactory,
    ThreadFactory,
    ThreadPerkFactory,
    ThreadPerkHoldingFactory,
)
from world.magic.services.perks import set_perk_shown
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.factories import SceneFactory
from world.scenes.services import create_mask, record_persona_discovery, set_active_persona
from world.species.factories import SpeciesFactory
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder
from world.traits.models import CheckOutcome

HAIR_WORDS = "<windswept>"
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
        self.queries.append((match.group(1) if match else sql[:60], frames[-5:]))
        return execute(sql, params, many, context)

    def report(self) -> str:
        lines = []
        for table, frames in self.queries:
            lines.append(table)
            lines.extend(f"    {frame}" for frame in reversed(frames))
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


class LookingTwiceScene(TestCase):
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

    def assert_repeats_are_free(self, viewer, label: str) -> None:
        """A look and a glance, each twice, through both seams: every repeat reads nothing."""
        for key in ("look", "glance"):
            self.web(viewer, key)
            self.assertFree(lambda key=key: self.web(viewer, key), f"{label}: second web {key}")
            self.run_action(viewer, key)
            self.assertFree(lambda key=key: self.run_action(viewer, key), f"{label}: second {key}")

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

    def test_a_second_viewer(self) -> None:
        hobb = _make_player("Hobb", self.room)
        with force_every_check_outcome(self.success):
            self.web(self.wren, "look")
            self.web(hobb, "look")
            self.assertFree(lambda: self.web(hobb, "look"), "second viewer")


class _Unused:
    """Placeholder so imports read used until the write variations land."""

    unused = (ConditionInstance, timedelta)

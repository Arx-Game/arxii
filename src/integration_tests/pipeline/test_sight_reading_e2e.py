"""What the eye and a cast sight read of a Mage Scar and an aura (#5403).

Crosses the cast seam, worn clothing, a persona's details box and the sight reader. The
expected readings are the spec's: clothing hides a placed scar below tier 4 and not a
tier 4 scar, a persona's stated way of hiding hides it, a scar that marks no body is read
only by a sight that reads scar detail, and every sense reads on the one look roll (#5423).
"""

from decimal import Decimal

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.forms.constants import MarkingKind
from world.forms.factories import CharacterFormFactory, CharacterFormStateFactory
from world.forms.models import DetailsBox, FormMarking, FormType, HiddenFeature
from world.forms.services.appearance import FaceRead, revealable_detail_keys
from world.forms.services.looks import look_key
from world.forms.services.markings import grant_marking, marking_detail_key
from world.forms.services.study import read_look
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.magic.constants import AlterationTier
from world.magic.factories import (
    CharacterAuraFactory,
    CharacterTechniqueFactory,
    MagicalAlterationTemplateFactory,
    TechniqueAppliedConditionFactory,
    TechniqueFactory,
)
from world.magic.models.techniques import ConditionTargetKind
from world.magic.services.alterations import set_scar_look
from world.magic.services.condition_application import apply_technique_conditions
from world.magic.services.sight_reading import (
    known_sight_techniques,
    scar_detail_key,
    scar_oddity_lines,
)
from world.magic.types.sight import SightScarLine
from world.scenes.factories import PersonaFactory

SIGHT_NAME = "<placeholder scar sight>"


class SightReadingTests(TestCase):
    def setUp(self) -> None:
        self.viewer = CharacterSheetFactory()
        self.target = CharacterSheetFactory()
        self.mask = PersonaFactory(character_sheet=self.target, name="<mask>")
        self.target.active_persona = self.mask
        self.target.save(update_fields=["active_persona"])

    def _scar(self, label: str, *, tier=AlterationTier.MARKED, **template_fields):
        condition = ConditionTemplateFactory(
            name=f"<{label}>",
            observer_description=f"<{label} eye>",
            sight_text=f"{{name}} <{label} sight>",
        )
        template = MagicalAlterationTemplateFactory(
            condition_template=condition, tier=tier, **template_fields
        )
        ConditionInstanceFactory(target=self.target.character, condition=condition)
        return template

    def _wear(self, region: str) -> None:
        template = ItemTemplateFactory(is_revealing=False)
        TemplateSlotFactory(
            template=template, body_region=region, equipment_layer=EquipmentLayer.BASE
        )
        EquippedItemFactory(
            character=self.target,
            item_instance=ItemInstanceFactory(
                template=template, holder_character_sheet=self.target
            ),
            body_region=region,
            equipment_layer=EquipmentLayer.BASE,
        )
        self.target.character.equipped_items.invalidate()

    def _cast_sight(self) -> None:
        sight = ConditionTemplateFactory(
            name=SIGHT_NAME,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=2,
            sight_reads_aura=True,
            sight_reads_scars=True,
        )
        technique = TechniqueFactory(name="<placeholder sight technique>")
        TechniqueAppliedConditionFactory(
            technique=technique, condition=sight, target_kind=ConditionTargetKind.SELF
        )
        CharacterTechniqueFactory(character=self.viewer, technique=technique)
        apply_technique_conditions(
            technique=technique,
            success_level=2,
            effective_power=1,
            targets_by_kind={ConditionTargetKind.SELF: [self.viewer.character]},
            source_character=self.viewer.character,
        )

    def test_the_eye_and_a_cast_sight_read_different_scars(self) -> None:
        self._scar("covered", body_region=BodyRegion.NECK)
        self._scar("deep", body_region=BodyRegion.NECK, tier=AlterationTier.MARKED_PROFOUNDLY)
        said_hidden = self._scar("hidden", body_region=BodyRegion.FACE)
        self._scar("unmarked", marks_body=False)
        box = DetailsBox.objects.create(persona=self.mask)
        HiddenFeature.objects.create(box=box, scar_template=said_hidden, how="<how>")
        self._wear(BodyRegion.NECK)
        CharacterAuraFactory(
            character=self.target,
            celestial=Decimal(0),
            primal=Decimal("75.00"),
            abyssal=Decimal("25.00"),
        )

        self.assertEqual([line.text for line in scar_oddity_lines(self.target)], ["<deep eye>"])
        # The look's one roll, stored as a look would store it: it sees through nothing, so
        # whatever reads here is the sight's doing.
        look_key(self.viewer, self.target).store(0)
        plain = read_look(self.viewer, FaceRead(self.target))
        self.assertEqual((plain.aura, plain.scars), (None, []))

        self._cast_sight()
        self.assertEqual(
            [sight.name for sight in known_sight_techniques(self.viewer)],
            ["<placeholder sight technique>"],
        )

        read = read_look(self.viewer, FaceRead(self.target))
        self.assertEqual(read.aura.words, "Primal (most), Abyssal (a fifth).")
        self.assertEqual(
            read.scars,
            [
                SightScarLine("<deep eye>", "<mask> <deep sight>"),
                SightScarLine("<unmarked eye>", "<mask> <unmarked sight>"),
            ],
        )
        self.assertEqual(read.perks, [])
        # Reading uses nothing up: the same look reads the same again.
        self.assertEqual(read_look(self.viewer, FaceRead(self.target)).scars, read.scars)

    @tag("regression")
    def test_a_worn_kit_hides_nothing_of_a_face_not_worn(self) -> None:
        """Regression for #5403. A kit's ways of hiding go with the face worn, no other."""
        scar = self._scar("hidden", body_region=BodyRegion.FACE)
        earlier = PersonaFactory(character_sheet=self.target, name="<earlier mask>")
        true_mark = grant_marking(
            self.target,
            body_region=BodyRegion.FACE,
            kind=MarkingKind.SCAR,
            name="<true mark>",
        )
        kit = CharacterFormFactory(
            character=self.target, form_type=FormType.DISGUISE, persona=self.mask
        )
        kit_mark = FormMarking.objects.create(
            form=kit, body_region=BodyRegion.FACE, kind=MarkingKind.SCAR, name="<kit mark>"
        )
        state = self.target.form_state_or_none or CharacterFormStateFactory(character=self.target)
        state.active_fake_overlay = kit
        state.save(update_fields=["active_fake_overlay"])
        # The kit is worn as the mask worn now, so its ways of hiding are the mask's.
        worn_box = DetailsBox.objects.create(persona=self.mask)
        HiddenFeature.objects.create(box=worn_box, scar_template=scar, how="<how>")
        HiddenFeature.objects.create(box=worn_box, marking=kit_mark, how="<how>")
        earlier_box = DetailsBox.objects.create(persona=earlier)
        HiddenFeature.objects.create(box=earlier_box, marking=true_mark, how="<how>")

        worn = revealable_detail_keys(self.target)
        self.assertLessEqual({scar_detail_key(scar.pk), marking_detail_key(kit_mark.pk)}, set(worn))
        keys = revealable_detail_keys(self.target, persona=earlier)
        self.assertIn(marking_detail_key(true_mark.pk), keys)
        self.assertNotIn(marking_detail_key(kit_mark.pk), keys)
        self.assertNotIn(scar_detail_key(scar.pk), keys)

    def test_her_own_spot_and_a_scar_that_shows_through(self) -> None:
        moved = self._scar("moved", body_region=BodyRegion.FACE)
        self._scar("showing", body_region=BodyRegion.NECK, is_visible_at_rest=True)
        said_hidden = self._scar("hidden", body_region=BodyRegion.FACE)
        box = DetailsBox.objects.create(persona=self.mask)
        HiddenFeature.objects.create(box=box, scar_template=said_hidden, how="<how>")
        row = ConditionInstance.objects.get(
            target=self.target.character, condition=moved.condition_template
        )
        set_scar_look(row, body_region=BodyRegion.NECK, sight_text="<her sight>")
        self._cast_sight()
        look_key(self.viewer, self.target).store(0)

        read = read_look(self.viewer, FaceRead(self.target))
        self.assertIn(SightScarLine("<moved eye>", "<her sight>"), read.scars)
        # A look has the hidden scar to turn up.
        self.assertIn(scar_detail_key(said_hidden.pk), revealable_detail_keys(self.target))

        self._wear(BodyRegion.NECK)
        # Clothing covers where her own spot says, and not a scar that shows through.
        self.assertEqual([line.text for line in scar_oddity_lines(self.target)], ["<showing eye>"])
        self.assertEqual(
            read_look(self.viewer, FaceRead(self.target)).scars,
            [SightScarLine("<showing eye>", "<mask> <showing sight>")],
        )

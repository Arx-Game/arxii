"""Body markings (#2985): grant seam, layer-walk visibility, show/conceal.

The journey: grant → covered by clothing → hidden from observers (self/staff see
ground truth) → show bares it (the covering layers are worn open) → dressing
re-closes them → conceal tucks it away by hand. Markings hold no state; the
worn layers do. Plus the disguise-overlay leak guard.
"""

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.forms.constants import MarkingKind, MarkingSource
from world.forms.factories import CharacterFormFactory
from world.forms.models import (
    CharacterForm,
    CharacterFormState,
    DetailsBox,
    FormMarking,
    FormType,
    HiddenFeature,
)
from world.forms.services.appearance import revealable_detail_keys
from world.forms.services.markings import (
    grant_marking,
    marking_detail_key,
    visible_markings_for,
)
from world.items.constants import BodyRegion, EquipmentLayer
from world.items.factories import (
    EquippedItemFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    TemplateSlotFactory,
)
from world.scenes.services import create_mask


def _wear(sheet, region, *, revealing=False, layer=EquipmentLayer.BASE):
    """Equip a fresh garment instance at ``region`` and return it."""
    template = ItemTemplateFactory(is_revealing=revealing)
    TemplateSlotFactory(template=template, body_region=region, equipment_layer=layer)
    instance = ItemInstanceFactory(template=template, holder_character_sheet=sheet)
    EquippedItemFactory(
        character=sheet, item_instance=instance, body_region=region, equipment_layer=layer
    )
    sheet.character.equipped_items.invalidate()
    return instance


class GrantMarkingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()

    def test_grant_creates_true_form_and_state_when_absent(self):
        assert not CharacterForm.objects.filter(character=self.sheet).exists()
        marking = grant_marking(
            self.sheet,
            body_region=BodyRegion.TORSO,
            kind=MarkingKind.TATTOO,
            name="a coiled serpent tattoo",
            source=MarkingSource.CHARGEN,
        )
        form = CharacterForm.objects.get(character=self.sheet, form_type=FormType.TRUE)
        assert marking.form_id == form.pk
        state = CharacterFormState.objects.get(character=self.sheet)
        assert state.active_form_id == form.pk

    def test_grant_reuses_existing_true_form(self):
        form = CharacterFormFactory(character=self.sheet, form_type=FormType.TRUE)
        marking = grant_marking(
            self.sheet,
            body_region=BodyRegion.FACE,
            kind=MarkingKind.SCAR,
            name="a duelist's scar",
        )
        assert marking.form_id == form.pk
        assert CharacterForm.objects.filter(character=self.sheet).count() == 1


class MarkingVisibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        cls.observer = CharacterSheetFactory().character
        cls.marking = grant_marking(
            cls.sheet,
            body_region=BodyRegion.TORSO,
            kind=MarkingKind.TATTOO,
            name="a coiled serpent tattoo",
        )

    def test_bare_skin_shows_marking(self):
        visible = visible_markings_for(self.character, observer=self.observer)
        assert self.marking in visible

    def test_nonrevealing_garment_conceals(self):
        _wear(self.sheet, BodyRegion.TORSO)
        assert visible_markings_for(self.character, observer=self.observer) == []

    def test_self_look_bypasses_concealment(self):
        _wear(self.sheet, BodyRegion.TORSO)
        visible = visible_markings_for(self.character, observer=self.character)
        assert self.marking in visible

    def test_revealing_garment_exposes_marking(self):
        _wear(self.sheet, BodyRegion.TORSO, revealing=True)
        visible = visible_markings_for(self.character, observer=self.observer)
        assert self.marking in visible

    def test_revealing_cut_silhouette_exposes_marking(self):
        """A plunging cut bares the skin even on a non-revealing template (#2985)."""
        from world.items.models import Silhouette, WearFamily

        worn = _wear(self.sheet, BodyRegion.TORSO)
        assert visible_markings_for(self.character, observer=self.observer) == []
        plunging = Silhouette.objects.create(
            name="plunging bodice",
            wear_family=WearFamily.TORSO_GARMENT,
            exposes_beneath=True,
        )
        worn.silhouette = plunging
        worn.save(update_fields=["silhouette"])
        visible = visible_markings_for(self.character, observer=self.observer)
        assert self.marking in visible

    def test_garment_elsewhere_does_not_conceal(self):
        _wear(self.sheet, BodyRegion.LEFT_LEG)
        visible = visible_markings_for(self.character, observer=self.observer)
        assert self.marking in visible

    def test_no_form_returns_empty(self):
        stranger = CharacterSheetFactory().character
        assert visible_markings_for(stranger, observer=self.observer) == []

    def test_unpierced_overlay_presents_overlay_markings(self):
        """A disguise never leaks the real form's markings (#2985 leak guard)."""
        disguise = CharacterFormFactory(character=self.sheet, form_type=FormType.DISGUISE)
        # grant_marking already minted the CharacterFormState; the factory's
        # django_get_or_create would silently drop overlay kwargs on the
        # pre-existing row, so set the overlay directly.
        # Mutate through the same accessor the service reads — setUpTestData's
        # per-test deep copies mean a fresh .get() instance and the character's
        # cached form_state are NOT the same object.
        state = self.character.form_state_or_none
        assert state is not None
        state.active_fake_overlay = disguise
        state.save(update_fields=["active_fake_overlay"])
        assert visible_markings_for(self.character, observer=self.observer) == []
        # Ground truth (self) still reads the real form.
        visible = visible_markings_for(self.character, observer=self.character)
        assert self.marking in visible


class ShowConcealMarkingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        cls.observer = CharacterSheetFactory().character
        cls.marking = grant_marking(
            cls.sheet,
            body_region=BodyRegion.TORSO,
            kind=MarkingKind.BRAND,
            name="a crescent brand",
        )
        cls.shirt = _wear(cls.sheet, BodyRegion.TORSO)

    def test_show_bares_concealed_marking(self):
        from actions.definitions.fashion import RevealAction
        from world.items.models import EquippedItem

        result = RevealAction().run(actor=self.character, marking_id=self.marking.pk)
        assert result.success, result.message
        # The state lives on the covering garment, not the marking.
        assert EquippedItem.objects.filter(
            item_instance=self.shirt, opened_at__isnull=False
        ).exists()
        visible = visible_markings_for(self.character, observer=self.observer)
        assert self.marking in visible

    def test_show_rejects_uncovered_marking(self):
        from actions.definitions.fashion import RevealAction

        bare = grant_marking(
            self.sheet,
            body_region=BodyRegion.FACE,
            kind=MarkingKind.SCAR,
            name="a duelist's scar",
        )
        result = RevealAction().run(actor=self.character, marking_id=bare.pk)
        assert not result.success

    def test_show_rejects_foreign_marking(self):
        from actions.definitions.fashion import RevealAction

        other = grant_marking(
            CharacterSheetFactory(),
            body_region=BodyRegion.TORSO,
            kind=MarkingKind.TATTOO,
            name="someone else's ink",
        )
        result = RevealAction().run(actor=self.character, marking_id=other.pk)
        assert not result.success

    def test_conceal_closes_the_shown_marking_back_up(self):
        from actions.definitions.fashion import CoverUpAction, RevealAction

        RevealAction().run(actor=self.character, marking_id=self.marking.pk)
        result = CoverUpAction().run(actor=self.character, marking_id=self.marking.pk)
        assert result.success, result.message
        assert visible_markings_for(self.character, observer=self.observer) == []

    def test_conceal_honest_when_nothing_covers(self):
        from actions.definitions.fashion import CoverUpAction

        bare = grant_marking(
            self.sheet,
            body_region=BodyRegion.FACE,
            kind=MarkingKind.RUNE,
            name="a pale rune",
        )
        result = CoverUpAction().run(actor=self.character, marking_id=bare.pk)
        assert not result.success

    def test_dressing_recloses_the_opened_layers(self):
        from actions.definitions.fashion import RevealAction
        from world.items.services.equip import equip_item

        RevealAction().run(actor=self.character, marking_id=self.marking.pk)
        template = ItemTemplateFactory()
        TemplateSlotFactory(
            template=template, body_region=BodyRegion.TORSO, equipment_layer=EquipmentLayer.OUTER
        )
        cloak = ItemInstanceFactory(template=template, holder_character_sheet=self.sheet)
        equip_item(
            character_sheet=self.sheet,
            item_instance=cloak,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.OUTER,
        )
        assert visible_markings_for(self.character, observer=self.observer) == []

    def test_show_body_region_works_for_markings_too(self):
        from actions.definitions.fashion import RevealAction

        result = RevealAction().run(actor=self.character, body_region=BodyRegion.TORSO)
        assert result.success, result.message
        visible = visible_markings_for(self.character, observer=self.observer)
        assert self.marking in visible


class DraftMarkingMaterializationTests(TestCase):
    def test_finalize_helper_copies_draft_rows(self):
        from world.character_creation.factories import CharacterDraftFactory
        from world.character_creation.models import DraftMarking
        from world.character_creation.services import _materialize_draft_markings

        sheet = CharacterSheetFactory()
        draft = CharacterDraftFactory()
        DraftMarking.objects.create(
            draft=draft,
            body_region=BodyRegion.BACK,
            kind=MarkingKind.TATTOO,
            name="a sprawling back-piece",
            description="PLACEHOLDER ink across both shoulders.",
        )
        _materialize_draft_markings(sheet, draft)
        marking = FormMarking.objects.get(form__character=sheet)
        assert marking.body_region == BodyRegion.BACK
        assert marking.source == MarkingSource.CHARGEN
        assert marking.name == "a sprawling back-piece"


@tag("regression")
class HiddenMarkingCanBeFoundTests(TestCase):
    """Regression for #5403.

    A mask says how it hides a marking. A look can only turn up what is listed as
    revealable, so a marking left off that list could never be found.
    """

    def test_a_marking_the_mask_hides_is_revealable(self) -> None:
        sheet = CharacterSheetFactory()
        marking = grant_marking(
            sheet, body_region=BodyRegion.NECK, kind=MarkingKind.TATTOO, name="<marking>"
        )
        mask = create_mask(sheet, name="<mask>")
        box = DetailsBox.objects.create(persona=mask)
        HiddenFeature.objects.create(box=box, marking=marking, how="<how>")

        self.assertIn(marking_detail_key(marking.pk), revealable_detail_keys(sheet, persona=mask))

"""The eleven most used admin forms show fewer boxes (#5622).

Rarely used boxes sit in a closed block, rarely used table columns behind a button, an
empty table is drawn closed, and a few boxes that hold one value are off the form. Through
the admin's HTTP views, on one scenario: one row for each page, built once.
"""

import json
from typing import Any

from django.contrib import admin
from django.contrib.admin.utils import flatten_fieldsets
from django.test import RequestFactory, TestCase
from django.test.client import Client
from django.urls import reverse
from evennia.accounts.models import AccountDB
from evennia.utils.idmapper.models import flush_cache

from actions.constants import GateRole, Pipeline
from actions.factories import ActionTemplateFactory, ActionTemplateGateFactory
from actions.models import ActionTemplate, ActionTemplateGate
from web.admin.tests.page_data import page_post_data
from world.admin_utils import (
    RARELY_CHANGED,
    ClosedWhileEmptyMixin,
    FoldedColumnsMixin,
    FoldedFieldsMixin,
)
from world.character_creation.constants import BeatMode
from world.character_creation.factories import BeginningsFactory
from world.character_creation.models import Beginnings
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.conditions.factories import ConditionTemplateFactory
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.models import DistinctionCrashoutCondition
from world.mechanics.constants import (
    BOTCH_IMMUNITY_CATEGORY_NAME,
    CHECK_CATEGORY_NAME,
    MODIFIER_TARGET_LINK_CATEGORIES,
    STAT_CATEGORY_NAME,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierCategory, ModifierTarget
from world.skills.factories import SkillFactory, SpecializationFactory
from world.skills.models import Specialization

#: The page's URL name stem and the boxes its closed block holds, in the block's order.
CLOSED_BLOCKS: dict[str, list[str]] = {
    "distinction": ["slug"],
    "modifiertarget": ["display_order", "spent_at_creation", "is_styleable", "styleable_adjective"],
    "modifiercategory": ["display_order"],
    "checktype": ["display_order"],
    "beginnings": ["art", "sort_order", "starting_room_override"],
    "skill": ["is_public", "display_order"],
    "socialconsentcategory": ["display_order"],
    "actiontemplate": ["difficulty_tier_modifier", "grants_entry_flourish", "settles_allegiance"],
}

SCOPE_BOXES = [
    "scope_maneuver_effect",
    "scope_effect_kind",
    "scope_technique",
    "scope_gift",
    "scope_technique_function",
    "scope_damage_type",
    "scope_resonance",
    "scope_opponent_property",
    "scope_opponent_condition",
    "scope_all_checks",
]


def _url(stem: str, pk: int | None = None) -> str:
    if pk is None:
        return reverse(f"admin:arxii_{stem}_add")
    return reverse(f"admin:arxii_{stem}_change", args=[pk])


def _blocks(page: Any) -> dict[str | None, Any]:
    """The page's main form blocks by heading."""
    return {block.name: block for block in page.context["adminform"]}


def _block_boxes(block: Any) -> list[str]:
    return list(flatten_fieldsets([(block.name, {"fields": block.fields})]))


def _table(page: Any, model: type) -> Any:
    """The page's table of rows of ``model``."""
    for table in page.context["inline_admin_formsets"]:
        if table.opts.model is model:
            return table
    message = f"no table of {model.__name__} on the page"
    raise AssertionError(message)


class FoldedFormsTests(TestCase):
    """One row for each page. The class holds primary keys only."""

    client: Client

    @classmethod
    def setUpTestData(cls) -> None:
        owner = AccountDB.objects.create_superuser("owner", "owner@example.com", "pw-123456")
        cls.owner_pk = owner.pk

        distinction = DistinctionFactory(name="Anger Issues", slug="anger-issues")
        cls.distinction_pk = distinction.pk
        cls.effect_pk = DistinctionEffectFactory(distinction=distinction).pk
        cls.bare_distinction_pk = DistinctionFactory(name="Plain", slug="plain").pk
        cls.condition_pk = ConditionTemplateFactory(name="Anger").pk

        cls.stat_category_pk = ModifierCategoryFactory(name=STAT_CATEGORY_NAME).pk
        cls.check_category_pk = ModifierCategoryFactory(name=CHECK_CATEGORY_NAME).pk
        botch = ModifierCategoryFactory(name=BOTCH_IMMUNITY_CATEGORY_NAME)
        cls.target_pk = ModifierTargetFactory(name="Strength", category_id=cls.stat_category_pk).pk
        cls.scoped_target_pk = ModifierTargetFactory(
            name="Never botches", category=botch, scope_all_checks=True
        ).pk

        cls.check_type_pk = CheckTypeFactory(name="Climb").pk
        cls.owned_check_type_pk = CheckTypeFactory(
            name="Climb, for one character", owner_sheet=CharacterSheetFactory()
        ).pk

        cls.beginnings_pk = BeginningsFactory(name="Born in the City").pk

        skill = SkillFactory(name="Riding")
        cls.skill_pk = skill.pk
        cls.specialization_pk = SpecializationFactory(
            parent_skill=skill, name="Warhorses", display_order=7
        ).pk

        cls.template_pk = ActionTemplateFactory(name="Persuade").pk
        gated = ActionTemplateFactory(name="Break In", pipeline=Pipeline.GATED)
        cls.gated_template_pk = gated.pk
        cls.gate_pk = ActionTemplateGateFactory(action_template=gated).pk
        flush_cache()

    def setUp(self) -> None:
        flush_cache()
        self.client.force_login(AccountDB.objects.get(pk=self.owner_pk))

    # --- Closed blocks ----------------------------------------------------------------

    def test_each_page_draws_its_rarely_used_boxes_in_one_closed_block(self) -> None:
        for stem, boxes in CLOSED_BLOCKS.items():
            with self.subTest(page=stem):
                blocks = _blocks(self.client.get(_url(stem)))

                closed = blocks[RARELY_CHANGED]
                self.assertEqual(_block_boxes(closed), boxes)
                self.assertTrue(closed.is_collapsible)
                elsewhere = {
                    box
                    for name, block in blocks.items()
                    if name != RARELY_CHANGED
                    for box in _block_boxes(block)
                }
                self.assertFalse(elsewhere & set(boxes))

    def test_a_closed_block_is_drawn_open_when_a_box_in_it_is_refused(self) -> None:
        url = _url("modifiercategory", self.stat_category_pk)
        data = page_post_data(self.client.get(url))
        data["display_order"] = "first"

        page = self.client.post(url, data)

        self.assertEqual(page.status_code, 200)
        self.assertFalse(_blocks(page)[RARELY_CHANGED].is_collapsible)

    def test_a_folded_box_keeps_its_value_through_a_save(self) -> None:
        url = _url("distinction", self.distinction_pk)
        data = page_post_data(self.client.get(url))
        data["name"] = "Quick to Anger"

        resp = self.client.post(url, data)

        self.assertEqual(resp.status_code, 302, resp.content[:400])
        row = DistinctionFactory._meta.model.objects.get(pk=self.distinction_pk)
        self.assertEqual((row.name, row.slug), ("Quick to Anger", "anger-issues"))

    # --- Modifier targets -------------------------------------------------------------

    def test_a_modifier_target_keeps_its_scopes_in_a_block_closed_until_one_is_set(self) -> None:
        new = _blocks(self.client.get(_url("modifiertarget")))["Scope"]
        plain = _blocks(self.client.get(_url("modifiertarget", self.target_pk)))["Scope"]
        scoped = _blocks(self.client.get(_url("modifiertarget", self.scoped_target_pk)))["Scope"]

        self.assertEqual(_block_boxes(new), SCOPE_BOXES)
        self.assertTrue(new.is_collapsible)
        self.assertTrue(plain.is_collapsible)
        self.assertFalse(scoped.is_collapsible)

    def test_the_category_box_tells_the_page_which_boxes_each_category_uses(self) -> None:
        page = self.client.get(_url("modifiertarget"))

        attrs = page.context["adminform"].form.fields["category"].widget.attrs
        shown_for = json.loads(attrs["data-boxes-shown-for"])
        self.assertEqual(set(shown_for), set(MODIFIER_TARGET_LINK_CATEGORIES))
        self.assertEqual(shown_for["target_trait"], [str(self.stat_category_pk)])
        self.assertEqual(shown_for["target_check_type"], [str(self.check_category_pk)])
        # A category that is not in this database yet names no box.
        self.assertEqual(shown_for["target_affinity"], [])
        self.assertEqual(attrs["data-boxes-show"], "Show the boxes other categories use")
        self.assertContains(page, "data-boxes-shown-for=")
        # Every box is still on the form: the script hides, the server leaves nothing out.
        for box in MODIFIER_TARGET_LINK_CATEGORIES:
            self.assertContains(page, f'name="{box}"')

    def test_every_category_bound_box_is_a_box_of_the_modifier_target_form(self) -> None:
        page = self.client.get(_url("modifiertarget"))

        on_form = set(page.context["adminform"].form.fields)
        self.assertFalse(set(MODIFIER_TARGET_LINK_CATEGORIES) - on_form)
        first_block = _block_boxes(_blocks(page)[None])
        self.assertFalse(set(MODIFIER_TARGET_LINK_CATEGORIES) - set(first_block))

    def test_a_modifier_target_saves_with_its_blocks_closed(self) -> None:
        url = _url("modifiertarget", self.target_pk)
        data = page_post_data(self.client.get(url))
        data["description"] = "How strong a character is."

        resp = self.client.post(url, data)

        self.assertEqual(resp.status_code, 302, resp.content[:400])
        row = ModifierTarget.objects.get(pk=self.target_pk)
        self.assertEqual(row.description, "How strong a character is.")
        self.assertEqual(row.category_id, self.stat_category_pk)

    # --- Folded columns ---------------------------------------------------------------

    def test_the_effects_table_hides_seven_columns_behind_a_button(self) -> None:
        page = self.client.get(_url("distinction", self.distinction_pk))

        prefix = _table(page, DistinctionEffectFactory._meta.model).formset.prefix
        self.assertContains(page, f'<div class="folded-columns" id="{prefix}-folded">')
        self.assertContains(page, f"#{prefix}-folded:not(.columns-open) .column-modifier_size")
        self.assertContains(page, f"#{prefix}-folded:not(.columns-open) td.field-amount_cap")
        self.assertContains(page, 'data-show="Show 7 more columns"')
        self.assertContains(page, f'name="{prefix}-0-amount_cap"')
        # A column that is not folded has no rule.
        self.assertNotContains(page, ".column-value_per_rank")

    def test_a_table_with_a_refused_folded_column_loads_with_its_columns_shown(self) -> None:
        url = _url("distinction", self.distinction_pk)
        first = self.client.get(url)
        prefix = _table(first, DistinctionEffectFactory._meta.model).formset.prefix
        data = page_post_data(first)
        data[f"{prefix}-0-amount_cap"] = "a lot"

        page = self.client.post(url, data)

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, f'<div class="folded-columns columns-open" id="{prefix}-folded">')

    def test_a_folded_column_keeps_its_value_through_a_save(self) -> None:
        url = _url("skill", self.skill_pk)
        first = self.client.get(url)
        prefix = _table(first, Specialization).formset.prefix
        self.assertContains(first, 'data-show="Show 1 more column"')
        data = page_post_data(first)
        data[f"{prefix}-0-name"] = "Destriers"

        resp = self.client.post(url, data)

        self.assertEqual(resp.status_code, 302, resp.content[:400])
        row = Specialization.objects.get(pk=self.specialization_pk)
        self.assertEqual((row.name, row.display_order), ("Destriers", 7))

    # --- Tables closed while empty ----------------------------------------------------

    def test_an_empty_table_is_drawn_closed_and_one_with_a_row_open(self) -> None:
        DistinctionCrashoutCondition.objects.create(
            distinction_id=self.distinction_pk, condition_id=self.condition_pk
        )

        new = _table(self.client.get(_url("distinction")), DistinctionCrashoutCondition)
        empty = _table(
            self.client.get(_url("distinction", self.bare_distinction_pk)),
            DistinctionCrashoutCondition,
        )
        filled = _table(
            self.client.get(_url("distinction", self.distinction_pk)),
            DistinctionCrashoutCondition,
        )

        self.assertTrue(new.is_collapsible)
        self.assertTrue(empty.is_collapsible)
        self.assertFalse(filled.is_collapsible)

    def test_an_empty_table_with_a_row_typed_into_it_is_drawn_open_when_refused(self) -> None:
        url = _url("distinction", self.bare_distinction_pk)
        first = self.client.get(url)
        prefix = _table(first, DistinctionCrashoutCondition).formset.prefix
        data = page_post_data(first)
        data["name"] = ""
        data[f"{prefix}-TOTAL_FORMS"] = "1"
        data[f"{prefix}-0-condition"] = str(self.condition_pk)
        data[f"{prefix}-0-amount"] = "1"

        page = self.client.post(url, data)

        self.assertEqual(page.status_code, 200)
        self.assertFalse(_table(page, DistinctionCrashoutCondition).is_collapsible)

    def test_the_scope_block_is_drawn_open_for_a_scope_just_posted(self) -> None:
        url = _url("modifiertarget")
        data = page_post_data(self.client.get(url))
        data["scope_all_checks"] = "on"

        page = self.client.post(url, data)

        self.assertEqual(page.status_code, 200)
        self.assertFalse(_blocks(page)["Scope"].is_collapsible)

    # --- Boxes off the form -----------------------------------------------------------

    def test_a_check_type_shows_its_owner_only_when_it_has_one_and_never_as_a_box(self) -> None:
        new = self.client.get(_url("checktype"))
        plain = self.client.get(_url("checktype", self.check_type_pk))
        owned = self.client.get(_url("checktype", self.owned_check_type_pk))

        for page in (new, plain):
            self.assertNotIn("owner_sheet", _block_boxes(_blocks(page)[None]))
            self.assertNotContains(page, "field-owner_sheet")
        self.assertIn("owner_sheet", _block_boxes(_blocks(owned)[None]))
        self.assertContains(owned, "field-owner_sheet")
        for page in (new, plain, owned):
            self.assertNotIn("owner_sheet", page.context["adminform"].form.fields)

    def test_a_beginning_saves_without_the_beat_mode_box(self) -> None:
        url = _url("beginnings", self.beginnings_pk)
        page = self.client.get(url)
        self.assertNotIn("beat_mode", page.context["adminform"].form.fields)
        data = page_post_data(page)
        data["description"] = "Raised among the city's crowds."

        resp = self.client.post(url, data)

        self.assertEqual(resp.status_code, 302, resp.content[:400])
        row = Beginnings.objects.get(pk=self.beginnings_pk)
        self.assertEqual(row.description, "Raised among the city's crowds.")
        self.assertEqual(row.beat_mode, BeatMode.POOL)

    def test_an_action_template_has_no_pipeline_box_and_its_gates_no_role_column(self) -> None:
        page = self.client.get(_url("actiontemplate", self.gated_template_pk))

        self.assertNotIn("pipeline", page.context["adminform"].form.fields)
        gates = _table(page, ActionTemplateGate)
        self.assertNotIn("gate_role", gates.formset.form.base_fields)
        # One role means one gate: the table offers no second row.
        self.assertEqual(gates.formset.max_num, 1)

    def test_a_second_gate_is_refused_with_a_reason(self) -> None:
        url = _url("actiontemplate", self.gated_template_pk)
        first = self.client.get(url)
        prefix = _table(first, ActionTemplateGate).formset.prefix
        data = page_post_data(first)
        data[f"{prefix}-TOTAL_FORMS"] = "2"
        data[f"{prefix}-1-action_template"] = str(self.gated_template_pk)
        data[f"{prefix}-1-step_order"] = "1"
        data[f"{prefix}-1-check_type"] = str(self.check_type_pk)

        page = self.client.post(url, data)

        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "A template takes one gate.")
        self.assertEqual(ActionTemplateGate.objects.count(), 1)

    def test_adding_a_gate_makes_the_template_gated(self) -> None:
        url = _url("actiontemplate", self.template_pk)
        first = self.client.get(url)
        prefix = _table(first, ActionTemplateGate).formset.prefix
        data = page_post_data(first)
        data[f"{prefix}-TOTAL_FORMS"] = "1"
        data[f"{prefix}-0-action_template"] = str(self.template_pk)
        data[f"{prefix}-0-step_order"] = "0"
        data[f"{prefix}-0-check_type"] = str(self.check_type_pk)
        data[f"{prefix}-0-failure_aborts"] = "on"

        resp = self.client.post(url, data)

        self.assertEqual(resp.status_code, 302, resp.content[:400])
        template = ActionTemplate.objects.get(pk=self.template_pk)
        self.assertEqual(template.pipeline, Pipeline.GATED)
        self.assertEqual(template.gates.get().gate_role, GateRole.ACTIVATION)

    def test_deleting_the_last_gate_makes_the_template_single(self) -> None:
        url = _url("actiontemplate", self.gated_template_pk)
        first = self.client.get(url)
        prefix = _table(first, ActionTemplateGate).formset.prefix
        data = page_post_data(first)
        data[f"{prefix}-0-DELETE"] = "on"

        resp = self.client.post(url, data)

        self.assertEqual(resp.status_code, 302, resp.content[:400])
        template = ActionTemplate.objects.get(pk=self.gated_template_pk)
        self.assertEqual(template.pipeline, Pipeline.SINGLE)
        self.assertFalse(template.gates.exists())

    def test_a_template_whose_stored_pipeline_disagrees_with_its_gates_still_saves(self) -> None:
        # Stored as single although it has a gate: the model refuses that pair, and the
        # form has no box to correct it with.
        stored = ActionTemplate.objects.get(pk=self.gated_template_pk)
        stored.pipeline = Pipeline.SINGLE
        stored.save(update_fields=["pipeline"])
        flush_cache()
        url = _url("actiontemplate", self.gated_template_pk)
        data = page_post_data(self.client.get(url))
        data["description"] = "Get past a locked door."

        resp = self.client.post(url, data)

        self.assertEqual(resp.status_code, 302, resp.content[:400])
        template = ActionTemplate.objects.get(pk=self.gated_template_pk)
        self.assertEqual(template.pipeline, Pipeline.GATED)
        self.assertEqual(template.description, "Get past a locked door.")

    # --- Every page that folds --------------------------------------------------------

    def test_every_folded_name_on_every_admin_is_a_box_its_form_draws(self) -> None:
        """A misspelt or removed name would fold nothing and say nothing."""
        request = RequestFactory().get("/admin/")
        request.user = AccountDB.objects.get(pk=self.owner_pk)
        offenders = []
        folding = 0
        for model_admin in admin.site._registry.values():
            name = type(model_admin).__name__
            if isinstance(model_admin, FoldedFieldsMixin) and model_admin.folded_fields:
                folding += 1
                drawn = set(flatten_fieldsets(model_admin.get_fieldsets(request)))
                missing = set(model_admin.folded_fields) - drawn
                if missing or model_admin.fieldsets:
                    offenders.append((name, sorted(missing)))
            for inline in model_admin.get_inline_instances(request):
                if isinstance(inline, FoldedColumnsMixin):
                    folding += 1
                    drawn = set(inline.get_formset(request).form.base_fields)
                    missing = set(inline.folded_fields) - drawn
                    if missing or not inline.folded_fields:
                        offenders.append((f"{name} > {type(inline).__name__}", sorted(missing)))
                if isinstance(inline, ClosedWhileEmptyMixin):
                    folding += 1
        self.assertEqual(offenders, [])
        # Five pages fold boxes through the mixin, three tables fold columns, two close.
        self.assertEqual(folding, 10)

    def test_the_category_names_the_form_maps_are_ones_the_game_uses(self) -> None:
        """Each name is a category a constant or a seed names, spelt the same way."""
        names = set().union(*MODIFIER_TARGET_LINK_CATEGORIES.values())

        self.assertTrue({STAT_CATEGORY_NAME, CHECK_CATEGORY_NAME} <= names)
        self.assertFalse({name for name in names if name != name.lower() or " " in name})
        self.assertEqual(ModifierCategory.objects.filter(name__in=names).count(), 3)

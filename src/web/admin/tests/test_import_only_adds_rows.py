"""The fixture upload page adds rows, and never changes or deletes one (#6192)."""

from __future__ import annotations

from decimal import Decimal
import json
import re

from django.core import serializers
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, tag
from django.urls import reverse
from evennia.accounts.models import AccountDB

from core.natural_keys import natural_key_index
from world.combat.factories import ComboDefinitionFactory
from world.combat.models import ComboSlot
from world.items.factories import ItemTemplateFactory
from world.items.gems.models import GemDetails, GemGrade
from world.items.models import ItemTemplate
from world.magic.models import SoulTetherConfig
from world.traits.models import Trait

TEMPLATE = "arxii.itemtemplate"
GRADE = "arxii.gemgrade"
DETAILS = "arxii.gemdetails"

_SELECT = re.compile(r'<select name="action_([\w.]+)".*?</select>', re.DOTALL)
_OPTION = re.compile(r'<option value="(\w+)"( selected)?')


def _grade(label: str, sort_order: int, multiplier: str = "1.00") -> dict:
    fields = {"axis": "size", "sort_order": sort_order, "label": label, "multiplier": multiplier}
    return {"model": GRADE, "fields": fields}


class UploadPageTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.admin = AccountDB.objects.create_superuser("rootadmin", "r@example.com", "pw-123456")

    def setUp(self) -> None:
        self.client.force_login(self.admin)

    def preview(self, records: list[dict]) -> dict[str, tuple[list[str], str]]:
        """Upload ``records``; return each type's offered choices and the one preselected."""
        file = SimpleUploadedFile("rows.json", json.dumps(records).encode())
        body = self.client.post(reverse("admin_import_upload"), {"file": file}).content.decode()
        offered = {}
        for select in _SELECT.finditer(body):
            options = _OPTION.findall(select.group(0))
            [chosen] = [value for value, selected in options if selected]
            offered[select.group(1)] = ([value for value, _ in options], chosen)
        return offered

    def upload(self, records: list[dict], **choices: str) -> str:
        """Upload ``records`` and press the button, with the page's own choices by default."""
        chosen = {key: pick for key, (_, pick) in self.preview(records).items()}
        for model, choice in choices.items():
            chosen[f"arxii.{model}"] = choice
        # A staff member uploads into a server that may not have read the row yet.
        ItemTemplate.flush_instance_cache(force=True)
        GemGrade.flush_instance_cache(force=True)
        posted = {f"action_{key}": pick for key, pick in chosen.items()}
        return self.client.post(reverse("admin_import_execute"), posted).content.decode()

    @tag("regression")
    def test_a_row_number_in_the_file_cannot_wipe_a_row(self) -> None:
        """Regression for #6192. Merge blanked each column the file left out."""
        pk = ItemTemplateFactory(name="Lace", description="Fine work.", value=50).pk
        fields = {"name": "Lace", "adornment_capacity": 3}
        self.upload([{"model": TEMPLATE, "pk": pk, "fields": fields}])
        columns = ("description", "value", "adornment_capacity")
        stored = ItemTemplate.objects.filter(pk=pk).values_list(*columns).get()
        self.assertEqual(stored, ("Fine work.", 50, 0))
        row = ItemTemplate.objects.get(pk=pk)
        self.assertEqual((row.description, row.value, row.adornment_capacity), stored)

    @tag("regression")
    def test_a_row_number_of_another_row_cannot_overwrite_it(self) -> None:
        """Regression for #6192. A new name under a used row number took over that row."""
        pk = ItemTemplateFactory(name="Lace", description="Fine work.").pk
        self.upload([{"model": TEMPLATE, "pk": pk, "fields": {"name": "Jet"}}])
        self.assertEqual(ItemTemplate.objects.get(pk=pk).name, "Lace")
        self.assertNotEqual(ItemTemplate.objects.get(name="Jet").pk, pk)

    @tag("regression")
    def test_uploading_a_file_again_keeps_what_staff_changed(self) -> None:
        """Regression for #6192. Replace was preselected and deleted every row of the type."""
        records = [_grade("tiny", 0), _grade("large", 1, "2.00")]
        self.upload(records)
        large = GemGrade.objects.get(label="large")
        large.multiplier = Decimal("3.00")
        large.save()
        GemGrade.objects.create(axis="size", sort_order=2, label="vast", multiplier=5)
        before = list(GemGrade.objects.order_by("pk").values())
        self.assertEqual(len(before), 3)
        self.upload(records)
        self.assertEqual(list(GemGrade.objects.order_by("pk").values()), before)

    def test_a_posted_merge_or_replace_is_refused(self) -> None:
        """A page opened before the change can still send the old choices."""
        pk = ItemTemplateFactory(name="Lace", description="Fine work.").pk
        records = [_grade("tiny", 0), {"model": TEMPLATE, "pk": pk, "fields": {"name": "Lace"}}]
        for choice in ("merge", "replace"):
            with self.subTest(choice):
                body = self.upload(records, itemtemplate=choice, gemgrade="add")
                self.assertIn("No changes were made to the database.", body)
                self.assertEqual(ItemTemplate.objects.get(pk=pk).description, "Fine work.")
                self.assertFalse(GemGrade.objects.exists())

    def test_the_page_offers_only_add_and_skip(self) -> None:
        """A type with no natural key is suggested only while its table is empty."""
        ItemTemplateFactory(name="Lace")
        records = [
            _grade("tiny", 0),
            {"model": TEMPLATE, "fields": {"name": "Lace"}},
            {"model": "arxii.materialcategory", "fields": {"name": "Precious Gemstones"}},
        ]
        choices = ["add", "skip"]
        offered = self.preview(records)
        self.assertEqual(offered[GRADE], (choices, "add"))
        self.assertEqual(offered[TEMPLATE], (choices, "skip"))
        self.assertEqual(offered["arxii.materialcategory"], (choices, "add"))
        self.upload(records)
        self.assertEqual(self.preview(records)[GRADE], (choices, "skip"))

    def test_a_gem_file_adds_gems_beside_the_ones_here(self) -> None:
        """A gem's details name their item type, which is their primary key."""
        ruby = ItemTemplateFactory(name="Ruby", value=900)
        details = {"model": DETAILS, "fields": {"item_template": ["Opal"], "quality_level": 4}}
        opal = {"model": TEMPLATE, "fields": {"name": "Opal", "value": 60}}
        again = {"model": TEMPLATE, "fields": {"name": "ruby", "value": 1}}
        body = self.upload([details, opal, again])
        self.assertIn("Import Successful", body)
        self.assertEqual(GemDetails.objects.get().item_template.name, "Opal")
        self.assertEqual(ItemTemplate.objects.get(pk=ruby.pk).value, 900)

    def test_a_clash_writes_nothing(self) -> None:
        """Gem details the database holds stay as they are, and stop the whole file."""
        ruby = ItemTemplateFactory(name="Ruby")
        GemDetails.objects.create(item_template=ruby, quality_level=9)
        GemDetails.flush_instance_cache(force=True)
        records = [
            {"model": TEMPLATE, "fields": {"name": "Opal"}},
            {"model": DETAILS, "fields": {"item_template": ["Ruby"], "quality_level": 1}},
        ]
        body = self.upload(records, gemdetails="add")
        self.assertIn("No changes were made to the database.", body)
        self.assertFalse(ItemTemplate.objects.filter(name="Opal").exists())
        self.assertEqual(GemDetails.objects.get(pk=ruby.pk).quality_level, 9)

    def test_a_row_number_among_the_fields_is_dropped(self) -> None:
        """A number kept there would collide with a row that the game creates later."""
        self.upload([{"model": TEMPLATE, "fields": {"id": 900123, "name": "Jet"}}])
        self.assertNotEqual(ItemTemplate.objects.get(name="Jet").pk, 900123)

    def test_gem_details_that_name_their_item_by_number_are_refused(self) -> None:
        """The number may be another item here."""
        sword = ItemTemplateFactory(name="Longsword")
        records = [{"model": DETAILS, "pk": sword.pk, "fields": {"quality_level": 4}}]
        self.assertEqual(self.preview(records)[DETAILS], (["add", "skip"], "skip"))
        body = self.upload(records, gemdetails="add")
        self.assertIn("No changes were made to the database.", body)
        self.assertFalse(GemDetails.objects.exists())

    def test_one_name_in_two_spellings_is_added_once(self) -> None:
        """Names match whatever their case, and a stored pair breaks every trait look-up."""
        fields = {"trait_type": "skill", "category": "general"}
        records = [
            {"model": "arxii.trait", "fields": {**fields, "name": name}}
            for name in ("Zealotry", "zealotry")
        ]
        self.assertIn("Import Successful", self.upload(records))
        self.assertEqual(Trait.objects.filter(name__iexact="zealotry").count(), 1)
        self.assertEqual(Trait.objects.get_by_natural_key("zealotry").name, "Zealotry")

    def test_a_link_given_as_a_number_is_refused(self) -> None:
        """A slot that names its combo by number could join another combo here."""
        combo = ComboDefinitionFactory()
        records = [{"model": "arxii.comboslot", "fields": {"combo": combo.pk, "slot_number": 9}}]
        self.assertEqual(self.preview(records)["arxii.comboslot"][1], "skip")
        body = self.upload(records, comboslot="add")
        self.assertIn("combo is given only as a row number", body)
        self.assertFalse(ComboSlot.objects.filter(combo=combo).exists())

    def test_a_settings_row_is_added_only_where_there_is_none(self) -> None:
        """A one-row settings table never gets a second row."""
        exported = SoulTetherConfig.objects.create(pk=1, resonance_per_unit=7)
        records = json.loads(serializers.serialize("json", [exported]))
        exported.delete()
        self.assertIn("Import Successful", self.upload(records))
        stored = SoulTetherConfig.objects.get()
        self.assertEqual(self.preview(records)["arxii.soultetherconfig"][1], "skip")
        self.upload(records, soultetherconfig="add")
        self.assertEqual(SoulTetherConfig.objects.get(), stored)

    def test_a_new_trait_is_found_when_another_request_read_during_the_upload(self) -> None:
        """The other request filled the name index before the upload was committed."""
        fields = {"name": "Zealotry", "trait_type": "skill", "category": "general"}
        with self.captureOnCommitCallbacks(execute=True):
            self.upload([{"model": "arxii.trait", "fields": fields}])
            # What that request leaves behind: a full index that lacks the new trait.
            Trait.objects.warm_lookup_table()
            natural_key_index(Trait).pop(("zealotry",))
        self.assertEqual(Trait.objects.get_by_natural_key("Zealotry").name, "Zealotry")

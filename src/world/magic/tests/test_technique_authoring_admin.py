"""The staff authoring surface for a technique's mechanical payload (#3682).

``TechniqueAdmin`` shipped inlines for capability grants, removals, treatments
and function tags — and none for the two payload families that decide what a
technique actually does on cast. ``TechniqueAppliedCondition`` carries the
``target_kind`` the cast gate reads and the severity scaling that gives an
applied condition its magnitude; ``TechniqueDamageProfile`` carries the damage.
Staff could describe an ability in prose and had no supported way to author
either one.
"""

from __future__ import annotations

from unittest.mock import patch

from django.contrib import admin
from django.db.models import Model
from django.test import RequestFactory, TestCase
from django.urls import reverse
from evennia.accounts.models import AccountDB

from actions.models import ActionTemplate
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionModifierEffect, ConditionTemplate
from world.magic.admin import wire_technique_cast_templates
from world.magic.factories import TechniqueFactory
from world.magic.models.techniques import (
    Technique,
    TechniqueAppliedCondition,
    TechniqueDamageProfile,
)
from world.magic.seeds_cast import TECHNIQUE_CAST_TEMPLATE_NAME, get_standalone_cast_template


def _inline_models(model) -> set[type]:
    return {inline.model for inline in admin.site._registry[model].inlines}


class TechniquePayloadInlineTests(TestCase):
    def test_applied_conditions_are_authorable_on_the_technique_page(self):
        self.assertIn(TechniqueAppliedCondition, _inline_models(Technique))

    def test_damage_profiles_are_authorable_on_the_technique_page(self):
        self.assertIn(TechniqueDamageProfile, _inline_models(Technique))

    def test_damage_profile_has_no_standalone_admin(self):
        """Inline-only, deliberately.

        The authoring-relations panel decides whether to render a neighbour's
        edit link by whether its model is registered
        (``test_admin_link_omitted_for_unregistered_neighbor_model``), and a
        damage row means nothing apart from its technique — the technique page
        is the whole of its authoring surface.
        """
        self.assertNotIn(TechniqueDamageProfile, admin.site._registry)

    def test_condition_stat_modifiers_are_authorable_on_the_condition_page(self):
        """Guarded/Inspired advertise a stat change nothing delivered.

        ``ConditionModifierEffect`` is the row every stat reader folds in, and
        it had no admin surface at all — a condition authored in the admin got
        a name, a description, and no mechanical effect.
        """
        self.assertIn(ConditionModifierEffect, _inline_models(ConditionTemplate))


class TechniqueChangeFormRendersPayloadInlinesTests(TestCase):
    """The inlines reach the page, not just the class attribute."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.super = AccountDB.objects.create_superuser(
            "techauthoringadmin", "techauthoring@example.com", "pw-123456"
        )

    def test_add_form_renders_both_payload_formsets(self):
        self.client.force_login(self.super)

        resp = self.client.get(reverse("admin:arxii_technique_add"))

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("condition_applications-TOTAL_FORMS", body)
        self.assertIn("damage_profiles-TOTAL_FORMS", body)

    def test_condition_add_form_renders_the_stat_modifier_formset(self):
        self.client.force_login(self.super)

        resp = self.client.get(reverse("admin:arxii_conditiontemplate_add"))

        self.assertEqual(resp.status_code, 200)
        self.assertIn("conditionmodifiereffect_set-TOTAL_FORMS", resp.content.decode())

    def test_condition_change_form_shows_manual_mechanics_diagnostic(self):
        self.client.force_login(self.super)
        condition = ConditionTemplateFactory(
            name="Manual review condition",
            is_negative=False,
        )

        resp = self.client.get(reverse("admin:arxii_conditiontemplate_change", args=[condition.pk]))

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn("Mechanics diagnostic", body)
        self.assertIn("requires manual verification", body)


class TechniqueConditionDiagnosticTests(TestCase):
    def test_technique_gap_column_names_condition_wiring_state(self):
        from world.magic.admin import TechniqueAdmin
        from world.magic.factories import (
            BinaryEffectTypeFactory,
            TechniqueAppliedConditionFactory,
            TechniqueFactory,
        )

        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(), damage_profile=False, name="Review technique"
        )
        condition = ConditionTemplateFactory(
            name="Unwired applied condition",
            is_negative=False,
        )
        TechniqueAppliedConditionFactory(technique=technique, condition=condition)

        text = TechniqueAdmin(Technique, admin.site).get_authoring_gap(technique)

        self.assertIn("applies Unwired applied condition", text)
        self.assertIn("requires manual verification", text)


class TechniqueCastTemplateActionTests(TestCase):
    """The filtered admin action wires unfinished techniques in one operation."""

    def test_action_wires_shared_template_and_invalidates_caches(self):
        technique = TechniqueFactory(action_template=None)
        request = RequestFactory().post("/admin/arxii/technique/")
        modeladmin = admin.site._registry[Technique]

        with (
            patch("world.magic.admin.invalidate_technique_payload_caches") as invalidate,
            patch.object(modeladmin, "message_user"),
        ):
            wire_technique_cast_templates(
                modeladmin, request, Technique.objects.filter(pk=technique.pk)
            )

        technique.refresh_from_db()
        self.assertEqual(technique.action_template.name, "Technique Cast")
        invalidate.assert_called_once()


class NewTechniqueStartsCastableTests(TestCase):
    """#5640: "A new technique starts with the Technique Cast action template chosen on the
    admin add form. Existing techniques are not changed"."""

    def test_the_add_form_chooses_the_cast_template_once_it_exists(self):
        warden = AccountDB.objects.create_superuser("cast_warden", "c@example.com", "pw")
        self.client.force_login(warden)
        waiting = TechniqueFactory(action_template=None)
        page = reverse("admin:arxii_technique_add")

        bare = self.client.get(page)
        self.assertIsNone(bare.context["adminform"].form["action_template"].value())
        self.assertFalse(ActionTemplate.objects.filter(name=TECHNIQUE_CAST_TEMPLATE_NAME))

        template = get_standalone_cast_template()
        page_now = self.client.get(page)

        self.assertContains(
            page_now, f'<option value="{template.pk}" selected>{template}</option>', html=True
        )
        saved = self.client.get(reverse("admin:arxii_technique_change", args=[waiting.pk]))
        self.assertIsNone(saved.context["adminform"].form["action_template"].value())


class SubstancePropertyIsCarriedTests(TestCase):
    """A gift's substance property is carried by its techniques, so the add form on a gift
    ticks nothing (#5125); the box could not remove it anyway."""

    def test_the_add_form_on_a_gift_ticks_nothing(self):
        from world.locations.constants import StatKey
        from world.magic.constants import SubstanceDirection
        from world.magic.factories import GiftFactory, SubstanceFactory
        from world.mechanics.factories import PropertyFactory

        staff = AccountDB.objects.create_superuser("pretick5066", "p@example.com", "pw-5066")
        self.client.force_login(staff)
        substance = SubstanceFactory(
            name="shadow",
            stat_key=StatKey.LIGHTING,
            direction=SubstanceDirection.FALLING,
            property=PropertyFactory(name="shadow-pretick"),
        )
        gift = GiftFactory(name="Umbra", substance=substance)

        response = self.client.get(reverse("admin:arxii_technique_add"), {"gift": gift.pk})

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("properties", response.context["adminform"].form.initial)


class CarriedPropertyOnTechniqueAdminTests(TestCase):
    """The Technique page shows the property its gift's substance gives, which cannot be
    unticked (#5125)."""

    def test_page_shows_the_carried_property_and_unticking_stored_marks_leaves_it(self):
        from world.locations.constants import StatKey
        from world.magic.constants import SubstanceDirection
        from world.magic.factories import GiftFactory, SubstanceFactory
        from world.mechanics.factories import PropertyFactory

        staff = AccountDB.objects.create_superuser("carried5125", "c@example.com", "pw-5125")
        self.client.force_login(staff)
        fiery = PropertyFactory(name="fiery-carried")
        substance = SubstanceFactory(
            name="fire-carried",
            stat_key=StatKey.LIGHTING,
            direction=SubstanceDirection.RISING,
            property=fiery,
        )
        technique = TechniqueFactory(gift=GiftFactory(name="Pyro carried", substance=substance))
        technique.properties.add(fiery)
        minor = TechniqueFactory(gift=GiftFactory(name="Minor carried", kind="minor"))
        url = reverse("admin:arxii_technique_change", args=[technique.pk])

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("Property carried from its gift&#x27;s substance", body)
        self.assertIn("fiery-carried", body)
        self.assertIn("It is not stored here and cannot be unticked.", body)
        minor_body = self.client.get(
            reverse("admin:arxii_technique_change", args=[minor.pk])
        ).content.decode()
        self.assertIn("Property carried from its gift&#x27;s substance", minor_body)
        self.assertIn('<div class="readonly">None<div', minor_body)

        # Save the page as the form posts it, with the stored mark unticked.
        post = {}
        for key, value in response.context["adminform"].form.initial.items():
            if value is None or key == "properties":
                continue
            if isinstance(value, (list, tuple, set)):
                post[key] = [v.pk if isinstance(v, Model) else v for v in value]
            else:
                post[key] = value.pk if isinstance(value, Model) else value
        for formset in response.context["inline_admin_formsets"]:
            prefix = formset.formset.prefix
            post[f"{prefix}-TOTAL_FORMS"] = 0
            post[f"{prefix}-INITIAL_FORMS"] = 0
            post[f"{prefix}-MIN_NUM_FORMS"] = 0
            post[f"{prefix}-MAX_NUM_FORMS"] = 1000
        save = self.client.post(url, post)
        self.assertEqual(save.status_code, 302)

        technique.refresh_from_db()
        self.assertEqual(list(technique.properties.all()), [])
        self.assertTrue(technique.has_property("fiery-carried"))

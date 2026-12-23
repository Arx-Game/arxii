"""The combat style's admin page (#4884): every new field, and the gear kinds inline.

Expected text comes from the approved demo's admin card ("Change combat style").
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import TestCase, tag
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from world.covenants.factories import CombatStyleFactory, CombatStyleGearFactory
from world.items.constants import GearArchetype
from world.mechanics.models import ModifierTarget
from world.mechanics.services import ensure_skill_target
from world.skills.factories import SkillFactory
from world.skills.models import Skill
from world.traits.models import TraitCategory

GEAR_HELP = (
    "One row per kind. Weapon kinds make the attack profile, armor kinds the defense "
    "profile; using any other kind turns the bonus off."
)


class CombatStyleAdminPageTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = get_user_model().objects.create_superuser(
            username="style-admin-staff", email="style-admin@example.com", password="x"
        )
        cls.style = CombatStyleFactory(name="The Daring Dance")
        CombatStyleGearFactory(style=cls.style, gear_archetype=GearArchetype.MELEE_ONE_HAND)

    def setUp(self) -> None:
        self.client.force_login(self.staff)

    def page(self) -> str:
        resp = self.client.get(reverse("admin:arxii_combatstyle_change", args=[self.style.pk]))
        self.assertEqual(resp.status_code, 200)
        return " ".join(resp.content.decode().split())

    def test_the_page_edits_every_field_of_the_style(self) -> None:
        html = self.page()
        for field in ("skill", "hit_stat", "taught_by", "compatible_roles"):
            self.assertIn(f'name="{field}"', html, field)
        self.assertIn("Works with vows", html)

    def test_the_gear_kinds_inline_shows_its_help_line_on_the_page(self) -> None:
        html = self.page()
        self.assertIn("Gear kinds", html)
        self.assertIn(GEAR_HELP, html)

    def test_gear_kinds_offer_weapons_and_armor_only(self) -> None:
        html = self.page()
        self.assertIn('value="melee_one_hand"', html)
        self.assertIn('value="heavy_armor"', html)
        for kind in ("jewelry", "clothing", "other"):
            self.assertNotIn(f'<option value="{kind}"', html, kind)


class RenamingAStyleTests(TestCase):
    """#5669: a style, its skill and the skill's bonus row share a name, so they are renamed
    together from the style's page."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff_pk = (
            get_user_model()
            .objects.create_superuser(
                username="style-rename-staff", email="style-rename@example.com", password="x"
            )
            .pk
        )
        cls.skill_pk = SkillFactory(name="Placeholder Style", category=TraitCategory.MAGIC).pk
        ensure_skill_target(Skill.objects.get(pk=cls.skill_pk))
        cls.style_pk = CombatStyleFactory(
            name="Placeholder Style", skill=Skill.objects.get(pk=cls.skill_pk)
        ).pk
        flush_cache()

    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.get(pk=self.staff_pk))

    def rename(self, name: str) -> list[str]:
        """Rename the style on its page, and return what the page tells staff."""
        url = reverse("admin:arxii_combatstyle_change", args=[self.style_pk])
        page = self.client.get(url).context
        form = page["adminform"].form
        data = {
            field: value for field, value in form.initial.items() if value not in (None, "", [])
        }
        for inline in page["inline_admin_formsets"]:
            for field, value in inline.formset.management_form.initial.items():
                data[f"{inline.formset.prefix}-{field}"] = value
        response = self.client.post(url, {**data, "name": name}, follow=True)
        refused = "" if response.redirect_chain else str(response.context["errors"])
        self.assertEqual(refused, "")
        return [str(message) for message in response.context["messages"]]

    def names(self) -> tuple[str, str]:
        """The skill's name and its bonus row's, as the database holds them."""
        return (
            Skill.objects.filter(pk=self.skill_pk).values_list("name", flat=True).get(),
            ModifierTarget.objects.filter(target_trait=self.skill_pk)
            .values_list("name", flat=True)
            .get(),
        )

    @tag("regression")
    def test_renaming_a_style_renames_its_skill_and_the_bonus_row(self) -> None:
        """Regression for #5669. Both kept the style's old name. A skill staff named
        themselves still keeps theirs."""
        self.rename("Tidal Reach")
        self.assertEqual(self.names(), ("Tidal Reach", "tidal_reach"))

        skill = Skill.objects.get(pk=self.skill_pk)
        skill.name = "Reachcraft"
        skill.save()
        self.rename("Ebb Reach")
        self.assertEqual(self.names(), ("Reachcraft", "tidal_reach"))

    @tag("regression")
    def test_a_taken_name_leaves_the_skill_and_tells_staff(self) -> None:
        """Regression for #5669. Staff were not told that the skill kept the old name."""
        SkillFactory(name="Tidal Reach")
        told = self.rename("Tidal Reach")
        self.assertEqual(self.names(), ("Placeholder Style", "placeholder_style"))
        self.assertTrue(any("is still called Placeholder Style" in line for line in told), told)

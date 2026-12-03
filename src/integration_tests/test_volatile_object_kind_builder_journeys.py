"""Journeys for the Volatile object kind builder (#4154, task 6).

A staff member signed in to the admin builds the kind of volatile object "Volatile (Oil)"
on one page: the property, the pool it sets off with its amplify percent, and the
application that lets Fire generation set it off with a default challenge. The page is
read and saved as a browser does: every field inside the page's form is collected from
the rendered HTML and posted back with the staff member's own changes on top.

Staff authored, before the page opens: the pool "Oil blaze" with a Strong success
consequence (12 fire damage, then the property Burning added, narrated "The oil goes up
in one roar.") and a Partial one (6 fire damage); the capability Fire generation; the
challenge template "Set off the oil".
"""

from __future__ import annotations

import re
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from evennia_extensions.factories import ObjectDBFactory
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from integration_tests.test_power_builder_journeys import _FormFields
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.conditions.factories import CapabilityTypeFactory
from world.contributors.factories import ContentContributorFactory
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    ObjectPropertyFactory,
    PropertyCategoryFactory,
    PropertyDetonationFactory,
    PropertyFactory,
    SituationChallengeLinkFactory,
)
from world.mechanics.models import (
    Application,
    ChallengeApproach,
    ChallengeTemplateProperty,
    Property,
    PropertyDetonation,
)
from world.traits.factories import CheckOutcomeFactory

FORMS_CSS = re.compile(r'<link[^>]+rel="stylesheet"[^>]+href="[^"]*admin/css/forms\.css[^"]*"')


def _form_data(body: str) -> dict[str, list[str]]:
    parser = _FormFields("vk-form")
    parser.feed(body)
    return parser.fields


class VolatileObjectKindBuilder(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        accounts = get_user_model().objects
        self.staff = accounts.create_superuser("staff4154", "s4154@example.com", "pw-4154")
        self.writer = ContentContributorFactory(name="Kind Writer")
        PlayerData.objects.create(account=self.staff, contributor=self.writer)
        self.client = Client()
        self.client.force_login(self.staff)

        self.hazard = PropertyCategoryFactory(name="Hazard")
        self.fire_generation = CapabilityTypeFactory(name="Fire generation")
        self.set_off_oil = ChallengeTemplateFactory(name="Set off the oil")
        # The challenge's existing approach, whose check a new application's approach rolls.
        self.existing_approach = ChallengeApproachFactory(challenge_template=self.set_off_oil)
        self.strong = CheckOutcomeFactory(name="Strong success", success_level=2)
        self.partial = CheckOutcomeFactory(name="Partial", success_level=0)
        self.burning = PropertyFactory(name="Burning", category=self.hazard)

        self.pool = ConsequencePoolFactory(name="Oil blaze")
        blaze = ConsequenceFactory(outcome_tier=self.strong, label="The oil goes up in one roar.")
        ConsequenceEffectFactory(
            consequence=blaze, effect_type=EffectType.DEAL_DAMAGE, damage_amount=12
        )
        ConsequenceEffectFactory(
            consequence=blaze,
            effect_type=EffectType.ADD_PROPERTY,
            property=self.burning,
            execution_order=1,
        )
        singe = ConsequenceFactory(outcome_tier=self.partial, label="")
        ConsequenceEffectFactory(
            consequence=singe, effect_type=EffectType.DEAL_DAMAGE, damage_amount=6
        )
        ConsequencePoolEntryFactory(pool=self.pool, consequence=blaze)
        ConsequencePoolEntryFactory(pool=self.pool, consequence=singe)

    def _existing_kind(self) -> Property:
        """The kind, saved earlier: the property, its detonation and one application."""
        oil = PropertyFactory(name="Volatile (Oil)", category=self.hazard, description="Slick.")
        PropertyDetonationFactory(property=oil, consequence_pool=self.pool, amplify_percent=150)
        ApplicationFactory(
            name="Ignite",
            capability=self.fire_generation,
            target_property=oil,
            default_template=self.set_off_oil,
        )
        return oil

    def _page(self, url: str) -> str:
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_staff_open_a_kind_and_see_the_four_fieldsets_styled(self) -> None:
        oil = self._existing_kind()
        room = self.make_room("The Lamp Store")
        for _ in range(2):
            ObjectPropertyFactory(
                object=ObjectDBFactory(db_key="lamp oil", location=room), property=oil
            )
        SituationChallengeLinkFactory(challenge_template=self.set_off_oil)
        ChallengeTemplatePropertyFactory(challenge_template=self.set_off_oil, property=oil)

        body = self._page(reverse("admin_volatile_kind", args=[oil.pk]))

        for heading in (
            "The property",
            "When it goes off",
            "Which capabilities can set it off (applications)",
            "Where it is used (read-only context)",
        ):
            self.assertIn(f'class="fieldset-heading">{heading}</h2>', body)
        self.assertEqual(body.count("<fieldset"), 4)
        # The rule must reach the page: forms.css is linked, not merely named in markup.
        self.assertRegex(body, FORMS_CSS)
        self.assertIn("Volatile (Oil)", body)
        self.assertIn('value="150"', body)
        self.assertIn("Strong success: Deal Damage 12 &middot; Add Property Burning", body)
        self.assertLess(body.index("Strong success:"), body.index("Partial:"))
        self.assertIn("<div>Partial: Deal Damage 6</div>", body)
        self.assertIn("The oil goes up in one roar.", body)
        self.assertIn("Ignite", body)
        self.assertIn("2 objects in 1 room · 1 mission situation", body)
        self.assertIn("Home", body)
        self.assertIn("Volatile object kinds", body)
        self.assertIn(
            "Any source of the capability qualifies: a technique, a trait or a condition.", body
        )
        # The default challenge's help line shows under the table, not on each row.
        self.assertIn("also apply when the object is set off, on top of the detonation pool.", body)
        for label in ("Save", "Save and add another", "Save and continue editing"):
            self.assertIn(f'value="{label}"', body)

    def test_a_player_and_a_non_superuser_are_refused(self) -> None:
        oil = self._existing_kind()
        url = reverse("admin_volatile_kind", args=[oil.pk])
        accounts = get_user_model().objects
        accounts.create_user("player4154", "p4154@example.com", "pw-4154")
        player = Client()
        player.login(username="player4154", password="pw-4154")
        redirected = player.get(url)
        self.assertEqual(redirected.status_code, 302)
        self.assertIn("login", redirected["Location"])

        accounts.create_user("clerk4154", "c4154@example.com", "pw-4154", is_staff=True)
        clerk = Client()
        clerk.login(username="clerk4154", password="pw-4154")
        self.assertEqual(clerk.get(url).status_code, 403)
        self.assertEqual(clerk.post(url, {"name": "Taken"}).status_code, 403)
        self.assertEqual(clerk.get(reverse("admin_volatile_kind_new")).status_code, 403)

    def test_saving_a_new_kind_creates_every_row_and_lists_the_property_on_the_challenge(
        self,
    ) -> None:
        url = reverse("admin_volatile_kind_new")
        data = _form_data(self._page(url))
        self.assertEqual(data["apps-TOTAL_FORMS"], ["1"])
        data.update(
            {
                "name": ["Volatile (Oil)"],
                "category": [str(self.hazard.pk)],
                "description": ["Slick and flammable."],
                "consequence_pool": [str(self.pool.pk)],
                "amplify_percent": ["150"],
                "apps-0-capability": [str(self.fire_generation.pk)],
                "apps-0-name": ["Ignite"],
                "apps-0-default_template": [str(self.set_off_oil.pk)],
            }
        )

        response = self.client.post(url, data)

        oil = Property.objects.get(name="Volatile (Oil)")
        self.assertRedirects(
            response,
            reverse("admin:arxii_propertydetonation_changelist"),
            fetch_redirect_response=False,
        )
        self.assertEqual(oil.category, self.hazard)
        self.assertEqual(oil.description, "Slick and flammable.")
        self.assertEqual(oil.written_by, self.writer)
        detonation = PropertyDetonation.objects.get(property=oil)
        self.assertEqual(detonation.amplify_percent, 150)
        self.assertEqual(detonation.consequence_pool, self.pool)
        application = Application.objects.get(target_property=oil)
        self.assertEqual(application.name, "Ignite")
        self.assertEqual(application.capability, self.fire_generation)
        self.assertEqual(application.default_template, self.set_off_oil)
        self.assertEqual(application.written_by, self.writer)
        # The combat path only offers a set-off when the challenge lists the property.
        link = ChallengeTemplateProperty.objects.get(
            challenge_template=self.set_off_oil, property=oil
        )
        self.assertEqual(link.value, 1)
        # The challenge offers an attempt for the new application, rolling its existing check.
        approach = ChallengeApproach.objects.get(
            challenge_template=self.set_off_oil, application=application
        )
        self.assertEqual(approach.check_type, self.existing_approach.check_type)
        self.assertEqual(approach.written_by, self.writer)
        self.assertTrue(LogEntry.objects.filter(object_id=str(oil.pk)).exists())

        # The saved kind reads back on its own page, with a blank row to add another.
        reopened = self._page(reverse("admin_volatile_kind", args=[oil.pk]))
        self.assertIn("Ignite", reopened)
        self.assertEqual(_form_data(reopened)["apps-TOTAL_FORMS"], ["2"])

    def test_save_and_continue_editing_stays_on_the_page_and_save_again_changes_one_row(
        self,
    ) -> None:
        oil = self._existing_kind()
        url = reverse("admin_volatile_kind", args=[oil.pk])
        data = _form_data(self._page(url))
        data.update({"amplify_percent": ["200"], "_continue": ["Save and continue editing"]})

        response = self.client.post(url, data)

        self.assertRedirects(response, url, fetch_redirect_response=False)
        self.assertEqual(PropertyDetonation.objects.get(property=oil).amplify_percent, 200)
        # Only the detonation changed, so no credited row was re-stamped.
        self.assertIsNone(Property.objects.get(pk=oil.pk).written_by)
        self.assertEqual(Application.objects.filter(target_property=oil).count(), 1)

    def test_a_refused_save_changes_nothing_and_the_cached_property_keeps_its_name(self) -> None:
        oil = self._existing_kind()
        url = reverse("admin_volatile_kind", args=[oil.pk])
        data = _form_data(self._page(url))
        data.update(
            {
                "name": ["Volatile (Tar)"],
                "description": ["Changed."],
                "amplify_percent": ["not a number"],
                "apps-0-name": ["Torch it"],
            }
        )

        response = self.client.post(url, data)

        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("Enter a whole number.", body)
        self.assertIn('value="Volatile (Tar)"', body)  # the posted text, shown for correction
        cached = Property.objects.get(pk=oil.pk)
        self.assertIs(cached, oil)
        self.assertEqual(cached.name, "Volatile (Oil)")
        self.assertEqual(cached.description, "Slick.")
        self.assertEqual(Property.objects.filter(name="Volatile (Tar)").count(), 0)
        self.assertEqual(PropertyDetonation.objects.get(property=oil).amplify_percent, 150)
        self.assertEqual(Application.objects.get(target_property=oil).name, "Ignite")
        # The corrected save then goes through against the stored values.
        data.update({"amplify_percent": ["175"]})
        self.client.post(url, data)
        self.assertEqual(Property.objects.get(pk=oil.pk).name, "Volatile (Tar)")
        self.assertEqual(PropertyDetonation.objects.get(property=oil).amplify_percent, 175)

    def test_a_save_that_raises_part_way_leaves_the_cached_rows_as_stored(self) -> None:
        oil = self._existing_kind()
        ignite = Application.objects.get(target_property=oil)
        url = reverse("admin_volatile_kind", args=[oil.pk])
        data = _form_data(self._page(url))
        data.update({"name": ["Volatile (Tar)"], "apps-0-name": ["Torch it"]})

        with (
            patch(
                "web.admin.volatile_kind_builder.save._link_template",
                side_effect=RuntimeError("the database went away"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.client.post(url, data)

        self.assertEqual(Property.objects.get(pk=oil.pk).name, "Volatile (Oil)")
        self.assertEqual(Application.objects.get(pk=ignite.pk).name, "Ignite")
        self.assertFalse(Property.objects.filter(name="Volatile (Tar)").exists())

    def test_a_duplicate_name_or_a_dash_is_refused_on_the_page(self) -> None:
        self._existing_kind()
        url = reverse("admin_volatile_kind_new")
        data = _form_data(self._page(url))
        data.update(
            {
                "name": ["Volatile (Oil)"],
                "category": [str(self.hazard.pk)],
                "consequence_pool": [str(self.pool.pk)],
                "apps-0-capability": [str(self.fire_generation.pk)],
                "apps-0-name": ["Ignite — again"],
            }
        )

        body = self.client.post(url, data).content.decode()

        self.assertIn("A property with this name already exists.", body)
        self.assertIn("A name cannot contain an em or en dash", body)
        self.assertEqual(Property.objects.filter(name="Volatile (Oil)").count(), 1)

    def test_a_default_challenge_with_no_approach_is_refused_by_name(self) -> None:
        bare = ChallengeTemplateFactory(name="Kick the barrel")
        url = reverse("admin_volatile_kind_new")
        data = _form_data(self._page(url))
        data.update(
            {
                "name": ["Volatile (Pitch)"],
                "category": [str(self.hazard.pk)],
                "consequence_pool": [str(self.pool.pk)],
                "amplify_percent": ["100"],
                "apps-0-capability": [str(self.fire_generation.pk)],
                "apps-0-name": ["Ignite"],
                "apps-0-default_template": [str(bare.pk)],
            }
        )

        response = self.client.post(url, data)

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "Kick the barrel has no approach to copy a check type from. Give it one first.",
            response.content.decode(),
        )
        self.assertFalse(Property.objects.filter(name="Volatile (Pitch)").exists())

    def test_the_change_form_and_the_list_link_to_the_builder(self) -> None:
        oil = self._existing_kind()
        detonation = PropertyDetonation.objects.get(property=oil)
        change = self.client.get(
            reverse("admin:arxii_propertydetonation_change", args=[detonation.pk])
        ).content.decode()
        self.assertIn(reverse("admin_volatile_kind", args=[oil.pk]), change)
        changelist = self.client.get(
            reverse("admin:arxii_propertydetonation_changelist")
        ).content.decode()
        self.assertIn(reverse("admin_volatile_kind_new"), changelist)
        opened = self.client.get(reverse("admin_volatile_kind_pick"), {"pk": oil.pk})
        self.assertRedirects(
            opened, reverse("admin_volatile_kind", args=[oil.pk]), fetch_redirect_response=False
        )
        self.assertEqual(
            self.client.get(reverse("admin_volatile_kind_pick"), {"pk": 0}).status_code, 400
        )

"""Tests for MissionTemplateViewSet.create (POST /api/missions/templates/).

Covers required-field validation, level-band validation via clean(),
category PK acceptance, default field handling, and the name-collision
auto-suffix behavior.
"""

from django.test import TestCase, tag
from django.urls import reverse
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.missions.constants import ArcScope, MissionVisibility, RewardGroupRule
from world.missions.factories import MissionCategoryFactory, MissionTemplateFactory
from world.missions.models import MissionTemplate

URL = "/api/missions/templates/"


class MissionTemplateCreateTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-create-tc", is_staff=True)

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.staff)

    def _valid_body(self, **overrides) -> dict:
        body = {
            "name": "Heist the Castle",
            "summary": "An IC opening.",
            "level_band_min": 1,
            "level_band_max": 5,
            "risk_tier": 2,
            "arc_scope": ArcScope.GLOBAL.value,
            "cooldown": "P1D",
        }
        body.update(overrides)
        return body

    def test_creates_with_required_fields(self) -> None:
        res = self.client.post(URL, self._valid_body(), format="json")
        self.assertEqual(res.status_code, 201)
        body = res.json()
        self.assertEqual(body["name"], "Heist the Castle")
        self.assertIn("id", body)
        # Defaults verified.
        self.assertEqual(body["visibility"], MissionVisibility.RESTRICTED.value)
        self.assertEqual(body["base_weight"], 1)
        self.assertTrue(body["is_active"])
        self.assertEqual(body["reward_group_rule"], RewardGroupRule.ALL_EQUAL.value)
        self.assertEqual(body["categories"], [])
        self.assertEqual(MissionTemplate.objects.count(), 1)

    def test_rejects_missing_required_field(self) -> None:
        body = self._valid_body()
        del body["summary"]
        res = self.client.post(URL, body, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("summary", res.json())

    def test_rejects_inverted_level_band(self) -> None:
        res = self.client.post(
            URL, self._valid_body(level_band_min=10, level_band_max=5), format="json"
        )
        self.assertEqual(res.status_code, 400)
        # clean() raises on level_band_min — surfaces under that key.
        self.assertIn("level_band_min", res.json())

    def test_accepts_category_pks(self) -> None:
        cat_a = MissionCategoryFactory(name="courtly-tc")
        cat_b = MissionCategoryFactory(name="heist-tc")
        res = self.client.post(
            URL, self._valid_body(categories=[cat_a.pk, cat_b.pk]), format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(sorted(res.json()["categories"]), sorted([cat_a.pk, cat_b.pk]))

    def test_rejects_nonexistent_category(self) -> None:
        res = self.client.post(URL, self._valid_body(categories=[999_999]), format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("categories", res.json())

    def test_auto_suffixes_on_name_collision(self) -> None:
        MissionTemplateFactory(name="Heist")
        res = self.client.post(URL, self._valid_body(name="Heist"), format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["name"], "Heist 2")

    def test_auto_suffixes_to_three_when_two_exist(self) -> None:
        MissionTemplateFactory(name="Heist")
        MissionTemplateFactory(name="Heist 2")
        res = self.client.post(URL, self._valid_body(name="Heist"), format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["name"], "Heist 3")

    def test_non_staff_forbidden(self) -> None:
        non_staff = AccountFactory(username="player-create-tc", is_staff=False)
        client = APIClient()
        client.force_authenticate(user=non_staff)
        res = client.post(URL, self._valid_body(), format="json")
        self.assertEqual(res.status_code, 403)

    def test_rejects_percent_replace_above_max(self) -> None:
        res = self.client.post(URL, self._valid_body(percent_replace=201), format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("percent_replace", res.json())

    def test_accepts_percent_replace_at_max(self) -> None:
        # 100 is the documented max for percent_replace.
        res = self.client.post(URL, self._valid_body(percent_replace=100), format="json")
        self.assertEqual(res.status_code, 201, res.content)

    @tag("regression")
    def test_rejects_unbuilt_reward_rules(self) -> None:
        """Regression for #ISSUE_TBD. A rule the payout cannot split by is refused at save.

        Only "all equal" is built. A mission saved with either other rule raised at the
        first ending that paid the party, so no run of it could finish.
        """
        for rule in (RewardGroupRule.BY_ROLE, RewardGroupRule.BY_PARTICIPATION):
            with self.subTest(rule=rule):
                res = self.client.post(
                    URL, self._valid_body(reward_group_rule=rule.value), format="json"
                )
                self.assertEqual(res.status_code, 400, res.content)
                self.assertIn("reward_group_rule", res.json())
        self.assertEqual(MissionTemplate.objects.count(), 0)

        # The Create Mission page sends the built rule on every create; it still saves.
        built = self.client.post(
            URL,
            self._valid_body(reward_group_rule=RewardGroupRule.ALL_EQUAL.value),
            format="json",
        )
        self.assertEqual(built.status_code, 201, built.content)
        self.assertEqual(built.json()["reward_group_rule"], RewardGroupRule.ALL_EQUAL.value)

    def test_rejects_negative_cooldown(self) -> None:
        """ISO 8601 accepts a leading sign — guard at the validator layer."""
        res = self.client.post(URL, self._valid_body(cooldown="-P1D"), format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("cooldown", res.json())

    def test_accepts_zero_cooldown(self) -> None:
        """Zero-duration cooldown is the boundary — must be accepted."""
        res = self.client.post(
            URL, self._valid_body(name="zero-cooldown", cooldown="P0D"), format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)

    def test_accepts_positive_cooldown(self) -> None:
        """Regression — normal positive cooldowns still accepted after the validator."""
        res = self.client.post(
            URL, self._valid_body(name="positive-cooldown", cooldown="P7D"), format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)

    def test_create_then_get_round_trips(self) -> None:
        body = self._valid_body(name="Round Trip Mission")
        res = self.client.post(URL, body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        created = res.json()
        detail = self.client.get(f"{URL}{created['id']}/")
        self.assertEqual(detail.status_code, 200, detail.content)
        fetched = detail.json()
        # The detail serializer extends list with active_instances/lifetime_completions;
        # the list-shape fields must match what we sent.
        for key in (
            "name",
            "summary",
            "level_band_min",
            "level_band_max",
            "risk_tier",
            "arc_scope",
        ):
            self.assertEqual(fetched[key], body[key], f"mismatch on {key}")
        # DRF DurationField serializes timedelta to its own string format
        # (e.g. "1 00:00:00"), not the ISO 8601 we POST ("P1D").
        # Assert the cooldown round-trips as a non-null, non-empty value.
        self.assertTrue(fetched["cooldown"], "cooldown should be present and non-empty")

    def test_create_accepts_explicit_empty_categories(self) -> None:
        res = self.client.post(URL, self._valid_body(categories=[]), format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["categories"], [])

    def test_create_omitting_categories_key_defaults_to_empty(self) -> None:
        body = self._valid_body()
        body.pop("categories", None)
        res = self.client.post(URL, body, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["categories"], [])


class MissionTemplatePatchRenameTests(TestCase):
    """PATCH /api/missions/templates/<pk>/ rename collision behavior.

    Create-path auto-suffixes; PATCH path must error explicitly so the
    author sees their choice was rejected.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-patch-rename-tc", is_staff=True)
        cls.tmpl_a = MissionTemplateFactory(name="alpha-patch")
        cls.tmpl_b = MissionTemplateFactory(name="beta-patch")

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.staff)

    def test_patch_rename_to_taken_name_returns_400(self) -> None:
        url = f"/api/missions/templates/{self.tmpl_a.pk}/"
        res = self.client.patch(url, {"name": "beta-patch"}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("name", res.json())

    def test_patch_rename_to_free_name_succeeds(self) -> None:
        url = f"/api/missions/templates/{self.tmpl_a.pk}/"
        res = self.client.patch(url, {"name": "gamma-patch"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["name"], "gamma-patch")

    def test_patch_rename_to_own_name_succeeds(self) -> None:
        """Patching to the SAME current name is a no-op rename — must NOT 400."""
        url = f"/api/missions/templates/{self.tmpl_a.pk}/"
        res = self.client.patch(url, {"name": "alpha-patch"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)


class MissionTemplatePatchLevelBandTests(TestCase):
    """Partial PATCH on level_band_min / level_band_max must respect
    the other field's existing value on the instance, not 0.

    Uses setUp (per-test fixture) rather than setUpTestData to avoid
    SharedMemoryModel identity-map staleness: successful PATCHes mutate
    the Python object in the identity map, and even though Django's
    savepoint rolls back the DB after each test, the identity map retains
    stale field values that would corrupt validate()'s fallback reads.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-patch-band-tc", is_staff=True)

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.staff)
        # Create fresh per-test to avoid SharedMemoryModel identity-map
        # staleness from successful PATCHes in earlier tests.
        self.tmpl = MissionTemplateFactory(name="bands-patch", level_band_min=1, level_band_max=5)

    def test_patch_only_min_within_existing_max_succeeds(self) -> None:
        url = f"/api/missions/templates/{self.tmpl.pk}/"
        res = self.client.patch(url, {"level_band_min": 3}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_patch_only_min_above_existing_max_returns_400(self) -> None:
        url = f"/api/missions/templates/{self.tmpl.pk}/"
        res = self.client.patch(url, {"level_band_min": 10}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("level_band_min", res.json())

    def test_patch_only_max_above_existing_min_succeeds(self) -> None:
        url = f"/api/missions/templates/{self.tmpl.pk}/"
        res = self.client.patch(url, {"level_band_max": 10}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_patch_only_max_below_existing_min_returns_400(self) -> None:
        url = f"/api/missions/templates/{self.tmpl.pk}/"
        res = self.client.patch(url, {"level_band_max": 0}, format="json")
        self.assertEqual(res.status_code, 400, res.content)

    def test_patch_only_percent_replace_above_max_returns_400(self) -> None:
        url = f"/api/missions/templates/{self.tmpl.pk}/"
        res = self.client.patch(url, {"percent_replace": 201}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("percent_replace", res.json())

    def test_patch_only_percent_replace_within_max_succeeds(self) -> None:
        url = f"/api/missions/templates/{self.tmpl.pk}/"
        res = self.client.patch(url, {"percent_replace": 50}, format="json")
        self.assertEqual(res.status_code, 200, res.content)


@tag("regression")
class MissionTemplateUnbuiltRewardRuleTests(TestCase):
    """Regression for #ISSUE_TBD. An existing mission cannot be moved to an unbuilt reward rule.

    Templates are made inside each test, for the reason given on
    ``MissionTemplatePatchLevelBandTests``.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="staff-reward-rule-tc", is_staff=True)
        cls.admin_user = AccountFactory(
            username="admin-reward-rule-tc", is_staff=True, is_superuser=True
        )

    def setUp(self) -> None:
        self.client = APIClient()
        self.client.force_authenticate(user=self.staff)

    def _stored_rule(self, pk: int) -> str:
        return MissionTemplate.objects.filter(pk=pk).values_list("reward_group_rule", flat=True)[0]

    def test_patch_to_an_unbuilt_rule_returns_400(self) -> None:
        """Regression for #ISSUE_TBD. PATCH is refused and the stored rule stays."""
        tmpl = MissionTemplateFactory(name="rule-patch")
        for rule in (RewardGroupRule.BY_ROLE, RewardGroupRule.BY_PARTICIPATION):
            with self.subTest(rule=rule):
                res = self.client.patch(
                    f"{URL}{tmpl.pk}/", {"reward_group_rule": rule.value}, format="json"
                )
                self.assertEqual(res.status_code, 400, res.content)
                self.assertIn("reward_group_rule", res.json())
        self.assertEqual(self._stored_rule(tmpl.pk), RewardGroupRule.ALL_EQUAL.value)

    def test_patch_of_another_field_on_an_old_row_still_saves(self) -> None:
        """Regression for #ISSUE_TBD. A row saved before the refusal stays editable."""
        tmpl = MissionTemplateFactory(
            name="rule-old-row", reward_group_rule=RewardGroupRule.BY_ROLE
        )
        res = self.client.patch(f"{URL}{tmpl.pk}/", {"summary": "A new opening."}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self._stored_rule(tmpl.pk), RewardGroupRule.BY_ROLE.value)

    def test_admin_add_page_refuses_an_unbuilt_rule(self) -> None:
        """Regression for #ISSUE_TBD. The admin's own save refuses it, and saves "all equal"."""
        add_url = reverse("admin:arxii_missiontemplate_add")
        browser = self.client_class()
        browser.force_login(self.admin_user)
        blank_form = browser.get(add_url).context["adminform"].form
        data = {
            name: blank_form[name].value()
            for name in blank_form.fields
            if blank_form[name].value() is not None
        }
        data.update(
            name="Admin Heist",
            summary="An IC opening.",
            level_band_min=1,
            level_band_max=5,
            risk_tier=2,
            arc_scope=ArcScope.GLOBAL.value,
            cooldown="1 00:00:00",
            availability_rule="{}",
            reward_group_rule=RewardGroupRule.BY_ROLE.value,
        )

        refused = browser.post(add_url, data)
        self.assertEqual(MissionTemplate.objects.filter(name="Admin Heist").count(), 0)
        self.assertEqual(refused.status_code, 200, "the admin saved an unbuilt reward rule")
        self.assertIn("reward_group_rule", refused.context["adminform"].form.errors)

        data["reward_group_rule"] = RewardGroupRule.ALL_EQUAL.value
        saved = browser.post(add_url, data)
        self.assertEqual(saved.status_code, 302, saved.content[:300])
        self.assertEqual(MissionTemplate.objects.filter(name="Admin Heist").count(), 1)

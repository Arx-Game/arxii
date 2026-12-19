"""API tests for the budget-based technique builder (#537).

Covers:
- POST /api/magic/techniques/price/  — dry-run pricing, no rows created
- POST /api/magic/techniques/author/ — player path (enforced) + staff path (advisory)
- POST /api/magic/techniques/        — base create locked to staff (non-staff → 403)
- Referential validation (bad gift_id → 400)
- Player gift-ownership enforcement
- Staff over-budget authoring returns 201 unbound with advisory breakdown
- Server-resolved policy (non-staff cannot escalate via client-sent context)
- representative_level stamping on authored technique
- §9: invalid payload FK → 400 (not 500), no rows created
"""

from __future__ import annotations

from decimal import Decimal

from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.factories import CapabilityTypeFactory
from world.magic.exceptions import DuplicateTechniqueName
from world.magic.factories import (
    CharacterGiftFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueStyleFactory,
)
from world.magic.models import (
    CharacterTechnique,
    Technique,
    TechniqueMoraleEffect,
    TechniqueTierBudget,
)
from world.magic.services.technique_builder import get_technique_budget_config
from world.roster.factories import RosterTenureFactory


def _link_account_to_sheet(account, character, sheet):
    """Tie an AccountDB to a CharacterSheet via an active RosterTenure.

    Mirrors the helper in test_api.py — the canonical pattern for wiring
    RosterEntry.for_account() in tests.
    """
    character.account = account
    account.characters.add(character)
    RosterTenureFactory(
        roster_entry__character_sheet=sheet,
        player_data__account=account,
    )


def _player_url(sheet, name):
    """The route naming the character that authors, as the builder page does."""
    return f"{reverse(name)}?character_sheet={sheet.pk}"


class TechniqueBuilderAPITests(APITestCase):
    """End-to-end API tests for the technique builder endpoints."""

    @classmethod
    def setUpTestData(cls):
        # Player account + character + sheet (linked via RosterTenure)
        cls.account = AccountFactory(username="tech_builder_player")
        cls.character = CharacterFactory(db_key="TechBuilderChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        _link_account_to_sheet(cls.account, cls.character, cls.sheet)

        # Gift owned by the player's character
        cls.gift = GiftFactory(creator=cls.sheet)
        CharacterGiftFactory(character=cls.sheet, gift=cls.gift)

        cls.style = TechniqueStyleFactory()
        cls.effect = EffectTypeFactory()

        # Staff account (no character linkage required)
        cls.staff_account = AccountFactory(username="tech_builder_staff", is_staff=True)
        # Staff gift can be any gift; reuse cls.gift
        cls.staff_gift = GiftFactory()  # unowned by anyone, staff-accessible

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(user=self.account)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _payload(self, **override):
        body = {
            "name": "Spark",
            "description": "",
            "gift_id": self.gift.id,
            "effect_type_id": self.effect.id,
            "action_category": "physical",
            "tier": 1,
            "intensity": 3,
            "control": 2,
            "anima_cost": 2,
        }
        body.update(override)
        return body

    # ------------------------------------------------------------------
    # price (dry-run)
    # ------------------------------------------------------------------

    def test_author_preserves_defense_piercing(self) -> None:
        self.client.force_authenticate(user=self.staff_account)
        response = self.client.post(
            reverse("magic:technique-author"),
            self._payload(
                gift_id=self.staff_gift.pk,
                damage_profiles=[
                    {
                        "damage_type_id": None,
                        "base_damage": 5,
                        "ignores_soak": True,
                        "resistance_shift": 5,
                        "bypasses_wards": True,
                    }
                ],
            ),
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED, response.data
        profile = Technique.objects.get(name="Spark").damage_profiles.get()
        assert profile.ignores_soak is True
        assert profile.resistance_shift == 5
        assert profile.bypasses_wards is True

    def test_a_design_with_a_morale_effect_builds_the_row(self) -> None:
        self.client.force_authenticate(user=self.staff_account)
        response = self.client.post(
            reverse("magic:technique-author"),
            self._payload(gift_id=self.staff_gift.pk, morale_effect={"base_morale": 30}),
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED, response.data
        row = TechniqueMoraleEffect.objects.get(technique__name="Spark")
        assert row.base_morale == 30

    def test_a_fractional_morale_multiplier_saves_as_two_places(self) -> None:
        # The API carries a float; 0.1 and 0.3 must not trip the DecimalField validator.
        self.client.force_authenticate(user=self.staff_account)
        for name, mult in (("Spark", 0.1), ("Flare", 0.3)):
            response = self.client.post(
                reverse("magic:technique-author"),
                self._payload(
                    name=name,
                    gift_id=self.staff_gift.pk,
                    morale_effect={"base_morale": 5, "morale_intensity_multiplier": mult},
                ),
                format="json",
            )
            assert response.status_code == status.HTTP_201_CREATED, response.data
            row = TechniqueMoraleEffect.objects.get(technique__name=name)
            assert row.morale_intensity_multiplier == Decimal(str(mult)).quantize(Decimal("0.01"))

    def test_a_negative_morale_amount_is_refused(self) -> None:
        self.client.force_authenticate(user=self.staff_account)
        response = self.client.post(
            reverse("magic:technique-author"),
            self._payload(gift_id=self.staff_gift.pk, morale_effect={"base_morale": -5}),
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
        assert "morale_effect" in response.data

    def test_an_all_zero_morale_effect_is_refused(self) -> None:
        self.client.force_authenticate(user=self.staff_account)
        response = self.client.post(
            reverse("magic:technique-author"),
            self._payload(gift_id=self.staff_gift.pk, morale_effect={}),
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
        assert "morale_effect" in response.data

    def test_author_rejects_negative_resistance_shift(self) -> None:
        self.client.force_authenticate(user=self.staff_account)
        response = self.client.post(
            reverse("magic:technique-author"),
            self._payload(
                gift_id=self.staff_gift.pk,
                damage_profiles=[{"damage_type_id": None, "resistance_shift": -1}],
            ),
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
        assert "resistance_shift" in response.data["damage_profiles"][0]
        assert not Technique.objects.filter(name="Spark").exists()

    def test_price_returns_breakdown_and_creates_no_rows(self):
        url = _player_url(self.sheet, "magic:technique-price")
        res = self.client.post(url, self._payload(), format="json")
        assert res.status_code == status.HTTP_200_OK, res.data
        assert "within_budget" in res.data
        assert res.data["within_budget"] is True
        assert "lines" in res.data
        assert Technique.objects.count() == 0

    def test_price_over_budget_still_returns_200_with_breakdown(self):
        """price is always advisory: even over-budget returns 200 (not 400)."""
        url = _player_url(self.sheet, "magic:technique-price")
        res = self.client.post(url, self._payload(intensity=100, control=100), format="json")
        assert res.status_code == status.HTTP_200_OK, res.data
        assert res.data["within_budget"] is False
        assert Technique.objects.count() == 0

    # ------------------------------------------------------------------
    # author — player path (enforced)
    # ------------------------------------------------------------------

    def test_author_within_budget_creates_technique_and_binds(self):
        url = _player_url(self.sheet, "magic:technique-author")
        res = self.client.post(url, self._payload(), format="json")
        assert res.status_code == status.HTTP_201_CREATED, res.data
        assert "breakdown" in res.data
        assert res.data["breakdown"]["within_budget"] is True
        # CharacterTechnique row must exist for the player's sheet
        assert CharacterTechnique.objects.filter(character=self.sheet).count() == 1

    def test_author_over_budget_returns_400_and_no_rows(self):
        url = _player_url(self.sheet, "magic:technique-author")
        before = Technique.objects.count()
        res = self.client.post(url, self._payload(intensity=100, control=100), format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST, res.data
        assert "breakdown" in res.data
        assert Technique.objects.count() == before  # atomic rollback

    def test_author_duplicate_name_under_same_gift_returns_400(self):
        """A second author POST reusing (gift, name) fails clean with 400, not a
        500 IntegrityError against unique_technique_name_per_gift (#2486)."""
        url = _player_url(self.sheet, "magic:technique-author")
        first = self.client.post(url, self._payload(), format="json")
        assert first.status_code == status.HTTP_201_CREATED, first.data
        before = Technique.objects.count()
        second = self.client.post(url, self._payload(), format="json")
        assert second.status_code == status.HTTP_400_BAD_REQUEST, second.data
        assert Technique.objects.count() == before

    def test_author_stamps_representative_level(self):
        """Authored technique level equals tier's representative_level (default tier 1 → 1)."""
        url = _player_url(self.sheet, "magic:technique-author")
        res = self.client.post(url, self._payload(tier=1), format="json")
        assert res.status_code == status.HTTP_201_CREATED, res.data
        technique = Technique.objects.get(pk=res.data["id"])
        assert technique.level == 1  # tier 1 representative_level = 1

    # ------------------------------------------------------------------
    # author — staff path (advisory, unbound)
    # ------------------------------------------------------------------

    def test_staff_over_budget_returns_201_unbound_with_advisory_breakdown(self):
        self.client.force_authenticate(user=self.staff_account)
        url = reverse("magic:technique-author")
        payload = {
            "name": "StaffSpell",
            "description": "",
            "gift_id": self.staff_gift.id,
            "effect_type_id": self.effect.id,
            "action_category": "physical",
            "tier": 1,
            "intensity": 100,
            "control": 100,
            "anima_cost": 0,
        }
        res = self.client.post(url, payload, format="json")
        assert res.status_code == status.HTTP_201_CREATED, res.data
        assert res.data["breakdown"]["within_budget"] is False  # over budget but advisory
        tech = Technique.objects.get(pk=res.data["id"])
        # Staff technique is unbound — no CharacterTechnique row
        assert not CharacterTechnique.objects.filter(technique=tech).exists()

    def test_staff_duplicate_name_under_same_gift_returns_400(self):
        """The staff path refuses a reused (gift, name) with the clean 400 the player
        path gives, not a 500 (#4619)."""
        self.client.force_authenticate(user=self.staff_account)
        url = reverse("magic:technique-author")
        payload = self._payload(gift_id=self.staff_gift.id)
        first = self.client.post(url, payload, format="json")
        assert first.status_code == status.HTTP_201_CREATED, first.data
        before = Technique.objects.count()

        second = self.client.post(url, payload, format="json")

        assert second.status_code == status.HTTP_400_BAD_REQUEST, second.data
        assert second.data["detail"] == DuplicateTechniqueName.user_message
        assert Technique.objects.count() == before

    # ------------------------------------------------------------------
    # base CRUD — non-staff must be rejected
    # ------------------------------------------------------------------

    def test_base_create_locked_to_staff_returns_403(self):
        url = reverse("magic:technique-list")
        res = self.client.post(url, {"name": "X"}, format="json")
        assert res.status_code == status.HTTP_403_FORBIDDEN, res.data

    def test_base_create_staff_allowed(self):
        """Staff can still use the base POST if they want raw create."""
        self.client.force_authenticate(user=self.staff_account)
        url = reverse("magic:technique-list")
        payload = {
            "name": "RawStaffTech",
            "gift": self.staff_gift.id,
            "effect_type": self.effect.id,
            "level": 1,
            "intensity": 1,
            "control": 0,
            "anima_cost": 0,
            "action_category": "physical",
            "description": "",
        }
        res = self.client.post(url, payload, format="json")
        # Staff should get through (may be 201 or 400 depending on field validation,
        # but NOT 403)
        assert res.status_code != status.HTTP_403_FORBIDDEN, res.data

    def test_base_create_duplicate_name_returns_400_not_500(self):
        """Raw staff CRUD hits the same (gift, name) constraint; DRF's ModelSerializer
        auto-derives a UniqueTogetherValidator from Technique's UniqueConstraint, so
        this must 400 rather than raise an unhandled IntegrityError (#2486)."""
        self.client.force_authenticate(user=self.staff_account)
        url = reverse("magic:technique-list")
        payload = {
            "name": "RawStaffTechDup",
            "gift": self.staff_gift.id,
            "effect_type": self.effect.id,
            "level": 1,
            "intensity": 1,
            "control": 0,
            "anima_cost": 0,
            "action_category": "physical",
            "description": "",
        }
        first = self.client.post(url, payload, format="json")
        assert first.status_code == status.HTTP_201_CREATED, first.data
        before = Technique.objects.count()
        second = self.client.post(url, payload, format="json")
        assert second.status_code == status.HTTP_400_BAD_REQUEST, second.data
        assert Technique.objects.count() == before

    # ------------------------------------------------------------------
    # Referential validation — clean 400, not 500
    # ------------------------------------------------------------------

    def test_bad_gift_id_returns_400(self):
        url = _player_url(self.sheet, "magic:technique-author")
        res = self.client.post(url, self._payload(gift_id=999999), format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST, res.data

    def test_player_unowned_gift_returns_400(self):
        """A gift the player doesn't own should return 400 (not 500)."""
        other_gift = GiftFactory()  # not granted to cls.sheet
        url = _player_url(self.sheet, "magic:technique-author")
        res = self.client.post(url, self._payload(gift_id=other_gift.id), format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST, res.data

    # ------------------------------------------------------------------
    # Server-resolved policy — client cannot escalate
    # ------------------------------------------------------------------

    def test_non_staff_cannot_escalate_via_context_field(self):
        """A non-staff user passing a context-escalation field in the payload
        should still be treated as PlayerPolicy (enforced)."""
        url = _player_url(self.sheet, "magic:technique-author")
        # Attempt to "escalate" by including a policy field — the server ignores this
        payload = self._payload(intensity=100, control=100)
        payload["policy"] = "staff"  # ignored by server
        res = self.client.post(url, payload, format="json")
        # Must be 400 (player over-budget) not 201 (staff advisory)
        assert res.status_code == status.HTTP_400_BAD_REQUEST, res.data
        assert Technique.objects.count() == 0

    # ------------------------------------------------------------------
    # price endpoint — staff path
    # ------------------------------------------------------------------

    def test_price_staff_path_returns_200(self):
        self.client.force_authenticate(user=self.staff_account)
        url = reverse("magic:technique-price")
        payload = {
            "name": "StaffPriceCheck",
            "description": "",
            "gift_id": self.staff_gift.id,
            "effect_type_id": self.effect.id,
            "action_category": "physical",
            "tier": 1,
            "intensity": 100,
            "control": 100,
            "anima_cost": 0,
        }
        res = self.client.post(url, payload, format="json")
        assert res.status_code == status.HTTP_200_OK, res.data
        assert "within_budget" in res.data
        assert res.data["within_budget"] is False  # over budget
        assert Technique.objects.count() == 0  # dry run, no rows


# =============================================================================
# §9 payload FK validation tests
# =============================================================================


class TechniqueBuilderPayloadFKTests(APITestCase):
    """§9: invalid payload FK id → 400, no rows (not an IntegrityError/500)."""

    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory(username="pk_fk_player")
        cls.character = CharacterFactory(db_key="PKFKChar")
        cls.sheet = CharacterSheetFactory(character=cls.character)
        _link_account_to_sheet(cls.account, cls.character, cls.sheet)

        cls.gift = GiftFactory(creator=cls.sheet)
        CharacterGiftFactory(character=cls.sheet, gift=cls.gift)

        cls.style = TechniqueStyleFactory()
        cls.effect = EffectTypeFactory()

        cls.capability = CapabilityTypeFactory()

    def setUp(self):
        super().setUp()
        self.client.force_authenticate(user=self.account)

    def _base_payload(self, **override):
        body = {
            "name": "Test",
            "description": "",
            "gift_id": self.gift.id,
            "effect_type_id": self.effect.id,
            "action_category": "physical",
            "tier": 1,
            "intensity": 3,
            "control": 2,
            "anima_cost": 2,
        }
        body.update(override)
        return body

    def test_invalid_capability_id_returns_400_no_rows(self):
        """A capability_grants entry with a nonexistent capability_id must yield 400,
        not an IntegrityError/500, and must not create any Technique rows."""
        url = _player_url(self.sheet, "magic:technique-author")
        before = Technique.objects.count()
        payload = self._base_payload(
            capability_grants=[
                {"capability_id": 999999, "base_value": 0, "intensity_multiplier": 0.0}
            ]
        )
        res = self.client.post(url, payload, format="json")
        assert res.status_code == status.HTTP_400_BAD_REQUEST, res.data
        assert Technique.objects.count() == before

    def test_valid_capability_id_succeeds(self):
        """A capability_grants entry with a real capability_id must create the technique."""
        url = _player_url(self.sheet, "magic:technique-author")
        payload = self._base_payload(
            capability_grants=[
                {
                    "capability_id": self.capability.id,
                    "base_value": 1,
                    "intensity_multiplier": 0.0,
                }
            ]
        )
        res = self.client.post(url, payload, format="json")
        assert res.status_code == status.HTTP_201_CREATED, res.data


# =============================================================================
# Consequence-pool catalog choice (#1320)
# =============================================================================


@override_settings(SEED_SAMPLE_CONTENT=True)  # combat offense catalog / Melee Attack gate on #2698
class ConsequencePoolChoiceAPITests(APITestCase):
    """author/price accept an optional consequence_pool_id, validated server-side."""

    @classmethod
    def setUpTestData(cls):
        from world.magic.seeds_cast import ensure_technique_catalog_content

        cls.catalog_templates = ensure_technique_catalog_content()
        cls.account = AccountFactory(is_staff=True)
        cls.gift = GiftFactory()
        cls.style = TechniqueStyleFactory()
        cls.effect_type = EffectTypeFactory()
        get_technique_budget_config()
        TechniqueTierBudget.objects.get_or_create(
            tier=1, defaults={"power_budget": 100, "representative_level": 1, "label": "Tier 1"}
        )

    def setUp(self):
        self.client.force_authenticate(user=self.account)

    def _payload(self, **overrides):
        payload = {
            "name": "Flavored Technique",
            "description": "",
            "gift_id": self.gift.pk,
            "effect_type_id": self.effect_type.pk,
            "action_category": "physical",
            "tier": 1,
            "intensity": 1,
            "control": 1,
            "anima_cost": 1,
        }
        payload.update(overrides)
        return payload

    def test_author_with_catalog_pool_assigns_matching_template(self):
        """A magic catalog pool_id requires a non-physical action_category (#1995)."""
        chosen = self.catalog_templates[0]
        resp = self.client.post(
            "/api/magic/techniques/author/",
            self._payload(action_category="mental", consequence_pool_id=chosen.consequence_pool_id),
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        technique = Technique.objects.get(pk=resp.data["id"])
        self.assertEqual(technique.action_template_id, chosen.pk)

    def test_author_with_combat_catalog_pool_assigns_matching_template(self):
        """A combat catalog pool_id requires the physical action_category (#1995)."""
        from world.combat.seeds_offense import ensure_combat_offense_catalog_content

        combat_templates = ensure_combat_offense_catalog_content()
        chosen = combat_templates[0]
        resp = self.client.post(
            "/api/magic/techniques/author/",
            self._payload(consequence_pool_id=chosen.consequence_pool_id),
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        technique = Technique.objects.get(pk=resp.data["id"])
        self.assertEqual(technique.action_template_id, chosen.pk)

    def test_author_without_pool_choice_uses_category_default(self):
        """No pool choice: a physical technique routes to the combat 'Melee Attack'
        template (#1706); a non-physical technique routes to the magic shared default."""
        from world.magic.seeds_cast import get_standalone_cast_template

        # Physical → combat template.
        resp = self.client.post("/api/magic/techniques/author/", self._payload(), format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        technique = Technique.objects.get(pk=resp.data["id"])
        self.assertEqual(technique.action_template.name, "Melee Attack")

        # Non-physical → magic shared default. Distinct name from the physical
        # technique above (#2474 review fix): both share `self.gift`, and
        # Technique now carries a DB UniqueConstraint on (gift, name) matching
        # its declared natural key — the shared default `_payload()` name would
        # otherwise collide with the technique created above.
        mental_resp = self.client.post(
            "/api/magic/techniques/author/",
            self._payload(name="Flavored Technique (Mental)", action_category="mental"),
            format="json",
        )
        self.assertEqual(mental_resp.status_code, 201, mental_resp.data)
        mental_technique = Technique.objects.get(pk=mental_resp.data["id"])
        self.assertEqual(mental_technique.action_template_id, get_standalone_cast_template().pk)

    def test_author_with_invalid_pool_id_returns_400(self):
        resp = self.client.post(
            "/api/magic/techniques/author/",
            self._payload(consequence_pool_id=999999),
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("consequence_pool_id", resp.data)

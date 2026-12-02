"""Changing an anima ritual's statistic or skill changes what the character rolls (#5222).

The edit is ``PATCH /api/magic/rituals/<id>/``. The anima ritual rolls the character's
own ``CheckType`` (``ensure_character_magic_check_type``), so an edit that only rewrote
the config's ``stat``/``skill`` columns left the roll on the old pair. Only the ritual
rolls that check type: a magic check rolls the Path's stat and skill (#5394).
"""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase, override_settings, tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType, CheckTypeAspect, CheckTypeTrait
from world.magic.exceptions import AnimaCheckChangeError
from world.magic.factories import CharacterAuraFactory, RitualCheckConfigFactory, RitualFactory
from world.magic.models.ritual_check_config import RitualCheckConfig
from world.magic.seeds_checks import ARCANA_ASPECT_NAME
from world.magic.services.anima import change_anima_check, provision_player_anima_ritual
from world.roster.factories import RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.traits.factories import StatTraitFactory
from world.traits.models import TraitType


def _trait_names(check_type: CheckType) -> set[str]:
    return {row.trait.name for row in CheckTypeTrait.objects.filter(check_type=check_type)}


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Arcana Aspect gates on #2698
class AnimaCheckEditApiTests(APITestCase):
    """A player edits their own anima ritual through the real endpoint."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.tenure = RosterTenureFactory(player_data=cls.account.player_data, end_date=None)
        cls.sheet = cls.tenure.roster_entry.character_sheet
        # A finalized character has an aura, which is what lets her see her own ritual.
        CharacterAuraFactory(character=cls.sheet)
        set_selected_entry(cls.account.player_data, cls.tenure.roster_entry)

        cls.old_stat = StatTraitFactory(name="willpower")
        cls.new_stat = StatTraitFactory(name="presence")
        cls.old_skill = SkillFactory(name="Ritualism")
        cls.new_skill = SkillFactory(name="Persuasion")
        cls.magic_skill = MagicSkillFactory(name="Weaving the Weft")

        cls.ritual = provision_player_anima_ritual(
            cls.account,
            cls.sheet,
            cls.tenure.roster_entry,
            ritual_name="Test Anima Ritual",
            stat=cls.old_stat,
            skill=cls.old_skill,
        )
        cls.config = cls.ritual.check_config
        cls.check_type = cls.config.check_type

    def _patch(self, check_config: dict):
        self.client.force_authenticate(user=self.account)
        return self.client.patch(
            reverse("magic:ritual-detail", kwargs={"pk": self.ritual.pk}),
            {"check_config": check_config},
            format="json",
        )

    @tag("regression")
    def test_new_stat_and_skill_replace_the_old_ones_on_the_roll(self) -> None:
        self.assertEqual(_trait_names(self.check_type), {"willpower", "Ritualism"})

        resp = self._patch({"stat_id": self.new_stat.pk, "skill_id": self.new_skill.pk})

        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.json())
        config = RitualCheckConfig.objects.get(pk=self.config.pk)
        self.assertEqual((config.stat_id, config.skill_id), (self.new_stat.pk, self.new_skill.pk))
        # The roll's check type is the same row, now naming the new pair and not the old.
        self.assertEqual(config.check_type_id, self.check_type.pk)
        self.assertEqual(_trait_names(self.check_type), {"presence", "Persuasion"})
        for row in CheckTypeTrait.objects.filter(check_type=self.check_type):
            self.assertEqual(row.weight, Decimal("1.00"))
        self.assertTrue(
            CheckTypeAspect.objects.filter(
                check_type=self.check_type, aspect__name=ARCANA_ASPECT_NAME
            ).exists()
        )

    @tag("regression")
    def test_changing_only_the_skill_keeps_the_stat(self) -> None:
        resp = self._patch({"skill_id": self.new_skill.pk})

        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.json())
        self.assertEqual(_trait_names(self.check_type), {"willpower", "Persuasion"})

    @tag("regression")
    def test_a_magic_skill_is_refused_and_nothing_changes(self) -> None:
        resp = self._patch({"skill_id": self.magic_skill.pk})

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("skill_id", resp.json()["check_config"])
        config = RitualCheckConfig.objects.get(pk=self.config.pk)
        self.assertEqual(config.skill_id, self.old_skill.pk)
        self.assertEqual(_trait_names(self.check_type), {"willpower", "Ritualism"})

    @tag("regression")
    def test_a_refused_patch_leaves_the_cached_ritual_as_stored(self) -> None:
        """A rename sent with a Magic skill is refused whole, and the identity-mapped
        ritual keeps its stored name: nothing is written onto it before the refusal."""
        from world.magic.models.rituals import Ritual

        stored_name = self.ritual.name
        self.client.force_authenticate(user=self.account)
        resp = self.client.patch(
            reverse("magic:ritual-detail", kwargs={"pk": self.ritual.pk}),
            {"name": "A New Name", "check_config": {"skill_id": self.magic_skill.pk}},
            format="json",
        )

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Ritual.objects.get(pk=self.ritual.pk).name, stored_name)
        self.assertEqual(self.ritual.name, stored_name)

    def test_a_skill_in_the_stat_slot_is_refused(self) -> None:
        resp = self._patch({"stat_id": self.new_skill.pk})

        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("stat_id", resp.json()["check_config"])
        self.assertEqual(_trait_names(self.check_type), {"willpower", "Ritualism"})

    @tag("regression")
    def test_check_type_id_is_ignored(self) -> None:
        """A player cannot point the ritual at another check type: the field is dropped."""
        other = CheckTypeFactory(name="Some Other Check")

        resp = self._patch({"check_type_id": other.pk, "target_difficulty_level": 2})

        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.json())
        config = RitualCheckConfig.objects.get(pk=self.config.pk)
        self.assertEqual(config.check_type_id, self.check_type.pk)
        self.assertEqual(config.target_difficulty_level, 2)

    def test_other_checks_keep_their_trait_rows(self) -> None:
        """Only the character's own check type loses rows: a shared one never does."""
        shared = CheckTypeFactory(name="Shared Willpower Check")
        CheckTypeTrait.objects.create(check_type=shared, trait=self.old_stat)
        CheckTypeTrait.objects.create(check_type=shared, trait=self.old_skill)

        resp = self._patch({"stat_id": self.new_stat.pk, "skill_id": self.new_skill.pk})

        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.json())
        self.assertEqual(_trait_names(shared), {"willpower", "Ritualism"})


@override_settings(SEED_SAMPLE_CONTENT=True)
class ChangeAnimaCheckServiceTests(TestCase):
    """``change_anima_check`` on its own, including a ritual staff authored."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.old_stat = StatTraitFactory(name="willpower")
        cls.new_stat = StatTraitFactory(name="presence")
        cls.old_skill = SkillFactory(name="Ritualism")
        cls.new_skill = SkillFactory(name="Persuasion")
        cls.magic_skill = MagicSkillFactory(name="Weaving the Weft")

    def test_a_shared_check_type_is_left_alone(self) -> None:
        """A staff-made ritual's config changes; its shared check type does not."""
        shared = CheckTypeFactory(name="Staff Ritual Check")
        CheckTypeTrait.objects.create(check_type=shared, trait=self.old_stat)
        ritual = RitualFactory(name="Staff Rite")
        config = RitualCheckConfigFactory(
            ritual=ritual, stat=self.old_stat, skill=self.old_skill, check_type=shared
        )

        change_anima_check(config, stat=self.new_stat, skill=self.new_skill)

        config.refresh_from_db()
        self.assertEqual((config.stat_id, config.skill_id), (self.new_stat.pk, self.new_skill.pk))
        self.assertEqual(config.check_type_id, shared.pk)
        self.assertEqual(_trait_names(shared), {"willpower"})
        self.assertFalse(CheckType.objects.filter(owner_sheet__isnull=False).exists())

    def test_a_magic_skill_raises_the_typed_error(self) -> None:
        config = RitualCheckConfigFactory(
            ritual=RitualFactory(name="Some Rite"), stat=self.old_stat, skill=self.old_skill
        )

        with self.assertRaises(AnimaCheckChangeError) as caught:
            change_anima_check(config, skill=self.magic_skill)

        self.assertEqual(caught.exception.field, "skill_id")
        config.refresh_from_db()
        self.assertEqual(config.skill_id, self.old_skill.pk)

    def test_a_non_stat_trait_raises_the_typed_error(self) -> None:
        config = RitualCheckConfigFactory(
            ritual=RitualFactory(name="Another Rite"), stat=self.old_stat, skill=self.old_skill
        )

        with self.assertRaises(AnimaCheckChangeError) as caught:
            change_anima_check(config, stat=self.new_skill)

        self.assertEqual(caught.exception.field, "stat_id")
        self.assertEqual(self.new_skill.trait_type, TraitType.SKILL)

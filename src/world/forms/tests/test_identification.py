"""Identification check seed + difficulty service (#1107 slice 5, Apostate's ruling).

The difficulty table and what one stored roll tells are in
``integration_tests/fuzz/test_identity_under_a_mask_properties.py``; here are the seeded check,
the kit form worn as a mask, and what a player may not be able to tell apart.
"""

from django.test import TestCase, override_settings, tag

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.models import CheckType, CheckTypeTrait
from world.checks.test_helpers import force_check_outcome
from world.forms.constants import IDENTIFICATION_CHECK_TYPE_NAME
from world.forms.factories import CharacterFormFactory
from world.forms.models import ConcealmentLevel, DisguiseKind, FormType
from world.forms.services import apply_disguise
from world.forms.services.identification import (
    attempt_identification,
    identification_difficulty,
)
from world.forms.services.study import study_person
from world.forms.types import IdentificationOutcome
from world.npc_services.factories import FunctionaryFactory, NPCRoleFactory
from world.scenes.models import PersonaDiscovery
from world.scenes.services import create_mask
from world.seeds.checks import seed_check_resolution_tables
from world.seeds.investigation_checks import (
    ensure_identification_check,
    seed_investigation_check_content,
)
from world.skills.models import Skill
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.traits.models import Trait, TraitType


@override_settings(SEED_SAMPLE_CONTENT=True)  # seed_investigation_check_content gates on #2698
class IdentificationCheckSeedTests(TestCase):
    """The seeded ``CheckType`` — intellect + Investigation (Decision 1)."""

    @classmethod
    def setUpTestData(cls):
        seed_check_resolution_tables()
        seed_investigation_check_content()

    def test_seeds_identification_check_as_intellect_plus_investigation(self):
        check = CheckType.objects.get(name=IDENTIFICATION_CHECK_TYPE_NAME)
        trait_names = set(
            CheckTypeTrait.objects.filter(check_type=check).values_list("trait__name", flat=True)
        )
        self.assertEqual(trait_names, {"intellect", "Investigation"})
        self.assertEqual(Trait.objects.get(name="intellect").trait_type, TraitType.STAT)
        self.assertEqual(Trait.objects.get(name="Investigation").trait_type, TraitType.SKILL)

    def test_distinct_from_search_stat_pairing(self):
        # Search is perception + Investigation (#1705); Identification is intellect +
        # Investigation — same skill, deliberately different stat (Decision 1).
        search = CheckType.objects.get(name="Search")
        search_stats = set(
            CheckTypeTrait.objects.filter(check_type=search).values_list("trait__name", flat=True)
        )
        self.assertIn("perception", search_stats)
        identification = CheckType.objects.get(name=IDENTIFICATION_CHECK_TYPE_NAME)
        identification_stats = set(
            CheckTypeTrait.objects.filter(check_type=identification).values_list(
                "trait__name", flat=True
            )
        )
        self.assertNotIn("perception", identification_stats)

    def test_shares_investigation_skill_row_with_search(self):
        skill = Skill.objects.get(name="Investigation")
        composed_types = set(
            CheckTypeTrait.objects.filter(trait=skill).values_list("check_type__name", flat=True)
        )
        self.assertEqual(composed_types, {"Search", IDENTIFICATION_CHECK_TYPE_NAME})

    def test_idempotent(self):
        ensure_identification_check()
        ensure_identification_check()
        check = CheckType.objects.get(name=IDENTIFICATION_CHECK_TYPE_NAME)
        self.assertEqual(CheckTypeTrait.objects.filter(check_type=check).count(), 2)


class IdentificationDifficultyTests(TestCase):
    """``identification_difficulty`` for a kit form worn as a mask."""

    @classmethod
    def setUpTestData(cls):
        ensure_level_ladder()
        cls.viewer_character = CharacterFactory()
        cls.viewer_sheet = CharacterSheetFactory(character=cls.viewer_character)
        cls.target_character = CharacterFactory()
        cls.target_sheet = CharacterSheetFactory(character=cls.target_character)

    # --- kit-quality bonus (#2249): a kit-crafted disguise raises the baseline ---

    def _kit_tier(self, kit_multiplier: float):
        from world.items.models import QualityTier

        return QualityTier.objects.create(
            name=f"Kit Tier {kit_multiplier}",
            color_hex="#123456",
            numeric_min=0,
            numeric_max=100,
            stat_multiplier=kit_multiplier,
            sort_order=99,
        )

    @tag("regression")
    def test_kit_form_applied_as_a_mask_keeps_quality_bonus(self):
        """Regression for #5403. A kit form laid on by ``create_mask`` kept no kit quality bonus.

        The bonus was read from a column only ``use_item`` stamped; it now reads the kit off
        the overlay form, so every way of putting the form on carries it.
        """
        from world.items.factories import ItemInstanceFactory

        kit = ItemInstanceFactory(quality_tier=self._kit_tier(2.0))
        disguise = CharacterFormFactory(
            character=self.target_sheet, form_type=FormType.DISGUISE, kit_instance=kit
        )
        create_mask(self.target_sheet, name="Narrated Mask", disguise_form=disguise)
        odds = identification_difficulty(self.viewer_sheet, self.target_character)
        self.assertGreater(odds.kit_quality_bonus, 0)


@override_settings(SEED_SAMPLE_CONTENT=True)  # seed_investigation_check_content gates on #2698
class AttemptIdentificationTests(TestCase):
    """``attempt_identification`` — the roll + ``PersonaDiscovery``-write orchestrator (Task 2).

    ``target_character`` wears a mask (a TEMPORARY fake-name persona) in ``setUpTestData`` so
    every test has a distinct presented/true persona pair to link. Rolls are forced
    via ``force_check_outcome`` rather than depending on trait values / dice.
    """

    @classmethod
    def setUpTestData(cls):
        seed_check_resolution_tables()
        seed_investigation_check_content()
        cls.viewer_character = CharacterFactory()
        cls.viewer_sheet = CharacterSheetFactory(character=cls.viewer_character)
        cls.target_character = CharacterFactory()
        cls.target_sheet = CharacterSheetFactory(character=cls.target_character)
        cls.mask = create_mask(cls.target_sheet, name="Nobody in Particular")

    def _magical_full_target(self):
        """A fresh, unrelated target wearing a magical FULL disguise — the auto-fail band
        against a total stranger (mirrors ``IdentificationDifficultyTests``'s equivalent)."""
        target_sheet = CharacterSheetFactory()
        target = target_sheet.character
        disguise = CharacterFormFactory(character=target_sheet, form_type=FormType.DISGUISE)
        apply_disguise(
            target, disguise, kind=DisguiseKind.MAGICAL, concealment_level=ConcealmentLevel.FULL
        )
        return target

    # --- AUTO_FAIL short-circuits before rolling -------------------------------------------------

    def test_auto_fail_short_circuits(self):
        magical_target = self._magical_full_target()
        result = attempt_identification(self.viewer_character, magical_target)
        self.assertEqual(result.outcome, IdentificationOutcome.AUTO_FAIL)
        self.assertFalse(PersonaDiscovery.objects.exists())

    @tag("regression")
    def test_a_false_name_answers_as_a_true_one(self):
        """Regression for #5618.

        The web client shows a failure flag as an error, which told the player the name was
        false.
        """
        role = NPCRoleFactory(name="Gate Clerk")
        functionary = FunctionaryFactory(role=role, name_override="Old Marta")
        botch = CheckOutcomeFactory(name="Identification Test Botch", success_level=-2)
        with force_check_outcome(botch):
            answer = study_person(self.viewer_sheet, self.target_sheet, purpose="identity")
        self.assertEqual(answer.message, f"That is {functionary.display_name}.")
        self.assertTrue(answer.success)

    # --- oracle rule: FAILURE and AUTO_FAIL are player-indistinguishable -------------------------

    def test_failure_and_auto_fail_share_identical_player_message(self):
        magical_target = self._magical_full_target()
        auto_fail_result = attempt_identification(self.viewer_character, magical_target)

        failure = CheckOutcomeFactory(name="Identification Test Failure Msg", success_level=-1)
        with force_check_outcome(failure):
            failure_result = attempt_identification(self.viewer_character, self.target_character)

        self.assertEqual(auto_fail_result.outcome, IdentificationOutcome.AUTO_FAIL)
        self.assertEqual(failure_result.outcome, IdentificationOutcome.FAILURE)
        self.assertEqual(auto_fail_result.player_message, failure_result.player_message)
        self.assertTrue(auto_fail_result.player_message)

    # --- ruling 1b (#1107 Task 3 review): overlay-only degenerate pair short-circuits ------------

    def test_overlay_only_degenerate_pair_short_circuits_before_rolling(self):
        # apply_disguise alone (no create_mask) never swaps active_persona_for_sheet, so
        # presented == true even though identification_difficulty computes a rollable baseline
        # from the overlay (MUNDANE/DESCRIPTOR — well under the auto-fail band, so this is NOT
        # the AUTO_FAIL short-circuit). Forced to a SUCCESS-level outcome to prove the guard wins
        # BEFORE any roll happens: if it reached perform_check, a forced success would hit the
        # (pre-fix) SUCCESS path and mint a no-op PersonaDiscovery.
        target_sheet = CharacterSheetFactory()
        target = target_sheet.character
        disguise = CharacterFormFactory(character=target_sheet, form_type=FormType.DISGUISE)
        apply_disguise(
            target,
            disguise,
            kind=DisguiseKind.MUNDANE,
            concealment_level=ConcealmentLevel.DESCRIPTOR,
        )
        success = CheckOutcomeFactory(
            name="Identification Test Overlay Degenerate", success_level=2
        )
        with force_check_outcome(success):
            result = attempt_identification(self.viewer_character, target)

        self.assertEqual(result.outcome, IdentificationOutcome.FAILURE)
        self.assertIsNone(result.persona_discovery)
        self.assertEqual(result.revealed_name, "")
        self.assertFalse(PersonaDiscovery.objects.exists())

        # No success message leaks through — it's the same oracle-rule FAILURE/AUTO_FAIL string.
        auto_fail = attempt_identification(self.viewer_character, self._magical_full_target())
        self.assertEqual(result.player_message, auto_fail.player_message)

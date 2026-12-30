"""Tests for provision_species_gifts service (#1580).

SQLite-safe tests: gift, thread, subspecies-inheritance, idempotent, no-species,
resonance-fallback.

@tag("postgres") tests: drawback condition — apply_condition goes through
_build_bulk_context which uses DISTINCT ON (PG-only). CI PG shard covers these.
"""

from django.test import TestCase, tag

from world.character_creation.factories import CharacterDraftFactory, single_resonance_weights
from world.character_creation.services import (
    _finalize_gift_and_techniques,
    finalize_magic_data,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.constants import AcquisitionOrigin, GiftKind, TargetKind
from world.magic.factories import (
    GiftFactory,
    ResonanceFactory,
    TechniqueFactory,
    TraditionFactory,
    ensure_canonical_affinities,
    primal_resonance,
)
from world.magic.models import Thread
from world.magic.models.gifts import CharacterGift
from world.magic.models.techniques import CharacterTechnique
from world.species.factories import SpeciesFactory, SpeciesGiftGrantFactory
from world.species.services import provision_species_gifts


class ProvisionSpeciesGiftsFinalizeIntegrationTest(TestCase):
    """Integration: finalize_magic_data wires provision_species_gifts (SQLite-safe)."""

    @classmethod
    def setUpTestData(cls):
        ensure_canonical_affinities()
        cls.resonance = primal_resonance()
        cls.minor_gift = GiftFactory(name="Test Elven Sight", kind=GiftKind.MINOR)
        cls.minor_gift.resonances.add(cls.resonance)
        cls.minor_technique = TechniqueFactory(
            gift=cls.minor_gift, name="Test Elven Sight Technique"
        )
        cls.major_gift = GiftFactory(name="Test Major Gift", kind=GiftKind.MAJOR)
        cls.major_gift.resonances.add(cls.resonance)
        cls.species = SpeciesFactory(name="TestFinalizeElven")
        SpeciesGiftGrantFactory(species=cls.species, gift=cls.minor_gift, drawback_condition=None)
        cls.tradition = TraditionFactory()

    def test_finalize_grants_minor_gift_at_cg_resonance(self):
        """finalize_magic_data provisions species Minor Gift at the CG-chosen resonance."""
        sheet = CharacterSheetFactory(species=self.species)
        draft = CharacterDraftFactory(
            selected_tradition=self.tradition,
            draft_data={
                "gift_resonance_weights": single_resonance_weights(self.resonance),
            },
        )
        finalize_magic_data(draft, sheet)
        self.assertTrue(
            CharacterGift.objects.filter(character=sheet, gift=self.minor_gift).exists(),
            "finalize_magic_data should provision the species Minor Gift",
        )
        thread = Thread.objects.filter(
            owner=sheet,
            target_kind=TargetKind.GIFT,
            target_gift=self.minor_gift,
        ).first()
        self.assertIsNotNone(thread, "Latent GIFT thread for species gift should be created")
        self.assertEqual(
            thread.resonance,
            self.resonance,
            "Species gift thread should use the CG-chosen resonance",
        )

    def test_finalize_links_selected_species_technique_with_species_origin(self):
        """A selected Minor-Gift technique is linked and provenance is preserved."""
        sheet = CharacterSheetFactory(species=self.species)
        draft = CharacterDraftFactory(
            selected_tradition=self.tradition,
            selected_species=self.species,
            draft_data={
                "selected_gift_id": self.major_gift.id,
                "selected_technique_ids": [self.minor_technique.id],
                "gift_resonance_weights": single_resonance_weights(self.resonance),
            },
        )

        _finalize_gift_and_techniques(draft, sheet)
        _finalize_gift_and_techniques(draft, sheet)

        links = CharacterTechnique.objects.filter(character=sheet, technique=self.minor_technique)
        self.assertEqual(links.count(), 1)
        self.assertEqual(links.get().origin, AcquisitionOrigin.SPECIES_GRANT)


@tag("postgres")
class ProvisionSpeciesGiftsDrawbackTest(TestCase):
    """Drawback condition tests. PG-only: apply_condition uses DISTINCT ON via _build_bulk_context.

    Run on CI's postgres shard. Do NOT run on the SQLite fast tier.
    """

    @classmethod
    def setUpTestData(cls):
        from world.conditions.factories import ConditionTemplateFactory

        cls.drawback = ConditionTemplateFactory(name="Test Sunlight Vulnerability")
        cls.resonance = ResonanceFactory()
        cls.minor_gift = GiftFactory(name="Test Vampiric Gift", kind=GiftKind.MINOR)
        cls.minor_gift.resonances.add(cls.resonance)
        cls.species = SpeciesFactory(name="TestVampireDrawback")
        SpeciesGiftGrantFactory(
            species=cls.species, gift=cls.minor_gift, drawback_condition=cls.drawback
        )

    def test_drawback_applied_when_set(self):
        """A grant with drawback_condition applies a ConditionInstance to the character."""
        from world.conditions.models import ConditionInstance

        sheet = CharacterSheetFactory(species=self.species)
        provision_species_gifts(sheet, resonances=[self.resonance])

        self.assertTrue(
            ConditionInstance.objects.filter(
                target=sheet.character,
                condition=self.drawback,
            ).exists(),
            "Drawback condition should be applied to the character when the grant has one",
        )

    def test_drawback_idempotent_for_stackable_template(self):
        """Re-calling provision_species_gifts does not stack a stackable drawback condition.

        Guard: only apply when no active ConditionInstance (resolved_at__isnull=True) already
        exists for (target, condition). Without the guard a stackable template would increment
        stacks on every finalize call.
        """
        from world.conditions.factories import ConditionTemplateFactory
        from world.conditions.models import ConditionInstance

        stackable_drawback = ConditionTemplateFactory(
            name="Test Stackable Species Drawback",
            max_stacks=5,
        )
        resonance = ResonanceFactory()
        minor_gift = GiftFactory(name="Test Gift With Stackable Drawback", kind=GiftKind.MINOR)
        minor_gift.resonances.add(resonance)
        species = SpeciesFactory(name="TestStackableDrawbackSpecies")
        SpeciesGiftGrantFactory(
            species=species, gift=minor_gift, drawback_condition=stackable_drawback
        )
        sheet = CharacterSheetFactory(species=species)

        provision_species_gifts(sheet, resonances=[resonance])
        provision_species_gifts(sheet, resonances=[resonance])

        instances = ConditionInstance.objects.filter(
            target=sheet.character,
            condition=stackable_drawback,
            resolved_at__isnull=True,
        )
        self.assertEqual(instances.count(), 1, "Guard must prevent a second ConditionInstance")
        self.assertEqual(
            instances.first().stacks,
            1,
            "Guard must prevent stacks from incrementing on re-finalize",
        )


@tag("postgres")
class ProvisionSpeciesGiftsBenefitTest(TestCase):
    """Benefit condition tests. PG-only: apply_condition uses DISTINCT ON via
    _build_bulk_context. Run on CI's postgres shard. Do NOT run on SQLite fast tier.
    """

    @classmethod
    def setUpTestData(cls):
        from world.conditions.factories import ConditionTemplateFactory

        cls.benefit = ConditionTemplateFactory(name="Test Vampiric Will")
        cls.resonance = ResonanceFactory()
        cls.minor_gift = GiftFactory(name="Test Vampiric Benefit Gift", kind=GiftKind.MINOR)
        cls.minor_gift.resonances.add(cls.resonance)
        cls.species = SpeciesFactory(name="TestVampireBenefit")
        SpeciesGiftGrantFactory(
            species=cls.species, gift=cls.minor_gift, benefit_condition=cls.benefit
        )

    def test_benefit_applied_when_set(self):
        """A grant with benefit_condition applies a ConditionInstance to the character."""
        from world.conditions.models import ConditionInstance

        sheet = CharacterSheetFactory(species=self.species)
        provision_species_gifts(sheet, resonances=[self.resonance])

        self.assertTrue(
            ConditionInstance.objects.filter(
                target=sheet.character,
                condition=self.benefit,
            ).exists(),
            "Benefit condition should be applied to the character when the grant has one",
        )

    def test_benefit_idempotent_for_stackable_template(self):
        """Re-calling provision_species_gifts does not stack a stackable benefit condition."""
        from world.conditions.factories import ConditionTemplateFactory
        from world.conditions.models import ConditionInstance

        stackable_benefit = ConditionTemplateFactory(
            name="Test Stackable Species Benefit",
            max_stacks=5,
        )
        resonance = ResonanceFactory()
        minor_gift = GiftFactory(name="Test Gift With Stackable Benefit", kind=GiftKind.MINOR)
        minor_gift.resonances.add(resonance)
        species = SpeciesFactory(name="TestStackableBenefitSpecies")
        SpeciesGiftGrantFactory(
            species=species, gift=minor_gift, benefit_condition=stackable_benefit
        )
        sheet = CharacterSheetFactory(species=species)

        provision_species_gifts(sheet, resonances=[resonance])
        provision_species_gifts(sheet, resonances=[resonance])

        instances = ConditionInstance.objects.filter(
            target=sheet.character,
            condition=stackable_benefit,
            resolved_at__isnull=True,
        )
        self.assertEqual(instances.count(), 1, "Guard must prevent a second ConditionInstance")
        self.assertEqual(
            instances.first().stacks,
            1,
            "Guard must prevent stacks from incrementing on re-finalize",
        )

    def test_benefit_condition_check_modifier_reaches_modifier_seam(self):
        """The species benefit condition's ConditionCheckModifier is picked up by
        get_check_modifier for the resist check type — no mocking, proves the
        existing modifier seam (condition_contributions) does the work for free.
        """
        from world.checks.factories import CheckTypeFactory
        from world.conditions.factories import (
            ConditionCheckModifierFactory,
            ConditionTemplateFactory,
        )
        from world.conditions.services import get_check_modifier

        resist_check = CheckTypeFactory()
        benefit_with_modifier = ConditionTemplateFactory(name="Test Resolute Will")
        ConditionCheckModifierFactory(
            condition=benefit_with_modifier,
            check_type=resist_check,
            modifier_value=1000,
        )
        resonance = ResonanceFactory()
        minor_gift = GiftFactory(name="Test Gift With Check Modifier Benefit", kind=GiftKind.MINOR)
        minor_gift.resonances.add(resonance)
        species = SpeciesFactory(name="TestResoluteWillSpecies")
        SpeciesGiftGrantFactory(
            species=species, gift=minor_gift, benefit_condition=benefit_with_modifier
        )
        sheet = CharacterSheetFactory(species=species)

        provision_species_gifts(sheet, resonances=[resonance])

        result = get_check_modifier(sheet, resist_check)
        self.assertEqual(
            result.total_modifier,
            800,  # a hundred ranks of 8 points
            "Species benefit condition's ConditionCheckModifier should reach "
            "get_check_modifier for the resist check type",
        )

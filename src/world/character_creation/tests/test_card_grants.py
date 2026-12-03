"""The grant sidecars' own rules (#4852, slice 6 of #4813): the refusals and the Path reading.

The journeys (``integration_tests.test_card_grants_journeys``) walk the asks, the answers
and finalize through the real seams; these cover what a journey cannot reach.
"""

from django.core.exceptions import ValidationError
from django.test import TestCase

from world.character_creation.offers import strongest_path_aspect
from world.classes.factories import (
    AspectFactory,
    DistinctionPathAspectGrantFactory,
    PathAspectFactory,
    PathFactory,
)
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.mechanics.bonuses import bonus_groups_for_sheet
from world.mechanics.models import CharacterModifier, ModifierSource
from world.mechanics.services import ensure_aspect_target, get_modifier_breakdown
from world.secrets.factories import SecretFactory
from world.societies.factories import (
    DistinctionOrganizationGrantFactory,
    DistinctionPrestigeGrantFactory,
    OrganizationFactory,
)
from world.societies.membership_services import base_rank_for_organization


class GrantSidecarRulesTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.card = DistinctionFactory(name="Renowned")
        cls.lodge = OrganizationFactory(name="The Honor Lodge")
        cls.other = OrganizationFactory(name="The Other Lodge")

    def test_a_prestige_grant_and_a_path_aspect_grant_are_never_zero(self) -> None:
        with self.assertRaises(ValidationError):
            DistinctionPrestigeGrantFactory.build(distinction=self.card, amount=0).full_clean()
        DistinctionPrestigeGrantFactory.build(distinction=self.card, amount=-300).full_clean()
        with self.assertRaises(ValidationError):
            DistinctionPathAspectGrantFactory.build(distinction=self.card, value=0).full_clean()

    def test_an_organization_grant_rank_belongs_to_its_organization(self) -> None:
        rank = base_rank_for_organization(self.other)
        with self.assertRaises(ValidationError):
            DistinctionOrganizationGrantFactory.build(
                distinction=self.card, organization=None, rank=rank
            ).full_clean()
        with self.assertRaises(ValidationError):
            DistinctionOrganizationGrantFactory.build(
                distinction=self.card, organization=self.lodge, rank=rank
            ).full_clean()
        DistinctionOrganizationGrantFactory.build(
            distinction=self.card, organization=self.other, rank=rank
        ).full_clean()


class PathAspectGrantCountsTest(TestCase):
    """The row finalize writes for a path aspect grant counts (#5316); an orphan does not.

    Finalize writes Capable Mentor's bonus with a source that names the pick and no effect
    template, the same shape a card row has after its effect is deleted (#909). Only the
    card that carries a path aspect grant makes that shape count.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.warfare = AspectFactory(name="Counts Warfare")
        cls.target = ensure_aspect_target(cls.warfare)
        cls.mentor = DistinctionFactory(name="Counts Mentor")
        DistinctionPathAspectGrantFactory(distinction=cls.mentor, value=5)
        cls.other_card = DistinctionFactory(name="Counts Orphan")

    def _row_from(self, card) -> CharacterModifier:
        pick = CharacterDistinctionFactory(distinction=card)
        return CharacterModifier.objects.create(
            character=pick.character,
            target=self.target,
            value=5,
            source=ModifierSource.objects.create(character_distinction=pick),
        )

    def test_a_path_aspect_grant_row_counts_with_its_card_named(self) -> None:
        row = self._row_from(self.mentor)
        breakdown = get_modifier_breakdown(row.character, self.target)
        self.assertEqual(breakdown.total, 5)
        self.assertEqual(
            [(source.source_name, source.final_value) for source in breakdown.sources],
            [("Distinction: Counts Mentor", 5)],
        )
        band = [
            (source.label, source.value)
            for group in bonus_groups_for_sheet(row.character, privileged=True)
            for band_row in group.rows
            for source in band_row.sources
        ]
        self.assertIn(("Counts Mentor", 5), band)

    def test_a_secret_cards_line_reaches_only_the_owner_and_staff(self) -> None:
        row = self._row_from(self.mentor)
        pick = row.source.character_distinction
        pick.secret = SecretFactory(subject_sheet=row.character)
        pick.save()
        (stranger_row,) = [
            band_row
            for group in bonus_groups_for_sheet(row.character, privileged=False)
            for band_row in group.rows
        ]
        self.assertEqual(stranger_row.total, 5)
        self.assertEqual(stranger_row.sources, ())

    def test_an_orphaned_card_row_still_counts_for_nothing(self) -> None:
        row = self._row_from(self.other_card)
        self.assertEqual(get_modifier_breakdown(row.character, self.target).total, 0)


class StrongestPathAspectTest(TestCase):
    def test_the_heaviest_aspect_wins_and_a_tie_goes_by_name(self) -> None:
        path = PathFactory(name="Path of Steel")
        PathAspectFactory(character_path=path, aspect=AspectFactory(name="Warfare"), weight=2)
        PathAspectFactory(character_path=path, aspect=AspectFactory(name="Martial"), weight=1)
        self.assertEqual(strongest_path_aspect(path).name, "Warfare")
        tied = PathFactory(name="Path of Two")
        PathAspectFactory(character_path=tied, aspect=AspectFactory(name="Shadow"), weight=1)
        PathAspectFactory(character_path=tied, aspect=AspectFactory(name="Arcana"), weight=1)
        self.assertEqual(strongest_path_aspect(tied).name, "Arcana")
        self.assertIsNone(strongest_path_aspect(None))
        self.assertIsNone(strongest_path_aspect(PathFactory(name="Path of None")))

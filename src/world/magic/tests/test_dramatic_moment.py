from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.constants import GainSource
from world.magic.exceptions import DramaticMomentCapExceeded
from world.magic.factories import (
    CharacterResonanceFactory,
    DramaticMomentTagFactory,
    DramaticMomentTypeFactory,
    ResonanceFactory,
    ensure_canonical_affinities,
)
from world.magic.models import CharacterResonance, ResonanceGrant
from world.magic.models.dramatic_moment import DramaticMomentTag
from world.magic.services.gain import create_dramatic_moment_tag
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.services import set_active_persona
from world.societies.models import PhilosophicalArchetype


class DramaticMomentTypeModelTest(TestCase):
    def test_create(self):
        dmt = DramaticMomentTypeFactory(label="Grand Entrance", resonance_amount=15)
        self.assertEqual(dmt.label, "Grand Entrance")
        self.assertEqual(dmt.resonance_amount, 15)
        self.assertIsNotNone(dmt.resonance_id)

    def test_str(self):
        dmt = DramaticMomentTypeFactory(label="Grand Entrance")
        self.assertEqual(str(dmt), "Grand Entrance")


class DramaticMomentTagModelTest(TestCase):
    def test_create(self):
        tag = DramaticMomentTagFactory()
        self.assertIsInstance(tag, DramaticMomentTag)
        self.assertIsNotNone(tag.moment_type_id)
        self.assertIsNotNone(tag.character_sheet_id)
        self.assertIsNotNone(tag.tagged_by_id)
        self.assertIsNotNone(tag.tagged_at)

    def test_str(self):
        tag = DramaticMomentTagFactory()
        self.assertIn("DramaticMomentTag", str(tag))

    def test_tag_can_anchor_to_interaction(self):
        from world.scenes.factories import InteractionFactory, SceneFactory

        scene = SceneFactory()
        interaction = InteractionFactory(scene=scene)
        tag = DramaticMomentTagFactory(
            scene=scene,
            interaction=interaction,
            interaction_timestamp=interaction.timestamp,
        )
        self.assertEqual(tag.interaction_id, interaction.id)
        self.assertEqual(tag.interaction_timestamp, interaction.timestamp)
        # Back-relation resolves.
        self.assertIn(tag, list(interaction.dramatic_moment_tags.all()))


class CreateDramaticMomentTagServiceTest(TestCase):
    def setUp(self):
        self.sheet = CharacterSheetFactory()
        self.resonance = ResonanceFactory(affinity=ensure_canonical_affinities()[1])
        CharacterResonanceFactory(
            character_sheet=self.sheet,
            resonance=self.resonance,
            balance=0,
            lifetime_earned=0,
        )
        self.moment_type = DramaticMomentTypeFactory(
            resonance=self.resonance,
            resonance_amount=15,
        )
        self.tagger = AccountFactory()

    def test_creates_dramatic_moment_tag(self):
        tag = create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=None,
        )
        self.assertIsInstance(tag, DramaticMomentTag)
        self.assertEqual(tag.character_sheet, self.sheet)
        self.assertEqual(tag.moment_type, self.moment_type)
        self.assertEqual(tag.tagged_by, self.tagger)

    def test_grants_resonance_from_moment_type(self):
        create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=None,
        )
        cr = CharacterResonance.objects.get(character_sheet=self.sheet, resonance=self.resonance)
        self.assertEqual(cr.balance, 15)

    def test_writes_grant_ledger_row(self):
        create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=None,
        )
        grant = ResonanceGrant.objects.get(source=GainSource.DRAMATIC_MOMENT)
        self.assertEqual(grant.amount, 15)

    def test_fires_renown_award_when_persona_exists(self):
        # CharacterSheetFactory creates a PRIMARY persona via post_generation,
        # so fire_renown_award should be called once.
        with patch("world.societies.renown.fire_renown_award") as mock_award:
            create_dramatic_moment_tag(
                character_sheet=self.sheet,
                moment_type=self.moment_type,
                tagged_by=self.tagger,
                scene=None,
            )
            mock_award.assert_called_once()

    def test_unclaimed_resonance_still_tags_but_skips_the_grant(self):
        """An unclaimed resonance no longer REFUSES the tag (ruled 2026-08-04).

        The resonance a moment grants is resolved, not dictated: the type's own
        resonance is only a fallback override, and a moment is still worth
        recognising when none resolves. So the tag is created and the renown
        award fires; only the resonance grant is skipped.

        This used to raise, which is how the single authored moment type
        ("Grand Entrance", naming the invented "Fervor") became un-awardable to
        every character in the game.
        """
        from world.magic.models.aura import CharacterResonance

        other_resonance = ResonanceFactory()
        other_type = DramaticMomentTypeFactory(resonance=other_resonance)

        tag = create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=other_type,
            tagged_by=self.tagger,
            scene=None,
        )

        self.assertIsNotNone(tag.pk)
        self.assertEqual(tag.moment_type, other_type)
        # No grant, because the character never claimed that resonance.
        self.assertFalse(
            CharacterResonance.objects.filter(
                character_sheet=self.sheet, resonance=other_resonance
            ).exists()
        )

    def test_falls_back_to_the_anima_ritual_resonance(self):
        """With nothing else to go on, the moment grants their 'main' resonance.

        Exercises the fallback directly (no gift/technique candidate at all) —
        the anima ritual resonance is always available as a last resort before
        granting nothing, independent of whatever a gift's GIFT thread resolves
        to (``grant_gift_to_character`` always provisions one as of #2971).
        """
        from world.magic.factories import RitualCheckConfigFactory

        # A type pinning nothing, and no technique/explicit resonance supplied.
        moment_type = DramaticMomentTypeFactory(resonance=None, resonance_amount=15)
        RitualCheckConfigFactory(
            ritual__known_by=self.sheet,
            primal_resonance=self.resonance,
        )

        create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=moment_type,
            tagged_by=self.tagger,
            scene=None,
        )

        claimed = CharacterResonance.objects.get(
            character_sheet=self.sheet, resonance=self.resonance
        )
        self.assertEqual(claimed.lifetime_earned, 15)

    def test_explicit_resonance_wins_over_the_types_own(self):
        """The manual GM tag names the resonance, and it beats the type's.

        This is the fallback path for a flashy moment with no technique behind
        it (ruled 2026-08-04: "if they don't use a technique and GM thinks it's
        flashy, then I guess manually tagged by GM"). The type's own resonance
        is only the last-resort override.
        """
        unpinned = ResonanceFactory()
        moment_type = DramaticMomentTypeFactory(resonance=unpinned, resonance_amount=15)

        create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=moment_type,
            tagged_by=self.tagger,
            scene=None,
            resonance=self.resonance,
        )

        claimed = CharacterResonance.objects.get(
            character_sheet=self.sheet, resonance=self.resonance
        )
        self.assertEqual(claimed.lifetime_earned, 15)
        self.assertFalse(
            CharacterResonance.objects.filter(
                character_sheet=self.sheet, resonance=unpinned
            ).exists()
        )

    def test_persists_interaction_and_denormalized_timestamp(self):
        from world.magic.services.gain import create_dramatic_moment_tag
        from world.scenes.factories import InteractionFactory, SceneFactory

        scene = SceneFactory()
        interaction = InteractionFactory(scene=scene)
        tag = create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=scene,
            interaction=interaction,
        )
        self.assertEqual(tag.interaction_id, interaction.id)
        self.assertEqual(tag.interaction_timestamp, interaction.timestamp)

    @tag("regression")
    def test_the_renown_goes_to_the_face_that_is_worn(self):
        """Regression for #5403. A moment tagged on a masked character is the mask's."""
        mask = PersonaFactory(character_sheet=self.sheet, persona_type=PersonaType.TEMPORARY)
        set_active_persona(self.sheet, mask)
        with patch("world.societies.renown.fire_renown_award") as mock_award:
            create_dramatic_moment_tag(
                character_sheet=self.sheet,
                moment_type=self.moment_type,
                tagged_by=self.tagger,
                scene=None,
            )
        self.assertEqual(mock_award.call_args.kwargs["persona"], mask)


class DramaticMomentCapTest(TestCase):
    def setUp(self):
        self.sheet = CharacterSheetFactory()
        self.resonance = ResonanceFactory()
        CharacterResonanceFactory(
            character_sheet=self.sheet,
            resonance=self.resonance,
            balance=0,
            lifetime_earned=0,
        )
        self.moment_type = DramaticMomentTypeFactory(
            resonance=self.resonance,
            resonance_amount=5,
            per_scene_cap=1,
        )
        self.tagger = AccountFactory()
        self.scene = SceneFactory()

    def test_cap_blocks_when_limit_reached(self):
        create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=self.scene,
        )
        with self.assertRaises(DramaticMomentCapExceeded):
            create_dramatic_moment_tag(
                character_sheet=self.sheet,
                moment_type=self.moment_type,
                tagged_by=self.tagger,
                scene=self.scene,
            )

    def test_cap_independent_per_sheet(self):
        other_sheet = CharacterSheetFactory()
        CharacterResonanceFactory(
            character_sheet=other_sheet,
            resonance=self.resonance,
            balance=0,
            lifetime_earned=0,
        )
        create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=self.scene,
        )
        # Different sheet in same scene — cap is independent, should not raise
        create_dramatic_moment_tag(
            character_sheet=other_sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=self.scene,
        )

    def test_cap_independent_per_scene(self):
        other_scene = SceneFactory()
        create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=self.scene,
        )
        # Same sheet, different scene — cap is independent, should not raise
        create_dramatic_moment_tag(
            character_sheet=self.sheet,
            moment_type=self.moment_type,
            tagged_by=self.tagger,
            scene=other_scene,
        )


class DramaticMomentArchetypesTest(TestCase):
    def setUp(self):
        self.sheet = CharacterSheetFactory()
        self.resonance = ResonanceFactory()
        CharacterResonanceFactory(
            character_sheet=self.sheet,
            resonance=self.resonance,
            balance=0,
            lifetime_earned=0,
        )
        self.moment_type = DramaticMomentTypeFactory(
            resonance=self.resonance,
            resonance_amount=10,
        )
        self.tagger = AccountFactory()

    def test_archetypes_passed_to_renown_award(self):
        archetype = PhilosophicalArchetype.objects.create(name="Heroic-Test")
        self.moment_type.archetypes.add(archetype)
        with patch("world.societies.renown.fire_renown_award") as mock_award:
            create_dramatic_moment_tag(
                character_sheet=self.sheet,
                moment_type=self.moment_type,
                tagged_by=self.tagger,
                scene=None,
            )
            call_kwargs = mock_award.call_args[1]
            self.assertIn(archetype, call_kwargs["archetypes"])

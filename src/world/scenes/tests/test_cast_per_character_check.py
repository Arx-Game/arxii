"""End-to-end regression for #1306: a CG-finalized character can cast a starter
technique standalone, and the roll is the magic check of the caster's Path (#5394).

Issue #1306: standalone casts previously raised "Technique is not castable
standalone" because starter-catalog techniques carried no action_template, and
even once they did, the cast rolled the template's fallback check.

This suite proves both halves on a real finalized character:

1. ``request_technique_cast`` for a self-target cast RESOLVES (no ValidationError).
2. The resolution rolls the shared "Magic Check" check type with the Path's skill
   and the Path's stat as terms, NOT the shared "Technique Cast" fallback and NOT a
   check of the character's own (the anima check left creation in #5394). Verified
   by spying the ``check_type`` and ``extra_traits`` arguments passed into
   ``start_action_resolution``.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from evennia import create_object
from evennia.accounts.models import AccountDB

from world.character_creation.factories import (
    BeginningTraditionFactory,
    make_unknown_upbringing,
    single_resonance_weights,
)
from world.character_creation.models import Beginnings, CharacterDraft, StartingArea
from world.character_creation.services import finalize_character
from world.character_creation.tests.finalization_fixtures import DEFAULT_STATS
from world.character_sheets.models import CharacterSheet, Gender
from world.classes.factories import PathFactory
from world.classes.models import PathStage
from world.forms.models import Build, HeightBand
from world.magic.factories import (
    EffectTypeFactory,
    GiftFactory,
    PathGiftGrantFactory,
    ResonanceFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
    TraditionFactory,
    TraditionGiftGrantFactory,
    ensure_canonical_affinities,
    primal_resonance,
)
from world.magic.models import CharacterTechnique
from world.magic.seeds_cast import (
    MAGIC_CHECK_TYPE_NAME,
    TECHNIQUE_CAST_CHECK_TYPE_NAME,
    get_magic_check_type,
    get_standalone_cast_template,
)
from world.magic.services.cg_catalog import get_technique_options
from world.realms.models import Realm
from world.roster.seeds import ensure_rosters
from world.scenes import cast_services
from world.scenes.cast_services import castable_technique_links_for_sheet, request_technique_cast
from world.scenes.factories import PersonaFactory, SceneFactory
from world.seeds.modifier_values import seed_pool_and_cap_lanes
from world.skills.factories import MagicSkillFactory, SkillFactory
from world.species.models import Species
from world.tarot.constants import ArcanaType
from world.tarot.models import TarotCard
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CharacterTraitValue, Trait, TraitType

# A finished draft places the whole creation budget, 350 (#5223).
_STATS = dict(DEFAULT_STATS)


class CastUsesPathMagicCheckTests(TestCase):
    """A finalized character casts a starter technique with their Path's magic check."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_pool_and_cap_lanes()
        # finalize_character() looks up a seeded roster by roster_type (#2728).
        ensure_rosters()
        ensure_canonical_affinities()
        # Full check system (outcomes/charts/ranks + stat traits) so perform_check
        # can resolve and so the cast pipeline runs end-to-end.
        CheckSystemSetupFactory.create()
        for stat_name in _STATS:
            Trait.objects.get_or_create(
                name=stat_name,
                defaults={"trait_type": TraitType.STAT, "description": stat_name},
            )
        cls.path_stat = Trait.objects.get(name="stamina")

        realm = Realm.objects.create(name="CastPC Realm", description="Test")
        cls.area = StartingArea.objects.create(
            name="CastPC Area",
            description="Test",
            realm=realm,
            access_level=StartingArea.AccessLevel.ALL,
        )
        cls.species = Species.objects.create(name="CastPC Species", description="Test")
        cls.gender, _ = Gender.objects.get_or_create(
            key="castpc_gender",
            defaults={"display_name": "CastPC Gender"},
        )
        cls.tarot = TarotCard.objects.create(
            name="CastPC Fool",
            arcana_type=ArcanaType.MAJOR,
            rank=97,
            latin_name="FatuiPC",
        )
        cls.beginnings = Beginnings.objects.create(
            name="CastPC Beginnings",
            description="Test",
            starting_area=cls.area,
            is_active=True,
        )
        cls.beginnings.allowed_species.add(cls.species)
        # (#3617) An amnesiac Upbringing stands in for the retired orphan flag.
        cls.unknown_upbringing = make_unknown_upbringing(cls.beginnings)
        cls.height_band = HeightBand.objects.create(
            name="castpc_band",
            display_name="CastPC Band",
            min_inches=6000,
            max_inches=6100,
            weight_min=None,
            weight_max=None,
            is_cg_selectable=True,
        )
        cls.build = Build.objects.create(
            name="castpc_build",
            display_name="CastPC Build",
            weight_factor=Decimal("1.0"),
            is_cg_selectable=True,
        )
        # The Path names what its magic check rolls: one stat, and its style's skill.
        cls.path_skill = MagicSkillFactory(name="CastPCManifestation")
        cls.path = PathFactory(
            name="CastPC Path",
            stage=PathStage.PROSPECT,
            minimum_level=1,
            style=TechniqueStyleFactory(name="CastPC Style", skill=cls.path_skill),
            stats=[cls.path_stat],
        )
        EffectTypeFactory()
        ResonanceFactory()
        cls.resonance = primal_resonance()
        cls.tradition = TraditionFactory()
        BeginningTraditionFactory(beginning=cls.beginnings, tradition=cls.tradition)
        # An ordinary skill the draft spends points on.
        cls.skill = SkillFactory(name="CastPCRitualism")

        # Gift-stage draft contract (#2426): a catalog Gift + Technique the player
        # picks, granted for this (path, tradition) via PathGiftGrant/TraditionGiftGrant.
        # The technique carries the shared standalone cast template so the
        # finalized CharacterTechnique is immediately castable.
        cls.gift = GiftFactory()
        cls.gift.resonances.add(cls.resonance)
        cls.technique = TechniqueFactory(
            gift=cls.gift, action_template=get_standalone_cast_template()
        )
        cls.unready_technique = TechniqueFactory(gift=cls.gift)
        path_grant = PathGiftGrantFactory(path=cls.path, gift=cls.gift)
        path_grant.starter_techniques.set([cls.technique, cls.unready_technique])
        TraditionGiftGrantFactory(tradition=cls.tradition, gift=cls.gift)

    def setUp(self) -> None:
        CharacterSheet.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        Trait.flush_instance_cache()

    def _finalize_caster(self) -> tuple[object, CharacterSheet, AccountDB]:
        """Run a full CG finalization, returning (character, sheet, account).

        Sets ``character.db_account`` to model the logged-in/runtime state, since
        ``finalize_character`` does not puppet the character.
        """
        account = AccountDB.objects.create(username=f"castpc_run_{id(self)}")
        draft = CharacterDraft.objects.create(
            account=account,
            selected_area=self.area,
            selected_beginnings=self.beginnings,
            selected_origin_template=self.unknown_upbringing,
            selected_species=self.species,
            selected_gender=self.gender,
            selected_path=self.path,
            selected_tradition=self.tradition,
            age=25,
            birthday_month=6,
            birthday_day=12,
            height_band=self.height_band,
            height_inches=6050,
            build=self.build,
            draft_data={
                "first_name": "CastPC",
                "description": "A test character",
                "stats": _STATS,
                "tarot_card_name": self.tarot.name,
                "tarot_reversed": False,
                "selected_gift_id": self.gift.id,
                "selected_technique_ids": [self.technique.id],
                "gift_resonance_weights": single_resonance_weights(self.resonance),
                "skills": {str(self.skill.pk): 20},
            },
        )
        character = finalize_character(draft, add_to_roster=True)
        sheet = character.sheet_data
        # Model the runtime/logged-in state.
        character.db_account = account
        character.save(update_fields=["db_account"])
        return character, sheet, account

    def test_finalized_character_casts_with_path_magic_check(self) -> None:
        """A ready CG pick finalizes, appears in the cast list, and resolves."""
        options = get_technique_options(self.path, self.gift, self.tradition)
        offered_ids = {technique.id for technique in [*options.pool, *options.tradition]}
        self.assertIn(self.technique.pk, offered_ids)
        self.assertNotIn(self.unready_technique.pk, offered_ids)

        _character, sheet, _account = self._finalize_caster()

        # The catalog pick finalized into a linked CharacterTechnique with the
        # default cast template.
        char_technique = CharacterTechnique.objects.filter(character=sheet).first()
        self.assertIsNotNone(
            char_technique, "Finalized character should know a starter-catalog technique"
        )
        technique = char_technique.technique
        castable_links = castable_technique_links_for_sheet(sheet.pk)
        self.assertEqual([link.technique_id for link in castable_links], [technique.pk])
        self.assertNotIn(
            self.unready_technique.pk,
            [link.technique_id for link in castable_links],
            "An unfinished technique must not reach the player's cast list",
        )
        self.assertIsNotNone(
            technique.action_template_id,
            "Starter-catalog technique must carry the default cast template (Task 6)",
        )

        # The shared magic check is what we expect the cast to roll.
        magic_check = get_magic_check_type()

        # A persona on this finalized sheet, in an active scene, to cast through.
        room = create_object("typeclasses.rooms.Room", key="CastPC Room", nohome=True)
        scene = SceneFactory(room=room)
        caster_persona = PersonaFactory(character_sheet=sheet)

        # Spy the real start_action_resolution (``wraps`` keeps the cast resolving)
        # to capture the check_type and terms forwarded, proving the Path's magic
        # check was rolled rather than the template fallback.
        with patch.object(
            cast_services,
            "start_action_resolution",
            wraps=cast_services.start_action_resolution,
        ) as spy:
            # CORE REGRESSION: a self-target cast must RESOLVE (no
            # "Technique is not castable standalone" ValidationError).
            cast_result = request_technique_cast(
                scene=scene,
                initiator_persona=caster_persona,
                target_persona=None,
                technique=technique,
            )

        self.assertIsNotNone(cast_result)
        self.assertIsNotNone(cast_result.result, "Immediate self-cast should return a result")

        # The cast rolled the shared magic check, not the template's fallback.
        spy.assert_called_once()
        rolled = spy.call_args.kwargs.get("check_type")
        self.assertIsNotNone(rolled, "cast must forward an explicit check_type")
        self.assertEqual(rolled.pk, magic_check.pk)
        self.assertEqual(rolled.name, MAGIC_CHECK_TYPE_NAME)
        self.assertNotEqual(rolled.name, TECHNIQUE_CAST_CHECK_TYPE_NAME)
        # Its terms are the Path's skill, then the Path's stat, each in full.
        terms = spy.call_args.kwargs.get("extra_traits")
        self.assertEqual(
            [(term.trait.pk, term.weight) for term in terms],
            [(self.path_skill.pk, Decimal("1.00")), (self.path_stat.pk, Decimal("1.00"))],
        )

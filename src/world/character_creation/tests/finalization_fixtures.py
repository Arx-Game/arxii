"""Shared test fixtures for character-finalization tests (#3268).

Extracted from ``test_services.py`` so both the service-level finalization
tests and the GM-finalize view tests (``test_gm_finalize_view.py``) can build
a submittable ``CharacterDraft`` without hand-rolling a second complete-draft
fixture.
"""

from __future__ import annotations

from decimal import Decimal

from evennia_extensions.factories import RoomProfileFactory
from world.character_creation.factories import (
    BeginningTraditionFactory,
    make_unknown_upbringing,
    single_resonance_weights,
)
from world.character_creation.models import Beginnings, CharacterDraft, StartingArea
from world.character_sheets.models import Gender
from world.classes.factories import PathFactory
from world.classes.models import PathStage
from world.forms.models import Build, HeightBand
from world.magic.factories import (
    EffectTypeFactory,
    GiftFactory,
    PathGiftGrantFactory,
    TechniqueFactory,
    TraditionFactory,
    TraditionGiftGrantFactory,
    ensure_canonical_affinities,
    primal_resonance,
)
from world.magic.seeds_cast import get_standalone_cast_template
from world.realms.models import Realm
from world.roster.models import Roster, RosterEntry
from world.roster.models.choices import RosterType
from world.roster.seeds import ensure_rosters
from world.seeds.modifier_values import seed_pool_and_cap_lanes
from world.skills.factories import SkillFactory
from world.species.models import Species
from world.tarot.constants import ArcanaType
from world.tarot.models import TarotCard
from world.traits.models import CharacterTraitValue, Trait, TraitType

# Shared stats dict used by all finalization tests (12 stats, 10-50, sum=350, the
# creation budget, #5223: eleven at 30 and one at 20).
DEFAULT_STATS = {
    "strength": 30,
    "agility": 30,
    "stamina": 30,
    "charm": 30,
    "presence": 30,
    "composure": 30,
    "intellect": 30,
    "wits": 30,
    "stability": 30,
    "luck": 30,
    "perception": 30,
    "willpower": 20,
}


class FinalizationTestMixin:
    """Shared setup and helpers for character finalization test classes."""

    @staticmethod
    def _flush_common_caches() -> None:
        """Flush SharedMemoryModel caches to prevent test pollution."""
        CharacterTraitValue.flush_instance_cache()
        Trait.flush_instance_cache()

    @staticmethod
    def _setup_finalization_base(
        target: object, *, prefix: str, height_min: int, height_max: int
    ) -> None:
        """Create common CG prerequisites on target (cls or self).

        Sets: realm, area, species, gender, tarot_card, beginnings,
        height_band, build, path, effect_type, resonance, tradition.
        """
        slug = prefix.lower().replace(" ", "_")

        # finalize_character()/approve_application() now look up seeded rosters by
        # roster_type (Roster.objects.get — #2728) instead of lazily creating them
        # via ensure_rosters(). Seed all seven shelves here so any finalization test
        # can add_to_roster=True/False or approve without a Roster.DoesNotExist.
        ensure_rosters()
        # CG finalize gives every new aura its starting split from the canonical
        # Celestial / Primal / Abyssal rows (#4681).
        ensure_canonical_affinities()
        # CG finalize sets level 1 and recomputes the anima pool, which reads the ANIMA_POOL
        # lane's per-level rows (#5093).
        seed_pool_and_cap_lanes()

        target.realm = Realm.objects.create(name=f"{prefix} Realm", description="Test")
        target.area = StartingArea.objects.create(
            name=f"{prefix} Area",
            description="Test",
            realm=target.realm,
            access_level=StartingArea.AccessLevel.ALL,
            # Finalize refuses a Beginning that leads to no room.
            default_starting_room=RoomProfileFactory(),
        )
        target.species = Species.objects.create(name=f"{prefix} Species", description="Test")
        target.gender, _ = Gender.objects.get_or_create(
            key=f"{slug}_gender", defaults={"display_name": f"{prefix} Gender"}
        )
        target.tarot_card = TarotCard.objects.create(
            name=f"{prefix} Fool",
            arcana_type=ArcanaType.MAJOR,
            rank=0,
            latin_name="Fatui",
        )
        target.beginnings = Beginnings.objects.create(
            name=f"{prefix} Beginnings",
            description="Test",
            starting_area=target.area,
            is_active=True,
        )
        target.beginnings.allowed_species.add(target.species)
        # (#3617) An amnesiac Upbringing stands in for the retired orphan flag.
        target.unknown_upbringing = make_unknown_upbringing(target.beginnings)
        target.height_band = HeightBand.objects.create(
            name=f"{slug}_band",
            display_name=f"{prefix} Band",
            min_inches=height_min,
            max_inches=height_max,
            weight_min=None,
            weight_max=None,
            is_cg_selectable=True,
        )
        target.build = Build.objects.create(
            name=f"{slug}_build",
            display_name=f"{prefix} Build",
            weight_factor=Decimal("1.0"),
            is_cg_selectable=True,
        )
        for stat_name in DEFAULT_STATS:
            Trait.objects.get_or_create(
                name=stat_name,
                defaults={"trait_type": TraitType.STAT, "description": stat_name},
            )
        target.path = PathFactory(name=f"{prefix} Path", stage=PathStage.PROSPECT, minimum_level=1)
        target.effect_type = EffectTypeFactory()
        target.resonance = primal_resonance()
        target.tradition = TraditionFactory()
        BeginningTraditionFactory(beginning=target.beginnings, tradition=target.tradition)

        # Gift-stage validator fixtures (#2426): a gift available for (tradition, path)
        # with a pool technique. The skill and the stat are for the tests that spend
        # skill points or read a stat; the stage itself asks for neither (#5394).
        target.gift = GiftFactory(name=f"{prefix} Gift")
        path_grant = PathGiftGrantFactory(path=target.path, gift=target.gift)
        target.technique = TechniqueFactory(
            gift=target.gift,
            effect_type=target.effect_type,
            action_template=get_standalone_cast_template(),
        )
        path_grant.starter_techniques.set([target.technique])
        TraditionGiftGrantFactory(tradition=target.tradition, gift=target.gift)
        target.skill = SkillFactory()
        target.stat_trait = Trait.objects.get(name="strength")

    @staticmethod
    def take_away_roster(roster_type: str) -> None:
        """Remove one roster, so that creation fails at the step that needs it.

        ``ensure_rosters()`` puts it back.
        """
        spare = Roster.objects.get(roster_type=RosterType.INACTIVE)
        roster = Roster.objects.get(roster_type=roster_type)
        for entry in RosterEntry.objects.filter(roster=roster):
            entry.move_to_roster(spare)
        roster.delete()

    def _create_complete_magic(self, draft: CharacterDraft) -> None:
        """Create complete magic data for a draft (Gift-stage validators, #2426).

        Populates the keys ``compute_magic_errors`` requires so ``draft.can_submit()``
        (the finalize gate) passes.
        """
        draft.draft_data["selected_gift_id"] = self.gift.id
        draft.draft_data["selected_technique_ids"] = [self.technique.id]
        draft.draft_data["gift_resonance_weights"] = single_resonance_weights(self.resonance)
        draft.save(update_fields=["draft_data"])

    def _create_base_draft(
        self,
        *,
        first_name: str = "Test",
        height_inches: int | None = None,
        **extra_draft_data: object,
    ) -> CharacterDraft:
        """Create a complete draft for finalization testing.

        Override draft_data fields via extra_draft_data kwargs (e.g., stats=..., quote=...).
        """
        if height_inches is None:
            height_inches = (self.height_band.min_inches + self.height_band.max_inches) // 2

        base_data = {
            "first_name": first_name,
            "description": "A test character",
            "stats": DEFAULT_STATS,
            "tarot_card_name": self.tarot_card.name,
            "tarot_reversed": False,
        }
        base_data.update(extra_draft_data)

        draft = CharacterDraft.objects.create(
            account=self.account,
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
            height_inches=height_inches,
            build=self.build,
            draft_data=base_data,
        )
        self._create_complete_magic(draft)
        return draft

"""Rows the live-server Playwright specs need, for the real-test CI job's throwaway database.

`.github/workflows/real-test.yml` calls these through `arx manage shell` after
`seed_test_account`, the same way it seeds that account. They write into a database that
exists for one CI run (or a real-testing Form B database of your own), so they build rows
with the test factories; nothing here is ever called by the game. Each seed is idempotent
on the names it writes, so a second run against the same database changes nothing.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from decimal import Decimal
import secrets
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from world.channels.models import Channel
    from world.character_creation.models import CharacterDraft
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckOutcome, CheckType
    from world.gm.models import GMTable
    from world.magic.models import KindledStrengthTier, RecordedAct, Resonance, Thread
    from world.missions.models import MissionInstance
    from world.roster.models import RosterTenure
    from world.scenes.models import Scene


@dataclass(frozen=True)
class MotifFacetSeed:
    """What `frontend/e2e/motif-facets.spec.ts` reads back."""

    roster_entry_id: int
    character_id: int
    draft_id: int
    resonance_name: str
    facet_names: tuple[str, ...]


#: The character, resonance and facets the spec names on screen.
FACET_SPEC_CHARACTER = "Wren Facetbinder"
FACET_SPEC_RESONANCE = "Moonsilver"
FACET_SPEC_FACETS = ("Wolf", "Silk", "Moon")


def seed_motif_facet_spec(*, username: str) -> MotifFacetSeed:
    """A character of *username*'s holding Moonsilver, three facets, and a draft at Gift.

    The character is played by the account (an open tenure, the account's selected
    entry), so the Spellbook shows the Facets panel. The draft sits at the Gift stage with
    Moonsilver as its gift resonance; the stage asks for no motif and no facets (#5204).
    """
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.factories import CharacterFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.character_creation.constants import Stage  # noqa: PLC0415
    from world.character_creation.factories import (  # noqa: PLC0415
        CharacterDraftFactory,
        single_resonance_weights,
    )
    from world.character_creation.models import CharacterDraft  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.magic.constants import AFFINITY_PRIMAL  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        CharacterResonanceFactory,
        FacetFactory,
        primal_resonance,
    )
    from world.magic.models import CharacterResonance, Facet, Resonance  # noqa: PLC0415
    from world.roster.factories import (  # noqa: PLC0415
        RosterEntryFactory,
        RosterTenureFactory,
    )
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415

    account = AccountDB.objects.get(username=username)
    player_data, _ = PlayerData.objects.get_or_create(account=account)

    resonance = Resonance.objects.filter(name=FACET_SPEC_RESONANCE).first()
    if resonance is None:
        resonance = primal_resonance(name=FACET_SPEC_RESONANCE)
    elif resonance.affinity.name != AFFINITY_PRIMAL:
        # The spec's character takes this as her one Primal feeling: a row of that name under
        # another affinity would silently fail every creation check that reads it.
        msg = f"Resonance {FACET_SPEC_RESONANCE!r} exists under {resonance.affinity.name}."
        raise ValueError(msg)
    for name in FACET_SPEC_FACETS:
        if not Facet.objects.filter(name=name).exists():
            FacetFactory(name=name)

    entry = RosterEntry.objects.filter(
        character_sheet__character__db_key=FACET_SPEC_CHARACTER
    ).first()
    if entry is None:
        character = CharacterFactory(db_key=FACET_SPEC_CHARACTER)
        sheet = CharacterSheetFactory(character=character)
        entry = RosterEntryFactory(character_sheet=sheet)
        RosterTenureFactory(roster_entry=entry, player_data=player_data, end_date=None)
        character.db_account = account
        character.save()
    sheet = entry.character_sheet
    if not CharacterResonance.objects.filter(character_sheet=sheet, resonance=resonance).exists():
        CharacterResonanceFactory(character_sheet=sheet, resonance=resonance)
    set_selected_entry(player_data, entry)

    draft = CharacterDraft.objects.filter(account=account).first()
    if draft is None:
        draft = CharacterDraftFactory(account=account)
    draft.current_stage = Stage.GIFT
    draft.draft_data = {
        **draft.draft_data,
        "gift_resonance_weights": single_resonance_weights(resonance),
    }
    draft.save()

    return MotifFacetSeed(
        roster_entry_id=entry.pk,
        character_id=sheet.character_id,
        draft_id=draft.pk,
        resonance_name=resonance.name,
        facet_names=FACET_SPEC_FACETS,
    )


@dataclass(frozen=True)
class ThrownStrikeSeed:
    """What `frontend/e2e/thrown-and-enchanted-strike.spec.ts` reads back (#5026)."""

    character_id: int
    encounter_id: int
    archer_id: int
    dagger_id: int
    technique_id: int
    greatsword_template_id: int
    coat_template_id: int
    staff_username: str
    staff_password: str


#: The names the thrown-strike spec looks for. Invented for the test; no game character.
THROWN_SPEC_CHARACTER = "Strike Tester"
THROWN_SPEC_ARCHER = "Bandit archer"
THROWN_SPEC_TECHNIQUE = "Wreathe the blade"
THROWN_SPEC_STAFF = "strike_staff"
THROWN_SPEC_ENCHANT_COST = 4
#: The levels the e2e weapons and armor count at (placeholders): a weapon with no level is not a
#: weapon in hand, so without them a strike would read no weapon (#5424).
THROWN_SPEC_DAGGER_LEVEL = 2
THROWN_SPEC_GREATSWORD_LEVEL = 3
THROWN_SPEC_COAT_LEVEL = 2


def seed_thrown_strike_spec(*, username: str) -> ThrownStrikeSeed:  # noqa: PLR0915 - one fight
    """A fight for *username*'s character with a throwable dagger and a fire weapon technique.

    The character stands in the Lane; a bandit archer, weak to fire with 1 soak, stands in
    the Yard, two positions away. The encounter is declaring, round 1, and resolves as soon
    as its one participant is ready. Also writes a two-handed sword template and an armor
    template for the admin half of the spec, and a staff account to open admin with.
    """

    from allauth.account.models import EmailAddress  # noqa: PLC0415
    from django.test import override_settings  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from actions.factories import ActionTemplateFactory  # noqa: PLC0415
    from evennia_extensions.factories import CharacterFactory, ObjectDBFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.areas.positioning.factories import PositionFactory  # noqa: PLC0415
    from world.areas.positioning.plummet_content import ensure_fall_content  # noqa: PLC0415
    from world.areas.positioning.services import (  # noqa: PLC0415
        connect_positions,
        place_in_position,
    )
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.checks.constants import ModifierLane, ModifierSize  # noqa: PLC0415
    from world.checks.factories import CheckTypeFactory  # noqa: PLC0415
    from world.checks.models import CheckType, CheckTypeTrait  # noqa: PLC0415
    from world.checks.modifier_models import ModifierValue  # noqa: PLC0415
    from world.combat.constants import (  # noqa: PLC0415
        MELEE_STRIKE_CHECK_TYPE_NAME,
        THROWN_STRIKE_CHECK_TYPE_NAME,
        PaceMode,
        ParticipantStatus,
    )
    from world.combat.factories import (  # noqa: PLC0415
        CombatEncounterFactory,
        CombatOpponentFactory,
        CombatParticipantFactory,
    )
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.combat.services import begin_declaration_phase  # noqa: PLC0415
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionInstanceFactory,
        ConditionResistanceModifierFactory,
        ConditionTemplateFactory,
    )
    from world.conditions.models import DamageType  # noqa: PLC0415
    from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype  # noqa: PLC0415
    from world.items.factories import ItemInstanceFactory, ItemTemplateFactory  # noqa: PLC0415
    from world.items.models import EquippedItem, ItemTemplate  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        CharacterAnimaFactory,
        CharacterTechniqueFactory,
        EffectTypeFactory,
        GiftFactory,
        TechniqueDamageProfileFactory,
        TechniqueFactory,
    )
    from world.magic.models.modifier_level import CastPowerLevel  # noqa: PLC0415
    from world.mechanics.maneuver_effects import ensure_maneuver_effects  # noqa: PLC0415
    from world.roster.factories import RosterEntryFactory, RosterTenureFactory  # noqa: PLC0415
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415
    from world.seeds.checks import seed_check_resolution_tables  # noqa: PLC0415
    from world.seeds.modifier_values import seed_modifier_value_tables  # noqa: PLC0415
    from world.skills.factories import MagicSkillFactory  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue, Trait, TraitType  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415
    from world.vitals.seeds import ensure_foundational_capabilities  # noqa: PLC0415
    from world.vitals.services import get_vitals_consequence_config  # noqa: PLC0415

    # A fresh random password each run, handed to the spec through the seed's result.
    staff_password = secrets.token_urlsafe(18)
    staff = AccountDB.objects.filter(username=THROWN_SPEC_STAFF).first()
    if staff is None:
        staff = create.create_account(THROWN_SPEC_STAFF, "strike_staff@example.com", staff_password)
    staff.set_password(staff_password)
    staff.is_staff = True
    staff.is_superuser = True
    staff.save()
    EmailAddress.objects.update_or_create(
        user=staff,
        email="strike_staff@example.com",
        defaults={"primary": True, "verified": True},
    )
    # The available-actions read lists movement too, which needs the foundational
    # capabilities and the fall content an empty database lacks.
    with override_settings(SEED_SAMPLE_CONTENT=True):
        ensure_foundational_capabilities()
        ensure_fall_content()

    existing = RosterEntry.objects.filter(
        character_sheet__character__db_key=THROWN_SPEC_CHARACTER
    ).first()
    if existing is not None:
        return _thrown_seed_for(existing, staff_password)

    seed_check_resolution_tables()
    ensure_maneuver_effects()
    seed_modifier_value_tables()
    config = get_vitals_consequence_config()
    physical = DamageType.objects.filter(name="Physical").first() or DamageType.objects.create(
        name="Physical"
    )
    if config.physical_damage_type_id is None:
        config.physical_damage_type = physical
        config.save(update_fields=["physical_damage_type"])
    fire = DamageType.objects.filter(name="Fire").first() or DamageType.objects.create(name="Fire")

    def trait(name: str, trait_type: str) -> Trait:
        found = Trait.objects.filter(name__iexact=name).first()
        return found or Trait.objects.create(name=name, trait_type=trait_type)

    strength = trait("strength", TraitType.STAT)
    thrown_skill = trait("Thrown Combat", TraitType.SKILL)
    melee_skill = trait("Melee Combat", TraitType.SKILL)
    willpower = trait("willpower", TraitType.STAT)
    for check_name, skill in (
        (THROWN_STRIKE_CHECK_TYPE_NAME, thrown_skill),
        (MELEE_STRIKE_CHECK_TYPE_NAME, melee_skill),
    ):
        check_type = CheckType.objects.filter(name=check_name).first() or CheckTypeFactory(
            name=check_name
        )
        CheckTypeTrait.objects.get_or_create(check_type=check_type, trait=strength)
        CheckTypeTrait.objects.get_or_create(check_type=check_type, trait=skill)
    magic_check = CheckType.objects.filter(name="Fire Magic Cast").first() or CheckTypeFactory(
        name="Fire Magic Cast"
    )
    CheckTypeTrait.objects.get_or_create(check_type=magic_check, trait=willpower)

    account = AccountDB.objects.get(username=username)
    player_data, _ = PlayerData.objects.get_or_create(account=account)
    room = ObjectDBFactory(db_key="The Steading", db_typeclass_path="typeclasses.rooms.Room")
    character = CharacterFactory(db_key=THROWN_SPEC_CHARACTER, location=room)
    sheet = CharacterSheetFactory(character=character)
    entry = RosterEntryFactory(character_sheet=sheet)
    RosterTenureFactory(roster_entry=entry, player_data=player_data, end_date=None)
    character.db_account = account
    character.save()
    # The playable puppet lock, so the web client can enter the world as her and draw
    # the Strike picker live; a factory character only carries pperm(Developer).
    account.at_post_create_character(character)
    CharacterVitals.objects.create(
        character_sheet=sheet, health=100, max_health=100, base_max_health=100
    )
    CharacterAnimaFactory(character=sheet, current=20, maximum=30)
    for stat_or_skill, value in ((strength, 40), (thrown_skill, 30), (willpower, 30)):
        CharacterTraitValue.objects.create(character=sheet, trait=stat_or_skill, value=value)

    lane = PositionFactory(room=room, name="Lane")
    barn = PositionFactory(room=room, name="Barn")
    yard = PositionFactory(room=room, name="Yard")
    connect_positions(lane, barn)
    connect_positions(barn, yard)
    place_in_position(character, lane)

    encounter = CombatEncounterFactory(
        room=room, round_number=0, status=RoundStatus.BETWEEN_ROUNDS, pace_mode=PaceMode.READY
    )
    CombatParticipantFactory(
        encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
    )
    archer: CombatOpponent = CombatOpponentFactory(
        encounter=encounter, name=THROWN_SPEC_ARCHER, health=200, max_health=200, soak_value=1
    )
    place_in_position(archer.objectdb, yard)
    weak = ConditionTemplateFactory(name="Tinder-dry")
    ConditionResistanceModifierFactory(condition=weak, damage_type=fire, modifier_value=-3)
    ConditionInstanceFactory(condition=weak, target=archer.objectdb)

    dagger_template = ItemTemplateFactory(
        name="Parrying dagger",
        gear_archetype=GearArchetype.MELEE_ONE_HAND,
        base_weapon_damage=8,
        item_level=THROWN_SPEC_DAGGER_LEVEL,
        max_durability=20,
        can_be_thrown=True,
    )
    dagger = ItemInstanceFactory(template=dagger_template, durability=20)
    EquippedItem.objects.create(
        character=sheet,
        item_instance=dagger,
        body_region=BodyRegion.RIGHT_HAND,
        equipment_layer=EquipmentLayer.BASE,
    )
    greatsword: ItemTemplate = ItemTemplateFactory(
        name="Greatsword",
        gear_archetype=GearArchetype.MELEE_TWO_HAND,
        base_weapon_damage=10,
        item_level=THROWN_SPEC_GREATSWORD_LEVEL,
    )
    coat: ItemTemplate = ItemTemplateFactory(
        name="Salamander-hide coat",
        gear_archetype=GearArchetype.LIGHT_ARMOR,
        base_armor_soak=2,
        item_level=THROWN_SPEC_COAT_LEVEL,
    )
    # A template an earlier run made has no level (the factory only fills a new row's fields),
    # and a weapon with no level is not a weapon in hand (#5424).
    for template, level in (
        (dagger_template, THROWN_SPEC_DAGGER_LEVEL),
        (greatsword, THROWN_SPEC_GREATSWORD_LEVEL),
        (coat, THROWN_SPEC_COAT_LEVEL),
    ):
        if template.item_level != level:
            template.item_level = level
            template.save(update_fields=["item_level"])

    CastPowerLevel.objects.get_or_create(min_power=0, defaults={"level": 1})
    ModifierValue.objects.get_or_create(
        lane=ModifierLane.TO_HIT, level=1, size=ModifierSize.MODERATE, defaults={"value": 2}
    )
    fire_magic = MagicSkillFactory(name="Fire Magic")
    CharacterTraitValue.objects.create(character=sheet, trait=fire_magic, value=30)
    technique = TechniqueFactory(
        name=THROWN_SPEC_TECHNIQUE,
        skill=fire_magic,
        gift=GiftFactory(name="Ember"),
        anima_cost=THROWN_SPEC_ENCHANT_COST,
        intensity=1,
        control=1,
        strike_to_hit_size=ModifierSize.MODERATE,
        effect_type=EffectTypeFactory(base_power=10),
        damage_profile=False,
        action_template=ActionTemplateFactory(check_type=magic_check),
    )
    TechniqueDamageProfileFactory(
        technique=technique,
        damage_size=ModifierSize.SMALL,
        damage_type=fire,
        minimum_success_level=1,
        uses_equipped_weapon=True,
    )
    CharacterTechniqueFactory(character=sheet, technique=technique)

    begin_declaration_phase(encounter)

    return ThrownStrikeSeed(
        character_id=character.pk,
        encounter_id=encounter.pk,
        archer_id=archer.pk,
        dagger_id=dagger.pk,
        technique_id=technique.pk,
        greatsword_template_id=greatsword.pk,
        coat_template_id=coat.pk,
        staff_username=THROWN_SPEC_STAFF,
        staff_password=staff_password,
    )


def _thrown_seed_for(entry: object, staff_password: str) -> ThrownStrikeSeed:
    """The ids an earlier ``seed_thrown_strike_spec`` run wrote, read back by name."""
    from world.combat.models import CombatOpponent, CombatParticipant  # noqa: PLC0415
    from world.items.models import EquippedItem, ItemTemplate  # noqa: PLC0415
    from world.magic.models import Technique  # noqa: PLC0415

    sheet = entry.character_sheet
    participant = CombatParticipant.objects.filter(character_sheet=sheet).latest("pk")
    return ThrownStrikeSeed(
        character_id=sheet.character_id,
        encounter_id=participant.encounter_id,
        archer_id=CombatOpponent.objects.get(
            encounter_id=participant.encounter_id, name=THROWN_SPEC_ARCHER
        ).pk,
        dagger_id=EquippedItem.objects.filter(character=sheet).first().item_instance_id,
        technique_id=Technique.objects.get(name=THROWN_SPEC_TECHNIQUE).pk,
        greatsword_template_id=ItemTemplate.objects.get(name="Greatsword").pk,
        coat_template_id=ItemTemplate.objects.get(name="Salamander-hide coat").pk,
        staff_username=THROWN_SPEC_STAFF,
        staff_password=staff_password,
    )


@dataclass(frozen=True)
class SubstanceSpecSeed:
    """What `frontend/e2e/gift-substance.spec.ts` reads back (#5018)."""

    scene_id: int
    character_id: int
    technique_name: str


#: A shadow caster in an ordinary hall with a scene running that her account also GMs.
SUBSTANCE_SPEC_CHARACTER = "Vesper Shade"
SUBSTANCE_SPEC_ROOM = "The Lamplit Hall"
SUBSTANCE_SPEC_TECHNIQUE = "Veil of Dusk"


def seed_gift_substance_spec(*, username: str) -> SubstanceSpecSeed:  # noqa: PLR0915
    """A level-10 shadow caster of *username*'s, in an ordinary-lit room, scene running.

    Her gift's substance is shadow (the room's lighting falling); she holds 10 of its
    resonance and 30 anima; her technique costs 4 at intensity 6 and control 6, so outside
    a fight her control covers a one-step conjuring. The account is also the scene's GM, so
    the Stage tab offers "Present here".
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from evennia_extensions.factories import CharacterFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.locations.constants import StatKey  # noqa: PLC0415
    from world.magic.constants import SubstanceDirection, TargetKind  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        CharacterAnimaFactory,
        CharacterResonanceFactory,
        GiftFactory,
        ResonanceFactory,
        ThreadFactory,
        ensure_canonical_affinities,
        seed_primum_tuning,
    )
    from world.magic.models import Substance, Technique  # noqa: PLC0415
    from world.roster.factories import (  # noqa: PLC0415
        RosterEntryFactory,
        RosterTenureFactory,
    )
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.scenes.factories import (  # noqa: PLC0415
        SceneFactory,
        SceneParticipationFactory,
    )
    from world.scenes.models import Scene  # noqa: PLC0415
    from world.scenes.tests.cast_test_helpers import (  # noqa: PLC0415
        grant_technique,
        make_benign_castable_technique,
    )
    from world.traits.factories import CheckSystemSetupFactory  # noqa: PLC0415
    from world.traits.models import ResultChart  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    with transaction.atomic():
        if not ResultChart.objects.exists():
            CheckSystemSetupFactory.create()
        account = AccountDB.objects.get(username=username)
        player_data, _ = PlayerData.objects.get_or_create(account=account)
        _celestial, _primal, abyssal = ensure_canonical_affinities()
        seed_primum_tuning()

        entry = RosterEntry.objects.filter(
            character_sheet__character__db_key=SUBSTANCE_SPEC_CHARACTER
        ).first()
        if entry is None:
            room = create.create_object("typeclasses.rooms.Room", key=SUBSTANCE_SPEC_ROOM)
            character = CharacterFactory(db_key=SUBSTANCE_SPEC_CHARACTER, location=room)
            sheet = CharacterSheetFactory(character=character)
            entry = RosterEntryFactory(character_sheet=sheet)
            RosterTenureFactory(roster_entry=entry, player_data=player_data, end_date=None)
            character.db_account = account
            character.save()
            CharacterAnimaFactory(character=sheet, current=30, maximum=30)
            CharacterVitals.objects.create(
                character_sheet=sheet, health=50, max_health=50, base_max_health=50
            )
            umbral = ResonanceFactory(name="Gloaming", affinity=abyssal)
            shadow, _ = Substance.objects.get_or_create(
                name="shadow",
                defaults={
                    "stat_key": StatKey.LIGHTING,
                    "direction": SubstanceDirection.FALLING,
                },
            )
            gift = GiftFactory(name="Gloamcraft", substance=shadow)
            gift.resonances.add(umbral)
            ThreadFactory(
                owner=sheet,
                target_kind=TargetKind.GIFT,
                target_trait=None,
                target_gift=gift,
                resonance=umbral,
                level=100,
            )
            CharacterResonanceFactory(
                character_sheet=sheet, resonance=umbral, balance=10, lifetime_earned=10
            )
            technique = make_benign_castable_technique()
            technique.name = SUBSTANCE_SPEC_TECHNIQUE
            technique.gift = gift
            technique.anima_cost = 4
            technique.intensity = 6
            technique.control = 6
            technique.save()
            grant_technique(sheet.primary_persona, technique)
            scene = SceneFactory(room=room, is_active=True, name="Shadows in the Hall")
            SceneParticipationFactory(scene=scene, account=account, is_gm=True, is_owner=True)
        character = entry.character_sheet.character
        set_selected_entry(player_data, entry)
        scene = Scene.objects.filter(
            location_id=character.db_location_id, is_active=True
        ).first() or (Scene.objects.filter(participations__account=account).order_by("-pk").first())
        technique = Technique.objects.filter(name=SUBSTANCE_SPEC_TECHNIQUE).first()
    return SubstanceSpecSeed(
        scene_id=scene.pk, character_id=character.pk, technique_name=technique.name
    )


#: The first stage the shortfall seed's ladder shows a caster who would leave herself in Soulfray.
SOULFRAY_SHORTFALL_STAGE = "Fraying"


def seed_soulfray_shortfall_spec(*, username: str) -> SubstanceSpecSeed:
    """The shadow caster of :func:`seed_gift_substance_spec`, 3 anima short of her cast (#5397).

    The substance seed's technique costs nothing, because her control covers its cost. This seed
    gives the technique intensity 20 and no control, so its cost is well above her 3 anima and
    casting it takes her below zero. It adds a one-stage Soulfray ladder, so the card can name the
    stage that shortfall reaches, and sets her anima to 3. Idempotent: a second run puts her back
    at 3 anima and adds no second ladder.
    """
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionStageFactory,
        SoulfrayTemplateFactory,
    )
    from world.conditions.models import ConditionStage  # noqa: PLC0415
    from world.magic.factories import ensure_soulfray_config  # noqa: PLC0415
    from world.magic.models import CharacterAnima, Technique  # noqa: PLC0415

    seed = seed_gift_substance_spec(username=username)
    ensure_soulfray_config()
    if not ConditionStage.objects.filter(name=SOULFRAY_SHORTFALL_STAGE).exists():
        template = SoulfrayTemplateFactory()
        ConditionStageFactory(
            condition=template,
            stage_order=1,
            name=SOULFRAY_SHORTFALL_STAGE,
            description="Your soul frays at the edges.",
            severity_threshold=1,
        )
    technique = Technique.objects.get(name=SUBSTANCE_SPEC_TECHNIQUE)
    technique.intensity = 20
    technique.control = 0
    technique.save()
    anima = CharacterAnima.objects.get(character_id=seed.character_id)
    anima.current = 3
    anima.save(update_fields=["current"])
    return seed


@dataclass(frozen=True)
class ChargedRoomsSeed:
    """What `frontend/e2e/charged-rooms.spec.ts` reads back (#3771)."""

    scene_id: int
    sefa_character_id: int
    orrin_character_id: int
    resist_difficulty_level: int


#: Names the charged-rooms spec shows on screen; all invented. The staff words are the demo's.
CHARGED_SPEC_ROOM = "The Drowned Reliquary"
CHARGED_SPEC_YARD = "The Cloister Yard"
CHARGED_SPEC_SCENE = "Vigil at the Reliquary"
CHARGED_SPEC_TECHNIQUE = "Briar Snare"
CHARGED_SPEC_SEFA = ("e2e_charged_sefa", "Sefa Marrow")
CHARGED_SPEC_ORRIN = ("e2e_charged_orrin", "Orrin Vell")


def seed_charged_rooms_spec() -> ChargedRoomsSeed:
    """The Drowned Reliquary and its two visitors, in an ``rt_`` database only (#3771).

    The Reliquary holds Dread (Abyssal) at 60, the third charge step, and a scene runs there.
    Sefa (mostly Primal, partly Abyssal, holds Dread, level 1) waits in the yard outside and
    knows Briar Snare, a Primal technique. Orrin (level 20) stands in the Reliquary. Each
    account logs in with the shared e2e password.

    Results are forced through difficulty: the result charts are replaced with three that hold
    one outcome each (a rank or more below is a Failure, level a Partial Success, a rank or
    more above a Success), and the third charge step asks the highest level Orrin still beats. So
    every roll Sefa makes against the place fails without worsening, and Orrin's Rally lands.

    The server must have been started once on the database, which makes the default home
    room a new room needs. Reload the server after seeding. A second run puts Sefa back in
    the yard and forgets the scene's stages.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.conditions.services import remove_condition  # noqa: PLC0415
    from world.magic.models import ResonanceChargeStep, SceneConditionStage  # noqa: PLC0415
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        reconcile_place_conditions,
    )
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.scenes.interaction_services import invalidate_active_scene_cache  # noqa: PLC0415
    from world.seeds.test_account import seed_test_account  # noqa: PLC0415

    _require_throwaway_database()
    accounts = {}
    for username, _name in (CHARGED_SPEC_SEFA, CHARGED_SPEC_ORRIN):
        seed_test_account(username=username, email=f"{username}@example.com")
        accounts[username] = AccountDB.objects.get(username=username)
    with transaction.atomic():
        yard = _attested_room(CHARGED_SPEC_YARD)
        room = _attested_room(CHARGED_SPEC_ROOM)
        first_run = not room.contents
        tenures = {
            username: _played_character(accounts[username], name, yard)
            for username, name in (CHARGED_SPEC_SEFA, CHARGED_SPEC_ORRIN)
        }
        sefa = tenures[CHARGED_SPEC_SEFA[0]].roster_entry.character_sheet
        orrin = tenures[CHARGED_SPEC_ORRIN[0]].roster_entry.character_sheet
        for username, tenure in tenures.items():
            set_selected_entry(
                PlayerData.objects.get(account=accounts[username]), tenure.roster_entry
            )
        if first_run:
            _charged_rooms_world(yard, room, sefa, orrin)
        # Move first: leaving an empty room finishes its scene, which is opened again below.
        sefa.character.move_to(yard, quiet=True)
        orrin.character.move_to(room, quiet=True)
        scene = _attested_scene(
            room,
            tuple((account, False, False) for account in accounts.values()),
            name=CHARGED_SPEC_SCENE,
        )
        scene.date_finished = None
        scene.save(update_fields=["date_finished"])
        invalidate_active_scene_cache(room)
        SceneConditionStage.objects.filter(scene=scene).delete()
        for sheet in (sefa, orrin):
            for instance in sheet.character.conditions.active():
                if instance.place_room_id is not None:
                    remove_condition(sheet.character, instance.condition)
        reconcile_place_conditions(orrin, scene=scene)
        level = ResonanceChargeStep.objects.get(rank=3).resist_difficulty_level
    return ChargedRoomsSeed(
        scene_id=scene.pk,
        sefa_character_id=sefa.character.pk,
        orrin_character_id=orrin.character.pk,
        resist_difficulty_level=level,
    )


def _charged_rooms_world(  # noqa: PLR0915 - one place and everything staff write for it
    yard: ObjectDB,  # noqa: OBJECTDB_PARAM - a room has no narrower model
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a room has no narrower model
    sefa: CharacterSheet,
    orrin: CharacterSheet,
) -> None:
    """What staff write for the Abyssal place, and what each visitor needs to play in it."""
    from decimal import Decimal  # noqa: PLC0415

    from evennia.utils import create  # noqa: PLC0415

    from world.checks.factories import CheckTypeFactory  # noqa: PLC0415
    from world.checks.services import (  # noqa: PLC0415
        difficulty_points,
        preview_check_difficulty,
    )
    from world.classes.factories import CharacterClassLevelFactory  # noqa: PLC0415
    from world.conditions.constants import (  # noqa: PLC0415
        BreakFreeMode,
        ConditionInteractionOutcome,
        ConditionInteractionTrigger,
        DurationType,
    )
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionCategoryFactory,
        ConditionCheckModifierFactory,
        ConditionConditionInteractionFactory,
        ConditionStageFactory,
        ConditionStruggleBandFactory,
        ConditionTemplateFactory,
        DamageTypeFactory,
        HarmConditionFactory,
    )
    from world.covenants.perks.constants import Situation  # noqa: PLC0415
    from world.magic.constants import (  # noqa: PLC0415
        AffinityInteractionAggressor,
        AffinityInteractionKind,
        ResonanceValence,
    )
    from world.magic.factories import (  # noqa: PLC0415
        CharacterAnimaFactory,
        CharacterAuraFactory,
        CharacterResonanceFactory,
        GiftFactory,
        KindledStrengthTierFactory,
        KindlingSituationFactory,
        ResonanceFactory,
        ensure_canonical_affinities,
        seed_resonance_charge_tuning,
    )
    from world.magic.models import AffinityInteraction, ResonanceChargeStep  # noqa: PLC0415
    from world.magic.services.gain import tag_room_resonance  # noqa: PLC0415
    from world.magic.services.resonance_environment import (  # noqa: PLC0415
        get_resonance_environment_config,
    )
    from world.scenes.tests.cast_test_helpers import (  # noqa: PLC0415
        grant_technique,
        make_benign_castable_technique,
    )
    from world.traits.factories import (  # noqa: PLC0415
        ResultChartFactory,
        ResultChartOutcomeFactory,
        ensure_level_ladder,
    )
    from world.traits.models import ResultChart, ResultChartOutcome  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    ensure_level_ladder()
    ResultChartOutcome.objects.all().delete()
    ResultChart.objects.all().delete()
    for difference, name in ((-1, "Failure"), (0, "Partial Success"), (1, "Success")):
        chart = ResultChartFactory(rank_difference=difference, name=f"Certain {name}")
        ResultChartOutcomeFactory(
            chart=chart, outcome=ensure_canonical_check_outcome(name), min_roll=1, max_roll=100
        )
    ResultChart.clear_cache()

    create.create_object("typeclasses.exits.Exit", key="reliquary", location=yard, destination=room)
    create.create_object("typeclasses.exits.Exit", key="yard", location=room, destination=yard)
    celestial, primal, abyssal = ensure_canonical_affinities()
    dread = ResonanceFactory(name="Dread", affinity=abyssal)
    yearning = ResonanceFactory(name="Yearning", affinity=primal)
    row = tag_room_resonance(room.room_profile, dread)
    row.value = 60
    row.save(update_fields=["value"])

    technique = make_benign_castable_technique()
    gift = GiftFactory(name="Briarcraft")
    gift.resonances.add(yearning)
    technique.name = CHARGED_SPEC_TECHNIQUE
    technique.gift = gift
    technique.anima_cost = 4
    technique.intensity = 6
    technique.control = 12
    technique.save()
    cast_check = technique.action_template.check_type

    category = ConditionCategoryFactory(
        name="Place pressure", self_shakeable=True, alters_behavior=False
    )
    fortitude = ConditionCategoryFactory(name="Place fortitude")
    pairs = {}
    for affinity, name, worse, fortified_name, penalties in (
        (primal, "Pulled Instincts", "Overrun", "Fortified Instincts", (-5, -12)),
        (celestial, "Beset Grace", "Besieged", "Fortified Grace", (-7, -15)),
    ):
        place = ConditionTemplateFactory(
            name=name,
            category=category,
            can_be_dispelled=False,
            default_duration_type=DurationType.PERMANENT,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            player_description=f"{affinity.name} casting is dangerous in this place.",
        )
        for order, (stage_name, value) in enumerate(
            zip(("Uneasy", worse), penalties, strict=True), start=1
        ):
            stage = ConditionStageFactory(
                condition=place,
                stage_order=order,
                name=stage_name,
                severity_threshold=order,
                rounds_to_next=None,
                severity_multiplier=Decimal(1),
            )
            ConditionCheckModifierFactory(
                condition=None, stage=stage, check_type=cast_check, modifier_value=value
            )
        fortified = ConditionTemplateFactory(
            name=fortified_name,
            category=fortitude,
            is_negative=False,
            can_be_dispelled=False,
            default_duration_type=DurationType.PERMANENT,
            player_description="You are still Fortified against this place.",
        )
        for trigger, outcome in (
            (ConditionInteractionTrigger.ON_SELF_APPLIED, ConditionInteractionOutcome.REMOVE_OTHER),
            (
                ConditionInteractionTrigger.ON_OTHER_APPLIED,
                ConditionInteractionOutcome.PREVENT_OTHER,
            ),
        ):
            ConditionConditionInteractionFactory(
                condition=fortified, other_condition=place, trigger=trigger, outcome=outcome
            )
        pairs[affinity] = (place, fortified)
    # The corrupting place's condition owns its struggle rows (#5347): a failed resist at its
    # second stage forces the place's resonance into the cast. No Break Free result, so the
    # place condition's own rule moves its stage.
    for outcome_name, percent in (("Failure", 50), ("Critical Failure", 100)):
        ConditionStruggleBandFactory(
            condition=pairs[primal][0],
            outcome=ensure_canonical_check_outcome(outcome_name),
            forced_burn_percent=percent,
        )
    for affinity, kind in (
        (primal, AffinityInteractionKind.CORRUPT),
        (celestial, AffinityInteractionKind.REJECT),
    ):
        place, fortified = pairs[affinity]
        AffinityInteraction.objects.update_or_create(
            source_affinity=affinity,
            environment_affinity=abyssal,
            defaults={
                "valence": ResonanceValence.OPPOSED,
                "kind": kind,
                "aggressor": AffinityInteractionAggressor.ENVIRONMENT,
                "severity_multiplier": Decimal("1.00"),
                "place_condition": place,
                "fortified_condition": fortified,
            },
        )
    # Only the Celestial pairing harms. Its condition, damage type, flow and trigger carry
    # placeholder names, for staff to write.
    devouring = HarmConditionFactory(
        name="<Place Harm Condition>",
        category=ConditionCategoryFactory(name="<Place Harm Category>"),
        damage_type_name=DamageTypeFactory(name="<Place Harm Damage>").name,
    )
    harming = AffinityInteraction.objects.get(
        source_affinity=celestial, environment_affinity=abyssal
    )
    harming.harm_condition = devouring
    harming.save()
    AffinityInteraction.objects.clear_cache()

    strong = KindledStrengthTierFactory(rank=2, name="Strong", cast_power=40)
    KindlingSituationFactory(
        resonance=None,
        for_affinity=abyssal,
        situation=Situation.PLACE_CHARGED,
        strength=None,
        reason_text="This place is charged with the Abyss",
    )
    for sheet, percents, level in ((sefa, (0, 70, 30), 1), (orrin, (70, 30, 0), 20)):
        CharacterAuraFactory(
            character=sheet,
            celestial=Decimal(percents[0]),
            primal=Decimal(percents[1]),
            abyssal=Decimal(percents[2]),
        )
        CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
        CharacterAnimaFactory(character=sheet, current=40, maximum=40)
        CharacterVitals.objects.update_or_create(
            character_sheet=sheet,
            defaults={"health": 50, "max_health": 50, "base_max_health": 50},
        )
    CharacterResonanceFactory(character_sheet=sefa, resonance=dread, balance=5, lifetime_earned=5)
    grant_technique(sefa.primary_persona, technique)

    resist_check = CheckTypeFactory(name="Hold Your Ground")
    difficulty = max(
        level
        for level in range(1, 31)
        if preview_check_difficulty(orrin.character, resist_check, difficulty_points(level)) > 0
    )
    seed_resonance_charge_tuning()
    step = ResonanceChargeStep.objects.get(rank=3)
    step.resist_difficulty_level = difficulty
    step.kindled_strength = strong
    step.added_share = 20
    step.failure_harm = 10
    step.botch_harm = 20
    step.save()
    config = get_resonance_environment_config()
    config.resist_check_type = resist_check
    config.resist_fatigue_cost = 3
    config.save()


@dataclass(frozen=True)
class ChannelsSeed:
    """What `frontend/e2e/channels.spec.ts` reads back (#3299)."""

    character_id: int
    public_channel_id: int
    org_channel_id: int
    org_name: str
    other_speaker: str
    other_message: str
    blocked_speaker: str


#: Invented names for the channels spec; no game character.
CHANNELS_SPEC_CHARACTER = "Linnea Channelwright"
CHANNELS_SPEC_ROOM = "The Lantern Hall"
CHANNELS_SPEC_ORG = "The Lantern Guild"
CHANNELS_SPEC_OTHER_ACCOUNT = "channels_other_player"
CHANNELS_SPEC_OTHER_CHARACTER = "Odo Brightwater"
CHANNELS_SPEC_OTHER_MESSAGE = "Evening, all. Anyone walking the lantern route tonight?"
CHANNELS_SPEC_BLOCKED_ACCOUNT = "channels_blocked_player"
CHANNELS_SPEC_BLOCKED_CHARACTER = "Mara Thornquill"
CHANNELS_SPEC_BLOCKED_MESSAGE = "This line is from a player the reader has blocked."


def _account_named(name: str) -> AccountDB:
    """The account *name*, made once (AccountFactory's ``_create`` always creates)."""
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.factories import AccountFactory  # noqa: PLC0415

    return AccountDB.objects.filter(username=name).first() or AccountFactory(username=name)


def _played_character(
    account: AccountDB,
    name: str,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a factory character's location; no RoomProfile
) -> RosterTenure:
    """The open first-player tenure of *account* on character *name* in *room*, made once.

    The character carries the playable puppet lock, so the web client can enter the world
    as it; a factory character only carries pperm(Developer).
    """
    from evennia_extensions.factories import CharacterFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.roster.factories import (  # noqa: PLC0415
        RosterEntryFactory,
        RosterTenureFactory,
    )
    from world.roster.models import RosterTenure  # noqa: PLC0415

    player_data, _ = PlayerData.objects.get_or_create(account=account)
    tenure = (
        RosterTenure.objects.filter(
            player_data=player_data,
            end_date__isnull=True,
            roster_entry__character_sheet__character__db_key=name,
        )
        .select_related("roster_entry__character_sheet__character")
        .first()
    )
    if tenure is not None:
        return tenure
    character = CharacterFactory(db_key=name, location=room)
    sheet = CharacterSheetFactory(character=character)
    entry = RosterEntryFactory(character_sheet=sheet)
    tenure = RosterTenureFactory(
        roster_entry=entry, player_data=player_data, player_number=1, end_date=None
    )
    character.db_account = account
    character.save()
    account.at_post_create_character(character)
    return tenure


def _speaks_once(account: AccountDB, channel: Channel, tenure: RosterTenure, body: str) -> None:
    """*account* subscribed to *channel* speaking as *tenure*, with *body* posted once."""
    from world.channels.models import ChannelMessage  # noqa: PLC0415
    from world.channels.services import (  # noqa: PLC0415
        post_to_channel,
        subscribe,
        update_subscription,
    )

    subscription = subscribe(account, channel)
    if subscription.display_tenure_id != tenure.pk:
        update_subscription(subscription, display_tenure=tenure)
    if not ChannelMessage.objects.filter(channel=channel, author_tenure=tenure).exists():
        post_to_channel(account=account, channel=channel, body=body)


def seed_channels_spec(*, username: str) -> ChannelsSeed:
    """Public with one visible and one blocked post, and an org channel for *username*.

    *username* plays "Linnea Channelwright" (an open first-player tenure, standing in a
    room, puppetable from the web client) whose primary persona is an active member of
    "The Lantern Guild", whose ORG channel is provisioned. A second account plays "Odo
    Brightwater", is subscribed to Public speaking as him, and has posted once there. A
    third account plays "Mara Thornquill" and has posted once in Public after Odo;
    *username*'s account blocks that player at account level, so the reader's Public lane
    shows Odo's line and a "1 hidden" divider. The account's selected character is left
    alone, so the other live specs keep the character their own seeds chose.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.objects.models import ObjectDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from world.channels.services import (  # noqa: PLC0415
        ensure_public_channel,
        provision_org_channel,
    )
    from world.scenes.block_services import create_block  # noqa: PLC0415
    from world.societies.factories import (  # noqa: PLC0415
        OrganizationFactory,
        OrganizationMembershipFactory,
    )
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    with transaction.atomic():
        public = ensure_public_channel()
        reader = AccountDB.objects.get(username=username)
        room = ObjectDB.objects.filter(
            db_key=CHANNELS_SPEC_ROOM, db_typeclass_path="typeclasses.rooms.Room"
        ).first() or create.create_object("typeclasses.rooms.Room", key=CHANNELS_SPEC_ROOM)
        mine = _played_character(reader, CHANNELS_SPEC_CHARACTER, room)
        persona = mine.roster_entry.character_sheet.primary_persona

        organization = OrganizationFactory(name=CHANNELS_SPEC_ORG)
        if not OrganizationMembership.objects.filter(
            organization=organization, persona=persona, left_at__isnull=True
        ).exists():
            OrganizationMembershipFactory(organization=organization, persona=persona)
        org_channel = provision_org_channel(organization)
        if org_channel is None:
            msg = f"{CHANNELS_SPEC_ORG} has no ORG channel (covert, or a covenant's org)."
            raise RuntimeError(msg)

        other = _account_named(CHANNELS_SPEC_OTHER_ACCOUNT)
        other_tenure = _played_character(other, CHANNELS_SPEC_OTHER_CHARACTER, room)
        _speaks_once(other, public, other_tenure, CHANNELS_SPEC_OTHER_MESSAGE)

        blocked = _account_named(CHANNELS_SPEC_BLOCKED_ACCOUNT)
        blocked_tenure = _played_character(blocked, CHANNELS_SPEC_BLOCKED_CHARACTER, room)
        _speaks_once(blocked, public, blocked_tenure, CHANNELS_SPEC_BLOCKED_MESSAGE)
        create_block(
            blocker_account=reader,
            blocker_persona=persona,
            blocked_persona=blocked_tenure.roster_entry.character_sheet.primary_persona,
            reason="Seeded for the channels live spec.",
            account_level=True,
        )

    return ChannelsSeed(
        character_id=mine.roster_entry.character_sheet.character_id,
        public_channel_id=public.pk,
        org_channel_id=org_channel.pk,
        org_name=organization.name,
        other_speaker=other_tenure.speaker_name,
        other_message=CHANNELS_SPEC_OTHER_MESSAGE,
        blocked_speaker=blocked_tenure.speaker_name,
    )


@dataclass(frozen=True)
class OneScaleSeed:
    """What `frontend/e2e/one-scale.spec.ts` reads back (#5091)."""

    roster_entry_id: int
    thread_id: int


#: The character the one-scale spec opens; its stats, skill and thread read as stored.
ONE_SCALE_SPEC_CHARACTER = "Odile Onescale"
#: Stored values the sheet must show as-is (strength 30 used to read 3).
ONE_SCALE_SPEC_STATS = {"strength": 30, "agility": 20}
ONE_SCALE_SPEC_THREAD_LEVEL = 30


def seed_one_scale_spec(*, username: str) -> OneScaleSeed:
    """A level-3 character of *username*'s with stats 30/20 and a gift thread at 30.

    The sheet shows strength 30 and agility 20 (stored values, #5091), the thread page
    shows level 30 against a cap of 30, and the band caps are the stored 50/60/110/...
    rows, and the pull-cost catalog is seeded so the thread page's Pull Preview reads real
    costs. The account's creation draft is not touched here: the spec moves it to the
    Attributes stage itself, after the specs that read it at another stage have run.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.factories import CharacterFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.classes.factories import CharacterClassLevelFactory  # noqa: PLC0415
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        CharacterResonanceFactory,
        GiftFactory,
        ResonanceFactory,
        ThreadFactory,
    )
    from world.magic.models import Thread  # noqa: PLC0415
    from world.progression.seeds import seed_maturation_stat_caps  # noqa: PLC0415
    from world.roster.factories import (  # noqa: PLC0415
        RosterEntryFactory,
        RosterTenureFactory,
    )
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.seeds.game_content.magic import seed_thread_pull_catalog  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue, Trait, TraitType  # noqa: PLC0415

    with transaction.atomic():
        seed_maturation_stat_caps()
        seed_thread_pull_catalog()
        account = AccountDB.objects.get(username=username)
        player_data, _ = PlayerData.objects.get_or_create(account=account)
        entry = RosterEntry.objects.filter(
            character_sheet__character__db_key=ONE_SCALE_SPEC_CHARACTER
        ).first()
        if entry is None:
            character = CharacterFactory(db_key=ONE_SCALE_SPEC_CHARACTER)
            sheet = CharacterSheetFactory(character=character)
            entry = RosterEntryFactory(character_sheet=sheet)
            RosterTenureFactory(roster_entry=entry, player_data=player_data, end_date=None)
            character.db_account = account
            character.save()
            CharacterClassLevelFactory(character=sheet, level=3, is_primary=True)
            for name, value in ONE_SCALE_SPEC_STATS.items():
                trait, _ = Trait.objects.get_or_create(
                    name=name, defaults={"trait_type": TraitType.STAT}
                )
                CharacterTraitValue.objects.create(character=sheet, trait=trait, value=value)
            resonance = ResonanceFactory(name="Quickmarrow")
            CharacterResonanceFactory(
                character_sheet=sheet, resonance=resonance, balance=10, lifetime_earned=10
            )
            ThreadFactory(
                owner=sheet,
                target_kind=TargetKind.GIFT,
                target_trait=None,
                target_gift=GiftFactory(name="Marrowcraft"),
                resonance=resonance,
                level=ONE_SCALE_SPEC_THREAD_LEVEL,
            )
        thread = Thread.objects.get(owner=entry.character_sheet)
    return OneScaleSeed(roster_entry_id=entry.pk, thread_id=thread.pk)


@dataclass(frozen=True)
class SecondPlayerSeed:
    """What `frontend/e2e/second-player.spec.ts` reads back (#5766)."""

    roster_entry_id: int
    sheet_id: int


#: A level 3 character of 30 years who was given up by one player and taken by another.
SECOND_PLAYER_SPEC_CHARACTER = "Perrin Handover"
SECOND_PLAYER_SPEC_STATS = ("strength", "agility")
SECOND_PLAYER_SPEC_STAT_VALUE = 20
SECOND_PLAYER_SPEC_XP = 40
#: Its own class. Each seed step is a new process, and the class factory numbers its names
#: from "Class 0" in every one, so a class left to the factory collides with another step's.
SECOND_PLAYER_SPEC_CLASS = "Handover Class"


def seed_second_player_spec(*, username: str, former_username: str) -> SecondPlayerSeed:
    """A character *former_username* played first and *username* plays now (#5766).

    She is "Perrin Handover".

    Level 3 earns two stat points, 30 years earn three maturation points, and 40 XP were
    earned on the character. A second call changes nothing that exists.
    """
    from django.db import transaction  # noqa: PLC0415
    from django.utils import timezone  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.factories import CharacterFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.classes.factories import CharacterClassLevelFactory  # noqa: PLC0415
    from world.classes.models import CharacterClass  # noqa: PLC0415
    from world.progression.seeds import seed_maturation_stat_caps  # noqa: PLC0415
    from world.progression.services.xp_ledger import record_character_earn  # noqa: PLC0415
    from world.progression.types import ProgressionReason  # noqa: PLC0415
    from world.roster.factories import (  # noqa: PLC0415
        RosterEntryFactory,
        RosterTenureFactory,
    )
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue, Trait, TraitType  # noqa: PLC0415

    with transaction.atomic():
        seed_maturation_stat_caps()
        entry = RosterEntry.objects.filter(
            character_sheet__character__db_key=SECOND_PLAYER_SPEC_CHARACTER
        ).first()
        if entry is None:
            character = CharacterFactory(db_key=SECOND_PLAYER_SPEC_CHARACTER)
            sheet = CharacterSheetFactory(character=character, matured_years=30)
            entry = RosterEntryFactory(character_sheet=sheet)
            for number, name, ended in (
                (1, former_username, timezone.now()),
                (2, username, None),
            ):
                account = AccountDB.objects.get(username=name)
                player_data, _ = PlayerData.objects.get_or_create(account=account)
                RosterTenureFactory(
                    roster_entry=entry,
                    player_data=player_data,
                    player_number=number,
                    end_date=ended,
                )
            character_class, _ = CharacterClass.objects.get_or_create(name=SECOND_PLAYER_SPEC_CLASS)
            CharacterClassLevelFactory(
                character=sheet, character_class=character_class, level=3, is_primary=True
            )
            for name in SECOND_PLAYER_SPEC_STATS:
                trait, _ = Trait.objects.get_or_create(
                    name=name, defaults={"trait_type": TraitType.STAT}
                )
                CharacterTraitValue.objects.create(
                    character=sheet, trait=trait, value=SECOND_PLAYER_SPEC_STAT_VALUE
                )
            record_character_earn(
                sheet,
                SECOND_PLAYER_SPEC_XP,
                ProgressionReason.SYSTEM_AWARD,
                "Seeded for the second player live spec.",
            )
    return SecondPlayerSeed(roster_entry_id=entry.pk, sheet_id=entry.character_sheet_id)


@dataclass(frozen=True)
class MissiveSpecSeed:
    """What `frontend/e2e/missives.spec.ts` reads back (#3289)."""

    character_id: int
    roster_entry_id: int
    received_missive_id: int
    character_name: str
    addressed_face_name: str
    worn_face_name: str
    writer_face_name: str


#: A letter-writer the account plays, and the stranger who has already written to her.
MISSIVE_SPEC_CHARACTER = "Quill Lettersend"
MISSIVE_SPEC_WORN_FACE = "the Inkwell"
MISSIVE_SPEC_ROOM = "The Letter Office"
MISSIVE_SPEC_WRITER = "Marrow Pike"
MISSIVE_SPEC_WRITER_FACE = "the Lantern Man"
MISSIVE_SPEC_METHOD = "Courier"
MISSIVE_SPEC_ITEM = "brass locket"
MISSIVE_SPEC_BODY = "Meet me under the bridge at dusk."
MISSIVE_SPEC_PURSE = 1000
MISSIVE_SPEC_COIN = 25


def seed_missive_spec(*, username: str) -> MissiveSpecSeed:
    """A letter-writer of *username*'s with coin, a locket, and one letter waiting for her.

    "Quill Lettersend" stands in the Letter Office with 1000 coppers and a brass locket in
    hand, wearing her established face "the Inkwell" (so a reply's preselected face, the
    one the letter was written to, differs from the face she wears). "Marrow Pike", played
    by nobody, has the established face "the Lantern Man", who has already written to
    Quill's own name by the instant "Courier" with 25 coppers riding along, sent through
    ``send_missive`` from his own purse so the coin's custody is real, and announced by the
    arrival sweep.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from evennia_extensions.factories import CharacterFactory, ObjectDBFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.currency.services import get_or_create_purse, transfer  # noqa: PLC0415
    from world.items.factories import ItemInstanceFactory, ItemTemplateFactory  # noqa: PLC0415
    from world.messengers.models import Missive, TransmissionMethod  # noqa: PLC0415
    from world.messengers.seeds import ensure_messenger_method  # noqa: PLC0415
    from world.messengers.services import deliver_due_missives, send_missive  # noqa: PLC0415
    from world.roster.factories import (  # noqa: PLC0415
        RosterEntryFactory,
        RosterTenureFactory,
    )
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.factories import PersonaFactory  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import set_active_persona  # noqa: PLC0415

    with transaction.atomic():
        ensure_messenger_method()
        courier, _ = TransmissionMethod.objects.get_or_create(
            name=MISSIVE_SPEC_METHOD,
            defaults={
                "description": "A courier rides the letter straight to its reader.",
                "ic_delay_minutes": 0,
                "can_carry_items": True,
                "can_carry_coin": True,
                "is_universal": True,
            },
        )
        account = AccountDB.objects.get(username=username)
        player_data, _ = PlayerData.objects.get_or_create(account=account)

        entry = RosterEntry.objects.filter(
            character_sheet__character__db_key=MISSIVE_SPEC_CHARACTER
        ).first()
        if entry is None:
            room = create.create_object("typeclasses.rooms.Room", key=MISSIVE_SPEC_ROOM)
            character = CharacterFactory(db_key=MISSIVE_SPEC_CHARACTER, location=room)
            sheet = CharacterSheetFactory(character=character)
            entry = RosterEntryFactory(character_sheet=sheet)
            RosterTenureFactory(roster_entry=entry, player_data=player_data, end_date=None)
            character.db_account = account
            character.save()
            # The playable puppet lock, so the web client can enter the world as her.
            account.at_post_create_character(character)
            worn = PersonaFactory(
                character_sheet=sheet,
                name=MISSIVE_SPEC_WORN_FACE,
                persona_type=PersonaType.ESTABLISHED,
                thumbnail_url="",
            )
            set_active_persona(sheet, worn)
            transfer(
                amount=MISSIVE_SPEC_PURSE,
                reason="missive spec seed",
                to_purse=get_or_create_purse(sheet),
            )
            ItemInstanceFactory(
                template=ItemTemplateFactory(name=MISSIVE_SPEC_ITEM),
                game_object=ObjectDBFactory(db_key=MISSIVE_SPEC_ITEM, location=character),
                holder_character_sheet=sheet,
            )

            writer = CharacterFactory(db_key=MISSIVE_SPEC_WRITER, location=room)
            writer_sheet = CharacterSheetFactory(character=writer)
            writer_face = PersonaFactory(
                character_sheet=writer_sheet,
                name=MISSIVE_SPEC_WRITER_FACE,
                persona_type=PersonaType.ESTABLISHED,
                thumbnail_url="",
            )
            transfer(
                amount=MISSIVE_SPEC_COIN,
                reason="missive spec seed",
                to_purse=get_or_create_purse(writer_sheet),
            )
            send_missive(
                sender_persona=writer_face,
                recipient_persona=sheet.primary_persona,
                body=MISSIVE_SPEC_BODY,
                method=courier,
                coin_amount=MISSIVE_SPEC_COIN,
            )
        set_selected_entry(player_data, entry)
        # Inside the block, so the letter is never visible to the live server as due but
        # unannounced. The server's own missives.deliver sweep can run while this seed is
        # writing; if it caught the letter in between it would load the account's
        # PlayerData into the server's identity map with the selection as it stood at
        # that moment, and every later page would read that stale selection.
        deliver_due_missives()

    sheet = entry.character_sheet
    writer_face = Persona.objects.get(
        name=MISSIVE_SPEC_WRITER_FACE, persona_type=PersonaType.ESTABLISHED
    )
    received = Missive.objects.get(
        sender_persona=writer_face,
        recipient_persona=sheet.primary_persona,
        body=MISSIVE_SPEC_BODY,
    )
    return MissiveSpecSeed(
        character_id=sheet.character_id,
        roster_entry_id=entry.pk,
        received_missive_id=received.pk,
        character_name=MISSIVE_SPEC_CHARACTER,
        addressed_face_name=sheet.primary_persona.name,
        worn_face_name=MISSIVE_SPEC_WORN_FACE,
        writer_face_name=MISSIVE_SPEC_WRITER_FACE,
    )


@dataclass(frozen=True)
class TradeSpecSeed:
    """What `frontend/e2e/trade-window.spec.ts` reads back (#5758)."""

    trader_name: str
    trader_id: int
    trader_item: str
    masked_name: str
    masked_id: int
    mask_name: str
    masked_item: str
    partner_name: str
    partner_id: int
    partner_item: str


#: Two characters of one account, one of them masked, and the other account's character, who
#: trades with both. Each holds one thing and 500 coppers in the same yard.
TRADE_SPEC_ROOM = "The Barter Yard"
TRADE_SPEC_TRADER = ("Tessaly Vane", "moth brooch")
TRADE_SPEC_MASKED = ("Ilse Garrow", "glass thimble")
TRADE_SPEC_MASK = "Owl Mask"
TRADE_SPEC_PARTNER = ("Corvin Swale", "tin whistle")
TRADE_SPEC_PURSE = 500


def seed_trade_spec(*, username: str, partner_username: str) -> TradeSpecSeed:
    """Three characters who can trade in one room, played by two accounts."""
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.factories import ObjectDBFactory  # noqa: PLC0415
    from world.currency.services import get_or_create_purse, transfer  # noqa: PLC0415
    from world.items.factories import ItemInstanceFactory, ItemTemplateFactory  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.scenes.services import create_mask  # noqa: PLC0415

    cast = (
        (TRADE_SPEC_TRADER, username),
        (TRADE_SPEC_MASKED, username),
        (TRADE_SPEC_PARTNER, partner_username),
    )
    tenures: dict[str, RosterTenure] = {}
    with transaction.atomic():
        room = _attested_room(TRADE_SPEC_ROOM)
        first_run = not room.contents
        for (name, item_name), played_by in cast:
            account = AccountDB.objects.get(username=played_by)
            tenures[name] = _played_character(account, name, room)
            if not first_run:
                continue
            sheet = tenures[name].roster_entry.character_sheet
            transfer(
                amount=TRADE_SPEC_PURSE,
                reason="trade spec seed",
                to_purse=get_or_create_purse(sheet),
            )
            ItemInstanceFactory(
                template=ItemTemplateFactory(name=item_name),
                game_object=ObjectDBFactory(db_key=item_name, location=sheet.character),
                holder_character_sheet=sheet,
            )
            if name == TRADE_SPEC_MASKED[0]:
                create_mask(sheet, name=TRADE_SPEC_MASK)
        for (name, _item), _by in (cast[0], cast[2]):
            set_selected_entry(tenures[name].player_data, tenures[name].roster_entry)

    trader, masked, partner = (
        tenures[name].roster_entry.character_sheet for (name, _item), _by in cast
    )
    return TradeSpecSeed(
        trader_name=TRADE_SPEC_TRADER[0],
        trader_id=trader.character_id,
        trader_item=TRADE_SPEC_TRADER[1],
        masked_name=TRADE_SPEC_MASKED[0],
        masked_id=masked.character_id,
        mask_name=TRADE_SPEC_MASK,
        masked_item=TRADE_SPEC_MASKED[1],
        partner_name=TRADE_SPEC_PARTNER[0],
        partner_id=partner.character_id,
        partner_item=TRADE_SPEC_PARTNER[1],
    )


@dataclass(frozen=True)
class FamilySeatsSeed:
    """What `frontend/e2e/family-seats.spec.ts` reads back."""

    draft_id: int
    family_id: int
    family_name: str
    closed_family_name: str
    head_name: str
    locked_seat_id: int
    locked_seat_name: str
    open_seat_id: int
    open_seat_name: str


#: The house the seats spec joins, the one it must not be offered, and the people in it.
SEATS_SPEC_HOUSE = "Vellacourt"
SEATS_SPEC_CLOSED_HOUSE = "Brackwater"
SEATS_SPEC_HEAD = "Seraphine"
SEATS_SPEC_LOCKED_SEAT = "Isaura"
SEATS_SPEC_OPEN_SEAT = "Corwin"


def seed_family_seats_spec(*, username: str) -> FamilySeatsSeed:
    """A creation draft of *username*'s at Lineage, and a house with two open seats (#5130).

    House Vellacourt's title is held by "Seraphine". Two seats of the house are open:
    her daughter "Isaura", whose name is fixed, and her nephew "Corwin", whose name the
    player may change. House Brackwater, of the same realm and kind, has a member and no
    seat to take, so character creation must not offer it. The draft's beginning brings a
    route whose only family path is an established family of that kind.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.character_creation.constants import Parentage, Stage  # noqa: PLC0415
    from world.character_creation.factories import (  # noqa: PLC0415
        CharacterDraftFactory,
        OriginTemplateFactory,
    )
    from world.character_creation.models import CharacterDraft  # noqa: PLC0415
    from world.roster.constants import NOBLE_KIND_NAME  # noqa: PLC0415
    from world.roster.factories import FamilyFactory, FamilyKindFactory  # noqa: PLC0415
    from world.roster.models import Family, Kinsperson  # noqa: PLC0415
    from world.roster.services import kinship  # noqa: PLC0415
    from world.societies.factories import OrganizationFactory  # noqa: PLC0415
    from world.societies.houses.constants import TitleTier  # noqa: PLC0415
    from world.societies.houses.models import Title  # noqa: PLC0415

    account = AccountDB.objects.get(username=username)
    with transaction.atomic():
        family = Family.objects.filter(name=SEATS_SPEC_HOUSE).first()
        if family is None:
            kind = FamilyKindFactory(name=NOBLE_KIND_NAME)
            template = OriginTemplateFactory(
                name="Born to a house",
                allows_claim_family=True,
                allows_name_family=False,
                allows_no_family=False,
                parentage=Parentage.KNOWN,
            )
            template.claimable_kinds.add(kind)
            area = template.beginning.starting_area
            family = FamilyFactory(name=SEATS_SPEC_HOUSE, kind=kind, origin_realm=area.realm)
            house = OrganizationFactory(name=f"House {SEATS_SPEC_HOUSE}", family=family)
            elder = kinship.create_person(name="Odalric", family=family)
            head = kinship.create_person(name=SEATS_SPEC_HEAD, family=family)
            brother = kinship.create_person(name="Aldous", family=family)
            for child in (head, brother):
                kinship.record_parentage(child=child, parent=elder)
            Title.objects.create(
                name=f"County of {SEATS_SPEC_HOUSE}",
                tier=TitleTier.COUNTY,
                realm=area.realm,
                house=house,
                holder=head,
            )
            for name, parent, locked in (
                (SEATS_SPEC_LOCKED_SEAT, head, True),
                (SEATS_SPEC_OPEN_SEAT, brother, False),
            ):
                seat = kinship.create_person(name=name, family=family)
                seat.is_appable = True
                seat.name_locked = locked
                seat.save(update_fields=["is_appable", "name_locked"])
                kinship.record_parentage(child=seat, parent=parent)
            closed = FamilyFactory(name=SEATS_SPEC_CLOSED_HOUSE, kind=kind, origin_realm=area.realm)
            kinship.create_person(name="Ysmae", family=closed)

            draft = CharacterDraft.objects.filter(account=account).first()
            if draft is None:
                draft = CharacterDraftFactory(account=account)
            draft.selected_area = area
            draft.selected_beginnings = template.beginning
            draft.selected_origin_template = template
            draft.family = None
            draft.claimed_kin_slot = None
            draft.claimed_kin_pool = None
            draft.current_stage = Stage.LINEAGE
            draft.draft_data = {**draft.draft_data, "first_name": SEATS_SPEC_LOCKED_SEAT}
            draft.save()

    draft = CharacterDraft.objects.get(account=account)
    seats = {seat.name: seat for seat in Kinsperson.objects.filter(family=family, is_appable=True)}
    return FamilySeatsSeed(
        draft_id=draft.pk,
        family_id=family.pk,
        family_name=SEATS_SPEC_HOUSE,
        closed_family_name=SEATS_SPEC_CLOSED_HOUSE,
        head_name=SEATS_SPEC_HEAD,
        locked_seat_id=seats[SEATS_SPEC_LOCKED_SEAT].pk,
        locked_seat_name=SEATS_SPEC_LOCKED_SEAT,
        open_seat_id=seats[SEATS_SPEC_OPEN_SEAT].pk,
        open_seat_name=SEATS_SPEC_OPEN_SEAT,
    )


@dataclass(frozen=True)
class LifePointsSeed:
    """What `frontend/e2e/life-points.spec.ts` reads back."""

    draft_id: int
    costly_card: str
    costly_price: int
    paying_card: str
    paying_price: int
    later_card: str


#: The life-points spec's own route, beat and the two cards on it.
LIFE_POINTS_AREA = "Ledger Road"
LIFE_POINTS_BEGINNING = "Road-born"
LIFE_POINTS_ROUTE = "Raised on the ledger road"
LIFE_POINTS_BEAT = "What the road taught you"
LIFE_POINTS_COSTLY_CARD = "Counting-house clerk"
LIFE_POINTS_COSTLY_PRICE = 15
LIFE_POINTS_PAYING_CARD = "Owes the road"
LIFE_POINTS_PAYING_PRICE = 10
#: A second beat in a later life stage, with one card (#5160): the life page opens with
#: every stage and section expanded, which one beat in one stage cannot show.
LIFE_POINTS_LATER_BEAT = "What the road cost you"
LIFE_POINTS_LATER_CARD = "Left someone behind"
LIFE_POINTS_LATER_PRICE = 5


def seed_life_points_spec(*, username: str) -> LifePointsSeed:
    """A creation draft of *username*'s at Lineage with two life beats (#5141, #5160).

    The beats are offered to this draft's beginning alone, so no other account's draft
    meets them. The childhood beat has two cards: one costs 15 CG points and the world
    pays 10 for the other. The youth beat has one card, so the life has two stages and
    two sections. The draft holds no pick and is stamped as having loaded its suggested
    life, so the page opens with nothing chosen.
    """
    from django.db import transaction  # noqa: PLC0415
    from django.utils.text import slugify  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.character_creation.constants import (  # noqa: PLC0415
        BeatAudience,
        BeatSelection,
        LifeStage,
        OfferChapter,
        Parentage,
        Stage,
    )
    from world.character_creation.factories import (  # noqa: PLC0415
        BeginningsFactory,
        CharacterDraftFactory,
        DistinctionOfferFactory,
        LifeBeatExclusionFactory,
        LifeBeatFactory,
        OriginTemplateFactory,
        RealmFactory,
        StartingAreaFactory,
    )
    from world.character_creation.models import CharacterDraft, LifeBeat  # noqa: PLC0415
    from world.distinctions.factories import (  # noqa: PLC0415
        DistinctionCategoryFactory,
        DistinctionFactory,
    )

    account = AccountDB.objects.get(username=username)
    with transaction.atomic():
        if not LifeBeat.objects.filter(name=LIFE_POINTS_BEAT).exists():
            # Every row is named here. Each seed runs in its own process, so a factory's
            # counter starts again at 0 and its default name is one another seed already
            # used: an insert collides, and a get-or-create factory hands back the other
            # seed's row with these arguments dropped.
            area = StartingAreaFactory(
                name=LIFE_POINTS_AREA, realm=RealmFactory(name=LIFE_POINTS_AREA)
            )
            beginning = BeginningsFactory(name=LIFE_POINTS_BEGINNING, starting_area=area)
            template = OriginTemplateFactory(
                beginning=beginning,
                name=LIFE_POINTS_ROUTE,
                allows_claim_family=False,
                allows_name_family=False,
                allows_no_family=True,
                parentage=Parentage.UNKNOWN,
            )
            category = DistinctionCategoryFactory(name="Road life", slug="road-life")
            beat = LifeBeatFactory(
                name=LIFE_POINTS_BEAT,
                prompt="What did the road make of you.",
                selection=BeatSelection.ANY,
                offered_to=BeatAudience.ONLY_LISTED,
            )
            LifeBeatExclusionFactory(beat=beat, beginning=beginning)
            later = LifeBeatFactory(
                name=LIFE_POINTS_LATER_BEAT,
                life_stage=LifeStage.YOUTH,
                prompt="What did the road take from you.",
                selection=BeatSelection.ANY,
                offered_to=BeatAudience.ONLY_LISTED,
            )
            LifeBeatExclusionFactory(beat=later, beginning=beginning)
            for on_beat, name, price in (
                (beat, LIFE_POINTS_COSTLY_CARD, LIFE_POINTS_COSTLY_PRICE),
                (beat, LIFE_POINTS_PAYING_CARD, -LIFE_POINTS_PAYING_PRICE),
                (later, LIFE_POINTS_LATER_CARD, LIFE_POINTS_LATER_PRICE),
            ):
                DistinctionOfferFactory(
                    chapter=OfferChapter.BACKGROUNDS,
                    beat=on_beat,
                    appearance_section=None,
                    distinction=DistinctionFactory(
                        name=name,
                        slug=slugify(name),
                        category=category,
                        cost_per_rank=price,
                        max_rank=1,
                    ),
                )

            draft = CharacterDraft.objects.filter(account=account).first()
            if draft is None:
                draft = CharacterDraftFactory(account=account, selected_area=area)
            draft.selected_area = area
            draft.selected_beginnings = beginning
            draft.selected_origin_template = template
            draft.current_stage = Stage.LINEAGE
            draft.draft_data = {
                **draft.draft_data,
                "first_name": "Maren",
                "life_loaded_for": beginning.pk,
                "distinctions": [],
            }
            draft.save()

    draft = CharacterDraft.objects.get(account=account)
    return LifePointsSeed(
        draft_id=draft.pk,
        costly_card=LIFE_POINTS_COSTLY_CARD,
        costly_price=LIFE_POINTS_COSTLY_PRICE,
        paying_card=LIFE_POINTS_PAYING_CARD,
        paying_price=LIFE_POINTS_PAYING_PRICE,
        later_card=LIFE_POINTS_LATER_CARD,
    )


@dataclass(frozen=True)
class StrengthSpecSeed:
    """What `frontend/e2e/strength-and-cast-resonance.spec.ts` reads back (#5231)."""

    draft_id: int
    #: The feeling the creation picks start from, the second pick and the other one the
    #: step's slider is moved to, and the feeling whose colour the admin step changes.
    feeling_name: str
    second_feeling_name: str
    outward_name: str
    second_outward_name: str
    admin_feeling_id: int
    admin_feeling_name: str
    caster_id: int
    scene_id: int
    scene_name: str
    technique_name: str
    usual_name: str
    kindled_name: str
    #: The caster's resonance rows, so staff can read her corruption in admin.
    usual_row_id: int
    kindled_row_id: int
    #: The staff pages the spec pictures: the Abyssal affinity, the kindling configuration
    #: (whose strength rows carry the cast power), and the corruption and drift configurations.
    abyssal_affinity_id: int
    kindling_config_id: int
    corruption_config_id: int
    drift_config_id: int
    staff_username: str
    staff_password: str


#: The eight Primal, eight Celestial and eight Abyssal resonances of the approved demo, each
#: with its one-word description and colour. Invented scaffolding for a throwaway database.
STRENGTH_SPEC_PRIMAL = (
    ("Arderi", "burning", "#F3680F"),
    ("Sereni", "serene", "#67C0D5"),
    ("Audax", "bold", "#F14445"),
    ("Medita", "contemplative", "#7973CA"),
    # Fera keeps the default grey: the admin step gives it a colour of its own.
    ("Fera", "wild", None),
    ("Civitas", "civil", "#CDA448"),
    ("Firma", "steadfast", "#9B673B"),
    ("Vola", "restless", "#0DCBC3"),
)
STRENGTH_SPEC_CELESTIAL = (
    ("Bene", "giving", "#FFEFB1"),
    ("Liberare", "freeing", "#BCF8FE"),
    ("Fidelis", "faithful", "#D2E9FF"),
    ("Misera", "merciful", "#FFDBF1"),
    ("Fortis", "brave", "#FFE897"),
    ("Honoris", "honourable", "#F6F3DC"),
    ("Verax", "truthful", "#E8F8FF"),
    ("Copperi", "renewing", "#C0FDCC"),
)
STRENGTH_SPEC_ABYSSAL = (
    ("Praedari", "preying", "#3D0005"),
    ("Dominari", "dominating", "#1D0638"),
    ("Perfidus", "betraying", "#00280B"),
    ("Maligna", "malicious", "#2F0118"),
    ("Tremora", "terrifying", "#03102C"),
    ("Saevus", "cruel", "#490000"),
    ("Insidia", "deceiving", "#002225"),
    ("Despari", "despairing", "#080B14"),
)
STRENGTH_SPEC_CASTER = "Ysmay Vale"
STRENGTH_SPEC_ROOM = "The Ember Hall"
STRENGTH_SPEC_SCENE = "Embers in the Hall"
STRENGTH_SPEC_TECHNIQUE = "Ember Veil"
STRENGTH_SPEC_STAFF = "strength_staff"


def _strength_spec_resonances() -> None:
    """The 24 resonances, each named once under its own affinity (idempotent by name)."""
    from world.magic.models import Resonance  # noqa: PLC0415

    celestial, primal, abyssal = _canonical_affinities()
    for affinity, rows in (
        (primal, STRENGTH_SPEC_PRIMAL),
        (celestial, STRENGTH_SPEC_CELESTIAL),
        (abyssal, STRENGTH_SPEC_ABYSSAL),
    ):
        for name, description, colour in rows:
            defaults = {"description": description, "affinity": affinity}
            if colour is not None:
                defaults["color_hex"] = colour
            resonance, _ = Resonance.objects.get_or_create(name=name, defaults=defaults)
            if resonance.affinity_id != affinity.pk:
                msg = f"Resonance {name!r} exists under {resonance.affinity.name}."
                raise ValueError(msg)


def _canonical_affinities() -> tuple[object, object, object]:
    from world.magic.factories import ensure_canonical_affinities  # noqa: PLC0415

    return ensure_canonical_affinities()


#: What ``_strength_spec_draft`` writes into a new draft: the keys a second account's
#: copy takes, leaving out whatever a spec has since picked on the first.
_STRENGTH_SPEC_DRAFT_KEYS = frozenset(
    {
        "first_name",
        "description",
        "stats",
        "tarot_card_name",
        "tarot_reversed",
        "selected_gift_id",
        "selected_technique_ids",
    }
)


def _strength_spec_draft(account: AccountDB) -> int:
    """The account's creation draft at the Gift stage, tradition, gift and techniques chosen.

    Everything the stages before the resonance step ask for is filled, so the draft's only
    open question is the resonance. Its picks are cleared on every run, so a second run
    starts the step from nothing.
    """
    from decimal import Decimal  # noqa: PLC0415

    from world.character_creation.constants import Stage  # noqa: PLC0415
    from world.character_creation.factories import (  # noqa: PLC0415
        BeginningTraditionFactory,
        make_unknown_upbringing,
    )
    from world.character_creation.models import (  # noqa: PLC0415
        Beginnings,
        CharacterDraft,
        StartingArea,
    )
    from world.character_creation.tests.finalization_fixtures import DEFAULT_STATS  # noqa: PLC0415
    from world.character_sheets.models import Gender  # noqa: PLC0415
    from world.classes.factories import PathFactory  # noqa: PLC0415
    from world.classes.models import PathStage  # noqa: PLC0415
    from world.forms.models import Build, HeightBand  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        EffectTypeFactory,
        GiftFactory,
        PathGiftGrantFactory,
        TechniqueFactory,
        TraditionFactory,
        TraditionGiftGrantFactory,
    )
    from world.magic.seeds_cast import get_standalone_cast_template  # noqa: PLC0415
    from world.realms.models import Realm  # noqa: PLC0415
    from world.roster.seeds import ensure_rosters  # noqa: PLC0415
    from world.seeds.modifier_values import seed_pool_and_cap_lanes  # noqa: PLC0415
    from world.species.models import Species  # noqa: PLC0415
    from world.tarot.constants import ArcanaType  # noqa: PLC0415
    from world.tarot.models import TarotCard  # noqa: PLC0415
    from world.traits.models import Trait, TraitType  # noqa: PLC0415

    draft = CharacterDraft.objects.filter(account=account).first()
    if draft is not None and "selected_gift_id" in draft.draft_data:
        draft.current_stage = Stage.GIFT
        draft.draft_data = {
            key: value for key, value in draft.draft_data.items() if key != "gift_resonance_weights"
        }
        draft.save()
        return draft.pk

    # The realm, beginning, path, gift and the rest are made once for the database. A
    # second account's draft (the Glimpse spec's, #5292) is a copy of the first's as it
    # was made, so two specs can each have a Gift-stage draft of their own.
    first = (
        CharacterDraft.objects.filter(selected_area__name="Strength Area")
        .exclude(account=account)
        .order_by("pk")
        .first()
    )
    if first is not None:
        return CharacterDraft.objects.create(
            account=account,
            selected_area=first.selected_area,
            selected_beginnings=first.selected_beginnings,
            selected_origin_template=first.selected_origin_template,
            selected_species=first.selected_species,
            selected_gender=first.selected_gender,
            selected_path=first.selected_path,
            selected_tradition=first.selected_tradition,
            age=first.age,
            birthday_month=first.birthday_month,
            birthday_day=first.birthday_day,
            height_band=first.height_band,
            height_inches=first.height_inches,
            build=first.build,
            current_stage=Stage.GIFT,
            draft_data={
                key: value
                for key, value in first.draft_data.items()
                if key in _STRENGTH_SPEC_DRAFT_KEYS
            },
        ).pk

    ensure_rosters()
    seed_pool_and_cap_lanes()
    realm = Realm.objects.create(name="Strength Realm", description="A place to begin.")
    area = StartingArea.objects.create(
        name="Strength Area",
        description="A place to begin.",
        realm=realm,
        access_level=StartingArea.AccessLevel.ALL,
    )
    species = Species.objects.create(name="Strength Species", description="People.")
    gender, _ = Gender.objects.get_or_create(
        key="strength_gender", defaults={"display_name": "Strength Gender"}
    )
    tarot = TarotCard.objects.create(
        name="Strength Fool", arcana_type=ArcanaType.MAJOR, rank=0, latin_name="Fatui"
    )
    beginnings = Beginnings.objects.create(
        name="Strength Beginnings", description="A start.", starting_area=area, is_active=True
    )
    beginnings.allowed_species.add(species)
    upbringing = make_unknown_upbringing(beginnings)
    band = HeightBand.objects.create(
        name="strength_band",
        display_name="Strength Band",
        min_inches=700,
        max_inches=800,
        weight_min=None,
        weight_max=None,
        is_cg_selectable=True,
    )
    build = Build.objects.create(
        name="strength_build",
        display_name="Strength Build",
        weight_factor=Decimal("1.0"),
        is_cg_selectable=True,
    )
    stats = dict(DEFAULT_STATS)
    for stat_name in stats:
        Trait.objects.get_or_create(
            name=stat_name, defaults={"trait_type": TraitType.STAT, "description": stat_name}
        )
    path = PathFactory(name="Strength Path", stage=PathStage.PROSPECT, minimum_level=1)
    tradition = TraditionFactory(name="Strength Tradition")
    # The Gift stage takes only a tradition the beginning offers (#5773).
    BeginningTraditionFactory(beginning=beginnings, tradition=tradition)
    gift = GiftFactory(name="Strength Gift")
    path_grant = PathGiftGrantFactory(path=path, gift=gift)
    technique = TechniqueFactory(
        name="Strength Pool Technique",
        gift=gift,
        effect_type=EffectTypeFactory(name="Strength Effect Type"),
        action_template=get_standalone_cast_template(),
    )
    path_grant.starter_techniques.set([technique])
    TraditionGiftGrantFactory(tradition=tradition, gift=gift)

    draft = CharacterDraft.objects.create(
        account=account,
        selected_area=area,
        selected_beginnings=beginnings,
        selected_origin_template=upbringing,
        selected_species=species,
        selected_gender=gender,
        selected_path=path,
        selected_tradition=tradition,
        age=25,
        birthday_month=6,
        birthday_day=12,
        height_band=band,
        height_inches=750,
        build=build,
        current_stage=Stage.GIFT,
        draft_data={
            "first_name": "Strength",
            "description": "A character who draws on a feeling.",
            "stats": stats,
            "tarot_card_name": tarot.name,
            "tarot_reversed": False,
            "selected_gift_id": gift.pk,
            "selected_technique_ids": [technique.pk],
        },
    )
    return draft.pk


def seed_strength_spec(*, username: str) -> StrengthSpecSeed:  # noqa: PLR0915 - draft and caster
    """A Gift-stage creation draft and a kindled Abyssal caster, both *username*'s (#5231).

    The 24 resonances of the approved demo exist, Fera with the default grey colour. The
    account's draft is at the Gift stage with its tradition, gift and techniques chosen and
    no resonance picked. The account also plays Ysmay Vale, in the Ember Hall with a scene
    running. Her aura is 80 percent Primal and 20 percent Abyssal. Her Gift's thread holds
    Sereni (Primal, leading, her usual resonance) and Praedari (Abyssal), and Praedari is
    kindled at the third strength row. Numbers set here: Abyssal's kindled boost 150 and earn
    rate 150, the third strength row's cast power 6, light corruption 10 percent below an
    Abyssal share of 50. Her technique is tier 1 at intensity 20 and control 40.

    Worked by hand from those numbers (the expectations of the live spec):

    * Power: a kindled cast adds cast power times the boost percent over 100, rounded down,
      6 * 150 // 100 = 9, so a cast worked in Praedari lists a kindled line of 9 and one
      worked in Sereni lists none.
    * Corruption: a cast worked in a resonance puts its whole intensity (20) on it, then
      20 * (Abyssal coefficient 10 / 10) * (tier 1 coefficient 10 / 10) = 20. She is 20
      percent Abyssal, under the 50 share, so she takes the light 10 percent, 20 * 10 / 100 =
      2, which is already whole. A cast worked in Sereni (coefficient 0) adds none.

    A staff account is made for the admin half: the colour of a resonance and her corruption.
    """
    from allauth.account.models import EmailAddress  # noqa: PLC0415
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from evennia_extensions.factories import CharacterFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionStageFactory,
        ConditionTemplateFactory,
    )
    from world.magic.factories import (  # noqa: PLC0415
        CharacterAnimaFactory,
        CharacterAuraFactory,
        CharacterResonanceFactory,
        CharacterTechniqueFactory,
        GiftFactory,
        KindlingConfigFactory,
        ensure_conversion_pairs,
        kindle_resonance,
    )
    from world.magic.models import (  # noqa: PLC0415
        Affinity,
        CharacterResonance,
        KindledDeedAward,
        KindledStrengthTier,
        KindlingConfig,
        Resonance,
        Technique,
    )
    from world.magic.services.corruption import get_corruption_config  # noqa: PLC0415
    from world.magic.services.drift import get_drift_config  # noqa: PLC0415
    from world.magic.specialization.services import provision_latent_gift_thread  # noqa: PLC0415
    from world.roster.factories import (  # noqa: PLC0415
        RosterEntryFactory,
        RosterTenureFactory,
    )
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.scenes.factories import (  # noqa: PLC0415
        SceneFactory,
        SceneParticipationFactory,
    )
    from world.scenes.models import Scene  # noqa: PLC0415
    from world.scenes.tests.cast_test_helpers import (  # noqa: PLC0415
        grant_technique,
        make_benign_castable_technique,
    )
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.factories import CheckSystemSetupFactory  # noqa: PLC0415
    from world.traits.models import ResultChart  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    staff_password = secrets.token_urlsafe(18)
    staff = AccountDB.objects.filter(username=STRENGTH_SPEC_STAFF).first()
    if staff is None:
        staff = create.create_account(
            STRENGTH_SPEC_STAFF, "strength_staff@example.com", staff_password
        )
    staff.set_password(staff_password)
    staff.is_staff = True
    staff.is_superuser = True
    staff.save()
    EmailAddress.objects.update_or_create(
        user=staff,
        email="strength_staff@example.com",
        defaults={"primary": True, "verified": True},
    )

    account = AccountDB.objects.get(username=username)
    with transaction.atomic():
        _strength_spec_resonances()
        draft_id = _strength_spec_draft(account)

        if not ResultChart.objects.exists():
            CheckSystemSetupFactory.create()
        player_data, _ = PlayerData.objects.get_or_create(account=account)
        _celestial, primal, abyssal = ensure_conversion_pairs()
        for affinity, boost, rate, coefficient in (
            (primal, 100, 100, 0),
            (abyssal, 150, 150, 10),
        ):
            affinity.kindled_boost_percent = boost
            affinity.earn_rate_percent = rate
            affinity.corruption_coefficient = coefficient
            affinity.save()
        Affinity.objects.clear_cache()
        corruption = get_corruption_config()
        corruption.tier_1_coefficient = 10
        corruption.light_corruption_percent = 10
        corruption.full_corruption_from_share = 50
        corruption.save()
        drift = get_drift_config()
        drift.own_side_tolerance_percent = 15
        drift.save()
        usual = Resonance.objects.get(name="Sereni")
        kindled = Resonance.objects.get(name="Praedari")

        entry = RosterEntry.objects.filter(
            character_sheet__character__db_key=STRENGTH_SPEC_CASTER
        ).first()
        if entry is None:
            # The three strengths a migration seeds on a real database; a database built
            # from the models (CI's, a real-testing one) has none, so they are written here.
            for rank, tier_name in ((1, "Faint"), (2, "Strong"), (3, "Blazing")):
                KindledStrengthTier.objects.get_or_create(rank=rank, defaults={"name": tier_name})
            blazing = KindledStrengthTier.objects.get(rank=3)
            blazing.cast_power = 6
            blazing.earn_percent = 100
            blazing.save()
            # A live roll lands on any of the five canonical tiers, so every tier earns the
            # deed: the spec's "You earned" line then does not depend on the dice. The tiers
            # are written here, because a roll writes a missing one only when it lands on it.
            for tier_name in CANONICAL_OUTCOME_LEVELS:
                KindledDeedAward.objects.update_or_create(
                    outcome_tier=ensure_canonical_check_outcome(tier_name),
                    defaults={"amount": 10},
                )
            KindlingConfigFactory()
            template = ConditionTemplateFactory(
                name="Corruption (Praedari)",
                corruption_resonance=kindled,
            )
            for order, threshold in enumerate([50, 200, 500, 1000, 1500], start=1):
                ConditionStageFactory(
                    condition=template, stage_order=order, severity_threshold=threshold
                )

            room = create.create_object("typeclasses.rooms.Room", key=STRENGTH_SPEC_ROOM)
            character = CharacterFactory(db_key=STRENGTH_SPEC_CASTER, location=room)
            sheet = CharacterSheetFactory(character=character)
            entry = RosterEntryFactory(character_sheet=sheet)
            RosterTenureFactory(roster_entry=entry, player_data=player_data, end_date=None)
            character.db_account = account
            character.save()
            CharacterAnimaFactory(character=sheet, current=50, maximum=50)
            CharacterVitals.objects.create(
                character_sheet=sheet, health=50, max_health=50, base_max_health=50
            )
            CharacterAuraFactory(character=sheet, celestial="0", primal="80", abyssal="20")
            CharacterResonanceFactory(
                character_sheet=sheet, resonance=usual, balance=10, lifetime_earned=80
            )
            CharacterResonanceFactory(
                character_sheet=sheet, resonance=kindled, balance=10, lifetime_earned=20
            )
            gift = GiftFactory(name="Cinderheart")
            technique = make_benign_castable_technique()
            technique.name = STRENGTH_SPEC_TECHNIQUE
            technique.gift = gift
            technique.anima_cost = 1
            technique.intensity = 20
            technique.control = 40
            technique.save()
            if technique.tier != 1:
                msg = f"The technique is tier {technique.tier}; the hand-worked numbers are tier 1."
                raise ValueError(msg)
            grant_technique(sheet.primary_persona, technique)
            CharacterTechniqueFactory(character=sheet, technique=technique)
            # Sereni is listed first, so it leads the Gift's thread.
            provision_latent_gift_thread(sheet, gift, resonances=[usual, kindled])
            kindle_resonance(sheet, kindled, blazing)
            scene = SceneFactory(room=room, is_active=True, name=STRENGTH_SPEC_SCENE)
            SceneParticipationFactory(scene=scene, account=account, is_gm=True, is_owner=True)
        character = entry.character_sheet.character
        set_selected_entry(player_data, entry)
        sheet = entry.character_sheet
        scene = Scene.objects.get(name=STRENGTH_SPEC_SCENE)
        technique = Technique.objects.get(name=STRENGTH_SPEC_TECHNIQUE)
        usual_row = CharacterResonance.objects.get(character_sheet=sheet, resonance=usual)
        kindled_row = CharacterResonance.objects.get(character_sheet=sheet, resonance=kindled)

    return StrengthSpecSeed(
        draft_id=draft_id,
        feeling_name="Arderi",
        second_feeling_name="Audax",
        outward_name="Praedari",
        second_outward_name="Dominari",
        admin_feeling_id=Resonance.objects.get(name="Fera").pk,
        admin_feeling_name="Fera",
        caster_id=character.pk,
        scene_id=scene.pk,
        scene_name=scene.name,
        technique_name=technique.name,
        usual_name=usual.name,
        kindled_name=kindled.name,
        usual_row_id=usual_row.pk,
        kindled_row_id=kindled_row.pk,
        abyssal_affinity_id=abyssal.pk,
        kindling_config_id=KindlingConfig.objects.get().pk,
        corruption_config_id=corruption.pk,
        drift_config_id=drift.pk,
        staff_username=STRENGTH_SPEC_STAFF,
        staff_password=staff_password,
    )


@dataclass(frozen=True)
class StrengthFightSeed:
    """What the fight test of `frontend/e2e/strength-and-cast-resonance.spec.ts` reads (#5231)."""

    character_id: int
    character_name: str
    encounter_id: int
    participant_id: int
    opponent_name: str
    technique_name: str
    usual_name: str
    kindled_name: str
    staff_username: str
    staff_password: str


#: A second caster, in a fight of her own, so the scene caster's numbers are never touched.
STRENGTH_FIGHT_CHARACTER = "Corin Vale"
STRENGTH_FIGHT_OPPONENT = "Hollow drover"
STRENGTH_FIGHT_TECHNIQUE = "Cinder Lance"
STRENGTH_FIGHT_STAFF = "strength_fight_staff"


def _strength_spec_world() -> None:
    """The resonances, affinity numbers and kindling rows a kindled caster needs, if absent.

    The same numbers the scene caster's seed sets (Abyssal's boost 150, earn rate 150 and
    coefficient 10; the third strength row at cast power 6), written without anything the
    scene seed has already written being written twice.
    """
    from world.magic.factories import (  # noqa: PLC0415
        KindlingConfigFactory,
        KindlingSituationFactory,
        ensure_conversion_pairs,
    )
    from world.magic.models import (  # noqa: PLC0415
        Affinity,
        KindledStrengthTier,
        KindlingSituation,
        Resonance,
    )
    from world.mechanics.factories import PropertyFactory  # noqa: PLC0415

    _strength_spec_resonances()
    _celestial, primal, abyssal = ensure_conversion_pairs()
    for affinity, boost, rate, coefficient in (
        (primal, 100, 100, 0),
        (abyssal, 150, 150, 10),
    ):
        affinity.kindled_boost_percent = boost
        affinity.earn_rate_percent = rate
        affinity.corruption_coefficient = coefficient
        affinity.save()
    Affinity.objects.clear_cache()
    for rank, tier_name in ((1, "Faint"), (2, "Strong"), (3, "Blazing")):
        KindledStrengthTier.objects.get_or_create(rank=rank, defaults={"name": tier_name})
    blazing = KindledStrengthTier.objects.get(rank=3)
    if blazing.min_severity == 0:
        blazing.min_severity = blazing.rank
    blazing.cast_power = 6
    blazing.earn_percent = 100
    blazing.save()
    KindlingConfigFactory()
    kindled = Resonance.objects.get(name="Praedari")
    if kindled.feeling is None:
        kindled.feeling = PropertyFactory(name="Praedari feeling")
        kindled.save(update_fields=["feeling"])
    if not KindlingSituation.objects.filter(resonance=kindled, situation="own_feeling").exists():
        KindlingSituationFactory(resonance=kindled, situation="own_feeling", strength=None)


def seed_strength_fight_spec(*, username: str) -> StrengthFightSeed:  # noqa: PLR0915 - one fight
    """A fight for *username*'s kindled caster, Corin Vale, in her declaring phase (#5231).

    Corin's Gift thread holds Sereni (Primal, leading, her usual) and Praedari (Abyssal,
    kindled at the third strength row), as the scene caster's does. She stands in a yard with
    a Hollow drover; the round is open and her technique Cinder Lance is ready, so the fight's
    cast picker offers both resonances. A staff account of its own is made so the spec can read
    the declared action back from admin without touching the scene spec's staff password.
    """
    from allauth.account.models import EmailAddress  # noqa: PLC0415
    from django.db import transaction  # noqa: PLC0415
    from django.test import override_settings  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from actions.factories import ActionTemplateFactory  # noqa: PLC0415
    from evennia_extensions.factories import CharacterFactory, ObjectDBFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.areas.positioning.factories import PositionFactory  # noqa: PLC0415
    from world.areas.positioning.plummet_content import ensure_fall_content  # noqa: PLC0415
    from world.areas.positioning.services import place_in_position  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.checks.factories import CheckTypeFactory  # noqa: PLC0415
    from world.checks.models import CheckType, CheckTypeTrait  # noqa: PLC0415
    from world.combat.constants import PaceMode, ParticipantStatus  # noqa: PLC0415
    from world.combat.factories import (  # noqa: PLC0415
        CombatEncounterFactory,
        CombatOpponentFactory,
        CombatParticipantFactory,
    )
    from world.combat.models import CombatParticipant, ThreatPool  # noqa: PLC0415
    from world.combat.services import begin_declaration_phase  # noqa: PLC0415
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionInstanceFactory,
        ConditionTemplateFactory,
    )
    from world.magic.factories import (  # noqa: PLC0415
        CharacterAnimaFactory,
        CharacterAuraFactory,
        CharacterResonanceFactory,
        CharacterTechniqueFactory,
        EffectTypeFactory,
        GiftFactory,
        TechniqueFactory,
    )
    from world.magic.models import KindledStrengthTier, Resonance  # noqa: PLC0415
    from world.magic.models.modifier_level import CastPowerLevel  # noqa: PLC0415
    from world.magic.specialization.services import provision_latent_gift_thread  # noqa: PLC0415
    from world.mechanics.maneuver_effects import ensure_maneuver_effects  # noqa: PLC0415
    from world.roster.factories import RosterEntryFactory, RosterTenureFactory  # noqa: PLC0415
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415
    from world.seeds.checks import seed_check_resolution_tables  # noqa: PLC0415
    from world.seeds.modifier_values import seed_modifier_value_tables  # noqa: PLC0415
    from world.skills.factories import MagicSkillFactory  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue, Trait, TraitType  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415
    from world.vitals.seeds import ensure_foundational_capabilities  # noqa: PLC0415
    from world.vitals.services import get_vitals_consequence_config  # noqa: PLC0415

    staff_password = secrets.token_urlsafe(18)
    staff = AccountDB.objects.filter(username=STRENGTH_FIGHT_STAFF).first()
    if staff is None:
        staff = create.create_account(
            STRENGTH_FIGHT_STAFF, "strength_fight_staff@example.com", staff_password
        )
    staff.set_password(staff_password)
    staff.is_staff = True
    staff.is_superuser = True
    staff.save()
    EmailAddress.objects.update_or_create(
        user=staff,
        email="strength_fight_staff@example.com",
        defaults={"primary": True, "verified": True},
    )

    account = AccountDB.objects.get(username=username)
    with override_settings(SEED_SAMPLE_CONTENT=True):
        ensure_foundational_capabilities()
        ensure_fall_content()
    with transaction.atomic():
        _strength_spec_world()
        entry = RosterEntry.objects.filter(
            character_sheet__character__db_key=STRENGTH_FIGHT_CHARACTER
        ).first()
        if entry is None:
            seed_check_resolution_tables()
            ensure_maneuver_effects()
            seed_modifier_value_tables()
            get_vitals_consequence_config()
            CastPowerLevel.objects.get_or_create(min_power=0, defaults={"level": 1})
            willpower, _ = Trait.objects.get_or_create(
                name="willpower", defaults={"trait_type": TraitType.STAT}
            )
            magic_check = CheckType.objects.filter(name="Cinder Magic Cast").first()
            if magic_check is None:
                magic_check = CheckTypeFactory(name="Cinder Magic Cast")
            CheckTypeTrait.objects.get_or_create(check_type=magic_check, trait=willpower)

            player_data, _ = PlayerData.objects.get_or_create(account=account)
            room = ObjectDBFactory(
                db_key="The Ember Yard", db_typeclass_path="typeclasses.rooms.Room"
            )
            character = CharacterFactory(db_key=STRENGTH_FIGHT_CHARACTER, location=room)
            sheet = CharacterSheetFactory(character=character)
            entry = RosterEntryFactory(character_sheet=sheet)
            RosterTenureFactory(roster_entry=entry, player_data=player_data, end_date=None)
            character.db_account = account
            character.save()
            # The playable puppet lock, so the web client can enter the world as her.
            account.at_post_create_character(character)
            CharacterVitals.objects.create(
                character_sheet=sheet, health=100, max_health=100, base_max_health=100
            )
            CharacterAnimaFactory(character=sheet, current=50, maximum=50)
            CharacterTraitValue.objects.create(character=sheet, trait=willpower, value=30)
            cinder_magic = MagicSkillFactory(name="Cinder Magic")
            CharacterTraitValue.objects.create(character=sheet, trait=cinder_magic, value=30)

            usual = Resonance.objects.get(name="Sereni")
            kindled = Resonance.objects.get(name="Praedari")
            CharacterAuraFactory(character=sheet, celestial="0", primal="80", abyssal="20")
            CharacterResonanceFactory(
                character_sheet=sheet, resonance=usual, balance=10, lifetime_earned=80
            )
            CharacterResonanceFactory(
                character_sheet=sheet, resonance=kindled, balance=10, lifetime_earned=20
            )
            gift = GiftFactory(name="Embercrown")
            technique = TechniqueFactory(
                name=STRENGTH_FIGHT_TECHNIQUE,
                skill=cinder_magic,
                gift=gift,
                anima_cost=1,
                intensity=20,
                control=40,
                effect_type=EffectTypeFactory(name="Cinder effect", base_power=10),
                # Named: a template is found by its name, and the factory's counter names
                # ("Template0") are shared with every other seed's first template.
                action_template=ActionTemplateFactory(
                    name="Cinder Lance cast", check_type=magic_check
                ),
            )
            CharacterTechniqueFactory(character=sheet, technique=technique)
            provision_latent_gift_thread(sheet, gift, resonances=[usual, kindled])
            # Kindled at the third strength row: a condition carrying her Praedari feeling at
            # the severity that row is reached at.
            blazing = KindledStrengthTier.objects.get(rank=3)
            carrier = ConditionTemplateFactory(name="Praedari feeling carrier")
            carrier.properties.add(kindled.feeling)
            ConditionInstanceFactory(
                target=character, condition=carrier, severity=blazing.min_severity
            )

            yard = PositionFactory(room=room, name="Yard")
            place_in_position(character, yard)
            encounter = CombatEncounterFactory(
                room=room,
                round_number=0,
                status=RoundStatus.BETWEEN_ROUNDS,
                pace_mode=PaceMode.READY,
            )
            CombatParticipantFactory(
                encounter=encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
            )
            # Its own pool by name: the factory's default pool is named by a per-process
            # counter ("Threat Pool 0"), which the thrown-strike seed's archer already took in
            # this database, and a pool's name is unique.
            drover_pool, _ = ThreatPool.objects.get_or_create(name="Ember Yard Drover Pool")
            drover = CombatOpponentFactory(
                encounter=encounter,
                threat_pool=drover_pool,
                name=STRENGTH_FIGHT_OPPONENT,
                health=200,
                max_health=200,
                soak_value=1,
            )
            place_in_position(drover.objectdb, yard)
            begin_declaration_phase(encounter)
        sheet = entry.character_sheet
        participant = CombatParticipant.objects.filter(character_sheet=sheet).latest("pk")
    return StrengthFightSeed(
        character_id=sheet.character_id,
        character_name=STRENGTH_FIGHT_CHARACTER,
        encounter_id=participant.encounter_id,
        participant_id=participant.pk,
        opponent_name=STRENGTH_FIGHT_OPPONENT,
        technique_name=STRENGTH_FIGHT_TECHNIQUE,
        usual_name="Sereni",
        kindled_name="Praedari",
        staff_username=STRENGTH_FIGHT_STAFF,
        staff_password=staff_password,
    )


GLIMPSE_SPEC_STAFF = "glimpse_staff"
GLIMPSE_SPEC_ROOM = "The Glimpse Spec Hall"
GLIMPSE_SPEC_LATER = "Maren Vosk"
GLIMPSE_SPEC_AMNESIAC = "Oriel Thane"
GLIMPSE_SPEC_MYSTERY = "Glimpse Mystery"

#: (axis, answer, description, card, the card's modifier target) for the live spec. An
#: answer with no card name gives none: Grief in Tone, and the Witness answers.
_GLIMPSE_SPEC_ANSWERS = (
    ("TRIGGER", "Crisis", "Magic woke when you needed more than you had.", "Crisisborn", "resolve"),
    ("TRIGGER", "Spontaneous", "It came from nowhere, on an ordinary day.", "Unbidden", "instinct"),
    ("REFLECTION", "Radiant", "You saw yourself shining.", "Glimmering", "presence"),
    ("REFLECTION", "Shadowed", "You saw what you hide.", "Veiled", "guile"),
    ("TONE", "Wonder", "Awe at the impossible.", "Wonderstruck", "anima"),
    ("TONE", "Defiance", "You refused what was happening.", "Unbowed", "willpower"),
    ("TONE", "Grief", "It came with a loss.", "", ""),
    ("CONSEQUENCE", "Loss", "Something was taken.", "Bereft", "composure"),
    ("CONSEQUENCE", "Mark", "It left a sign on you.", "Marked by It", "endurance"),
    ("WITNESS", "Public", "Many people saw.", "", ""),
    ("WITNESS", "Unwitnessed", "No one else saw.", "", ""),
)


@dataclass(frozen=True)
class WantedBoardSeed:
    """What `frontend/e2e/wanted-board-evidence.spec.ts` reads back (#5728)."""

    character_name: str
    held_name: str
    case_id: int


#: Names the wanted board spec shows on screen; all invented.
WANTED_BOARD_SPEC_PLACE = "The Assize Steps"
WANTED_BOARD_SPEC_HELPER = "Hobb Millrace"
WANTED_BOARD_SPEC_HELD = ("wanted_board_held_player", "Ysmay Tollgate")


def seed_wanted_board_spec(*, username: str) -> WantedBoardSeed:
    """*username*'s character at a notice board, where another is held for trial (#5728).

    Hobb stands in a room with a Notice Board. Ysmay awaits trial in that room's area, and her
    case needs 50 to release her, so one piece of real evidence (10) leaves her held. Nobody
    has submitted anything: a second run takes back what an earlier one submitted.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.areas.factories import AreaFactory  # noqa: PLC0415
    from world.areas.models import Area  # noqa: PLC0415
    from world.areas.services import get_room_profile  # noqa: PLC0415
    from world.justice.models import ExculpatoryEvidence, JusticeCase  # noqa: PLC0415
    from world.realms.models import Realm  # noqa: PLC0415
    from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415
    from world.room_features.seeds import ensure_notice_board_kind  # noqa: PLC0415
    from world.societies.factories import SocietyFactory  # noqa: PLC0415

    with transaction.atomic():
        room = _attested_room(WANTED_BOARD_SPEC_PLACE)
        area = Area.objects.filter(name=WANTED_BOARD_SPEC_PLACE).first() or AreaFactory(
            name=WANTED_BOARD_SPEC_PLACE
        )
        profile = get_room_profile(room)
        profile.area = area
        profile.save()
        RoomFeatureInstance.objects.get_or_create(
            room_profile=profile, defaults={"feature_kind": ensure_notice_board_kind(), "level": 1}
        )

        helper = _played_character(
            AccountDB.objects.get(username=username), WANTED_BOARD_SPEC_HELPER, room
        )
        held_account, held_name = WANTED_BOARD_SPEC_HELD
        held = _played_character(_account_named(held_account), held_name, room)
        persona = held.roster_entry.character_sheet.primary_persona
        case = JusticeCase.objects.filter(persona=persona, area=area).first()
        if case is None:
            realm, _ = Realm.objects.get_or_create(name=WANTED_BOARD_SPEC_PLACE)
            case = JusticeCase.objects.create(
                persona=persona,
                area=area,
                society=SocietyFactory(name="The Assize Wardens", realm=realm),
                prosecution_weight=100,
            )
        ExculpatoryEvidence.objects.filter(case=case).delete()

    return WantedBoardSeed(
        character_name=helper.roster_entry.character_sheet.character.db_key,
        held_name=persona.name,
        case_id=case.pk,
    )


@dataclass(frozen=True)
class GlimpseSpecSeed:
    """What `frontend/e2e/glimpse-cards.spec.ts` reads back (#5292)."""

    draft_id: int
    beginning_id: int
    #: The Tone answer the admin step opens, and a card with no line to offer under it.
    tone_tag_id: int
    spare_card_id: int
    witness_tag_id: int
    #: The Choosing's one answer, open only to a path the draft is not on.
    choosing_tag_id: int
    #: Roster entry ids of the two characters the account plays: one whose Glimpse was
    #: left for after creation, one with no memory of it.
    later_entry_id: int
    later_sheet_id: int
    amnesiac_entry_id: int
    amnesiac_sheet_id: int
    staff_username: str
    staff_password: str


def _glimpse_spec_catalogue() -> None:
    """The answers, their cards and the card that marks a lost Glimpse, made once."""
    from world.character_creation.constants import OfferChapter  # noqa: PLC0415
    from world.character_creation.models import DistinctionOffer  # noqa: PLC0415
    from world.classes.factories import PathFactory  # noqa: PLC0415
    from world.classes.models import PathStage  # noqa: PLC0415
    from world.distinctions.factories import (  # noqa: PLC0415
        DistinctionCategoryFactory,
        DistinctionEffectFactory,
        DistinctionFactory,
    )
    from world.distinctions.models import Distinction  # noqa: PLC0415
    from world.magic.constants import GLIMPSE_MEMORY_MARKED  # noqa: PLC0415
    from world.magic.models import GlimpseTag  # noqa: PLC0415
    from world.mechanics.factories import ModifierTargetFactory  # noqa: PLC0415

    category = DistinctionCategoryFactory(name="Glimpse", slug="glimpse")
    for order, (axis, name, description, card_name, target) in enumerate(_GLIMPSE_SPEC_ANSWERS):
        tag, _ = GlimpseTag.objects.get_or_create(
            slug=f"spec-{name.lower()}",
            defaults={"axis": axis, "name": name, "description": description, "sort_order": order},
        )
        if not card_name or DistinctionOffer.objects.filter(glimpse_tag=tag).exists():
            continue
        card = Distinction.objects.filter(name=card_name).first() or DistinctionFactory(
            name=card_name,
            slug=f"spec-{card_name.lower().replace(' ', '-')}",
            category=category,
            cost_per_rank=20,
            description=f"What {name.lower()} left in you.",
        )
        DistinctionEffectFactory(
            distinction=card, target=ModifierTargetFactory(name=target), value_per_rank=1
        )
        DistinctionOffer.objects.create(
            distinction=card, chapter=OfferChapter.GLIMPSE, glimpse_tag=tag
        )
    mystery = Distinction.objects.filter(name=GLIMPSE_SPEC_MYSTERY).first() or DistinctionFactory(
        name=GLIMPSE_SPEC_MYSTERY,
        slug="spec-glimpse-mystery",
        category=category,
        cost_per_rank=0,
        description="Your Glimpse is a mystery.",
    )
    for state in GLIMPSE_MEMORY_MARKED:
        DistinctionOffer.objects.get_or_create(
            distinction=mystery, chapter=OfferChapter.GLIMPSE, glimpse_memory=state
        )
    if not Distinction.objects.filter(name="Spare Card").exists():
        DistinctionFactory(name="Spare Card", slug="spec-spare-card", category=category)
    # The Choosing has one answer, open to one path the draft is not on, so the stage
    # shows the part only once staff open the answer to the draft's path. Set on every
    # run: the spec opens it in the admin.
    claimed, _ = GlimpseTag.objects.get_or_create(
        slug="spec-claimed",
        defaults={
            "axis": "CHOOSING",
            "name": "Claimed",
            "description": "Something chose you, and said so.",
            "sort_order": len(_GLIMPSE_SPEC_ANSWERS),
        },
    )
    claimed.paths.set([PathFactory(name="Chosen Path", stage=PathStage.PROSPECT, minimum_level=1)])


def seed_glimpse_spec(*, username: str) -> GlimpseSpecSeed:  # noqa: PLR0915 - draft and two sheets
    """A Gift-stage draft with a Glimpse to answer, and two characters to finish one on (#5292).

    The catalogue holds two answers each for Trigger, The Reflection and Consequence and
    three for Tone, every one with a card except Grief, plus two Witness & Secrecy answers
    that give none and one answer to The Choosing that only another path may give;
    "Glimpse Mystery" marks a blackout and no memory. *username*'s draft is at the Gift
    stage with nothing of the Glimpse chosen, on a beginning that remembers its
    Glimpse. The account also plays Maren Vosk, whose Glimpse was left for after creation
    (nothing written, no card), and Oriel Thane, who has no memory of theirs and holds the
    marking card. A staff account opens the admin and the staff sheet editor. Run again, it
    puts the draft and both characters back as they started.
    """
    from allauth.account.models import EmailAddress  # noqa: PLC0415
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.objects.models import ObjectDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from world.character_creation.models import (  # noqa: PLC0415
        CGExplanation,
        CharacterDraft,
        DistinctionOffer,
    )
    from world.character_creation.offers import reconcile_offer_picks  # noqa: PLC0415
    from world.distinctions.models import CharacterDistinction, Distinction  # noqa: PLC0415
    from world.distinctions.services import grant_distinction  # noqa: PLC0415
    from world.distinctions.types import DistinctionOrigin  # noqa: PLC0415
    from world.magic.constants import GlimpseMemory  # noqa: PLC0415
    from world.magic.factories import CharacterAuraFactory  # noqa: PLC0415
    from world.magic.models import CharacterAura, CharacterGlimpseTag, GlimpseTag  # noqa: PLC0415
    from world.magic.services.glimpse import refresh_glimpse_state  # noqa: PLC0415
    from world.progression.models import CharacterPathHistory  # noqa: PLC0415

    account = AccountDB.objects.get(username=username)
    staff_password = secrets.token_urlsafe(18)
    with transaction.atomic():
        _glimpse_spec_catalogue()
        draft = CharacterDraft.objects.get(pk=_strength_spec_draft(account))
        draft.draft_data = {
            key: value
            for key, value in draft.draft_data.items()
            if key not in ("glimpse_tag_ids", "glimpse_memory", "glimpse_story", "distinctions")
        }
        draft.save()
        beginning = draft.selected_beginnings
        if beginning.no_glimpse_memory:
            beginning.no_glimpse_memory = False
            beginning.save()
        # The spec writes Tone's explanation and a card under Grief through the admin.
        CGExplanation.objects.filter(key="glimpse_axis_tone_explanation").delete()
        DistinctionOffer.objects.filter(distinction__name="Spare Card").delete()
        # The spec pastes "Pasted Card" under Grief; a pasted row whose card exists is
        # skipped, so the card of an earlier run is removed with its line.
        Distinction.objects.filter(name="Pasted Card").delete()
        reconcile_offer_picks(draft)

        room = ObjectDB.objects.filter(
            db_key=GLIMPSE_SPEC_ROOM, db_typeclass_path="typeclasses.rooms.Room"
        ).first() or create.create_object("typeclasses.rooms.Room", key=GLIMPSE_SPEC_ROOM)
        mystery = Distinction.objects.get(name=GLIMPSE_SPEC_MYSTERY)
        entries = {}
        for name, memory in (
            (GLIMPSE_SPEC_LATER, GlimpseMemory.REMEMBERED),
            (GLIMPSE_SPEC_AMNESIAC, GlimpseMemory.NO_MEMORY),
        ):
            entry = _played_character(account, name, room).roster_entry
            sheet = entry.character_sheet
            aura = CharacterAura.objects.filter(character=sheet).first() or CharacterAuraFactory(
                character=sheet
            )
            CharacterGlimpseTag.objects.filter(aura=aura).delete()
            del aura.cached_glimpse_tags
            aura.glimpse_story = ""
            aura.glimpse_memory = memory
            aura.save()
            refresh_glimpse_state(aura)
            CharacterDistinction.objects.filter(character=sheet).delete()
            del sheet.cached_distinctions
            # A character out of creation is on a path, and the sheet's editor offers the
            # answers that path can give: the draft's own, so not The Choosing's.
            CharacterPathHistory.objects.get_or_create(character=sheet, path=draft.selected_path)
            if memory == GlimpseMemory.NO_MEMORY:
                grant_distinction(sheet, mystery, origin=DistinctionOrigin.CHARACTER_CREATION)
            entries[name] = entry

        staff = AccountDB.objects.filter(username=GLIMPSE_SPEC_STAFF).first()
        if staff is None:
            staff = create.create_account(
                GLIMPSE_SPEC_STAFF, "glimpse_staff@example.com", staff_password
            )
        staff.set_password(staff_password)
        staff.is_staff = True
        staff.is_superuser = True
        staff.save()
        EmailAddress.objects.update_or_create(
            user=staff,
            email="glimpse_staff@example.com",
            defaults={"primary": True, "verified": True},
        )

    return GlimpseSpecSeed(
        draft_id=draft.pk,
        beginning_id=beginning.pk,
        tone_tag_id=GlimpseTag.objects.get(slug="spec-grief").pk,
        spare_card_id=Distinction.objects.get(name="Spare Card").pk,
        witness_tag_id=GlimpseTag.objects.get(slug="spec-public").pk,
        choosing_tag_id=GlimpseTag.objects.get(slug="spec-claimed").pk,
        later_entry_id=entries[GLIMPSE_SPEC_LATER].pk,
        later_sheet_id=entries[GLIMPSE_SPEC_LATER].character_sheet.pk,
        amnesiac_entry_id=entries[GLIMPSE_SPEC_AMNESIAC].pk,
        amnesiac_sheet_id=entries[GLIMPSE_SPEC_AMNESIAC].character_sheet.pk,
        staff_username=GLIMPSE_SPEC_STAFF,
        staff_password=staff_password,
    )


@dataclass(frozen=True)
class TraditionTeachingSeed:
    """What `frontend/e2e/evidence/tradition-teaching-5326.spec.ts` reads back (#5326)."""

    good_tradition_id: int
    good_tradition_name: str
    evil_tradition_id: int
    evil_tradition_name: str
    config_id: int
    modifier_target_id: int
    distinction_id: int
    unbound_distinction_id: int
    evil_role_id: int
    evil_course_id: int
    #: The role the trainer players talk to: it fronts a house, so a course can be taken.
    trainer_role_id: int
    #: A Villainy course on a role whose Tradition does not teach it (authored before the rule).
    lantern_course_id: int
    #: A Villainy course on a role that names no Tradition (authored before the rule).
    bare_course_id: int
    trainer_name: str
    entry_id: int
    character_id: int
    character_name: str
    draft_id: int
    mentor_good: str
    mentor_unrated: str
    mentor_rated: str
    staff_username: str
    staff_password: str
    #: Wren's own other character, played by the same account (a refused mentor).
    own_alt_name: str
    #: The account that plays Drusa Kell and Aldric Voss, who answers their requests.
    mentor_username: str
    mentor_password: str
    mentor_entry_id: int
    #: The game master account: it plays gm_character_name and holds two NPCs.
    gm_username: str
    gm_password: str
    gm_entry_id: int
    gm_character_name: str
    npc_cannot_teach: str
    npc_declined: str
    #: Students of the mentors and the game master, and the allocation each one's row answers.
    student_of_aldric: str
    student_taught: str
    student_of_vey: str
    student_of_ilsa: str
    #: A student of the Cinder Court, played by its own account in the Cinder Hall.
    cinder_username: str
    cinder_password: str
    cinder_character_name: str
    #: A student of the Good Tradition whose Gift and aura fit the Cinder Court.
    veil_username: str
    veil_password: str
    veil_character_name: str
    wren_allocation_id: int
    aldric_allocation_id: int
    taught_allocation_id: int
    vey_allocation_id: int
    ilsa_allocation_id: int


#: Invented names for the #5326 evidence run. No game character, Tradition or trainer.
TEACHING_GOOD = "The Lantern Concord"
TEACHING_EVIL = "The Cinder Court"
TEACHING_CHARACTER = "Wren Alder"
TEACHING_TRAINER = "Magister Corvin Hale"
TEACHING_MENTOR_GOOD = "Aldric Voss"
TEACHING_MENTOR_UNRATED = "Ysolde Marsh"
TEACHING_MENTOR_RATED = "Drusa Kell"
TEACHING_ROOM = "The Cinder Hall"
TEACHING_STAFF = "teaching_staff"
TEACHING_COURSE = "Villainy course"
TEACHING_STYLE = "Thornwall Guard"
TEACHING_ACADEMY = "The Cinder Academy"
TEACHING_OWN_ALT = "Mira Alder"
TEACHING_MENTOR_ACCOUNT = "teaching_mentor"
TEACHING_CINDER_ACCOUNT = "teaching_cinder"
TEACHING_VEIL_ACCOUNT = "teaching_veil"
TEACHING_VEIL_STUDENT = "Nerys Vane"
TEACHING_VEIL_GIFT = "Ashen Veil"
TEACHING_GM_ACCOUNT = "teaching_gm"
TEACHING_GM_CHARACTER = "Nessa Pryor"
#: Two NPCs the game master account holds: one has no Occult rating, one is declined.
TEACHING_NPC_CANNOT_TEACH = "Magister Vey"
TEACHING_NPC_DECLINED = "Warden Ilsa Tarn"
TEACHING_STUDENT_OF_ALDRIC = "Tamsin Reeve"
TEACHING_STUDENT_TAUGHT = "Marek Tolle"
TEACHING_STUDENT_OF_VEY = "Odalys Fenn"
TEACHING_STUDENT_OF_ILSA = "Bram Sorrel"
#: The rating a mentor holds in the skill, and the AP the weekly purse holds.
TEACHING_MENTOR_RATING = 11
TEACHING_WEEKLY_AP = 6


def _require_throwaway_database() -> None:
    """Refuse unless both ``DATABASE_URL`` and the live connection name an ``rt_`` database."""
    import os  # noqa: PLC0415
    from urllib.parse import urlparse  # noqa: PLC0415

    from django.db import connection  # noqa: PLC0415

    named = {
        "DATABASE_URL": urlparse(os.environ.get("DATABASE_URL", "")).path.lstrip("/"),
        "the connected database": str(connection.settings_dict["NAME"]),
    }
    for source, name in named.items():
        if not name.startswith("rt_"):
            msg = f"Refusing to seed: {source} names {name!r}, not a throwaway rt_ database."
            raise RuntimeError(msg)


def _teaching_staff_account() -> tuple[AccountDB, str]:
    """The staff superuser for the admin screens, with a fresh password, linked to a contributor.

    The Distinction Builder shows setup guidance, not its form, to an account with no
    linked contributor, so the account gets one.
    """
    from allauth.account.models import EmailAddress  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.contributors.models import ContentContributor  # noqa: PLC0415

    staff_password = secrets.token_urlsafe(18)
    staff = AccountDB.objects.filter(username=TEACHING_STAFF).first()
    if staff is None:
        staff = create.create_account(TEACHING_STAFF, "teaching_staff@example.com", staff_password)
    staff.set_password(staff_password)
    staff.is_staff = True
    staff.is_superuser = True
    staff.save()
    EmailAddress.objects.update_or_create(
        user=staff,
        email="teaching_staff@example.com",
        defaults={"primary": True, "verified": True},
    )
    contributor, _ = ContentContributor.objects.get_or_create(name="Teaching Staff")
    player_data, _ = PlayerData.objects.get_or_create(account=staff)
    if player_data.contributor_id != contributor.pk:
        player_data.contributor = contributor
        player_data.save(update_fields=["contributor"])
    return staff, staff_password


def _teaching_skills() -> dict[str, object]:
    """Heroism, Reflection and Villainy as Magic skills linked to their affinities, and Occult.

    Explicit rows: Heroism to Celestial, Reflection to Primal, Villainy to Abyssal; Occult is
    an ordinary Magic skill every Tradition offers.
    """
    from world.magic.models import Affinity  # noqa: PLC0415
    from world.skills.models import Skill  # noqa: PLC0415
    from world.traits.models import TraitCategory  # noqa: PLC0415

    celestial, primal, abyssal = _canonical_affinities()
    skills: dict[str, object] = {}
    rows = (
        ("Heroism", TraitCategory.MAGIC, celestial, "Magic worked for those who cannot repay it."),
        ("Reflection", TraitCategory.MAGIC, primal, "Magic worked from what the caster feels."),
        ("Villainy", TraitCategory.MAGIC, abyssal, "Magic worked at another's cost."),
        ("Occult", TraitCategory.MAGIC, None, "The ordinary study of hidden things."),
        (
            TEACHING_STYLE,
            TraitCategory.MAGIC,
            None,
            "The fighting style's own skill: a shield-bearer's patience in the brambles.",
        ),
    )
    for name, category, affinity, tooltip in rows:
        skill = Skill.objects.filter(name=name).first()
        if skill is None:
            skill = Skill.objects.create(name=name, category=category, tooltip=tooltip)
        skills[name] = skill
        if affinity is not None and affinity.skill_id != skill.pk:
            affinity.skill = skill
            affinity.save()
    Affinity.objects.clear_cache()
    return skills


def _teaching_traditions(skills: dict[str, object]) -> tuple[object, object]:
    """The Good Tradition (teaches Heroism) and the Evil one (teaches Villainy)."""
    from world.magic.models import Tradition  # noqa: PLC0415

    rows = (
        (
            TEACHING_GOOD,
            "Lantern-keepers hold that a flame is lit to be carried to someone else. "
            "Their teachers insist the student carry it first.",
            0,
            skills["Heroism"],
        ),
        (
            TEACHING_EVIL,
            "The Cinder Court teaches that a fire is only worth what it burns. "
            "Its masters take no student who flinches.",
            1,
            skills["Villainy"],
        ),
    )
    made = []
    for name, description, sort_order, taught in rows:
        tradition = Tradition.objects.filter(name=name).first()
        if tradition is None:
            tradition = Tradition.objects.create(
                name=name, description=description, sort_order=sort_order
            )
        tradition.taught_skills.set([taught])
        made.append(tradition)
    return made[0], made[1]


def _teaching_levers_and_training() -> tuple[object, object]:
    """The self-teaching target and its distinction, and the Tradition Training distinction.

    Returns (target, prodigy distinction). The Tradition Training distinction carries the
    Magic training points the creation step spends (30 a rank).
    """
    from world.character_creation.constants import (  # noqa: PLC0415
        CG_MODIFIER_CATEGORY,
        MAGIC_TRAINING_POINTS_TARGET,
    )
    from world.distinctions.models import (  # noqa: PLC0415
        Distinction,
        DistinctionCategory,
        DistinctionEffect,
    )
    from world.mechanics.constants import (  # noqa: PLC0415
        SELF_TEACHING_CATEGORY_NAME,
        SELF_TEACHING_TARGET_NAME,
    )
    from world.mechanics.models import ModifierCategory, ModifierTarget  # noqa: PLC0415

    teaching = (
        "Teaching herself magic: a positive total lets the character allocate weekly "
        "training on a Magic skill with no mentor. Yes or no; a larger value adds nothing."
    )
    lever_category, _ = ModifierCategory.objects.get_or_create(
        name=SELF_TEACHING_CATEGORY_NAME, defaults={"description": teaching}
    )
    target, _ = ModifierTarget.objects.get_or_create(
        category=lever_category,
        name=SELF_TEACHING_TARGET_NAME,
        defaults={"description": teaching},
    )
    training_category, _ = ModifierCategory.objects.get_or_create(
        name=CG_MODIFIER_CATEGORY,
        defaults={"description": "Numbers a character-creation pick adds to a stage."},
    )
    training_target, _ = ModifierTarget.objects.get_or_create(
        category=training_category,
        name=MAGIC_TRAINING_POINTS_TARGET,
        defaults={"description": "Magic skill points a stance adds to the Gift stage."},
    )
    category, _ = DistinctionCategory.objects.get_or_create(
        name="Magical Gifts", defaults={"slug": "magical-gifts", "description": "Gifts."}
    )
    prodigy, _ = Distinction.objects.get_or_create(
        name="Hedge-born Prodigy",
        defaults={
            "slug": "hedge-born-prodigy",
            "category": category,
            "description": "She taught herself magic before anyone could tell her not to.",
            "cost_per_rank": 5,
            "max_rank": 1,
        },
    )
    DistinctionEffect.objects.get_or_create(
        distinction=prodigy, target=target, defaults={"value_per_rank": 1}
    )
    training, _ = Distinction.objects.get_or_create(
        name="Tradition Training",
        defaults={
            "slug": "tradition-training",
            "category": category,
            "description": "Years of schooling under a Tradition's masters.",
            "cost_per_rank": 1,
            "max_rank": 2,
        },
    )
    DistinctionEffect.objects.get_or_create(
        distinction=training, target=training_target, defaults={"value_per_rank": 30}
    )
    return target, prodigy


def _teaching_unbound(target: object) -> object:
    """The Unbound drawback: a distinction carrying one effect on the self-teaching target.

    Returns the distinction. It reimburses points (a drawback), sits in its own category, and
    carries the same value-1 effect as Hedge-born Prodigy, so a character who holds it may
    allocate a magical skill with no mentor. Safe to run twice.
    """
    from world.distinctions.models import (  # noqa: PLC0415
        Distinction,
        DistinctionCategory,
        DistinctionEffect,
    )

    category, _ = DistinctionCategory.objects.get_or_create(
        name="Drawbacks", defaults={"slug": "drawbacks", "description": "Costs a character bears."}
    )
    unbound, _ = Distinction.objects.get_or_create(
        name="Unbound",
        defaults={
            "slug": "unbound",
            "category": category,
            "description": "She belongs to no school and answers to no master.",
            "cost_per_rank": -5,
            "max_rank": 1,
        },
    )
    DistinctionEffect.objects.get_or_create(
        distinction=unbound, target=target, defaults={"value_per_rank": 1}
    )
    return unbound


def _teaching_trainer(skills: dict[str, object], good: object, evil: object) -> dict[str, object]:
    """Two Academy master roles, a Villainy course on each, and the Cinder one placed in a room.

    The Cinder Court master teaches in the Cinder Hall. The Lantern Concord master carries a
    Villainy course written before the Tradition rule (made past the form's check, as a row
    authored earlier is): its admin page is refused on save.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from world.areas.services import get_room_profile  # noqa: PLC0415
    from world.checks.models import CheckCategory, CheckType  # noqa: PLC0415
    from world.npc_services.constants import OfferKind  # noqa: PLC0415
    from world.npc_services.models import (  # noqa: PLC0415
        Functionary,
        NPCRole,
        NPCServiceOffer,
        SkillCourseOfferDetails,
    )
    from world.societies.factories import OrganizationFactory  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415

    check_category, _ = CheckCategory.objects.get_or_create(name="Magic")
    check_type = CheckType.objects.filter(name="Study a magical skill").first()
    if check_type is None:
        check_type = CheckType.objects.create(name="Study a magical skill", category=check_category)
    room = ObjectDB.objects.filter(
        db_key=TEACHING_ROOM, db_typeclass_path="typeclasses.rooms.Room"
    ).first() or create.create_object("typeclasses.rooms.Room", key=TEACHING_ROOM)

    courses: dict[str, object] = {}
    for key, tradition in (("evil", evil), ("lantern", good), ("bare", None)):
        role, _ = NPCRole.objects.update_or_create(
            name="Academy master" if tradition is None else f"Academy master of {tradition.name}",
            defaults={
                "description": (
                    "A master who teaches no Tradition's manner."
                    if tradition is None
                    else f"A master who teaches in the manner of {tradition.name}."
                ),
                "teaches_tradition": tradition,
            },
        )
        offer, _ = NPCServiceOffer.objects.update_or_create(
            role=role,
            label=TEACHING_COURSE,
            defaults={"kind": OfferKind.SKILL_COURSE, "is_final": True, "ap_cost": 0},
        )
        course, _ = SkillCourseOfferDetails.objects.update_or_create(
            offer=offer,
            defaults={
                "skill": skills["Villainy"],
                "total_development": 60,
                "session_development": 10,
                "session_ap_cost": 2,
                "coin_cost": 100,
                "check_type": check_type,
                "check_difficulty_level": 2,
            },
        )
        courses[key] = course
        courses[f"{key}_role"] = role
    # The trainer players meet is a fourth role, named for her and fronting a house, because
    # enrolling charges coin to the role's house and refuses a role with none. The three
    # roles above stay house-less, as the admin screens draw them.
    academy = Organization.objects.filter(name=TEACHING_ACADEMY).first() or OrganizationFactory(
        name=TEACHING_ACADEMY, description="The house the Cinder Court's trainers teach for."
    )
    trainer_role, _ = NPCRole.objects.update_or_create(
        name=TEACHING_TRAINER,
        defaults={
            "description": f"A master who teaches in the manner of {evil.name}.",
            "teaches_tradition": evil,
            "faction_affiliation": academy,
        },
    )
    trainer_offer, _ = NPCServiceOffer.objects.update_or_create(
        role=trainer_role,
        label=TEACHING_COURSE,
        defaults={"kind": OfferKind.SKILL_COURSE, "is_final": True, "ap_cost": 0},
    )
    SkillCourseOfferDetails.objects.update_or_create(
        offer=trainer_offer,
        defaults={
            "skill": skills["Villainy"],
            "total_development": 60,
            "session_development": 10,
            "session_ap_cost": 2,
            "coin_cost": 100,
            "check_type": check_type,
            "check_difficulty_level": 2,
        },
    )
    Functionary.objects.filter(role=courses["evil_role"]).delete()
    Functionary.objects.update_or_create(
        role=trainer_role,
        room=get_room_profile(room),
        defaults={"name_override": TEACHING_TRAINER},
    )
    courses["trainer_role"] = trainer_role
    courses["room"] = room
    return courses


def _teaching_character(
    name: str,
    *,
    pronoun: str = "them",
    player: AccountDB | None = None,
    npc: bool = False,
    room: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - a factory character's location
) -> object:
    """The roster entry of the character *name*, made once, with her object pronoun set.

    With *player* the account holds her open tenure (and, unless *npc*, plays her: the
    account is her puppeting account and she carries the playable lock). With *npc* she
    stands on the NPC shelf, as a character a game master holds does. With *room* a character
    a player plays stands in it. Safe to run twice: an entry found by name is kept (one held
    by a player is preferred over a plain one of the same name), a tenure held by another
    account is handed to *player*, and the account is set again on a character it plays.
    """
    from django.db.models import Exists, OuterRef  # noqa: PLC0415

    from evennia_extensions.factories import CharacterFactory  # noqa: PLC0415
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.roster.factories import (  # noqa: PLC0415
        RosterEntryFactory,
        RosterTenureFactory,
    )
    from world.roster.models import RosterEntry, RosterTenure  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415
    from world.roster.seeds import ensure_rosters  # noqa: PLC0415

    held = RosterTenure.objects.filter(roster_entry=OuterRef("pk"), end_date__isnull=True)
    entry = (
        RosterEntry.objects.filter(character_sheet__character__db_key=name)
        .annotate(is_held=Exists(held))
        .order_by("-is_held", "pk")
        .first()
    )
    if entry is None:
        character = CharacterFactory(db_key=name)
        entry = RosterEntryFactory(character_sheet=CharacterSheetFactory(character=character))
    sheet = entry.character_sheet
    sheet.pronoun_object = pronoun
    sheet.save(update_fields=["pronoun_object"])
    if npc and entry.roster.roster_type != RosterType.NPC:
        entry.roster = ensure_rosters()[RosterType.NPC]
        entry.save(update_fields=["roster"])
    if player is not None:
        player_data, _ = PlayerData.objects.get_or_create(account=player)
        tenure = RosterTenure.objects.filter(roster_entry=entry, end_date__isnull=True).first()
        if tenure is None:
            RosterTenureFactory(
                roster_entry=entry, player_data=player_data, player_number=1, end_date=None
            )
            if not npc:
                player.at_post_create_character(sheet.character)
        elif tenure.player_data_id != player_data.pk:
            tenure.player_data = player_data
            tenure.save(update_fields=["player_data"])
        if not npc:
            # A character that was played in the game has its account cleared when the
            # player disconnects; the Messages list reads that column, so it is set again.
            character = sheet.character
            character.db_account = player
            if room is not None:
                character.location = room
            character.save()
    return entry


def _teaching_mentor(
    name: str,
    tradition: object,
    rating: tuple[object, int] | None,
    *,
    player: AccountDB | None = None,
    npc: bool = False,
) -> object:
    """A character called *name* in *tradition*, holding *rating* (a skill and a value) or none.

    Returns her roster entry. *player* and *npc* are as in ``_teaching_character``.
    """
    from world.magic.models import CharacterTradition  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415

    entry = _teaching_character(name, player=player, npc=npc)
    sheet = entry.character_sheet
    CharacterTradition.objects.get_or_create(character=sheet, tradition=tradition, left_at=None)
    if rating is not None:
        skill, value = rating
        CharacterTraitValue.objects.update_or_create(
            character=sheet, trait=skill, defaults={"value": value}
        )
    return entry


def _teaching_player_account(username: str) -> tuple[AccountDB, str]:
    """A player account with a verified email and a fresh password, made once.

    The password is reset on every run and returned, so the spec reads it from the seed's
    result. The account is not staff: what it may answer for comes from the characters it plays.
    """
    from allauth.account.models import EmailAddress  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415

    password = secrets.token_urlsafe(18)
    email = f"{username}@example.com"
    account = AccountDB.objects.filter(username=username).first()
    if account is None:
        account = create.create_account(username, email, password)
    account.set_password(password)
    account.save()
    PlayerData.objects.get_or_create(account=account)
    EmailAddress.objects.update_or_create(
        user=account, email=email, defaults={"primary": True, "verified": True}
    )
    return account, password


def _teaching_request(
    student: object, skill: object, mentor_entry: object, ap: int, *, agreed: bool
) -> int:
    """One training allocation of *student* naming *mentor_entry*'s character; returns its id.

    Reset to the asked state (or, with *agreed*, the agreed one) on every run, so a mentor's
    answer in an earlier spec run does not leave the row decided.
    """
    from django.utils import timezone  # noqa: PLC0415

    from world.skills.models import TrainingAllocation  # noqa: PLC0415

    allocation, _ = TrainingAllocation.objects.update_or_create(
        character=student,
        skill=skill,
        defaults={
            "mentor": mentor_entry.character_sheet.primary_persona,
            "ap_amount": ap,
            "mentor_accepted_at": timezone.now() if agreed else None,
        },
    )
    # A same-named character an earlier run of this seed left behind asks nobody now.
    TrainingAllocation.objects.filter(
        character__character__db_key=student.character.db_key, skill=skill
    ).exclude(character=student).delete()
    return allocation.pk


def _teaching_trainee(account: AccountDB, room: object, good: object) -> object:
    """Wren Alder: played by *account* in the Cinder Hall, of the Good Tradition, 6 AP to spend.

    *account* also plays Mira Alder, whom Wren may not name as a mentor, and Tamsin Reeve.
    Returns Wren's roster entry, her selected character. Her weekly training starts empty on
    every run.
    """
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.action_points.models import ActionPointConfig, ActionPointPool  # noqa: PLC0415
    from world.magic.models import CharacterTradition  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.skills.models import TrainingAllocation  # noqa: PLC0415

    tenure = _played_character(account, TEACHING_CHARACTER, room)
    entry = tenure.roster_entry
    sheet = entry.character_sheet
    sheet.pronoun_subject = "she"
    sheet.pronoun_object = "her"
    sheet.pronoun_possessive = "her"
    sheet.save(update_fields=["pronoun_subject", "pronoun_object", "pronoun_possessive"])
    # Her player's other character, for the mentor she may not name.
    alt = _played_character(account, TEACHING_OWN_ALT, room)
    # And Tamsin Reeve, who asked Aldric Voss: the narrative lines she is sent (a mentor's
    # answer) land in this account's Messages, so the page shows them.
    _teaching_character(TEACHING_STUDENT_OF_ALDRIC, pronoun="her", player=account, room=room)
    # The Messages list reads each character's account, which the game clears when the player
    # disconnects, so a second run sets it again on the characters this account plays.
    for played in (sheet.character, alt.roster_entry.character_sheet.character):
        played.db_account = account
        played.save()
    set_selected_entry(PlayerData.objects.get(account=account), entry)
    CharacterTradition.objects.get_or_create(character=sheet, tradition=good, left_at=None)
    ActionPointConfig.objects.update_or_create(
        name="Default", defaults={"is_active": True, "weekly_regen": TEACHING_WEEKLY_AP}
    )
    pool = ActionPointPool.get_or_create_for_character(sheet.character)
    pool.current = TEACHING_WEEKLY_AP
    pool.save()
    TrainingAllocation.objects.filter(character=sheet).delete()
    return entry


def _teaching_draft(  # noqa: PLR0915 - the whole Gift stage world, one row after another
    account: AccountDB,
    skills: dict[str, object],
    good: object,
    evil: object,
) -> int:
    """The account's creation draft at the Gift stage, the Good Tradition chosen and offered.

    Both Traditions are offered by the draft's Beginning. The draft holds a gift, a technique,
    one Primal feeling and the Tradition Training distinction, with 10 points each on
    Reflection and Heroism, so the training step is open with points left to spend. Reset on
    every run.
    """
    from decimal import Decimal  # noqa: PLC0415

    from world.character_creation.constants import Stage, TraditionState  # noqa: PLC0415
    from world.character_creation.factories import (  # noqa: PLC0415
        make_unknown_upbringing,
        single_resonance_weights,
    )
    from world.character_creation.models import (  # noqa: PLC0415
        Beginnings,
        BeginningTradition,
        CharacterDraft,
        OriginTemplate,
        StartingArea,
        TraditionStateLine,
    )
    from world.character_creation.tests.finalization_fixtures import DEFAULT_STATS  # noqa: PLC0415
    from world.character_sheets.models import Gender  # noqa: PLC0415
    from world.classes.factories import PathFactory  # noqa: PLC0415
    from world.classes.models import Path, PathStage  # noqa: PLC0415
    from world.covenants.constants import DefenseStyle  # noqa: PLC0415
    from world.covenants.models import CombatStyle  # noqa: PLC0415
    from world.distinctions.models import Distinction  # noqa: PLC0415
    from world.distinctions.types import build_distinction_entry  # noqa: PLC0415
    from world.forms.models import Build, HeightBand  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        EffectTypeFactory,
        GiftFactory,
        PathGiftGrantFactory,
        TechniqueFactory,
        TraditionGiftGrantFactory,
        primal_resonance,
    )
    from world.magic.models import Gift, Resonance, Technique  # noqa: PLC0415
    from world.magic.models.grants import PathGiftGrant, TraditionGiftGrant  # noqa: PLC0415
    from world.magic.seeds_cast import get_standalone_cast_template  # noqa: PLC0415
    from world.realms.models import Realm  # noqa: PLC0415
    from world.roster.seeds import ensure_rosters  # noqa: PLC0415
    from world.seeds.modifier_values import seed_pool_and_cap_lanes  # noqa: PLC0415
    from world.species.models import Species  # noqa: PLC0415
    from world.tarot.constants import ArcanaType  # noqa: PLC0415
    from world.tarot.models import TarotCard  # noqa: PLC0415
    from world.traits.models import Trait, TraitType  # noqa: PLC0415

    ensure_rosters()
    seed_pool_and_cap_lanes()
    realm, _ = Realm.objects.get_or_create(
        name="Lantern Marches", defaults={"description": "A place to begin."}
    )
    area, _ = StartingArea.objects.get_or_create(
        name="Lantern Marches Area",
        defaults={
            "description": "A place to begin.",
            "realm": realm,
            "access_level": StartingArea.AccessLevel.ALL,
        },
    )
    species, _ = Species.objects.get_or_create(
        name="Marchfolk", defaults={"description": "People."}
    )
    gender, _ = Gender.objects.get_or_create(
        key="teaching_gender", defaults={"display_name": "Teaching Gender"}
    )
    tarot, _ = TarotCard.objects.get_or_create(
        name="Lantern Fool",
        defaults={"arcana_type": ArcanaType.MAJOR, "rank": 0, "latin_name": "Fatui"},
    )
    beginnings, _ = Beginnings.objects.get_or_create(
        name="Marchborn",
        starting_area=area,
        defaults={"description": "A start.", "is_active": True},
    )
    beginnings.allowed_species.add(species)
    upbringing = OriginTemplate.objects.filter(
        beginning=beginnings, name="Unknown"
    ).first() or make_unknown_upbringing(beginnings)
    band, _ = HeightBand.objects.get_or_create(
        name="teaching_band",
        defaults={
            "display_name": "Teaching Band",
            "min_inches": 700,
            "max_inches": 800,
            "weight_min": None,
            "weight_max": None,
            "is_cg_selectable": True,
        },
    )
    build, _ = Build.objects.get_or_create(
        name="teaching_build",
        defaults={
            "display_name": "Teaching Build",
            "weight_factor": Decimal("1.0"),
            "is_cg_selectable": True,
        },
    )
    stats = dict(DEFAULT_STATS)
    for stat_name in stats:
        Trait.objects.get_or_create(
            name=stat_name, defaults={"trait_type": TraitType.STAT, "description": stat_name}
        )
    path = Path.objects.filter(name="Lantern Path").first() or PathFactory(
        name="Lantern Path", stage=PathStage.PROSPECT, minimum_level=1
    )
    gift = Gift.objects.filter(name="Lantern Gift").first() or GiftFactory(name="Lantern Gift")
    path_grant = PathGiftGrant.objects.filter(path=path, gift=gift).first() or PathGiftGrantFactory(
        path=path, gift=gift
    )
    technique = Technique.objects.filter(name="Lantern Pool Technique").first() or TechniqueFactory(
        name="Lantern Pool Technique",
        gift=gift,
        effect_type=EffectTypeFactory(name="Lantern Effect Type"),
        action_template=get_standalone_cast_template(),
    )
    path_grant.starter_techniques.set([technique])
    TraditionStateLine.objects.get_or_create(
        state=TraditionState.LIVING_MASTERS, defaults={"entry_line": "Living masters"}
    )
    for order, tradition in enumerate((good, evil)):
        if not TraditionGiftGrant.objects.filter(tradition=tradition, gift=gift).exists():
            TraditionGiftGrantFactory(tradition=tradition, gift=gift)
        BeginningTradition.objects.get_or_create(
            beginning=beginnings,
            tradition=tradition,
            defaults={"sort_order": order, "state": TraditionState.LIVING_MASTERS},
        )
    resonance = Resonance.objects.filter(name="Hearthlight").first() or primal_resonance(
        name="Hearthlight"
    )
    training = Distinction.objects.get(name="Tradition Training")
    # A fighting style whose own skill the Lantern Concord teaches: the draft chose it, so the
    # training list offers its skill beside Reflection, Heroism and Occult.
    style = CombatStyle.objects.filter(name=TEACHING_STYLE).first() or CombatStyle.objects.create(
        name=TEACHING_STYLE,
        description="A shield held steady while the thorns do the arguing.",
        defense_style=DefenseStyle.GEAR_SOAK,
        armor_share_tenths=10,
        skill=skills[TEACHING_STYLE],
    )
    style.taught_by.add(good)

    draft = CharacterDraft.objects.filter(account=account).first()
    if draft is None:
        draft = CharacterDraft(account=account)
    draft.selected_area = area
    draft.selected_beginnings = beginnings
    draft.selected_origin_template = upbringing
    draft.selected_species = species
    draft.selected_gender = gender
    draft.selected_path = path
    draft.selected_tradition = good
    draft.selected_combat_style = style
    draft.age = 25
    draft.birthday_month = 6
    draft.birthday_day = 12
    draft.height_band = band
    draft.height_inches = 750
    draft.build = build
    draft.current_stage = Stage.GIFT
    draft.draft_data = {
        "first_name": "Wren",
        "description": "A character whose Tradition names its skills.",
        "stats": stats,
        "tarot_card_name": tarot.name,
        "tarot_reversed": False,
        "selected_gift_id": gift.pk,
        "selected_technique_ids": [technique.pk],
        "gift_resonance_weights": single_resonance_weights(resonance),
        "distinctions": [build_distinction_entry(training, 1)],
        "magic_skills": {str(skills["Reflection"].pk): 10, str(skills["Heroism"].pk): 10},
    }
    draft.save()
    return draft.pk


def _teaching_gift_student(
    account: AccountDB,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a factory character's location; no RoomProfile
    good: object,
    evil: object,
) -> object:
    """Nerys Vane: of the Good Tradition, holding the Major Gift Ashen Veil and an Abyssal aura.

    The Cinder Court favors Ashen Veil (a Gift grant) and the Abyssal affinity, and her aura is
    90% Abyssal, so the Cinder Court trainer's menu reads that the course fits her Gift and its
    affinity. Her own Tradition (the Good one) does not teach Villainy, so the menu also tells
    her the sessions are harder. *account* plays her in *room* and she is its selected
    character. Returns her roster entry. Safe to run twice.
    """
    from decimal import Decimal  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        CharacterAuraFactory,
        CharacterGiftFactory,
        GiftFactory,
        ensure_canonical_affinities,
    )
    from world.magic.models import CharacterAura, CharacterTradition  # noqa: PLC0415
    from world.magic.models.grants import TraditionGiftGrant  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415

    _celestial, _primal, abyssal = ensure_canonical_affinities()
    gift = GiftFactory(name=TEACHING_VEIL_GIFT, description="A veil of ash that hides a caster.")
    TraditionGiftGrant.objects.get_or_create(tradition=evil, gift=gift)
    evil.favored_affinities.add(abyssal)
    entry = _teaching_character(TEACHING_VEIL_STUDENT, pronoun="her", player=account, room=room)
    sheet = entry.character_sheet
    CharacterTradition.objects.get_or_create(character=sheet, tradition=good, left_at=None)
    CharacterGiftFactory(character=sheet, gift=gift)
    if not CharacterAura.objects.filter(character=sheet).exists():
        CharacterAuraFactory(
            character=sheet,
            celestial=Decimal("0.00"),
            primal=Decimal("10.00"),
            abyssal=Decimal("90.00"),
        )
    set_selected_entry(PlayerData.objects.get(account=account), entry)
    return entry


def seed_tradition_teaching_spec(*, username: str) -> TraditionTeachingSeed:
    """The rows `tradition-teaching-5326.spec.ts` photographs, in an `rt_` database only (#5326).

    Written from explicit values, in the shape the demo draws. Heroism, Reflection and
    Villainy are Magic skills linked to the Celestial, Primal and Abyssal affinities. The
    Lantern Concord (Good) teaches Heroism and the Cinder Court (Evil) teaches Villainy. Staff
    set an other-Tradition course difficulty of 3, the self-teaching target exists with a
    distinction carrying one effect on it, and the Cinder Court's Academy master teaches a
    Villainy course in the Cinder Hall. *username*'s account plays Wren Alder (of the
    Lantern Concord, 6 action points to spend) in that hall, and holds a creation draft at
    the Gift stage with the Lantern Concord chosen, and also plays Mira Alder.

    Mentoring (the mentor's agreement): Wren has asked Drusa Kell (Cinder Court, Villainy at
    11) to teach her Villainy and waits. A mentor account plays Drusa Kell and Aldric Voss
    (Lantern Concord, which does not teach Villainy), so its Mentoring card holds Wren's
    request, Tamsin Reeve's request to Aldric Voss, and Marek Tolle, whom Drusa already
    teaches. A game master account plays Nessa Pryor and holds two NPCs: Magister Vey (no
    Occult rating, asked by Odalys Fenn) and Warden Ilsa Tarn (asked by Bram Sorrel).
    Ysolde Marsh (Cinder Court, no Villainy rating) has no player. Tamsin Reeve is played by
    the test account, so a mentor's answer to her lands in the account's Messages. Marek Tolle
    has his own account and stands in the Cinder Hall, a student of the teaching Tradition. A
    third Villainy course sits on an Academy master whose role names no Tradition. Safe to
    run twice: rows are found by name, the accounts' passwords are reset, and every request
    above is put back to the state it is described in.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.magic.services.teaching_fit import get_teaching_config  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415

    _require_throwaway_database()
    staff, staff_password = _teaching_staff_account()
    account = AccountDB.objects.get(username=username)
    with transaction.atomic():
        skills = _teaching_skills()
        good, evil = _teaching_traditions(skills)
        target, prodigy = _teaching_levers_and_training()
        unbound = _teaching_unbound(target)
        config = get_teaching_config()
        config.other_tradition_course_difficulty = 3
        config.save(update_fields=["other_tradition_course_difficulty"])
        trainer = _teaching_trainer(skills, good, evil)
        mentor_account, mentor_password = _teaching_player_account(TEACHING_MENTOR_ACCOUNT)
        gm_account, gm_password = _teaching_player_account(TEACHING_GM_ACCOUNT)
        villainy, heroism, occult = skills["Villainy"], skills["Heroism"], skills["Occult"]
        # Aldric Voss (his Tradition does not teach Villainy) and Drusa Kell (it does, and she
        # is rated) are both played by the mentor account. Ysolde Marsh has no player.
        aldric = _teaching_mentor(TEACHING_MENTOR_GOOD, good, None, player=mentor_account)
        _teaching_mentor(TEACHING_MENTOR_UNRATED, evil, None)
        drusa = _teaching_mentor(
            TEACHING_MENTOR_RATED,
            evil,
            (villainy, TEACHING_MENTOR_RATING),
            player=mentor_account,
        )
        # The game master plays one ordinary character and holds two NPCs. Magister Vey has no
        # Occult rating, so she cannot agree. Warden Ilsa Tarn is rated in Heroism.
        gm_entry = _teaching_character(TEACHING_GM_CHARACTER, pronoun="her", player=gm_account)
        vey = _teaching_mentor(TEACHING_NPC_CANNOT_TEACH, good, None, player=gm_account, npc=True)
        ilsa = _teaching_mentor(
            TEACHING_NPC_DECLINED,
            good,
            (heroism, TEACHING_MENTOR_RATING),
            player=gm_account,
            npc=True,
        )
        entry = _teaching_trainee(account, trainer["room"], good)
        wren = entry.character_sheet
        # Marek Tolle (Cinder Court) is played by his own account in the Cinder Hall, so the
        # trainer's menu can be read as a student of the teaching Tradition.
        cinder_account, cinder_password = _teaching_player_account(TEACHING_CINDER_ACCOUNT)
        marek = _teaching_character(
            TEACHING_STUDENT_TAUGHT,
            pronoun="him",
            player=cinder_account,
            room=trainer["room"],
        )
        _teaching_mentor(TEACHING_STUDENT_TAUGHT, evil, None)
        set_selected_entry(PlayerData.objects.get(account=cinder_account), marek)
        veil_account, veil_password = _teaching_player_account(TEACHING_VEIL_ACCOUNT)
        _teaching_gift_student(veil_account, trainer["room"], good, evil)
        students = {
            name: _teaching_character(name, pronoun=pronoun).character_sheet
            for name, pronoun in (
                (TEACHING_STUDENT_OF_ALDRIC, "her"),
                (TEACHING_STUDENT_TAUGHT, "him"),
                (TEACHING_STUDENT_OF_VEY, "her"),
                (TEACHING_STUDENT_OF_ILSA, "him"),
            )
        }
        # Wren asked Drusa Kell and waits. The other rows are the requests the mentor
        # and the game master read: all asked, except one student Drusa already teaches.
        wren_allocation = _teaching_request(wren, villainy, drusa, 3, agreed=False)
        aldric_allocation = _teaching_request(
            students[TEACHING_STUDENT_OF_ALDRIC], villainy, aldric, 2, agreed=False
        )
        taught_allocation = _teaching_request(
            students[TEACHING_STUDENT_TAUGHT], villainy, drusa, 2, agreed=True
        )
        vey_allocation = _teaching_request(
            students[TEACHING_STUDENT_OF_VEY], occult, vey, 2, agreed=False
        )
        ilsa_allocation = _teaching_request(
            students[TEACHING_STUDENT_OF_ILSA], heroism, ilsa, 2, agreed=False
        )
        # Each answering account opens on one ordinary character of its own.
        for player, chosen in ((mentor_account, drusa), (gm_account, gm_entry)):
            set_selected_entry(PlayerData.objects.get(account=player), chosen)
        draft_id = _teaching_draft(account, skills, good, evil)
    return TraditionTeachingSeed(
        good_tradition_id=good.pk,
        good_tradition_name=good.name,
        evil_tradition_id=evil.pk,
        evil_tradition_name=evil.name,
        config_id=config.pk,
        modifier_target_id=target.pk,
        distinction_id=prodigy.pk,
        unbound_distinction_id=unbound.pk,
        evil_role_id=trainer["evil_role"].pk,
        evil_course_id=trainer["evil"].pk,
        trainer_role_id=trainer["trainer_role"].pk,
        lantern_course_id=trainer["lantern"].pk,
        bare_course_id=trainer["bare"].pk,
        trainer_name=TEACHING_TRAINER,
        entry_id=entry.pk,
        character_id=entry.character_sheet.character_id,
        character_name=TEACHING_CHARACTER,
        draft_id=draft_id,
        mentor_good=TEACHING_MENTOR_GOOD,
        mentor_unrated=TEACHING_MENTOR_UNRATED,
        mentor_rated=TEACHING_MENTOR_RATED,
        staff_username=staff.username,
        staff_password=staff_password,
        own_alt_name=TEACHING_OWN_ALT,
        mentor_username=mentor_account.username,
        mentor_password=mentor_password,
        mentor_entry_id=drusa.pk,
        gm_username=gm_account.username,
        gm_password=gm_password,
        gm_entry_id=gm_entry.pk,
        gm_character_name=TEACHING_GM_CHARACTER,
        npc_cannot_teach=TEACHING_NPC_CANNOT_TEACH,
        npc_declined=TEACHING_NPC_DECLINED,
        student_of_aldric=TEACHING_STUDENT_OF_ALDRIC,
        student_taught=TEACHING_STUDENT_TAUGHT,
        student_of_vey=TEACHING_STUDENT_OF_VEY,
        student_of_ilsa=TEACHING_STUDENT_OF_ILSA,
        cinder_username=cinder_account.username,
        cinder_password=cinder_password,
        cinder_character_name=TEACHING_STUDENT_TAUGHT,
        veil_username=veil_account.username,
        veil_password=veil_password,
        veil_character_name=TEACHING_VEIL_STUDENT,
        wren_allocation_id=wren_allocation,
        aldric_allocation_id=aldric_allocation,
        taught_allocation_id=taught_allocation,
        vey_allocation_id=vey_allocation,
        ilsa_allocation_id=ilsa_allocation,
    )


@dataclass(frozen=True)
class AttestedResonanceSeed:
    """What `frontend/e2e/evidence/attested-resonance-5327.spec.ts` reads back (#5327).

    Daven, Hale, Ilsa, Brannoc and Marek live in the main scene. Each frame that needs a state
    the others would change (a worn target, a week of marks already made, a Primal gain, an
    ephemeral scene, a refused journal mark) has a cast of its own, with the same names, so every
    frame is taken from its own untouched state. A cast's accounts all log in with
    ``player_password``.
    """

    scene_id: int
    scene_name: str
    daven_name: str
    daven_sheet_id: int
    #: Daven's two acts that wait to be marked: one with a Cruelty suggestion, one without.
    act_intimidated_id: int
    act_cellar_id: int
    #: The Mercy reward on a marked pose of Daven's, which the scene's GM undoes in the spec.
    marked_grant_id: int
    marked_pose_text: str
    bell_pose_text: str
    moment_type_label: str
    mission_instance_id: int
    mission_name: str
    abyssal_affinity_id: int
    cruelty_id: int
    cruelty_description: str
    mercy_description: str
    fury_description: str
    weekly_row_count: int
    kindling_config_id: int
    gain_source_stat_id: int
    player_password: str
    #: Hale of the main scene, who reads the line a target reads.
    hale_username: str
    #: The witness (Ilsa, a scene co-owner who is not its GM) and the poser of the bell pose.
    witness_username: str
    bell_poser_username: str
    gm_username: str
    gm_password: str
    staff_username: str
    staff_password: str
    #: A Daven whose target has 3 of fatigue room left (a shrunk gain), and that target's account.
    shrunk_poser_username: str
    shrunk_target_username: str
    shrunk_act_id: int
    #: A Daven whose target has no room left (a refused mark).
    refused_poser_username: str
    refused_act_id: int
    #: A Daven who has already marked four acts this game week (the fifth pays less).
    week_poser_username: str
    week_act_id: int
    #: Tamsin, who struck a raider while surrounded (a Primal mark that tires her).
    tamsin_username: str
    tamsin_act_id: int
    #: Wren on the road in an ephemeral scene, with two acts a journal entry can point at.
    wren_username: str
    wren_tended_act_id: int
    wren_fine_act_id: int
    #: A Wren whose week of marks is spent (a journal mark that is refused).
    wren_refused_username: str
    wren_refused_act_id: int


#: Invented names for the #5327 evidence run. No game character, resonance or place.
ATTESTED_PASSWORD = "TestPass123!"  # noqa: S105 - the public password of every seeded e2e player
ATTESTED_ROOM = "The Lantern"
ATTESTED_SCENE = "Supper at the Lantern"
ATTESTED_POSER = "Daven"
ATTESTED_TARGET = "Hale"
ATTESTED_WITNESS = "Ilsa"
ATTESTED_BELL_POSER = "Brannoc"
ATTESTED_GM = "Marek"
ATTESTED_ACCOUNTS = {
    ATTESTED_TARGET: "attested_hale",
    ATTESTED_WITNESS: "attested_ilsa",
    ATTESTED_BELL_POSER: "attested_brannoc",
}
ATTESTED_GM_ACCOUNT = "attested_gm"
ATTESTED_STAFF = "attested_staff"
ATTESTED_MISSION = "The smugglers at the tollgate"
ATTESTED_MOMENT_TYPE = "Defiant stand"
ATTESTED_BELL_POSE = "sets the cracked bell back on its hook and does not look at the empty pew."
ATTESTED_MARKED_POSE = "catches the child by the collar and lets her see the knife, then laughs."
#: The people the evidence run seeds, by name, so a second run clears all of them.
ATTESTED_CAST = ("Daven", "Hale", "Ilsa", "Brannoc", "Marek", "Tamsin", "Wren")
#: The scenes it seeds, so a second run clears the poses written in each.
ATTESTED_SCENE_NAMES = (
    ATTESTED_SCENE,
    "Supper at the Lantern, shrunk table",
    "Supper at the Lantern, refused table",
    "Supper at the Lantern, week table",
    "Raiders at the Cinder Gate",
    "Wren on the road",
)
#: Each resonance with its affinity and the description that reads as help text under the picker.
ATTESTED_RESONANCES = (
    (
        "Cruelty",
        "Abyssal",
        "Pleasure taken from another person's fear or pain. Mark it when your character hurts "
        "someone on purpose and enjoys it. Do not mark it for a fight that was forced on her "
        "or a hard choice she regretted.",
    ),
    (
        "Dread",
        "Abyssal",
        "The cold weight of what is about to happen. Mark it when your character makes others "
        "feel it coming. Do not mark it for a fear she feels herself.",
    ),
    (
        "Mercy",
        "Celestial",
        "Help given to someone who cannot repay it, at a cost to your character. Mark it when "
        "she gives freely. Do not mark it for a favor she expects returned.",
    ),
    (
        "Valor",
        "Celestial",
        "Courage shown for someone else's sake. Mark it when your character steps forward "
        "while afraid. Do not mark it for a risk taken for her own gain.",
    ),
    (
        "Fury",
        "Primal",
        "What your character feels when she is cornered and will not go down. Mark it when "
        "the feeling drives the act. Do not mark it for a plan she made calmly.",
    ),
    (
        "Grief",
        "Primal",
        "The ache of a loss still being felt. Mark it when the loss drives what she does. "
        "Do not mark it for a sad scene she only watches.",
    ),
)
#: The seven rows of the demo's weekly table: gained at least, percent paid.
ATTESTED_WEEKLY_TABLE = ((0, 100), (9, 85), (18, 70), (27, 55), (36, 40), (54, 20), (72, 0))


def _attested_player_account(username: str) -> AccountDB:
    """A pre-verified player account that logs in with the shared e2e password."""
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.seeds.test_account import seed_test_account  # noqa: PLC0415

    seed_test_account(
        username=username, email=f"{username}@example.com", password=ATTESTED_PASSWORD
    )
    return AccountDB.objects.get(username=username)


def _attested_privileged_account(username: str, *, staff: bool) -> tuple[AccountDB, str]:
    """An account with a fresh password: a staff superuser, or a player who is only a GM."""
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.seeds.test_account import seed_test_account  # noqa: PLC0415

    password = secrets.token_urlsafe(18)
    seed_test_account(username=username, email=f"{username}@example.com", password=password)
    account = AccountDB.objects.get(username=username)
    account.set_password(password)
    account.is_staff = staff
    account.is_superuser = staff
    account.save()
    return account, password


def _attested_affinities_and_resonances() -> dict[str, Resonance]:
    """The three affinities with a verb, a gain fatigue and a skill each, and the six resonances.

    Abyssal reads "gloat" and costs 6, Celestial "inspire" and 5, Primal "blaze" and 4, each
    with its skill (Villainy, Heroism, Reflection) and an earn rate of 100 percent. Returns the
    resonances by name.
    """
    from world.magic.models import Affinity, Resonance  # noqa: PLC0415
    from world.skills.models import Skill  # noqa: PLC0415
    from world.traits.models import TraitCategory  # noqa: PLC0415

    celestial, primal, abyssal = _canonical_affinities()
    by_name = {row.name: row for row in (celestial, primal, abyssal)}
    for affinity, verb, fatigue, skill_name, tooltip in (
        (abyssal, "gloat", 6, "Villainy", "Magic worked at another's cost."),
        (celestial, "inspire", 5, "Heroism", "Magic worked for those who cannot repay it."),
        (primal, "blaze", 4, "Reflection", "Magic worked from what the caster feels."),
    ):
        skill = Skill.objects.filter(name=skill_name).first() or Skill.objects.create(
            name=skill_name, category=TraitCategory.MAGIC, tooltip=tooltip
        )
        affinity.claim_verb = verb
        affinity.gain_fatigue = fatigue
        affinity.earn_rate_percent = 100
        affinity.skill = skill
        affinity.save()
    Affinity.objects.clear_cache()
    resonances: dict[str, Resonance] = {}
    for name, affinity_name, description in ATTESTED_RESONANCES:
        resonance, _ = Resonance.objects.update_or_create(
            name=name, defaults={"affinity": by_name[affinity_name], "description": description}
        )
        resonances[name] = resonance
    return resonances


def _attested_awards_and_tables() -> tuple[CheckOutcome, KindledStrengthTier, int]:
    """Strength tiers, what an act is worth, the weekly table and the days an act stays listed.

    Faint pays half of an award, Strong three quarters, Blazing all of it. A Partial Success is
    worth 3, a Success 7 and a Critical Success 12. Returns the Success tier, the Blazing
    strength tier and the kindling configuration's id.
    """
    from world.magic.models import (  # noqa: PLC0415
        KindledDeedAward,
        KindledStrengthTier,
        KindlingConfig,
        WeeklyMarkReturn,
    )
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415

    tiers: dict[str, KindledStrengthTier] = {}
    for rank, name, earn in ((1, "Faint", 50), (2, "Strong", 75), (3, "Blazing", 100)):
        tier, _ = KindledStrengthTier.objects.update_or_create(
            rank=rank, defaults={"name": name, "earn_percent": earn}
        )
        tiers[name] = tier
    for outcome_name, amount in (("Partial Success", 3), ("Success", 7), ("Critical Success", 12)):
        KindledDeedAward.objects.update_or_create(
            outcome_tier=ensure_canonical_check_outcome(outcome_name),
            defaults={"amount": amount},
        )
    for gained_at_least, percent_paid in ATTESTED_WEEKLY_TABLE:
        WeeklyMarkReturn.objects.update_or_create(
            gained_at_least=gained_at_least, defaults={"percent_paid": percent_paid}
        )
    config, _ = KindlingConfig.objects.update_or_create(pk=1, defaults={"recorded_act_days": 90})
    return ensure_canonical_check_outcome("Success"), tiers["Blazing"], config.pk


def _attested_bonus_check() -> tuple[CheckType, CheckType, CheckType, int]:
    """The bonus check, what each result adds to a gain, and the stat a marked act rolls.

    The bonus check weighs Presence alone; every one of the five results adds 30 percent to a
    gain, so a player always reads "Your Villainy check added 30 percent". An act with no check
    of its own rolls Presence too, through the gain source stat row. Returns the bonus check
    type, the Intimidate check type, the Persuasion check type and the source stat row's id.
    """
    from decimal import Decimal  # noqa: PLC0415

    from world.checks.models import CheckCategory, CheckType, CheckTypeTrait  # noqa: PLC0415
    from world.magic.constants import GainSource  # noqa: PLC0415
    from world.magic.models import ResonanceCheckAward, ResonanceGainSourceStat  # noqa: PLC0415
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.models import Trait, TraitCategory, TraitType  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415

    presence, _ = Trait.objects.get_or_create(
        name="presence",
        defaults={
            "trait_type": TraitType.STAT,
            "category": TraitCategory.SOCIAL,
            "description": "Force of personality.",
        },
    )
    magic, _ = CheckCategory.objects.get_or_create(name="Magic")
    social, _ = CheckCategory.objects.get_or_create(name="Social")
    checks: dict[str, CheckType] = {}
    for name, category in (
        ("Resonance bonus", magic),
        ("Intimidate", social),
        ("Persuasion", social),
    ):
        check, _ = CheckType.objects.get_or_create(name=name, category=category)
        CheckTypeTrait.objects.update_or_create(
            check_type=check, trait=presence, defaults={"weight": Decimal("1.0")}
        )
        checks[name] = check
    for outcome_name in CANONICAL_OUTCOME_LEVELS:
        ResonanceCheckAward.objects.update_or_create(
            outcome_tier=ensure_canonical_check_outcome(outcome_name),
            defaults={"gain_bonus_percent": 30, "spend_worth_percent": 100},
        )
    source_stat, _ = ResonanceGainSourceStat.objects.update_or_create(
        source=GainSource.MARKED_ACT, defaults={"stat": presence}
    )
    return checks["Resonance bonus"], checks["Intimidate"], checks["Persuasion"], source_stat.pk


def _attested_player(
    name: str,
    account: AccountDB,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a factory character's location; no RoomProfile
) -> CharacterSheet:
    """The sheet of *name*, played by *account* in *room*, and the account's selected character."""
    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415

    tenure = _played_character(account, name, room)
    set_selected_entry(PlayerData.objects.get(account=account), tenure.roster_entry)
    return tenure.roster_entry.character_sheet


def _attested_scene(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room a factory scene is attached to
    seats: tuple[tuple[AccountDB, bool, bool], ...],
    *,
    name: str = ATTESTED_SCENE,
    ephemeral: bool = False,
) -> Scene:
    """The live scene *name* in *room*, with one seat per (account, GM, owner).

    A scene stores its poses unless it is ephemeral, which stores nothing and warns a player who
    reaches for a resonance in it.
    """
    from world.scenes.constants import ScenePrivacyMode  # noqa: PLC0415
    from world.scenes.factories import SceneFactory  # noqa: PLC0415
    from world.scenes.interaction_services import invalidate_active_scene_cache  # noqa: PLC0415
    from world.scenes.models import Scene, SceneParticipation  # noqa: PLC0415

    scene = Scene.objects.filter(name=name).first() or SceneFactory(
        room=room, name=name, description="Supper in a lamplit room.", is_active=True
    )
    scene.privacy_mode = ScenePrivacyMode.EPHEMERAL if ephemeral else ScenePrivacyMode.PUBLIC
    scene.is_active = True
    scene.save(update_fields=["privacy_mode", "is_active"])
    invalidate_active_scene_cache(room)
    for account, is_gm, is_owner in seats:
        SceneParticipation.objects.update_or_create(
            scene=scene,
            account=account,
            defaults={"is_gm": is_gm, "is_owner": is_owner, "left_at": None},
        )
    return scene


def _attested_room(name: str) -> ObjectDB:  # noqa: OBJECTDB_PARAM - a room has no narrower model
    """The room *name*, made once."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    return ObjectDB.objects.filter(
        db_key=name, db_typeclass_path="typeclasses.rooms.Room"
    ).first() or create.create_object("typeclasses.rooms.Room", key=name)


def _attested_wipe() -> None:
    """Clear what an earlier run left behind for every character the run seeds.

    Poses (and the endorsements and tags on them), journal entries, acts, grants, resonances,
    the stored private lines and their deliveries, the week's journal counter and the mission
    run all go, so a second run starts exactly like the first. The rows are removed through the
    model's own delete, which reaches the identity map; the characters, rooms, scenes and
    accounts stay.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.journals.models import JournalEntry, WeeklyJournalXP  # noqa: PLC0415
    from world.magic.models import (  # noqa: PLC0415
        CharacterResonance,
        DramaticMomentTag,
        RecordedAct,
        ResonanceGrant,
    )
    from world.missions.models import MissionInstance  # noqa: PLC0415
    from world.narrative.models import NarrativeMessage, NarrativeMessageDelivery  # noqa: PLC0415
    from world.scenes.models import Interaction, Scene  # noqa: PLC0415

    sheets = list(CharacterSheet.objects.filter(character__db_key__in=ATTESTED_CAST))
    scenes = list(Scene.objects.filter(name__in=ATTESTED_SCENE_NAMES))
    # The acts go before the grants they hold, and the grants before the tags that paid them.
    MissionInstance.objects.filter(participants__character__in=sheets).delete()
    RecordedAct.objects.filter(character_sheet__in=sheets).delete()
    ResonanceGrant.objects.filter(character_sheet__in=sheets).delete()
    DramaticMomentTag.objects.filter(character_sheet__in=sheets).delete()
    Interaction.objects.filter(scene__in=scenes).delete()
    JournalEntry.objects.filter(author__in=sheets).delete()
    WeeklyJournalXP.objects.filter(character_sheet__in=sheets).delete()
    CharacterResonance.objects.filter(character_sheet__in=sheets).delete()
    NarrativeMessageDelivery.objects.filter(recipient_character_sheet__in=sheets).delete()
    NarrativeMessage.objects.filter(deliveries__isnull=True).delete()


def _attested_fatigue(sheet: CharacterSheet, *, stat: str, category: str, room: int | None) -> None:
    """Give *sheet* 100 in the *stat* that sets the *category* pool, and every pool to start empty.

    With *room* given, the *category* pool is worn until exactly that much more can be added
    before it reaches Exhausted (capacity minus current minus 1), as a target who had little
    left (or nothing, at 0) stands.
    """
    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.fatigue.services import get_or_create_fatigue_pool  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415
    from world.traits.services import ensure_stat_trait  # noqa: PLC0415

    capacity = 100
    CharacterTraitValue.objects.update_or_create(
        character=sheet, trait=ensure_stat_trait(stat), defaults={"value": capacity}
    )
    pool = get_or_create_fatigue_pool(sheet)
    for pool_category in (ActionCategory.PHYSICAL, ActionCategory.SOCIAL, ActionCategory.MENTAL):
        pool.set_current(pool_category, 0)
    if room is not None:
        pool.set_current(category, capacity - 1 - room)
    pool.save()


def _attested_act(  # noqa: PLR0913 - one act: whose, what, how worth, aimed at whom, suggested
    sheet: CharacterSheet,
    label: str,
    *,
    category: str,
    success: CheckOutcome,
    minutes_ago: int,
    act_phrase: str = "",
    check_type: CheckType | None = None,
    target: CharacterSheet | None = None,
    suggestion: tuple[Resonance, KindledStrengthTier, str] | None = None,
) -> RecordedAct:
    """One act of *sheet*'s that waits to be marked, written *minutes_ago* minutes ago.

    *suggestion* is the (resonance, strength, reason) a situation suggested for it, if any.
    """
    from datetime import timedelta  # noqa: PLC0415

    from django.utils import timezone  # noqa: PLC0415

    from world.magic.models import RecordedAct, RecordedActSuggestion  # noqa: PLC0415

    act = RecordedAct.objects.create(
        character_sheet=sheet,
        label=label,
        act_phrase=act_phrase,
        outcome=success,
        check_type=check_type,
        target_sheet=target,
        fatigue_category=category,
    )
    if suggestion is not None:
        resonance, strength, reason = suggestion
        RecordedActSuggestion.objects.create(
            act=act, resonance=resonance, strength=strength, reason=reason
        )
    # created_at is set once on creation; the instances are idmapped, so they are saved.
    act.created_at = timezone.now() - timedelta(minutes=minutes_ago)
    act.save(update_fields=["created_at"])
    return act


def _attested_earlier_pose(sheet: CharacterSheet, scene: Scene, text: str) -> None:
    """A pose *sheet* wrote in *scene* before the one the spec posts, so the next is no entrance."""
    from world.scenes.constants import InteractionMode  # noqa: PLC0415
    from world.scenes.interaction_services import create_interaction  # noqa: PLC0415

    create_interaction(  # noqa: UNDELIVERED - a seed row, read from the feed
        persona=sheet.primary_persona, content=text, mode=InteractionMode.POSE, scene=scene
    )


def _attested_week_marks(
    sheet: CharacterSheet, resonance: Resonance, amounts: tuple[int, ...]
) -> None:
    """Marks *sheet* already made this game week, one grant of each amount.

    Written through ``grant_resonance`` with the bonus check off, so each is exactly its amount
    and the weekly table counts them. Run while the bonus check is off.
    """
    from world.magic.constants import GainSource  # noqa: PLC0415
    from world.magic.services.resonance import grant_resonance  # noqa: PLC0415

    for amount in amounts:
        grant_resonance(
            sheet,
            resonance,
            amount,
            source=GainSource.MARKED_ACT,
            deed_label="An earlier mark this week",
        )


def _attested_duel(  # noqa: PLR0913 - one cast: who, how worn the target is, the week so far
    tag: str,
    resonances: dict[str, Resonance],
    success: CheckOutcome,
    blazing: KindledStrengthTier,
    intimidate: CheckType,
    *,
    target_room: int | None,
    week_marks: tuple[int, ...],
) -> tuple[AccountDB, AccountDB, RecordedAct]:
    """A Daven and a Hale of their own in a scene of their own, and Daven's act against Hale.

    *target_room* is how much social fatigue Hale can still take (None: all of it) and
    *week_marks* the marks Daven already made this game week. Returns the two accounts and
    Intimidated Hale, which carries a Cruelty suggestion.
    """
    from actions.constants import ActionCategory  # noqa: PLC0415

    poser_account = _attested_player_account(f"attested_daven_{tag}")
    target_account = _attested_player_account(f"attested_hale_{tag}")
    room = _attested_room(f"The Lantern, {tag} table")
    daven = _attested_player(ATTESTED_POSER, poser_account, room)
    hale = _attested_player(ATTESTED_TARGET, target_account, room)
    scene = _attested_scene(
        room,
        ((poser_account, False, False), (target_account, False, False)),
        name=f"Supper at the Lantern, {tag} table",
    )
    _attested_earlier_pose(daven, scene, "pulls out a chair and sits down across from Hale.")
    _attested_fatigue(hale, stat="composure", category=ActionCategory.SOCIAL, room=target_room)
    act = _attested_act(
        daven,
        "Intimidated Hale",
        act_phrase="Intimidated",
        category=ActionCategory.SOCIAL,
        success=success,
        minutes_ago=2,
        check_type=intimidate,
        target=hale,
        suggestion=(resonances["Cruelty"], blazing, "You left Hale in the grip of Terror."),
    )
    _attested_week_marks(daven, resonances["Dread"], week_marks)
    return poser_account, target_account, act


def _attested_tamsin(
    resonances: dict[str, Resonance], success: CheckOutcome, blazing: KindledStrengthTier
) -> tuple[AccountDB, RecordedAct]:
    """Tamsin in a scene of her own, who struck a raider while surrounded.

    Her act is physical and suggests Fury ("You are surrounded."). Primal tires the character
    who gains, so she has the stamina to pay for it.
    """
    from actions.constants import ActionCategory  # noqa: PLC0415

    account = _attested_player_account("attested_tamsin")
    room = _attested_room("The Cinder Gate")
    tamsin = _attested_player("Tamsin", account, room)
    scene = _attested_scene(room, ((account, False, False),), name="Raiders at the Cinder Gate")
    _attested_earlier_pose(tamsin, scene, "plants her feet in the gateway and draws her knife.")
    _attested_fatigue(tamsin, stat="stamina", category=ActionCategory.PHYSICAL, room=None)
    act = _attested_act(
        tamsin,
        "Struck the raider",
        category=ActionCategory.PHYSICAL,
        success=success,
        minutes_ago=1,
        suggestion=(resonances["Fury"], blazing, "You are surrounded."),
    )
    return account, act


def _attested_wren(  # noqa: PLR0913 - one Wren: her account, place, week and acts
    username: str,
    room_name: str,
    resonances: dict[str, Resonance],
    success: CheckOutcome,
    blazing: KindledStrengthTier,
    *,
    ephemeral_scene: bool,
    week_marks: tuple[int, ...],
) -> tuple[AccountDB, RecordedAct, RecordedAct]:
    """A Wren on the road, with two acts her journal can point at.

    Tended the stranger (two days ago, physical) suggests Mercy ("Someone here is in trouble.")
    and Paid the tollgate fine (five days ago) suggests nothing. Celestial tires the character
    who acted, so she has the stamina to pay. With *ephemeral_scene* the road holds a scene that
    stores nothing; *week_marks* are the marks she already made this game week.
    """
    from actions.constants import ActionCategory  # noqa: PLC0415

    account = _attested_player_account(username)
    room = _attested_room(room_name)
    wren = _attested_player("Wren", account, room)
    if ephemeral_scene:
        # A scene that stores nothing cannot be held in a room anyone can enter.
        from world.areas.services import get_room_profile  # noqa: PLC0415

        profile = get_room_profile(room)
        profile.is_public = False
        profile.save(update_fields=["is_public"])
        _attested_scene(room, ((account, False, False),), name="Wren on the road", ephemeral=True)
    _attested_fatigue(wren, stat="stamina", category=ActionCategory.PHYSICAL, room=None)
    tended = _attested_act(
        wren,
        "Tended the stranger",
        category=ActionCategory.PHYSICAL,
        success=success,
        minutes_ago=2 * 24 * 60,
        suggestion=(resonances["Mercy"], blazing, "Someone here is in trouble."),
    )
    fine = _attested_act(
        wren,
        "Paid the tollgate fine",
        category=ActionCategory.SOCIAL,
        success=success,
        minutes_ago=5 * 24 * 60,
    )
    _attested_week_marks(wren, resonances["Mercy"], week_marks)
    return account, tended, fine


def _attested_mission(
    daven: CharacterSheet, mercy: Resonance, persuasion: CheckType
) -> MissionInstance:
    """A mission Daven is on, whose beat has an option that pays Mercy at once.

    The first option ("Let the smugglers go and pay their fine yourself", Persuasion, risk 2)
    carries a theme that names Mercy, so the beat says what it pays before he picks; the second
    ("Turn them in to the tollwarden", Law, no risk) carries none.
    """
    from world.checks.models import CheckCategory, CheckType, Consequence  # noqa: PLC0415
    from world.covenants.perks.constants import Situation  # noqa: PLC0415
    from world.magic.models import KindlingSituation  # noqa: PLC0415
    from world.missions.constants import (  # noqa: PLC0415
        ConflictMode,
        MissionVisibility,
        OptionKind,
        OptionSource,
    )
    from world.missions.factories import (  # noqa: PLC0415
        MissionNodeFactory,
        MissionOptionFactory,
        MissionOptionRouteFactory,
        MissionTemplateFactory,
    )
    from world.missions.models import (  # noqa: PLC0415
        MissionInstance,
        MissionOptionRoute,
        MissionTheme,
    )
    from world.missions.services.run import staff_assign_mission  # noqa: PLC0415
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415

    theme, _ = MissionTheme.objects.update_or_create(
        name="Mercy to the desperate",
        defaults={
            "description": "Sparing people who cannot pay for what they did.",
            "player_text": "This option is about sparing them.",
        },
    )
    KindlingSituation.objects.update_or_create(
        resonance=mercy,
        situation=Situation.MISSION_THEME,
        mission_theme=theme,
        defaults={"strength": 2, "is_active": True},
    )
    social, _ = CheckCategory.objects.get_or_create(name="Social")
    law, _ = CheckType.objects.get_or_create(name="Law", category=social)
    template = MissionTemplateFactory(
        name=ATTESTED_MISSION,
        summary="Smugglers are caught at the tollgate and cannot pay the fine.",
        level_band_min=0,
        level_band_max=99,
        risk_tier=1,
        visibility=MissionVisibility.OPEN,
    )
    if not template.nodes.exists():
        entry = MissionNodeFactory(
            template=template,
            key="entry",
            is_entry=True,
            conflict_mode=ConflictMode.GROUP_VOTE,
            flavor_text=(
                "Four smugglers sit in the road beside a tipped cart, and the tollwarden's "
                "lantern is coming up the hill. They cannot pay the fine."
            ),
        )
        done = MissionNodeFactory(
            template=template,
            key="done",
            conflict_mode=ConflictMode.GROUP_VOTE,
            flavor_text="The road is quiet again.",
        )
        for order, key, label, check_type, risk in (
            (
                0,
                "let-them-go",
                "Let the smugglers go and pay their fine yourself",
                persuasion,
                2,
            ),
            (1, "turn-them-in", "Turn them in to the tollwarden", law, 0),
        ):
            option = MissionOptionFactory(
                node=entry,
                order=order,
                key=key,
                option_kind=OptionKind.CHECK,
                source_kind=OptionSource.AUTHORED,
                authored_check_type=check_type,
                authored_base_risk=risk,
                authored_ic_framing=label,
            )
            if order == 0:
                option.themes.add(theme)
            for tier_name in CANONICAL_OUTCOME_LEVELS:
                tier = ensure_canonical_check_outcome(tier_name)
                consequence, _ = Consequence.objects.get_or_create(
                    outcome_tier=tier, label=f"The tollgate goes quiet ({tier_name})"
                )
                MissionOptionRouteFactory(
                    option=option, outcome_tier=tier, target_node=done, consequence=consequence
                )
    outcome_texts = {
        "let-them-go": (
            "You pay the smugglers' fine from your own purse, and they are gone before the "
            "tollwarden's lantern reaches the cart."
        ),
        "turn-them-in": "The tollwarden takes the smugglers away, and the road is quiet again.",
    }
    for route in MissionOptionRoute.objects.filter(option__node__template=template).select_related(
        "option"
    ):
        route.outcome_text = outcome_texts[route.option.key]
        route.save(update_fields=["outcome_text"])
    instance = MissionInstance.objects.filter(
        template=template, participants__character=daven
    ).first()
    return instance or staff_assign_mission(template, daven.character)


def _attested_daven_state(  # noqa: PLR0913 - Daven's world: scene, target, resonances, checks
    daven: CharacterSheet,
    hale: CharacterSheet,
    scene: Scene,
    resonances: dict[str, Resonance],
    success: CheckOutcome,
    blazing: KindledStrengthTier,
    intimidate: CheckType,
) -> tuple[RecordedAct, RecordedAct, RecordedAct]:
    """Daven's aura, his two acts that wait, and a pose of his that already carries a Mercy mark.

    Intimidated Hale (Success, aimed at Hale) carries a Cruelty suggestion; Searched the cellar
    carries none. The marked pose is "catches the child ...", its act Frightened the child, its
    reward 8 Mercy written through ``grant_resonance`` while the bonus check is off, so it adds
    nothing. Returns the two waiting acts and the marked one.
    """
    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.magic.constants import GainSource  # noqa: PLC0415
    from world.magic.factories import CharacterAuraFactory  # noqa: PLC0415
    from world.magic.models import (  # noqa: PLC0415
        CharacterAura,
        CharacterResonance,
        RecordedAct,
        ResonanceGrant,
    )
    from world.magic.services.resonance import grant_resonance  # noqa: PLC0415
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.scenes.constants import InteractionMode  # noqa: PLC0415
    from world.scenes.interaction_services import create_interaction  # noqa: PLC0415

    if not CharacterAura.objects.filter(character=daven).exists():
        CharacterAuraFactory(character=daven, celestial="0", primal="40", abyssal="60")
    CharacterResonance.objects.create(
        character_sheet=daven, resonance=resonances["Cruelty"], balance=20, lifetime_earned=20
    )

    intimidated = _attested_act(
        daven,
        "Intimidated Hale",
        act_phrase="Intimidated",
        category=ActionCategory.SOCIAL,
        success=success,
        minutes_ago=2,
        check_type=intimidate,
        target=hale,
        suggestion=(resonances["Cruelty"], blazing, "You left Hale in the grip of Terror."),
    )
    cellar = _attested_act(
        daven,
        "Searched the cellar",
        category=ActionCategory.MENTAL,
        success=success,
        minutes_ago=9,
    )
    child = RecordedAct.objects.create(
        character_sheet=daven,
        label="Frightened the child",
        outcome=success,
        fatigue_category=ActionCategory.SOCIAL,
    )

    # Brannoc's pose first, so the feed reads in the order the demo draws it.
    bell_poser = RosterEntry.objects.get(character_sheet__character__db_key=ATTESTED_BELL_POSER)
    create_interaction(  # noqa: UNDELIVERED - a seed row; the spec's pages read it from the feed
        persona=bell_poser.character_sheet.primary_persona,
        content=ATTESTED_BELL_POSE,
        mode=InteractionMode.POSE,
        scene=scene,
    )
    marked_pose = create_interaction(  # noqa: UNDELIVERED - a seed row, read from the feed
        persona=daven.primary_persona,
        content=ATTESTED_MARKED_POSE,
        mode=InteractionMode.POSE,
        scene=scene,
    )
    ledger: list[ResonanceGrant] = []
    grant_resonance(
        daven,
        resonances["Mercy"],
        8,
        source=GainSource.MARKED_ACT,
        deed_label=child.label,
        ledger_out=ledger,
    )
    child.marked_grant = ledger[-1]
    child.marked_interaction = marked_pose
    child.save(update_fields=["marked_grant", "marked_interaction"])
    return intimidated, cellar, child


def seed_attested_resonance_spec(*, username: str) -> AttestedResonanceSeed:  # noqa: PLR0915
    """The rows `attested-resonance-5327.spec.ts` photographs, in an `rt_` database only (#5327).

    Run on a fresh `rt_5327` database (schema and *username*'s account already there); it
    refuses any other. Written from explicit values in the shape the approved demo draws, and
    safe to run twice: rows are found by name, and everything a run leaves behind for the
    characters it seeds (poses and what hangs on them, journal entries, acts, grants,
    resonances, stored private lines and their deliveries, the mission run, fatigue) is wiped
    and written again.

    Staff set: Abyssal reads "gloat" and costs 6, Celestial "inspire" and 5, Primal "blaze" and
    4, each with its skill; the six resonances carry help text; an act is worth 3, 7 or 12 at
    Partial Success, Success or Critical Success, and Faint, Strong and Blazing pay half, three
    quarters and all of it; the weekly table has the demo's seven rows; an act stays listed for
    90 days; the bonus check adds 30 percent at every result.

    *username*'s account plays Daven, in The Lantern with a live scene that stores its poses.
    Hale (the target, with room to pay 6 social fatigue), Ilsa (a witness and scene co-owner),
    Brannoc (whose pose names no resonance) and Marek (the scene's GM) are played by their own
    accounts. Daven holds Cruelty in his aura and has three acts: Intimidated Hale (a Cruelty
    suggestion), Searched the cellar (none) and Frightened the child (already marked Mercy on
    a pose, worth 8). He is on a mission whose first option pays Mercy at once, and his staff
    roll modifier is +100, so the roll of that option's check lands on the best result its
    chart has and the option pays whatever it can.

    Worked by hand: marking Intimidated Hale as Cruelty is Success 7 at Blazing (100 percent) =
    7, no weekly step applies below 9 gained, Abyssal's earn rate is 100 percent, and the bonus
    check adds 7 * 30 // 100 = 2, so Daven reads "grows by 9" and Hale takes 6 social fatigue.

    The frames that need another state have a cast of their own, with the same names:

    * shrunk: Hale has 3 of room, so the same mark pays 7 * 3 // 6 = 3 of its 9;
    * refused: Hale has none, so it pays nothing and the act stays on Daven's list;
    * week: Daven made four marks of 9 this game week (36 gained), so the table's 40 percent
      row pays 7 * 40 // 100 = 2, as his fifth mark;
    * Tamsin: a physical Fury mark of 9 that tires her by 4;
    * Wren: a Mercy mark from a journal entry (9, tiring her by 5), whose road holds a scene that
      stores nothing; and a Wren whose week of 72 is spent, so her journal mark is refused.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.gm.constants import GMLevel  # noqa: PLC0415
    from world.gm.models import GMProfile  # noqa: PLC0415
    from world.magic.models import Affinity, DramaticMomentType  # noqa: PLC0415
    from world.magic.services.gain import get_resonance_gain_config  # noqa: PLC0415
    from world.traits.factories import CheckSystemSetupFactory  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue, ResultChart, Trait  # noqa: PLC0415

    _require_throwaway_database()
    staff, staff_password = _attested_privileged_account(ATTESTED_STAFF, staff=True)
    gm_account, gm_password = _attested_privileged_account(ATTESTED_GM_ACCOUNT, staff=False)
    daven_account = AccountDB.objects.get(username=username)
    players = {name: _attested_player_account(user) for name, user in ATTESTED_ACCOUNTS.items()}
    with transaction.atomic():
        get_current_game_week()
        if not ResultChart.objects.exists():
            CheckSystemSetupFactory.create()
        resonances = _attested_affinities_and_resonances()
        success, blazing, kindling_config_id = _attested_awards_and_tables()
        bonus_check, intimidate, persuasion, source_stat_id = _attested_bonus_check()
        _attested_wipe()
        # Every grant seeded below is exactly its amount: the bonus check goes on at the end.
        config = get_resonance_gain_config()
        config.bonus_check_type = None
        config.save(update_fields=["bonus_check_type"])

        room = _attested_room(ATTESTED_ROOM)
        daven = _attested_player(ATTESTED_POSER, daven_account, room)
        hale = _attested_player(ATTESTED_TARGET, players[ATTESTED_TARGET], room)
        _attested_player(ATTESTED_WITNESS, players[ATTESTED_WITNESS], room)
        _attested_player(ATTESTED_BELL_POSER, players[ATTESTED_BELL_POSER], room)
        _attested_player(ATTESTED_GM, gm_account, room)
        GMProfile.objects.update_or_create(
            account=gm_account, defaults={"level": GMLevel.GM, "approved_by": staff}
        )
        scene = _attested_scene(
            room,
            (
                (daven_account, False, False),
                (players[ATTESTED_TARGET], False, False),
                (players[ATTESTED_BELL_POSER], False, False),
                (players[ATTESTED_WITNESS], False, True),
                (gm_account, True, False),
            ),
        )

        # What the characters can do: Hale has room to pay social fatigue; Daven can pay the
        # fatigue of a tag, has a Villainy rating, and a staff roll modifier of +100.
        _attested_fatigue(hale, stat="composure", category=ActionCategory.SOCIAL, room=None)
        _attested_fatigue(daven, stat="composure", category=ActionCategory.SOCIAL, room=None)
        CharacterTraitValue.objects.update_or_create(
            character=daven, trait=Trait.objects.get(name="Villainy"), defaults={"value": 20}
        )
        daven.rollmod = 100
        daven.save(update_fields=["rollmod"])

        intimidated, cellar, child = _attested_daven_state(
            daven, hale, scene, resonances, success, blazing, intimidate
        )
        shrunk_poser, shrunk_target, shrunk_act = _attested_duel(
            "shrunk", resonances, success, blazing, intimidate, target_room=3, week_marks=()
        )
        refused_poser, _refused_target, refused_act = _attested_duel(
            "refused", resonances, success, blazing, intimidate, target_room=0, week_marks=()
        )
        week_poser, _week_target, week_act = _attested_duel(
            "week", resonances, success, blazing, intimidate, target_room=None, week_marks=(9,) * 4
        )
        tamsin_account, tamsin_act = _attested_tamsin(resonances, success, blazing)
        wren_account, tended, fine = _attested_wren(
            "attested_wren",
            "The Road",
            resonances,
            success,
            blazing,
            ephemeral_scene=True,
            week_marks=(),
        )
        wren_spent, spent_tended, _spent_fine = _attested_wren(
            "attested_wren_refused",
            "The Road, a week spent",
            resonances,
            success,
            blazing,
            ephemeral_scene=False,
            week_marks=(72,),
        )
        config.bonus_check_type = bonus_check
        config.bonus_difficulty_level = 0
        config.save(update_fields=["bonus_check_type", "bonus_difficulty_level"])

        DramaticMomentType.objects.update_or_create(
            label=ATTESTED_MOMENT_TYPE,
            defaults={
                "description": "A character holds her ground when she should have fled.",
                "resonance": None,
                "resonance_amount": 10,
                "per_scene_cap": 1,
            },
        )
        instance = _attested_mission(daven, resonances["Mercy"], persuasion)
    return AttestedResonanceSeed(
        scene_id=scene.pk,
        scene_name=scene.name,
        daven_name=ATTESTED_POSER,
        daven_sheet_id=daven.pk,
        act_intimidated_id=intimidated.pk,
        act_cellar_id=cellar.pk,
        marked_grant_id=child.marked_grant_id,
        marked_pose_text=ATTESTED_MARKED_POSE,
        bell_pose_text=ATTESTED_BELL_POSE,
        moment_type_label=ATTESTED_MOMENT_TYPE,
        mission_instance_id=instance.pk,
        mission_name=ATTESTED_MISSION,
        abyssal_affinity_id=Affinity.objects.get(name="Abyssal").pk,
        cruelty_id=resonances["Cruelty"].pk,
        cruelty_description=resonances["Cruelty"].description,
        mercy_description=resonances["Mercy"].description,
        fury_description=resonances["Fury"].description,
        weekly_row_count=len(ATTESTED_WEEKLY_TABLE),
        kindling_config_id=kindling_config_id,
        gain_source_stat_id=source_stat_id,
        player_password=ATTESTED_PASSWORD,
        hale_username=ATTESTED_ACCOUNTS[ATTESTED_TARGET],
        witness_username=ATTESTED_ACCOUNTS[ATTESTED_WITNESS],
        bell_poser_username=ATTESTED_ACCOUNTS[ATTESTED_BELL_POSER],
        gm_username=gm_account.username,
        gm_password=gm_password,
        staff_username=staff.username,
        staff_password=staff_password,
        shrunk_poser_username=shrunk_poser.username,
        shrunk_target_username=shrunk_target.username,
        shrunk_act_id=shrunk_act.pk,
        refused_poser_username=refused_poser.username,
        refused_act_id=refused_act.pk,
        week_poser_username=week_poser.username,
        week_act_id=week_act.pk,
        tamsin_username=tamsin_account.username,
        tamsin_act_id=tamsin_act.pk,
        wren_username=wren_account.username,
        wren_tended_act_id=tended.pk,
        wren_fine_act_id=fine.pk,
        wren_refused_username=wren_spent.username,
        wren_refused_act_id=spent_tended.pk,
    )


@dataclass(frozen=True)
class HelpEntriesSeed:
    """What `frontend/e2e/evidence/help-entries-5346.spec.ts` reads back (#5346)."""

    player_username: str
    player_password: str
    staff_username: str
    staff_password: str
    gm_username: str
    gm_password: str
    read_locked_entry_id: int
    view_locked_entry_id: int
    beginnings_entry_id: int
    heritage_entry_id: int
    beginnings_row_name: str
    area_name: str
    beginnings_hover: str
    beginnings_text: str
    heritage_paragraph: str
    hostile_text: str


HELP_BEGINNINGS_HOVER = "The household your character grew up in."
HELP_BEGINNINGS_TEXT = (
    "Your beginnings are where your character was raised and by whom.\n\n"
    "They decide which species and families are open to you."
)
HELP_HERITAGE_PARAGRAPH = "Beginnings, species and gender decide what your character is."
HELP_HOSTILE_TEXT = '<script>window.helpHacked = true</script><img src="x" onerror="alert(1)">'
HELP_ROW_NAME = "Helpside Ward"
HELP_AREA_NAME = "Helpside Area"


def _help_spec_draft(account: AccountDB) -> None:
    """The account's creation draft, open on the Heritage stage in a small world of its own."""
    from world.character_creation.constants import Stage  # noqa: PLC0415
    from world.character_creation.factories import make_unknown_upbringing  # noqa: PLC0415
    from world.character_creation.models import (  # noqa: PLC0415
        Beginnings,
        CharacterDraft,
        OriginTemplate,
        StartingArea,
    )
    from world.character_sheets.models import Gender  # noqa: PLC0415
    from world.realms.models import Realm  # noqa: PLC0415
    from world.roster.seeds import ensure_rosters  # noqa: PLC0415
    from world.species.models import Species  # noqa: PLC0415

    ensure_rosters()
    realm, _ = Realm.objects.get_or_create(
        name="Helpside", defaults={"description": "A place to begin."}
    )
    area, _ = StartingArea.objects.get_or_create(
        name=HELP_AREA_NAME,
        defaults={
            "description": "A place to begin.",
            "realm": realm,
            "access_level": StartingArea.AccessLevel.ALL,
        },
    )
    species, _ = Species.objects.get_or_create(
        name="Helpside Folk", defaults={"description": "People."}
    )
    gender, _ = Gender.objects.get_or_create(
        key="helpside_gender", defaults={"display_name": "Helpside Gender"}
    )
    beginnings, made = Beginnings.objects.get_or_create(
        name=HELP_ROW_NAME,
        starting_area=area,
        defaults={"description": "Raised by the ward.", "is_active": True},
    )
    if made:
        beginnings.allowed_species.add(species)
    upbringing = OriginTemplate.objects.filter(beginning=beginnings).first()
    if upbringing is None:
        upbringing = make_unknown_upbringing(beginnings)
    CharacterDraft.objects.update_or_create(
        account=account,
        defaults={
            "selected_area": area,
            "selected_beginnings": beginnings,
            "selected_origin_template": upbringing,
            "selected_species": species,
            "selected_gender": gender,
            "current_stage": Stage.HERITAGE,
            "draft_data": {"first_name": "Helper"},
        },
    )


def seed_help_entries_spec(*, username: str) -> HelpEntriesSeed:
    """A player and a staff account, each with a draft on the Heritage stage, and help (#5346).

    The Heritage stage's headings are set to "Your Heritage" (with a paragraph under it),
    "Beginnings" and "Gender", and the Origin stage's to "Choose Your Origin", which has an
    entry, as does the starting area the stage lists. Three more help entries exist:
    "Beginnings" (mouse-over text, a main text of two paragraphs, the alias "beginning"),
    "Your Heritage" (a main text only) and one
    named after the beginning the stage lists, whose text is a script tag and an image tag
    with an error handler. No entry is named "Gender". Every run puts all of it back to this
    state and forgets the earlier versions, so a second run of the spec starts the same way.
    """
    from django.utils import timezone  # noqa: PLC0415
    from evennia.help.models import HelpEntry  # noqa: PLC0415
    from evennia.utils.create import create_help_entry  # noqa: PLC0415

    from world.character_creation.models import CGExplanation  # noqa: PLC0415
    from world.gm.constants import GMLevel  # noqa: PLC0415
    from world.gm.models import GMProfile  # noqa: PLC0415
    from world.help.models import HelpHoverText  # noqa: PLC0415

    _require_throwaway_database()
    player, player_password = _teaching_player_account(username)
    staff, staff_password = _teaching_staff_account()
    _help_spec_draft(player)
    _help_spec_draft(staff)

    copy = {
        "origin_heading": "Choose Your Origin",
        "heritage_heading": "Your Heritage",
        "heritage_intro": HELP_HERITAGE_PARAGRAPH,
        "heritage_beginnings_heading": "Beginnings",
        "heritage_beginnings_desc": "",
        "heritage_species_heading": "Species",
        "heritage_gender_heading": "Gender",
    }
    for key, text in copy.items():
        row, _ = CGExplanation.objects.update_or_create(key=key, defaults={"text": text})
        row.versions.all().delete()

    # Only the entries this seed and its spec make, by name: never the whole table.
    HelpEntry.objects.filter(
        db_key__in=[
            "Beginnings",
            "Your Heritage",
            "Heritage",
            "Gender",
            "Choose Your Origin",
            "Wardens",
            "Ledger",
            "Defaced",
            HELP_ROW_NAME,
            HELP_AREA_NAME,
        ]
    ).delete()
    beginnings = create_help_entry("Beginnings", HELP_BEGINNINGS_TEXT, aliases=["beginning"])
    HelpHoverText.objects.create(entry=beginnings, text=HELP_BEGINNINGS_HOVER)
    heritage = create_help_entry("Your Heritage", "What your character is, before anything else.")
    create_help_entry(HELP_ROW_NAME, HELP_HOSTILE_TEXT)
    origin = create_help_entry("Choose Your Origin", "Where your character's story begins.")
    HelpHoverText.objects.create(entry=origin, text="The realm your character starts in.")
    create_help_entry(HELP_AREA_NAME, "A place that already opens its own lore.")
    # Two entries staff have hidden, one by each lock, and a game master who is not staff.
    read_locked = create_help_entry("Wardens", "Staff notes.", locks="read:perm(Admin)")
    view_locked = create_help_entry("Ledger", "Staff ledger.", locks="view:perm(Admin)")
    gm, gm_password = _teaching_player_account("help_gm")
    GMProfile.objects.update_or_create(
        account=gm,
        defaults={"level": GMLevel.SENIOR, "approved_at": timezone.now(), "approved_by": staff},
    )

    return HelpEntriesSeed(
        player_username=player.username,
        player_password=player_password,
        staff_username=staff.username,
        staff_password=staff_password,
        gm_username=gm.username,
        gm_password=gm_password,
        read_locked_entry_id=read_locked.pk,
        view_locked_entry_id=view_locked.pk,
        beginnings_entry_id=beginnings.pk,
        heritage_entry_id=heritage.pk,
        beginnings_row_name=HELP_ROW_NAME,
        area_name=HELP_AREA_NAME,
        beginnings_hover=HELP_BEGINNINGS_HOVER,
        beginnings_text=HELP_BEGINNINGS_TEXT,
        heritage_paragraph=HELP_HERITAGE_PARAGRAPH,
        hostile_text=HELP_HOSTILE_TEXT,
    )


@dataclass(frozen=True)
class StrikingFeaturesSeed:
    """What `frontend/e2e/striking-features.spec.ts` reads back (#5283)."""

    draft_id: int
    hair_trait_id: int
    eye_trait_id: int
    #: Hair options: one the species lists, and one it does not.
    black_option_id: int
    blue_option_id: int
    grey_option_id: int
    #: The finished character the account plays, and the roster entry that selects it.
    veteran_sheet_id: int
    veteran_entry_id: int


#: The names the spec reads on screen.
STRIKING_SPEC_ROOM = "Striking Spec Hall"
STRIKING_SPEC_VETERAN = "Sable Marrow"
STRIKING_SPEC_VIEWER = "Corin Vale"
STRIKING_SPEC_EYE_WORDS = "grey as a winter sea"
STRIKING_SPEC_MASK = "Striking Spec Half Mask"


def _striking_spec_targets() -> None:
    """The three modifier targets a striking feature adds to, as production holds them:
    lower-case allure and menace and a capitalised Majesty. Nothing else is authored for
    a quality."""
    from world.mechanics.models import ModifierCategory, ModifierTarget  # noqa: PLC0415

    category, _ = ModifierCategory.objects.get_or_create(
        name="roll_modifier", defaults={"description": "Modifiers on rolls.", "display_order": 90}
    )
    for order, name in enumerate(("allure", "menace", "Majesty")):
        if not ModifierTarget.objects.filter(name__iexact=name).exists():
            ModifierTarget.objects.create(
                name=name,
                category=category,
                description=f"The {name.lower()} a character carries.",
                display_order=900 + order,
            )


def _striking_spec_traits(species: object) -> dict[str, object]:
    """Hair and eye colour for the draft's species. Hair lists Black and Auburn and also
    carries Cobalt, which the species does not list."""
    from world.forms.models import (  # noqa: PLC0415
        FormTrait,
        FormTraitOption,
        SpeciesFormTrait,
        TraitType,
    )

    rows: dict[str, object] = {}
    for sort, (trait_name, display, options, allowed) in enumerate(
        (
            (
                "striking_hair",
                "Hair color",
                (
                    ("black", "Black", "#1c1a1a"),
                    ("auburn", "Auburn", "#7a3220"),
                    ("cobalt", "Cobalt", "#2f55a4"),
                ),
                ("black", "auburn"),
            ),
            (
                "striking_eyes",
                "Eye color",
                (("grey", "Grey", "#8a8f94"), ("green", "Green", "#4f7a4a")),
                ("grey", "green"),
            ),
        )
    ):
        trait, _ = FormTrait.objects.get_or_create(
            name=trait_name,
            defaults={
                "display_name": display,
                "trait_type": TraitType.COLOR,
                "sort_order": 900 + sort,
            },
        )
        rows[trait_name] = trait
        for order, (name, option_display, colour) in enumerate(options):
            option, _ = FormTraitOption.objects.get_or_create(
                trait=trait,
                name=name,
                defaults={"display_name": option_display, "sort_order": order, "color_hex": colour},
            )
            rows[f"{trait_name}:{name}"] = option
        link, _ = SpeciesFormTrait.objects.get_or_create(
            species=species,
            trait=trait,
            defaults={"is_available_in_cg": True, "is_required": False},
        )
        link.set_allowed_options([rows[f"{trait_name}:{name}"] for name in allowed])
    return rows


def _striking_spec_veteran(
    account: AccountDB, room: ObjectDB, rows: dict[str, object]
) -> RosterTenure:  # noqa: OBJECTDB_PARAM
    """Sable Marrow, a finished character the account plays, with striking features:
    grey eyes that are alluring and menacing, a burn scar on the face that is menacing and
    under a mask, and a rope scar on the left arm that is menacing and bare."""
    from world.forms.constants import MarkingKind, StrikingQuality  # noqa: PLC0415
    from world.forms.models import (  # noqa: PLC0415
        CharacterFormValue,
        FormMarking,
        PersonaTraitDescriptor,
    )
    from world.forms.services.markings import ensure_true_form, grant_marking  # noqa: PLC0415
    from world.forms.services.striking import (  # noqa: PLC0415
        StrikingFeatureHeldError,
        add_striking_feature,
    )
    from world.items.constants import BodyRegion, EquipmentLayer  # noqa: PLC0415
    from world.items.factories import (  # noqa: PLC0415
        EquippedItemFactory,
        ItemInstanceFactory,
        ItemTemplateFactory,
        TemplateSlotFactory,
    )
    from world.items.models import EquippedItem  # noqa: PLC0415

    tenure = _played_character(account, STRIKING_SPEC_VETERAN, room)
    sheet = tenure.roster_entry.character_sheet
    form = ensure_true_form(sheet)
    eyes, hair = rows["striking_eyes"], rows["striking_hair"]
    for trait, option in ((eyes, rows["striking_eyes:grey"]), (hair, rows["striking_hair:black"])):
        CharacterFormValue.objects.get_or_create(
            form=form, trait=trait, defaults={"option": option}
        )
    PersonaTraitDescriptor.objects.get_or_create(
        persona=sheet.primary_persona, trait=eyes, defaults={"text": STRIKING_SPEC_EYE_WORDS}
    )
    markings = {}
    for name, region in (("Burn scar", BodyRegion.FACE), ("Rope scar", BodyRegion.LEFT_ARM)):
        markings[name] = FormMarking.objects.filter(form=form, name=name).first() or grant_marking(
            sheet, body_region=region, kind=MarkingKind.SCAR, name=name
        )
    for quality, feature in (
        (StrikingQuality.ALLURING, {"trait": eyes}),
        (StrikingQuality.MENACING, {"trait": eyes}),
        (StrikingQuality.MENACING, {"marking": markings["Burn scar"]}),
        (StrikingQuality.MENACING, {"marking": markings["Rope scar"]}),
    ):
        # A second run finds the character as the first left it.
        with contextlib.suppress(StrikingFeatureHeldError):
            add_striking_feature(sheet, quality=quality, **feature)
    if not EquippedItem.objects.filter(character=sheet, body_region=BodyRegion.FACE).exists():
        template = ItemTemplateFactory(name=STRIKING_SPEC_MASK, is_revealing=False)
        TemplateSlotFactory(
            template=template, body_region=BodyRegion.FACE, equipment_layer=EquipmentLayer.BASE
        )
        mask = ItemInstanceFactory(template=template, holder_character_sheet=sheet)
        EquippedItemFactory(
            character=sheet,
            item_instance=mask,
            body_region=BodyRegion.FACE,
            equipment_layer=EquipmentLayer.BASE,
        )
        sheet.character.equipped_items.invalidate()
    return tenure


def seed_striking_features_spec(*, username: str, viewer_username: str) -> StrikingFeaturesSeed:
    """An Appearance-stage draft with no striking feature, and a character with some (#5283).

    Only the three modifier targets exist for the qualities, as on production: no
    distinction, offer or other row is authored for them. *username*'s draft stands on
    the Appearance stage with no feature chosen, no marking and no striking feature; its
    species offers Hair color (Black and Auburn, with Cobalt outside the species' list)
    and Eye color. The account also plays Sable Marrow, whose eyes are alluring and
    menacing, whose burn scar is menacing under a mask and whose rope scar is menacing
    and bare. *viewer_username* plays Corin Vale, a stranger to her. Run again, it puts
    the draft back as it started and leaves the two characters as they are.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.objects.models import ObjectDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from world.character_creation.constants import Stage  # noqa: PLC0415
    from world.character_creation.models import CharacterDraft  # noqa: PLC0415

    account = AccountDB.objects.get(username=username)
    viewer = AccountDB.objects.get(username=viewer_username)
    with transaction.atomic():
        _striking_spec_targets()
        draft = CharacterDraft.objects.get(pk=_strength_spec_draft(account))
        rows = _striking_spec_traits(draft.selected_species)
        draft.striking_features.all().delete()
        draft.markings.all().delete()
        draft.current_stage = Stage.APPEARANCE
        draft.draft_data = {
            key: value
            for key, value in draft.draft_data.items()
            if key not in ("form_traits", "form_trait_descriptors")
        }
        draft.save()
        room = ObjectDB.objects.filter(
            db_key=STRIKING_SPEC_ROOM, db_typeclass_path="typeclasses.rooms.Room"
        ).first() or create.create_object("typeclasses.rooms.Room", key=STRIKING_SPEC_ROOM)
        veteran = _striking_spec_veteran(account, room, rows)
        _played_character(viewer, STRIKING_SPEC_VIEWER, room)
    return StrikingFeaturesSeed(
        draft_id=draft.pk,
        hair_trait_id=rows["striking_hair"].pk,
        eye_trait_id=rows["striking_eyes"].pk,
        black_option_id=rows["striking_hair:black"].pk,
        blue_option_id=rows["striking_hair:cobalt"].pk,
        grey_option_id=rows["striking_eyes:grey"].pk,
        veteran_sheet_id=veteran.roster_entry.character_sheet_id,
        veteran_entry_id=veteran.roster_entry_id,
    )


@dataclass(frozen=True)
class AbyssBurnSeed:
    """What `frontend/e2e/evidence/abyss-burn-5347.spec.ts` reads back (#5347).

    The account passed to the seed plays the scene caster. The compelled fighter, the patient
    and the kindled character each have an account of their own, all logging in with
    ``player_password``.
    """

    player_password: str
    #: The scene caster (Screens 1 and 2): her scene, technique, thread and two resonances.
    scene_id: int
    scene_name: str
    caster_name: str
    caster_id: int
    technique_name: str
    thread_id: int
    devotion_id: int
    devotion_name: str
    cruelty_id: int
    cruelty_name: str
    #: What her balances read before the pull is paid, and after it (Devotion pays 1).
    devotion_balance: int
    cruelty_balance: int
    #: The fighter a Compulsion presses (Screen 3).
    compelled_username: str
    compelled_name: str
    compelled_encounter_id: int
    compelled_condition_name: str
    compelled_resonance_name: str
    compelled_check_name: str
    #: The patient and the two nudges held for her answer (Screen 4).
    patient_username: str
    patient_name: str
    patient_id: int
    patient_scene_id: int
    nudge_accept_id: int
    nudge_accept_name: str
    nudge_accept_healer: str
    nudge_accept_technique: str
    nudge_accept_vow: str
    nudge_decline_id: int
    nudge_decline_name: str
    nudge_decline_healer: str
    nudge_decline_technique: str
    nudge_decline_vow: str
    #: The character whose resonances a loved one in danger and a covenant kindle (Screen 5).
    kindled_username: str
    kindled_name: str
    kindled_scene_id: int
    tie_resonance_name: str
    covenant_resonance_name: str
    untouched_resonance_name: str


ABYSS_ROOM = "The Cinderwell Hall"
ABYSS_SCENE = "Embers on the Cinderwell Road"
ABYSS_CASTER = "Ysmay Cinderwell"
ABYSS_TECHNIQUE = "Ember Lash"
ABYSS_THREAD = "Ember Strand"
ABYSS_DEVOTION_BALANCE = 14
ABYSS_CRUELTY_BALANCE = 9
ABYSS_FIGHTER_ACCOUNT = "abyss_burn_fighter"
ABYSS_COMPULSION = "The Abyss wants to be used"
ABYSS_RESIST_CHECK = "Resolve"
ABYSS_PATIENT_ACCOUNT = "abyss_burn_patient"
ABYSS_PATIENT = "Pell Marrow"
ABYSS_PATIENT_ROOM = "The Cinderwell Infirmary"
ABYSS_PATIENT_SCENE = "Fever in the Infirmary"
ABYSS_KINDLED_ACCOUNT = "abyss_burn_linnet"
ABYSS_KINDLED = "Linnet Ashgrove"
ABYSS_FRIEND = "Brann Oake"
ABYSS_COVENANT_MATE = "Corwen Tallis"
ABYSS_KINDLED_ROOM = "The Ashgrove Cellar"
ABYSS_KINDLED_SCENE = "Trouble in the Cellar"
ABYSS_ENTRY_STAGES = (50, 200, 500, 1000, 1500)


def _abyss_check_type(name: str) -> CheckType:
    """The check *name* on the Magic category, weighing Willpower alone (made once)."""
    from world.checks.factories import CheckTypeFactory  # noqa: PLC0415
    from world.checks.models import CheckCategory, CheckType, CheckTypeTrait  # noqa: PLC0415
    from world.traits.models import Trait, TraitType  # noqa: PLC0415

    willpower, _ = Trait.objects.get_or_create(
        name="willpower", defaults={"trait_type": TraitType.STAT}
    )
    category, _ = CheckCategory.objects.get_or_create(name="Magic")
    check = CheckType.objects.filter(name=name, category=category).first() or CheckTypeFactory(
        name=name, category=category
    )
    CheckTypeTrait.objects.get_or_create(check_type=check, trait=willpower)
    return check


def _abyss_resonance(name: str, affinity: object, description: str) -> Resonance:
    """The resonance *name* under *affinity*, made once; refuses one under another affinity."""
    from world.magic.models import Resonance  # noqa: PLC0415

    resonance, _ = Resonance.objects.get_or_create(
        name=name, defaults={"affinity": affinity, "description": description}
    )
    if resonance.affinity_id != affinity.pk:
        msg = f"Resonance {name!r} exists under {resonance.affinity.name}."
        raise ValueError(msg)
    return resonance


def _abyss_corruption_template(resonance: Resonance) -> None:
    """The condition a resonance's corruption lives in, as the accrual service finds it."""
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionStageFactory,
        ConditionTemplateFactory,
    )

    template = ConditionTemplateFactory(
        name=f"Corruption ({resonance.name})",
        corruption_resonance=resonance,
    )
    for order, threshold in enumerate(ABYSS_ENTRY_STAGES, start=1):
        ConditionStageFactory(condition=template, stage_order=order, severity_threshold=threshold)


def _abyss_mishap_tiers() -> None:
    """The two mishap tiers: a deficit of 1 to 5 spills into her threads, a larger one
    seeps into her aura. Each pool holds one infection row for every result (made once)."""
    from actions.factories import (  # noqa: PLC0415
        ConsequencePoolEntryFactory,
        ConsequencePoolFactory,
    )
    from world.checks.constants import EffectType, InfectionTarget  # noqa: PLC0415
    from world.checks.factories import (  # noqa: PLC0415
        ConsequenceEffectFactory,
        ConsequenceFactory,
    )
    from world.magic.factories import MishapPoolTierFactory  # noqa: PLC0415
    from world.magic.models import MishapPoolTier  # noqa: PLC0415
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415

    if not MishapPoolTier.objects.exists():
        for pool_name, label, target, percent, low, high in (
            ("Where the Abyss spills", "Spill", InfectionTarget.THREADS, 70, 1, 5),
            ("Where the Abyss seeps", "Seep", InfectionTarget.AURA, 50, 6, None),
        ):
            pool = ConsequencePoolFactory(name=pool_name)
            for name in CANONICAL_OUTCOME_LEVELS:
                spill = ConsequenceFactory(
                    outcome_tier=ensure_canonical_check_outcome(name), label=f"{label} {name}"
                )
                ConsequenceEffectFactory(
                    consequence=spill,
                    effect_type=EffectType.INFECT_FROM_SURPLUS,
                    infection_target=target,
                    surplus_percent=percent,
                )
                ConsequencePoolEntryFactory(pool=pool, consequence=spill)
            MishapPoolTierFactory(min_deficit=low, max_deficit=high, consequence_pool=pool)


def _abyss_world() -> dict[str, Resonance]:
    """The staff-set numbers every frame stands on; the resonances by name.

    Written from explicit values: Abyssal values a burned point at 1.50 against Primal's 1
    and leaves corruption (coefficient 10, light 10 percent below half Abyssal); the strain
    check reaches all of a burn at every result (so the cast is the preview, whatever the dice
    say); a pull costs 1 resonance and no anima; a past-safe cast draws one mishap row for every
    result that spreads 70 percent of the surplus into the pulled threads (a deficit of 1 to
    5; a larger one draws a second tier whose rows spread it into her aura); Soulfray's
    resilience check is staff-set, so the cast makes its one containment roll and the result
    names the outcome tier it landed in; Primal falls into the
    Abyss at the 1.20 rate and Devotion falls into Cruelty; strengths 1 to 3 are Faint, Strong
    and Blazing, Blazing adding 6 power; Devotion adds nothing to a cast but is kindled by one
    thread-tie situation and Fellowship by the covenant one (rows written with the characters).
    """
    from world.combat.models import StrainBurnReach  # noqa: PLC0415
    from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        ThreadPullCostFactory,
        ensure_conversion_pairs,
        ensure_soulfray_config,
    )
    from world.magic.models import (  # noqa: PLC0415
        Affinity,
        KindledStrengthTier,
        KindlingConfig,
        ResonanceConversion,
    )
    from world.magic.services.corruption import get_corruption_config  # noqa: PLC0415
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.factories import CheckSystemSetupFactory  # noqa: PLC0415
    from world.traits.models import ResultChart  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415

    if not ResultChart.objects.exists():
        CheckSystemSetupFactory.create()
    celestial, primal, abyssal = ensure_conversion_pairs()
    abyssal.burn_value = Decimal("1.50")
    abyssal.corruption_coefficient = 10
    abyssal.save()
    primal.corruption_coefficient = 0
    primal.save()
    Affinity.objects.clear_cache()
    corruption = get_corruption_config()
    corruption.tier_1_coefficient = 10
    corruption.light_corruption_percent = 10
    corruption.full_corruption_from_share = 50
    corruption.save()

    resonances = {
        "Devotion": _abyss_resonance("Devotion", primal, "Loyalty that holds when it costs."),
        "Wonder": _abyss_resonance("Wonder", primal, "Standing still before something vast."),
        "Cruelty": _abyss_resonance("Cruelty", abyssal, "Pleasure taken from another's pain."),
        "Mercy": _abyss_resonance("Mercy", celestial, "Help given to one who cannot repay it."),
        "Fellowship": _abyss_resonance("Fellowship", celestial, "Strength drawn from company."),
    }
    ResonanceConversion.objects.get_or_create(
        source_resonance=resonances["Devotion"],
        target_affinity=abyssal,
        defaults={"target_resonance": resonances["Cruelty"]},
    )

    for rank, name in ((1, "Faint"), (2, "Strong"), (3, "Blazing")):
        KindledStrengthTier.objects.get_or_create(rank=rank, defaults={"name": name})
    blazing = KindledStrengthTier.objects.get(rank=3)
    blazing.cast_power = 6
    blazing.earn_percent = 100
    blazing.save()
    if not KindlingConfig.objects.exists():
        from world.magic.factories import KindlingConfigFactory  # noqa: PLC0415

        KindlingConfigFactory()

    strain = get_strain_config()
    strain.strain_check_type = _abyss_check_type("Ember strain")
    strain.strain_check_difficulty_level = 0
    strain.save()
    for name in CANONICAL_OUTCOME_LEVELS:
        StrainBurnReach.objects.update_or_create(
            outcome_tier=ensure_canonical_check_outcome(name), defaults={"reach_percent": 100}
        )
    ThreadPullCostFactory(tier=1, resonance_cost=1, anima_per_thread=0)
    # Her one containment roll is made once Soulfray has its resilience check (the config row).
    soulfray = ensure_soulfray_config()
    soulfray.resilience_check_type = _abyss_check_type("Ember resilience")
    soulfray.base_check_difficulty_level = 0
    soulfray.save()

    _abyss_mishap_tiers()
    return resonances


def _abyss_caster_thread(sheet: CharacterSheet, resonances: dict[str, Resonance]) -> Thread:
    """Her thread on Ember Craft: 8 Devotion and 2 Cruelty, Devotion leading (made once).

    The pull effect at tier 1 adds 4 power for a Devotion pull, as the demo draws it.
    """
    from world.magic.constants import EffectKind, TargetKind  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        ThreadPullEffectFactory,
        ThreadResonanceFactory,
    )
    from world.magic.models import Gift, Thread  # noqa: PLC0415
    from world.magic.services.thread_rows import refresh_leading_resonance  # noqa: PLC0415
    from world.magic.services.threads import weave_thread  # noqa: PLC0415

    gift = Gift.objects.get(name="Cinderheart")
    thread = Thread.objects.filter(
        owner=sheet, retired_at__isnull=True, target_kind=TargetKind.GIFT
    ).first()
    if thread is None:
        # A Gift thread is always part of a cast of that Gift's techniques, so the pull counts.
        ThreadPullEffectFactory(
            target_kind=TargetKind.GIFT,
            resonance=resonances["Devotion"],
            tier=1,
            flat_bonus_amount=4,
            effect_kind=EffectKind.FLAT_BONUS,
        )
        thread = weave_thread(
            sheet, TargetKind.GIFT, gift, resonances["Devotion"], name=ABYSS_THREAD
        )
    ThreadResonanceFactory(thread=thread, resonance=resonances["Devotion"], amount=8)
    ThreadResonanceFactory(thread=thread, resonance=resonances["Cruelty"], amount=2)
    refresh_leading_resonance(thread)
    sheet.character.threads.invalidate()
    return thread


def _abyss_reset_caster(sheet: CharacterSheet, resonances: dict[str, Resonance]) -> Thread:
    """Put her balances, corruption, anima and thread back to what the frames start from."""
    from world.magic.models import CharacterAnima, CharacterResonance  # noqa: PLC0415

    for name, balance, lifetime in (
        ("Devotion", ABYSS_DEVOTION_BALANCE, 70),
        ("Cruelty", ABYSS_CRUELTY_BALANCE, 30),
    ):
        row = CharacterResonance.objects.get(character_sheet=sheet, resonance=resonances[name])
        row.balance = balance
        row.lifetime_earned = lifetime
        row.corruption_current = 0
        row.save()
    anima = CharacterAnima.objects.get(character=sheet)
    anima.current = anima.maximum
    anima.save()
    return _abyss_caster_thread(sheet, resonances)


def _abyss_build_caster(
    account: AccountDB,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a factory character's location; no RoomProfile
    resonances: dict[str, Resonance],
) -> CharacterSheet:
    """Ysmay Cinderwell, a 70 percent Primal and 30 percent Abyssal mage, played by *account*.

    Her technique, Ember Lash, is benign (it can be cast at nobody), tier 1, at intensity 20
    and control 22: the burn ceiling is half the intensity, 10, and spare control is 2. Devotion
    is in her Gift and kindled at the third strength. She rolls at +100, so every check she
    makes lands on the best result its chart has.
    """
    from actions.factories import ActionTemplateFactory  # noqa: PLC0415
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        BinaryEffectTypeFactory,
        CharacterAnimaFactory,
        CharacterAuraFactory,
        CharacterResonanceFactory,
        CharacterTechniqueFactory,
        GiftFactory,
        TechniqueFactory,
        kindle_resonance,
    )
    from world.magic.models import KindledStrengthTier  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    sheet = CharacterSheet.objects.filter(character__db_key=ABYSS_CASTER).first()
    if sheet is None:
        sheet = _attested_player(ABYSS_CASTER, account, room)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=50, max_health=50, base_max_health=50
        )
        CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        CharacterAuraFactory(character=sheet, celestial="0", primal="70", abyssal="30")
        CharacterResonanceFactory(character_sheet=sheet, resonance=resonances["Devotion"])
        CharacterResonanceFactory(character_sheet=sheet, resonance=resonances["Cruelty"])
        _abyss_corruption_template(resonances["Cruelty"])
        gift = GiftFactory(name="Cinderheart")
        gift.resonances.add(resonances["Devotion"])
        technique = TechniqueFactory(
            name=ABYSS_TECHNIQUE,
            gift=gift,
            intensity=20,
            # Runtime control adds the intensity tier's control on top, so control 12 runs as
            # 2 more than her runtime intensity: 2 spare control.
            control=12,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(
                name="Ember Lash cast", check_type=_abyss_check_type("Ember cast")
            ),
        )
        if technique.tier != 1:
            msg = f"The technique is tier {technique.tier}; the numbers here are tier 1."
            raise ValueError(msg)
        CharacterTechniqueFactory(character=sheet, technique=technique)
        sheet.rollmod = 100
        sheet.save(update_fields=["rollmod"])
        kindle_resonance(sheet, resonances["Devotion"], KindledStrengthTier.objects.get(rank=3))
    _abyss_reset_caster(sheet, resonances)
    return sheet


def _abyss_compulsion(fighter_id: int, resonance_name: str) -> tuple[str, str]:
    """Put the Compulsion on the fighter once; returns its condition's name and resist check.

    The condition wants a resonance worked into her magic, presses *resonance_name* itself (as
    a place or a monster's would), and can be shaken off with a Resolve check at difficulty
    one level. A Partial Success burns 25 percent of her reach, a Failure 40 and a Critical
    Failure all of it.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.conditions.constants import (  # noqa: PLC0415
        BreakFreeMode,
        CompulsionResult,
        CompulsionWant,
        DurationType,
    )
    from world.conditions.factories import (  # noqa: PLC0415
        CompulsionFactory,
        CompulsionResistBandFactory,
        ConditionStruggleBandFactory,
        ConditionTemplateFactory,
    )
    from world.conditions.models import (  # noqa: PLC0415
        Compulsion,
        ConditionCategory,
        ConditionInstance,
    )
    from world.conditions.services import apply_condition  # noqa: PLC0415
    from world.magic.models import Resonance  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415

    character = CharacterSheet.objects.get(pk=fighter_id).character
    resist = _abyss_check_type(ABYSS_RESIST_CHECK)
    category, _ = ConditionCategory.objects.update_or_create(
        name="Compulsion",
        defaults={
            "description": "A pull on how a character acts.",
            "alters_behavior": True,
            "self_shakeable": True,
        },
    )
    template = ConditionTemplateFactory(
        name=ABYSS_COMPULSION,
        category=category,
        description="Praedari presses at your magic.",
        default_duration_type=DurationType.UNTIL_CURED,
    )
    template.break_free_mode = BreakFreeMode.SELF_INITIATED
    template.break_free_check_type = resist
    template.break_free_difficulty_tenths = 10
    template.save()
    compulsion = Compulsion.objects.filter(condition=template).first()
    if compulsion is None:
        compulsion = CompulsionFactory(
            condition=template,
            wants=CompulsionWant.WORK_RESONANCE,
            check_type=resist,
            base_difficulty_level=1,
            difficulty_per_severity_tenths=0,
            resonance=Resonance.objects.get(name=resonance_name),
        )
        for outcome, percent in (
            ("Partial Success", 25),
            ("Failure", 40),
            ("Critical Failure", 100),
        ):
            CompulsionResistBandFactory(
                compulsion=compulsion,
                outcome=ensure_canonical_check_outcome(outcome),
                result=CompulsionResult.COMPULSION_ACTS,
            )
            ConditionStruggleBandFactory(
                condition=template,
                outcome=ensure_canonical_check_outcome(outcome),
                forced_burn_percent=percent,
            )
    if not ConditionInstance.objects.filter(target=character, condition=template).exists():
        apply_condition(character, template, severity=3)
    return template.name, resist.name


def _abyss_nudge(  # noqa: PLR0913 - one held nudge: its name, healer, technique, vow and text
    patient: CharacterSheet,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a factory character's location; no RoomProfile
    *,
    nudge: str,
    resonance: Resonance,
    description: str,
    healer: str,
    healer_account: str,
    technique: str,
    gift: str,
    vow: str,
) -> int:
    """One nudge a vow perk offered *patient*, held until she answers; its instance's id.

    The healer is a played character in *room* who knows *technique* (a Mend), and the nudge
    pushes 2 of *resonance* into the patient's aura each round once it takes hold. Cleared and
    written again on every run, so a second run starts with it waiting.
    """
    from world.conditions.constants import DurationType, ResonanceEffectAction  # noqa: PLC0415
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionInstanceFactory,
        ConditionTemplateFactory,
    )
    from world.conditions.models import (  # noqa: PLC0415
        ConditionCategory,
        ConditionInstance,
        ConditionResonanceEffect,
    )
    from world.covenants.constants import CovenantType  # noqa: PLC0415
    from world.covenants.factories import CovenantRoleFactory  # noqa: PLC0415
    from world.covenants.models import CovenantRole  # noqa: PLC0415
    from world.magic.constants import TechniqueFunction  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        BinaryEffectTypeFactory,
        GiftFactory,
        TechniqueFactory,
        TechniqueFunctionTagFactory,
    )
    from world.magic.models import Technique  # noqa: PLC0415

    healer_sheet = _played_character(
        _account_named(healer_account), healer, room
    ).roster_entry.character_sheet
    role = CovenantRole.objects.filter(name=vow).first() or CovenantRoleFactory(
        name=vow, slug=vow.lower().replace(" ", "-"), covenant_type=CovenantType.DURANCE
    )
    mend = Technique.objects.filter(name=technique).first()
    if mend is None:
        mend = TechniqueFactory(
            name=technique,
            gift=GiftFactory(name=gift),
            intensity=20,
            control=40,
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
        )
        TechniqueFunctionTagFactory(technique=mend, function=TechniqueFunction.MEND)
    category, _ = ConditionCategory.objects.update_or_create(
        name="Pulls on her",
        defaults={"description": "Changes how its bearer acts.", "alters_behavior": True},
    )
    template = ConditionTemplateFactory(
        name=nudge,
        category=category,
        description=description,
        player_description=description,
        default_duration_type=DurationType.UNTIL_CURED,
    )
    ConditionResonanceEffect.objects.get_or_create(
        condition=template,
        resonance=resonance,
        action=ResonanceEffectAction.PUSH_AURA,
        defaults={"amount": 2, "rounds_to_take_hold": 2},
    )
    for old in ConditionInstance.objects.filter(target=patient.character, condition=template):
        old.delete()
    held = ConditionInstanceFactory(
        target=patient.character,
        condition=template,
        severity=1,
        rounds_remaining=None,
        source_character=healer_sheet.character,
        source_technique=mend,
        source_vow=role,
        is_suppressed=True,
        awaiting_consent=True,
    )
    patient.character.conditions.invalidate()
    return held.pk


def _abyss_patient(
    resonances: dict[str, Resonance],
) -> tuple[CharacterSheet, Scene, int, int]:
    """Pell Marrow in an infirmary scene, with two nudges waiting for her answer.

    The first is Reaching for the Light, from Serafine Aldwyn's Lanternlight Mending and her
    vow Hands That Lift (it pushes Mercy); the second is Hungry for More, from Vesper Quill's
    Grasping Mend and her vow Hands That Take (it pushes Cruelty). Returns her sheet, her
    scene and the two instances' ids, accept first.
    """
    account = _attested_player_account(ABYSS_PATIENT_ACCOUNT)
    room = _attested_room(ABYSS_PATIENT_ROOM)
    patient = _attested_player(ABYSS_PATIENT, account, room)
    scene = _attested_scene(room, ((account, True, True),), name=ABYSS_PATIENT_SCENE)
    accept_id = _abyss_nudge(
        patient,
        room,
        nudge="Reaching for the Light",
        resonance=resonances["Mercy"],
        description="Mercy comes a little easier while this is on you.",
        healer="Serafine Aldwyn",
        healer_account="abyss_burn_healer_a",
        technique="Lanternlight Mending",
        gift="Dawn Mending",
        vow="Hands That Lift",
    )
    decline_id = _abyss_nudge(
        patient,
        room,
        nudge="Hungry for More",
        resonance=resonances["Cruelty"],
        description="Cruelty comes a little easier while this is on you.",
        healer="Vesper Quill",
        healer_account="abyss_burn_healer_b",
        technique="Grasping Mend",
        gift="Dusk Mending",
        vow="Hands That Take",
    )
    return patient, scene, accept_id, decline_id


def _abyss_kindled(resonances: dict[str, Resonance]) -> Scene:
    """Linnet Ashgrove in a cellar scene where a friend in danger and her covenant kindle.

    Brann Oake, whom her Devotion thread is tied to, stands there at 10 of 100 health, so
    Devotion is kindled at the third strength. She and Corwen Tallis hold one covenant and
    stand at 30 and 20 of 100, 25 percent together, below the 60 percent staff set, so her
    covenant thread's resonance, Fellowship, is kindled at the second. Wonder is hers and on
    neither thread. Made once; the vitals are written again on every run.
    """
    from world.covenants.factories import (  # noqa: PLC0415
        CharacterCovenantRoleFactory,
        CovenantFactory,
        CovenantRoleFactory,
    )
    from world.covenants.perks.constants import Situation  # noqa: PLC0415
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        CharacterResonanceFactory,
        KindlingSituationFactory,
        ThreadFactory,
    )
    from world.magic.models import KindlingSituation, Thread  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    room = _attested_room(ABYSS_KINDLED_ROOM)
    account = _attested_player_account(ABYSS_KINDLED_ACCOUNT)
    linnet = _attested_player(ABYSS_KINDLED, account, room)
    brann = _attested_player(ABYSS_FRIEND, _attested_player_account("abyss_burn_brann"), room)
    corwen = _attested_player(
        ABYSS_COVENANT_MATE, _attested_player_account("abyss_burn_corwen"), room
    )
    scene = _attested_scene(room, ((account, True, True),), name=ABYSS_KINDLED_SCENE)
    for sheet, health in ((linnet, 30), (brann, 10), (corwen, 20)):
        CharacterVitals.objects.update_or_create(
            character_sheet=sheet,
            defaults={"health": health, "max_health": 100, "base_max_health": 100},
        )
    if not Thread.objects.filter(owner=linnet).exists():
        for name in ("Devotion", "Fellowship", "Wonder"):
            CharacterResonanceFactory(
                character_sheet=linnet, resonance=resonances[name], balance=5, lifetime_earned=5
            )
        tie = ThreadFactory(owner=linnet, resonance=resonances["Devotion"], as_track_thread=True)
        side = tie.target_relationship
        side.target = brann
        side.target_persona = brann.primary_persona
        side.tier = 2
        side.save()
        covenant = CovenantFactory()
        role = CovenantRoleFactory(covenant_type=covenant.covenant_type)
        for member in (linnet, corwen):
            CharacterCovenantRoleFactory(
                character_sheet=member, covenant=covenant, covenant_role=role
            )
        ThreadFactory(
            owner=linnet,
            resonance=resonances["Fellowship"],
            target_kind=TargetKind.COVENANT_ROLE,
            target_trait=None,
            target_covenant_role=role,
            level=10,
        )
        linnet.character.threads.invalidate()
    for situation, strength, extra in (
        (Situation.THREAD_TIE_IN_DANGER, 3, {}),
        (Situation.COVENANT_IN_BAD_SHAPE, 2, {"threshold_percent": 60}),
    ):
        if not KindlingSituation.objects.filter(resonance=None, situation=situation).exists():
            KindlingSituationFactory(
                resonance=None, situation=situation, strength=strength, **extra
            )
    return scene


def seed_abyss_burn_spec(*, username: str) -> AbyssBurnSeed:
    """The rows `abyss-burn-5347.spec.ts` photographs, in an `rt_` database only (#5347).

    Run on a fresh `rt_5347` database (schema and *username*'s account already there); it
    refuses any other. Written from explicit values in the shape the approved demo draws, and
    run again before every run of the spec: a cast spends her balances and moves her thread,
    and an answered nudge is gone, and the seed puts each back.

    *username*'s account plays Ysmay Cinderwell, 70 percent Primal and 30 percent Abyssal, in
    a running scene. Her thread holds 8 Devotion (Primal, leading) and 2 Cruelty (Abyssal); she
    holds 14 Devotion and 9 Cruelty. Her technique channels 20 intensity at control 12, so a
    burn's ceiling is 10 and spare control 2. No fight runs in her room, so a cast past safe
    pays the surplus (a scene with no encounter pays).

    Worked by hand (the demo's walkthrough):

    * She pulls the thread at tier 1 (1 resonance, paid by Devotion, so 13 Devotion are left to
      burn) and burns 3 Devotion and 7 Cruelty: 10 points reach, the ceiling.
    * The thread is 2 of 10, 20 percent Abyssal: floor(20 percent of 10) = 2, plus the 2 spare
      control, is 4 safe, and 7 - 4 = 3 are past safe.
    * Burning 3 Devotion and 3 Cruelty reaches 6: floor(20 percent of 6) = 1, plus 2, is 3 safe,
      and nothing is past it.
    * The spread row moves floor(3 x 70 / 100) = 2 points of the thread's Devotion to Cruelty.

    The rest of the cast, each with its own account: a fighter (Corin Vale, from the strength
    fight spec's seed) carrying a Compulsion that wants Praedari worked into her magic; a patient
    with two held nudges; and a character whose resonances a friend in danger and a covenant
    kindle.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    _require_throwaway_database()
    caster_account = AccountDB.objects.get(username=username)
    fighter_account = _attested_player_account(ABYSS_FIGHTER_ACCOUNT)
    with transaction.atomic():
        resonances = _abyss_world()
        room = _attested_room(ABYSS_ROOM)
        caster = _abyss_build_caster(caster_account, room, resonances)
        scene = _attested_scene(room, ((caster_account, True, True),), name=ABYSS_SCENE)
        thread = _abyss_caster_thread(caster, resonances)
        patient, patient_scene, accept_id, decline_id = _abyss_patient(resonances)
        kindled_scene = _abyss_kindled(resonances)
    fight = seed_strength_fight_spec(username=fighter_account.username)
    compulsion_name, resist_name = _abyss_compulsion(fight.character_id, fight.kindled_name)
    return AbyssBurnSeed(
        player_password=ATTESTED_PASSWORD,
        scene_id=scene.pk,
        scene_name=scene.name,
        caster_name=ABYSS_CASTER,
        caster_id=caster.pk,
        technique_name=ABYSS_TECHNIQUE,
        thread_id=thread.pk,
        devotion_id=resonances["Devotion"].pk,
        devotion_name="Devotion",
        cruelty_id=resonances["Cruelty"].pk,
        cruelty_name="Cruelty",
        devotion_balance=ABYSS_DEVOTION_BALANCE,
        cruelty_balance=ABYSS_CRUELTY_BALANCE,
        compelled_username=fighter_account.username,
        compelled_name=fight.character_name,
        compelled_encounter_id=fight.encounter_id,
        compelled_condition_name=compulsion_name,
        compelled_resonance_name=fight.kindled_name,
        compelled_check_name=resist_name,
        patient_username=ABYSS_PATIENT_ACCOUNT,
        patient_name=ABYSS_PATIENT,
        patient_id=patient.pk,
        patient_scene_id=patient_scene.pk,
        nudge_accept_id=accept_id,
        nudge_accept_name="Reaching for the Light",
        nudge_accept_healer="Serafine Aldwyn",
        nudge_accept_technique="Lanternlight Mending",
        nudge_accept_vow="Hands That Lift",
        nudge_decline_id=decline_id,
        nudge_decline_name="Hungry for More",
        nudge_decline_healer="Vesper Quill",
        nudge_decline_technique="Grasping Mend",
        nudge_decline_vow="Hands That Take",
        kindled_username=ABYSS_KINDLED_ACCOUNT,
        kindled_name=ABYSS_KINDLED,
        kindled_scene_id=kindled_scene.pk,
        tie_resonance_name="Devotion",
        covenant_resonance_name="Fellowship",
        untouched_resonance_name="Wonder",
    )


if TYPE_CHECKING:
    from world.conditions.models import ConditionTemplate
    from world.magic.models import ThreadPerk
    from world.traits.models import Trait


@dataclass(frozen=True)
class ThreadPerksSeed:
    """What `frontend/e2e/evidence/thread-perks-4458.spec.ts` reads back (#4458).

    Three characters of one account, each with a Stamina thread at level 22: the main one
    (the account's selected character, with the full list of perks and the imbue), one standing
    in a room where a scene is running (her refund is refused), and one holding a perk and its
    upgrade (the perk's refund is refused). ``perk_*_id`` are the staff perks the screens list.
    """

    main_name: str
    main_roster_entry_id: int
    main_character_id: int
    main_thread_id: int
    #: The perk the main character owns with her own name and description.
    owned_holding_id: int
    #: The perk she owns that is inactive for lack of resonance points, and its refund.
    inactive_holding_id: int
    perk_small_id: int
    perk_inactive_id: int
    perk_capability_id: int
    perk_upgrade_id: int
    perk_resonance_three_id: int
    perk_costly_id: int
    perk_level_thirty_id: int
    #: What the imbue panel is given to type: the climb from 22 stops at 30 with this much.
    imbue_amount: int
    scene_name: str
    scene_character_id: int
    scene_thread_id: int
    scene_holding_id: int
    upgrade_name: str
    upgrade_character_id: int
    upgrade_thread_id: int
    upgrade_base_holding_id: int
    upgrade_holding_id: int
    staff_username: str
    staff_password: str


#: Invented names for the #4458 evidence run: no game character, trait name or place.
THREAD_PERKS_MAIN = "Tamsin Vale"
THREAD_PERKS_SCENE_CHARACTER = "Wren Holloway"
THREAD_PERKS_UPGRADE_CHARACTER = "Odo Marsh"
THREAD_PERKS_STAFF = "thread_perks_staff"
THREAD_PERKS_STAT = "Stamina"
#: The perk points table the demo's Screen 1 reads: what a thread earns at each level.
THREAD_PERKS_BASELINES = {0: 0, 1: 2, 2: 4, 10: 14, 20: 28, 22: 30, 29: 40, 30: 50}
#: The resonance amounts on the main thread: 65, 20 and 15 percent of 100.
THREAD_PERKS_AMOUNTS = (65, 20, 15)
#: What the perk of the second resonance costs: value 15 times its one limit's 8 tenths.
THREAD_PERKS_INACTIVE_COST = 12
#: The main character's class level, which caps her threads at 30.
THREAD_PERKS_CLASS_LEVEL = 3
#: Plus-or-minus clicks the imbue panel's stepper needs: the rest of the climb is already in the
#: thread's bucket, so a spec presses "+" only this many times.
THREAD_PERKS_IMBUE_CLICKS = 5
THREAD_PERKS_DESCRIPTION = (
    "‹What this perk usually looks like, in two or three sentences that staff write once "
    "for everybody.›"
)
THREAD_PERKS_GUIDANCE = (
    "‹Guidance for the description: what the perk can and cannot look like, written by "
    "staff for this perk.›"
)
THREAD_PERKS_CUSTOM_NAME = "‹custom name›"
THREAD_PERKS_CUSTOM_DESCRIPTION = "‹custom description, a paragraph or two›"


def _perk_condition(  # noqa: PLR0913 - one condition: its name and each effect it carries
    name: str,
    *,
    check_type: CheckType | None = None,
    check_amount: int = 0,
    capability_name: str = "",
    damage_type_name: str = "",
    resistance_amount: int = 0,
) -> ConditionTemplate:
    """The condition a perk puts on its holder, rebuilt from the rows named here.

    One template per perk (the perk's condition is one-to-one), permanent, with a check
    modifier, a capability effect and a damage resistance as asked. Rows an earlier run wrote
    on it are cleared first, so a second run leaves exactly these.
    """
    from world.conditions.constants import DurationType  # noqa: PLC0415
    from world.conditions.factories import (  # noqa: PLC0415
        CapabilityTypeFactory,
        ConditionCapabilityEffectFactory,
        ConditionCategoryFactory,
        ConditionCheckModifierFactory,
        ConditionResistanceModifierFactory,
        ConditionTemplateFactory,
        DamageTypeFactory,
    )
    from world.conditions.models import (  # noqa: PLC0415
        ConditionCapabilityEffect,
        ConditionCheckModifier,
        ConditionResistanceModifier,
    )

    template = ConditionTemplateFactory(
        name=name,
        category=ConditionCategoryFactory(name="Thread perks"),
        is_negative=False,
        default_duration_type=DurationType.PERMANENT,
        default_duration_value=0,
    )
    ConditionCheckModifier.objects.filter(condition=template).delete()
    ConditionCapabilityEffect.objects.filter(condition=template).delete()
    ConditionResistanceModifier.objects.filter(condition=template).delete()
    if check_type is not None:
        ConditionCheckModifierFactory(
            condition=template, check_type=check_type, modifier_value=check_amount
        )
    if capability_name:
        ConditionCapabilityEffectFactory(
            condition=template,
            capability=CapabilityTypeFactory(name=capability_name),
            level_tenths=10,
        )
    if damage_type_name:
        ConditionResistanceModifierFactory(
            condition=template,
            damage_type=DamageTypeFactory(name=damage_type_name),
            modifier_value=resistance_amount,
        )
    return template


def _thread_perks_thread(
    sheet: CharacterSheet,
    stat: Trait,
    amounts: tuple[tuple[Resonance, int], ...],
    *,
    developed_points: int = 0,
) -> Thread:
    """The sheet's Stamina thread at level 22 with no name, holding exactly *amounts*.

    Made once; a later run puts its level, bucket, name and resonance rows back. The leading
    resonance is the one with the most imbued.
    """
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.factories import ThreadFactory, ThreadResonanceFactory  # noqa: PLC0415
    from world.magic.models import Thread, ThreadResonance  # noqa: PLC0415
    from world.magic.services.thread_rows import refresh_leading_resonance  # noqa: PLC0415

    thread = Thread.objects.filter(
        owner=sheet, target_kind=TargetKind.TRAIT, target_trait=stat
    ).first()
    if thread is None:
        thread = ThreadFactory(
            owner=sheet,
            resonance=amounts[0][0],
            target_kind=TargetKind.TRAIT,
            target_trait=stat,
            level=22,
            developed_points=developed_points,
        )
    else:
        thread.level = 22
        thread.developed_points = developed_points
        thread.name = ""
        thread.retired_at = None
        thread.save(update_fields=["level", "developed_points", "name", "retired_at"])
    ThreadResonance.objects.filter(thread=thread).exclude(
        resonance__in=[resonance for resonance, _ in amounts]
    ).delete()
    for resonance, amount in amounts:
        ThreadResonanceFactory(thread=thread, resonance=resonance, amount=amount)
    refresh_leading_resonance(thread)
    sheet.character.threads.invalidate()
    return thread


def _thread_perks_catalog(stat: Trait, resonances: dict[str, Resonance]) -> dict[str, ThreadPerk]:
    """The seven staff perks of the demo's Screen 1, keyed by a short name.

    Every perk fits Stamina threads. Each is written from explicit values and rewritten on a
    second run, with its condition and, for the second perk, its one limit.
    """
    from world.checks.factories import CheckCategoryFactory, CheckTypeFactory  # noqa: PLC0415
    from world.covenants.constants import FocusPickLimitKind  # noqa: PLC0415
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.models import ThreadPerk, ThreadPerkLimit  # noqa: PLC0415
    from world.magic.services.perks import perk_cost  # noqa: PLC0415

    check = CheckTypeFactory(name="‹check type›", category=CheckCategoryFactory(name="Magic"))

    def perk(  # noqa: PLR0913 - one catalog row: its name, worth, level, text and effects
        name: str,
        *,
        value: int,
        min_level: int,
        described: bool = True,
        condition: ConditionTemplate | None = None,
        resonance: Resonance | None = None,
        needs_points: int = 0,
        requires: ThreadPerk | None = None,
    ) -> ThreadPerk:
        row, _ = ThreadPerk.objects.update_or_create(
            name=name,
            defaults={
                "description": THREAD_PERKS_DESCRIPTION if described else "",
                "description_guidance": THREAD_PERKS_GUIDANCE,
                "target_kind": TargetKind.TRAIT,
                "target_trait": stat,
                "min_thread_level": min_level,
                "value": value,
                "resonance": resonance,
                "required_resonance_points": needs_points,
                "requires": requires,
                "condition_template": condition,
            },
        )
        return row

    small = perk(
        "‹small Stamina perk›",
        value=1,
        min_level=1,
        condition=_perk_condition(
            "‹condition for small Stamina perk›", check_type=check, check_amount=2
        ),
    )
    inactive = perk(
        "‹perk of resonance two›",
        value=15,
        min_level=10,
        resonance=resonances["two"],
        needs_points=8,
        condition=_perk_condition("‹condition for this perk›", check_type=check, check_amount=4),
    )
    ThreadPerkLimit.objects.filter(perk=inactive).exclude(kind=FocusPickLimitKind.SETTING).delete()
    ThreadPerkLimit.objects.update_or_create(
        perk=inactive,
        kind=FocusPickLimitKind.SETTING,
        defaults={
            "frequency_tenths": 8,
            "reduction": 0,
            "description": "‹limit description›",
        },
    )
    # The levels of the next four put them in the order the demo draws them (the list sorts by
    # level, then name); they are all open to a level 22 thread.
    capability = perk(
        "‹capability perk›",
        value=6,
        min_level=2,
        resonance=resonances["one"],
        condition=_perk_condition(
            "‹condition for capability perk›",
            capability_name="‹capability›",
            damage_type_name="‹damage type›",
            resistance_amount=3,
        ),
    )
    upgrade = perk(
        "‹better small Stamina perk›",
        value=3,
        min_level=3,
        described=False,
        requires=small,
        condition=_perk_condition(
            "‹condition for better small Stamina perk›",
            check_type=check,
            check_amount=3,
        ),
    )
    third = perk(
        "‹perk of resonance three›",
        value=5,
        min_level=4,
        described=False,
        resonance=resonances["three"],
        needs_points=10,
        condition=_perk_condition(
            "‹condition for perk of resonance three›", check_type=check, check_amount=3
        ),
    )
    costly = perk("‹costly perk›", value=20, min_level=5, described=False)
    thirty = perk("‹level 30 perk›", value=4, min_level=30)
    if perk_cost(inactive) != THREAD_PERKS_INACTIVE_COST:
        msg = f"{inactive.name} costs {perk_cost(inactive)}, not {THREAD_PERKS_INACTIVE_COST}."
        raise RuntimeError(msg)
    return {
        "small": small,
        "inactive": inactive,
        "capability": capability,
        "upgrade": upgrade,
        "third": third,
        "costly": costly,
        "thirty": thirty,
    }


def _thread_perks_imbue_state(sheet: CharacterSheet, thread: Thread, resonance: Resonance) -> int:
    """What the web imbue from 22 needs, and the amount the spec types to climb to 30 and stop.

    The Rite of Imbuing is known, the level 30 boundary is unlocked, the character's Stamina
    allows 30 (so does her class level 3), she holds plenty of the paying resonance and has
    action points. The thread's bucket already holds all of the climb but
    ``THREAD_PERKS_IMBUE_CLICKS`` points, so the stepper needs few clicks. Returns that amount.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.magic.constants import TargetKind  # noqa: PLC0415
    from world.magic.factories import ImbuingRitualFactory  # noqa: PLC0415
    from world.magic.models import (  # noqa: PLC0415
        CharacterResonance,
        PendingRitualEffect,
        ThreadLevelUnlock,
    )
    from world.magic.services.aura import ensure_aura  # noqa: PLC0415
    from world.magic.services.threads import get_imbue_cost_multiplier  # noqa: PLC0415
    from world.progression.services.dev_cost import dp_cost_for_step  # noqa: PLC0415

    ensure_aura(sheet)
    PendingRitualEffect.objects.filter(character=sheet).delete()
    ImbuingRitualFactory()
    ThreadLevelUnlock.objects.get_or_create(
        thread=thread, unlocked_level=30, defaults={"xp_spent": 0}
    )
    CharacterResonance.objects.update_or_create(
        character_sheet=sheet,
        resonance=resonance,
        defaults={"balance": 500, "lifetime_earned": 500},
    )
    pool = ActionPointPool.get_or_create_for_character(sheet.character)
    pool.current = pool.maximum
    pool.save(update_fields=["current"])
    multiplier = get_imbue_cost_multiplier(TargetKind.TRAIT)
    needed = sum(dp_cost_for_step(level) * multiplier for level in range(22, 30))
    amount = min(THREAD_PERKS_IMBUE_CLICKS, needed)
    thread.developed_points = needed - amount
    thread.save(update_fields=["developed_points"])
    return amount


def seed_thread_perks_spec(*, username: str) -> ThreadPerksSeed:  # noqa: PLR0915
    """The thread perk screens' state for *username*: three characters and seven perks.

    Run it again before every run of the evidence spec: each run deletes the perks the three
    characters hold and writes them again, resets the three threads (level, bucket, resonance
    rows) and the action points, and rewrites the perk points table and the refund cost.

    *username* plays "Tamsin Vale" (class level 3, the account's selected character) with a
    Stamina thread at level 22: 30 perk points earned, 13 spent (her first perk for 1, a perk
    of the second resonance for 12) and 17 free. Her thread holds 65, 20 and 15 of three
    resonances, which are 19, 6 and 4 of its points, so the perk of the second resonance
    (needing 8) is inactive, and the perk of the third (needing 10) is listed without a buy.
    "Wren Holloway" stands in a room where a scene is running and holds the first perk; "Odo
    Marsh" is in no scene and holds the first perk and its upgrade. A staff superuser account
    with a fresh password reads the admin pages.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.checks.constants import ModifierLane  # noqa: PLC0415
    from world.checks.modifier_models import ModifierLevelBaseline  # noqa: PLC0415
    from world.classes.factories import CharacterClassLevelFactory  # noqa: PLC0415
    from world.classes.models import CharacterClassLevel  # noqa: PLC0415
    from world.conditions.models import ConditionInstance  # noqa: PLC0415
    from world.magic.factories import ThreadPerkHoldingFactory  # noqa: PLC0415
    from world.magic.models import (  # noqa: PLC0415
        CharacterResonance,
        Resonance,
        ThreadPerkConfig,
        ThreadPerkHolding,
    )
    from world.magic.services.perks import sync_thread_perks  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue, Trait, TraitType  # noqa: PLC0415

    with transaction.atomic():
        account = AccountDB.objects.get(username=username)
        _, staff_password = _attested_privileged_account(THREAD_PERKS_STAFF, staff=True)

        for level, baseline in THREAD_PERKS_BASELINES.items():
            ModifierLevelBaseline.objects.update_or_create(
                lane=ModifierLane.THREAD_PERK_POINTS, level=level, defaults={"baseline": baseline}
            )
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.THREAD_PERK_POINTS).exclude(
            level__in=list(THREAD_PERKS_BASELINES)
        ).delete()
        ThreadPerkConfig.objects.update_or_create(pk=1, defaults={"refund_ap_cost": 1})

        celestial, primal, abyssal = _canonical_affinities()
        resonances = {
            key: Resonance.objects.update_or_create(
                name=f"‹resonance {key}›", defaults={"affinity": affinity}
            )[0]
            for key, affinity in (("one", primal), ("two", celestial), ("three", abyssal))
        }
        stat, _ = Trait.objects.get_or_create(
            name=THREAD_PERKS_STAT,
            defaults={"trait_type": TraitType.STAT, "description": "Endurance."},
        )
        perks = _thread_perks_catalog(stat, resonances)

        main_room = _attested_room("The Quiet Loft")
        scene_room = _attested_room("The Lamplit Hall")
        upgrade_room = _attested_room("The Cold Cellar")
        main = _played_character(account, THREAD_PERKS_MAIN, main_room)
        scene_tenure = _played_character(account, THREAD_PERKS_SCENE_CHARACTER, scene_room)
        upgrade_tenure = _played_character(account, THREAD_PERKS_UPGRADE_CHARACTER, upgrade_room)
        scene = _attested_scene(
            scene_room, ((account, False, True),), name="Supper in the Lamplit Hall"
        )
        sheets = [t.roster_entry.character_sheet for t in (main, scene_tenure, upgrade_tenure)]
        main_sheet, scene_sheet, upgrade_sheet = sheets

        # Clear what an earlier run left: the held perks and the conditions they put on each.
        templates = [row.condition_template for row in perks.values() if row.condition_template]
        ConditionInstance.objects.filter(
            target__in=[sheet.character for sheet in sheets], condition__in=templates
        ).delete()
        ThreadPerkHolding.objects.filter(thread__owner__in=sheets).delete()
        for sheet in sheets:
            sheet.character.conditions.invalidate()
            pool = ActionPointPool.get_or_create_for_character(sheet.character)
            pool.current = pool.maximum
            pool.save(update_fields=["current"])

        existing_class_level = CharacterClassLevel.objects.filter(
            character=main_sheet, is_primary=True
        ).first()
        if existing_class_level is None:
            CharacterClassLevelFactory(
                character=main_sheet, level=THREAD_PERKS_CLASS_LEVEL, is_primary=True
            )
        elif existing_class_level.level != THREAD_PERKS_CLASS_LEVEL:
            existing_class_level.level = THREAD_PERKS_CLASS_LEVEL
            existing_class_level.save(update_fields=["level"])
        CharacterTraitValue.objects.update_or_create(
            character=main_sheet, trait=stat, defaults={"value": 50}
        )
        for resonance in resonances.values():
            CharacterResonance.objects.update_or_create(
                character_sheet=main_sheet,
                resonance=resonance,
                defaults={"balance": 500, "lifetime_earned": 500},
            )

        main_thread = _thread_perks_thread(
            main_sheet,
            stat,
            tuple(zip(resonances.values(), THREAD_PERKS_AMOUNTS, strict=True)),
        )
        imbue_amount = _thread_perks_imbue_state(main_sheet, main_thread, resonances["one"])
        owned = ThreadPerkHoldingFactory(
            thread=main_thread,
            perk=perks["small"],
            custom_name=THREAD_PERKS_CUSTOM_NAME,
            custom_description=THREAD_PERKS_CUSTOM_DESCRIPTION,
            points_spent=1,
        )
        inactive = ThreadPerkHoldingFactory(
            thread=main_thread,
            perk=perks["inactive"],
            custom_name="‹second custom name›",
            points_spent=12,
        )

        lead = ((resonances["one"], 100),)
        scene_thread = _thread_perks_thread(scene_sheet, stat, lead)
        scene_holding = ThreadPerkHoldingFactory(
            thread=scene_thread,
            perk=perks["small"],
            custom_name=THREAD_PERKS_CUSTOM_NAME,
            points_spent=1,
        )
        upgrade_name = "‹name of the upgrade›"
        upgrade_thread = _thread_perks_thread(upgrade_sheet, stat, lead)
        base_holding = ThreadPerkHoldingFactory(
            thread=upgrade_thread,
            perk=perks["small"],
            custom_name=THREAD_PERKS_CUSTOM_NAME,
            points_spent=1,
        )
        upgrade_holding = ThreadPerkHoldingFactory(
            thread=upgrade_thread, perk=perks["upgrade"], custom_name=upgrade_name, points_spent=3
        )
        for sheet in sheets:
            sync_thread_perks(sheet)
        set_selected_entry(PlayerData.objects.get(account=account), main.roster_entry)

    return ThreadPerksSeed(
        main_name=THREAD_PERKS_MAIN,
        main_roster_entry_id=main.roster_entry.pk,
        main_character_id=main_sheet.pk,
        main_thread_id=main_thread.pk,
        owned_holding_id=owned.pk,
        inactive_holding_id=inactive.pk,
        perk_small_id=perks["small"].pk,
        perk_inactive_id=perks["inactive"].pk,
        perk_capability_id=perks["capability"].pk,
        perk_upgrade_id=perks["upgrade"].pk,
        perk_resonance_three_id=perks["third"].pk,
        perk_costly_id=perks["costly"].pk,
        perk_level_thirty_id=perks["thirty"].pk,
        imbue_amount=imbue_amount,
        scene_name=scene.name,
        scene_character_id=scene_sheet.pk,
        scene_thread_id=scene_thread.pk,
        scene_holding_id=scene_holding.pk,
        upgrade_name=upgrade_name,
        upgrade_character_id=upgrade_sheet.pk,
        upgrade_thread_id=upgrade_thread.pk,
        upgrade_base_holding_id=base_holding.pk,
        upgrade_holding_id=upgrade_holding.pk,
        staff_username=THREAD_PERKS_STAFF,
        staff_password=staff_password,
    )


@dataclass(frozen=True)
class CombatLevelsSeed:
    """What `frontend/e2e/evidence/combat-levels-5424.spec.ts` reads back (#5424)."""

    fight_character_id: int
    encounter_id: int
    scene_id: int
    scene_account: str
    staff_account: str
    password: str


#: Every account the combat-levels spec signs in as shares the e2e password. The fight belongs to
#: ``e2e_test_account``. The scene and the technique builder each get an account of their own, so
#: the scene seed's selected character never changes the character the fight spec connects as.
LEVELS_SPEC_PASSWORD = "TestPass123!"  # noqa: S105 - the public e2e password, throwaway databases
LEVELS_SPEC_SCENE_ACCOUNT = "rt_5424_scene"
LEVELS_SPEC_STAFF_ACCOUNT = "rt_5424_staff"
LEVELS_SPEC_GIFT = "<placeholder> Builder gift"
#: How much of the Fraying stage's draw is a row that can lose the character, against safe rows.
LEVELS_SPEC_KILL_WEIGHT = 1
LEVELS_SPEC_SAFE_WEIGHT = 3


def _levels_account(username: str, *, staff: bool) -> AccountDB:
    """A verified account with the shared e2e password, made once; staff when asked."""
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.seeds.test_account import seed_test_account  # noqa: PLC0415

    seed_test_account(
        username=username, email=f"{username}@example.com", password=LEVELS_SPEC_PASSWORD
    )
    account = AccountDB.objects.get(username=username)
    account.is_staff = staff
    account.is_superuser = staff
    account.save()
    return account


def _levels_dodge_capability(sheet: CharacterSheet) -> None:
    """Give the character a way to dodge: a traversal capability and a dodging application."""
    from world.conditions.factories import CapabilityTypeFactory  # noqa: PLC0415
    from world.mechanics.factories import (  # noqa: PLC0415
        ModifierCategoryFactory,
        MovementApplicationFactory,
    )
    from world.mechanics.models import (  # noqa: PLC0415
        CharacterModifier,
        ModifierSource,
        ModifierTarget,
    )

    traversal = CapabilityTypeFactory(name="traversal", innate_level_tenths=0)
    MovementApplicationFactory(name="Tumble", capability=traversal, dodges=True)
    target, _ = ModifierTarget.objects.get_or_create(
        name=f"capability_{traversal.pk}",
        category=ModifierCategoryFactory(name="capability"),
        defaults={
            "description": "",
            "display_order": 0,
            "is_active": True,
            "target_capability": traversal,
        },
    )
    if not CharacterModifier.objects.filter(character=sheet, target=target).exists():
        CharacterModifier.objects.create(
            character=sheet, target=target, value=3, source=ModifierSource.objects.create()
        )


def _levels_magic_defense(sheet: CharacterSheet) -> None:
    """Give the character Blink Step, a technique that answers her dodges: a magic way to defend.

    The same shape as the dodging journey's Blink Step. Idempotent: a second run teaches nothing
    twice.
    """
    from actions.factories import ActionTemplateFactory  # noqa: PLC0415
    from world.areas.positioning.constants import CreatureTraversal  # noqa: PLC0415
    from world.checks.factories import CheckTypeFactory  # noqa: PLC0415
    from world.conditions.factories import CapabilityTypeFactory  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        CharacterTechniqueFactory,
        TechniqueCapabilityGrantFactory,
        TechniqueFactory,
    )
    from world.magic.models import CharacterTechnique  # noqa: PLC0415
    from world.mechanics.factories import (  # noqa: PLC0415
        MovementApplicationFactory,
        PropertyFactory,
    )

    if CharacterTechnique.objects.filter(character=sheet, technique__name="Blink Step").exists():
        return
    traversal = CapabilityTypeFactory(name="traversal", innate_level_tenths=0)
    teleport = PropertyFactory(name="teleport")
    MovementApplicationFactory(
        name="Evade",
        capability=traversal,
        required_effect_property=teleport,
        dodges=True,
        way_of_moving=CreatureTraversal.BLINKS,
    )
    blink_step = TechniqueFactory(
        name="Blink Step",
        anima_cost=2,
        intensity=1,
        control=1,
        action_template=ActionTemplateFactory(check_type=CheckTypeFactory(name="Blink Cast")),
    )
    blink_step.properties.add(teleport)
    TechniqueCapabilityGrantFactory(
        technique=blink_step, capability=traversal, base_value=4, intensity_multiplier=0
    )
    CharacterTechniqueFactory(character=sheet, technique=blink_step)


def _levels_fight() -> tuple[int, int]:
    """The thrown-strike fight made deadly, with a held dodge: (character id, encounter id).

    The fight is declaring, round 1, and the character stands in the Lane able to dodge, by
    trained Tumble and by Blink Step, so she has a magic way to defend. Every
    run turns the dodge back on, points it at no landing and reopens the round, so the spec
    always starts from a set dodge. Her anima is empty, so the strike's enchantment costs more
    than she has and its Soulfray warning shows. A scene cast never shows the risk of losing
    the character, because a scene cast is never lethal; a cast in a deadly fight does.
    """
    from world.combat.constants import RiskLevel  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.magic.models import CharacterAnima  # noqa: PLC0415

    thrown = seed_thrown_strike_spec(username="e2e_test_account")
    participant = CombatParticipant.objects.filter(encounter_id=thrown.encounter_id).get()
    _levels_dodge_capability(participant.character_sheet)
    _levels_magic_defense(participant.character_sheet)
    encounter = participant.encounter
    encounter.risk_level = RiskLevel.LETHAL
    encounter.save(update_fields=["risk_level"])
    participant.dodge_enabled = True
    participant.dodge_landing = None
    participant.save(update_fields=["dodge_enabled", "dodge_landing"])
    anima = CharacterAnima.objects.get(character=participant.character_sheet)
    anima.current = 0
    anima.save(update_fields=["current"])
    return thrown.character_id, thrown.encounter_id


def _levels_loss_pool() -> object:
    """A placeholder consequence pool with a row that can lose the character at every result."""
    from actions.factories import (  # noqa: PLC0415
        ConsequencePoolEntryFactory,
        ConsequencePoolFactory,
    )
    from world.checks.factories import ConsequenceFactory  # noqa: PLC0415
    from world.traits.models import CheckOutcome  # noqa: PLC0415

    pool = ConsequencePoolFactory(name="<placeholder> Fraying draw")
    for tier in CheckOutcome.objects.all():
        for label, loss, weight in (
            (f"<placeholder> Fraying loss {tier.name}", True, LEVELS_SPEC_KILL_WEIGHT),
            (f"<placeholder> Fraying safe {tier.name}", False, LEVELS_SPEC_SAFE_WEIGHT),
        ):
            consequence = ConsequenceFactory(
                outcome_tier=tier, label=label, character_loss=loss, weight=weight
            )
            ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
    return pool


def _levels_soulfray_loss_risk() -> None:
    """Give the shortfall seed's Fraying stage a pool whose rows can lose the character.

    The warning reads the risk from that pool's own rows. Idempotent: a second run adds no
    second pool.
    """
    from world.conditions.models import ConditionStage  # noqa: PLC0415

    stage = ConditionStage.objects.get(name=SOULFRAY_SHORTFALL_STAGE)
    if stage.consequence_pool_id is None:
        stage.consequence_pool = _levels_loss_pool()
        stage.save(update_fields=["consequence_pool"])


def seed_combat_levels_spec() -> CombatLevelsSeed:
    """Everything the #5424 evidence spec reads, in an ``rt_`` database only.

    The combat panel: ``e2e_test_account``'s Strike Tester in a deadly fight, able to dodge,
    with no anima left. The Soulfray rows: the Fraying stage's pool can lose the character
    (a quarter of its weight). The scene: the shadow caster of
    :func:`seed_soulfray_shortfall_spec`, owned by ``rt_5424_scene``. The technique builder: a
    staff account, two damage types and a gift so the page loads. Idempotent.
    """
    from world.conditions.models import DamageType  # noqa: PLC0415
    from world.magic.models import Gift  # noqa: PLC0415

    _require_throwaway_database()
    fight_character_id, encounter_id = _levels_fight()

    _levels_account(LEVELS_SPEC_SCENE_ACCOUNT, staff=False)
    scene = seed_soulfray_shortfall_spec(username=LEVELS_SPEC_SCENE_ACCOUNT)
    _levels_soulfray_loss_risk()

    _levels_account(LEVELS_SPEC_STAFF_ACCOUNT, staff=True)
    for name in ("Physical", "Fire"):
        DamageType.objects.get_or_create(name=name)
    Gift.objects.get_or_create(name=LEVELS_SPEC_GIFT)

    return CombatLevelsSeed(
        fight_character_id=fight_character_id,
        encounter_id=encounter_id,
        scene_id=scene.scene_id,
        scene_account=LEVELS_SPEC_SCENE_ACCOUNT,
        staff_account=LEVELS_SPEC_STAFF_ACCOUNT,
        password=LEVELS_SPEC_PASSWORD,
    )


@dataclass(frozen=True)
class FightHealingSeed:
    """What `frontend/e2e/evidence/fight-healing-5436.spec.ts` reads back (#5436)."""

    scene_id: int
    scene_name: str
    encounter_id: int
    healer_character: str
    ally_character: str
    ally_account: str
    scene_healer_character: str
    scene_healer_account: str
    password: str


FIGHT_HEALING_PASSWORD = "TestPass123!"  # noqa: S105 - the public e2e password, throwaway databases
FIGHT_HEALING_ALLY_ACCOUNT = "rt_5436_ally"
FIGHT_HEALING_ALLY = "Brannoch Vale"
#: The scene's own healer stands outside the fight. A fighter is engaged, and a scene Treat is
#: refused to an engaged helper (only a cast mends in a fight), so the Treat dialog is read as
#: a character who is not fighting.
FIGHT_HEALING_SCENE_ACCOUNT = "rt_5436_scene"
FIGHT_HEALING_SCENE_HEALER = "Brin Ashdale"
FIGHT_HEALING_SCENE = "Skirmish at the Steading"
FIGHT_HEALING_TECHNIQUE = "Field Mend"
#: The fight is declaring this round. A wound is healable up to 75 percent of its size, less 5
#: points for each round since the end of the round after it landed (the tuning default).
FIGHT_HEALING_ROUND = 3
#: (kind, size, round it landed in, health already mended), listed major first, then by round.
#: At round 3 these read 33 and 30 healable (round 2 wounds, 75 percent), 14 (round 1, 70
#: percent), and the round 3 wound still filling, so it heals next round.
FIGHT_HEALING_WOUNDS = (
    ("major", 45, 2, 0),
    ("major", 41, 2, 0),
    ("minor", 21, 1, 0),
    ("minor", 8, 3, 0),
)


def _fight_healing_technique(healer: CharacterSheet) -> None:
    """Give the healer Field Mend: a technique tagged Mend whose treatment mends a wound.

    The same construction as the fight wounds journey's Field Mend. The treatment template is
    also what the scene's Treat dialog offers. Idempotent: a second run teaches nothing twice.
    """
    from actions.factories import ActionTemplateFactory  # noqa: PLC0415
    from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory  # noqa: PLC0415
    from world.conditions.constants import TreatmentTargetKind  # noqa: PLC0415
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionTemplateFactory,
        TreatmentTemplateFactory,
    )
    from world.magic.constants import TechniqueFunction  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        BinaryEffectTypeFactory,
        CharacterTechniqueFactory,
        GiftFactory,
        TechniqueFactory,
        TechniqueFunctionTagFactory,
    )
    from world.magic.models import CharacterTechnique, TechniqueTreatment  # noqa: PLC0415
    from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415
    from world.traits.models import Trait, TraitType  # noqa: PLC0415

    if CharacterTechnique.objects.filter(
        character=healer, technique__name=FIGHT_HEALING_TECHNIQUE
    ).exists():
        return
    willpower = Trait.objects.filter(name__iexact="willpower").first() or Trait.objects.create(
        name="willpower", trait_type=TraitType.STAT
    )
    treatment = TreatmentTemplateFactory(
        name="Field Mend Treatment",
        target_kind=TreatmentTargetKind.PRIMARY,
        target_condition=ConditionTemplateFactory(name="<placeholder> Field wound"),
        check_type=CheckTypeFactory(name="Field Mend Treatment Check"),
        target_difficulty_level=0,
        scene_required=False,
        once_per_scene_per_helper=False,
        once_per_wound_per_helper=True,
        mend_on_success=5,
    )
    check_type = CheckTypeFactory(name="Field Mend Cast")
    CheckTypeTraitFactory(check_type=check_type, trait=willpower, weight=1)
    technique = TechniqueFactory(
        name=FIGHT_HEALING_TECHNIQUE,
        gift=GiftFactory(name="Mending"),
        anima_cost=1,
        effect_type=BinaryEffectTypeFactory(),
        damage_profile=False,
        action_template=ActionTemplateFactory(check_type=check_type),
    )
    TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.MEND)
    TechniqueTreatment.objects.create(
        technique=technique,
        treatment_template=treatment,
        target_kind=ConditionTargetKind.ALLY,
        minimum_success_level=1,
    )
    CharacterTechniqueFactory(character=healer, technique=technique)


def _fight_healing_wounds(ally: CharacterSheet, encounter: object) -> None:
    """The ally's four wounds in the fight, written fresh: any an earlier run left go first."""
    from world.vitals.models import Wound  # noqa: PLC0415

    for wound in Wound.objects.filter(character_sheet=ally):
        wound.delete()
    for kind, size, landed, mended in FIGHT_HEALING_WOUNDS:
        Wound.objects.create(
            character_sheet=ally,
            kind=kind,
            damage_taken=size,
            health_mended_total=mended,
            created_encounter=encounter,
            created_round=landed,
        )


def _fight_healing_scene(
    encounter: object,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room the scene is attached to
    seats: tuple[tuple[AccountDB, bool, bool], ...],
) -> Scene:
    """The room's one running scene, and the scene the fight belongs to.

    The web client finds a fight through the scene the room is running (``/api/combat/?scene=``),
    so the fight's own scene (the thrown strike seed's factory scene) is renamed and used as the
    scene, never a second scene beside it: a second active scene is the one the room resolves to,
    and the fight is then not found, so the Combat mode never appears. A scene an earlier run made
    under the name is kept and the fight is pointed at it; every other scene in the room is ended.
    """
    from world.scenes.interaction_services import invalidate_active_scene_cache  # noqa: PLC0415
    from world.scenes.models import Scene  # noqa: PLC0415

    fight_scene = encounter.scene
    if fight_scene is not None and not Scene.objects.filter(name=FIGHT_HEALING_SCENE).exists():
        fight_scene.name = FIGHT_HEALING_SCENE
        fight_scene.description = "Wounded fighters, and a few hands to tend them."
        fight_scene.save(update_fields=["name", "description"])
    scene = _attested_scene(room, seats, name=FIGHT_HEALING_SCENE)
    if encounter.scene_id != scene.pk:
        encounter.scene = scene
        encounter.save(update_fields=["scene"])
    for other in Scene.objects.active_for_room(room).exclude(pk=scene.pk):
        other.is_active = False
        other.save(update_fields=["is_active"])
    invalidate_active_scene_cache(room)
    return scene


def seed_fight_healing_spec() -> FightHealingSeed:
    """Everything the #5436 evidence spec reads, in an ``rt_`` database only.

    ``e2e_test_account``'s Strike Tester is the healer, an active fighter who knows Field Mend.
    The ally, Brannoch Vale (account ``rt_5436_ally``), fights beside her in the Lane and carries
    four wounds: two major (45 and 41, round 2), a round 1 minor wound of 21 and a round 3 minor
    wound of 8. The fight is declaring round 3 with nothing declared, so the picker reads 33, 30
    and 14 healable and the last row heals next round. A scene runs in the same room, and Brin
    Ashdale (account ``rt_5436_scene``, not in the fight) and the ally have each posed in it, so
    Brin's persona menu on the ally opens a Treat dialog that lists the ally's three open
    wounds (a wound still filling is not offered). Idempotent: a second run rewrites the
    wounds, clears the declarations and puts the fight back at round 3. Prints the scene name,
    fight id and character names.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.areas.positioning.models import Position  # noqa: PLC0415
    from world.areas.positioning.services import place_in_position  # noqa: PLC0415
    from world.combat.constants import PaceMode, ParticipantStatus  # noqa: PLC0415
    from world.combat.factories import CombatParticipantFactory  # noqa: PLC0415
    from world.combat.models import (  # noqa: PLC0415
        CombatEncounter,
        CombatParticipant,
        CombatRoundAction,
    )
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    _require_throwaway_database()
    thrown = seed_thrown_strike_spec(username="e2e_test_account")
    fight_character_id, encounter_id = thrown.character_id, thrown.encounter_id
    healer_account = AccountDB.objects.get(username="e2e_test_account")
    ally_account = _levels_account(FIGHT_HEALING_ALLY_ACCOUNT, staff=False)
    scene_account = _levels_account(FIGHT_HEALING_SCENE_ACCOUNT, staff=False)

    with transaction.atomic():
        encounter = CombatEncounter.objects.get(pk=encounter_id)
        healer_entry = RosterEntry.objects.get(character_sheet__character_id=fight_character_id)
        healer = healer_entry.character_sheet
        room = healer.character.location

        ally_tenure = _played_character(ally_account, FIGHT_HEALING_ALLY, room)
        ally_entry = ally_tenure.roster_entry
        ally = ally_entry.character_sheet
        if not CharacterVitals.objects.filter(character_sheet=ally).exists():
            CharacterVitals.objects.create(
                character_sheet=ally, health=85, max_health=200, base_max_health=200
            )
        place_in_position(ally.character, Position.objects.get(room=room, name="Lane"))
        if not CombatParticipant.objects.filter(encounter=encounter, character_sheet=ally).exists():
            CombatParticipantFactory(
                encounter=encounter, character_sheet=ally, status=ParticipantStatus.ACTIVE
            )

        scene_entry = _played_character(
            scene_account, FIGHT_HEALING_SCENE_HEALER, room
        ).roster_entry
        scene_healer = scene_entry.character_sheet
        _fight_healing_technique(healer)
        _fight_healing_wounds(ally, encounter)

        # Round 3, declaring, nothing declared yet: a second run starts from the same screen.
        # The pace is manual: declaring does not mark her ready, so the screen is not locked
        # after she declares and a reload shows the declaration with the pickers still open.
        for action in CombatRoundAction.objects.filter(participant__encounter=encounter):
            action.delete()
        encounter.round_number = FIGHT_HEALING_ROUND
        encounter.status = RoundStatus.DECLARING
        encounter.pace_mode = PaceMode.MANUAL
        encounter.save(update_fields=["round_number", "status", "pace_mode"])

        for account, entry in (
            (healer_account, healer_entry),
            (ally_account, ally_entry),
            (scene_account, scene_entry),
        ):
            set_selected_entry(PlayerData.objects.get(account=account), entry)
        scene = _fight_healing_scene(
            encounter,
            room,
            (
                (scene_account, False, True),
                (healer_account, False, False),
                (ally_account, False, False),
            ),
        )
        for sheet, text in (
            (ally, "Brannoch Vale presses a hand to his side and keeps his feet."),
            (scene_healer, "Brin Ashdale kneels by the wounded man with a roll of linen."),
        ):
            _consent_binds_pose(sheet, scene, text)

    seed = FightHealingSeed(
        scene_id=scene.pk,
        scene_name=scene.name,
        encounter_id=encounter_id,
        healer_character=healer.character.db_key,
        ally_character=ally.character.db_key,
        ally_account=FIGHT_HEALING_ALLY_ACCOUNT,
        scene_healer_character=scene_healer.character.db_key,
        scene_healer_account=FIGHT_HEALING_SCENE_ACCOUNT,
        password=FIGHT_HEALING_PASSWORD,
    )
    print(
        f"SEEDED scene={seed.scene_name!r} (id {seed.scene_id}) fight_id={seed.encounter_id} "
        f"healer={seed.healer_character!r} ally={seed.ally_character!r} "
        f"scene_healer={seed.scene_healer_character!r}"
    )
    return seed


@dataclass(frozen=True)
class ConsentBindsCharacter:
    """One character in the Lantern scene: who plays them and the ids a spec looks up."""

    name: str
    character_id: int
    persona_id: int
    username: str


@dataclass(frozen=True)
class ConsentBindsSeed:
    """What `frontend/e2e/evidence/consent-binds-5412.spec.ts` reads back (#5412)."""

    scene_id: int
    password: str
    hobb: ConsentBindsCharacter
    ysmay: ConsentBindsCharacter
    wat: ConsentBindsCharacter
    tam: ConsentBindsCharacter


#: The scene and the people in it, as the journey in
#: `test_consent_binds_social_actions_journeys.py` sets them.
CONSENT_BINDS_ROOM = "The Lantern"
CONSENT_BINDS_SCENE = "Evening at The Lantern"
CONSENT_BINDS_PASSWORD = "TestPass123!"  # noqa: S105 - a throwaway rt_ database only
CONSENT_BINDS_WAT_ACCOUNT = "consent5412_wat"
CONSENT_BINDS_TAM_ACCOUNT = "consent5412_tam"
#: The social check types the seeded social actions read; a template whose check is missing
#: is skipped, so each must exist before `ensure_social_action_templates` runs.
CONSENT_BINDS_CHECKS = (
    "Seduction",
    "Intimidation",
    "Persuasion",
    "Deceive",
    "Performance",
    "Presence",
    "Con",
)


def _consent_binds_account(username: str) -> AccountDB:
    """A verified account *username* with the spec's password, made once."""
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.seeds.test_account import seed_test_account  # noqa: PLC0415

    seed_test_account(
        username=username, email=f"{username}@example.com", password=CONSENT_BINDS_PASSWORD
    )
    account = AccountDB.objects.get(username=username)
    account.set_password(CONSENT_BINDS_PASSWORD)
    account.save()
    return account


def _consent_binds_game_rows() -> None:
    """The social actions, consent groups and kudos category the game seeds, on a fresh database.

    The same calls the journey's setUp makes: the check types first (a template whose check is
    missing is skipped), then the action templates, the consent groups, the kudos category an
    accepted action awards, and the Composure check a Story NPC's social action resists with.
    """
    from actions.models import ActionTemplate  # noqa: PLC0415
    from world.checks.factories import CheckTypeFactory  # noqa: PLC0415
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.progression.seeds import seed_social_engagement_kudos_category  # noqa: PLC0415
    from world.seeds.consent import seed_social_consent_categories  # noqa: PLC0415
    from world.seeds.social_actions import ensure_social_action_templates  # noqa: PLC0415

    for name in (*CONSENT_BINDS_CHECKS, "Composure"):
        if not CheckType.objects.filter(name=name).exists():
            CheckTypeFactory(name=name)
    ensure_social_action_templates()
    seed_social_consent_categories()
    seed_social_engagement_kudos_category()
    composure = CheckType.objects.get(name="Composure")
    for template in ActionTemplate.objects.filter(name__in=["Intimidate", "Flirt"]):
        template.resist_check_type = composure
        template.save(update_fields=["resist_check_type"])


def _consent_binds_closes_romantic(ysmay: RosterTenure, wat: RosterTenure) -> None:
    """Ysmay's Romantic group is her whitelist alone, and Wat is on it; Hobb is not.

    The service functions the Privacy page and the telnet `consent` command both reach, in the
    order `consent category romantic=whitelist` and `consent whitelist add Wat to romantic`
    run them. Nothing else of hers is set, so every other group reads as its own default.
    """
    from world.consent.constants import ConsentMode  # noqa: PLC0415
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415
    from world.consent.services import (  # noqa: PLC0415
        add_social_consent_whitelist,
        set_social_consent_category_rule,
        set_social_consent_preference,
    )

    romantic = SocialConsentCategory.objects.get(key="romantic")
    preference = set_social_consent_preference(ysmay, True)
    set_social_consent_category_rule(preference, romantic, ConsentMode.ALLOWLIST)
    add_social_consent_whitelist(ysmay, wat, romantic)


def _consent_binds_story_npc(tenure: RosterTenure) -> None:
    """Move *tenure*'s character to the NPC roster, as a Story NPC a GM plays."""
    from world.roster.factories import RosterFactory  # noqa: PLC0415
    from world.roster.models.choices import RosterType  # noqa: PLC0415

    entry = tenure.roster_entry
    if entry.roster.roster_type != RosterType.NPC:
        entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))


def _consent_binds_pose(sheet: CharacterSheet, scene: Scene, text: str) -> None:
    """One pose by *sheet*'s face in *scene*, made once, so the web scene page lists them."""
    from world.scenes.constants import InteractionMode  # noqa: PLC0415
    from world.scenes.interaction_services import create_interaction  # noqa: PLC0415
    from world.scenes.models import Interaction  # noqa: PLC0415

    persona = sheet.primary_persona
    if Interaction.objects.filter(persona=persona, scene=scene).exists():
        return
    create_interaction(  # noqa: UNDELIVERED - a seed row, read from the scene's feed
        persona=persona, content=text, mode=InteractionMode.POSE, scene=scene
    )


def seed_consent_binds_spec(*, username: str, target_username: str) -> ConsentBindsSeed:
    """The Lantern, as the #5412 journey sets it, for `consent-binds-5412.spec.ts`.

    Run once on a fresh `rt_5412` database (schema and *username*'s account already there); it
    refuses any database whose name does not start with `rt_`.

    *username*'s account plays Hobb and *target_username*'s account (made here, password
    "TestPass123!") plays Ysmay. Wat is a player character on a third account and Tam is a
    Story NPC on a fourth. All four stand in The Lantern, in one running scene with a
    participation row each and one pose each, so the web scene page lists them and the
    persona menu's scene actions fill. The game's own social action templates, consent groups
    and kudos category are seeded. Ysmay's Romantic group is her whitelist alone with Wat on
    it and Hobb not; every other setting of hers is a default, so Hostile reads "Everyone
    except blacklist" and Theft & Antagonism reads "Friends + whitelist". Hobb sees no Flirt
    or Seduce on Ysmay, and both on Wat and on Tam.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415

    _require_throwaway_database()
    with transaction.atomic():
        hobb_account = AccountDB.objects.get(username=username)
        ysmay_account = _consent_binds_account(target_username)
        wat_account = _consent_binds_account(CONSENT_BINDS_WAT_ACCOUNT)
        tam_account = _consent_binds_account(CONSENT_BINDS_TAM_ACCOUNT)
        _consent_binds_game_rows()

        room = _attested_room(CONSENT_BINDS_ROOM)
        tenures = {
            name: _played_character(account, name, room)
            for name, account in (
                ("Hobb", hobb_account),
                ("Ysmay", ysmay_account),
                ("Wat", wat_account),
                ("Tam", tam_account),
            )
        }
        # The web client acts as the account's selected character.
        for account, name in ((hobb_account, "Hobb"), (ysmay_account, "Ysmay")):
            set_selected_entry(PlayerData.objects.get(account=account), tenures[name].roster_entry)
        _consent_binds_story_npc(tenures["Tam"])
        scene = _attested_scene(
            room,
            tuple(
                (account, False, False)
                for account in (hobb_account, ysmay_account, wat_account, tam_account)
            ),
            name=CONSENT_BINDS_SCENE,
        )
        for name, text in (
            ("Ysmay", "Ysmay turns the lantern wick down and waits."),
            ("Wat", "Wat sets a cup on the bar and watches the door."),
            ("Tam", "Tam leans against the post by the stairs."),
            ("Hobb", "Hobb takes the stool nearest the fire."),
        ):
            _consent_binds_pose(tenures[name].roster_entry.character_sheet, scene, text)
        _consent_binds_closes_romantic(tenures["Ysmay"], tenures["Wat"])

    def character(name: str, account: AccountDB) -> ConsentBindsCharacter:
        sheet = tenures[name].roster_entry.character_sheet
        return ConsentBindsCharacter(
            name=sheet.primary_persona.name,
            character_id=sheet.character_id,
            persona_id=sheet.primary_persona.pk,
            username=account.username,
        )

    return ConsentBindsSeed(
        scene_id=scene.pk,
        password=CONSENT_BINDS_PASSWORD,
        hobb=character("Hobb", hobb_account),
        ysmay=character("Ysmay", ysmay_account),
        wat=character("Wat", wat_account),
        tam=character("Tam", tam_account),
    )


STAFF_HELD_NPC_SCENE = "A Quiet Hour at The Lantern"
STAFF_HELD_NPC_GM_ACCOUNT = "staffnpc5439_gm"


@dataclass(frozen=True)
class StaffHeldNpcSeed:
    """What `frontend/e2e/evidence/staff-held-npc-5439.spec.ts` reads back (#5439)."""

    scene_id: int
    password: str
    hobb: ConsentBindsCharacter
    galleron: ConsentBindsCharacter
    tam: ConsentBindsCharacter


def seed_staff_held_npc_spec(*, username: str, staff_username: str) -> StaffHeldNpcSeed:
    """The Lantern with a staff-held Story NPC, for `staff-held-npc-5439.spec.ts` (#5439).

    Run once on a fresh `rt_` database (schema and *username*'s account already there); it
    refuses any database whose name does not start with `rt_`.

    *username*'s account plays Hobb, a player character. *staff_username*'s account (made
    here with `is_staff` set, password "TestPass123!") holds Galleron, a Story NPC. Tam is a
    Story NPC that a third account holds, which is not staff. All three stand in The Lantern,
    in one running scene with a participation row and one pose each. The game's own social
    action templates, consent groups and kudos category are seeded, and nobody has changed a
    consent setting, so Hobb's menu lists Flirt on both NPCs.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415

    _require_throwaway_database()
    with transaction.atomic():
        hobb_account = AccountDB.objects.get(username=username)
        staff_account = _consent_binds_account(staff_username)
        staff_account.is_staff = True
        staff_account.save()
        gm_account = _consent_binds_account(STAFF_HELD_NPC_GM_ACCOUNT)
        _consent_binds_game_rows()

        room = _attested_room(CONSENT_BINDS_ROOM)
        accounts = {"Hobb": hobb_account, "Galleron": staff_account, "Tam": gm_account}
        tenures = {
            name: _played_character(account, name, room) for name, account in accounts.items()
        }
        # The web client acts as the account's selected character.
        for name in ("Hobb", "Galleron"):
            set_selected_entry(
                PlayerData.objects.get(account=accounts[name]), tenures[name].roster_entry
            )
        for name in ("Galleron", "Tam"):
            _consent_binds_story_npc(tenures[name])
        scene = _attested_scene(
            room,
            tuple((account, False, False) for account in accounts.values()),
            name=STAFF_HELD_NPC_SCENE,
        )
        for name, text in (
            ("Galleron", "Galleron sets his ledger on the table and looks up."),
            ("Tam", "Tam leans against the post by the stairs."),
            ("Hobb", "Hobb takes the stool nearest the fire."),
        ):
            _consent_binds_pose(tenures[name].roster_entry.character_sheet, scene, text)

    def character(name: str) -> ConsentBindsCharacter:
        sheet = tenures[name].roster_entry.character_sheet
        return ConsentBindsCharacter(
            name=sheet.primary_persona.name,
            character_id=sheet.character_id,
            persona_id=sheet.primary_persona.pk,
            username=accounts[name].username,
        )

    return StaffHeldNpcSeed(
        scene_id=scene.pk,
        password=CONSENT_BINDS_PASSWORD,
        hobb=character("Hobb"),
        galleron=character("Galleron"),
        tam=character("Tam"),
    )


CHECK_LEVELS_GM = "check-levels-gm"
CHECK_LEVELS_STAFF = "check-levels-staff"
CHECK_LEVELS_PARTICIPANT = "check-levels-participant"
CHECK_LEVELS_PLAYER_ONE = "check-levels-player-one"
CHECK_LEVELS_PLAYER_SIX = "check-levels-player-six"
CHECK_LEVELS_SCENE = "‹scene name›"
CHECK_LEVELS_BEAT_SCENE = "‹scene running a story beat›"
CHECK_LEVELS_GM_CHARACTER = "‹GM character›"
CHECK_LEVELS_BEAT_GM_ROOM = "‹second room›"
CHECK_LEVELS_NAMED_NPC = "‹named NPC›"
CHECK_LEVELS_NAMED_NPC_LEVEL = 7
CHECK_LEVELS_CREATURE = "‹creature with a level›"
CHECK_LEVELS_BLANK_CREATURE = "‹creature›"
CHECK_LEVELS_CREATURE_LEVEL = 2
CHECK_LEVELS_CHECK = "‹check name›"
CHECK_LEVELS_OPTION = "‹option label›"
CHECK_LEVELS_MISSION = "‹mission name›"
# With a level's own share, a stat of 9 gives a level 1 character level 1's strength, as the
# level journeys (test_check_levels_journeys) set it up.
CHECK_LEVELS_STAT_VALUE = 9
CHECK_LEVELS_STRONG = 6


@dataclass(frozen=True)
class CheckLevelsSeed:
    """What `frontend/e2e/evidence/check-levels-5405.spec.ts` reads back."""

    gm_username: str
    gm_password: str
    staff_username: str
    staff_password: str
    participant_username: str
    participant_password: str
    participant_name: str
    player_one_username: str
    player_one_password: str
    player_one_name: str
    player_six_username: str
    player_six_password: str
    player_six_name: str
    scene_id: int
    beat_scene_id: int
    encounter_id: int
    check_type_id: int
    threat_pool_name: str
    named_npc_persona_id: int
    named_npc_level: int
    creature_name: str
    creature_level: int
    blank_creature_name: str
    option_label: str
    mission_name: str
    mission_template_id: int
    mission_node_id: int
    mission_option_id: int
    player_one_instance_id: int
    player_six_instance_id: int
    junior_cap_id: int
    admin_creature_id: int
    companion_archetype_id: int
    vitals_config_id: int


def _check_levels_player(  # noqa: PLR0913 - one character: who plays her, where and how strong
    username: str,
    name: str,
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - a factory character's room; no narrower model
    *,
    password: str,
    level: int,
    stat: object,
) -> CharacterSheet:
    """The character *name* of a player account, at class level *level* with the check's stat."""
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.classes.factories import CharacterClassLevelFactory  # noqa: PLC0415
    from world.classes.models import CharacterClassLevel  # noqa: PLC0415
    from world.seeds.test_account import seed_test_account  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415

    seed_test_account(username=username, email=f"{username}@example.com", password=password)
    account = AccountDB.objects.get(username=username)
    account.set_password(password)
    account.save()
    sheet = _attested_player(name, account, room)
    if not CharacterClassLevel.objects.filter(character=sheet).exists():
        CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
    CharacterTraitValue.objects.update_or_create(
        character=sheet, trait=stat, defaults={"value": CHECK_LEVELS_STAT_VALUE}
    )
    return sheet


def _check_levels_beat(gm: AccountDB, label: str, **fields: object) -> object:
    """The one beat of the story *label*, with *fields* written onto it."""
    from world.stories.factories import (  # noqa: PLC0415
        BeatFactory,
        ChapterFactory,
        EpisodeFactory,
        StoryFactory,
    )
    from world.stories.models import Beat, Story  # noqa: PLC0415

    story = Story.objects.filter(title=label).first() or StoryFactory(
        title=label, description="‹story description›", owners=[gm]
    )
    story.owners.add(gm)
    beat = Beat.objects.filter(episode__chapter__story=story).first()
    if beat is None:
        chapter = ChapterFactory(story=story, title="‹chapter›")
        beat = BeatFactory(
            episode=EpisodeFactory(chapter=chapter, title="‹episode›"),
            internal_description="‹beat›",
            player_hint="‹beat hint›",
            player_resolution_text="‹beat resolution›",
        )
    for name, value in fields.items():
        setattr(beat, name, value)
    beat.save()
    return beat


def _check_levels_fresh_scene(
    room: ObjectDB,  # noqa: OBJECTDB_PARAM - the room a factory scene is attached to
    name: str,
    seats: tuple[tuple[AccountDB, bool, bool], ...],
) -> Scene:
    """A new active scene *name* in *room* with no level; earlier runs' scenes are closed."""
    from django.utils import timezone  # noqa: PLC0415

    from world.checks.models import CheckCall  # noqa: PLC0415
    from world.combat.models import CombatEncounter  # noqa: PLC0415
    from world.scenes.models import Scene  # noqa: PLC0415

    for earlier in Scene.objects.filter(name=name):
        CheckCall.objects.filter(scene=earlier).delete()
        for encounter in CombatEncounter.objects.filter(scene=earlier, completed_at__isnull=True):
            encounter.completed_at = timezone.now()
            encounter.save(update_fields=["completed_at"])
        earlier.is_active = False
        earlier.name = f"{name} (earlier run {earlier.pk})"
        earlier.save(update_fields=["is_active", "name"])
    scene = _attested_scene(room, seats, name=name)
    scene.description = "‹scene description›"
    scene.level = None
    scene.save(update_fields=["description", "level"])
    return scene


def _check_levels_gm(username: str, approver: AccountDB) -> tuple[AccountDB, str]:
    """The Junior GM account *username*, with a fresh password, and the five seeded rank limits."""
    from world.gm.constants import GMLevel  # noqa: PLC0415
    from world.gm.factories import (  # noqa: PLC0415
        GMProfileFactory,
        seed_default_gm_level_caps,
    )
    from world.gm.models import GMProfile  # noqa: PLC0415

    caps = seed_default_gm_level_caps()
    for level, limit in (
        (GMLevel.STARTING, 3),
        (GMLevel.JUNIOR, 5),
        (GMLevel.GM, 10),
        (GMLevel.EXPERIENCED, 15),
        (GMLevel.SENIOR, 20),
    ):
        cap = caps[level]
        cap.max_check_level = limit
        cap.save(update_fields=["max_check_level"])
    account, password = _attested_privileged_account(username, staff=False)
    profile = GMProfile.objects.filter(account=account).first() or GMProfileFactory(
        account=account, approved_by=approver
    )
    profile.level = GMLevel.JUNIOR
    profile.save(update_fields=["level"])
    return account, password


def _check_levels_world() -> dict[str, object]:
    """The check, creatures, threat pool, tier rows and admin rows the screens read."""
    from world.checks.models import CheckCategory, CheckType, CheckTypeTrait  # noqa: PLC0415
    from world.combat.constants import OpponentTier  # noqa: PLC0415
    from world.combat.factories import OpponentTierTemplateFactory  # noqa: PLC0415
    from world.combat.models import CreatureTemplate, ThreatPool  # noqa: PLC0415
    from world.companions.constants import CompanionDomain  # noqa: PLC0415
    from world.companions.models import CompanionArchetype  # noqa: PLC0415
    from world.seeds.checks import seed_check_resolution_tables  # noqa: PLC0415
    from world.seeds.modifier_values import seed_modifier_value_tables  # noqa: PLC0415
    from world.traits.models import ResultChart, Trait, TraitType  # noqa: PLC0415
    from world.vitals.models import VitalsConsequenceConfig  # noqa: PLC0415

    seed_check_resolution_tables()
    seed_modifier_value_tables()
    ResultChart.clear_cache()
    category, _ = CheckCategory.objects.get_or_create(name="‹check category›")
    check, _ = CheckType.objects.get_or_create(
        name=CHECK_LEVELS_CHECK, category=category, defaults={"description": "‹check text›"}
    )
    stat, _ = Trait.objects.get_or_create(
        name="‹check stat›",
        defaults={"trait_type": TraitType.STAT, "description": "‹stat text›"},
    )
    CheckTypeTrait.objects.get_or_create(check_type=check, trait=stat)

    for tier in (OpponentTier.MOOK, OpponentTier.ELITE):
        OpponentTierTemplateFactory(tier=tier)
    pool, _ = ThreatPool.objects.get_or_create(name="‹threat pool›")
    creatures = {}
    for name, level in (
        (CHECK_LEVELS_CREATURE, CHECK_LEVELS_CREATURE_LEVEL),
        (CHECK_LEVELS_BLANK_CREATURE, None),
    ):
        creatures[name], _ = CreatureTemplate.objects.update_or_create(
            name=name, defaults={"tier": OpponentTier.MOOK, "level": level, "threat_pool": pool}
        )
    companion, _ = CompanionArchetype.objects.update_or_create(
        name="‹companion›",
        defaults={
            "domain": CompanionDomain.BEAST,
            "description": "‹companion text›",
            "bind_difficulty_level": 1,
            "capacity_cost": 10,
            "level": None,
        },
    )
    vitals, _ = VitalsConsequenceConfig.objects.update_or_create(
        pk=1,
        defaults={
            "death_base_difficulty_level": 1,
            "knockout_base_difficulty_level": 0,
            "wound_base_difficulty_level": 0,
            "wake_base_difficulty_level": 0,
        },
    )
    return {
        "check": check,
        "stat": stat,
        "pool": pool,
        "blank_creature": creatures[CHECK_LEVELS_BLANK_CREATURE],
        "companion": companion,
        "vitals": vitals,
    }


def _check_levels_mission(check: CheckType) -> tuple[object, object, object]:
    """The mission open to levels 1 to 3 and its one check option, back at Normal."""
    from world.missions.constants import (  # noqa: PLC0415
        MissionVisibility,
        OptionKind,
        OptionSource,
    )
    from world.missions.factories import (  # noqa: PLC0415
        MissionNodeFactory,
        MissionOptionFactory,
        MissionOptionRouteFactory,
        MissionTemplateFactory,
    )
    from world.missions.models import (  # noqa: PLC0415
        MissionNode,
        MissionOption,
        MissionOptionRoute,
        MissionTemplate,
    )
    from world.scenes.action_constants import DifficultyChoice  # noqa: PLC0415
    from world.traits.models import CheckOutcome  # noqa: PLC0415

    template = MissionTemplate.objects.filter(
        name=CHECK_LEVELS_MISSION
    ).first() or MissionTemplateFactory(
        name=CHECK_LEVELS_MISSION,
        summary="‹mission summary›",
        level_band_min=1,
        level_band_max=3,
        risk_tier=1,
        visibility=MissionVisibility.OPEN,
    )
    node = MissionNode.objects.filter(template=template, key="entry").first() or MissionNodeFactory(
        template=template, key="entry", is_entry=True, flavor_text="‹mission beat›"
    )
    option = MissionOption.objects.filter(node=node, key="option").first() or MissionOptionFactory(
        node=node,
        key="option",
        order=0,
        option_kind=OptionKind.CHECK,
        source_kind=OptionSource.AUTHORED,
        authored_check_type=check,
        authored_ic_framing=CHECK_LEVELS_OPTION,
    )
    option.difficulty_word = DifficultyChoice.NORMAL
    option.save(update_fields=["difficulty_word"])
    for outcome in CheckOutcome.objects.all():
        if not MissionOptionRoute.objects.filter(option=option, outcome_tier=outcome).exists():
            MissionOptionRouteFactory(option=option, outcome_tier=outcome, target_node=None)
    return template, node, option


def seed_check_levels_spec() -> CheckLevelsSeed:
    """The check level screens' state (#5405), with its own Junior GM account.

    Run it before every run of the evidence spec: it closes the earlier run's scenes and
    fights, opens new ones with no level, and puts the mission option back to Normal.

    The GM owns and runs "‹scene name›" (no level yet), which holds a fight with no
    opponents: a named NPC of level 7 its story uses, a creature of level 2 and one with no
    level stand ready, and the participant plays in it. The GM also runs a second scene
    whose story beat has level 6. A mission open to levels 1 to 3 is offered to one
    character of level 1 and one of level 6. A staff superuser reads the admin pages and
    edits the mission option. Passwords are written fresh on each run.
    """
    from django.db import transaction  # noqa: PLC0415

    from evennia_extensions.factories import CharacterFactory  # noqa: PLC0415
    from world.character_sheets.factories import CharacterSheetFactory  # noqa: PLC0415
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.classes.factories import CharacterClassLevelFactory  # noqa: PLC0415
    from world.combat.constants import PaceMode, ParticipantStatus  # noqa: PLC0415
    from world.combat.factories import (  # noqa: PLC0415
        CombatEncounterFactory,
        CombatParticipantFactory,
    )
    from world.gm.constants import GMLevel  # noqa: PLC0415
    from world.gm.models import GMLevelCap  # noqa: PLC0415
    from world.missions.models import MissionInstance  # noqa: PLC0415
    from world.missions.services.run import staff_assign_mission  # noqa: PLC0415
    from world.vitals.constants import CharacterLifeState  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    with transaction.atomic():
        staff, staff_password = _attested_privileged_account(CHECK_LEVELS_STAFF, staff=True)
        gm, gm_password = _check_levels_gm(CHECK_LEVELS_GM, staff)
        world = _check_levels_world()
        room = _attested_room("‹room›")
        beat_room = _attested_room(CHECK_LEVELS_BEAT_GM_ROOM)
        mission_room = _attested_room("‹mission room›")
        _attested_player(CHECK_LEVELS_GM_CHARACTER, gm, room)

        participant_password = secrets.token_urlsafe(18)
        participant_name = "‹participant›"
        participant = _check_levels_player(
            CHECK_LEVELS_PARTICIPANT,
            participant_name,
            room,
            password=participant_password,
            level=1,
            stat=world["stat"],
        )
        participant_account = participant.character.db_account

        npc = CharacterSheet.objects.filter(character__db_key=CHECK_LEVELS_NAMED_NPC).first()
        if npc is None:
            npc = CharacterSheetFactory(
                character=CharacterFactory(db_key=CHECK_LEVELS_NAMED_NPC, location=room)
            )
            CharacterClassLevelFactory(
                character=npc, level=CHECK_LEVELS_NAMED_NPC_LEVEL, is_primary=True
            )

        scene = _check_levels_fresh_scene(
            room,
            CHECK_LEVELS_SCENE,
            ((gm, True, True), (participant_account, False, False)),
        )
        # The GM check picker lists who has written in the scene.
        _attested_earlier_pose(participant, scene, "‹pose›")

        beat = _check_levels_beat(gm, "‹story name›", target_level=6)
        beat_scene = _check_levels_fresh_scene(
            beat_room, CHECK_LEVELS_BEAT_SCENE, ((gm, True, True),)
        )
        beat_scene.running_beat = beat
        beat_scene.save(update_fields=["running_beat"])

        # The fight's beat has no level of its own; it is what lets this GM stand the NPC.
        fight_beat = _check_levels_beat(
            gm, "‹story of the fight›", target_level=None, required_npc_sheet=npc
        )
        encounter = CombatEncounterFactory(
            room=room, scene=scene, story_beat=fight_beat, pace_mode=PaceMode.MANUAL
        )
        CombatParticipantFactory(
            encounter=encounter, character_sheet=participant, status=ParticipantStatus.ACTIVE
        )
        CharacterVitals.objects.update_or_create(
            character_sheet=participant,
            defaults={"health": 100, "max_health": 100, "life_state": CharacterLifeState.ALIVE},
        )

        template, node, option = _check_levels_mission(world["check"])
        players = []
        for account_name, name, level in (
            (CHECK_LEVELS_PLAYER_ONE, "‹level 1 character›", 1),
            (CHECK_LEVELS_PLAYER_SIX, "‹level 6 character›", CHECK_LEVELS_STRONG),
        ):
            password = secrets.token_urlsafe(18)
            sheet = _check_levels_player(
                account_name,
                name,
                mission_room,
                password=password,
                level=level,
                stat=world["stat"],
            )
            instance = MissionInstance.objects.filter(
                template=template, participants__character=sheet
            ).first() or staff_assign_mission(template, sheet.character)
            players.append((account_name, password, name, instance))

    one, six = players
    return CheckLevelsSeed(
        gm_username=CHECK_LEVELS_GM,
        gm_password=gm_password,
        staff_username=CHECK_LEVELS_STAFF,
        staff_password=staff_password,
        participant_username=CHECK_LEVELS_PARTICIPANT,
        participant_password=participant_password,
        participant_name=participant_name,
        player_one_username=one[0],
        player_one_password=one[1],
        player_one_name=one[2],
        player_six_username=six[0],
        player_six_password=six[1],
        player_six_name=six[2],
        scene_id=scene.pk,
        beat_scene_id=beat_scene.pk,
        encounter_id=encounter.pk,
        check_type_id=world["check"].pk,
        threat_pool_name=world["pool"].name,
        named_npc_persona_id=npc.primary_persona.pk,
        named_npc_level=CHECK_LEVELS_NAMED_NPC_LEVEL,
        creature_name=CHECK_LEVELS_CREATURE,
        creature_level=CHECK_LEVELS_CREATURE_LEVEL,
        blank_creature_name=CHECK_LEVELS_BLANK_CREATURE,
        option_label=CHECK_LEVELS_OPTION,
        mission_name=CHECK_LEVELS_MISSION,
        mission_template_id=template.pk,
        mission_node_id=node.pk,
        mission_option_id=option.pk,
        player_one_instance_id=one[3].pk,
        player_six_instance_id=six[3].pk,
        junior_cap_id=GMLevelCap.objects.get(level=GMLevel.JUNIOR).pk,
        admin_creature_id=world["blank_creature"].pk,
        companion_archetype_id=world["companion"].pk,
        vitals_config_id=world["vitals"].pk,
    )


@dataclass(frozen=True)
class ReviewWholeCharacterSeed:
    """What `frontend/e2e/evidence/review-whole-character-5203.spec.ts` reads back."""

    draft_id: int
    first_name: str
    one_rank_card: str
    ranked_card: str
    carried_card: str


def seed_review_whole_character_spec(
    *, username: str, prefix: str = "Review"
) -> ReviewWholeCharacterSeed:
    """A complete draft standing on Review, for `review-whole-character-5203.spec.ts`.

    Run once on a fresh `rt_` database (schema and *username*'s account already there); it
    refuses any database whose name does not start with `rt_`. The draft is the one the
    finalization journeys submit (a route with no family, so the surname is the tarot
    card's), plus a Concept, a Quote, a Background, a like, a struggle, a goal of 10 of the
    30 goal points, 20 points in one skill, and three held cards: a one-rank card picked by
    choice, a card at rank 2 of 3, and a carried one. The goal points and most skill points
    are left unspent, so Review lists them. The rows it builds are named from *prefix*, so a
    second run on the same database passes a new one.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.character_creation.models import CharacterDraft  # noqa: PLC0415
    from world.distinctions.factories import DistinctionFactory  # noqa: PLC0415
    from world.distinctions.types import build_distinction_entry  # noqa: PLC0415

    _require_throwaway_database()
    with transaction.atomic():
        account = AccountDB.objects.get(username=username)
        CharacterDraft.objects.filter(account=account).delete()
        draft = _review_seed_base_class()(account=account).build_draft(prefix)
        one_rank = DistinctionFactory(
            name="Steady Hands", slug="steady-hands", cost_per_rank=0, max_rank=1
        )
        ranked = DistinctionFactory(
            name="Kitchen Friends", slug="kitchen-friends", cost_per_rank=0, max_rank=3
        )
        carried = DistinctionFactory(
            name="Unschooled", slug="unschooled", cost_per_rank=0, max_rank=1
        )
        carried_entry = build_distinction_entry(carried)
        carried_entry.update(offer_ids=["state:self_taught"], sources=["Self-taught"])
        carried_entry["arrivals"] = ["carried"]
        draft.draft_data["distinctions"] = [
            build_distinction_entry(one_rank),
            build_distinction_entry(ranked, rank=2),
            carried_entry,
        ]
        draft.current_stage = CharacterDraft.Stage.REVIEW
        draft.save()
    return ReviewWholeCharacterSeed(
        draft_id=draft.pk,
        first_name="Mirelle",
        one_rank_card=one_rank.name,
        ranked_card=ranked.name,
        carried_card=carried.name,
    )


def _review_seed_base_class() -> type:
    """The finalization journeys' builder, bound to a plain object in place of a test case."""
    from world.character_creation.tests.finalization_fixtures import (  # noqa: PLC0415
        FinalizationTestMixin,
    )

    class ReviewSeedBase(FinalizationTestMixin):
        def __init__(self, *, account: AccountDB) -> None:
            self.account = account

        def build_draft(self, prefix: str) -> CharacterDraft:
            self._setup_finalization_base(self, prefix=prefix, height_min=60, height_max=72)
            return self._create_base_draft(
                first_name="Mirelle",
                concept="A cup-bearer who listens at doors.",
                quote="Pour, and they will talk.",
                background="Raised in the kitchens under the Hall of Cups.",
                skills={str(self.skill.pk): 20},
                quirks=[
                    _review_entry("like", "Overheard secrets"),
                    _review_entry("struggle", "Spilling wine"),
                ],
                goals=[
                    {
                        **_review_visibility(),
                        "title": "Serve at the high table",
                        "description": "",
                        "points": 10,
                    }
                ],
            )

    return ReviewSeedBase


def _review_visibility() -> dict[str, object]:
    """A private entry, in the four keys the draft stores."""
    return {
        "visibility": "private",
        "is_shareable": False,
        "public_reach": "",
        "secret_level": None,
    }


def _review_entry(kind: str, name: str) -> dict[str, object]:
    return {**_review_visibility(), "kind": kind, "name": name, "description": ""}


@dataclass(frozen=True)
class StudySpecSeed:
    """What `frontend/e2e/evidence/study-5423.live.spec.ts` reads back (#5423)."""

    scene_id: int
    mira_character_id: int
    sable_character_id: int


#: Two players at the Lantern: Mira knows a sight, Sable wears a warded charm.
STUDY_SPEC_MIRA = ("e2e_study_mira", "Mira Studyspec")
STUDY_SPEC_SABLE = ("e2e_study_sable", "Sable Studyspec")
STUDY_SPEC_ROOM = "The Study Lantern"
STUDY_SPEC_SCENE = "An Evening at the Lantern"
STUDY_SPEC_TECHNIQUE = "Witchsight"
STUDY_SPEC_CHARM = "Ward Charm"
STUDY_SPEC_WARD_TEXT = "{name} is warded against harm."


def seed_study_spec() -> StudySpecSeed:
    """Mira and Sable in a scene at the Lantern, in an ``rt_`` database only (#5423).

    Mira knows Witchsight, a placeholder technique whose condition gives her aura sight 5
    and true sight 5 for the scene. Sable wears a Ward Charm, a hidden ward that aura sight
    reveals. Results are forced through the result charts, which are replaced with ones that
    hold only a Success, so the cast lands and every roll reads.

    The server must have been started once on the database. A second run takes Mira's
    sight down and forgets her look rolls; restart the server too, which forgets
    what she studied, so the spec starts from no sight each time.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.conditions.services import remove_condition  # noqa: PLC0415
    from world.forms.models import LookResult  # noqa: PLC0415
    from world.magic.models import Technique  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.seeds.test_account import seed_test_account  # noqa: PLC0415

    _require_throwaway_database()
    accounts = {}
    for username, _name in (STUDY_SPEC_MIRA, STUDY_SPEC_SABLE):
        seed_test_account(username=username, email=f"{username}@example.com")
        accounts[username] = AccountDB.objects.get(username=username)
    with transaction.atomic():
        room = _attested_room(STUDY_SPEC_ROOM)
        # The room empties when the players log out, so the technique marks a seeded world.
        first_run = not Technique.objects.filter(name=STUDY_SPEC_TECHNIQUE).exists()
        tenures = {
            username: _played_character(accounts[username], name, room)
            for username, name in (STUDY_SPEC_MIRA, STUDY_SPEC_SABLE)
        }
        for username, tenure in tenures.items():
            set_selected_entry(
                PlayerData.objects.get(account=accounts[username]), tenure.roster_entry
            )
        mira = tenures[STUDY_SPEC_MIRA[0]].roster_entry.character_sheet
        sable = tenures[STUDY_SPEC_SABLE[0]].roster_entry.character_sheet
        if first_run:
            _study_spec_world(mira, sable)
        for sheet in (mira, sable):
            sheet.character.move_to(room, quiet=True)
        scene = _attested_scene(
            room,
            tuple((account, False, False) for account in accounts.values()),
            name=STUDY_SPEC_SCENE,
        )
        scene.date_finished = None
        scene.save(update_fields=["date_finished"])
        for instance in mira.character.conditions.active():
            remove_condition(mira.character, instance.condition)
        LookResult.objects.filter(viewer=mira).delete()
    return StudySpecSeed(
        scene_id=scene.pk,
        mira_character_id=mira.character.pk,
        sable_character_id=sable.character.pk,
    )


def _study_spec_world(mira: CharacterSheet, sable: CharacterSheet) -> None:
    """The sight, the ward, the charm and the certain result charts."""
    from actions.factories import ActionTemplateFactory  # noqa: PLC0415
    from evennia_extensions.factories import ObjectDBFactory  # noqa: PLC0415
    from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory  # noqa: PLC0415
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.perception_constants import PERCEPTION_CHECK_TYPE_NAME  # noqa: PLC0415
    from world.conditions.constants import (  # noqa: PLC0415
        SIGHT_CAPABILITY_NAMES,
        DurationType,
        SightCapability,
    )
    from world.conditions.factories import (  # noqa: PLC0415
        ConditionCategoryFactory,
        ConditionTemplateFactory,
    )
    from world.conditions.models import CapabilityType  # noqa: PLC0415
    from world.items.constants import BodyRegion, EquipmentLayer  # noqa: PLC0415
    from world.items.factories import (  # noqa: PLC0415
        ItemInstanceFactory,
        ItemTemplateFactory,
        ItemWornConditionFactory,
        TemplateSlotFactory,
    )
    from world.items.services.equip import equip_item  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        BinaryEffectTypeFactory,
        CharacterAnimaFactory,
        GiftFactory,
        TechniqueAppliedConditionFactory,
        TechniqueFactory,
    )
    from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415
    from world.scenes.tests.cast_test_helpers import grant_technique  # noqa: PLC0415
    from world.traits.factories import (  # noqa: PLC0415
        ResultChartFactory,
        ResultChartOutcomeFactory,
        StatTraitFactory,
        ensure_level_ladder,
    )
    from world.traits.models import ResultChart, ResultChartOutcome  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    ensure_level_ladder()
    ResultChartOutcome.objects.all().delete()
    ResultChart.objects.all().delete()
    success = ensure_canonical_check_outcome("Success")
    for difference in (-1, 0, 1):
        chart = ResultChartFactory(rank_difference=difference, name=f"Certain Success {difference}")
        ResultChartOutcomeFactory(chart=chart, outcome=success, min_roll=1, max_roll=100)
    ResultChart.clear_cache()

    for name in SIGHT_CAPABILITY_NAMES:
        CapabilityType.objects.get_or_create(name=name, defaults={"innate_level_tenths": 0})
    if not CheckType.objects.filter(name=PERCEPTION_CHECK_TYPE_NAME).exists():
        CheckTypeFactory(name=PERCEPTION_CHECK_TYPE_NAME)

    sable.pronoun_subject = "she"
    sable.pronoun_object = "her"
    sable.pronoun_possessive = "her"
    sable.save(update_fields=["pronoun_subject", "pronoun_object", "pronoun_possessive"])

    sight = ConditionTemplateFactory(
        name="Witchsight's eye",
        default_duration_type=DurationType.SCENE,
        default_duration_value=0,
        sight_reads_aura=True,
        sight_reads_true_nature=True,
    )
    check_type = CheckTypeFactory(name="Witchsight casting")
    CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
    technique = TechniqueFactory(
        name=STUDY_SPEC_TECHNIQUE,
        gift=GiftFactory(),
        anima_cost=1,
        effect_type=BinaryEffectTypeFactory(),
        damage_profile=False,
        action_template=ActionTemplateFactory(check_type=check_type),
    )
    TechniqueAppliedConditionFactory(
        technique=technique, condition=sight, target_kind=ConditionTargetKind.SELF
    )
    grant_technique(mira.primary_persona, technique)
    CharacterAnimaFactory(character=mira, current=20, maximum=30)
    CharacterVitals.objects.create(
        character_sheet=mira, health=50, max_health=50, base_max_health=50
    )

    ward = ConditionTemplateFactory(
        name=STUDY_SPEC_CHARM,
        category=ConditionCategoryFactory(
            name="Wards",
            revealed_by=CapabilityType.objects.get(name=SightCapability.AURA_SIGHT),
        ),
        is_visible_to_others=False,
        default_duration_type=DurationType.PERMANENT,
        default_duration_value=0,
        sight_text=STUDY_SPEC_WARD_TEXT,
    )
    template = ItemTemplateFactory(name=STUDY_SPEC_CHARM)
    TemplateSlotFactory(
        template=template, body_region=BodyRegion.NECK, equipment_layer=EquipmentLayer.ACCESSORY
    )
    charm = ItemInstanceFactory(
        template=template,
        game_object=ObjectDBFactory(db_key=STUDY_SPEC_CHARM, location=sable.character),
        holder_character_sheet=sable,
    )
    ItemWornConditionFactory(item_instance=charm, condition=ward)
    equip_item(
        character_sheet=sable,
        item_instance=charm,
        body_region=BodyRegion.NECK,
        equipment_layer=EquipmentLayer.ACCESSORY,
    )


@dataclass(frozen=True)
class LegendScopeSeed:
    """What `frontend/e2e/evidence/legend-scope-4599.spec.ts` reads back (#4599)."""

    story_id: int
    story_title: str
    gm_account: str
    gm_password: str
    stake_beat_id: int
    open_beat_id: int
    logged_beat_id: int


LEGEND_SCOPE_STORY = "The Siege of Holloway Ford"
LEGEND_SCOPE_GM = "rt_4599_gm"
LEGEND_SCOPE_STAFF = "rt_4599_staff"


def _gm_table(account: AccountDB, name: str, *, approver: AccountDB) -> GMTable:
    """The one table of the GM *account*, whose rank is GM; *name* is given when it is made."""
    from world.gm.constants import GMLevel  # noqa: PLC0415
    from world.gm.factories import GMProfileFactory, GMTableFactory  # noqa: PLC0415
    from world.gm.models import GMProfile, GMTable  # noqa: PLC0415

    profile = GMProfile.objects.filter(account=account).first() or GMProfileFactory(
        account=account, approved_by=approver
    )
    profile.level = GMLevel.GM
    profile.save(update_fields=["level"])
    return GMTable.objects.filter(gm=profile).first() or GMTableFactory(gm=profile, name=name)


def seed_legend_scope_spec() -> LegendScopeSeed:
    """Everything the #4599 evidence spec reads, in an ``rt_`` database only.

    ``rt_4599_gm`` is a GM of level GM (her rank may write danger up to High and stories up
    to Regional) and the Lead GM of "The Siege of Holloway Ford", a group story with one
    episode and three GM-marked beats: one holds a Dire stake at Local scope (the stake form),
    one is still open (the Mark beat dialog), and one was marked a Success with High danger
    declared afterwards (the story log). Idempotent: a second run changes nothing.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.gm.factories import seed_default_gm_level_caps  # noqa: PLC0415
    from world.societies.constants import ImpactTier, RenownRisk, StakeSeverity  # noqa: PLC0415
    from world.stories.constants import BeatOutcome, BeatPredicateType, StoryOwner  # noqa: PLC0415
    from world.stories.factories import (  # noqa: PLC0415
        BeatFactory,
        ChapterFactory,
        EpisodeFactory,
        GroupStoryProgressFactory,
        StakeFactory,
        StoryFactory,
    )
    from world.stories.models import Beat, GroupStoryProgress, Stake, Story  # noqa: PLC0415
    from world.stories.services.beats import record_gm_marked_outcome  # noqa: PLC0415

    _require_throwaway_database()
    seed_default_gm_level_caps()
    staff = _levels_account(LEGEND_SCOPE_STAFF, staff=True)
    account = _levels_account(LEGEND_SCOPE_GM, staff=False)

    with transaction.atomic():
        table = _gm_table(account, "Holloway Ford Table", approver=staff)
        profile = table.gm
        story = Story.objects.filter(title=LEGEND_SCOPE_STORY).first()
        if story is None:
            story = StoryFactory(
                title=LEGEND_SCOPE_STORY,
                description="A river town holds a ford against a raiding host.",
                owner=StoryOwner.GROUP,
                primary_table=table,
                owners=[account],
            )
            chapter = ChapterFactory(story=story, title="The Ford", order=1, is_active=True)
            episode = EpisodeFactory(chapter=chapter, title="The Host Arrives", order=1)
            stake_beat = BeatFactory(
                episode=episode,
                predicate_type=BeatPredicateType.GM_MARKED,
                internal_description="Hold the ford at nightfall",
                player_hint="Hold the ford",
                risk=RenownRisk.HIGH,
                target_level=3,
                outcome=BeatOutcome.UNSATISFIED,
            )
            StakeFactory(
                beat=stake_beat,
                severity=StakeSeverity.DIRE,
                scope=ImpactTier.LOCAL,
                subject_label="The town of Holloway Ford",
                player_summary="The town burns if the ford falls.",
            )
            BeatFactory(
                episode=episode,
                predicate_type=BeatPredicateType.GM_MARKED,
                internal_description="Parley with the raiders' envoy",
                player_hint="Parley at the ford",
                outcome=BeatOutcome.UNSATISFIED,
            )
            BeatFactory(
                episode=episode,
                predicate_type=BeatPredicateType.GM_MARKED,
                internal_description="Defend the mill",
                player_hint="Defend the mill",
                outcome=BeatOutcome.UNSATISFIED,
            )
            GroupStoryProgressFactory(story=story, gm_table=table, current_episode=episode)
        beats = list(Beat.objects.filter(episode__chapter__story=story).order_by("pk"))
        stake_beat, open_beat, logged_beat = beats
        if logged_beat.outcome == BeatOutcome.UNSATISFIED:
            progress = GroupStoryProgress.objects.get(story=story)
            record_gm_marked_outcome(
                progress=progress,
                beat=logged_beat,
                outcome=BeatOutcome.SUCCESS,
                gm_notes="The mill held, and the miller's family lived.",
                resolved_by=profile,
                danger_declared_after=RenownRisk.HIGH,
            )
        if not Stake.objects.filter(beat=stake_beat).exists():
            msg = "The stake beat lost its stake; delete the story and seed again."
            raise RuntimeError(msg)
    return LegendScopeSeed(
        story_id=story.pk,
        story_title=story.title,
        gm_account=LEGEND_SCOPE_GM,
        gm_password=LEVELS_SPEC_PASSWORD,
        stake_beat_id=stake_beat.pk,
        open_beat_id=open_beat.pk,
        logged_beat_id=logged_beat.pk,
    )


@dataclass(frozen=True)
class StoryOwnerScopeSeed:
    """What `frontend/e2e/evidence/story-owner-scope-5525.spec.ts` reads back (#5525)."""

    legend: LegendScopeSeed
    unassigned_story_id: int
    unassigned_story_title: str
    staff_account: str


STORY_OWNER_SCOPE_UNASSIGNED = "The Unclaimed Charter"


def seed_story_owner_scope_spec() -> StoryOwnerScopeSeed:
    """Everything the #5525 evidence spec reads, in an ``rt_`` database only.

    Builds on :func:`seed_legend_scope_spec` (the Holloway Ford story, its stake beat and its
    open beat, all Group owned) and adds "The Unclaimed Charter": a story at City scope that
    ``rt_4599_gm`` owns by account and that has no owner yet, so its author page offers the
    Assign owner dialog. ``rt_4599_staff`` signs in to the Story admin list. Idempotent: the
    spec never submits the dialog, and a second run changes nothing.
    """
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.societies.constants import ImpactTier  # noqa: PLC0415
    from world.stories.constants import StoryOwner  # noqa: PLC0415
    from world.stories.factories import StoryFactory  # noqa: PLC0415
    from world.stories.models import Story  # noqa: PLC0415

    legend = seed_legend_scope_spec()
    account = AccountDB.objects.get(username=LEGEND_SCOPE_GM)
    story = Story.objects.filter(title=STORY_OWNER_SCOPE_UNASSIGNED).first()
    if story is None:
        story = StoryFactory(
            title=STORY_OWNER_SCOPE_UNASSIGNED,
            description="A guild charter nobody has claimed yet.",
            owner=StoryOwner.UNASSIGNED,
            scope=ImpactTier.CITY,
            owners=[account],
        )
    return StoryOwnerScopeSeed(
        legend=legend,
        unassigned_story_id=story.pk,
        unassigned_story_title=story.title,
        staff_account=LEGEND_SCOPE_STAFF,
    )


@dataclass(frozen=True)
class PresenceSeed:
    """What `frontend/e2e/evidence/presence-5535.spec.ts` reads back (#5534)."""

    scene_id: int
    watcher_account: str
    hider_account: str


#: Names the #5534 presence spec shows on screen; all invented.
PRESENCE_SPEC_ROOM = "The Lantern Taproom"
PRESENCE_SPEC_SCENE = "Quiet Hour at the Lantern"
PRESENCE_SPEC_WATCHER = ("rt_5535_watcher", "Ysmay Arden")
PRESENCE_SPEC_HIDER = ("rt_5535_hider", "Hobb Rook")
PRESENCE_SPEC_POSE = "Ysmay wipes down the bar and listens to the rain."


def seed_presence_spec() -> PresenceSeed:
    """Everything the #5534 evidence spec reads, in an ``rt_`` database only.

    Ysmay (``rt_5535_watcher``) and Hobb (``rt_5535_hider``) stand in the Lantern Taproom, where
    a public scene runs and Ysmay has posed once. Hobb holds the seeded Concealed condition
    (sneaking), so the room and the scene report an unseen presence and Ysmay cannot see him.
    Each account's selected character is the one seeded, so the scene page acts as it. Each
    account logs in with the shared e2e password. Idempotent: a second run moves both back,
    keeps Hobb hidden and posts no second pose.

    The server must have been started once on the database, which makes the default home room
    a new room needs.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.conditions.services import is_concealed  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.scenes.constants import InteractionMode  # noqa: PLC0415
    from world.scenes.interaction_services import create_interaction  # noqa: PLC0415
    from world.scenes.models import Interaction  # noqa: PLC0415
    from world.seeds.test_account import seed_test_account  # noqa: PLC0415
    from world.stealth.services import start_sneaking  # noqa: PLC0415

    _require_throwaway_database()
    _presence_concealed_template()
    accounts = {}
    for username, _name in (PRESENCE_SPEC_WATCHER, PRESENCE_SPEC_HIDER):
        seed_test_account(username=username, email=f"{username}@example.com")
        accounts[username] = AccountDB.objects.get(username=username)
    with transaction.atomic():
        room = _attested_room(PRESENCE_SPEC_ROOM)
        sheets = {}
        for username, name in (PRESENCE_SPEC_WATCHER, PRESENCE_SPEC_HIDER):
            tenure = _played_character(accounts[username], name, room)
            set_selected_entry(
                PlayerData.objects.get(account=accounts[username]), tenure.roster_entry
            )
            sheets[username] = tenure.roster_entry.character_sheet
        watcher = sheets[PRESENCE_SPEC_WATCHER[0]]
        hider = sheets[PRESENCE_SPEC_HIDER[0]]
        for sheet in (watcher, hider):
            if sheet.character.location != room:
                sheet.character.move_to(room, quiet=True)
        scene = _attested_scene(
            room,
            tuple((account, False, False) for account in accounts.values()),
            name=PRESENCE_SPEC_SCENE,
        )
        if not Interaction.objects.filter(scene=scene, content=PRESENCE_SPEC_POSE).exists():
            create_interaction(  # noqa: UNDELIVERED - a seed row, read from the feed
                persona=watcher.primary_persona,
                content=PRESENCE_SPEC_POSE,
                mode=InteractionMode.POSE,
                scene=scene,
            )
        if not is_concealed(hider.character):
            start_sneaking(hider.character)
    return PresenceSeed(
        scene_id=scene.pk,
        watcher_account=PRESENCE_SPEC_WATCHER[0],
        hider_account=PRESENCE_SPEC_HIDER[0],
    )


def _presence_concealed_template() -> None:
    """The Concealed category and template that sneaking applies, made once.

    The real rows are authored content; in a throwaway database they are written here with
    the values ``world.seeds.perception_conditions`` uses for its sample.
    """
    from world.conditions.constants import DurationType  # noqa: PLC0415
    from world.conditions.models import ConditionCategory, ConditionTemplate  # noqa: PLC0415
    from world.stealth.services import CONCEALED_TEMPLATE_NAME  # noqa: PLC0415

    category, _ = ConditionCategory.objects.get_or_create(
        name=CONCEALED_TEMPLATE_NAME,
        defaults={
            "description": "Conditions that make the bearer imperceptible to others.",
            "display_order": 40,
            "alters_behavior": False,
            "conceals_from_perception": True,
        },
    )
    ConditionTemplate.objects.get_or_create(
        name=CONCEALED_TEMPLATE_NAME,
        defaults={
            "description": "The bearer cannot be perceived by anyone who hasn't detected them.",
            "category": category,
            "is_negative": False,
            "default_duration_type": DurationType.PERMANENT,
            "default_duration_value": 0,
            "max_stacks": 1,
            "can_be_dispelled": True,
        },
    )


@dataclass(frozen=True)
class AnimaRitualCreateSeed:
    """What `frontend/e2e/evidence/anima-ritual-create-5210.spec.ts` reads back."""

    character_id: int


#: The character and resonances the #5210 spec names on screen. Invented for the test.
RITUAL_CREATE_SPEC_CHARACTER = "Wren Lanternkeeper"
RITUAL_CREATE_SPEC_PRIMAL = "Hollow"
RITUAL_CREATE_SPEC_OUTWARD = "Ruin"
RITUAL_CREATE_SPEC_ROOM = "The Lantern Hall"


def seed_anima_ritual_create_spec(*, username: str) -> AnimaRitualCreateSeed:
    """A character of *username*'s with no anima ritual, holding Hollow (Primal) and Ruin (Abyssal).

    The account plays her (an open tenure, its selected entry), so her sheet's Magic tab offers
    "Create anima ritual" (#5210). A statistic and a skill outside Magic exist for the dialog's
    lists. A second run takes away the ritual the spec made, so the spec can create it again.
    """
    _require_throwaway_database()
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.objects.models import ObjectDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.magic.factories import (  # noqa: PLC0415
        CharacterResonanceFactory,
        ResonanceFactory,
        ensure_conversion_pairs,
    )
    from world.magic.models import CharacterResonance, CharacterRitualKnowledge  # noqa: PLC0415
    from world.magic.services.anima import character_scene_action_rituals  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.skills.factories import SkillFactory  # noqa: PLC0415
    from world.traits.factories import StatTraitFactory  # noqa: PLC0415

    account = AccountDB.objects.get(username=username)
    player_data, _ = PlayerData.objects.get_or_create(account=account)
    _celestial, primal, abyssal = ensure_conversion_pairs()
    resonances = (
        ResonanceFactory(name=RITUAL_CREATE_SPEC_PRIMAL, affinity=primal),
        ResonanceFactory(name=RITUAL_CREATE_SPEC_OUTWARD, affinity=abyssal),
    )
    StatTraitFactory(name="willpower")
    SkillFactory(name="Ritualism")

    room = ObjectDB.objects.filter(db_key=RITUAL_CREATE_SPEC_ROOM).first() or create.create_object(
        "typeclasses.rooms.Room", key=RITUAL_CREATE_SPEC_ROOM
    )
    tenure = _played_character(account, RITUAL_CREATE_SPEC_CHARACTER, room)
    entry = tenure.roster_entry
    sheet = entry.character_sheet
    for resonance in resonances:
        if not CharacterResonance.objects.filter(
            character_sheet=sheet, resonance=resonance
        ).exists():
            CharacterResonanceFactory(character_sheet=sheet, resonance=resonance)
    made = list(character_scene_action_rituals(sheet.pk))
    CharacterRitualKnowledge.objects.filter(roster_entry=entry, ritual__in=made).delete()
    for ritual in made:
        ritual.delete()
    set_selected_entry(player_data, entry)
    return AnimaRitualCreateSeed(character_id=sheet.character_id)


@dataclass(frozen=True)
class AnimaRitualTeacherSeed:
    """What `frontend/e2e/evidence/anima-ritual-teacher-5603.spec.ts` reads back."""

    character_id: int
    stat_id: int
    skill_id: int
    staff_username: str
    staff_password: str


#: The room the #5603 spec has staff put the teacher in. Invented for the test.
RITUAL_TEACHER_SPEC_ROOM = "The Practice Hall"
RITUAL_TEACHER_SPEC_BUILDER = "Warden Ashby"


def seed_anima_ritual_teacher_spec(*, username: str) -> AnimaRitualTeacherSeed:
    """Wren of the #5210 spec, the empty Practice Hall next door, and a staff account (#5603).

    Every roll is a certain Failure, so the spec sees the side effect. No NPC teaches the ritual
    yet: the spec has staff press the default rows button, name the rows and place the NPC. A
    second run deletes the teacher, the lesson, what Wren learned and the press's records, which
    would keep a deleted teacher deleted, so it starts the same way.
    """
    _require_throwaway_database()
    from django.utils import timezone  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415
    from evennia.objects.models import ObjectDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.checks.models import Consequence  # noqa: PLC0415
    from world.magic.factories import ensure_conversion_pairs  # noqa: PLC0415
    from world.magic.models import PendingAlteration  # noqa: PLC0415
    from world.npc_services.constants import OfferKind  # noqa: PLC0415
    from world.npc_services.models import (  # noqa: PLC0415
        AnimaRitualOfferDetails,
        Functionary,
        NPCRole,
    )
    from world.seeds.models import DefaultRowRecord  # noqa: PLC0415
    from world.skills.factories import MagicSkillFactory, SkillFactory  # noqa: PLC0415
    from world.traits.factories import (  # noqa: PLC0415
        ResultChartFactory,
        ResultChartOutcomeFactory,
        StatTraitFactory,
        ensure_level_ladder,
    )
    from world.traits.models import ResultChart, ResultChartOutcome  # noqa: PLC0415
    from world.traits.services import ensure_canonical_check_outcome  # noqa: PLC0415

    seed = seed_anima_ritual_create_spec(username=username)
    wren = ObjectDB.objects.get(pk=seed.character_id)
    PendingAlteration.objects.filter(character=wren.character_sheet).delete()
    pools = list(AnimaRitualOfferDetails.objects.values_list("consequence_pool_id", flat=True))
    outcomes = list(
        Consequence.objects.filter(pool_entries__pool__in=pools).values_list("pk", flat=True)
    )
    roles = NPCRole.objects.filter(offers__kind=OfferKind.ANIMA_RITUAL)
    Functionary.objects.filter(role__in=roles).delete()
    for role in roles:
        role.delete()
    ConsequencePool.objects.filter(pk__in=pools).delete()
    Consequence.objects.filter(pk__in=outcomes).delete()
    DefaultRowRecord.objects.all().delete()

    _celestial, primal, _abyssal = ensure_conversion_pairs()
    primal.skill = MagicSkillFactory(name="Reflection")
    primal.save()
    ensure_level_ladder()
    ResultChartOutcome.objects.all().delete()
    ResultChart.objects.all().delete()
    chart = ResultChartFactory(rank_difference=0, name="Certain Failure")
    ResultChartOutcomeFactory(
        chart=chart, outcome=ensure_canonical_check_outcome("Failure"), min_roll=1, max_roll=100
    )
    ResultChart.clear_cache()

    # A rerun finds her logged out of the hall she learned in, so she is put back.
    lantern = ObjectDB.objects.get(db_key=RITUAL_CREATE_SPEC_ROOM)
    wren.location = lantern
    practice = _attested_room(RITUAL_TEACHER_SPEC_ROOM)
    for room in (lantern, practice):
        profile = room.room_profile
        profile.published_at = profile.published_at or timezone.now()
        profile.save()
    for key, here, there in (("practice", lantern, practice), ("lantern", practice, lantern)):
        if not ObjectDB.objects.filter(db_key=key, db_location=here).exists():
            create.create_object(
                "typeclasses.exits.Exit", key=key, location=here, destination=there
            )

    staff, password = _teaching_staff_account()
    _played_character(AccountDB.objects.get(pk=staff.pk), RITUAL_TEACHER_SPEC_BUILDER, practice)
    return AnimaRitualTeacherSeed(
        character_id=seed.character_id,
        stat_id=StatTraitFactory(name="willpower").pk,
        skill_id=SkillFactory(name="Ritualism").pk,
        staff_username=TEACHING_STAFF,
        staff_password=password,
    )


@dataclass(frozen=True)
class ColorCustomizeSeed:
    """What `frontend/e2e/evidence/color-customize-5611.spec.ts` reads back (#5611)."""

    draft_id: int
    uncanny_username: str
    uncanny_draft_id: int
    hair_trait_id: int
    eye_trait_id: int
    #: The finished character whose sheet shows a customized coloring.
    veteran_sheet_id: int
    veteran_entry_id: int
    veteran_name: str


COLOR_SPEC_UNCANNY_ACCOUNT = "e2e_color_uncanny"
COLOR_SPEC_VETERAN = "Isolde Colorspec"
COLOR_SPEC_ROOM = "The Dyer's Yard"
# Each feature's listed colors, as the approved mock lists them. The last hair color,
# Cobalt, is one this species does not list.
COLOR_SPEC_TRAITS = (
    (
        "hair_color",
        "Hair color",
        (
            ("black", "Black", "#1c1a1a"),
            ("brown", "Brown", "#5a3d2b"),
            ("auburn", "Auburn", "#7a3220"),
            ("blonde", "Blonde", "#d9b96a"),
            ("red", "Red", "#a8321e"),
            ("silver", "Silver", "#c0c4c8"),
            ("multihued", "Multihued", ""),
            ("unnatural", "Uncanny", ""),
            ("cobalt", "Cobalt", "#2f55a4"),
        ),
        ("black", "brown", "auburn", "blonde", "red", "silver", "multihued"),
    ),
    (
        "eye_color",
        "Eye color",
        (
            ("grey", "Grey", "#8a9299"),
            ("blue", "Blue", "#4a6d8c"),
            ("green", "Green", "#4f7a4a"),
            ("brown", "Brown", "#5a3d2b"),
            ("hazel", "Hazel", "#8a6a3a"),
            ("amber", "Amber", "#b8862e"),
            ("mismatched", "Mismatched", ""),
        ),
        ("grey", "blue", "green", "brown", "hazel", "amber", "mismatched"),
    ),
    (
        "skin_tone",
        "Skin tone",
        (
            ("fair", "Fair", "#f0d9c4"),
            ("light", "Light", "#e0bf9f"),
            ("olive", "Olive", "#b8926a"),
            ("tan", "Tan", "#a6784f"),
            ("brown", "Brown", "#7a5236"),
            ("deep", "Deep", "#4a3020"),
        ),
        ("fair", "light", "olive", "tan", "brown", "deep"),
    ),
)


def _color_spec_traits(species: object) -> dict[str, object]:
    """Hair, eye and skin color as staff author them, linked to the draft's species.

    Hair mixes as Multihued and eyes as Mismatched; hair also has the option that stands
    for a color the species does not normally have, which no species lists.
    """
    from world.forms.models import (  # noqa: PLC0415
        FormTrait,
        FormTraitOption,
        SpeciesFormTrait,
        TraitType,
    )

    rows: dict[str, object] = {}
    for sort, (trait_name, display, options, allowed) in enumerate(COLOR_SPEC_TRAITS):
        trait, _ = FormTrait.objects.get_or_create(
            name=trait_name,
            defaults={
                "display_name": display,
                "trait_type": TraitType.COLOR,
                "sort_order": 800 + sort,
                "is_cosmetic": True,
            },
        )
        rows[trait_name] = trait
        for order, (name, option_display, color) in enumerate(options):
            option, _ = FormTraitOption.objects.get_or_create(
                trait=trait,
                name=name,
                defaults={"display_name": option_display, "sort_order": order, "color_hex": color},
            )
            rows[f"{trait_name}:{name}"] = option
        link, _ = SpeciesFormTrait.objects.get_or_create(
            species=species,
            trait=trait,
            defaults={"is_available_in_cg": True, "is_required": False},
        )
        link.set_allowed_options([rows[f"{trait_name}:{name}"] for name in allowed])
    hair, eyes = rows["hair_color"], rows["eye_color"]
    hair.composite_option = rows["hair_color:multihued"]
    hair.unnatural_option = rows["hair_color:unnatural"]
    hair.save()
    eyes.composite_option = rows["eye_color:mismatched"]
    eyes.save()
    return rows


def _color_spec_draft(account: AccountDB) -> CharacterDraft:
    """The account's draft on the Appearance stage with no color chosen or customized."""
    from world.character_creation.constants import Stage  # noqa: PLC0415
    from world.character_creation.models import CharacterDraft  # noqa: PLC0415

    draft = CharacterDraft.objects.get(pk=_strength_spec_draft(account))
    draft.colorings.all().delete()
    draft.striking_features.all().delete()
    draft.current_stage = Stage.APPEARANCE
    draft.draft_data = {
        key: value
        for key, value in draft.draft_data.items()
        if key not in ("form_traits", "form_trait_descriptors")
    }
    draft.save()
    return draft


def _color_spec_veteran(account: AccountDB, rows: dict[str, object]) -> RosterTenure:
    """Isolde Colorspec, a finished character with a customized natural coloring: deep
    auburn hair with light blonde streaks, a green eye and a grey one, light olive skin.
    Written by the writer finalize uses."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415
    from evennia.utils import create  # noqa: PLC0415

    from world.character_creation.sheet_writers import set_true_form_values  # noqa: PLC0415
    from world.forms.constants import ColorPattern, ColorShade  # noqa: PLC0415
    from world.forms.services.coloring import resolve_listed_color  # noqa: PLC0415
    from world.forms.types import TraitColoring  # noqa: PLC0415

    room = ObjectDB.objects.filter(
        db_key=COLOR_SPEC_ROOM, db_typeclass_path="typeclasses.rooms.Room"
    ).first() or create.create_object("typeclasses.rooms.Room", key=COLOR_SPEC_ROOM)
    tenure = _played_character(account, COLOR_SPEC_VETERAN, room)
    sheet = tenure.roster_entry.character_sheet

    def color(trait_name: str, option_name: str, shade: str = "") -> tuple[object, str]:
        option = rows[f"{trait_name}:{option_name}"]
        return resolve_listed_color(rows[trait_name], option, shade, {option.pk}), ""

    hair, eyes, skin = rows["hair_color"], rows["eye_color"], rows["skin_tone"]
    set_true_form_values(
        sheet,
        {
            hair: rows["hair_color:auburn"],
            eyes: rows["eye_color:green"],
            skin: rows["skin_tone:olive"],
        },
        {
            hair.pk: TraitColoring(
                trait=hair,
                colors=(
                    color("hair_color", "auburn", ColorShade.DEEP),
                    color("hair_color", "blonde", ColorShade.LIGHT),
                ),
                pattern=ColorPattern.STREAKS,
            ),
            eyes.pk: TraitColoring(
                trait=eyes,
                colors=(color("eye_color", "green"), color("eye_color", "grey")),
                pattern=ColorPattern.EACH_EYE,
            ),
            skin.pk: TraitColoring(
                trait=skin, colors=(color("skin_tone", "olive", ColorShade.LIGHT),)
            ),
        },
    )
    return tenure


def seed_color_customize_spec(*, username: str) -> ColorCustomizeSeed:
    """Two Appearance-stage drafts and one finished character, for the Customize panel
    of a color (#5611).

    *username*'s draft is of a species that lists six hair colors and Multihued, six eye
    colors and Mismatched, and six skin tones; neither parent adds a color, so the draft
    may not have a color the species does not normally have. A second account,
    ``e2e_color_uncanny``, has the same draft with a father whose hair is recorded as
    such a color, which is the one way a character is allowed it (#5605). *username*
    also plays Isolde Colorspec, whose natural coloring is customized. Run again, it puts
    both drafts back with no color chosen and leaves the character as she is.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.roster.factories import (  # noqa: PLC0415
        KinspersonFactory,
        KinspersonTraitValueFactory,
        ParentageEdgeFactory,
    )
    from world.roster.models import Kinsperson  # noqa: PLC0415
    from world.seeds.test_account import seed_test_account  # noqa: PLC0415

    seed_test_account(
        username=COLOR_SPEC_UNCANNY_ACCOUNT,
        email=f"{COLOR_SPEC_UNCANNY_ACCOUNT}@example.com",
        password="TestPass123!",  # noqa: S106 - the e2e accounts' shared test password
    )
    account = AccountDB.objects.get(username=username)
    uncanny_account = AccountDB.objects.get(username=COLOR_SPEC_UNCANNY_ACCOUNT)
    with transaction.atomic():
        draft = _color_spec_draft(account)
        rows = _color_spec_traits(draft.selected_species)
        uncanny_draft = _color_spec_draft(uncanny_account)
        slot = Kinsperson.objects.filter(name="Colorspec Child").first()
        if slot is None:
            species = uncanny_draft.selected_species
            mother = KinspersonFactory(name="Colorspec Mother", species=species)
            father = KinspersonFactory(name="Colorspec Father", species=species)
            KinspersonTraitValueFactory(
                kinsperson=father, trait=rows["hair_color"], option=rows["hair_color:unnatural"]
            )
            slot = KinspersonFactory(name="Colorspec Child", is_appable=True)
            ParentageEdgeFactory(child=slot, parent=mother)
            ParentageEdgeFactory(child=slot, parent=father)
        uncanny_draft.claimed_kin_slot = slot
        uncanny_draft.save(update_fields=["claimed_kin_slot"])
        veteran = _color_spec_veteran(account, rows)
    return ColorCustomizeSeed(
        draft_id=draft.pk,
        uncanny_username=COLOR_SPEC_UNCANNY_ACCOUNT,
        uncanny_draft_id=uncanny_draft.pk,
        hair_trait_id=rows["hair_color"].pk,
        eye_trait_id=rows["eye_color"].pk,
        veteran_sheet_id=veteran.roster_entry.character_sheet_id,
        veteran_entry_id=veteran.roster_entry_id,
        veteran_name=COLOR_SPEC_VETERAN,
    )


@dataclass(frozen=True)
class CardWordsSeed:
    """What `frontend/e2e/evidence/card-words-5654.spec.ts` reads back (#5654)."""

    player_username: str
    player_password: str
    staff_username: str
    staff_password: str
    card_id: int
    target_id: int
    card_name: str
    card_description: str
    words_in_code: str
    hover_text: str
    #: A second card, whose one effect is on a statistic: the statistic owns the hover text.
    stat_card_id: int
    stat_card_name: str
    stat_target_id: int
    stat_name: str
    stat_hover_text: str


CARD_WORDS_CARD = "Positive Reinforcement"
CARD_WORDS_STAT_CARD = "Iron Grip"
CARD_WORDS_STAT = "Strength"
CARD_WORDS_STAT_HOVER = "Raw physical power."
CARD_WORDS_DESCRIPTION = "You learn fastest from what you enjoy."
#: What the owner read on production's card on 2026-12-22, after the "+1".
CARD_WORDS_IN_CODE = "development from a successful check about a like"
CARD_WORDS_HOVER = "Development points paid to the skill a successful check about a like used."


def seed_card_words_spec(*, username: str) -> CardWordsSeed:
    """A player and a staff account on Final Touches, and one personality card (#5654).

    The card is Positive Reinforcement, +1 on the lever the code calls
    ``tagged_development`` / ``like``, offered in the personality grid. A second card, Iron
    Grip, gives +1 Strength: its effect is on a statistic, which owns the hover text. Every
    run puts both cards' names and descriptions and both targets' words and hover texts back
    to this state and forgets the earlier versions, so a second run of the spec starts the
    same way.
    """
    from world.character_creation.constants import (  # noqa: PLC0415
        OfferArrival,
        OfferChapter,
        Stage,
    )
    from world.character_creation.models import CharacterDraft, DistinctionOffer  # noqa: PLC0415
    from world.distinctions.factories import (  # noqa: PLC0415
        DistinctionCategoryFactory,
        DistinctionFactory,
    )
    from world.distinctions.models import Distinction, DistinctionEffect  # noqa: PLC0415
    from world.mechanics.constants import (  # noqa: PLC0415
        STAT_CATEGORY_NAME,
        TAGGED_DEVELOPMENT_CATEGORY_NAME,
        TAGGED_DEVELOPMENT_LIKE_TARGET_NAME,
    )
    from world.mechanics.models import ModifierCategory, ModifierTarget  # noqa: PLC0415
    from world.traits.factories import StatTraitFactory  # noqa: PLC0415
    from world.traits.models import Trait  # noqa: PLC0415

    _require_throwaway_database()
    player, player_password = _teaching_player_account(username)
    staff, staff_password = _teaching_staff_account()
    for account in (player, staff):
        _help_spec_draft(account)
        draft = CharacterDraft.objects.get(account=account)
        draft.current_stage = Stage.FINAL_TOUCHES
        draft.save(update_fields=["current_stage"])

    category, _ = ModifierCategory.objects.get_or_create(name=TAGGED_DEVELOPMENT_CATEGORY_NAME)
    target, _ = ModifierTarget.objects.get_or_create(
        name=TAGGED_DEVELOPMENT_LIKE_TARGET_NAME, category=category
    )
    target.player_words = ""
    target.description = CARD_WORDS_HOVER
    target.save()
    target.text_versions.all().delete()

    strength = Trait.objects.filter(name=CARD_WORDS_STAT).first() or StatTraitFactory(
        name=CARD_WORDS_STAT
    )
    strength.description = CARD_WORDS_STAT_HOVER
    strength.save()
    stat_category, _ = ModifierCategory.objects.get_or_create(name=STAT_CATEGORY_NAME)
    stat_target, _ = ModifierTarget.objects.get_or_create(
        name="strength", category=stat_category, defaults={"target_trait": strength}
    )
    stat_target.player_words = ""
    stat_target.description = ""
    stat_target.save()
    stat_target.text_versions.all().delete()

    category = DistinctionCategoryFactory(name="Personality", slug="personality")

    def card_for(spec: tuple[str, str, str], on: ModifierTarget, value: int, order: int):
        slug, name, text = spec
        row = Distinction.objects.filter(slug=slug).first() or DistinctionFactory(
            name=name, slug=slug, category=category, cost_per_rank=5, max_rank=1, description=text
        )
        row.name = name
        row.description = text
        row.save()
        row.text_versions.all().delete()
        DistinctionEffect.objects.get_or_create(
            distinction=row, target=on, defaults={"value_per_rank": value}
        )
        DistinctionOffer.objects.get_or_create(
            distinction=row,
            chapter=OfferChapter.PERSONALITY,
            defaults={"arrives_as": OfferArrival.CHOICE, "sort_order": order},
        )
        return row

    card = card_for(
        ("spec-positive-reinforcement", CARD_WORDS_CARD, CARD_WORDS_DESCRIPTION), target, 1, 1
    )
    # A statistic's value is stored in tenths, so 10 reads as +1.
    stat_card = card_for(
        ("spec-iron-grip", CARD_WORDS_STAT_CARD, "Nothing leaves your hand."), stat_target, 10, 2
    )
    return CardWordsSeed(
        player_username=player.username,
        player_password=player_password,
        staff_username=staff.username,
        staff_password=staff_password,
        card_id=card.pk,
        target_id=target.pk,
        card_name=CARD_WORDS_CARD,
        card_description=CARD_WORDS_DESCRIPTION,
        words_in_code=CARD_WORDS_IN_CODE,
        hover_text=CARD_WORDS_HOVER,
        stat_card_id=stat_card.pk,
        stat_card_name=CARD_WORDS_STAT_CARD,
        stat_target_id=stat_target.pk,
        stat_name=CARD_WORDS_STAT,
        stat_hover_text=CARD_WORDS_STAT_HOVER,
    )


#: The own-character spec's (#5690) accounts, characters, place and rows; all invented.
OWN_CHARACTER_PLAYER = "e2e_own_player"
OWN_CHARACTER_OTHER = "e2e_own_other"
OWN_CHARACTER_STAFF = "e2e_own_staff"
OWN_CHARACTER_ROOM = "The Long Gallery"
OWN_CHARACTER_SCENE = "Supper in the Long Gallery"
OWN_CHARACTER_DEED = "The Lamps of Harbor Row"


@dataclass(frozen=True)
class OwnCharacterSeed:
    """What `frontend/e2e/own-character-refusals.spec.ts` reads back (#5690)."""

    player_username: str
    other_username: str
    staff_username: str
    staff_password: str
    ysmay_id: int
    ysmay_entry_id: int
    hobb_id: int
    isolde_entry_id: int
    isolde_tenure_id: int
    orla_id: int
    orla_entry_id: int
    orla_tenure_id: int
    perrin_id: int
    perrin_entry_id: int
    perrin_tenure_id: int
    npc_summons_id: int


def seed_own_character_spec() -> OwnCharacterSeed:
    """Two players and the rows each request of #5690 names, for a server on a fresh database.

    One player has Ysmay, Isolde, Orla and Perrin, and the other has Hobb. A scene runs in the Long
    Gallery with Hobb's player in it and nobody else, and every character stands there. An NPC has
    sent Ysmay a summons. Ysmay knows a tale and is held for trial. Isolde and Orla each have a
    will, and Perrin has none. The staff account can end a tenure in the admin, which is how the
    spec gives a character up while a page of theirs is open.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from evennia_extensions.models import PlayerData  # noqa: PLC0415
    from world.areas.factories import AreaFactory  # noqa: PLC0415
    from world.checks.factories import CheckTypeFactory  # noqa: PLC0415
    from world.estates.models import Will  # noqa: PLC0415
    from world.justice.constants import ADVOCACY_CHECK_TYPE_NAME  # noqa: PLC0415
    from world.justice.models import JusticeCase  # noqa: PLC0415
    from world.missions.factories import MissionNodeFactory  # noqa: PLC0415
    from world.npc_services.constants import OfferKind  # noqa: PLC0415
    from world.npc_services.factories import (  # noqa: PLC0415
        MissionOfferDetailsFactory,
        NPCServiceOfferFactory,
    )
    from world.npc_services.summons import create_summons  # noqa: PLC0415
    from world.roster.services.selection import set_selected_entry  # noqa: PLC0415
    from world.seeds.test_account import seed_test_account  # noqa: PLC0415
    from world.societies.factories import LegendEntryFactory, SocietyFactory  # noqa: PLC0415

    def account_named(username: str) -> AccountDB:
        seed_test_account(username=username, email=f"{username}@example.com")
        return AccountDB.objects.get(username=username)

    with transaction.atomic():
        player = account_named(OWN_CHARACTER_PLAYER)
        other = account_named(OWN_CHARACTER_OTHER)
        staff = account_named(OWN_CHARACTER_STAFF)
        staff_password = secrets.token_urlsafe(18)
        staff.set_password(staff_password)
        staff.is_staff = True
        staff.is_superuser = True
        staff.save()

        room = _attested_room(OWN_CHARACTER_ROOM)
        ysmay = _played_character(player, "Ysmay", room)
        isolde = _played_character(player, "Isolde", room)
        orla = _played_character(player, "Orla", room)
        perrin = _played_character(player, "Perrin", room)
        hobb = _played_character(other, "Hobb", room)
        for account, tenure in ((player, ysmay), (other, hobb)):
            set_selected_entry(PlayerData.objects.get(account=account), tenure.roster_entry)
        _attested_scene(room, ((other, False, True),), name=OWN_CHARACTER_SCENE)

        ysmays_sheet = ysmay.roster_entry.character_sheet
        isoldes_sheet = isolde.roster_entry.character_sheet
        offer = NPCServiceOfferFactory(kind=OfferKind.MISSION)
        details = MissionOfferDetailsFactory(offer=offer)
        MissionNodeFactory(template=details.mission_template, is_entry=True)
        npc_summons = create_summons(offer, ysmays_sheet.primary_persona)
        LegendEntryFactory(
            persona=ysmays_sheet.primary_persona, title=OWN_CHARACTER_DEED, base_value=50
        )
        CheckTypeFactory(name=ADVOCACY_CHECK_TYPE_NAME)
        JusticeCase.objects.create(
            persona=ysmays_sheet.primary_persona,
            area=AreaFactory(name="Lower Harbor"),
            society=SocietyFactory(name="The Harbor Watch"),
            prosecution_weight=20,
        )
        for sheet in (isoldes_sheet, orla.roster_entry.character_sheet):
            Will.objects.create(character_sheet=sheet, testament_text="All to the crows.")

    return OwnCharacterSeed(
        player_username=OWN_CHARACTER_PLAYER,
        other_username=OWN_CHARACTER_OTHER,
        staff_username=OWN_CHARACTER_STAFF,
        staff_password=staff_password,
        ysmay_id=ysmays_sheet.pk,
        ysmay_entry_id=ysmay.roster_entry_id,
        hobb_id=hobb.roster_entry.character_sheet_id,
        isolde_entry_id=isolde.roster_entry_id,
        isolde_tenure_id=isolde.pk,
        orla_id=orla.roster_entry.character_sheet_id,
        orla_entry_id=orla.roster_entry_id,
        orla_tenure_id=orla.pk,
        perrin_id=perrin.roster_entry.character_sheet_id,
        perrin_entry_id=perrin.roster_entry_id,
        perrin_tenure_id=perrin.pk,
        npc_summons_id=npc_summons.pk,
    )


@dataclass(frozen=True)
class LeaveTableSeed:
    """What `frontend/e2e/leave-table.spec.ts` reads back (#5764)."""

    table_id: int
    table_name: str
    gm_account: str
    leaver_name: str
    leaver_membership_id: int
    stayer_name: str
    stayer_membership_id: int


LEAVE_TABLE_NAME = "The Lantern Table"
LEAVE_TABLE_GM = "e2e_leave_table_gm"
LEAVE_TABLE_STAYER = ("e2e_leave_table_stayer", "Bram Tallow")
LEAVE_TABLE_LEAVER = "Ysmay Wick"


def seed_leave_table_spec(*, username: str) -> LeaveTableSeed:
    """The table *username* leaves on the web: another account's, with one seat of theirs.

    ``e2e_leave_table_gm`` runs "The Lantern Table". Ysmay Wick, whom *username* plays, has one
    seat there, and Bram Tallow, another account's character, has the other, so the member list
    is not empty once she has gone. The GM and Bram's player log in with the shared e2e
    password. A second run seats her again when an earlier run left the table.
    """
    from django.db import transaction  # noqa: PLC0415
    from evennia.accounts.models import AccountDB  # noqa: PLC0415

    from world.gm.services import join_table  # noqa: PLC0415

    leaver = AccountDB.objects.get(username=username)
    gm = _levels_account(LEAVE_TABLE_GM, staff=False)
    stayer = _levels_account(LEAVE_TABLE_STAYER[0], staff=False)
    with transaction.atomic():
        table = _gm_table(gm, LEAVE_TABLE_NAME, approver=gm)
        room = _attested_room("The Lantern Room")
        seats = {
            name: join_table(
                table,
                _played_character(account, name, room).roster_entry.character_sheet.primary_persona,
            )
            for account, name in (
                (leaver, LEAVE_TABLE_LEAVER),
                (stayer, LEAVE_TABLE_STAYER[1]),
            )
        }
    return LeaveTableSeed(
        table_id=table.pk,
        table_name=table.name,
        gm_account=gm.username,
        leaver_name=LEAVE_TABLE_LEAVER,
        leaver_membership_id=seats[LEAVE_TABLE_LEAVER].pk,
        stayer_name=LEAVE_TABLE_STAYER[1],
        stayer_membership_id=seats[LEAVE_TABLE_STAYER[1]].pk,
    )

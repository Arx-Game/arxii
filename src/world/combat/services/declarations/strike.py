"""The basic Strike (#4858): an attack any character makes with no technique.

The player picks one of their equipped weapons, or bare hands, and an opponent. At
resolution the Strike rolls a hit roll on the strike skill for the weapon's gear kind
(``STRIKE_CHECK_TYPE_BY_ARCHETYPE``) against the opponent's evasion, through the shared
attack-roll seam (``CombatTechniqueResolver.attack_with_inputs``), so effort, pulls, bonds,
wind, the intensity to hit, check modifiers and CHECK_BONUS vow perks all count. If it lands
(#5424), an impact roll of the same skill goes against the opponent's toughness, floored by
the hit's grade. The Strike's damage level is the striker's own level, the weapon's level
shifted by its quality (bare hands add none) and every boost. The damage is read from that
level's range at the impact roll's grade, less the opponent's mitigation. A miss raises the
attacker's intensity (``record_miss_intensity``).

Both rolls are recorded as ``ConsequenceOutcome`` rows on the Strike's combat interaction,
hit roll first, each summary naming the strike skill and stat, so the web turn panel shows
the hit roll and then the impact roll (kind ``DAMAGE``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING

from django.db import transaction

from world.checks.constants import CRITICAL_SUCCESS_TIER_MIN_LEVEL, CombatRollKind
from world.combat import services as _svc
from world.combat.constants import (
    ENTITY_TYPE_PC,
    STRIKE_CHECK_TYPE_BY_ARCHETYPE,
    STRIKE_HIT_QUALITY,
    UNARMED_STRIKE_CHECK_TYPE_NAME,
    ActionCategory,
    CombatManeuver,
    OpponentStatus,
)
from world.combat.models import CombatOpponent, CombatParticipant, CombatRoundAction
from world.combat.pull_helpers import strike_pull_use
from world.combat.services.declarations.round_action import upsert_round_action
from world.combat.types import ActionOutcome, StrikeWeapon
from world.fatigue.constants import EffortLevel
from world.items.constants import WEAPON_ARCHETYPES, GearArchetype
from world.items.services.natural_weapons import is_natural_weapon
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime
    from decimal import Decimal

    from evennia.objects.models import ObjectDB

    from typeclasses.characters import Character
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.outcome_models import ConsequenceOutcome
    from world.checks.types import (
        CheckResult,
        ModifierBreakdown,
        RollBreakdown,
        RollLine,
        RollSnapshot,
    )
    from world.combat.services.damage_level import DamageGatherer, DamageLevel, ImpactRoll
    from world.combat.services.declarations.enchanted_strike import (
        StrikeEnchantment,
        TypedPart,
        WeaponPierce,
    )
    from world.combat.services.techniques.technique_resolver import (
        CombatTechniqueResolver,
        OffenseInputs,
        PartPlan,
    )
    from world.combat.types import OpponentDamageResult
    from world.conditions.models import DamageType
    from world.covenants.style_fit import StyleFit
    from world.items.models import ItemInstance
    from world.magic.models import Technique
    from world.mechanics.level_terms import LevelTermContext

    StrikeRoll = tuple[
        CheckType, ModifierBreakdown, str, int | None, RollSnapshot, str, CheckResult
    ]

BARE_HANDS_NAME = "bare hands"
RANGED_ARCHETYPES = frozenset({GearArchetype.RANGED, GearArchetype.THROWN})


# ---------------------------------------------------------------------------
# Weapons and the strike skill
# ---------------------------------------------------------------------------


def bare_hands() -> StrikeWeapon:
    """Bare hands: the Unarmed weapon every character has, needing no item."""
    return StrikeWeapon(
        item_instance=None,
        name=BARE_HANDS_NAME,
        gear_archetype=GearArchetype.UNARMED,
        check_type_name=UNARMED_STRIKE_CHECK_TYPE_NAME,
    )


def strike_weapon_for_item(
    item_instance: ItemInstance, *, thrown: bool = False
) -> StrikeWeapon | None:
    """``item_instance`` as a Strike weapon, or None when its gear kind is not a weapon.

    ``thrown`` is the weapon used as a thrown one (#5026): None unless its template can be
    thrown, and then its gear kind is Thrown, so reach, the strike skill and wind follow.
    """
    archetype = item_instance.template.gear_archetype
    if archetype not in WEAPON_ARCHETYPES:
        return None
    if thrown:
        if not item_instance.template.can_be_thrown:
            return None
        archetype = GearArchetype.THROWN
    return StrikeWeapon(
        item_instance=item_instance,
        name=item_instance.display_name,
        gear_archetype=archetype,
        check_type_name=STRIKE_CHECK_TYPE_BY_ARCHETYPE[archetype],
        thrown=thrown,
    )


def strike_weapon_options(character: Character) -> list[StrikeWeapon]:
    """What ``character`` can Strike with: each equipped weapon, then bare hands.

    A weapon that can also be thrown is offered twice, to strike and to throw (#5026).
    """
    options: list[StrikeWeapon] = []
    seen: set[int] = set()
    for equipped in character.equipped_items:
        inst = equipped.item_instance
        if inst.pk in seen:
            continue
        weapon = strike_weapon_for_item(inst)
        if weapon is not None:
            seen.add(inst.pk)
            options.append(weapon)
            throw = strike_weapon_for_item(inst, thrown=True)
            if throw is not None:
                options.append(throw)
    options.append(bare_hands())
    return options


def strike_check_type(weapon: StrikeWeapon) -> CheckType | None:
    """The active check type of ``weapon``'s strike skill, or None when it is not authored.

    The Required content dashboard lists a missing strike check type.
    """
    from world.checks.models import CheckType  # noqa: PLC0415

    return CheckType.objects.filter(name=weapon.check_type_name, is_active=True).first()


def strike_reaches(attacker: Character, weapon: StrikeWeapon, opponent: CombatOpponent) -> bool:
    """Whether ``weapon`` reaches ``opponent`` from where ``attacker`` stands.

    A bow or a thrown weapon reaches anywhere in the room; every other Strike reaches the
    attacker's own position or the next, the waiting strike's melee reach. Lenient when
    either side is unplaced, as every reach check is.
    """
    if opponent.objectdb is None:
        return True
    return strike_reaches_object(attacker, weapon, opponent.objectdb)


def strike_reaches_object(
    attacker: Character,
    weapon: StrikeWeapon,
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - a fighter's game object or a thing in the room
) -> bool:
    """Whether ``weapon`` reaches ``target``, a person or a thing, from where ``attacker``
    stands: the one reach rule for every Strike, with the same lenience for the unplaced."""
    from world.areas.positioning.services import position_of, position_reachable  # noqa: PLC0415
    from world.magic.constants import TechniqueReach  # noqa: PLC0415

    origin = position_of(attacker)
    spot = position_of(target)
    if origin is None or spot is None:
        return True
    reach = (
        TechniqueReach.ANY
        if weapon.gear_archetype in RANGED_ARCHETYPES
        else TechniqueReach.ADJACENT
    )
    return position_reachable(origin, spot, reach)


def _weapon_of(action: CombatRoundAction) -> StrikeWeapon:
    """The weapon a declared Strike is made with: its item (thrown when declared so and it
    can still be thrown), or bare hands."""
    if action.item_instance is None:
        return bare_hands()
    if action.strike_thrown:
        throw = strike_weapon_for_item(action.item_instance, thrown=True)
        if throw is not None:
            return throw
    return strike_weapon_for_item(action.item_instance) or bare_hands()


def strike_style_fit(character: Character, weapon: StrikeWeapon) -> StyleFit:
    """The striker's combat style for ``weapon`` (#4884). A style that fits a throwable
    weapon fits both its uses (#5026, owner ruling): a throw fits a style that lists
    either Thrown or the weapon's own kind."""
    from world.covenants.constants import StyleLapse  # noqa: PLC0415
    from world.covenants.style_fit import style_fit_for_attack  # noqa: PLC0415

    fit = style_fit_for_attack(character, weapon.gear_archetype)
    if weapon.thrown and weapon.item_instance is not None and fit.lapse == StyleLapse.WEAPON:
        as_held = style_fit_for_attack(character, weapon.item_instance.template.gear_archetype)
        if as_held.lapse != StyleLapse.WEAPON:
            return as_held
    return fit


def strike_stat(weapon: StrikeWeapon) -> str | int | None:
    """The stat a Strike with ``weapon`` rolls (#4858): a throw rolls a thrown weapon's
    stat unless the weapon's class sets its own (#5026)."""
    from world.combat.stat_mapping import weapon_stat_for  # noqa: PLC0415

    return weapon_stat_for(weapon.item_instance, GearArchetype.THROWN if weapon.thrown else None)


# ---------------------------------------------------------------------------
# Declaring
# ---------------------------------------------------------------------------


def declare_strike(  # noqa: PLR0913 - the Strike's picks: target, weapon, use, enchantment
    participant: CombatParticipant,
    opponent: CombatOpponent,
    item_instance: ItemInstance | None = None,
    *,
    thrown: bool = False,
    technique: Technique | None = None,
    confirm_soulfray_risk: bool = False,
) -> CombatRoundAction:
    """Declare a Strike at ``opponent`` with ``item_instance`` (None: bare hands).

    The weapon must be one of the character's equipped weapons. The strike skill for its
    gear kind must have an authored check type. The Strike is the round's one action:
    it replaces any technique declared this round.

    ``thrown`` throws a weapon whose template can be thrown (#5026). ``technique`` is a
    weapon technique the character knows, cast into this Strike (#5026): its cost is paid
    when the Strike resolves, hit or miss, and ``confirm_soulfray_risk`` is the soulfray
    accept box's answer. Never refused for lack of anima: an overspend goes to soulfray.

    Raises ValueError with a plain message for each refusal.
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter
    if not can_act(participant.character_sheet):
        msg = "Cannot strike: character is dead or incapacitated."
        raise ValueError(msg)
    if encounter.status != RoundStatus.DECLARING:
        msg = (
            f"Cannot strike: encounter status is "
            f"'{encounter.get_status_display()}', expected 'Declaring'."
        )
        raise ValueError(msg)
    if opponent.encounter_id != encounter.pk or opponent.status != OpponentStatus.ACTIVE:
        msg = "Cannot strike: that opponent is not fighting in this encounter."
        raise ValueError(msg)

    character = participant.character_sheet.character
    weapon = _declared_weapon(character, item_instance, thrown=thrown)
    if strike_check_type(weapon) is None:
        msg = f"Cannot strike with {weapon.name}: {weapon.check_type_name} is not set up yet."
        raise ValueError(msg)
    if not strike_reaches(character, weapon, opponent):
        msg = f"Cannot strike: {opponent.name} is out of reach of your {weapon.name}."
        raise ValueError(msg)
    if technique is not None:
        _validate_enchantment(participant, technique)

    action, _created = upsert_round_action(
        participant,
        encounter.round_number,
        defaults={
            "focused_action": technique,
            "focused_category": ActionCategory.PHYSICAL,
            "effort_level": EffortLevel.MEDIUM,
            "focused_opponent_target": opponent,
            "focused_ally_target": None,
            "volatile_object_target": None,  # a Strike at a thing is replaced (#5350)
            "maneuver": CombatManeuver.STRIKE,
            "rally_target": None,  # a whole-round maneuver drops the Rally (#3771)
            "rally_resonance": None,
            "item_instance": item_instance,
            "strike_thrown": weapon.thrown,
            "confirm_soulfray_risk": confirm_soulfray_risk if technique is not None else False,
            "physical_passive": None,
            "social_passive": None,
            "mental_passive": None,
            "combo_upgrade": None,
            "cast_resonance": None,  # a re-declaration drops the last cast's resonance (#5231)
            "is_ready": False,
        },
    )
    return action


def declare_strike_thing(
    participant: CombatParticipant,
    thing: ObjectDB,  # noqa: OBJECTDB_PARAM - any object can be struck: a door, a wall, a vase
    item_instance: ItemInstance | None = None,
    *,
    thrown: bool = False,
) -> CombatRoundAction:
    """Declare a Strike at ``thing`` in the fight's room with ``item_instance`` (None: bare
    hands), the round's one action (#5350).

    A thing makes no defense roll, so the round makes the impact roll alone against its
    toughness (``strike_thing``). The thing must be one the room offers to strike
    (``things_to_strike``): any object but a person that has not broken.

    Raises ValueError with a plain message for each refusal.
    """
    from world.combat.services.thing_damage import things_to_strike  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter
    if not can_act(participant.character_sheet):
        msg = "Cannot strike: character is dead or incapacitated."
        raise ValueError(msg)
    if encounter.status != RoundStatus.DECLARING:
        msg = (
            f"Cannot strike: encounter status is "
            f"'{encounter.get_status_display()}', expected 'Declaring'."
        )
        raise ValueError(msg)
    room = encounter.room
    if room is None or all(each.pk != thing.pk for each in things_to_strike(room)):
        msg = f"Cannot strike: {thing.key} cannot be struck here."
        raise ValueError(msg)
    character = participant.character_sheet.character
    weapon = _declared_weapon(character, item_instance, thrown=thrown)
    if strike_check_type(weapon) is None:
        msg = f"Cannot strike with {weapon.name}: {weapon.check_type_name} is not set up yet."
        raise ValueError(msg)
    if not strike_reaches_object(character, weapon, thing):
        msg = f"Cannot strike: {thing.key} is out of reach of your {weapon.name}."
        raise ValueError(msg)

    action, _created = upsert_round_action(
        participant,
        encounter.round_number,
        defaults={
            "focused_action": None,
            "focused_category": ActionCategory.PHYSICAL,
            "effort_level": EffortLevel.MEDIUM,
            "focused_opponent_target": None,
            "focused_ally_target": None,
            "volatile_object_target": thing,
            "maneuver": CombatManeuver.STRIKE,
            "rally_target": None,
            "rally_resonance": None,
            "item_instance": item_instance,
            "strike_thrown": weapon.thrown,
            "confirm_soulfray_risk": False,
            "physical_passive": None,
            "social_passive": None,
            "mental_passive": None,
            "combo_upgrade": None,
            "cast_resonance": None,
            "is_ready": False,
        },
    )
    return action


def _declared_weapon(
    character: Character, item_instance: ItemInstance | None, *, thrown: bool
) -> StrikeWeapon:
    """The Strike option a declaration names, or a ValueError naming why there is none."""
    if item_instance is None:
        if thrown:
            msg = "Cannot strike: bare hands cannot be thrown."
            raise ValueError(msg)
        return bare_hands()
    options = [
        option
        for option in strike_weapon_options(character)
        if option.item_instance is not None and option.item_instance.pk == item_instance.pk
    ]
    if not options:
        msg = "Cannot strike: you have no such weapon equipped."
        raise ValueError(msg)
    weapon = next((option for option in options if option.thrown == thrown), None)
    if weapon is None:
        msg = f"Cannot throw your {item_instance.display_name}: it is not made for throwing."
        raise ValueError(msg)
    return weapon


def _validate_enchantment(participant: CombatParticipant, technique: Technique) -> None:
    """Refuse a technique that cannot be cast into this character's Strike (#5026): one she
    does not know, one that is not a weapon technique, or one not set up for combat. Anima
    is never checked: an overspend goes to soulfray when the Strike resolves."""
    from world.magic.models import CharacterTechnique  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

    sheet = participant.character_sheet
    if not CharacterTechnique.objects.filter(character=sheet, technique=technique).exists():
        msg = "Cannot strike: you do not know that technique."
        raise ValueError(msg)
    if not technique.enchants_strike:
        msg = f"Cannot strike: {technique.name} does not enchant a weapon. Cast it on its own."
        raise ValueError(msg)
    if (
        technique.action_template_id is None
        or resolve_cast_check(sheet.character, technique) is None
    ):
        msg = f"Cannot strike: {technique.name} cannot be used in combat."
        raise ValueError(msg)


# ---------------------------------------------------------------------------
# Resolving
# ---------------------------------------------------------------------------


def _stat_label(check_type: CheckType, stat_override: str | int | None) -> str:
    """The stat a strike roll used, as a player reads it."""
    from world.traits.models import TraitType  # noqa: PLC0415

    if isinstance(stat_override, str):
        return stat_override.capitalize()
    if isinstance(stat_override, int):
        return "Strength and Agility"
    stat = next(
        (
            leg.trait.name
            for leg in check_type.traits.select_related("trait")
            if leg.trait.trait_type == TraitType.STAT
        ),
        None,
    )
    return stat.capitalize() if stat else "no stat"


def _strike_modifier_points(
    participant: CombatParticipant, weapon: StrikeWeapon, target_soak: int
) -> int:
    """The points the striker's damage modifiers add to a Strike's weapon part (#5424).

    "Strike: base damage" modifiers (a vow's stat scaling, a perk's damage rows) add to every
    landed Strike; bare hands add the modifiers scoped to bare hands, and a weapon the
    covenant-role weapon-damage bonus left as flat points. The result becomes one level in the
    damage level. ``target_soak`` is the soak of the opponent hit (``target_soak_of``): a
    damage modifier with the target's soak input reads it (#4892).
    """
    from world.combat.services.equipment.equipped_weapon import (  # noqa: PLC0415
        weapon_damage_bonus_points,
    )
    from world.mechanics.constants import ManeuverEffectKey  # noqa: PLC0415
    from world.mechanics.derived_amounts import DerivedInputs  # noqa: PLC0415
    from world.mechanics.effect_targets import effect_modifier_total  # noqa: PLC0415

    sheet = participant.character_sheet
    inputs = DerivedInputs(target_soak=target_soak)
    points = effect_modifier_total(sheet, ManeuverEffectKey.STRIKE_BASE_DAMAGE, inputs=inputs)
    if weapon.item_instance is None:
        # Only modifiers scoped to bare hands themselves: a broad damage modifier is
        # counted once, through "Strike: base damage" above.
        return points + effect_modifier_total(
            sheet, ManeuverEffectKey.STRIKE_BARE_HANDS_DAMAGE, kind_wide=False, inputs=inputs
        )
    return points + weapon_damage_bonus_points(sheet)


def thrown_share(sheet: CharacterSheet | None) -> int:
    """The percent of its own damage a thrown weapon deals (#5026): the catalog's "Strike:
    thrown damage" with its modifiers. A damage modifier never adds to it (its own kind)."""
    from world.mechanics.constants import ManeuverEffectKey  # noqa: PLC0415
    from world.mechanics.effect_targets import effect_value  # noqa: PLC0415

    return effect_value(sheet, ManeuverEffectKey.STRIKE_THROWN_DAMAGE)


def _skill_rating(participant: CombatParticipant, check_type: CheckType) -> int | None:
    """The striker's rating in the skill ``check_type`` weights, now; None with no skill.

    Stored with each roll so the breakdown shows what was rolled, not a later rating.
    """
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415

    skill, _stats = strike_check_traits({check_type.pk})[check_type.pk]
    if skill is None:
        return None
    return (
        CharacterTraitValue.objects.filter(character=participant.character_sheet, trait__name=skill)
        .values_list("value", flat=True)
        .first()
    )


def _roll_hit(
    participant: CombatParticipant,
    action: CombatRoundAction,
    check_type: CheckType,
    style_fit: StyleFit,
    enchantment: StrikeEnchantment | None = None,
) -> tuple[CheckResult, ModifierBreakdown, CombatTechniqueResolver, OffenseInputs]:
    """The hit roll through the shared attack-roll seam, with its modifiers, the resolver
    that rolled it and what it was rolled with (the impact roll reuses both, #5424).

    ``style_fit`` is the striker's combat style for this weapon (#4884): its hit stat
    replaces the weapon's, and its skill adds while it fits. ``enchantment`` is a
    technique cast into the Strike (#5026): its to-hit line is the one labelled line it
    adds to hit, and its technique roll, not this one, is the attack roll a perk scoped to
    attack rolls boosts (#5092) and the one a pull and the vow's attack bonus count on.
    """
    extra = (enchantment.to_hit_contribution,) if enchantment and enchantment.to_hit else ()
    from world.checks.constants import LevelTarget  # noqa: PLC0415
    from world.combat.pull_helpers import strike_pull_bonus  # noqa: PLC0415
    from world.combat.services.techniques.technique_resolver import (  # noqa: PLC0415
        CombatTechniqueResolver,
    )
    from world.mechanics.level_terms import covenant_roll_points  # noqa: PLC0415

    # The vow's attack bonus and the round's pulls boost each attack once (ADR-5092, ADR-5424-B): an
    # enchanted Strike's technique roll is the attack that takes them, and its grade sets the
    # Strike's to-hit, so its hit roll takes neither as well (#5424).
    if enchantment is None:
        boost_points = strike_pull_bonus(participant, check_type=check_type) + covenant_roll_points(
            participant.character_sheet, target=LevelTarget.ATTACK
        )
    else:
        boost_points = 0
    resolver = CombatTechniqueResolver(
        participant=participant,
        action=action,
        pull_flat_bonus=boost_points,
        fatigue_category=ActionCategory.PHYSICAL,
        offense_check_type=check_type,
        offense_check_fn=None,
        strike_weapon=_weapon_of(action),
        style_fit=style_fit,
        extra_hit_contributions=extra,
        enchanted_hit=enchantment is not None,
    )
    result, inputs = resolver.attack_with_inputs()
    return result, inputs.breakdown, resolver, inputs


def hit_quality(success_level: int | None) -> str:
    """The word for how well a landed Strike hit (``STRIKE_HIT_QUALITY``)."""
    level = success_level or 0
    word = STRIKE_HIT_QUALITY[0][1]
    for threshold, name in STRIKE_HIT_QUALITY:
        if level >= threshold:
            word = name
    return word


def hit_result_line(success_level: int | None, *, missed: bool) -> str:
    """The hit roll's result line: "Miss", or "Hit, <quality>"."""
    return "Miss" if missed else f"Hit, {hit_quality(success_level)}"


def strike_narration(  # noqa: PLR0913 - one narration line, its parts
    *,
    actor: str,
    target: str,
    weapon: StrikeWeapon,
    success_level: int | None,
    damage: int | None,
    defeated: bool = False,
    second_person: bool = False,
    enchantment: str = "",
    parts: str = "",
) -> str:
    """The line a Strike is told in: second person for the striker, third for the room.

    ``damage`` None is a miss. "You strike Bandit with your rapier. A good hit: 11 damage."
    and "Hobb strikes Bandit with a rapier. A good hit: 11 damage." Bare hands and a
    natural weapon take no article: "Hobb strikes Bandit with Talons."

    A throw (#5026) reads "throws": "You throw your dagger at Bandit. A fair hit: 4 damage.
    The dagger is back in your hand." ``enchantment`` names the technique cast into the
    Strike ("wreathed in Wreathe the blade"); ``parts`` lists the damage by type when there
    is more than one ("3 physical, 7 fire").
    """
    from core.text import with_indefinite_article  # noqa: PLC0415

    subject, verb, with_weapon = _strike_subject(actor, weapon, second_person)
    if enchantment:
        with_weapon = f"{with_weapon}, enchanted with {enchantment},"
    back = ""
    if weapon.thrown:
        owner = "your" if second_person else "their"
        back = f" The {weapon.name} is back in {owner} hand."
    if weapon.thrown:
        head = f"{subject} {verb} {with_weapon} at {target}".rstrip(",")
        if damage is None:
            return f"{head} and {'miss' if second_person else 'misses'}.{back}"
    else:
        if damage is None:
            miss = "miss" if second_person else "misses"
            return f"{subject} {verb} at {target} {with_weapon.rstrip(',')} and {miss}."
        head = f"{subject} {verb} {target} {with_weapon}".rstrip(",")
    tail = ", defeating them" if defeated else ""
    quality = with_indefinite_article(hit_quality(success_level))
    split = f" ({parts})" if parts else ""
    return f"{head}. {quality[0].upper()}{quality[1:]} hit: {damage} damage{split}{tail}.{back}"


def _strike_subject(actor: str, weapon: StrikeWeapon, second_person: bool) -> tuple[str, str, str]:
    """Choose subject, verb and weapon phrase for the narration's audience."""
    from core.text import with_indefinite_article  # noqa: PLC0415

    if second_person:
        verb = "throw" if weapon.thrown else "strike"
        phrase = f"your {weapon.name}" if weapon.thrown else f"with your {weapon.name}"
        return "You", verb, phrase
    verb = "throws" if weapon.thrown else "strikes"
    article_name = (
        weapon.name
        if weapon.item_instance is None or is_natural_weapon(weapon.item_instance)
        else with_indefinite_article(weapon.name)
    )
    return actor, verb, article_name if weapon.thrown else f"with {article_name}"


@dataclass
class StrikeLanding:
    """What a Strike's rolls came to (#4858, #5026): the hit roll, every roll row to record
    in order, and each damage part dealt (the weapon's, then the enchantment's by type)."""

    hit: CheckResult
    rolls: list[StrikeRoll] = field(default_factory=list)
    damage_results: list[OpponentDamageResult] = field(default_factory=list)
    part_labels: list[str] = field(default_factory=list)
    #: What the blow cost the striker against a tougher target (#5350): health taken by a bare
    #: hand, wear taken by a weapon. Both 0 for a strike made with a technique.
    recoil: int = 0
    weapon_wear: int = 0

    @property
    def landed(self) -> bool:
        return bool(self.damage_results)

    @property
    def damage_dealt(self) -> int | None:
        """All parts together; None on a miss."""
        if not self.damage_results:
            return None
        return sum(result.damage_dealt for result in self.damage_results)

    @property
    def defeated(self) -> bool:
        return any(result.defeated for result in self.damage_results)

    @property
    def parts_text(self) -> str:
        """ "3 physical, 7 fire": each part as dealt, when more than one dealt damage.

        A part that dealt nothing is left out (bare hands have no size, so beside an enchantment
        their part takes no slice), and so is the split when a single part is left.
        """
        dealt = [
            f"{result.damage_dealt} {label}"
            for result, label in zip(self.damage_results, self.part_labels, strict=True)
            if result.damage_dealt > 0
        ]
        if len(dealt) < 2:  # noqa: PLR2004 - one part needs no split
            return ""
        return ", ".join(dealt)


def _broadcast_strike(  # noqa: PLR0913 - one narration, its parts
    participant: CombatParticipant,
    action: CombatRoundAction,
    weapon: StrikeWeapon,
    target: CombatOpponent,
    landing: StrikeLanding,
    enchantment: str = "",
) -> None:
    """Record the Strike's interaction and its rolls, narrate it to the room in the
    third person, and tell the striker in the second person (telnet hears that line
    instead of the room's)."""
    from world.checks.services import record_consequence_outcome  # noqa: PLC0415
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        create_action_interaction,
        link_round_action,
        render_action_declaration_label,
    )
    from world.mechanics.reactions import tell_recorded_rolls_to_non_web  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        non_web_sessions,
        push_interaction,
    )
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = participant.character_sheet
    character = sheet.character
    interaction = create_action_interaction(
        participant=participant,
        round_number=action.round_number,
        summary_label=render_action_declaration_label(action),
    )
    if interaction is not None:
        link_round_action(action, interaction)
        for check_type, breakdown, summary, skill_rating, snapshot, kind, result in landing.rolls:
            record_consequence_outcome(
                sheet,
                check_type,
                None,
                None,
                breakdown,
                combat_interaction=interaction,
                summary=summary[:255],
                skill_rating=skill_rating,
                snapshot=snapshot,
                combat_round=action.round_number,
                combat_roll_kind=kind,
                check_result=result,
            )
        push_interaction(interaction)
        # Telnet reads each roll's line now, ahead of the narration below.
        tell_recorded_rolls_to_non_web(
            interaction, location=participant.encounter.room, immediate=True
        )

    narrate = partial(
        strike_narration,
        actor=active_persona_for_sheet(sheet).name,
        target=target.name,
        weapon=weapon,
        success_level=landing.hit.success_level,
        damage=landing.damage_dealt,
        defeated=landing.defeated,
        enchantment=enchantment,
        parts=landing.parts_text,
    )
    broadcast_action_outcome(
        encounter=participant.encounter,
        narration=narrate(),
        telnet_exclude=(character,),
    )
    # The striker's own line goes out right after the room's, synchronously, so it lands
    # in the round's order (before the aftermath digest). A room-less encounter tells
    # nobody, as a technique outcome there does, so the striker hears nothing either.
    if participant.encounter.room is None:
        return
    sessions = non_web_sessions(character)
    if sessions:
        character.msg(
            narrate(second_person=True) + recoil_note(landing.recoil, landing.weapon_wear, weapon),
            session=sessions,
        )


def recoil_note(recoil: int, weapon_wear: int, weapon: StrikeWeapon) -> str:
    """The sentence a striker hears when her blow cost her: a bare hand's recoil or a weapon's
    wear. Empty when it cost nothing."""
    if recoil:
        return " The blow hurts you."
    if weapon_wear:
        return f" Your {weapon.name} is worn by it."
    return ""


def _damage_type_word(damage_type: DamageType | None) -> str:
    """ "physical", "fire": a damage part's type as the damage row names it."""
    return damage_type.name.lower() if damage_type is not None else "physical"


def land_strike(  # noqa: PLR0913 - the Strike's parts and its enchantment
    participant: CombatParticipant,
    action: CombatRoundAction,
    target: CombatOpponent,
    weapon: StrikeWeapon,
    check_type: CheckType,
    enchantment: StrikeEnchantment | None = None,
) -> StrikeLanding:
    """The hit roll, then on a hit the impact roll and each damage part (#4858, #5026, #5424).

    The impact roll is one roll against the target's toughness averaged across the parts'
    damage types, each weighted by the slice of the hit its size earns (``hit_toughness``).

    ``enchantment`` is a technique cast into the Strike, already rolled: its roll's row
    comes first, its to-hit line joins the hit roll as one labelled contribution, and on a
    hit its typed parts land after the weapon's part. The weapon's part and the typed parts share
    one damage level and each takes the slice its own size earns, read at the same impact roll
    and mitigated by the toughness to its own type. A part is not applied once the weapon's
    part has defeated the target. The Strike's impact roll never scales a typed part's level;
    the technique roll never scales the weapon's.
    """
    from world.checks.types import ModifierBreakdown as _Breakdown  # noqa: PLC0415
    from world.combat.services.damage_level import (  # noqa: PLC0415
        DamageGatherer,
        ImpactRoll,
        fire_crit_pool,
        hit_toughness,
    )
    from world.combat.services.declarations.enchanted_strike import WeaponPierce  # noqa: PLC0415
    from world.combat.services.techniques.intensity import (  # noqa: PLC0415
        is_miss,
        record_miss_intensity,
    )
    from world.conditions.services import (  # noqa: PLC0415
        resolved_damage_type,
    )

    sheet = participant.character_sheet
    character = sheet.character
    style_fit = strike_style_fit(character, weapon)
    rating = _skill_rating(participant, check_type)
    snapshot = _roll_snapshot(weapon, check_type, style_fit, participant)
    hit, hit_breakdown, resolver, inputs = _roll_hit(
        participant, action, check_type, style_fit, enchantment
    )
    missed = is_miss(hit.success_level)
    landing = StrikeLanding(hit=hit)
    if enchantment is not None:
        landing.rolls.append(enchantment.roll_row())
    landing.rolls.append(
        (
            check_type,
            hit_breakdown,
            hit_result_line(hit.success_level, missed=missed),
            rating,
            snapshot,
            CombatRollKind.HIT,
            hit,
        )
    )
    if missed:
        record_miss_intensity(participant)
        return landing

    weapon_type = resolved_damage_type(
        weapon.item_instance.effective_weapon_damage_type
        if weapon.item_instance is not None
        else None
    )
    gatherer = DamageGatherer.build(
        sheet,
        _strike_level_context(participant, check_type, enchantment),
        check_type=check_type,
        stat_override=inputs.stat_override,
        extra_traits=inputs.offense_traits,
    )
    # An enchantment's weapon-using profiles carry their controls to the weapon's part, as a
    # cast's weapon part carries its profile's (#5424).
    pierce = enchantment.weapon_pierce() if enchantment is not None else WeaponPierce()
    weapon_level, plans, typed_levels = _strike_levels(
        participant, weapon, target, weapon_type, gatherer, enchantment
    )
    # One impact roll for the hit, against the toughness of every part's type weighted by the
    # slice of the hit it takes (the weapon's part first, then the enchantment's).
    impact_roll = resolver.impact_roll_against(
        inputs,
        hit,
        hit_toughness(
            target,
            [
                (weapon_level, weapon_type),
                *zip(typed_levels, (p.damage_type for p in plans), strict=True),
            ],
            encounter=participant.encounter,
        ),
    )
    impact = ImpactRoll.of(impact_roll)
    dealt, weapon_ratio = _weapon_blow(
        participant, weapon_level, impact, target, weapon_type, pierce
    )
    typed_parts = (
        enchantment.typed_parts(plans, typed_levels, target, impact) if enchantment else []
    )
    # An untyped weapon profile's damage joins the weapon's (#5026 Decision 14).
    dealt += sum(part.amount for part in typed_parts if part.damage_type is None)
    weapon_result = _svc.apply_damage_to_opponent(
        target,
        dealt,
        damage_type=weapon_type,
        source_sheet=sheet,
        bypass_wards=pierce.bypasses_wards,
        mitigation_ratio=weapon_ratio,
    )
    landing.damage_results.append(weapon_result)
    landing.part_labels.append(_damage_type_word(weapon_type))
    _apply_typed_parts(landing, sheet, target, typed_parts)
    if hit.success_level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL:
        if weapon.item_instance is not None:
            fire_crit_pool(sheet, weapon.item_instance.template.crit_pool, target)
        if enchantment is not None:
            fire_crit_pool(sheet, enchantment.technique.crit_pool, target)
    if weapon.item_instance is not None:
        from world.items.services.durability import decrement_item_durability  # noqa: PLC0415

        decrement_item_durability(item_instance=weapon.item_instance)
    if enchantment is None:
        # A mundane blow at something tougher than the striker costs her, as one at a thing does;
        # a magically enhanced strike never does (#5350).
        from world.combat.services.damage_level import toughness_level  # noqa: PLC0415
        from world.combat.services.thing_damage import strike_cost  # noqa: PLC0415

        landing.recoil, landing.weapon_wear = strike_cost(
            sheet,
            weapon.item_instance,
            toughness_level(target, damage_type=weapon_type, encounter=participant.encounter),
            None,  # the recoil is untyped, as a blow at a thing's is
        )
    landing.rolls.append(
        (
            check_type,
            _Breakdown(),
            _damage_summary(landing),
            rating,
            snapshot,
            CombatRollKind.DAMAGE,
            impact_roll,
        )
    )
    return landing


def _apply_typed_parts(
    landing: StrikeLanding,
    sheet: CharacterSheet,
    target: CombatOpponent,
    typed_parts: Sequence[TypedPart],
) -> None:
    """Apply each typed part of an enchanted Strike to ``target``, recording its damage result.

    A part with no damage type (its damage already joined the weapon's) or no amount is
    skipped, and the parts stop landing once the target is no longer active.
    """
    for part in typed_parts:
        if part.damage_type is None or part.amount <= 0:
            continue
        target.refresh_from_db()
        if target.status != OpponentStatus.ACTIVE:
            break
        landing.damage_results.append(
            _svc.apply_damage_to_opponent(
                target,
                part.amount,
                damage_type=part.damage_type,
                source_sheet=sheet,
                execute_missing_health_multiplier=part.profile.execute_missing_health_multiplier,
                bypass_wards=part.profile.bypasses_wards,
                mitigation_ratio=part.mitigation_ratio,
            )
        )
        landing.part_labels.append(_damage_type_word(part.damage_type))


def _strike_level_context(
    participant: CombatParticipant,
    check_type: CheckType,
    enchantment: StrikeEnchantment | None,
) -> LevelTermContext:
    """What the Strike's boosts are read in. A technique cast into it adds what made that cast
    stronger: its power ledger, and the resonance it is worked in with the threads she pulled,
    which kindling reads (#5671)."""
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.mechanics.level_terms import LevelTermContext  # noqa: PLC0415

    cast = None if enchantment is None else enchantment.resolver
    return LevelTermContext(
        encounter=participant.encounter,
        pull_use=strike_pull_use(participant, check_type=check_type),
        situation_ctx=CombatRoundContext(participant),
        cast_resonance=None if cast is None else cast.cast_resonance,
        pulled_threads=() if cast is None else cast.pulled_threads(),
        power_ledger=None if enchantment is None else enchantment.power_ledger,
    )


def _strike_levels(  # noqa: PLR0913 - the Strike's parts and what shapes them
    participant: CombatParticipant,
    weapon: StrikeWeapon,
    target: CombatOpponent,
    weapon_type: DamageType | None,
    gatherer: DamageGatherer,
    enchantment: StrikeEnchantment | None,
) -> tuple[DamageLevel, list[PartPlan], list[DamageLevel]]:
    """The damage level of the Strike's weapon part, and the enchantment's typed parts (their
    plans and their levels). The parts share one damage level: the base, the boosts and the
    size of every part count once, and each part takes the slice its own size earns (#5424)."""
    from world.combat.services.damage.soak import target_soak_of  # noqa: PLC0415

    weapon_part = gatherer.part(
        weapon=weapon.item_instance,
        weapon_percent=thrown_share(participant.character_sheet) if weapon.thrown else 100,
        modifier_points=_strike_modifier_points(
            participant, weapon, target_soak_of(target, weapon_type)
        ),
    )
    plans = enchantment.typed_plans(target, weapon_type, gatherer) if enchantment else []
    weapon_level, *typed_levels = gatherer.levels([weapon_part, *(plan.part for plan in plans)])
    return weapon_level, plans, typed_levels


def _weapon_blow(  # noqa: PLR0913 - the weapon's level, the roll, the target and what pierces
    participant: CombatParticipant,
    level: DamageLevel,
    impact: ImpactRoll,
    target: CombatOpponent,
    weapon_type: DamageType | None,
    pierce: WeaponPierce,
) -> tuple[int, Decimal]:
    """What the Strike's weapon part deals to ``target``, and how much larger it was before the
    target's toughness mitigated it (what a reflect hands back, #5424)."""
    from world.combat.services.damage_level import (  # noqa: PLC0415
        resistance_shift_levels,
        resolve_impact,
        toughness_level,
    )
    from world.conditions.services import scaled_outgoing_damage  # noqa: PLC0415

    result = resolve_impact(
        level,
        impact=impact,
        toughness=toughness_level(target, damage_type=weapon_type, encounter=participant.encounter)
        - resistance_shift_levels(pierce.resistance_shift, target),
        ignores_toughness=pierce.ignores_toughness,
    )
    dealt = scaled_outgoing_damage(
        participant.character_sheet.character, result.damage, weapon_type
    )
    return dealt, result.unmitigated_ratio


def _damage_summary(landing: StrikeLanding) -> str:
    """ "11 damage", or "10 damage: 3 physical, 7 fire" when the Strike dealt parts."""
    total = f"{landing.damage_dealt} damage"
    parts = landing.parts_text
    return f"{total}: {parts}" if parts else total


def _resolve_strike(participant: CombatParticipant, action: CombatRoundAction) -> ActionOutcome:
    """Resolve a declared Strike: the hit roll, then the damage roll if it lands.

    Each roll is recorded with its result line as the summary ("Hit, good", "Miss",
    "11 damage"); ``strike_roll_breakdowns`` lays the rows out at read time. A technique
    cast into the Strike (#5026) resolves it inside its cast (``resolve_enchanted_strike``).
    """
    outcome = ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label=str(participant))
    outcome.participant_id = participant.pk
    if action.volatile_object_target_id is not None:
        _resolve_strike_thing(participant, action)
        return outcome
    target = action.focused_opponent_target
    if target is None:
        return outcome
    target.refresh_from_db()
    if target.status != OpponentStatus.ACTIVE:
        return outcome

    character = participant.character_sheet.character
    weapon = _weapon_of(action)
    check_type = strike_check_type(weapon)
    if check_type is None:
        message = f"Your strike falters: {weapon.check_type_name} is not set up yet."
        transaction.on_commit(lambda: character.msg(message))
        return outcome
    if not strike_reaches(character, weapon, target):
        from world.combat.services.techniques.pc_action import (  # noqa: PLC0415
            _broadcast_fizzle_no_one_in_reach,
        )

        _broadcast_fizzle_no_one_in_reach(participant, action)
        return outcome

    if action.focused_action is not None:
        from world.combat.services.declarations.enchanted_strike import (  # noqa: PLC0415
            resolve_enchanted_strike,
        )

        return resolve_enchanted_strike(participant, action, outcome, weapon, check_type)

    landing = land_strike(participant, action, target, weapon, check_type)
    finish_strike(participant, action, outcome, weapon, target, landing)
    return outcome


def _resolve_strike_thing(participant: CombatParticipant, action: CombatRoundAction) -> None:
    """Resolve a Strike declared at a thing: its damage into the thing's pool, the recoil to
    the striker, and the narration (#5350). A thing that broke in the meantime, or a strike
    that is not set up, is skipped."""
    from world.combat.interaction_services import (  # noqa: PLC0415
        broadcast_action_outcome,
        create_action_interaction,
        link_round_action,
        render_action_declaration_label,
    )
    from world.combat.services.thing_damage import (  # noqa: PLC0415
        StrikeNotSetUp,
        strike_thing,
    )
    from world.fatigue.services import apply_fatigue  # noqa: PLC0415
    from world.mechanics.models import ObjectDamage  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        non_web_sessions,
        push_interaction,
    )
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    thing = action.volatile_object_target
    sheet = participant.character_sheet
    character = sheet.character
    weapon = _weapon_of(action)
    if (
        thing is None
        or ObjectDamage.objects.filter(objectdb=thing, broken_at__isnull=False).exists()
    ):
        return
    try:
        struck = strike_thing(sheet, thing, weapon=weapon.item_instance, technique=None, scene=None)
    except StrikeNotSetUp:
        return
    apply_fatigue(sheet, ActionCategory.PHYSICAL, 0, action.effort_level)

    interaction = create_action_interaction(
        participant=participant,
        round_number=action.round_number,
        summary_label=render_action_declaration_label(action),
    )
    if interaction is not None:
        link_round_action(action, interaction)
        push_interaction(interaction)

    verb = ("break", "breaks") if struck.broken else ("batter", "batters")
    ending = "!" if struck.broken else "."
    hurt = recoil_note(struck.recoil, struck.weapon_wear, weapon)
    actor_name = active_persona_for_sheet(sheet).name
    broadcast_action_outcome(
        encounter=participant.encounter,
        narration=f"{actor_name} {verb[1]} {thing.key}{ending}",
        telnet_exclude=(character,),
    )
    if participant.encounter.room is None:
        return
    sessions = non_web_sessions(character)
    if sessions:
        character.msg(f"You {verb[0]} {thing.key}{ending}{hurt}", session=sessions)


def finish_strike(  # noqa: PLR0913 - the resolved Strike's parts
    participant: CombatParticipant,
    action: CombatRoundAction,
    outcome: ActionOutcome,
    weapon: StrikeWeapon,
    target: CombatOpponent,
    landing: StrikeLanding,
    *,
    enchantment: str = "",
) -> None:
    """What every resolved Strike does once, after all its damage (#4858, #5026): its
    allegiance breaks, fatigue, record and narration, and an NPC's regard on a defeat.

    The Strike's own fatigue is counted here once; a technique cast into it accrues its
    cast fatigue inside its cast (``use_technique``), never a second time here."""
    from world.combat.services.boss.break_bar_contributions import (  # noqa: PLC0415
        is_critical_hit,
    )
    from world.combat.services.techniques.allegiance_break import (  # noqa: PLC0415
        _attempt_allegiance_breaks_for_action,
    )
    from world.combat.services.techniques.kindled_deed import award_for_strike  # noqa: PLC0415
    from world.combat.services.techniques.npc_regard import (  # noqa: PLC0415
        _maybe_record_npc_regard_on_defeat,
    )
    from world.fatigue.services import apply_fatigue  # noqa: PLC0415

    outcome.damage_results.extend(landing.damage_results)
    if is_critical_hit(landing.hit.success_level):
        # A critical hit on a boss feeds its break bar, as a critical cast does (#5424).
        outcome.crit_opponent_id = target.pk
    award_for_strike(participant, action, landing.hit)
    _attempt_allegiance_breaks_for_action(participant, outcome)
    apply_fatigue(participant.character_sheet, ActionCategory.PHYSICAL, 0, action.effort_level)
    _broadcast_strike(participant, action, weapon, target, landing, enchantment)
    _maybe_record_npc_regard_on_defeat(participant, action, target, outcome)


# ---------------------------------------------------------------------------
# Reading a Strike's rolls back (#4858)
# ---------------------------------------------------------------------------


def _gear_kind_words(weapon: StrikeWeapon) -> str:
    """ "one-handed melee", "thrown", "bare hands": the weapon's kind as a row reads it."""
    if weapon.is_bare_hands:
        return "bare hands"
    return GearArchetype(weapon.gear_archetype).label.lower()


def _weapon_label(weapon: StrikeWeapon) -> str:
    """ "Rapier, fine quality", "Dagger, thrown", "Bare hands": the weapon as the damage row
    names it."""
    if weapon.item_instance is None:
        return "Bare hands"
    tier = weapon.item_instance.quality_tier
    label = f"{weapon.name}, {tier.name.lower()} quality" if tier is not None else weapon.name
    return f"{label}, thrown" if weapon.thrown else label


def _style_skill_rating(participant: CombatParticipant, style_fit: StyleFit) -> int | None:
    """The striker's style skill rating now, when it counts on this roll; else None."""
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415

    if not style_fit.counts:
        return None
    return (
        CharacterTraitValue.objects.filter(
            character=participant.character_sheet, trait_id=style_fit.style.skill.pk
        )
        .values_list("value", flat=True)
        .first()
    ) or 0


def _roll_snapshot(
    weapon: StrikeWeapon,
    check_type: CheckType,
    style_fit: StyleFit,
    participant: CombatParticipant,
) -> RollSnapshot:
    """What the Strike's breakdown names, captured at roll time (#4858, #4884)."""
    from world.checks.types import RollSnapshot  # noqa: PLC0415

    hit_stat = style_fit.hit_stat_name
    override = hit_stat if hit_stat is not None else strike_stat(weapon)
    if override is not None:
        stats = [_stat_label(check_type, override)]
    else:
        stats = [
            stat.capitalize() for stat in strike_check_traits({check_type.pk})[check_type.pk][1]
        ]
    has_style_term = style_fit.has_skill_term
    return RollSnapshot(
        weapon_label=_weapon_label(weapon),
        weapon_kind=_gear_kind_words(weapon),
        stat_label=", ".join(stats),
        style_name=style_fit.style.name if has_style_term else "",
        style_skill_rating=_style_skill_rating(participant, style_fit),
        style_lapse_note=style_fit.lapse_note if has_style_term else "",
        stat_from_style=hit_stat is not None,
    )


def strike_check_traits(check_type_ids: set[int]) -> dict[int, tuple[str | None, list[str]]]:
    """Per check type: (its strike skill's name or None, its stats' names). One query.

    The breakdown names the skill a check type actually weights, never assuming it shares
    the check type's name; production's Ranged Attack weights no skill at all.
    """
    from world.checks.models import CheckTypeTrait  # noqa: PLC0415
    from world.traits.models import TraitType  # noqa: PLC0415

    traits: dict[int, tuple[str | None, list[str]]] = {pk: (None, []) for pk in check_type_ids}
    for leg in CheckTypeTrait.objects.filter(check_type_id__in=check_type_ids).select_related(
        "trait"
    ):
        skill, stats = traits[leg.check_type_id]
        if leg.trait.trait_type == TraitType.SKILL and skill is None:
            skill = leg.trait.name
        elif leg.trait.trait_type == TraitType.STAT:
            stats = [*stats, leg.trait.name]
        traits[leg.check_type_id] = (skill, stats)
    return traits


def strike_skill_names(check_type_names: set[str]) -> dict[str, str]:
    """Per strike check type name, what a player calls it: its strike skill, or the check
    type's own name when it weights no skill."""
    from world.checks.models import CheckType  # noqa: PLC0415

    by_name = {ct.pk: ct.name for ct in CheckType.objects.filter(name__in=check_type_names)}
    traits = strike_check_traits(set(by_name))
    names = {name: name for name in check_type_names}
    for pk, name in by_name.items():
        names[name] = traits[pk][0] or name
    return names


def strike_roll_breakdowns(outcomes: Sequence[ConsequenceOutcome]) -> dict[int, RollBreakdown]:
    """The rows of each Strike roll among ``outcomes``, keyed by outcome pk.

    A Strike records its hit roll (``CombatRollKind.HIT``) and then, if it landed, its
    damage roll (``DAMAGE``) on its interaction; an enchanted Strike records its technique
    roll (``TECHNIQUE``) first (#5026). Every row reads what the roll stored when
    it was made (the skill rating, the weapon and its kind, the stat), so a later change to
    the character or the weapon never rewrites the record. The skill row names the skill
    the check type weights, and is left out when it weights none. A hit that went on to a
    damage roll notes "then the damage roll". The roll's modifiers are the caller's to add
    (it knows which a viewer may see). Outcomes from anything but a Strike are left out.
    A fixed number of queries however many outcomes.
    """
    from world.checks.constants import CombatRollKind  # noqa: PLC0415
    from world.checks.outcome_models import ConsequenceOutcome  # noqa: PLC0415

    strike_kinds = (CombatRollKind.TECHNIQUE, CombatRollKind.HIT, CombatRollKind.DAMAGE)
    strike_outcomes = [o for o in outcomes if o.combat_roll_kind in strike_kinds]
    if not strike_outcomes:
        return {}
    # One Strike's rolls and its round action share their interaction's time. They are
    # read together by it, since an ephemeral scene's row is never stored or linked.
    hit_times = {
        o.combat_interaction_timestamp
        for o in strike_outcomes
        if o.combat_roll_kind == CombatRollKind.HIT and o.combat_interaction_timestamp
    }
    targets: dict[datetime, CombatOpponent | None] = {}
    went_on: set[datetime] = set()
    if hit_times:
        targets = {
            action.interaction_timestamp: action.focused_opponent_target
            for action in CombatRoundAction.objects.filter(
                interaction_timestamp__in=hit_times
            ).select_related("focused_opponent_target")
        }
        went_on = set(
            ConsequenceOutcome.objects.filter(
                combat_interaction_timestamp__in=hit_times,
                combat_roll_kind=CombatRollKind.DAMAGE,
            ).values_list("combat_interaction_timestamp", flat=True)
        )
    traits = strike_check_traits({o.check_type_id for o in strike_outcomes})
    # The technique cast into each enchanted Strike (#5026), by that time: what its
    # damage row names the typed parts after. One query, only when a damage row is shown.
    damage_times = {
        o.combat_interaction_timestamp
        for o in strike_outcomes
        if o.combat_roll_kind == CombatRollKind.DAMAGE and o.combat_interaction_timestamp
    }
    enchantments: dict[datetime, str] = {}
    if damage_times:
        enchantments = dict(
            ConsequenceOutcome.objects.filter(
                combat_interaction_timestamp__in=damage_times,
                combat_roll_kind=CombatRollKind.TECHNIQUE,
            ).values_list("combat_interaction_timestamp", "weapon_label")
        )

    breakdowns: dict[int, RollBreakdown] = {}
    for o in strike_outcomes:
        skill, _stats = traits[o.check_type_id]
        if o.combat_roll_kind == CombatRollKind.TECHNIQUE:
            breakdowns[o.pk] = _technique_roll_breakdown(o)
        elif o.combat_roll_kind == CombatRollKind.HIT:
            breakdowns[o.pk] = _hit_roll_breakdown(
                o,
                skill,
                targets.get(o.combat_interaction_timestamp),
                went_on_to_damage=o.combat_interaction_timestamp in went_on,
            )
        else:
            breakdowns[o.pk] = _damage_roll_breakdown(
                o, skill, enchantments.get(o.combat_interaction_timestamp) or ""
            )
    return breakdowns


def _technique_roll_breakdown(outcome: ConsequenceOutcome) -> RollBreakdown:
    """A technique cast into a Strike (#5026), as rows: its technique skill and the anima
    the attack cost, then what the roll added. It goes on to the hit roll either way."""
    from world.checks.types import RollBreakdown, RollLine  # noqa: PLC0415

    lines: list[RollLine] = []
    if outcome.stat_label:
        lines.append(RollLine(outcome.stat_label, _skill_value(outcome), "technique skill"))
    if outcome.against_label:
        lines.append(RollLine("Anima", outcome.against_label, "paid for this attack, hit or miss"))
    return RollBreakdown(
        heading=f"Technique roll: {outcome.weapon_label or ''}".strip(),
        lines=lines,
        result=outcome.summary,
        result_note="then the hit roll",
    )


def _skill_value(outcome: ConsequenceOutcome) -> str:
    """The skill rating the roll stored, as the row shows it ("" when none)."""
    return str(outcome.skill_rating) if outcome.skill_rating is not None else ""


def _hit_roll_breakdown(
    outcome: ConsequenceOutcome,
    skill: str | None,
    target: CombatOpponent | None,
    *,
    went_on_to_damage: bool,
) -> RollBreakdown:
    """A Strike's hit roll as rows: the strike skill, each stat, then the result."""
    from world.checks.types import RollBreakdown, RollLine  # noqa: PLC0415

    kind = outcome.weapon_kind or ""
    lines: list[RollLine] = []
    if skill is not None:
        lines.append(RollLine(skill, _skill_value(outcome), f"strike skill for {kind}".strip()))
    stat_detail = "the style's hit stat" if outcome.stat_from_style else f"stat for {kind}".strip()
    lines.extend(
        RollLine(stat, "", stat_detail) for stat in (outcome.stat_label or "").split(", ") if stat
    )
    style_line = style_roll_line(outcome)
    if style_line is not None:
        lines.append(style_line)
    heading = f"Hit roll against {target.name}'s defense" if target is not None else "Hit roll"
    return RollBreakdown(
        heading=heading,
        lines=lines,
        result=outcome.summary,
        result_note="then the damage roll" if went_on_to_damage else "",
    )


def style_roll_line(outcome: ConsequenceOutcome) -> RollLine | None:
    """The combat style's row on a recorded roll (#4884), or None with no style term.

    "The Daring Dance, 20, style skill" while it counted; struck through with its reason
    ("two-handed weapons are not this style's") when it lapsed.
    """
    from world.checks.types import RollLine  # noqa: PLC0415

    if not outcome.style_name:
        return None
    if outcome.style_lapse_note:
        return RollLine(outcome.style_name, "", outcome.style_lapse_note, lapsed=True)
    rating = outcome.style_skill_rating
    return RollLine(outcome.style_name, str(rating) if rating is not None else "", "style skill")


def _damage_roll_breakdown(
    outcome: ConsequenceOutcome, skill: str | None, enchantment: str = ""
) -> RollBreakdown:
    """A Strike's damage roll as rows: the weapon and its quality, the skill, then (an
    enchanted Strike, #5026) each typed part the technique added, then the result.

    The parts come from the result the roll stored ("12 damage: 5 physical, 7 fire"): the
    first is the weapon's, each later one the technique's. Each row names its type only, as
    dealt; the target's armor and resistance values never show.
    """
    from world.checks.types import RollBreakdown, RollLine  # noqa: PLC0415

    bare = outcome.weapon_kind == "bare hands"
    label = outcome.weapon_label or ""
    if bare:
        detail = "the weakest Unarmed weapon"
    elif label.endswith(", thrown"):
        detail = "weapon damage and quality, at the thrown share"
    else:
        detail = "weapon damage and quality"
    lines = [RollLine(label, "", detail)]
    if skill is not None:
        lines.append(RollLine(skill, _skill_value(outcome), "strike skill"))
    _total, _sep, parts = (outcome.summary or "").partition(": ")
    if enchantment and parts:
        for part in parts.split(", ")[1:]:
            _amount, _space, damage_type = part.partition(" ")
            lines.append(RollLine(f"{enchantment}, {damage_type}", "", "technique part"))
    return RollBreakdown(heading="Damage roll", lines=lines, result=outcome.summary)

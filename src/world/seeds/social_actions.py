"""Production seed for the social ActionTemplates + their consequence effects (#1697).

Until now the social ActionTemplates (Intimidate / Persuade / Deceive / Flirt / Perform / Entrance)
and their consequence pools existed only in test fixtures (``checks/factories.py`` /
``world/seeds/game_content``) — nothing seeded them authoritatively, so a successful flirt set
no relationship state in production. This is the authoritative, idempotent (plain-ORM) production
seed. It also attaches the **directed-allure write side**: a successful **Flirt** sets the target
**Attracted To** the actor (permanent) + **Very Attracted** (temporary) via the merged
``SET_RELATIONSHIP_CONDITION`` effect, so the actor's allure rides future social rolls against them.

Seduce + its +1-difficulty knob + the Smitten application on Seduce are layered on top (#1697).
Magnitudes/durations are PLACEHOLDER. Runs after the ``social`` (check) + ``social_relationships``
(allure target + Attracted/Very-Attracted conditions) clusters.
"""

from __future__ import annotations

from datetime import timedelta
import logging

logger = logging.getLogger(__name__)

_OUTCOME_PARTIAL_SUCCESS = "Partial Success"

# (key, template_name, check_type_name, target_type, icon, difficulty_tier_modifier,
# attempt_phrase).
# ``key`` is the coded action's registry key and is how the row is found again (#5381):
# the name is what a player reads, and staff may change it. Seduce reuses the Seduction
# check but rolls one tier harder than Flirt (#1697).
# ``attempt_phrase`` is PLACEHOLDER wording, the owner's to replace: how the action reads
# while its target has not answered, "<Actor> is trying to <phrase>." (#5381). It is
# written on a NEW row only; an existing row's phrase is staff's and is never changed
# here. The two area actions have no target and never wait, so they have none.
_SOCIAL_ACTION_TEMPLATES = [
    ("intimidate", "Intimidate", "Intimidation", "single", "skull", 0, "intimidate {target}"),
    # Taunt (#5328): one action for a scene and a fight. It rolls the same "Taunt" check the
    # fight designates on SocialManeuverConfig, so the seed cluster for it runs after the social
    # combat cluster that makes that check. A success leaves the designated Taunted condition,
    # laid by the scene resolver (world.scenes.taunt_resolver), not by a consequence effect.
    ("taunt", "Taunt", "Taunt", "single", "target", 0, "taunt {target}"),
    # Blackmail reuses the Intimidation check (coercion by threat), gated by the
    # `blackmail` consent category and resolved by the defender's plausibility band; on
    # success BlackmailAction mints Leverage founded on the pressed secret (#1680).
    ("blackmail", "Blackmail", "Intimidation", "single", "lock", 0, "blackmail {target}"),
    ("persuade", "Persuade", "Persuasion", "single", "handshake", 0, "persuade {target}"),
    # Boon (#2540): the structured social ask — a named payload (money / held item / vault
    # item / deed) riding the request, gated by the `boon` consent category; fulfillment
    # fires via the `boon` action resolver on a successful roll. Reuses the Persuasion
    # check.
    ("boon", "Boon", "Persuasion", "single", "gift", 0, "ask a boon of {target}"),
    # #2540 slice 3 — the ask flavors: sibling templates over the same Boon payload,
    # each rolling its own check type. "Manipulation"/"Seduction"/"Intimidation" are
    # specializations, not CheckTypes (see seeds/social_checks.py) — Con a Boon rolls
    # the "Con" CheckType (charm + Persuasion + Manipulation spec), which is the real
    # seeded name for that composition. Menace a Boon carries +1 like Seduce's
    # harder-than-Flirt precedent (Intimidate's own row stays 0 — Menace is the edgier
    # ask, not a mirror of Intimidate's modifier).
    ("boon_con", "Con a Boon", "Con", "single", "gift", 0, "talk {target} into a boon"),
    (
        "boon_charm",
        "Charm a Boon",
        "Seduction",
        "single",
        "gift",
        0,
        "charm a boon out of {target}",
    ),
    (
        "boon_menace",
        "Menace a Boon",
        "Intimidation",
        "single",
        "gift",
        1,
        "menace {target} into a boon",
    ),
    ("deceive", "Deceive", "Deceive", "single", "mask", 0, "deceive {target}"),
    ("flirt", "Flirt", "Seduction", "single", "heart", 0, "flirt with {target}"),
    # #2853 — the feeding skins; one tier harder like Seduce (PLACEHOLDER check reuse:
    # a dedicated predation check is a content follow-through on the spec issue).
    ("feed", "Feed", "Seduction", "single", "droplet", 1, "feed on {target}"),
    ("drain", "Drain", "Seduction", "single", "sparkles", 1, "drain {target}"),
    ("seduce", "Seduce", "Seduction", "single", "flame", 1, "seduce {target}"),
    # #2845 — talk a berserk ally down through force of personality and connection.
    # The removal effect itself is seeded by conditions.berserk_content (the
    # ActionEnhancement + RemoveConditionOnCheckConfig targeting Berserk). Players read
    # "Calm" (owner ruling 2026-12-06; it was "Restore to Sense"); the key is unchanged.
    ("restore_sense", "Calm", "Persuasion", "single", "sunrise", 0, "calm {target} down"),
    ("perform", "Perform", "Performance", "area", "music", 0, ""),
    ("entrance", "Entrance", "Presence", "area", "sparkles", 0, ""),
]
_ENTRANCE_TEMPLATE_KEY = "entrance"
_POOL_PREFIX = "Social"

# The Boon ask and its three flavors share one outcome triple (read-only; only ever
# iterated when seeding).
_BOON_CONSEQUENCES: list[tuple[str, str, int]] = [
    ("Failure", "The ask lands badly", 1),
    (_OUTCOME_PARTIAL_SUCCESS, "They hesitate, unmoved", 2),
    ("Success", "They grant the boon", 1),
]

# (outcome_tier_name, label, weight) per action — the three standard tiers.
_POOL_CONSEQUENCES: dict[str, list[tuple[str, str, int]]] = {
    "Intimidate": [
        ("Failure", "Intimidation falls flat", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "Target rattled but holds firm", 2),
        ("Success", "Target cowed and compliant", 1),
    ],
    # PLACEHOLDER wording (#5328): the owner edits these three lines.
    "Taunt": [
        ("Failure", "The taunt falls flat", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "It stings, but they shrug it off", 2),
        ("Success", "The words cut deep", 1),
    ],
    "Blackmail": [
        ("Failure", "The threat rings hollow", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "They waver, but call your bluff", 2),
        ("Success", "They fold under the threat", 1),
    ],
    "Persuade": [
        ("Failure", "Argument dismissed outright", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "Target intrigued but unconvinced", 2),
        ("Success", "Target fully persuaded", 1),
    ],
    "Boon": _BOON_CONSEQUENCES,
    # #2540 slice 3 — the ask flavors reuse the Boon triple verbatim (flavor-neutral
    # labels; the check type carries the flavor, not the outcome text), so they share
    # the one `_BOON_CONSEQUENCES` list rather than restating it.
    "Con a Boon": _BOON_CONSEQUENCES,
    "Charm a Boon": _BOON_CONSEQUENCES,
    "Menace a Boon": _BOON_CONSEQUENCES,
    "Deceive": [
        ("Failure", "Lie detected immediately", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "Partial deception holds", 2),
        ("Success", "Target completely deceived", 1),
    ],
    "Feed": [
        ("Failure", "They pull away before the hunger finds purchase", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "A shallow taste, quickly broken", 2),
        ("Success", "The feeding takes hold", 1),
    ],
    "Drain": [
        ("Failure", "The warmth slips through your fingers", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "A thin sip of essence", 2),
        ("Success", "Their vitality flows into you", 1),
    ],
    "Flirt": [
        ("Failure", "Advance rebuffed", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "Interest piqued but guarded", 2),
        ("Success", "Charm lands completely", 1),
    ],
    "Calm": [
        ("Failure", "The beast does not hear you", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "A flicker of the person behind the rage", 2),
        ("Success", "Sense restored — the rage lets go", 1),
    ],
    "Seduce": [
        ("Failure", "Seduction rebuffed", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "Tempted but resistant", 2),
        ("Success", "Swept off their feet", 1),
    ],
    "Perform": [
        ("Failure", "Performance falls flat", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "Audience politely attentive", 2),
        ("Success", "Audience captivated", 1),
    ],
    "Entrance": [
        ("Failure", "Entrance goes unnoticed", 1),
        (_OUTCOME_PARTIAL_SUCCESS, "Attention caught briefly", 2),
        ("Success", "All eyes arrested", 1),
    ],
}
_SUCCESS_TIER = "Success"

# PLACEHOLDER: Very Attracted lasts to end of scene OR ~2 IC days, whichever first (#1697). The
# scene-end clear (Scene.finish_scene → clear_very_attracted) is the primary path; this real-time
# cap (≈2 IC days at the default 3:1 ratio) is the backstop for out-of-scene / long scenes.
VERY_ATTRACTED_DURATION = timedelta(hours=16)

SMITTEN_CONDITION_NAME = "Smitten"

# Smitten's mechanical package (#1697) — all PLACEHOLDER magnitudes pending tuning.
_SMITTEN_EXPLOITABLE_TIERS = 2
_SMITTEN_DEFENSE_PENALTY = -10
_SMITTEN_DAMAGE_TYPE = "Force"
_SMITTEN_DAMAGE_BONUS_PCT = 100
_MELEE_DEFENSE_CHECK_NAME = "Melee Combat"  # #2757: merged with Melee Attack

# Automatic affection shifts on success (#1697) — the first instances of the generic
# valence-signed SHIFT_AFFECTION family. PLACEHOLDER magnitudes (#1699 scale: bump 1,
# flirt 5, seduction 50, capstone 250). First-per-scene-per-pair dedup lives in
# relationships.AffectionShift.
FLIRT_AFFECTION_SHIFT = 5
SEDUCE_AFFECTION_SHIFT = 50


def _seeded_pool_of(template):
    """The seeded pool an existing template already resolves through, or None (#5381).

    A pool is named after the action's name when it is first seeded. A template found
    again by its key keeps that pool whatever the action is called now, so a renamed
    action is not given a second pool on the next seed.
    """
    if template is None or template.consequence_pool_id is None:
        return None
    pool = template.consequence_pool
    return pool if pool.name.startswith(f"{_POOL_PREFIX}: ") else None


def _success_consequence(action_name: str, *, pool=None):
    """Get-or-create the Success-tier Consequence for an action's pool, returning it + the pool.

    ``pool`` is the seeded pool the action's template already has; with none, the pool is
    found or made by the action's name.
    """
    from actions.models import ConsequencePool, ConsequencePoolEntry  # noqa: PLC0415
    from world.checks.models import Consequence  # noqa: PLC0415
    from world.traits.models import CheckOutcome  # noqa: PLC0415

    if pool is None:
        pool, _ = ConsequencePool.objects.get_or_create(
            name=f"{_POOL_PREFIX}: {action_name}",
            defaults={"description": f"Consequence pool for the {action_name} social action."},
        )
    success = None
    for outcome_name, label, weight in _POOL_CONSEQUENCES[action_name]:
        outcome, _ = CheckOutcome.objects.get_or_create(name=outcome_name)
        consequence, _ = Consequence.objects.get_or_create(
            outcome_tier=outcome, label=label, defaults={"weight": weight, "character_loss": False}
        )
        ConsequencePoolEntry.objects.get_or_create(pool=pool, consequence=consequence)
        if outcome_name == _SUCCESS_TIER:
            success = consequence
    return pool, success


def ensure_social_action_templates() -> dict[str, object]:
    """Seed the social ActionTemplates + their consequence pools (authoritative, idempotent)."""
    from actions.models import ActionTemplate  # noqa: PLC0415
    from world.checks.models import CheckType  # noqa: PLC0415

    templates: dict[str, object] = {}
    for (
        key,
        name,
        check_type_name,
        target_type,
        icon,
        tier_modifier,
        attempt_phrase,
    ) in _SOCIAL_ACTION_TEMPLATES:
        check_type = CheckType.objects.filter(name=check_type_name).first()
        if check_type is None:
            # The check isn't seeded — "Presence" (Entrance) is a deliberate placeholder the
            # social-check retrofit omits (#1690). Skip until it's defined rather than recreate the
            # old stat+stat row.
            logger.warning(
                "Skipping social action template %r: CheckType %r is not seeded.",
                name,
                check_type_name,
            )
            continue
        # Found by its key, so a row staff renamed is the same row (#5381); a row made
        # before the key existed is found by the seeded name and given its key here.
        template = ActionTemplate.objects.for_action(key=key, name=name)
        pool, _success = _success_consequence(name, pool=_seeded_pool_of(template))
        if template is None:
            template = ActionTemplate.objects.create(
                key=key,
                name=name,
                check_type=check_type,
                consequence_pool=pool,
                target_type=target_type,
                icon=icon,
                category="social",
                grants_entry_flourish=key == _ENTRANCE_TEMPLATE_KEY,
                difficulty_tier_modifier=tier_modifier,
                attempt_phrase=attempt_phrase,
            )
        # An existing row is never renamed here, and its phrase is never written: its
        # name and its phrase are staff's. Keep its key and
        # its pool/check_type/tier wired.
        if (
            template.key != key
            or template.consequence_pool_id != pool.pk
            or template.check_type_id != check_type.pk
            or template.difficulty_tier_modifier != tier_modifier
        ):
            template.key = key
            template.consequence_pool = pool
            template.check_type = check_type
            template.difficulty_tier_modifier = tier_modifier
            template.save(
                update_fields=["key", "consequence_pool", "check_type", "difficulty_tier_modifier"]
            )
        templates[name] = template
    return templates


def ensure_smitten_condition():
    """The social ``Smitten`` condition seduction applies, with its teeth (#1697).

    A distinct social condition (the combat ``Vulnerable`` owns that name). The
    mechanical package (all PLACEHOLDER magnitudes pending tuning):

    - ``exploitable_tiers=2`` — checks rolled AGAINST a Smitten bearer resolve two
      difficulty tiers easier (the seduce-then-strike seam,
      ``world.scenes.social_difficulty``).
    - A ``ConditionCheckModifier`` penalizing the bearer's Melee Defense — they
      defend worse while captivated.
    - A ``ConditionDamageInteraction`` boosting Force damage against the bearer
      (rides the #2018 wiring), keyed to Force (the physical damage type).

    The condition-scoped modifier package (defense penalty + damage amplification
    + tier easing) IS the surprise-attack mechanic — no separate combat primitive
    is needed. Ratified in #2241: the shipped shape is the final shape.

    Applied by Seduce, not Flirt. Field updates are explicit writes / upserts so
    re-seeding applies edits (#946).

    ``conditions.ConditionCategory``/``ConditionTemplate``/``ConditionCheckModifier``/
    ``ConditionDamageInteraction``/``DamageType`` are all content-repo-owned
    (#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is
    on. Returns ``None`` when the Smitten template itself isn't authored;
    callers (``_attach_attraction_effects``) must skip the dependent
    APPLY_CONDITION wiring.
    """
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.conditions.models import (  # noqa: PLC0415
        ConditionCategory,
        ConditionCheckModifier,
        ConditionDamageInteraction,
        ConditionTemplate,
        DamageType,
    )
    from world.seeds.sample_content import authored_or_sample  # noqa: PLC0415

    category = authored_or_sample(
        ConditionCategory,
        {"description": "Social / emotional states that color interaction."},
        name="Social",
    )
    template = authored_or_sample(
        ConditionTemplate,
        {
            "category": category,
            "description": "Emotionally captivated by the seducer — more open to their influence.",
        },
        name=SMITTEN_CONDITION_NAME,
    )
    if template is None:
        return None
    if template.exploitable_tiers != _SMITTEN_EXPLOITABLE_TIERS:
        template.exploitable_tiers = _SMITTEN_EXPLOITABLE_TIERS
        template.save(update_fields=["exploitable_tiers"])

    defense_check = CheckType.objects.filter(name=_MELEE_DEFENSE_CHECK_NAME).first()
    if defense_check is not None:
        authored_or_sample(
            ConditionCheckModifier,
            {"modifier_value": _SMITTEN_DEFENSE_PENALTY},
            condition=template,
            check_type=defense_check,
        )
    else:
        logger.warning("Melee Defense CheckType not seeded; Smitten defense penalty skipped.")

    force = DamageType.objects.filter(name=_SMITTEN_DAMAGE_TYPE).first()
    if force is not None:
        authored_or_sample(
            ConditionDamageInteraction,
            {"damage_modifier_percent": _SMITTEN_DAMAGE_BONUS_PCT},
            condition=template,
            damage_type=force,
        )
    else:
        logger.warning(
            "%s DamageType not seeded; Smitten damage row skipped.", _SMITTEN_DAMAGE_TYPE
        )
    return template


def _attach_attraction_effects(
    consequence, *, include_smitten: bool, affection_shift: int = 0
) -> None:
    """Attach the directed-allure write effects to a success Consequence (#1697).

    Sets the TARGET **Attracted To** the actor (permanent) + **Very Attracted** (temporary). When
    ``include_smitten`` (Seduce), also applies the Smitten condition. A nonzero
    ``affection_shift`` attaches the SHIFT_AFFECTION effect — the automatic
    target→actor regard shift (first-per-scene-per-pair; the first instances of
    the generic valence-signed shift family). Idempotent + upserting.
    """
    from world.checks.constants import EffectTarget, EffectType  # noqa: PLC0415
    from world.checks.models import ConsequenceEffect  # noqa: PLC0415
    from world.relationships.models import RelationshipCondition  # noqa: PLC0415
    from world.seeds.social_relationships import (  # noqa: PLC0415
        ATTRACTED_CONDITION_NAME,
        VERY_ATTRACTED_CONDITION_NAME,
    )

    attracted = RelationshipCondition.objects.get(name=ATTRACTED_CONDITION_NAME)
    very = RelationshipCondition.objects.get(name=VERY_ATTRACTED_CONDITION_NAME)

    ConsequenceEffect.objects.get_or_create(
        consequence=consequence,
        effect_type=EffectType.SET_RELATIONSHIP_CONDITION,
        relationship_condition=attracted,
        defaults={"target": EffectTarget.TARGET, "execution_order": 0},
    )
    ConsequenceEffect.objects.get_or_create(
        consequence=consequence,
        effect_type=EffectType.SET_RELATIONSHIP_CONDITION,
        relationship_condition=very,
        defaults={
            "target": EffectTarget.TARGET,
            "execution_order": 1,
            "relationship_condition_duration": VERY_ATTRACTED_DURATION,
        },
    )
    if include_smitten:
        # Smitten's ConditionTemplate is content-repo-owned (#2698); skip this
        # APPLY_CONDITION effect entirely rather than create one with no
        # condition_template when it isn't authored.
        smitten_template = ensure_smitten_condition()
        if smitten_template is not None:
            ConsequenceEffect.objects.get_or_create(
                consequence=consequence,
                effect_type=EffectType.APPLY_CONDITION,
                condition_template=smitten_template,
                defaults={
                    "target": EffectTarget.TARGET,
                    "execution_order": 2,
                    "condition_severity": 1,
                },
            )
    if affection_shift:
        ConsequenceEffect.objects.update_or_create(
            consequence=consequence,
            effect_type=EffectType.SHIFT_AFFECTION,
            defaults={
                "target": EffectTarget.TARGET,
                "execution_order": 3,
                "affection_amount": affection_shift,
            },
        )


def _attach_intimidated_condition(consequence) -> None:
    """Leave the sample ``<intimidated>`` condition on a successful Intimidate (#5328).

    Intimidate's own condition is staff-authored and set on this Success row, as Seduce's
    Smitten is. The sample row exists only under ``SEED_SAMPLE_CONTENT``
    (``world.combat.social_combat_content``), so nothing is attached without it.
    """
    from world.checks.constants import EffectTarget, EffectType  # noqa: PLC0415
    from world.checks.models import ConsequenceEffect  # noqa: PLC0415
    from world.combat.social_combat_content import INTIMIDATED_SEED_TEMPLATE_NAME  # noqa: PLC0415
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415

    template = ConditionTemplate.objects.filter(name=INTIMIDATED_SEED_TEMPLATE_NAME).first()
    if template is None:
        return
    ConsequenceEffect.objects.get_or_create(
        consequence=consequence,
        effect_type=EffectType.APPLY_CONDITION,
        condition_template=template,
        defaults={"target": EffectTarget.TARGET, "execution_order": 0, "condition_severity": 1},
    )


def seed_social_action_content() -> None:
    """Cluster entry — seed social ActionTemplates + pools + Flirt/Seduce attraction effects."""
    ensure_social_action_templates()
    _, flirt_success = _success_consequence("Flirt")
    _attach_attraction_effects(
        flirt_success, include_smitten=False, affection_shift=FLIRT_AFFECTION_SHIFT
    )
    # Seduce: same attraction, plus the Smitten condition (a deeper hold) — and it rolls one tier
    # harder than Flirt (difficulty_tier_modifier=1, set on the template above).
    _, seduce_success = _success_consequence("Seduce")
    _attach_attraction_effects(
        seduce_success, include_smitten=True, affection_shift=SEDUCE_AFFECTION_SHIFT
    )
    # Intimidate leaves its own condition, apart from Taunted (#5328): sample content only.
    _, intimidate_success = _success_consequence("Intimidate")
    _attach_intimidated_condition(intimidate_success)

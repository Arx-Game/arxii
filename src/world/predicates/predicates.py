"""Shared predicate evaluator for the Missions engine (Phase 0 + Phase C).

A predicate is an AND/OR/NOT rule tree whose leaves test the *acting
character's own durable state* (never a target's sheet).

The rule tree is the one sanctioned dynamic-JSON case in this codebase, so
``evaluate`` accepts a plain ``dict`` *input*. It never returns a bare dict.

Rule node grammar (recursive):
    {}                                  -> no gate, evaluates True
    {"op": "AND", "of": [<node>, ...]}  -> all() (empty AND is True)
    {"op": "OR",  "of": [<node>, ...]}  -> any() (empty OR is False)
    {"op": "NOT", "of": [<node>]}       -> not of[0]
    {"leaf": "<name>", "params": {...}} -> ctx.has_leaf(name, **params)

The structural layer here knows nothing about which leaves exist; leaf
resolution is delegated to a ``PredicateContext`` (see ``types.py`` and the
resolver registry below).

Phase C (2026-05-24) extended the resolver signature to take
``ResolverContext`` instead of a bare ``ObjectDB``. The context carries
``character`` (always present) plus ``presented_persona`` (the persona the
character is currently presenting as, or None). Persona-aware resolvers
(``min_society_standing``, ``min_org_reputation``, ``is_member_of_org``,
``has_completed_mission``) consult ``presented_persona``; non-persona
resolvers ignore it. The caller
of ``CharacterPredicateContext`` provides the presented persona — for the
front-door availability surface that means ``offer_missions`` accepts and
forwards it.

Leaf resolvers assume the acting character has a CharacterSheet (true for
every played character per character_sheets/CLAUDE.md); a sheet-less
character is a programmer error and the sheet-keyed resolvers will raise
CharacterSheet.DoesNotExist loudly rather than silently gate.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from evennia.objects.models import ObjectDB

from world.predicates.types import LeafRegistry, LeafResolver, PredicateContext, ResolverContext

if TYPE_CHECKING:
    from world.scenes.models import Persona


# Semantic type aliases for predicate-leaf params. The catalog endpoint
# reads the Annotated metadata to give the frontend builder enough info
# to render a domain-aware widget instead of a bare number input. Keep
# these wrapping plain primitives so the resolver bodies stay typed in
# terms of the runtime type. (The legacy ``GiverId`` alias was dropped
# with the MissionGiver editor surface in #686; no resolver currently
# declares a domain-aware param, but the scaffolding stays for future
# additions.)

# Rule-tree schema keys (the sanctioned dynamic-JSON case — these name the
# structural keys of the AND/OR/NOT tree, not free-form identifiers).
KEY_OP = "op"
KEY_OF = "of"
KEY_LEAF = "leaf"
KEY_PARAMS = "params"

# Boolean-operator discriminator values for KEY_OP.
OP_AND = "AND"
OP_OR = "OR"
OP_NOT = "NOT"


def evaluate(rule: dict, ctx: PredicateContext) -> bool:
    """Evaluate a predicate rule tree against an acting-character context.

    Args:
        rule: An AND/OR/NOT rule-tree node (the sanctioned dynamic-JSON
            case). An empty dict means "no gate" and evaluates True.
        ctx: A read-only durable-state accessor for the acting character.

    Returns:
        Whether the acting character satisfies the rule.

    Raises:
        ValueError: If a node carries an unknown ``op``, or a ``NOT`` node
            does not have exactly one operand.
    """
    return matched_leaves(rule, ctx) is not None


def matched_leaves(rule: dict, ctx: PredicateContext) -> list[dict] | None:
    """Report which leaves made ``rule`` pass, or ``None`` if it fails.

    Lets a surface say "because you are Cinderi". It is the one tree walk, and
    ``evaluate`` is ``matched_leaves(...) is not None``:
    AND returns every child's leaves, OR the first true child's leaves, NOT
    and an empty rule ``[]``. A leaf returns itself.

    Raises:
        ValueError: Same malformed-tree cases as ``evaluate``.
    """
    if not rule:
        return []
    if KEY_OP in rule:
        op, of = rule[KEY_OP], rule.get(KEY_OF, [])
        if op == OP_AND:
            return _matched_all(of, ctx)
        if op == OP_OR:
            return _matched_first(of, ctx)
        if op == OP_NOT:
            if len(of) != 1:
                msg = f"NOT requires exactly one operand, got {len(of)}"
                raise ValueError(msg)
            return [] if matched_leaves(of[0], ctx) is None else None
        msg = f"unknown predicate op {op!r}"
        raise ValueError(msg)
    if ctx.has_leaf(rule[KEY_LEAF], **rule.get(KEY_PARAMS, {})):
        return [rule]
    return None


def _matched_all(children: list[dict], ctx: PredicateContext) -> list[dict] | None:
    """AND: every child's matched leaves, or None if any child fails."""
    found: list[dict] = []
    for child in children:
        child_leaves = matched_leaves(child, ctx)
        if child_leaves is None:
            return None
        found.extend(child_leaves)
    return found


def _matched_first(children: list[dict], ctx: PredicateContext) -> list[dict] | None:
    """OR: the first true child's matched leaves, or None if none are true."""
    for child in children:
        child_leaves = matched_leaves(child, ctx)
        if child_leaves is not None:
            return child_leaves
    return None


# ---------------------------------------------------------------------------
# Leaf resolvers — each tests one slice of the acting character's own state.
# Signature: ``(ctx: ResolverContext, **params: object) -> bool``. ``ctx``
# carries ``sheet`` (the CharacterSheet — canonical handle per project
# convention) and ``presented_persona`` (the mask, or None). Most
# resolvers read ``ctx.sheet`` directly. The few resolvers gating on
# models still keyed by ObjectDB (ConditionInstance via has_condition
# service, CharacterTraitValue.character) walk ``ctx.character`` — the
# @property on ResolverContext that returns ``sheet.character``.
# (CharacterDistinction.character now points at CharacterSheet — #2608 —
# so has_distinction reads ``ctx.sheet``.) Persona-aware resolvers consult
# ``ctx.presented_persona`` (incl. NPC standing + persona-scoped item
# ownership).
#
# Resolvers must never inspect a target's sheet — only the acting
# character's durable state. Params are the leaf's authored params and
# are keyword-only.
#
# Invariant: the acting character is assumed to have a CharacterSheet
# (true for every played character per character_sheets/CLAUDE.md).
# CharacterPredicateContext walks ``character.sheet_data`` at dispatch
# time; a sheet-less character is a programmer error and the lookup
# raises CharacterSheet.DoesNotExist loudly rather than silently gate.
# ---------------------------------------------------------------------------


def _resolve_has_distinction(ctx: ResolverContext, *, slug: str) -> bool:
    """True if the character has the Distinction with this slug."""
    from world.distinctions.models import CharacterDistinction  # noqa: PLC0415

    return CharacterDistinction.objects.filter(
        character=ctx.sheet,
        distinction__slug=slug,
    ).exists()


def _resolve_has_achievement(ctx: ResolverContext, *, slug: str) -> bool:
    """True if the character has earned the Achievement with this slug.

    CharacterAchievement is keyed by CharacterSheet; ``sheet_data`` is the
    OneToOne reverse accessor (shared pk with the character).
    """
    from world.achievements.models import CharacterAchievement  # noqa: PLC0415

    return CharacterAchievement.objects.filter(
        character_sheet=ctx.sheet,
        achievement__slug=slug,
    ).exists()


def _resolve_has_condition(ctx: ResolverContext, *, key: str) -> bool:
    """True if the character has an active (non-suppressed) condition.

    ``key`` is the (unique) ConditionTemplate.name. Delegates to the
    canonical ``conditions.services.has_condition`` so suppressed instances
    (a row still exists, but its effects don't apply) correctly gate False.
    """
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415
    from world.conditions.services import has_condition  # noqa: PLC0415

    try:
        template = ConditionTemplate.get_by_name(key)
    except ConditionTemplate.DoesNotExist:
        return False
    return has_condition(ctx.character, template)


def _resolve_has_capability(ctx: ResolverContext, *, name: str) -> bool:
    """True if the character effectively possesses the named capability.

    Uses the *effective* capability value — innate baseline + intrinsic
    modifiers (distinction/species/equipment) + thread-passive role grants +
    active conditions — floored at 0, where "0 == effectively blocked / not
    possessed". (#1010: the prior condition-only read missed intrinsic and
    role-passive sources.)
    """
    from world.conditions.models import CapabilityType  # noqa: PLC0415
    from world.conditions.services import get_effective_capability_value  # noqa: PLC0415

    capability = CapabilityType.objects.filter(name=name).first()
    if capability is None:
        return False
    return get_effective_capability_value(ctx.character.sheet_data, capability) > 0


def _resolve_min_capability(ctx: ResolverContext, *, name: str, value: int) -> bool:
    """True if the character holds the named capability at ``value`` or more (#5423).

    The same effective value ``has_capability`` reads, so an author can gate content on how
    strong a capability is: "with aura sight at 5 she sees this". A capability staff have
    not authored reads as not held.
    """
    from world.conditions.models import CapabilityType  # noqa: PLC0415
    from world.conditions.services import get_effective_capability_value  # noqa: PLC0415

    capability = CapabilityType.objects.filter(name=name).first()
    if capability is None:
        return False
    return get_effective_capability_value(ctx.character.sheet_data, capability) >= int(value)


def _resolve_has_thread(ctx: ResolverContext) -> bool:
    """True if the character owns at least one non-retired Thread."""
    from world.magic.models import Thread  # noqa: PLC0415

    return Thread.objects.filter(
        owner=ctx.sheet,
        retired_at__isnull=True,
    ).exists()


def _resolve_min_thread_level(ctx: ResolverContext, *, level: int) -> bool:
    """True if any non-retired Thread the character owns is at >= ``level``."""
    from world.magic.models import Thread  # noqa: PLC0415

    return Thread.objects.filter(
        owner=ctx.sheet,
        retired_at__isnull=True,
        level__gte=level,
    ).exists()


def _resolve_min_trait(ctx: ResolverContext, *, trait: str, value: int) -> bool:
    """True if the character's value in the named trait is >= ``value``.

    Trait lookup is case-insensitive (``Trait.get_by_name``).
    """
    from world.traits.models import CharacterTraitValue, Trait  # noqa: PLC0415

    trait_obj = Trait.get_by_name(trait)
    if trait_obj is None:
        return False
    ctv = CharacterTraitValue.objects.filter(
        character_id=ctx.character.pk,
        trait=trait_obj,
    ).first()
    return ctv is not None and ctv.value >= value


def _resolve_has_skill(ctx: ResolverContext, *, skill: str) -> bool:
    """True if the character has a positive value in the named skill trait."""
    from world.traits.models import CharacterTraitValue, Trait, TraitType  # noqa: PLC0415

    trait_obj = Trait.get_by_name(skill)
    if trait_obj is None or trait_obj.trait_type != TraitType.SKILL:
        return False
    ctv = CharacterTraitValue.objects.filter(
        character_id=ctx.character.pk,
        trait=trait_obj,
    ).first()
    return ctv is not None and ctv.value > 0


def _resolve_min_npc_standing(
    ctx: ResolverContext, *, npc_persona_id: int, min_affection: int
) -> bool:
    """True if the PC's standing with the NPC persona (by PK) is >= ``min_affection``.

    Persona-keyed (NPCStanding lives in ``world.npc_services``); uses the
    PC's currently-presented persona on the actor side. No standing row
    means affection is implicitly 0 (so ``min_affection <= 0`` passes).
    No presented persona on the actor side fails closed (TEMPORARY masks
    can't hold standing; consistent with other persona-aware leaves).
    Unknown ``npc_persona_id`` fails closed so authoring errors don't
    silently gate-open.
    """
    from world.npc_services.models import NPCStanding  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    if ctx.presented_persona is None:
        return False
    standing = (
        NPCStanding.objects.filter(
            persona=ctx.presented_persona,
            npc_persona_id=npc_persona_id,
        )
        .values_list("affection", flat=True)
        .first()
    )
    if standing is None:
        if not Persona.objects.filter(pk=npc_persona_id).exists():
            return False
        return min_affection <= 0
    return standing >= min_affection


def _resolve_has_item(ctx: ResolverContext, *, template_id: int) -> bool:
    """True if the acting character's body owns an item of this template (#684).

    Body-scoped, not persona-scoped: ownership lives on
    ``ItemInstance.holder_character_sheet``. Switching presented personas
    does not change inventory — the same body still has the same items.
    Unknown template id → False.
    """
    from world.items.models import ItemInstance  # noqa: PLC0415

    return (
        ItemInstance.objects.in_play()
        .filter(holder_character_sheet=ctx.sheet, template_id=template_id)
        .exists()
    )


def _resolve_has_resonance(ctx: ResolverContext, *, name: str) -> bool:
    """True if the character has a CharacterResonance row for the named resonance.

    Per magic CLAUDE.md Resonance Pivot Spec A §2.2, row existence IS
    "this character is associated with this resonance".
    """
    from world.magic.models import CharacterResonance  # noqa: PLC0415

    return CharacterResonance.objects.filter(
        character_sheet=ctx.sheet,
        resonance__name=name,
    ).exists()


def _resolve_has_codex_entry(ctx: ResolverContext, *, subject: str, name: str) -> bool:
    """True if the character has fully learned (KNOWN) the named codex entry.

    Identified by ``(subject, name)`` — neither alone is unique. UNCOVERED
    status does NOT satisfy the gate. Knowledge is keyed by ``RosterEntry``.
    """
    from world.codex.constants import CodexKnowledgeStatus  # noqa: PLC0415
    from world.codex.models import CharacterCodexKnowledge  # noqa: PLC0415
    from world.roster.models import RosterEntry  # noqa: PLC0415

    try:
        roster_entry = ctx.sheet.roster_entry
    except RosterEntry.DoesNotExist:
        return False
    return CharacterCodexKnowledge.objects.filter(
        roster_entry=roster_entry,
        entry__subject__name=subject,
        entry__name=name,
        status=CodexKnowledgeStatus.KNOWN,
    ).exists()


def _resolve_min_character_level(ctx: ResolverContext, *, level: int) -> bool:
    """True if the character's current level is >= ``level``."""
    return int(ctx.sheet.current_level) >= level


def _resolve_has_completed_mission(ctx: ResolverContext, *, template_id: int) -> bool:
    """True if the presented persona has completed a mission of this template (#726).

    Backs chained-mission unlocks: a follow-up offer B carries
    ``{"has_completed_mission": {"template_id": <A>}}`` in its
    ``eligibility_rule`` so it only surfaces once the PC has finished A — no
    new mission model, just AND-composed into the offer's existing gate.

    Persona-scoped via ``MissionInstance.accepted_as_persona`` (consistent
    with ``min_npc_standing``) so an ESTABLISHED persona doesn't inherit a
    PRIMARY persona's mission history. No presented persona fails closed; an
    unknown / not-yet-completed template fails closed naturally (no row).
    """
    from world.missions.constants import MissionStatus  # noqa: PLC0415
    from world.missions.models import MissionInstance  # noqa: PLC0415

    if ctx.presented_persona is None:
        return False
    return MissionInstance.objects.filter(
        accepted_as_persona=ctx.presented_persona,
        template_id=template_id,
        status=MissionStatus.COMPLETE,
    ).exists()


# Ordered low → high — see world.societies.types.ReputationTier. Index in
# this tuple IS the rank for ``>=`` comparison in min_org_reputation /
# min_society_standing. Synced manually with societies.types; if a new tier
# lands, this tuple must be updated.
_TIER_ORDER: tuple[str, ...] = (
    "reviled",
    "despised",
    "disliked",
    "disfavored",
    "unknown",
    "favored",
    "liked",
    "honored",
    "revered",
)


def _tier_rank(tier_value: str) -> int:
    """Return the rank index for a tier-string ``tier_value``.

    Raises ``KeyError`` for unknown tier values — authoring error (mission
    template references a nonexistent tier). Predicates fail closed on data,
    but bad authoring surfaces loudly.
    """
    try:
        return _TIER_ORDER.index(tier_value)
    except ValueError as exc:
        msg = f"unknown reputation tier {tier_value!r}; expected one of {_TIER_ORDER}"
        raise KeyError(msg) from exc


def _resolve_min_org_reputation(ctx: ResolverContext, *, org: str, tier: str) -> bool:
    """True if the presented persona's reputation tier with the org is >= ``tier``.

    Persona-aware: reads ``ctx.presented_persona``. Tiers are ordered
    REVILED < DESPISED < DISLIKED < DISFAVORED < UNKNOWN < FAVORED <
    LIKED < HONORED < REVERED. When no OrganizationReputation row exists
    for (presented_persona, org), the gate fails closed (we can't claim
    standing without a row). When ``presented_persona`` is None, also fails.
    """
    if ctx.presented_persona is None:
        return False
    from world.societies.models import OrganizationReputation  # noqa: PLC0415
    from world.societies.types import ReputationTier  # noqa: PLC0415

    threshold_rank = _tier_rank(tier)
    row = OrganizationReputation.objects.filter(
        persona=ctx.presented_persona,
        organization__name=org,
    ).first()
    if row is None:
        return False
    current_tier = ReputationTier.from_value(row.value).value
    return _tier_rank(current_tier) >= threshold_rank


def _resolve_is_member_of_org(ctx: ResolverContext, *, org: str) -> bool:
    """True if the character's currently-presented persona belongs to the org.

    Persona-aware: reads ``ctx.presented_persona`` (the persona the
    character is wearing right now — a mask). Per societies CLAUDE.md, only
    PRIMARY/ESTABLISHED personas can hold memberships, so TEMPORARY masks
    naturally fail (no membership row can exist). When ``presented_persona``
    is None (caller didn't specify), the gate fails closed — predicates
    are advisory gates, and a missing persona signal is ambiguous.
    """
    if ctx.presented_persona is None:
        return False
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    return OrganizationMembership.objects.filter(
        persona=ctx.presented_persona,
        organization__name=org,
    ).exists()


def _resolve_min_society_standing(ctx: ResolverContext, *, society: str, tier: str) -> bool:
    """True if the presented persona's reputation tier with the society is >= ``tier``.

    Persona-aware sibling of ``min_org_reputation`` against Society (not
    Organization). Tier ordering and fail-closed semantics are identical:
    no presented persona → False; no SocietyReputation row → False; unknown
    tier string → KeyError (authoring error).

    Per the user's call: a character traveling under a mask uses THAT
    persona's reputation (or lack thereof). TEMPORARY masks never have
    reputation rows by model constraint, so they fail closed naturally —
    masked characters must un-mask to satisfy this gate.
    """
    if ctx.presented_persona is None:
        return False
    from world.societies.models import SocietyReputation  # noqa: PLC0415
    from world.societies.types import ReputationTier  # noqa: PLC0415

    threshold_rank = _tier_rank(tier)
    row = SocietyReputation.objects.filter(
        persona=ctx.presented_persona,
        society__name=society,
    ).first()
    if row is None:
        return False
    current_tier = ReputationTier.from_value(row.value).value
    return _tier_rank(current_tier) >= threshold_rank


def _org_reputation_rank(ctx: ResolverContext, org: str) -> int | None:
    """The presented persona's reputation tier rank with ``org``; None without a row."""
    if ctx.presented_persona is None:
        return None
    from world.societies.models import OrganizationReputation  # noqa: PLC0415
    from world.societies.types import ReputationTier  # noqa: PLC0415

    row = OrganizationReputation.objects.filter(
        persona=ctx.presented_persona, organization__name=org
    ).first()
    return None if row is None else _tier_rank(ReputationTier.from_value(row.value).value)


def _society_reputation_rank(ctx: ResolverContext, society: str) -> int | None:
    """The presented persona's reputation tier rank with ``society``; None without a row."""
    if ctx.presented_persona is None:
        return None
    from world.societies.models import SocietyReputation  # noqa: PLC0415
    from world.societies.types import ReputationTier  # noqa: PLC0415

    row = SocietyReputation.objects.filter(
        persona=ctx.presented_persona, society__name=society
    ).first()
    return None if row is None else _tier_rank(ReputationTier.from_value(row.value).value)


def _resolve_max_org_reputation(ctx: ResolverContext, *, org: str, tier: str) -> bool:
    """True if the presented persona's reputation tier with the org is <= ``tier`` (#4361).

    The "at most" sibling of ``min_org_reputation``, same tier order and same fail-closed
    rules: no presented persona or no reputation row is False (so "at most Disliked"
    never matches a stranger; a rule about strangers is NOT over an "at least Unknown"
    test), and an unknown tier string raises (an authoring error).
    """
    threshold_rank = _tier_rank(tier)
    rank = _org_reputation_rank(ctx, org)
    return rank is not None and rank <= threshold_rank


def _resolve_max_society_standing(ctx: ResolverContext, *, society: str, tier: str) -> bool:
    """True if the presented persona's reputation tier with the society is <= ``tier`` (#4361).

    The "at most" sibling of ``min_society_standing``; fail-closed like ``max_org_reputation``.
    """
    threshold_rank = _tier_rank(tier)
    rank = _society_reputation_rank(ctx, society)
    return rank is not None and rank <= threshold_rank


def _resolve_associated_with_org(ctx: ResolverContext, *, org: str) -> bool:
    """True if the world sees the presented persona as tied to the org (#4361).

    Perception, not formal membership: membership now or recently, exile, kinship, or
    steady work for the org's people, through the org or any org below it. Covert orgs
    never count. See ``world.societies.association``. No presented persona or no such
    org is False.
    """
    from world.societies.association import association_with_org  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415

    organization = Organization.objects.filter(name=org).first()
    if organization is None:
        return False
    return association_with_org(ctx.presented_persona, organization) is not None


def _resolve_associated_with_society(ctx: ResolverContext, *, society: str) -> bool:
    """True if the presented persona is associated with any of the society's orgs (#4361)."""
    from world.societies.association import association_with_society  # noqa: PLC0415
    from world.societies.models import Society  # noqa: PLC0415

    row = Society.objects.filter(name=society).first()
    if row is None:
        return False
    return association_with_society(ctx.presented_persona, row) is not None


def _resolve_min_org_rank(ctx: ResolverContext, *, org: str, rank: int) -> bool:
    """True if the presented persona holds at least ``rank`` in the org (#870).

    ``OrganizationMembership.rank`` is a foreign key to a five-tier ladder
    where tier 1 is leader and tier 5 is lowest, so "at least rank N"
    means ``membership.rank.tier <= rank`` — e.g. ``rank=3`` admits
    tiers 1, 2, and 3. Distinct from ``min_org_reputation``, which gates
    on the reputation *tier*, not the membership rank.

    Persona-aware + fail-closed: no presented persona → False; no active
    membership row for (presented_persona, org) → False.
    """
    if ctx.presented_persona is None:
        return False
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    return OrganizationMembership.objects.filter(
        persona=ctx.presented_persona,
        organization__name=org,
        left_at__isnull=True,
        exiled_at__isnull=True,
        rank__tier__lte=rank,
    ).exists()


def _resolve_min_resonance_level(ctx: ResolverContext, *, resonance: str, amount: int) -> bool:
    """True if the character's lifetime-earned total in the resonance is >= ``amount`` (#870).

    Gates on ``CharacterResonance.lifetime_earned`` (monotonic attunement),
    NOT the spendable ``balance`` — spending resonance currency must never
    revoke eligibility a character has already earned. Distinct from
    ``has_resonance``, which tests bare row existence. No row → fail closed
    (the character isn't associated with the resonance at all).
    """
    from world.magic.models import CharacterResonance  # noqa: PLC0415

    return CharacterResonance.objects.filter(
        character_sheet=ctx.sheet,
        resonance__name=resonance,
        lifetime_earned__gte=amount,
    ).exists()


def _resolve_is_member_of_society(ctx: ResolverContext, *, society: str) -> bool:
    """True if the presented persona belongs to ANY org in the society (#870).

    First-class rather than an OR over ``is_member_of_org`` leaves — org
    rosters change, and an authored org enumeration silently rots when a
    new org joins the society. Persona-aware + fail-closed like
    ``is_member_of_org``: no presented persona → False.
    """
    if ctx.presented_persona is None:
        return False
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    return OrganizationMembership.objects.filter(
        persona=ctx.presented_persona,
        organization__society__name=society,
    ).exists()


def _resolve_has_species(ctx: ResolverContext, *, species_id: int) -> bool:
    """True if the character's species is the species with this id (#4145).

    A vampire carries two species (#5612): a Human Vampire matches both Human and
    Vampire, so ``NOT has_species(Vampire)`` is how content keeps the undead out.
    """
    return species_id in (ctx.sheet.species_id, ctx.sheet.base_species_id)


def _resolve_has_upbringing(ctx: ResolverContext, *, origin_template_id: int) -> bool:
    """True if the character answered a slot of this origin template (#4145)."""
    from world.character_creation.models import CharacterOriginSlot  # noqa: PLC0415

    return CharacterOriginSlot.objects.filter(
        sheet=ctx.sheet, slot__template_id=origin_template_id
    ).exists()


# Leaf-name -> resolver. The structural evaluator never reads this; only
# CharacterPredicateContext dispatches through it.
LEAF_RESOLVERS: LeafRegistry = {
    "has_distinction": _resolve_has_distinction,
    "has_achievement": _resolve_has_achievement,
    "has_condition": _resolve_has_condition,
    "has_capability": _resolve_has_capability,
    "min_capability": _resolve_min_capability,
    "has_thread": _resolve_has_thread,
    "min_thread_level": _resolve_min_thread_level,
    "min_trait": _resolve_min_trait,
    "has_skill": _resolve_has_skill,
    "min_character_level": _resolve_min_character_level,
    "has_completed_mission": _resolve_has_completed_mission,
    "has_codex_entry": _resolve_has_codex_entry,
    "has_resonance": _resolve_has_resonance,
    "min_npc_standing": _resolve_min_npc_standing,
    "has_item": _resolve_has_item,
    "is_member_of_org": _resolve_is_member_of_org,
    "is_member_of_society": _resolve_is_member_of_society,
    "min_org_rank": _resolve_min_org_rank,
    "min_org_reputation": _resolve_min_org_reputation,
    "min_resonance_level": _resolve_min_resonance_level,
    "min_society_standing": _resolve_min_society_standing,
    "max_org_reputation": _resolve_max_org_reputation,
    "max_society_standing": _resolve_max_society_standing,
    "associated_with_org": _resolve_associated_with_org,
    "associated_with_society": _resolve_associated_with_society,
    "has_species": _resolve_has_species,
    "has_upbringing": _resolve_has_upbringing,
}


class CharacterPredicateContext:
    """Concrete ``PredicateContext`` bound to one acting character.

    ``has_leaf`` dispatches the leaf name through ``LEAF_RESOLVERS`` and
    passes the leaf's authored params straight through. An unknown leaf
    name is a programmer/authoring error and raises ``KeyError`` rather
    than silently evaluating False.

    ``presented_persona`` is the persona the character is currently
    presenting as (a mask, including TEMPORARY masks) at offer time. None
    means "no mask information available" — persona-aware resolvers gate
    accordingly (typically: fail closed for persona-keyed checks that
    require a specific persona). The offering surface
    (``services.availability.offer_missions``) forwards this from its
    caller.
    """

    def __init__(
        self,
        character: ObjectDB,
        presented_persona: Persona | None = None,
    ) -> None:
        self.character = character
        self.presented_persona = presented_persona

    def has_leaf(self, leaf: str, **params: object) -> bool:
        resolver: LeafResolver = LEAF_RESOLVERS[leaf]
        # ResolverContext carries the CharacterSheet (canonical handle per
        # project convention); the optional ``character`` ObjectDB walk is
        # available via the dataclass's @property for the few legacy-keyed
        # models that still FK ObjectDB.
        ctx = ResolverContext(
            sheet=self.character.sheet_data,
            presented_persona=self.presented_persona,
        )
        return resolver(ctx, **params)

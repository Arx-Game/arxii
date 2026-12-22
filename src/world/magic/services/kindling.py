"""Kindled resonances (#5124): which of a character's resonances the situation kindles now.

A resonance is *kindled* while a situation authored on it (a ``KindlingSituation`` row on the
resonance, or on its affinity) holds, or while a Rally, a GM or a roll at long odds has named
it for this fight or scene (a live ``Kindling``; a roll's moment, #5614, is written by
``kindle_long_odds``). Everything is computed on demand and
never stored, the way vow perk situations are. Code compares only a strength's ``rank``; the
word players read is the ``KindledStrengthTier.name`` staff wrote.

Every read here comes from a list or a row kept in memory by its owner (the sheet's threads
and resonances, a character's condition rows, a fight's roster, a scene's ``cached_kindlings``)
and dropped by whatever writes it. So asking again costs no query, and the answer is always
the current one: nothing here is remembered on its own and nothing needs clearing (#5642). A
new finder keeps to that. The one exception is a row on a vow perk situation that is not one
of the nine below: its covenants evaluator reads the database, as it does for a perk.

Each row runs through the covenants ``SituationCheck``, so every vow situation works as a
kindling row unchanged. The nine kindling situations (``THREAD_ANCHOR_PRESENT``,
``OWN_FEELING``, ``SHARED_FEELING``, ``TARGET_IN_STATE_THEY_CAUSED``, ``SOMEONE_IN_TROUBLE``,
``MISSION_THEME``, ``THREAD_TIE_IN_DANGER``, ``COVENANT_IN_BAD_SHAPE``, ``PLACE_CHARGED``) are
registered covenants evaluators too, so a vow perk can use them. Their
shared reads are the ``*_evidence`` finders below: a finder returns what made the situation
hold (with the bond tier, condition severity or rank a strength can come from), and the
registered evaluator is ``bool(finder(...))``, so the two cannot disagree. ``PLACE_CHARGED``
reads the affinity of the resonance being kindled (#3771), which a vow perk row does not
carry, so it holds only for a kindling row.

Each contribution has a kind of source (``KindlingKind``, or a live kindling's
``KindlingSource``). The strongest of each kind counts, the kinds add, and the sum reads as the
highest written strength at or below it (#3771).

``SituationContext.act`` is ``None`` for "does this hold now" and a ``KindlingAct`` for "does
this act feed it"; the finders read it where the spec's "act that earns it" column differs from
"holds while".
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, cast

from django.db.models import prefetch_related_objects

from actions.constants import ActionCategory
from evennia_extensions.cached_property import fill_cold_lists
from world.checks.outcome_tiers import nearest_tier_row
from world.covenants.perks.constants import Situation
from world.covenants.perks.context import SituationContext, SituationParams
from world.covenants.perks.services import SituationCheck
from world.magic.constants import (
    AFFINITY_PRIMAL,
    GainSource,
    KindlingActKind,
    KindlingKind,
    KindlingSource,
    TargetKind,
)
from world.magic.models import (
    KindledDeedAward,
    KindledStrengthTier,
    Kindling,
    KindlingConfig,
    KindlingSituation,
    RallyKindlingStrength,
    RecordedAct,
    RecordedActSuggestion,
    Resonance,
    ResonanceGrant,
    Thread,
)
from world.magic.models.kindling import THREAD_KINDLING_SITUATIONS
from world.magic.services.resonance_checks import act_stat, gain_bonus_clause, roll_gain_bonus
from world.magic.services.threads import relationship_side_from_row
from world.magic.types.kindling import KindledResonance, KindlingAct, KindlingEvidence
from world.traits.constants import TraitType

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import ExtraTraitTerm
    from world.combat.models import CombatEncounter
    from world.conditions.models import ConditionInstance
    from world.magic.models import MoodDeclaration, Technique
    from world.magic.types.resonance_checks import GainBonus
    from world.missions.models import MissionInstance
    from world.scenes.models import Scene
    from world.societies.models import Organization
    from world.traits.models import CheckOutcome, Trait

#: The act kinds that feed a thread anchor: an act aimed at the person.
_ANCHOR_FEEDING_ACTS = frozenset(
    {KindlingActKind.ATTACK, KindlingActKind.DEFEND, KindlingActKind.TECHNIQUE}
)

#: The situations whose condition property falls back to the resonance's ``feeling``.
_FEELING_SITUATIONS = frozenset(
    {
        Situation.OWN_FEELING,
        Situation.SHARED_FEELING,
        Situation.TARGET_IN_STATE_THEY_CAUSED,
    }
)

#: The situations in which the act is itself a declared choice of the deed (#5308): she takes a
#: mission option that carries the theme. Only a row on one of these pays a Celestial or Abyssal
#: resonance to a character who does not hold it. Every other situation, including a state she
#: caused in her target, kindles the resonance only for a character who holds it, because the
#: game cannot read intent from a state. The owner's rule (2026-11-27): "there needs to be a
#: measure of *intent* to gaining that resonance. Like a paladin hunting a vampire to protect
#: people from it would probably make the vampire feel hunted, but unless he's trying to
#: *deliberately* make the vampire feel terrorized, he could not gain abyssal resonance from
#: it". The other declared ways into a resonance she does not hold are a pose that reaches for
#: it (``services/reach.py``) and the entrance flourish; neither is a kindled deed.
CHOSEN_DEED_SITUATIONS = frozenset({Situation.MISSION_THEME})

#: The thread kinds whose anchor is a person (the other side of a relationship).
_PERSON_THREAD_KINDS = frozenset({TargetKind.RELATIONSHIP_TRACK, TargetKind.RELATIONSHIP_CAPSTONE})

#: The kind of source each situation's kindling comes from (#3771). A situation not listed
#: comes from the story. A live kindling's kind is its ``Kindling.source`` instead.
_SITUATION_KINDS: dict[str, str] = {
    Situation.OWN_FEELING: KindlingKind.YOURSELF,
    Situation.THREAD_ANCHOR_PRESENT: KindlingKind.PEOPLE,
    Situation.SHARED_FEELING: KindlingKind.PEOPLE,
    Situation.TARGET_IN_STATE_THEY_CAUSED: KindlingKind.PEOPLE,
    Situation.SOMEONE_IN_TROUBLE: KindlingKind.PEOPLE,
    # A loved one in danger and a covenant in bad shape are both people she cares about, so
    # they share the people kind with someone in trouble rather than adding as story (#5347).
    Situation.THREAD_TIE_IN_DANGER: KindlingKind.PEOPLE,
    Situation.COVENANT_IN_BAD_SHAPE: KindlingKind.PEOPLE,
    Situation.PLACE_CHARGED: KindlingKind.PLACE,
}

#: "Badly hurt" for ``SOMEONE_IN_TROUBLE``: the same fraction ``ALLY_LOW_HEALTH`` uses.
_BADLY_HURT_FRACTION = 0.5


# --- Presence -------------------------------------------------------------------------


@dataclass(frozen=True)
class _Presence:
    """Who is here, as ids. A character's sheet id is its ObjectDB id (shared primary key)."""

    everyone: frozenset[int]
    opponents: frozenset[int]
    in_fight: bool


def _body(object_id: int) -> ObjectDB:
    """The game object with this id. A character's sheet id is its object's id, and everyone
    a finder asks about is here, so the identity map already holds them."""
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    return ObjectDB.objects.get(pk=object_id)


def _presence(ctx: SituationContext) -> _Presence:
    """The holder's room contents plus, in a fight, its active roster and its opponents.

    A room occupant the holder cannot perceive (concealed and not yet detected by her) is
    left out; a fighter is perceived by construction. An opponent counts by its ObjectDB id
    and, for a story NPC, by its persona's sheet id.
    """
    from world.combat.constants import OpponentStatus, ParticipantStatus  # noqa: PLC0415
    from world.conditions.services import concealed_from  # noqa: PLC0415
    from world.covenants.perks.evaluators import _resolution_participant  # noqa: PLC0415

    everyone: set[int] = set()
    character = ctx.holder.character
    location = character.location if character is not None else None
    if location is not None:
        occupants = {obj.pk for obj in location.contents}
        everyone.update(occupants - concealed_from(ctx.holder, occupants))

    participant = _resolution_participant(ctx.resolution)
    opponents: set[int] = set()
    if participant is not None:
        everyone.update(
            row.character_sheet_id
            for row in participant.encounter.participants_cached
            if row.status == ParticipantStatus.ACTIVE
        )
        for opponent in participant.encounter.opponents_cached:
            if opponent.status != OpponentStatus.ACTIVE:
                continue
            if opponent.objectdb_id is not None:
                opponents.add(opponent.objectdb_id)
            if opponent.persona is not None:
                opponents.add(opponent.persona.character_sheet_id)
        everyone.update(opponents)
    return _Presence(
        everyone=frozenset(everyone),
        opponents=frozenset(opponents),
        in_fight=participant is not None,
    )


def _allies_present(ctx: SituationContext, presence: _Presence | None) -> frozenset[int]:
    """Everyone here but the holder and the opponents."""
    presence = presence or _presence(ctx)
    return presence.everyone - presence.opponents - {ctx.holder.pk}


def shown_names(
    viewer: CharacterSheet | None, sheet_ids: Iterable[int], *, is_staff: bool = False
) -> dict[int, str]:
    """The name ``viewer`` knows each sheet's character by, keyed by sheet id.

    The face each sheet presents (its active persona, else its primary) read through the
    viewer's eyes, so a mask the viewer has not seen through keeps its mask. A viewer of None
    plays nobody, and staff see through every mask. A sheet with no persona is absent from
    the map.
    """
    from world.scenes.persona_display import build_persona_display_map  # noqa: PLC0415
    from world.scenes.services import worn_faces  # noqa: PLC0415

    personas = worn_faces(sheet_ids)
    if not personas:
        return {}
    display = build_persona_display_map(personas.values(), viewer_sheet=viewer, is_staff=is_staff)
    return {sheet_id: display[persona.pk][0] for sheet_id, persona in personas.items()}


# --- Evidence finders -----------------------------------------------------------------


def thread_anchor_evidence(
    ctx: SituationContext, params: SituationParams, presence: _Presence | None = None
) -> list[KindlingEvidence]:
    """The holder's thread anchors that are here (opponents only with ``enemies_only``).

    A person anchor is the other side of a relationship thread or capstone thread, and its
    bond tier is the holder's OWN side's claimed tier. An organization anchor is here while
    one of its active members is; it has no bond tier, so its strength comes from the row.
    With an act in context, the act must be aimed at the anchor (an attack, a defense or a
    technique on that person or one of the organization's members here). A person is named
    as the holder knows them.
    """
    act = ctx.act
    if act is not None and (act.kind not in _ANCHOR_FEEDING_ACTS or act.target is None):
        return []
    character = ctx.holder.character
    if character is None:
        return []
    threads = [
        thread
        for thread in character.threads.all()
        if thread.target_kind in _PERSON_THREAD_KINDS
        or thread.target_kind == TargetKind.ORGANIZATION
    ]
    if not threads:
        return []
    presence = presence or _presence(ctx)
    pool = presence.opponents if params.enemies_only else presence.everyone - {ctx.holder.pk}
    if not pool:
        return []
    aimed_at = act.target.pk if act is not None and act.target is not None else None
    hits = [hit for t in threads if (hit := _anchor_hit(t, pool, aimed_at)) is not None]
    names = shown_names(ctx.holder, [sheet_id for sheet_id, _, _ in hits if sheet_id is not None])
    return [
        KindlingEvidence(
            reason=_anchor_reason(
                org_name if sheet_id is None else names.get(sheet_id, "Someone"),
                params.enemies_only,
            ),
            bond_tier=bond_tier,
        )
        for sheet_id, org_name, bond_tier in hits
    ]


def _anchor_hit(
    thread: Thread, pool: frozenset[int], aimed_at: int | None
) -> tuple[int | None, str, int] | None:
    """``(person sheet id or None, organization name, bond tier)`` when the thread's anchor is
    among ``pool`` (and the act, if any, is aimed at it), else None."""
    if thread.target_kind == TargetKind.ORGANIZATION:
        organization = thread.target_organization
        if organization is None:
            return None
        members = _member_sheet_ids(organization, pool)
        if not members or (aimed_at is not None and aimed_at not in members):
            return None
        return None, organization.name, 0
    row = thread.target_relationship or thread.target_capstone
    if row is None:
        return None
    side = relationship_side_from_row(row)
    if side.target_id is None or side.target_id not in pool:
        return None
    if aimed_at is not None and aimed_at != side.target_id:
        return None
    from world.relationships.faces import side_holds_for  # noqa: PLC0415

    # Nothing kindles from someone showing a face the tie does not reach (#5403).
    if not side_holds_for(side, side.target):
        return None
    # The one bond measure (#5354): the tie's depth, read as the tier that depth reaches.
    from world.relationships.services import bond_depth, tier_reached_at_depth  # noqa: PLC0415

    # A tether side holds whatever either wears, so its own depth is the bond.
    depth = side.depth if side.is_soul_tether else bond_depth(side.source, side.target)
    return side.target_id, "", tier_reached_at_depth(depth)


def _anchor_reason(name: str, enemies_only: bool) -> str:
    return f"{name} stands against you here" if enemies_only else f"{name} is here"


def _member_sheet_ids(organization: Organization, pool: frozenset[int]) -> frozenset[int]:
    """Sheet ids among ``pool`` of the organization's active members, whatever face joined."""
    return pool & {
        membership.persona.character_sheet_id
        for membership in organization.cached_active_memberships
    }


def _feeling_instances(
    object_ids: Iterable[int], params: SituationParams, *, visible_only: bool = False
) -> list[ConditionInstance]:
    """Active conditions on ``object_ids`` carrying the row's property, at the row's severity.

    The property is on the condition's template or its current stage. ``count_threshold`` is
    the minimum effective severity. No property means nothing qualifies. ``visible_only``
    drops conditions whose template is hidden from others (``is_visible_to_others``), for
    reads of other people's conditions.
    """
    from world.mechanics.property_reader import conditions_listing  # noqa: PLC0415

    if params.condition_property is None:
        return []
    floor = params.count_threshold or 0
    bodies = [_body(object_id) for object_id in sorted(object_ids)]
    return [
        instance
        for instance in conditions_listing(bodies, params.condition_property)
        if instance.resolved_at is None
        and instance.effective_severity >= floor
        and (instance.condition.is_visible_to_others or not visible_only)
    ]


def declarations_into(
    sheet_id: int, instances: list[ConditionInstance]
) -> dict[int, MoodDeclaration]:
    """Instance id -> her latest ``MoodDeclaration`` into that condition instance (#5614).

    A declaration is "into" an instance when it is hers, its word names the instance's
    condition, and it was written at or after the instance began (an older one belongs to a
    feeling that ended with an earlier scene). An instance she never declared into, such as one
    a GM laid, is left out. The declarations are read in one query. This is the one rule for
    "this feeling is hers"; her feeling handler (``character.feelings``) keeps the answer, and
    every other reader asks the handler.
    """
    from world.magic.models import MoodDeclaration  # noqa: PLC0415

    if not instances:
        return {}
    # Declarations are kept for good, so the read is bounded by when the oldest feeling she
    # carries began: nothing older can belong to any of these instances.
    declared = MoodDeclaration.objects.filter(
        character_sheet_id=sheet_id,
        mood__condition_id__in={i.condition_id for i in instances},
        created_at__gte=min(i.applied_at for i in instances),
    ).select_related("mood")
    # Newest first (the model's ordering), so the first one found for a condition is the latest.
    latest: dict[int, list[MoodDeclaration]] = {}
    for declaration in declared:
        latest.setdefault(declaration.mood.condition_id, []).append(declaration)
    found: dict[int, MoodDeclaration] = {}
    for instance in instances:
        written = next(
            (
                d
                for d in latest.get(instance.condition_id, [])
                if d.created_at >= instance.applied_at
            ),
            None,
        )
        if written is not None:
            found[instance.pk] = written
    return found


def _feeling_reasons(sheet: CharacterSheet, instances: list[ConditionInstance]) -> dict[int, str]:
    """Instance id -> the line a player reads for a feeling condition she carries (#5614).

    Her word and her latest reason when she declared into the instance (her feeling handler
    keeps both). Else the condition's name and the note its giver wrote
    (``source_description``, a GM's). An instance with neither is left out.
    """
    named = sheet.character.feelings.named()
    reasons: dict[int, str] = {}
    for instance in instances:
        word, reason = named.get(instance.pk, ("", ""))
        if reason:
            reasons[instance.pk] = f"{word}: {reason}"
        elif instance.source_description:
            reasons[instance.pk] = f"{instance.condition.name}: {instance.source_description}"
    return reasons


def own_feeling_evidence(ctx: SituationContext, params: SituationParams) -> list[KindlingEvidence]:
    """The holder bears a condition with the feeling. Any act while bearing it feeds it.

    The reason is her own word and why she wrote it when she declared the feeling, else a GM's
    note on the condition, else "You carry <the condition>" (#5614).
    """
    instances = _feeling_instances([ctx.holder.pk], params)
    reasons = _feeling_reasons(ctx.holder, instances) if instances else {}
    return [
        KindlingEvidence(
            reason=reasons.get(instance.pk, f"You carry {instance.condition.name}"),
            severity=instance.effective_severity,
        )
        for instance in instances
    ]


def shared_feeling_evidence(
    ctx: SituationContext, params: SituationParams, presence: _Presence | None = None
) -> list[KindlingEvidence]:
    """Someone else here bears a condition with the feeling. Any act alongside them feeds it.

    "Others present" is literal: opponents count too.

    A condition the holder laid that carries ``KindlingConfig.harm_property`` does not count;
    those are Abyssal, and ``TARGET_IN_STATE_THEY_CAUSED`` catches them.
    """
    others = (presence or _presence(ctx)).everyone - {ctx.holder.pk}
    if not others:
        return []
    instances = _feeling_instances(others, params, visible_only=True)
    harm = KindlingConfig.objects.cached_singleton()
    if instances and harm is not None and harm.harm_property_id is not None:
        harmful = {
            i.pk
            for i in _feeling_instances(
                others, SituationParams(condition_property=harm.harm_property)
            )
            if i.source_character_id == ctx.holder.pk
        }
        instances = [i for i in instances if i.pk not in harmful]
    return [
        KindlingEvidence(
            reason=f"Those around you carry {instance.condition.name}",
            severity=instance.effective_severity,
        )
        for instance in instances
    ]


def target_in_state_evidence(
    ctx: SituationContext, params: SituationParams
) -> list[KindlingEvidence]:
    """The target bears a condition with the feeling that the holder laid.

    The target is the act's target, else (in a fight) the opponent the holder declared this
    round, as ``TARGET_HAS_CONDITION_PROPERTY`` reads it.
    """
    from world.covenants.perks.evaluators import _target_bearer_id  # noqa: PLC0415

    bearer_id = _target_bearer_id(ctx)
    if bearer_id is None:
        return []
    caused = [
        i for i in _feeling_instances([bearer_id], params) if i.source_character_id == ctx.holder.pk
    ]
    if not caused:
        return []
    body = _body(bearer_id)
    names = shown_names(ctx.holder, [bearer_id]) if body.character_sheet is not None else {}
    name = names.get(bearer_id) or body.db_key
    return [
        KindlingEvidence(
            reason=f"You left {name} in the grip of {instance.condition.name}",
            severity=instance.effective_severity,
        )
        for instance in caused
    ]


def someone_in_trouble_evidence(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
    presence: _Presence | None = None,
) -> list[KindlingEvidence]:
    """Someone here (not an opponent) is in peril, badly hurt or held.

    Peril is bearing the Bleeding Out or Plummeting condition staff designated; badly hurt is
    health below the ``ALLY_LOW_HEALTH`` fraction; held is being on the held side of an active
    lock clash. An act that aids (cover, interpose, succor, a heal, freeing them) feeds it.
    """
    if ctx.act is not None and not ctx.act.aids:
        return []
    others = _allies_present(ctx, presence)
    if not others or not _in_trouble_ids(ctx, others):
        return []
    return [KindlingEvidence(reason="Someone here is in trouble")]


def _in_trouble_ids(ctx: SituationContext, others: frozenset[int]) -> frozenset[int]:
    """The sheet ids among ``others`` who are in peril, badly hurt or held."""
    hurt = frozenset(
        sheet_id
        for sheet_id, (health, max_health) in _health_of(others).items()
        if max_health > 0 and health < max_health * _BADLY_HURT_FRACTION
    )
    return hurt | _in_peril(others) | _held(ctx, others)


def _health_of(object_ids: Iterable[int]) -> dict[int, tuple[int, int]]:
    """Sheet id -> ``(health, maximum health)`` for each of the objects that has both a sheet
    and vitals. Both are read for all of them at once the first time, then from the rows."""
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    bodies = [_body(object_id) for object_id in object_ids]
    prefetch_related_objects(bodies, "sheet_data")
    sheets = [sheet for body in bodies if (sheet := body.character_sheet) is not None]
    fill_cold_lists(
        sheets,
        "cached_vitals",
        lambda ids: (
            (row.character_sheet_id, row)
            for row in CharacterVitals.objects.filter(character_sheet_id__in=ids)
        ),
    )
    return {
        sheet.pk: (vitals.health, vitals.max_health)
        for sheet in sheets
        for vitals in sheet.cached_vitals
    }


def _in_peril(others: frozenset[int]) -> frozenset[int]:
    from world.vitals.peril_designations import (  # noqa: PLC0415
        bleed_out_condition_id,
        plummeting_condition_id,
    )

    condition_ids = [
        i for i in (bleed_out_condition_id(), plummeting_condition_id()) if i is not None
    ]
    if not condition_ids:
        return frozenset()
    return frozenset(
        object_id
        for object_id in others
        if any(
            row.condition_id in condition_ids and row.resolved_at is None
            for row in _body(object_id).conditions.current()
        )
    )


def _held(ctx: SituationContext, others: frozenset[int]) -> frozenset[int]:
    """The ids among ``others`` who are the held side of an active lock clash in the holder's
    fight.

    In a LOCK/ESCAPING clash the NPC holds the clash's ``initiator``; a PC who contributes
    is helping them break free, not held.
    """
    from world.combat.constants import ClashFlavor, ClashStatus, LockPcRole  # noqa: PLC0415
    from world.covenants.perks.evaluators import _resolution_participant  # noqa: PLC0415

    participant = _resolution_participant(ctx.resolution)
    if participant is None:
        return frozenset()
    return others & {
        clash.initiator_id
        for clash in participant.encounter.clashes_cached
        if clash.flavor == ClashFlavor.LOCK
        and clash.lock_pc_role == LockPcRole.ESCAPING
        and clash.status == ClashStatus.ACTIVE
    }


def thread_tie_in_danger_evidence(
    ctx: SituationContext,
    params: SituationParams,  # noqa: ARG001
    presence: _Presence | None = None,
) -> list[KindlingEvidence]:
    """A person one of the holder's threads is tied to is in danger here (#5347).

    The anchor is the other side of a relationship thread or capstone thread, found with
    ``_anchor_hit`` among the people here who are not opponents. "In danger" is
    ``someone_in_trouble``'s own read (peril, badly hurt or held). A person the same account
    plays as the holder never counts: one player cannot kindle her own resonance by endangering
    her other character. The evidence carries the resonances of that thread, so the row kindles
    exactly those.

    The maintainer's rule (2026-11-29): "A new situation kindles when someone she has a thread
    to is in danger here, and it kindles the resonances of that thread."
    """
    character = ctx.holder.character
    if character is None:
        return []
    handler = character.threads
    threads = [t for t in handler.all() if t.target_kind in _PERSON_THREAD_KINDS]
    if not threads:
        return []
    pool = _allies_present(ctx, presence)
    if not pool:
        return []
    found = [(thread, _anchor_hit(thread, pool, None)) for thread in threads]
    hits = [
        (thread, hit[0], hit[2]) for thread, hit in found if hit is not None and hit[0] is not None
    ]
    if not hits:
        return []
    from world.roster.services.npc_lending import played_by_one_account  # noqa: PLC0415

    people = frozenset(
        sheet_id
        for sheet_id in {sheet_id for _, sheet_id, _ in hits}
        if not played_by_one_account(ctx.holder, _body(sheet_id).sheet_data)
    )
    in_danger = _in_trouble_ids(ctx, people) if people else frozenset()
    return [
        KindlingEvidence(
            reason="Someone you have a thread to is in danger here.",
            bond_tier=bond_tier,
            resonance_ids=tuple(resonance.pk for resonance, _ in handler.rows_of(thread)),
        )
        for thread, sheet_id, bond_tier in hits
        if sheet_id in in_danger
    ]


def covenant_in_bad_shape_evidence(
    ctx: SituationContext,
    params: SituationParams,
    presence: _Presence | None = None,
) -> list[KindlingEvidence]:
    """The covenant members here are below the row's ``threshold_percent`` of their health
    together (#5347).

    For each covenant the holder is an active member of, the members of it who are present
    (the holder included) have their health added up against their maximum health, and the
    covenant is in bad shape when the sum is below that percent of the maximum. The evidence
    carries the resonances of the holder's thread to the role she holds in that covenant, so
    the row kindles the resonance of her covenant thread.

    The maintainer's rule (2026-11-29): "if your covenant is in really bad shape (say the
    aggregate health of covenant members present is below a threshold), that should be another
    situation and can kindle the resonance of your covenant thread".
    """
    character = ctx.holder.character
    if character is None or params.threshold_percent is None:
        return []
    handler = character.threads
    role_threads = {
        t.target_covenant_role_id: t
        for t in handler.all()
        if t.target_kind == TargetKind.COVENANT_ROLE
    }
    if not role_threads:
        return []
    held = [
        membership
        for membership in character.covenant_roles.active_memberships
        if membership.covenant_role_id in role_threads
    ]
    if not held:
        return []
    covenants = {membership.covenant_id: membership.covenant_role_id for membership in held}
    here = (presence or _presence(ctx)).everyone
    totals: dict[int, tuple[int, int]] = {}
    for membership in held:
        members = {
            row.character_sheet_id for row in membership.covenant.member_roster.active_memberships
        }
        health = _health_of(members & here).values()
        totals[membership.covenant_id] = (sum(h for h, _ in health), sum(m for _, m in health))
    return [
        KindlingEvidence(
            reason="The covenant members here are in bad shape together.",
            resonance_ids=tuple(
                resonance.pk
                for resonance, _ in handler.rows_of(role_threads[covenants[covenant_id]])
            ),
        )
        for covenant_id, (health, max_health) in totals.items()
        if max_health > 0 and health * 100 < params.threshold_percent * max_health
    ]


def mission_theme_evidence(
    ctx: SituationContext, params: SituationParams
) -> list[KindlingEvidence]:
    """The current mission carries the row's theme; an act must be taking an option that does."""
    theme = params.mission_theme
    if ctx.mission is None or theme is None:
        return []
    if ctx.act is not None:
        option = ctx.act.mission_option
        carries = option is not None and theme in option.cached_themes
    else:
        carries = theme in ctx.mission.template.cached_themes
    return [KindlingEvidence(reason=theme.player_text or theme.name)] if carries else []


def place_charged_evidence(
    ctx: SituationContext, params: SituationParams
) -> list[KindlingEvidence]:
    """The holder's place is charged with ``params.affinity`` at a step that kindles (#3771).

    The evidence carries the rank of the step's ``kindled_strength``. A step with none, a
    holder who is nowhere, or no affinity to read gives nothing. Any act there feeds it.
    """
    from world.magic.services.resonance_charge import place_charge_step  # noqa: PLC0415

    affinity = params.affinity
    character = ctx.holder.character
    room = character.location if character is not None else None
    if affinity is None or room is None:
        return []
    step = place_charge_step(room, affinity)
    if step is None or step.kindled_strength is None:
        return []
    return [
        KindlingEvidence(
            reason=f"This place is charged with {affinity.name} resonance",
            rank=step.kindled_strength.rank,
        )
    ]


#: The finders that read who is here; ``_evaluate`` computes that once and passes it in.
_PRESENCE_SITUATIONS = frozenset(
    {
        Situation.THREAD_ANCHOR_PRESENT,
        Situation.SHARED_FEELING,
        Situation.SOMEONE_IN_TROUBLE,
        Situation.THREAD_TIE_IN_DANGER,
        Situation.COVENANT_IN_BAD_SHAPE,
    }
)

#: The nine kindling situations' finders; each registered evaluator is ``bool(finder(...))``.
KINDLING_EVIDENCE_FINDERS: dict[str, Callable[..., list[KindlingEvidence]]] = {
    Situation.THREAD_ANCHOR_PRESENT: thread_anchor_evidence,
    Situation.OWN_FEELING: own_feeling_evidence,
    Situation.SHARED_FEELING: shared_feeling_evidence,
    Situation.TARGET_IN_STATE_THEY_CAUSED: target_in_state_evidence,
    Situation.SOMEONE_IN_TROUBLE: someone_in_trouble_evidence,
    Situation.MISSION_THEME: mission_theme_evidence,
    Situation.THREAD_TIE_IN_DANGER: thread_tie_in_danger_evidence,
    Situation.COVENANT_IN_BAD_SHAPE: covenant_in_bad_shape_evidence,
    Situation.PLACE_CHARGED: place_charged_evidence,
}


# --- Strength -------------------------------------------------------------------------


def _reached_rank(evidence: KindlingEvidence, tiers: Iterable[KindledStrengthTier]) -> int:
    """The highest rank whose reach the evidence meets. A reach of 0 is never met."""
    best = 0
    for tier in tiers:
        by_bond = tier.min_bond_tier > 0 and evidence.bond_tier >= tier.min_bond_tier
        by_severity = tier.min_severity > 0 and evidence.severity >= tier.min_severity
        if by_bond or by_severity:
            best = max(best, tier.rank)
    return best


@dataclass(frozen=True)
class _Contribution:
    """One source's claim on a resonance: a rank (with a tier row), reasons, maybe a row, and
    the kind of source (#3771)."""

    rank: int
    reasons: tuple[str, ...]
    situation: KindlingSituation | None
    kind: str
    chosen: bool = False


def _row_contribution(
    row: KindlingSituation,
    evidence: list[KindlingEvidence],
    tiers: list[KindledStrengthTier],
    by_rank: dict[int, KindledStrengthTier],
) -> _Contribution | None:
    """The row's strength and reasons, or None when it kindles nothing.

    A row with a ``strength`` kindles at that rank whatever its evidence. Without one, each
    piece of evidence gives its own ``rank``, or else reaches one through its bond tier or
    severity. A rank with no tier row gives nothing for that source.
    """
    scored = [
        (
            row.strength if row.strength is not None else item.rank or _reached_rank(item, tiers),
            item,
        )
        for item in evidence
    ]
    scored = [(rank, item) for rank, item in scored if rank in by_rank]
    if not scored:
        return None
    # Equal reasons go by name: the rows behind them come in whatever order the database gives.
    scored.sort(key=lambda pair: (-pair[0], pair[1].reason))
    reasons = (row.reason_text,) if row.reason_text else tuple(item.reason for _, item in scored)
    return _Contribution(
        rank=scored[0][0],
        reasons=reasons,
        situation=row,
        kind=_SITUATION_KINDS.get(row.situation, KindlingKind.STORY),
        chosen=row.situation in CHOSEN_DEED_SITUATIONS,
    )


def situation_reason(row: KindlingSituation) -> str:
    """The reason a player reads for ``row`` when no live scene is at hand, or "".

    The row's own ``reason_text``, else the player text of its mission theme, which is what
    the panel shows for a theme situation. A situation whose reason needs the scene (an
    anchor's name, a bearer's name) has none to give here.
    """
    if row.reason_text:
        return row.reason_text
    theme = row.mission_theme
    return (theme.player_text or theme.name) if theme is not None else ""


def _effective_params(row: KindlingSituation, resonance: Resonance) -> SituationParams:
    """The row's params; the feeling situations fall back to the resonance's ``feeling``, and
    ``PLACE_CHARGED`` reads the resonance's affinity."""
    params = row.params
    if row.situation == Situation.PLACE_CHARGED:
        return cast("SituationParams", replace(params, affinity=resonance.affinity))
    if row.situation in _FEELING_SITUATIONS and params.condition_property is None:
        return replace(params, condition_property=resonance.feeling)
    return params


@dataclass
class _Evaluation:
    """The locals of one ``kindled_resonances`` call: the context, who is here (read once),
    and what each (situation, params) pair found. Thrown away when the call returns."""

    ctx: SituationContext
    check: SituationCheck
    presence: _Presence | None
    found: dict[tuple[str, SituationParams], list[KindlingEvidence]]

    def evidence(self, situation: str, params: SituationParams) -> list[KindlingEvidence]:
        """What made the situation hold; empty when it does not. Asked once per pair, so an
        affinity row shared by several resonances costs one read."""
        key = (situation, params)
        if key not in self.found:
            self.found[key] = self._read(situation, params)
        return self.found[key]

    def _read(self, situation: str, params: SituationParams) -> list[KindlingEvidence]:
        finder = KINDLING_EVIDENCE_FINDERS.get(situation)
        if finder is not None:
            if situation in _PRESENCE_SITUATIONS:
                return finder(self.ctx, params, presence=self.presence)
            return finder(self.ctx, params)
        if self.check.holds(situation, params, self.ctx.holder):
            return [KindlingEvidence(reason=Situation(situation).label)]
        return []


def _live_kindlings(sheet: CharacterSheet) -> list[Kindling]:
    """Rally, GM and moment kindlings for the sheet's active fight or its active scene."""
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    owners: list[CombatEncounter | Scene] = [
        row.encounter
        for row in sheet.cached_combat_participations
        if row.encounter.completed_at is None
    ]
    character = sheet.character
    scene = get_active_scene(character.location) if character is not None else None
    if scene is not None:
        owners.append(scene)
    return [
        kindling
        for owner in owners
        for kindling in owner.cached_kindlings
        if kindling.character_sheet_id == sheet.pk
    ]


#: What a player reads for a moment a roll at long odds kindled, when no row has text.
LONG_ODDS_REASON = "A roll at long odds"


def _live_reason(kindling: Kindling, viewer: CharacterSheet) -> str:
    if kindling.source == KindlingSource.RALLY:
        by_id = kindling.kindled_by_id
        name = shown_names(viewer, [by_id]).get(by_id) if by_id is not None else None
        return f"{name} rallied you" if name else "An ally rallied you"
    if kindling.source == KindlingSource.MOMENT:
        # No query: the long-odds rows are a list cached on the resonance.
        for row in kindling.resonance.cached_long_odds_rows:
            if row.reason_text:
                return row.reason_text
        return LONG_ODDS_REASON
    return "The GM has kindled it"


# --- Public API -----------------------------------------------------------------------


def _in_model_order(resonances: Iterable[Resonance]) -> list[Resonance]:
    """The resonances in their model's own order: affinity, then name."""
    return sorted(resonances, key=lambda resonance: (resonance.affinity.name, resonance.name))


def _held_resonances(sheet: CharacterSheet) -> list[Resonance]:
    """The resonances the sheet has a ``CharacterResonance`` row for."""
    return _in_model_order(held.resonance for held in sheet.cached_resonances)


def _active_situations() -> list[KindlingSituation]:
    """Every active kindling row, in the model's own order. The table is kept whole."""
    rows = KindlingSituation.objects.cached_all(
        "condition_property", "mission_theme", "resonance__affinity"
    )
    return sorted(
        (row for row in rows if row.is_active), key=lambda row: (row.display_order, row.pk)
    )


def _named_unheld_resonances(held_ids: set[int]) -> list[Resonance]:
    """Each Celestial or Abyssal resonance an active row names directly that she does not hold.

    Never a Primal one: Primal is what she feels, so it kindles only for its holder (#5327).
    """
    named = {row.resonance for row in _active_situations() if row.resonance is not None}
    return _in_model_order(
        resonance
        for resonance in named
        if resonance.pk not in held_ids and resonance.affinity.name != AFFINITY_PRIMAL
    )


def kindled_resonances(
    sheet: CharacterSheet,
    *,
    resolution: object | None = None,
    mission: MissionInstance | None = None,
    act: KindlingAct | None = None,
    include_named_unheld: bool = False,
) -> list[KindledResonance]:
    """One entry per resonance the character holds, kindled or not.

    "Holds" is a ``CharacterResonance`` row (the character is associated with the resonance;
    the same identity ``CharacterSheet.cached_resonances`` and the drift code use). The list
    follows the resonance model's own ordering (affinity, then name).

    ``resolution`` is the live round context in a fight (or ``None``), ``mission`` the live
    ``MissionInstance`` for a mission check, and ``act`` the act to test: with an act, a
    situation counts only if that act feeds it (see the module docstring). Rally and GM
    ``Kindling`` rows for the character's active fight or scene count at their stored
    strength whatever the act.

    ``include_named_unheld`` adds, after the held ones, each Celestial or Abyssal resonance
    that an active row names directly and the character does not hold (#5327). Such an entry
    carries ``fed_*`` from every row that names it, so it can be suggested beside an act, and
    ``chosen_*`` from the chosen-deed rows (``CHOSEN_DEED_SITUATIONS``) alone, which are the
    only rows that pay. A Primal resonance is never added: it is what she feels, so it
    kindles only for its holder. A situation for a whole affinity names no single resonance,
    so it feeds held resonances only. Only the earn path and the mission preview ask for
    this; the panel and the casts read held resonances only.
    """
    resonances = _held_resonances(sheet)
    unheld_ids: frozenset[int] = frozenset()
    if include_named_unheld:
        named = _named_unheld_resonances({resonance.pk for resonance in resonances})
        unheld_ids = frozenset(resonance.pk for resonance in named)
        resonances.extend(named)
    return _evaluate_acts(
        sheet,
        resonances,
        [act],
        resolution=resolution,
        mission=mission,
        direct_only=unheld_ids,
    )[0]


@dataclass(frozen=True)
class KindlingContext:
    """The live surroundings a kindling read needs when no caller supplies them.

    ``resolution`` is a ``CombatRoundContext`` for the sheet's active fight (or None) and
    ``mission`` the sheet's newest ACTIVE ``MissionInstance`` she takes part in (or None).
    """

    resolution: object | None = None
    mission: MissionInstance | None = None


def active_mission_for(sheet: CharacterSheet) -> MissionInstance | None:
    """The newest ACTIVE ``MissionInstance`` the sheet takes part in, or None."""
    from world.missions.constants import MissionStatus  # noqa: PLC0415

    return max(
        (
            row.instance
            for row in sheet.cached_mission_participations
            if row.instance.status == MissionStatus.ACTIVE
        ),
        key=lambda instance: instance.pk,
        default=None,
    )


def kindling_context_for(sheet: CharacterSheet) -> KindlingContext:
    """Build the live fight and mission context for ``sheet``, for any read outside a roll.

    A panel, a telnet list or a Dig deep read has no round of its own, so this finds the
    character's active combat participant (``resolve_combat_round_context``: ACTIVE in a
    live encounter, newest first) and the newest ACTIVE mission she participates in. A caller
    that already holds a round context (a cast, a pull) passes its own to ``kindled_for`` /
    ``kindled_resonances`` instead.
    """
    from world.combat.round_context import resolve_combat_round_context  # noqa: PLC0415

    return KindlingContext(
        resolution=resolve_combat_round_context(sheet), mission=active_mission_for(sheet)
    )


def kindled_resonances_now(sheet: CharacterSheet) -> list[KindledResonance]:
    """``kindled_resonances`` read in the character's live fight and mission (no act).

    What the "Your resonances" panel and telnet ``resonances`` show; the same context a
    surge or a cast reads, so the panel never disagrees with what happens. Kindled rows come
    first, strongest first; the rest follow in the resonance model's own order.
    """
    context = kindling_context_for(sheet)
    rows = kindled_resonances(sheet, resolution=context.resolution, mission=context.mission)
    return sorted(rows, key=lambda row: -row.tier.rank if row.tier is not None else 1)


def kindled_tiers(
    sheet: CharacterSheet,
    *,
    resolution: object | None = None,
    mission: MissionInstance | None = None,
) -> dict[int, KindledStrengthTier]:
    """Resonance id -> its strength tier, for each held resonance that is kindled now.

    One ``kindled_resonances`` pass; a pull reads it once and looks every payer up in it.
    """
    return {
        entry.resonance.pk: entry.tier
        for entry in kindled_resonances(sheet, resolution=resolution, mission=mission)
        if entry.tier is not None
    }


def kindled_for(
    sheet: CharacterSheet,
    resonance: Resonance,
    *,
    resolution: object | None = None,
    mission: MissionInstance | None = None,
    act: KindlingAct | None = None,
) -> KindledResonance:
    """The kindling answer for one resonance (a payer or a named ally resonance).

    Evaluated whether or not the sheet holds a row for it; the caller decides who may name it.
    """
    return _evaluate(sheet, [resonance], resolution=resolution, mission=mission, act=act)[0]


def kindled_strength_now(
    sheet: CharacterSheet, resonance: Resonance, *, resolution: object | None = None
) -> KindledStrengthTier | None:
    """The strength row ``resonance`` is kindled at for the character now, or None.

    None unless she holds the resonance (``sheet.cached_resonances``). Read in her live
    fight and mission (``kindling_context_for``) with no act, the same context the "Your
    resonances" panel, a cast and giving in to Fury read, so they never disagree. A caller
    that already holds the round it is resolving in passes it as ``resolution`` and the
    fight is not looked up again; her mission is still her newest active one.
    """
    if not any(held.resonance_id == resonance.pk for held in sheet.cached_resonances):
        return None
    if resolution is None:
        context = kindling_context_for(sheet)
        resolution, mission = context.resolution, context.mission
    else:
        mission = active_mission_for(sheet)
    return kindled_for(sheet, resonance, resolution=resolution, mission=mission).tier


def kindled_for_each(
    sheet: CharacterSheet,
    resonances: list[Resonance],
    *,
    resolution: object | None = None,
    mission: MissionInstance | None = None,
) -> list[KindledResonance]:
    """``kindled_for`` for many resonances at once, one answer per resonance in order.

    The strengths, rows and Rally and GM kindlings are read once for the whole list.
    """
    return _evaluate(sheet, resonances, resolution=resolution, mission=mission, act=None)


def _evaluate(
    sheet: CharacterSheet,
    resonances: list[Resonance],
    *,
    resolution: object | None,
    mission: MissionInstance | None,
    act: KindlingAct | None,
) -> list[KindledResonance]:
    return _evaluate_acts(sheet, resonances, [act], resolution=resolution, mission=mission)[0]


def kindled_resonances_for_acts(
    sheet: CharacterSheet,
    acts: list[KindlingAct],
    *,
    resolution: object | None = None,
    mission: MissionInstance | None = None,
    include_named_unheld: bool = False,
) -> list[list[KindledResonance]]:
    """``kindled_resonances`` once per act, reading the strengths, rows and Rally and GM
    kindlings once for all of them (a beat with many options asks this once)."""
    resonances = _held_resonances(sheet)
    unheld_ids: frozenset[int] = frozenset()
    if include_named_unheld:
        named = _named_unheld_resonances({resonance.pk for resonance in resonances})
        unheld_ids = frozenset(resonance.pk for resonance in named)
        resonances.extend(named)
    return _evaluate_acts(
        sheet, resonances, acts, resolution=resolution, mission=mission, direct_only=unheld_ids
    )


def _evaluate_acts(  # noqa: PLR0913 - the shared reads plus which resonances are direct-only
    sheet: CharacterSheet,
    resonances: list[Resonance],
    acts: list[KindlingAct | None],
    *,
    resolution: object | None,
    mission: MissionInstance | None,
    direct_only: frozenset[int] = frozenset(),
) -> list[list[KindledResonance]]:
    if not resonances:
        return [[] for _ in acts]
    tiers = sorted(KindledStrengthTier.objects.cached_all(), key=lambda tier: tier.rank)
    by_rank = {tier.rank: tier for tier in tiers}
    wanted = {resonance.pk for resonance in resonances}
    affinities = {resonance.affinity_id for resonance in resonances}
    rows = [
        row
        for row in _active_situations()
        if row.resonance_id in wanted
        or row.for_affinity_id in affinities
        or row.situation in THREAD_KINDLING_SITUATIONS
    ]
    live = _live_kindlings(sheet)
    # Who is here does not depend on the act, so it is read once for all of them.
    presence = (
        _presence(
            SituationContext(
                holder=sheet, subject=sheet, target=None, resolution=resolution, mission=mission
            )
        )
        if any(row.situation in _PRESENCE_SITUATIONS for row in rows)
        else None
    )
    return [
        _evaluate_act(
            sheet,
            resonances,
            act,
            rows=rows,
            live=live,
            tiers=tiers,
            by_rank=by_rank,
            presence=presence,
            resolution=resolution,
            mission=mission,
            direct_only=direct_only,
        )
        for act in acts
    ]


def _row_reaches(row: KindlingSituation, resonance: Resonance, *, held: bool) -> bool:
    """Whether a kindling row can feed *resonance*: a row that names it, or one for its whole
    affinity when the character holds it."""
    if row.situation in THREAD_KINDLING_SITUATIONS:
        # A thread row names no resonance: it kindles the ones its evidence carries, and
        # only for a character who holds them.
        return held
    names_it = row.resonance_id == resonance.pk
    if not held:
        return names_it
    return names_it or row.for_affinity_id == resonance.affinity_id


def _resonance_contributions(  # noqa: PLR0913 - one resonance's share of the act's reads
    resonance: Resonance,
    sheet: CharacterSheet,
    *,
    rows: list[KindlingSituation],
    live: list[Kindling],
    tiers: list[KindledStrengthTier],
    by_rank: dict[int, KindledStrengthTier],
    evaluation: _Evaluation,
    direct_only: frozenset[int],
) -> list[_Contribution]:
    """What feeds one resonance in one act: the rows that name it or cover its affinity, then
    the live kindlings on it. A resonance id in ``direct_only`` is one the character does not
    hold: it is fed only by the rows that name it, never by a row for its whole affinity."""
    held = resonance.pk not in direct_only
    contributions: list[_Contribution] = []
    for row in rows:
        if not _row_reaches(row, resonance, held=held):
            continue
        from_thread = row.situation in THREAD_KINDLING_SITUATIONS
        evidence = evaluation.evidence(row.situation, _effective_params(row, resonance))
        if from_thread:
            evidence = [item for item in evidence if resonance.pk in item.resonance_ids]
        contribution = _row_contribution(row, evidence, tiers, by_rank) if evidence else None
        if contribution is not None:
            contributions.append(contribution)
    contributions.extend(
        _Contribution(
            rank=k.strength, reasons=(_live_reason(k, sheet),), situation=None, kind=k.source
        )
        for k in live
        if k.resonance_id == resonance.pk and k.strength in by_rank
    )
    return contributions


def _evaluate_act(  # noqa: PLR0913 - the shared reads and the one act's context
    sheet: CharacterSheet,
    resonances: list[Resonance],
    act: KindlingAct | None,
    *,
    rows: list[KindlingSituation],
    live: list[Kindling],
    tiers: list[KindledStrengthTier],
    by_rank: dict[int, KindledStrengthTier],
    presence: _Presence | None,
    resolution: object | None,
    mission: MissionInstance | None,
    direct_only: frozenset[int] = frozenset(),
) -> list[KindledResonance]:
    """One act's answer per resonance. A resonance id in ``direct_only`` is fed only by the
    rows that name it, never by a row for its whole affinity."""
    target = act.target if act is not None else None
    ctx = SituationContext(
        holder=sheet,
        subject=sheet,
        target=target,
        resolution=resolution,
        mission=mission,
        act=act,
    )
    check = SituationCheck(
        subject=sheet, target=target, resolution=resolution, mission=mission, act=act
    )
    evaluation = _Evaluation(
        ctx=ctx,
        check=check,
        presence=presence,
        found={},
    )

    results: list[KindledResonance] = []
    for resonance in resonances:
        contributions = _resonance_contributions(
            resonance,
            sheet,
            rows=rows,
            live=live,
            tiers=tiers,
            by_rank=by_rank,
            evaluation=evaluation,
            direct_only=direct_only,
        )
        results.append(_result(resonance, contributions, by_rank))
    return results


def _combined_tier(
    contributions: list[_Contribution], by_rank: dict[int, KindledStrengthTier]
) -> KindledStrengthTier | None:
    """The strength ``contributions`` reach together (#3771), or None for none of them.

    The strongest of each kind of source counts and the kinds add. The sum reads as the highest
    written rank at or below it, so it never passes the highest strength staff have written.
    """
    strongest: dict[str, int] = {}
    for contribution in contributions:
        strongest[contribution.kind] = max(contribution.rank, strongest.get(contribution.kind, 0))
    if not strongest:
        return None
    total = sum(strongest.values())
    return by_rank[max(rank for rank in by_rank if rank <= total)]


def _kind_reasons(ordered: list[_Contribution]) -> tuple[str, ...]:
    """The strongest reason of each kind of source, from contributions ordered strongest first."""
    strongest: dict[str, str] = {}
    for contribution in ordered:
        strongest.setdefault(contribution.kind, contribution.reasons[0])
    return tuple(dict.fromkeys(strongest.values()))


def _result(
    resonance: Resonance,
    contributions: list[_Contribution],
    by_rank: dict[int, KindledStrengthTier],
) -> KindledResonance:
    if not contributions:
        return KindledResonance(resonance=resonance, tier=None, reasons=(), situations=())
    ordered = sorted(contributions, key=lambda c: -c.rank)  # stable: row order breaks ties
    fed = [c for c in ordered if c.situation is not None]
    chosen = [c for c in fed if c.chosen]
    return KindledResonance(
        resonance=resonance,
        tier=_combined_tier(ordered, by_rank),
        reasons=_kind_reasons(ordered),
        situations=tuple(c.situation for c in fed),
        fed_tier=_combined_tier(fed, by_rank),
        fed_reasons=_kind_reasons(fed),
        chosen_tier=by_rank[chosen[0].rank] if chosen else None,
        chosen_situation=chosen[0].situation if chosen else None,
        chosen_reasons=tuple(dict.fromkeys(reason for c in chosen for reason in c.reasons)),
        unplaced_tier=_combined_tier([c for c in ordered if c.kind != KindlingKind.PLACE], by_rank),
    )


# --- Writes: a Rally or a GM names a resonance ----------------------------------------


def holds_resonance(sheet: CharacterSheet, resonance: Resonance) -> bool:
    """Whether the sheet holds ``resonance`` (a ``CharacterResonance`` row)."""
    return any(held.resonance_id == resonance.pk for held in sheet.cached_resonances)


def held_resonance_names(sheet_ids: Iterable[int]) -> dict[int, list[tuple[int, str]]]:
    """Sheet id -> ``(resonance id, name)`` for each resonance the sheet holds, in one query.

    Names only, in the resonance model's own order (affinity, then name): what a Rally's
    picker lists for an ally, never an amount or whether it is kindled.
    """
    held: dict[int, list[tuple[int, str]]] = {}
    rows = (
        Resonance.objects.filter(character_resonances__character_sheet_id__in=list(sheet_ids))
        .values_list("character_resonances__character_sheet_id", "pk", "name")
        .order_by("affinity__pk", "name")
    )
    for sheet_id, pk, name in rows:
        held.setdefault(sheet_id, []).append((pk, name))
    return held


def record_rally_kindling(
    *,
    ally: CharacterSheet,
    resonance: Resonance,
    rallier: CharacterSheet,
    encounter: CombatEncounter,
    outcome: CheckOutcome | None,
) -> Kindling | None:
    """Write the kindling a Rally's roll earns the ally's resonance for this fight.

    The strength is the ``RallyKindlingStrength`` row for the roll's outcome; an outcome with
    no row (a failure, say) writes nothing. The ally keeps one Rally row per resonance per
    fight: a second Rally raises its strength if the roll earned a stronger one and otherwise
    leaves it. A resonance already kindled by a situation or a GM gets the row too, because
    encouragement is its own kind of kindling and the kinds add (#3771).
    """
    if outcome is None:
        return None
    award = RallyKindlingStrength.objects.filter(outcome_tier=outcome).first()
    if award is None:
        return None
    existing = Kindling.objects.filter(
        character_sheet=ally,
        resonance=resonance,
        encounter=encounter,
        source=KindlingSource.RALLY,
    ).first()
    if existing is not None:
        if award.strength > existing.strength:
            existing.strength = award.strength
            existing.kindled_by = rallier
            existing.save(update_fields=["strength", "kindled_by"])
        return existing
    return Kindling.objects.create(
        character_sheet=ally,
        resonance=resonance,
        strength=award.strength,
        source=KindlingSource.RALLY,
        encounter=encounter,
        kindled_by=rallier,
    )


def kindle_by_gm(
    *,
    sheet: CharacterSheet,
    resonance: Resonance,
    tier: KindledStrengthTier,
    scene: Scene,
    gm: CharacterSheet | None,
) -> Kindling:
    """A GM kindles ``resonance`` on the character for this scene at the strength ``tier``.

    One GM row per character, resonance and scene; kindling it again sets the new strength.
    """
    existing = Kindling.objects.filter(
        character_sheet=sheet, resonance=resonance, scene=scene, source=KindlingSource.GM
    ).first()
    if existing is not None:
        existing.strength = tier.rank
        existing.kindled_by = gm
        existing.save(update_fields=["strength", "kindled_by"])
        return existing
    return Kindling.objects.create(
        character_sheet=sheet,
        resonance=resonance,
        strength=tier.rank,
        source=KindlingSource.GM,
        scene=scene,
        kindled_by=gm,
    )


def _active_encounter_id(sheet: CharacterSheet) -> int | None:
    """The id of the open fight the sheet is an active fighter in, or None."""
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415

    return (
        CombatParticipant.objects.filter(
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
            encounter__completed_at__isnull=True,
        )
        .order_by("-encounter_id")
        .values_list("encounter_id", flat=True)
        .first()
    )


def _moment_scope(sheet: CharacterSheet) -> tuple[Scene | None, int | None] | None:
    """Where a moment kindling lives: the active scene of her location, else her open fight.

    Returns (scene, None) or (None, encounter id), or None when she is in neither.
    """
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    character = sheet.character
    scene = get_active_scene(character.location) if character is not None else None
    if scene is not None:
        return scene, None
    encounter_id = _active_encounter_id(sheet)
    return (None, encounter_id) if encounter_id is not None else None


def _raise_moment(row: Kindling, wanted: int) -> None:
    """Raise a stored moment to ``wanted`` when that is higher; it is never lowered."""
    if wanted > row.strength:
        row.strength = wanted
        row.save(update_fields=["strength"])


def kindle_moments(
    sheet: CharacterSheet,
    strengths: Mapping[Resonance, int | None],
) -> list[Kindling]:
    """Kindle each resonance on the character as a moment (#5614): the one writer of the rows.

    ``strengths`` gives each resonance the strength asked for, or None for the lowest. The
    kindlings live where the character is: the active scene of her location, else her open
    fight. With neither, or with no strength tier written at all, nothing is written and the
    list is empty. One row of source ``MOMENT`` is kept per character, resonance and scope. It
    is made at the larger of the lowest written rank and the strength asked for, and a later
    call raises it when that strength is higher and never lowers it.

    The scope and the rows already there are read once, whatever the number of resonances.
    """
    if not strengths:
        return []
    lowest = KindledStrengthTier.objects.order_by("rank").values_list("rank", flat=True).first()
    scope = _moment_scope(sheet) if lowest is not None else None
    if lowest is None or scope is None:
        return []
    scene, encounter_id = scope
    existing = {
        row.resonance_id: row
        for row in Kindling.objects.filter(
            character_sheet=sheet,
            resonance__in=list(strengths),
            source=KindlingSource.MOMENT,
            scene=scene,
            encounter_id=encounter_id,
        )
    }
    kindled: list[Kindling] = []
    for resonance, strength in strengths.items():
        wanted = max(lowest, strength or lowest)
        row = existing.get(resonance.pk)
        if row is None:
            row = Kindling.objects.create(
                character_sheet=sheet,
                resonance=resonance,
                strength=wanted,
                source=KindlingSource.MOMENT,
                scene=scene,
                encounter_id=encounter_id,
            )
        else:
            _raise_moment(row, wanted)
        kindled.append(row)
    return kindled


def _moment_table_strength(outcome: CheckOutcome | None) -> int | None:
    """What a roll's result gives in the Rally strength table, or None when it has no row.

    A result with no row of its own gives None, so it kindles at the lowest rank: the tier
    rule (``nearest_tier_row``) reads a lower row only for a tier above Critical Success.
    """
    if outcome is None:
        return None
    row = nearest_tier_row(RallyKindlingStrength.objects.all(), outcome)
    return row.strength if row is not None else None


def kindle_long_odds(
    sheet: CharacterSheet, chance_percent: float, outcome: CheckOutcome | None
) -> list[Kindling]:
    """Kindle the resonances a roll at long odds reaches (#5614).

    ``chance_percent`` is the roll's chance of success, 0 to 100. For each resonance in her
    aura, the active long-odds rows that reach it and whose ``threshold_percent`` is at or
    above the chance count. When any do, the resonance is kindled at the higher of the
    strongest such row's ``strength`` and what the result gives in the Rally table. No query
    runs when no row reaches any resonance, and the reads do not grow with the number of
    resonances reached.
    """
    reached: dict[Resonance, int] = {}
    for held in sheet.cached_resonances:
        resonance = held.resonance
        strengths = [
            row.strength or 0
            for row in resonance.cached_long_odds_rows
            if row.threshold_percent is not None and row.threshold_percent >= chance_percent
        ]
        if strengths:
            reached[resonance] = max(strengths)
    if not reached:
        return []
    table_strength = _moment_table_strength(outcome) or 0
    return kindle_moments(
        sheet,
        {resonance: max(strength, table_strength) for resonance, strength in reached.items()},
    )


# --- Earning: a deed on a kindling situation --------------------------------------------


def lowest_success_outcome() -> CheckOutcome | None:
    """The plainest successful roll result: the ``CheckOutcome`` with the lowest positive
    ``success_level`` (lowest pk on a tie), or None when none is authored.

    An act with no roll of its own (covering an ally, an auto-succeeding approach) earns at
    this tier's ``KindledDeedAward``.
    """
    from world.traits.models import CheckOutcome  # noqa: PLC0415

    return CheckOutcome.objects.filter(success_level__gt=0).order_by("success_level", "pk").first()


def sheet_name(viewer: CharacterSheet, sheet: CharacterSheet | None) -> str | None:
    """The name ``viewer`` knows ``sheet``'s character by, or None for no sheet or no persona."""
    if sheet is None:
        return None
    return shown_names(viewer, [sheet.pk]).get(sheet.pk)


def act_label(what: str, target_name: str | None = None, joiner: str = " ") -> str:
    """An act in the player's own words: ``what`` and, when there is one, who it was aimed at.

    "Struck Mira" (``joiner`` a space) or "Pyromancy on Mira" (``joiner=" on "``). The label
    is what a kindled-deed grant records, so keep ``what`` to the act's own name.
    """
    return f"{what}{joiner}{target_name}" if target_name else what


def award_scene_act(  # noqa: PLR0913 - the act, its roll's outcome and check type
    initiator: CharacterSheet,
    target: CharacterSheet | None,
    technique: Technique | None,
    outcome: CheckOutcome | None,
    *,
    action_name: str = "",
    check_type: CheckType | None = None,
    extra_traits: tuple[ExtraTraitTerm, ...] = (),
) -> list[ResonanceGrant]:
    """Earn what a scene act feeds (#5124), scaled by its roll: the one place a scene act's
    kind is decided.

    An act made with a ``technique`` is a TECHNIQUE act and any other is a SOCIAL act. A
    beneficial technique on someone else aids them. The deed is labelled by the technique's
    name, else by ``action_name`` (the scene action's own name). ``check_type`` is the
    act's own roll, whose stat the bonus resonance check borrows (#5308), and
    ``extra_traits`` the terms that roll added to it: a magic check carries its Path's
    stats there (#5394), so a caller whose roll added terms passes them.
    """
    from world.magic.services.hostility import is_technique_hostile  # noqa: PLC0415

    what = technique.name if technique is not None else action_name
    return award_kindled_deeds(
        initiator,
        act=KindlingAct(
            kind=KindlingActKind.TECHNIQUE if technique else KindlingActKind.SOCIAL,
            target=target,
            aids=technique is not None
            and target is not None
            and target != initiator
            and not is_technique_hostile(technique),
            label=act_label(what, sheet_name(initiator, target), " on " if technique else " "),
            category=technique.action_category if technique is not None else "",
            check_type=check_type,
            extra_traits=extra_traits,
        ),
        outcome=outcome,
        act_check_type=check_type,
    )


def get_kindling_config() -> KindlingConfig:
    """Get-or-create the kindling config singleton (pk=1), so the defaults apply with no row."""
    config = KindlingConfig.objects.cached_singleton()
    if config is None:
        config, _ = KindlingConfig.objects.get_or_create(pk=1)
    return config


# The fatigue pool a gain from an act of each kind charges, when the call site names none. A
# technique act names its own ``action_category`` at the site; this is only the fallback.
_KIND_FATIGUE_CATEGORY: dict[str, str] = {
    KindlingActKind.ATTACK: ActionCategory.PHYSICAL,
    KindlingActKind.DEFEND: ActionCategory.PHYSICAL,
    KindlingActKind.AID: ActionCategory.PHYSICAL,
    KindlingActKind.TECHNIQUE: ActionCategory.PHYSICAL,
    KindlingActKind.SOCIAL: ActionCategory.SOCIAL,
    KindlingActKind.MISSION_OPTION: ActionCategory.SOCIAL,
    KindlingActKind.OTHER: ActionCategory.PHYSICAL,
}


def act_fatigue_category(act: KindlingAct) -> str:
    """The fatigue pool (an ``ActionCategory`` value) a gain from ``act`` charges.

    The category the call site passed, else the one the act's kind implies: attacks, defenses
    and aid are physical, social acts and mission options are social (#5327).
    """
    return act.category or _KIND_FATIGUE_CATEGORY.get(act.kind, ActionCategory.PHYSICAL)


def award_kindled_deeds(  # noqa: PLR0913 - keyword-only: the act, its roll and its surroundings
    sheet: CharacterSheet,
    *,
    act: KindlingAct,
    outcome: CheckOutcome | None,
    resolution: object | None = None,
    mission: MissionInstance | None = None,
    context: KindlingContext | None = None,
    act_check_type: CheckType | None = None,
) -> list[ResonanceGrant]:
    """Pay each resonance an authored choice names, and record the act so it can be marked.

    Called once after a player character's roll resolves, with the roll's result tier (an act
    with no roll of its own passes ``lowest_success_outcome()``). Only a deed she chose pays
    (#5327): a resonance a chosen-deed row (``CHOSEN_DEED_SITUATIONS``: a mission option's
    theme) fed with this act in context earns ``KindledDeedAward(outcome).amount x
    earn_percent / 100`` of that row's strength, rounded down, at once and in full as one
    ``KINDLED_DEED`` grant naming the row, whether or not she holds the resonance and whatever
    its affinity, except a Primal one she lacks. Every other situation only suggests: it
    never pays, whether the resonance is Primal, Celestial or Abyssal and in her aura or not.
    No award row for the tier, no strength tier or a share of 0 pays nothing. Non-player
    characters earn and record nothing.

    When no chosen deed paid, the act is written down as one ``RecordedAct`` with a
    ``RecordedActSuggestion`` for each resonance a situation reached (its strength and first
    reason), for her player to point a mark at, and her unmarked acts older than
    ``KindlingConfig.recorded_act_days`` are pruned. The recorded act keeps the stat of a roll
    that added its stat as a term (``RecordedAct.stat``), so a later mark borrows it.

    The bonus resonance check (#5308) rolls once per affinity the act pays, with the stat of
    the act's own roll (``act_check_type``, else ``act.check_type``, passed by the callers that
    hold one) or, when none is passed, the stat staff set for kindled deeds; its percent grows
    the grant. That stat is the heaviest across the check type's rows and the terms the roll
    added (``act.extra_traits``): a magic check carries its Path's stats as terms (#5394).

    With neither ``resolution`` nor ``mission`` given the sheet's own live fight and mission
    are read. A caller that knows its surroundings and has no round (a standoff is a
    negotiation, round zero) passes ``context``, which is used as it stands, a ``None``
    resolution included. Each grant is told to the actor alone ("You earned ...") once the
    surrounding transaction commits, through a private narrative message that reports the
    amount the ledger recorded after the earn rate. Returns the grants written.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    if outcome is None:
        return []
    # The one-row award lookup comes first: an NPC attack calls this for every strike. A
    # tier above Critical Success with no row reads the nearest lower success tier's (#5381).
    award = nearest_tier_row(KindledDeedAward.objects.all(), outcome)
    if award is None or not is_player_character(sheet):
        return []
    if context is None and resolution is None and mission is None:
        context = kindling_context_for(sheet)
    if context is not None:
        resolution, mission = context.resolution, context.mission
    entries = kindled_resonances(
        sheet,
        resolution=resolution,
        mission=mission,
        act=act,
        include_named_unheld=True,
    )
    check_type = act_check_type if act_check_type is not None else act.check_type
    chosen = [
        entry
        for entry in entries
        if entry.chosen_tier is not None
        and entry.chosen_situation is not None
        and award.amount * entry.chosen_tier.earn_percent // 100 > 0
    ]
    stat = act_stat(check_type, act.extra_traits) if check_type is not None and chosen else None
    bonuses: dict[int, GainBonus] = {}
    grants: list[ResonanceGrant] = []
    for entry in chosen:
        affinity = entry.resonance.affinity
        if affinity.pk not in bonuses:
            bonuses[affinity.pk] = roll_gain_bonus(
                sheet, affinity, source=GainSource.KINDLED_DEED, stat=stat
            )
        _earn_kindled_entry(sheet, entry, award.amount, act, grants, bonuses[affinity.pk])
    if not grants:
        _record_act(sheet, act, outcome, check_type, entries)
    return grants


def _act_phrase(
    sheet: CharacterSheet, target: CharacterSheet | None, label: str, fallback: str
) -> str:
    """``label`` without the name of ``target``, or "" when it names no such person.

    The label was built with the target's name as ``sheet`` knows them (``act_label``), so it
    ends in that name. A reader of the pose shows the phrase and the target named as that
    reader knows them (``pose_marks``). An act aimed at no one, or at a target with no sheet (a
    game-run monster, whose name is no secret), has no phrase and shows its label as it is.
    """
    name = sheet_name(sheet, target)
    if not name or not label.endswith(name):
        return ""
    # A label that was only the name (an act with no action name) falls back to the act's kind,
    # so the phrase is never empty for a targeted act and the name never leaks through the label.
    return label[: -len(name)].strip() or fallback


def _term_stat(check_type: CheckType | None, act: KindlingAct) -> Trait | None:
    """The stat of the act's own roll when that roll added a stat as a term, else None (#5394).

    A magic check adds its Path's stats as terms, and a term is not kept by the check type,
    so a recorded act stores this stat for the mark that comes later. None for an act with
    no check type or no stat term: its check type's own rows say the stat, and marking reads
    them then. With a stat term this is ``act_stat`` over the check type and the terms, which
    costs one query; otherwise none.
    """
    if check_type is None:
        return None
    if not any(term.trait.trait_type == TraitType.STAT for term in act.extra_traits):
        return None
    return act_stat(check_type, act.extra_traits)


def _record_act(
    sheet: CharacterSheet,
    act: KindlingAct,
    outcome: CheckOutcome,
    check_type: CheckType | None,
    entries: list[KindledResonance],
) -> None:
    """Write ``act`` down for her player to mark, then prune her acts that waited too long.

    One ``RecordedAct`` and one suggestion per resonance a situation reached (``fed_tier``),
    written strongest first so the oldest suggestion row is the strongest. The act's label is
    the one a deed grant records. The act's stat is stored only when its roll added the stat
    as a term (``_term_stat``). Her unmarked acts older than ``recorded_act_days`` go in one
    delete; a marked act is never pruned, because its grant keeps it.
    """
    from datetime import timedelta  # noqa: PLC0415

    from django.db import transaction  # noqa: PLC0415
    from django.utils import timezone  # noqa: PLC0415

    from world.relationships.faces import presented_face  # noqa: PLC0415

    suggested = sorted(
        (entry for entry in entries if entry.fed_tier is not None),
        key=lambda entry: -entry.fed_tier.rank,
    )
    kind_label = KindlingActKind(act.kind).label if act.kind in KindlingActKind.values else act.kind
    label = act.label or kind_label
    with transaction.atomic():
        recorded = RecordedAct.objects.create(
            character_sheet=sheet,
            label=label[:200],
            act_phrase=_act_phrase(sheet, act.target, label, kind_label)[:200],
            outcome=outcome,
            check_type=check_type,
            stat=_term_stat(check_type, act),
            target_sheet=act.target,
            target_persona=None if act.target is None else presented_face(act.target),
            fatigue_category=act_fatigue_category(act),
        )
        RecordedActSuggestion.objects.bulk_create(
            RecordedActSuggestion(
                act=recorded,
                resonance=entry.resonance,
                strength=entry.fed_tier,
                reason=(entry.fed_reasons[0] if entry.fed_reasons else "")[:300],
            )
            for entry in suggested
        )
        cutoff = timezone.now() - timedelta(days=get_kindling_config().recorded_act_days)
        RecordedAct.objects.filter(
            character_sheet=sheet, marked_grant__isnull=True, created_at__lt=cutoff
        ).delete()


def _earn_kindled_entry(  # noqa: PLR0913 - the sheet, the entry and the shared earn inputs
    sheet: CharacterSheet,
    entry: KindledResonance,
    award_amount: int,
    act: KindlingAct,
    grants: list[ResonanceGrant],
    gain_bonus: GainBonus,
) -> None:
    """Earn one chosen resonance's share of a deed and tell the actor once it commits.

    Appends the grant ``grant_resonance`` writes to ``grants``. A resonance no authored
    choice named, or one whose earn rate rounds the award to 0, earns nothing. ``gain_bonus``
    is the bonus check result rolled for this resonance's affinity; it grows the grant inside
    ``grant_resonance``.
    """
    from django.db import transaction  # noqa: PLC0415

    from world.magic.services.resonance import grant_resonance  # noqa: PLC0415

    situation = entry.chosen_situation
    if entry.chosen_tier is None or situation is None:
        return
    amount = award_amount * entry.chosen_tier.earn_percent // 100
    if amount <= 0:
        return
    grant_resonance(
        sheet,
        entry.resonance,
        amount,
        source=GainSource.KINDLED_DEED,
        kindling_situation=situation,
        deed_label=act.label or None,
        ledger_out=grants,
        gain_bonus=gain_bonus,
    )
    line = f"You earned {grants[-1].amount} {entry.resonance.name}."
    clause = gain_bonus_clause(entry.resonance.affinity, gain_bonus.percent)
    if clause:
        line += f" {clause}"
    transaction.on_commit(_told_of_deed(sheet, line))


def _told_of_deed(sheet: CharacterSheet, line: str) -> Callable[[], None]:
    """The after-commit send of one grant line to its actor alone."""
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    def _send() -> None:
        send_narrative_message(
            recipients=[sheet],
            body=line,
            category=NarrativeCategory.SYSTEM,
            ooc_note="Kindled deed",
            frame_tags={"earned_resonance": True},
        )

    return _send


__all__ = [
    "KINDLING_EVIDENCE_FINDERS",
    "act_fatigue_category",
    "act_label",
    "award_kindled_deeds",
    "award_scene_act",
    "declarations_into",
    "get_kindling_config",
    "held_resonance_names",
    "holds_resonance",
    "kindle_by_gm",
    "kindled_for",
    "kindled_resonances",
    "kindled_resonances_for_acts",
    "lowest_success_outcome",
    "mission_theme_evidence",
    "own_feeling_evidence",
    "record_rally_kindling",
    "shared_feeling_evidence",
    "sheet_name",
    "situation_reason",
    "someone_in_trouble_evidence",
    "target_in_state_evidence",
    "thread_anchor_evidence",
]

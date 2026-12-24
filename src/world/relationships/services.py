"""Service functions for ties (#3957): labels, depth, tiers, gauges, predicates."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import BooleanField, Exists, ExpressionWrapper, F, OuterRef, Prefetch, Q, Sum
from django.utils import timezone

from world.progression.services.xp_ledger import spend_xp_for_character
from world.relationships.constants import (
    AWARENESS_RANK,
    BUMP_POINTS,
    KNOWN_AWARENESS,
    DepthSource,
    LabelAwareness,
    TypeValence,
)
from world.relationships.exceptions import (
    AllocationTooLargeError,
    AlreadyAcknowledgedError,
    AwarenessBackwardError,
    CapstoneEntryInvalidError,
    LabelAlreadyDeclaredError,
    LabelEndedError,
    SameTypeShiftError,
    TieError,
    TierNotReachedError,
)
from world.relationships.models import (
    AffectionShift,
    CharacterRelationship,
    RelationshipAllocation,
    RelationshipBump,
    RelationshipCapstone,
    RelationshipCondition,
    RelationshipDepthTransaction,
    RelationshipGrowthConfig,
    RelationshipLabel,
    RelationshipTier,
    RelationshipType,
    TemporaryRelationshipCondition,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia_extensions.models import ObjectDB
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import ConsequenceEffect
    from world.checks.types import ModifierContribution
    from world.combat.models import CombatEncounter
    from world.companions.models import Companion
    from world.game_clock.models import GameWeek
    from world.journals.models import JournalEntry
    from world.npc_services.models import NpcRegardEvent
    from world.relationships.models import BondCombatConfig, GrievanceOption
    from world.roster.models import RosterTenure
    from world.scenes.boon_models import Boon
    from world.scenes.models import Interaction, Persona, ReactionEmoji, Scene

logger = logging.getLogger(__name__)


# -- config --------------------------------------------------------------------


def get_growth_config() -> RelationshipGrowthConfig:
    cfg = RelationshipGrowthConfig.objects.cached_singleton()
    if cfg is None:
        cfg, _ = RelationshipGrowthConfig.objects.get_or_create(pk=1)
    return cfg


# -- sides ---------------------------------------------------------------------


def get_or_create_side(
    *,
    source: Persona,
    target: Persona | None = None,
    target_companion: Companion | None = None,
) -> CharacterRelationship:
    """The side the face ``source`` holds toward ``target``, created on first touch (#3957).

    Both ends are faces (#5403): a second face of either character gets its own row. A side
    toward a companion is one per character, whichever face first made it.
    """
    exactly_one = "Provide exactly one of target or target_companion."
    defaults = {"source_face_name": source.name}
    if target is None:
        if target_companion is None:
            raise ValueError(exactly_one)
        side, _ = CharacterRelationship.objects.get_or_create(
            source_id=source.character_sheet_id,
            target_companion=target_companion,
            defaults={"source_persona": source, **defaults},
        )
        return side
    if target_companion is not None:
        raise ValueError(exactly_one)
    if source.character_sheet_id == target.character_sheet_id:
        msg = "You cannot record a relationship with yourself."
        raise ValidationError(msg)
    side, _ = CharacterRelationship.objects.get_or_create(
        source_persona=source,
        target_persona=target,
        defaults={
            "source_id": source.character_sheet_id,
            "target_id": target.character_sheet_id,
            "target_face_name": target.name,
            **defaults,
        },
    )
    return side


def release_face(persona: Persona) -> None:
    """Take ``persona`` off every tie that names it, keeping the name it had (#5403).

    Called before a face is removed. The rows and what the players wrote on them stay, and
    still name the removed face, never the character behind it.
    """
    for side in CharacterRelationship.objects.filter(source_persona=persona):
        side.source_persona = None
        side.source_face_name = persona.name
        side.save(update_fields=["source_persona", "source_face_name"])
    for side in CharacterRelationship.objects.filter(target_persona=persona):
        side.target_persona = None
        side.target_face_name = persona.name
        side.save(update_fields=["target_persona", "target_face_name"])


def set_summary(*, side: CharacterRelationship, summary: str) -> CharacterRelationship:
    side.summary = summary.strip()
    side.save(update_fields=["summary", "updated_at"])
    return side


# -- labels --------------------------------------------------------------------


def declare_label(
    *,
    side: CharacterRelationship,
    type: RelationshipType,  # noqa: A002 - the model field is named type
    awareness: str = LabelAwareness.PRIVATE,
    tenure: RosterTenure | None = None,
    staff_seeded: bool = False,
) -> RelationshipLabel:
    """Name one type on this side, Private unless told otherwise (#3957).

    ``staff_seeded`` (#4229) marks a label staff declared through edit mode; with no
    ``tenure`` it waits for the next player to pick the character up
    (``bind_staff_seeded_labels``).
    """
    if awareness not in AWARENESS_RANK:
        msg = "Unknown awareness."
        raise TieError(msg)
    now = timezone.now()
    try:
        with transaction.atomic():
            return RelationshipLabel.objects.create(
                relationship=side,
                type=type,
                awareness=awareness,
                declared_by_tenure=tenure,
                staff_seeded=staff_seeded,
                since=now,
                clandestine_at=now if awareness == LabelAwareness.CLANDESTINE else None,
                public_at=now if awareness == LabelAwareness.PUBLIC else None,
            )
    except IntegrityError:
        raise LabelAlreadyDeclaredError from None


def shift_label(
    *, label: RelationshipLabel, new_type: RelationshipType, note: str = ""
) -> RelationshipLabel:
    """Change one label into another: the old row ends, the new one remembers it."""
    if label.ended_at is not None:
        raise LabelEndedError
    if new_type.pk == label.type_id:
        raise SameTypeShiftError
    now = timezone.now()
    with transaction.atomic():
        # Create the new row FIRST: if it collides with the partial unique constraint,
        # nothing has mutated yet, so there is no stale identity-map instance to leave
        # behind on rollback (ADR-0008's addendum; lint-idmapper-mutation-order).
        try:
            new_label = RelationshipLabel.objects.create(
                relationship=label.relationship,
                type=new_type,
                awareness=label.awareness,
                declared_by_tenure=label.declared_by_tenure,
                staff_seeded=label.staff_seeded,
                since=now,
                clandestine_at=label.clandestine_at,
                public_at=label.public_at,
                replaced=label,
                note=note.strip()[:200],
            )
        except IntegrityError:
            raise LabelAlreadyDeclaredError from None
        label.ended_at = now
        label.save(update_fields=["ended_at"])
    return new_label


def end_label(*, label: RelationshipLabel) -> RelationshipLabel:
    if label.ended_at is not None:
        raise LabelEndedError
    label.ended_at = timezone.now()
    label.save(update_fields=["ended_at"])
    return label


def bind_staff_seeded_labels(tenure: RosterTenure) -> int:
    """Bind the character's waiting staff-seeded labels to a tenure that just started.

    Staff declare labels on a character nobody plays with no tenure (#4229), so they
    count toward nothing. The player who picks the character up saw them on the sheet,
    so they are live from pickup: each open one is stamped with the new tenure. A label
    an earlier player declared keeps its ended tenure and stays inert until re-declared
    (#3957). Returns how many labels were bound.
    """
    waiting = list(
        RelationshipLabel.objects.filter(
            relationship__source_id=tenure.roster_entry.character_sheet_id,
            staff_seeded=True,
            declared_by_tenure__isnull=True,
            ended_at__isnull=True,
        )
    )
    for label in waiting:
        label.declared_by_tenure = tenure
        label.save(update_fields=["declared_by_tenure"])
    return len(waiting)


def staff_set_tier(*, side: CharacterRelationship, tier_number: int) -> CharacterRelationship:
    """Set a side's claimed tier by staff fiat (#4229): no XP, no capstone entry.

    ``advance_tier`` is the player's claim, paid in XP against a journal entry; staff
    placing a character into an existing group set where the tie already stands. Zero
    clears the claim; any other number must be a rung of the ladder.
    """
    if tier_number and not RelationshipTier.objects.filter(tier_number=tier_number).exists():
        msg = "There is no such tier."
        raise TieError(msg)
    side.tier = tier_number
    side.save(update_fields=["tier", "updated_at"])
    return side


def advance_awareness(*, label: RelationshipLabel, to: str) -> RelationshipLabel:
    """Private -> Clandestine -> Public, or Private -> Public. Never backward."""
    if label.ended_at is not None:
        raise LabelEndedError
    if to not in AWARENESS_RANK or AWARENESS_RANK[to] <= AWARENESS_RANK[label.awareness]:
        raise AwarenessBackwardError
    now = timezone.now()
    label.awareness = to
    fields = ["awareness"]
    if to == LabelAwareness.CLANDESTINE:
        label.clandestine_at = now
        fields.append("clandestine_at")
    else:
        label.public_at = now
        fields.append("public_at")
        if label.clandestine_at is None:
            label.clandestine_at = now
            fields.append("clandestine_at")
    label.save(update_fields=fields)
    return label


def known_label_q(type_ref=None, *, awareness=KNOWN_AWARENESS) -> Q:
    """Labels the OTHER side may see, declared under a still-open tenure, on an active side.

    ``awareness`` narrows which awareness stages count as "known": the default is
    Clandestine-or-Public (what the OTHER side of a tie may see); a caller reading what a
    THIRD PARTY may see passes ``awareness=(LabelAwareness.PUBLIC,)`` instead (#3957 review).
    The caller adds which sides it is asking about.
    """
    q = Q(
        relationship__is_active=True,
        ended_at__isnull=True,
        awareness__in=awareness,
        declared_by_tenure__isnull=False,
        declared_by_tenure__end_date__isnull=True,
    )
    if type_ref is not None:
        q &= Q(type_id=type_ref)
    return q


def is_mutual(
    side: CharacterRelationship,
    type: RelationshipType,  # noqa: A002 - the model field is named type
    *,
    public_only: bool = False,
) -> bool:
    """Both sides hold counterpart labels at Clandestine or Public (#3957).

    The two sides are the ones between the same two faces (#5403): a discovery never makes
    a tie mutual, since that would tell one side they had been seen through.

    ``public_only=True`` narrows both sides' required awareness to Public alone — the
    predicate a THIRD_PARTY audience reads: a stranger may only learn what both sides chose
    to make public, not what one side merely let the other side know (#3957 review).
    """
    if side.source_persona_id is None or side.target_persona_id is None:
        return False
    awareness = (LabelAwareness.PUBLIC,) if public_only else KNOWN_AWARENESS
    mine = RelationshipLabel.objects.filter(
        known_label_q(type.pk, awareness=awareness), relationship_id=side.pk
    ).exists()
    theirs = RelationshipLabel.objects.filter(
        known_label_q(type.counterpart_or_self.pk, awareness=awareness),
        relationship__source_persona_id=side.target_persona_id,
        relationship__target_persona_id=side.source_persona_id,
    ).exists()
    return mine and theirs


def mutual_hostile(
    a_sheet: CharacterSheet,
    b_sheet: CharacterSheet,
    *,
    a_face: Persona | None = None,
    b_face: Persona | None = None,
) -> bool:
    """The one predicate consent's RIVALS mode and the journals' Retort gate read.

    Each side counts for the faces the two show (``a_face``/``b_face``, else the faces worn
    now), or for a face its holder has discovered is the same person (#5403).
    """
    from world.relationships.faces import presented_face, sides_that_count

    a_face = a_face or presented_face(a_sheet)
    b_face = b_face or presented_face(b_sheet)
    hostile = known_label_q() & Q(type__valence=TypeValence.HOSTILE)
    return all(
        RelationshipLabel.objects.filter(
            hostile,
            relationship__in=sides_that_count(
                holder, other, holder_face=holder_face, other_face=other_face
            ),
        ).exists()
        for holder, other, holder_face, other_face in (
            (a_sheet, b_sheet, a_face, b_face),
            (b_sheet, a_sheet, b_face, a_face),
        )
    )


def mutual_hostile_expression(viewer_sheet: CharacterSheet, other_ref: str = "author_id"):
    """``mutual_hostile`` between two characters' own faces, annotatable on ``other_ref``.

    ``other_ref`` names the other character's sheet id on the outer row. As in
    ``mutual_hostile``, a side counts toward a character's own face when it names that face,
    or a face its holder has discovered is the same person.
    """
    from world.scenes.constants import PersonaType
    from world.scenes.models import PersonaDiscovery

    own = viewer_sheet.primary_persona
    # The faces the viewer has linked to some character's own face.
    seen_through = set()
    for row in viewer_sheet.cached_persona_discoveries:
        if row.persona.persona_type == PersonaType.PRIMARY:
            seen_through.add(row.linked_to_id)
        if row.linked_to.persona_type == PersonaType.PRIMARY:
            seen_through.add(row.persona_id)
    hostile = known_label_q() & Q(type__valence=TypeValence.HOSTILE)
    mine = RelationshipLabel.objects.filter(
        hostile,
        Q(relationship__target_persona__persona_type=PersonaType.PRIMARY)
        | Q(relationship__target_persona_id__in=seen_through),
        relationship__source_persona_id=own.pk,
        relationship__target_id=OuterRef(other_ref),
    )
    their_discoveries = PersonaDiscovery.objects.filter(
        discovered_by_id=OuterRef(OuterRef(other_ref))
    )
    theirs = RelationshipLabel.objects.filter(
        hostile,
        Q(relationship__target_persona_id=own.pk)
        | Q(
            relationship__target_persona_id__in=their_discoveries.filter(persona_id=own.pk).values(
                "linked_to_id"
            )
        )
        | Q(
            relationship__target_persona_id__in=their_discoveries.filter(
                linked_to_id=own.pk
            ).values("persona_id")
        ),
        relationship__source_id=OuterRef(other_ref),
        relationship__source_persona__persona_type=PersonaType.PRIMARY,
    )
    return ExpressionWrapper(Q(Exists(mine)) & Q(Exists(theirs)), output_field=BooleanField())


# -- depth ---------------------------------------------------------------------


def standing_tie_ap(sheet_id: int, *, exclude_side_id: int | None = None) -> int:
    """AP this character has standing across their tie allocations (#3957).

    The tie half of the shared weekly commitment, kept separate from
    ``standing_weekly_ap`` because the OTHER door needs exactly this much: training's own
    budget check already has its training total in hand, so handing it the combined figure
    would count training twice. ``exclude_side_id`` drops the row being replaced, so
    re-setting one side's AP is not counted twice either.
    """
    ties = RelationshipAllocation.objects.filter(relationship__source_id=sheet_id)
    if exclude_side_id is not None:
        ties = ties.exclude(relationship_id=exclude_side_id)
    return ties.aggregate(total=Sum("ap_amount"))["total"] or 0


def standing_weekly_ap(sheet_id: int, *, exclude_side_id: int | None = None) -> int:
    """AP this character has already promised for the week: ties + training (#3957).

    Ties and training are ONE weekly commitment, not two budgets: both are standing
    orders paid out of the same ``ActionPointPool`` at the weekly turn, and the
    orchestrator runs training first (``game_clock/tasks.py``), so an unbudgeted tie
    allocation is simply a tie that silently earns nothing every week. Both doors enforce
    it: this is the tie side's reading, and ``skills.services`` reads
    ``standing_tie_ap`` alongside its own training total for the training side.
    """
    from world.skills.services import total_allocated_training_ap

    return standing_tie_ap(sheet_id, exclude_side_id=exclude_side_id) + (
        total_allocated_training_ap(sheet_id)
    )


def set_allocation(*, side: CharacterRelationship, ap_amount: int) -> RelationshipAllocation:
    """Set this week's standing AP on one side, against the whole weekly budget (#3957).

    Refuses when this amount plus everything else the character has standing — their
    other tie allocations AND their training allocations — would exceed the week's AP
    budget (``ActionPointConfig.get_weekly_regen()``), which is exactly the rule
    ``skills.services.create_training_allocation`` enforces on the other side of the same
    purse (#3957 final review: five ties could each claim the whole pool before this).
    The pool's live balance is checked too: an allocation it cannot pay today is refused
    at set-time rather than dropped unannounced at the weekly turn.
    """
    from world.action_points.models import ActionPointConfig, ActionPointPool
    from world.game_clock.week_services import get_current_game_week

    if ap_amount < 0:
        msg = "AP cannot be negative."
        raise TieError(msg)
    pool = ActionPointPool.get_or_create_for_character(side.source.character)
    if pool is None or (ap_amount and not pool.can_afford(ap_amount)):
        raise AllocationTooLargeError
    committed = standing_weekly_ap(side.source_id, exclude_side_id=side.pk)
    if committed + ap_amount > ActionPointConfig.get_weekly_regen():
        raise AllocationTooLargeError
    allocation, _ = RelationshipAllocation.objects.update_or_create(
        relationship=side,
        defaults={"ap_amount": ap_amount, "game_week": get_current_game_week()},
    )
    return allocation


def _award_depth(  # noqa: PLR0913 - the batch-vs-single-award split needs all six
    side: CharacterRelationship,
    amount: int,
    source: str,
    *,
    week: GameWeek,
    scene: Scene | None = None,
    refresh: bool = True,
) -> None:
    """Add depth to one side and record the audit row (#3957).

    ``refresh=False`` skips the post-write ``refresh_from_db()`` for batch callers
    that discard ``side`` immediately after (``credit_scene_depth``'s fan-out) --
    ``flush_from_cache`` still runs unconditionally so a stale in-memory instance is
    never left in the idmapper identity map for a later reader to pick up.
    """
    field = "invested_depth" if source == DepthSource.ALLOCATION else "scene_depth"
    with transaction.atomic():
        # The side is in hand, so nothing is read to find who lists it (#5403).
        CharacterRelationship.objects.filter(pk=side.pk).update_held_with_reason(
            [side], reason="issue #3957: intentional atomic write", **{field: F(field) + amount}
        )
        RelationshipDepthTransaction.objects.create(
            relationship=side,
            amount=amount,
            source=source,
            scene=scene,
            game_week=week,
        )
    # Full (not fields=[...]) refresh: idmapper's __call__ re-caches whatever partial
    # instance a .only()-style refresh constructs, so a single-field refresh right after
    # flush_from_cache would leave the OTHER fields permanently deferred on the cached
    # object (world/npc_services/regard.py's mirror_npc_regard_event bridge uses the same
    # flush-then-full-refresh pairing for the same reason).
    side.flush_from_cache(force=True)
    if refresh:
        side.refresh_from_db()


def process_weekly_relationship_allocations() -> int:
    """The weekly turn: every allocation the pool can pay becomes depth (#3957).

    Idempotent per game week: a side that already has an ALLOCATION-sourced depth
    transaction for the current week is skipped, so a repeat call in the same week
    (the weekly orchestrator plus the standalone 24h fallback registration both firing)
    never spends the same standing AP allocation, or awards its depth, more than once.
    """
    from world.action_points.models import ActionPointPool
    from world.game_clock.week_services import get_current_game_week

    cfg = get_growth_config()
    week = get_current_game_week()
    already_credited = set(
        RelationshipDepthTransaction.objects.filter(
            source=DepthSource.ALLOCATION, game_week=week
        ).values_list("relationship_id", flat=True)
    )
    processed = 0
    allocations = (
        RelationshipAllocation.objects.filter(ap_amount__gt=0, relationship__is_active=True)
        .exclude(relationship_id__in=already_credited)
        .select_related("relationship__source")
    )
    for allocation in allocations:
        side = allocation.relationship
        # ActionPointPool.character FKs the CharacterSheet directly, and CharacterSheet
        # shares its pk with side.source -- no need to walk sheet -> character -> sheet
        # through get_or_create_for_character (set_allocation already required the pool
        # to exist before an allocation with ap_amount > 0 could be set).
        pool = ActionPointPool.objects.filter(character_id=side.source_id).first()
        if pool is None or not pool.spend(allocation.ap_amount):
            # Never a bare skip (#3957 final review): a player set this AP as a standing
            # order and it produced no depth this week, so the reason has to be findable.
            logger.warning(
                "Tie allocation skipped: side=%s owner=%s ap=%s pool_current=%s",
                side.pk,
                side.source_id,
                allocation.ap_amount,
                pool.current if pool is not None else None,
            )
            continue
        _award_depth(
            side, allocation.ap_amount * cfg.depth_per_ap, DepthSource.ALLOCATION, week=week
        )
        processed += 1
    return processed


def credit_scene_depth(scene: Scene) -> int:
    """First scene together in a game week credits each side ``scene_base_gain`` (#3957).

    Both characters must have TAKEN PART in the scene: the read is over every
    ``Interaction`` the scene carries, and a say or a mechanical action writes one as
    surely as a pose does. The tie is between the faces they took part under (#5403).
    Returns the number of sides credited. Every such pair opens a row on each side (spec)
    -- the already-credited set is fetched once up front so the per-pair loop costs no extra
    query per side.
    """
    from world.game_clock.week_services import get_current_game_week
    from world.scenes.models import Interaction, Persona

    face_ids = set(Interaction.objects.filter(scene=scene).values_list("persona_id", flat=True))
    faces = sorted(Persona.objects.filter(pk__in=face_ids), key=lambda face: face.pk)
    sheet_ids = {face.character_sheet_id for face in faces}
    if len(sheet_ids) < 2:  # noqa: PLR2004
        return 0
    cfg = get_growth_config()
    week = get_current_game_week()
    already_credited = set(
        RelationshipDepthTransaction.objects.filter(
            source=DepthSource.SCENE, game_week=week, relationship__source_id__in=sheet_ids
        ).values_list("relationship_id", flat=True)
    )
    credited = 0
    for i, first in enumerate(faces):
        for second in faces[i + 1 :]:
            if first.character_sheet_id == second.character_sheet_id:
                continue
            for src, tgt in ((first, second), (second, first)):
                side = get_or_create_side(source=src, target=tgt)
                if not side.is_active or side.pk in already_credited:
                    continue
                _award_depth(
                    side,
                    cfg.scene_base_gain,
                    DepthSource.SCENE,
                    week=week,
                    scene=scene,
                    refresh=False,
                )
                already_credited.add(side.pk)
                credited += 1
    return credited


# -- tiers ---------------------------------------------------------------------


def advance_tier(
    *, side: CharacterRelationship, journal_entry: JournalEntry
) -> RelationshipCapstone:
    """Claim the next tier with a capstone entry and XP (#3957). Cost = xp_per_tier x new tier.

    The entry must be about the face the side names (#5403).
    """
    nxt = side.next_tier()
    if nxt is None or side.pair_depth() < nxt.depth_threshold:
        raise TierNotReachedError
    if (
        journal_entry.author_id != side.source_id
        or side.target_persona is None
        or journal_entry.about_persona_id != side.target_persona_id
        or journal_entry.parent_id is not None
    ):
        raise CapstoneEntryInvalidError
    if RelationshipCapstone.objects.filter(journal_entry=journal_entry).exists():
        raise CapstoneEntryInvalidError
    cost = get_growth_config().xp_per_tier * nxt.tier_number
    with transaction.atomic():
        spend_xp_for_character(side.source, cost, f"Relationship tier {nxt.tier_number}")
        receipt = RelationshipCapstone.objects.create(
            relationship=side,
            journal_entry=journal_entry,
            tier_claimed=nxt.tier_number,
            xp_spent=cost,
        )
        side.tier = nxt.tier_number
        side.save(update_fields=["tier", "updated_at"])
    return receipt


# -- gauges --------------------------------------------------------------------


def move_gauges(*, side: CharacterRelationship, amount: int) -> None:
    """Positive adds Affection, negative adds Conflict; both floors are zero."""
    if amount > 0:
        CharacterRelationship.objects.filter(pk=side.pk).update_with_reason(
            reason="issue #3957: intentional atomic write", affection=F("affection") + amount
        )
    elif amount < 0:
        CharacterRelationship.objects.filter(pk=side.pk).update_with_reason(
            reason="issue #3957: intentional atomic write", conflict=F("conflict") + (-amount)
        )
    # Full refresh, same reason as _award_depth: a fields=[...] refresh right after
    # flush_from_cache leaves every OTHER field permanently deferred on the re-cached
    # instance (idmapper's __call__ caches whatever partial instance the refresh builds).
    side.flush_from_cache(force=True)
    side.refresh_from_db()


def companion_target_error(source: CharacterSheet, companion: Companion) -> str:
    """Why ``source`` may not hold a relationship toward ``companion``, else "" (#3575).

    Only the bonded owner may hold one (a companion has no player to consent, so
    the bind is the consent), and never toward a released companion. App layer
    only: a CheckConstraint cannot compare ``source`` with ``target_companion.owner``
    across tables, so this and the action preflight are the two enforcement points.
    """
    if companion.owner_id != source.pk:
        return "That companion is not bonded to you."
    if companion.released_at is not None:
        return "That companion has been released."
    return ""


def apply_relationship_bump(
    *,
    source: Persona,
    target: Persona,
    interaction: Interaction,
    valence: int,
    source_emoji: ReactionEmoji | None = None,
) -> RelationshipBump:
    """Ambient +/-1 on source's Affection or Conflict toward target (#1699, #3957)."""
    if source.character_sheet_id == target.character_sheet_id:
        msg = "You cannot record a relationship with yourself."
        raise ValidationError(msg)
    try:
        with transaction.atomic():
            side = get_or_create_side(source=source, target=target)
            bump = RelationshipBump.objects.create(
                relationship=side,
                interaction=interaction,
                timestamp=interaction.timestamp,
                valence=1 if valence > 0 else -1,
                source_emoji=source_emoji,
            )
            move_gauges(side=side, amount=BUMP_POINTS if valence > 0 else -BUMP_POINTS)
    except IntegrityError:
        raise AlreadyAcknowledgedError from None
    return bump


def relationship_gain_for(sheet: CharacterSheet, amount: int) -> int:
    """A positive affection ``amount`` after ``sheet``'s relationship-gain lever (#4394).

    The one reader of the ``relationship_gain`` category; ``apply_affection_shift`` is the
    seam every automatic affection gain goes through (a social action's consequence, a boon).
    """
    if amount <= 0:
        return amount
    from world.mechanics.constants import (
        RELATIONSHIP_GAIN_CATEGORY_NAME,
        RELATIONSHIP_GAIN_TARGET_NAME,
    )
    from world.mechanics.levers import lever_total, scale_by_percent

    percent = lever_total(sheet, RELATIONSHIP_GAIN_CATEGORY_NAME, RELATIONSHIP_GAIN_TARGET_NAME)
    return scale_by_percent(amount, percent, floor=0)


def apply_affection_shift(  # noqa: PLR0913 - two provenance modes share one write-shape
    *,
    source: Persona,
    target: Persona,
    scene: Scene,
    effect: ConsequenceEffect | None,
    amount: int,
    boon: Boon | None = None,
) -> AffectionShift | None:
    """A social action's automatic shift on the target's gauges (#1697, #2540, #3957)."""
    if (effect is None) == (boon is None):
        msg = "An affection shift carries exactly one provenance: effect or boon."
        raise ValueError(msg)
    if amount == 0 or source.character_sheet_id == target.character_sheet_id:
        return None
    # #4394: the relationship-gain lever scales a gain of affection for the sheet whose
    # regard moves (``source``); a Guarded character's regard rises more slowly. Conflict
    # (a negative amount) is not a gain and is never scaled.
    amount = relationship_gain_for(source.character_sheet, amount)
    if amount == 0:
        return None
    try:
        with transaction.atomic():
            side = get_or_create_side(source=source, target=target)
            shift = AffectionShift.objects.create(
                relationship=side, scene=scene, effect=effect, boon=boon, amount=amount
            )
            move_gauges(side=side, amount=amount)
    except IntegrityError:
        return None
    return shift


def mirror_npc_regard_event(event: NpcRegardEvent) -> CharacterRelationship | None:
    """Mirror one NpcRegardEvent onto the PC's gauges toward the NPC (#2039, #3957)."""
    regard = event.regard
    pc_face = regard.target_persona
    if pc_face is None:
        return None
    npc_face = regard.holder_persona
    if pc_face.character_sheet_id == npc_face.character_sheet_id or event.amount == 0:
        return None
    side = get_or_create_side(source=pc_face, target=npc_face)
    move_gauges(side=side, amount=event.amount)
    return side


def register_grievance(
    *,
    source: Persona,
    target: Persona,
    option: GrievanceOption | None = None,
    custom_points: int | None = None,
) -> CharacterRelationship:
    """A wronged character's one-sided grievance: Conflict added on their side (#1429, #3957)."""
    if (option is None) == (custom_points is None):
        msg = "A grievance needs exactly one of option or custom_points."
        raise ValidationError(msg)
    points = option.conflict_points if option is not None else custom_points
    if points <= 0:
        msg = "A grievance must add a positive amount of conflict."
        raise ValidationError(msg)
    side = get_or_create_side(source=source, target=target)
    move_gauges(side=side, amount=-points)
    return side


def relationship_gated_contributions(
    *,
    perceiver: CharacterSheet,
    perceived: CharacterSheet,
    perceiver_face: Persona | None = None,
    perceived_face: Persona | None = None,
) -> list[ModifierContribution]:
    """Modifier contributions the perceiver's regard for the perceived injects into a check (#1696).

    Allure (and any future relationship-gated modifier) is a **directed, conditional** modifier: it
    boosts the *perceived's* social checks against the *perceiver* only when the perceiver holds a
    gating relationship-condition toward them. For the directed
    side between the faces the two show (``perceiver_face``/``perceived_face``, else the faces
    worn now; ``faces.sides_that_count``, #5403), each active
    ``RelationshipCondition.gates_modifiers`` target folds in the **perceived's**
    ``get_modifier_total`` of that target -- **once per gating condition**. So two allure-gating
    conditions (``Attracted To`` + ``Very Attracted``) count the perceived's allure twice -- the
    "double" effect falls out of the count, with no allure-specific code.

    Returns ``[]`` with no active relationship or no gating condition (the common case until
    Flirt/Seduction set the conditions). **Permanent** conditions ("Attracted To") live on the
    ``conditions`` M2M; **temporary** ones ("Very Attracted") live in ``temporary_conditions`` with
    an ``expires_at`` and are unioned here only while unexpired (#1697) -- so a live Very Attracted
    is the second, doubling allure application that lapses on its own.
    """
    from world.checks.constants import ModifierSourceKind
    from world.checks.types import ModifierContribution
    from world.mechanics.services import get_modifier_total
    from world.relationships.faces import sides_that_count

    relationships = (
        sides_that_count(
            perceiver, perceived, holder_face=perceiver_face, other_face=perceived_face
        )
        .filter(is_active=True)
        .prefetch_related(
            # Both many-to-many lists are dropped by a set() or add() on their own row,
            # not by deleting a target.
            "conditions__gates_modifiers",  # noqa: PREFETCH_STRING
            Prefetch(
                "temporary_conditions",
                queryset=TemporaryRelationshipCondition.objects.select_related("condition"),
                to_attr="cached_temporary_conditions",
            ),
            "cached_temporary_conditions__condition__gates_modifiers",  # noqa: PREFETCH_STRING - the same list
        )
    )
    now = timezone.now()
    # By condition, so a condition held toward two faces now known as one counts once.
    active_conditions: dict[int, RelationshipCondition] = {}
    for relationship in relationships:
        for condition in relationship.conditions.all():
            active_conditions[condition.pk] = condition
        for temp in relationship.cached_temporary_conditions:
            if temp.expires_at > now:
                active_conditions[temp.condition_id] = temp.condition
    contributions: list[ModifierContribution] = []
    for condition in active_conditions.values():
        for target in condition.gates_modifiers.all():
            value = get_modifier_total(perceived, target)
            if value:
                contributions.append(
                    ModifierContribution(
                        source_kind=ModifierSourceKind.RELATIONSHIP,
                        source_label=f"{condition.name}: {target.name}",
                        value=value,
                    )
                )
    return contributions


def add_relationship_condition(
    *,
    source: Persona,
    target: Persona,
    condition: RelationshipCondition,
    duration: timedelta | None = None,
) -> None:
    """Add a ``RelationshipCondition`` to the directed ``source -> target`` relationship (#1697).

    ``duration is None`` -> a **permanent** condition on the ``conditions`` M2M ("Attracted To").
    A ``timedelta`` -> a **temporary** condition (``TemporaryRelationshipCondition`` with
    ``expires_at = now + duration``), refreshed in place if it already exists ("Very Attracted",
    re-upped each flirt). Get-or-creates the side. The flirt/seduce TARGET becomes attracted to
    the actor, so callers pass ``source=<the flirt's target>, target=<the actor>``.
    """
    relationship = get_or_create_side(source=source, target=target)
    if duration is None:
        relationship.conditions.add(condition)
        return
    TemporaryRelationshipCondition.objects.update_or_create(
        relationship=relationship,
        condition=condition,
        defaults={"expires_at": timezone.now() + duration},
    )


def clear_very_attracted(sheets) -> None:
    """Drop Very Attracted for the given characters -- the scene-end early clear (#1697).

    Very Attracted (the temporary allure double) lasts to **end of scene OR ~2 IC days, whichever
    first**; the duration cap is the backstop and this is the primary path. Deletes
    ``TemporaryRelationshipCondition`` rows for "Very Attracted" whose directed relationship touches
    any of ``sheets`` (source or target). Called from ``Scene.finish_scene``.
    """
    from world.seeds.social_relationships import VERY_ATTRACTED_CONDITION_NAME

    sheet_ids = [sheet.pk for sheet in sheets]
    if not sheet_ids:
        return
    TemporaryRelationshipCondition.objects.filter(
        condition__name=VERY_ATTRACTED_CONDITION_NAME
    ).filter(
        Q(relationship__source_id__in=sheet_ids) | Q(relationship__target_id__in=sheet_ids)
    ).delete()


def get_bond_combat_config() -> BondCombatConfig:
    """Get-or-create the BondCombatConfig singleton (pk=1).

    Lazy-creates the singleton on first access. Mirrors ``get_soul_tether_config()``.
    """
    from world.relationships.models import BondCombatConfig

    cfg = BondCombatConfig.objects.cached_singleton()
    if cfg is None:
        cfg, _ = BondCombatConfig.objects.get_or_create(pk=1)
    return cfg


def soul_tether_active(a_sheet: CharacterSheet, b_sheet: CharacterSheet) -> bool:
    """Check whether two characters have an active Soul Tether bond.

    Looks for a non-retired RELATIONSHIP_CAPSTONE Thread owned by either character
    whose target_capstone.relationship points at the other character. The Sinner
    owns the capstone thread; the Sineater may optionally have one too, so both
    directions are checked.
    """
    from world.magic.constants import TargetKind
    from world.magic.models import Thread

    # Check a->b direction (Sinner owns the capstone thread)
    if Thread.objects.filter(
        owner=a_sheet,
        target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
        target_capstone__relationship__source=a_sheet,
        target_capstone__relationship__target=b_sheet,
        retired_at__isnull=True,
    ).exists():
        return True

    # Check b->a direction
    return Thread.objects.filter(
        owner=b_sheet,
        target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
        target_capstone__relationship__source=b_sheet,
        target_capstone__relationship__target=a_sheet,
        retired_at__isnull=True,
    ).exists()


def _tier_bonus(tier_number: int) -> int:
    tier = RelationshipTier.objects.filter(tier_number=tier_number).first()
    return tier.combat_bonus if tier is not None else 0


def _combat_bonus_by_tier() -> dict[int, int]:
    """The whole ladder in one query (#3957 final review).

    ``_tier_bonus`` re-reads the four-row ladder per call, which a per-participant loop
    pays once per co-combatant. Callers looping over participants hoist this above the
    loop instead; single-bond callers keep ``_tier_bonus``.
    """
    return {tier.tier_number: tier.combat_bonus for tier in RelationshipTier.objects.all()}


def bond_combat_bonus(
    sheet: CharacterSheet, encounter: CombatEncounter
) -> list[ModifierContribution]:
    """One contribution per bonded ACTIVE co-combatant, valued by this side's tier (#2021).

    Only a bond with the face the co-combatant shows counts (#5403): one that fired for a
    mask nobody has seen through would say who is under it.
    """
    from world.checks.constants import ModifierSourceKind
    from world.checks.types import ModifierContribution
    from world.combat.constants import ParticipantStatus
    from world.relationships.faces import counting_side, presented_face

    config = get_bond_combat_config()
    bonus_by_tier = _combat_bonus_by_tier()
    contributions: list[ModifierContribution] = []
    participants = (
        encounter.participants.filter(status=ParticipantStatus.ACTIVE)
        .exclude(character_sheet=sheet)
        .select_related("character_sheet")
    )
    for participant in participants:
        ally_sheet = participant.character_sheet
        ally_face = presented_face(ally_sheet)
        if ally_face is None:
            continue
        bond = counting_side(sheet, ally_sheet, other_face=ally_face)
        if bond is None or bond.tier < config.min_tier:
            continue
        bonus = bonus_by_tier.get(bond.tier, 0)
        if bonus == 0:
            continue
        if soul_tether_active(sheet, ally_sheet):
            bonus *= config.soul_tether_multiplier
        contributions.append(
            ModifierContribution(
                source_kind=ModifierSourceKind.RELATIONSHIP,
                source_label=f"Bond: {ally_face.name}",
                value=bonus,
            )
        )
    return contributions


def bond_bonus(actor: ObjectDB, protected: ObjectDB) -> int:
    from world.relationships.faces import counting_side

    actor_sheet = actor.character_sheet
    protected_sheet = protected.character_sheet
    if actor_sheet is None or protected_sheet is None:
        return 0
    config = get_bond_combat_config()
    bond = counting_side(actor_sheet, protected_sheet)
    if bond is None or bond.tier < config.min_tier:
        return 0
    return _tier_bonus(bond.tier)


# =============================================================================
# The bond measure every kind of help reads (#5354)
# =============================================================================


def bond_depths(
    helpers: Iterable[CharacterSheet | int],
    helped: CharacterSheet | int,
    *,
    fuels_escalation_only: bool = False,
    helped_face: Persona | None = None,
) -> dict[int, int]:
    """Each helper's relationship depth toward ``helped``, by helper sheet pk (#5354).

    The one bond measure: a helper's active side toward the one she helps, its depth from
    scenes together plus the weekly AP she invested (``CharacterRelationship.depth``). Fight
    escalation, treatment, Rally and its steadying, and the kindling read of a thread's
    anchor all read it; a Sineater's resistance reads her practice (lifetime helped) instead.
    A helper with no active side that counts is absent. Sheets or their pks may be passed.

    A side counts between the face the helper wears and the face ``helped`` shows
    (``helped_face``, else the one worn now), or a face the helper has discovered is the
    same person (#5403). The sides are the ones each helper's sheet keeps, read for all of
    them in one query the first time (#5642).

    ``fuels_escalation_only`` keeps only sides carrying a live label whose type fuels
    escalation spikes, the escalation curve's own qualifying rule. It reads the labels each
    time.
    """
    from evennia_extensions.cached_property import fill_cold_lists
    from world.character_sheets.models import CharacterSheet
    from world.relationships.faces import presented_face
    from world.scenes.services import faces_known_as

    def as_sheet(value: CharacterSheet | int) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=value) if isinstance(value, int) else value

    helped = as_sheet(helped)
    helped_face = helped_face or presented_face(helped)
    if helped_face is None:
        return {}
    helpers = [as_sheet(helper) for helper in helpers]
    fill_cold_lists(
        helpers,
        "cached_relationship_sides",
        lambda pks: (
            (side.source_id, side)
            for side in CharacterRelationship.objects.filter(source_id__in=pks).order_by("pk")
        ),
    )
    sides: list[CharacterRelationship] = []
    for helper in helpers:
        face = presented_face(helper)
        if face is None:
            continue
        known = faces_known_as(helper, helped_face)
        sides.extend(
            side
            for side in helper.cached_relationship_sides
            if side.is_active
            and side.target_id == helped.pk
            and side.source_persona_id == face.pk
            and side.target_persona_id in known
        )
    if fuels_escalation_only and sides:
        fuelled = set(
            CharacterRelationship.objects.filter(
                pk__in=[side.pk for side in sides],
                labels__ended_at__isnull=True,
                labels__type__fuels_escalation_spikes=True,
            ).values_list("pk", flat=True)
        )
        sides = [side for side in sides if side.pk in fuelled]
    depth_by_sheet: dict[int, int] = {}
    for side in sides:
        depth_by_sheet[side.source_id] = max(side.depth, depth_by_sheet.get(side.source_id, 0))
    return depth_by_sheet


def bond_depth(
    helper: CharacterSheet | int,
    helped: CharacterSheet | int,
    *,
    helped_face: Persona | None = None,
) -> int:
    """``helper``'s relationship depth toward ``helped``; 0 with no active side (#5354)."""
    helper_id = helper if isinstance(helper, int) else helper.pk
    return bond_depths([helper], helped, helped_face=helped_face).get(helper_id, 0)


def tier_reached_at_depth(depth: int) -> int:
    """The highest relationship tier whose depth threshold ``depth`` meets; 0 below every one.

    The kindling read of a thread's anchor turns the bond's depth into a tier with this, so a
    deeper bond kindles more strongly (#5354).
    """
    return max(
        (
            tier.tier_number
            for tier in RelationshipTier.objects.cached_all()
            if tier.depth_threshold <= depth
        ),
        default=0,
    )

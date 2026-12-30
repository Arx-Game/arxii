"""Journal read service (Phase 5a + #885 compass) — ``journal_for(character)``.

Returns a list of :class:`~world.missions.types.JournalEntry` rows, one
per :class:`MissionParticipant` the character owns. The entry shape is a
frozen dataclass (NOT a dict per CLAUDE.md) so callers get explicit types
when walking the journal.

Query discipline (CLAUDE.md "No Queries in Loops"): this function issues
a CONSTANT number of queries regardless of how many missions the character
has joined — participations (with related instance / template /
current_node / anchor room selected), all deeds across those instances
filtered to ``actor=character``, plus three bulk prefetches for the #885
compass (current nodes' authored locations, their options, and the
options' override locations). Everything is then stitched in Python keyed
by ``instance_id`` / ``node_id``.

We deliberately do NOT prefetch deeds onto the participation/instance
rows via ``Prefetch(to_attr=...)``: ``MissionInstance`` and
``MissionParticipant`` are ``SharedMemoryModel`` rows held in the
identity map, and attaching a per-request, per-actor deed slice as an
attribute on them would leak across requests (see
``feedback_prefetch_to_attr_leaks`` in project memory). A bare Python
dict scoped to this call has no such leak and avoids the N+1.

Compass disclosure rule (#885, see :class:`JournalEntry`): node-level
locations are always shown; a per-option override room is shown only when
the option is UNGATED (empty visibility rule). Computed over prefetched
data — never a per-option predicate evaluation here.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from django.db.models import Count

from world.missions.constants import MissionStatus, NodeLocationMode
from world.missions.models import MissionDeedRecord, MissionOption, MissionParticipant
from world.missions.types import JournalDeed, JournalEntry, JournalInvite, JournalSummons
from world.stories.constants import BeatVisibility

# #2047 — statuses in which a run is narratable (tale can be written).
_TERMINAL_STATUSES = frozenset(
    {
        MissionStatus.RESOLVED,
        MissionStatus.COMPLETE,
        MissionStatus.ABANDONED,
    }
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.missions.models import MissionInstance, MissionNode


def journal_for(character: ObjectDB) -> list[JournalEntry]:
    """Return one :class:`JournalEntry` per mission this character is in.

    Deterministically ordered by ``instance_id`` ascending (stable across
    runs, easy to diff in tests). Each entry carries the participant's own
    deeds — design §10 "moral/narrative consequence follows the actor" —
    plus the #885 compass fields (where the current beat can happen).

    Issues a constant number of queries regardless of N (see module
    docstring).
    """
    participations = list(
        MissionParticipant.objects.filter(character_id=character.pk)
        .select_related(
            "instance",
            "instance__template__report_to_role",
            "instance__source_offer__role",
            "instance__current_node",
            "instance__anchor_room__objectdb",
            "instance__target_project",
            "instance__source_beat__episode__chapter__story",
        )
        .prefetch_related("instance__current_node__locations__objectdb")  # noqa: PREFETCH_STRING
        .order_by("instance_id", "pk")
    )
    if not participations:
        return []

    instance_ids = [p.instance_id for p in participations]
    deeds_by_instance = _deeds_by_instance(instance_ids, character)
    options_by_node = _options_by_node(participations)
    pending_invites = _pending_invites_for(character)
    pending_summons = _pending_summons_for(character)
    participant_counts = _participant_counts(instance_ids)
    project_grants = _project_grants_by_instance(instance_ids)
    tales_by_instance = _tales_by_instance(instance_ids, character)
    report_to = _report_to_by_instance([p.instance for p in participations])

    return [
        _journal_entry_for(
            part,
            deeds_by_instance,
            options_by_node,
            pending_invites,
            pending_summons,
            participant_counts,
            project_grants,
            tales_by_instance,
            report_to,
        )
        for part in participations
    ]


def pending_invites_for_character(character: ObjectDB) -> tuple[JournalInvite, ...]:
    """PENDING mission invites for a character — independent of participations (#audit2).

    ``journal_for`` returns ``[]`` for a character with no mission participations,
    which dropped invites entirely for exactly the population most likely to have
    one: a brand-new character invited to their first mission. Invites are
    persona-scoped (not per-participation), so they get their own read surface.
    """
    return _pending_invites_for(character)


def _pending_invites_for(character: ObjectDB) -> tuple[JournalInvite, ...]:
    """PENDING MissionInvites addressed to any of this character's personas (#2049).

    The journal is the player's private self-view, so it spans every face the
    sheet owns — an invite sent to the primary must still surface while the
    player presents as an alt. No persona resolution involved (and no leak:
    nothing here is shown to other players). Mirrors the telnet
    ``_append_pending_invites`` query (commands/missions.py).
    """
    from world.missions.models import MissionInvite  # noqa: PLC0415
    from world.scenes.block_services import closed_waiting_ids  # noqa: PLC0415

    rows = (
        MissionInvite.objects.filter(
            target_persona__character_sheet=character.sheet_data,
            response=MissionInvite.Response.PENDING,
        )
        .select_related("instance__template", "target_persona", "invited_by")
        .order_by("invited_at")
    )
    hidden = closed_waiting_ids((row.pk, row.invited_by, row.target_persona) for row in rows)
    return tuple(
        JournalInvite(
            invite_id=row.pk,
            instance_id=row.instance_id,
            template_name=row.instance.template.name,
            invited_as=row.target_persona.name,
        )
        for row in rows
        if row.pk not in hidden
    )


def _pending_summons_for(character: ObjectDB) -> tuple[JournalSummons, ...]:
    """PENDING OfferSummons directed at any of this character's personas (#2050).

    Private self-view: spans every persona the sheet owns, same rationale as
    ``_pending_invites_for``. Mirrors the telnet ``_append_pending_summonses``
    query (commands/missions.py).
    """
    from world.npc_services.constants import SummonsStatus  # noqa: PLC0415
    from world.npc_services.models import OfferSummons  # noqa: PLC0415

    rows = (
        OfferSummons.objects.filter(
            target_persona__character_sheet=character.sheet_data,
            status=SummonsStatus.PENDING,
        )
        .select_related("offer__role")
        .order_by("created_at")
    )
    return tuple(
        JournalSummons(
            summons_id=row.pk,
            role_name=row.offer.role.name,
            message=row.message,
            expires_at=row.expires_at.isoformat() if row.expires_at else None,
        )
        for row in rows
    )


def _participant_counts(instance_ids: list[int]) -> dict[int, int]:
    """Bulk count participants per instance (one query for the whole journal, #2049).

    Drives the frontend's solo-vs-group card routing — mirrors the telnet
    ``is_group_beat`` check (participants.count() > 1).
    """
    if not instance_ids:
        return {}
    rows = (
        MissionParticipant.objects.filter(instance_id__in=instance_ids)
        .values("instance_id")
        .annotate(count=Count("pk"))
    )
    return {row["instance_id"]: row["count"] for row in rows}


def _project_grants_by_instance(instance_ids: list[int]) -> dict[int, int]:
    """Total PROJECT progress granted per instance (one query for the whole journal, #2045)."""
    from django.db.models import Sum  # noqa: PLC0415

    from world.missions.constants import DeedRewardKind, DeedRewardSink  # noqa: PLC0415
    from world.missions.models import MissionDeedRewardLine  # noqa: PLC0415

    if not instance_ids:
        return {}
    rows = (
        MissionDeedRewardLine.objects.filter(
            deed__instance_id__in=instance_ids,
            kind=DeedRewardKind.IMMEDIATE,
            sink=DeedRewardSink.PROJECT,
        )
        .values("deed__instance_id")
        .annotate(total=Sum("amount"))
    )
    return {row["deed__instance_id"]: row["total"] for row in rows}


def _tales_by_instance(instance_ids: list[int], character: ObjectDB) -> dict[int, str]:
    """The character's tale text per instance (one query for the whole journal, #2047)."""
    from world.missions.models import MissionRunTale  # noqa: PLC0415

    if not instance_ids:
        return {}
    rows = MissionRunTale.objects.filter(
        instance_id__in=instance_ids,
        participant__character_id=character.pk,
    ).values_list("instance_id", "text")
    return dict(rows)


def _report_to_by_instance(instances: list[MissionInstance]) -> dict[int, tuple[str, ...]]:
    """Who takes the report of each RESOLVED run, and where (one query for the whole journal)."""
    from world.missions.services.report import report_to_role_for  # noqa: PLC0415
    from world.npc_services.models import Functionary  # noqa: PLC0415

    roles: dict[int, int] = {}
    for instance in instances:
        role = report_to_role_for(instance) if instance.status == MissionStatus.RESOLVED else None
        if role is not None:
            roles[instance.pk] = role.pk
    if not roles:
        return {}
    places: dict[int, list[str]] = defaultdict(list)
    for npc in (
        Functionary.objects.filter(
            role_id__in=set(roles.values()),
            is_active=True,
            role__is_active=True,
            room__published_at__isnull=False,
        )
        .select_related("role", "room__objectdb")
        .order_by("pk")
    ):
        places[npc.role_id].append(f"{npc.display_name} in {npc.room.objectdb.db_key}")
    return {pk: tuple(places[role_id]) for pk, role_id in roles.items()}


def _deeds_by_instance(
    instance_ids: list[int],
    character: ObjectDB,
) -> dict[int, list[JournalDeed]]:
    """Bucket the character's own deeds across *instance_ids* by instance id."""
    deed_rows = list(
        MissionDeedRecord.objects.filter(
            instance_id__in=instance_ids,
            actor_id=character.pk,
        )
        .select_related("node", "outcome")
        .order_by("instance_id", "applied_at", "pk")
    )

    deeds_by_instance: dict[int, list[JournalDeed]] = defaultdict(list)
    for row in deed_rows:
        deeds_by_instance[row.instance_id].append(
            JournalDeed(
                node_key=row.node.key,
                node_id=row.node_id,
                option_id=row.option_id,
                outcome_name=row.outcome.name if row.outcome_id else None,
                unseen_count=row.unseen_count,
                applied_at=row.applied_at,
            )
        )
    return deeds_by_instance


def _options_by_node(
    participations: list[MissionParticipant],
) -> dict[int, list[MissionOption]]:
    """Bulk-fetch current nodes' options (+ override locations) for the compass.

    One pass for every active entry, no per-entry queries.
    """
    current_node_ids = [
        p.instance.current_node_id for p in participations if p.instance.current_node_id
    ]
    options_by_node: dict[int, list[MissionOption]] = defaultdict(list)
    if current_node_ids:
        option_rows = MissionOption.objects.filter(node_id__in=current_node_ids).prefetch_related(
            "locations__objectdb"  # noqa: PREFETCH_STRING
        )
        for option in option_rows:
            options_by_node[option.node_id].append(option)
    return options_by_node


def _source_beat_story_title(instance: MissionInstance) -> str | None:
    """The story title for the instance's source_beat, or None (#2048)."""
    beat = instance.source_beat
    if beat is None:
        return None
    story = beat.episode.chapter.story
    return story.title if story else None


def _source_beat_hint(instance: MissionInstance) -> str | None:
    """The player_hint for the instance's source_beat, or None (#2048), as for a Secret beat."""
    beat = instance.source_beat
    if beat is None or beat.visibility == BeatVisibility.SECRET:
        return None
    return beat.player_hint or None


def _journal_entry_for(  # noqa: PLR0913
    part: MissionParticipant,
    deeds_by_instance: dict[int, list[JournalDeed]],
    options_by_node: dict[int, list[MissionOption]],
    pending_invites: tuple[JournalInvite, ...],
    pending_summons: tuple[JournalSummons, ...],
    participant_counts: dict[int, int],
    project_grants: dict[int, int],
    tales_by_instance: dict[int, str],
    report_to: dict[int, tuple[str, ...]],
) -> JournalEntry:
    """Build a single :class:`JournalEntry` from a participation row."""
    instance = part.instance
    current = instance.current_node
    compass_rooms, compass_anywhere = _compass_for(
        instance, current, options_by_node.get(current.pk, []) if current else [], part.character
    )
    project = instance.target_project
    target_project_name = None
    target_project_progress = None
    target_project_threshold = None
    if project is not None:
        target_project_name = project.description or f"Project #{project.pk}"
        target_project_progress = project.current_progress
        target_project_threshold = project.threshold_target
    tale_text = tales_by_instance.get(instance.pk)
    is_terminal = instance.status in _TERMINAL_STATUSES

    # #2046: unseen_count from the most recent deed at the current node
    last_unseen_count = 0
    node_deeds = deeds_by_instance.get(instance.pk, ())
    if current is not None:
        recent_deed = next((d for d in node_deeds if d.node_id == current.pk), None)
        if recent_deed is not None:
            last_unseen_count = recent_deed.unseen_count

    return JournalEntry(
        instance_id=instance.pk,
        template_name=instance.template.name,
        status=instance.status,
        current_node_key=current.key if current is not None else None,
        is_contract_holder=part.is_contract_holder,
        deeds=tuple(node_deeds),
        summary=instance.template.summary,
        epilogue=instance.closing_text,
        current_node_flavor=current.flavor_text if current is not None else "",
        compass_rooms=compass_rooms,
        compass_anywhere=compass_anywhere,
        pending_invites=pending_invites,
        pending_summons=pending_summons,
        participant_count=participant_counts.get(instance.pk, 1),
        target_project_name=target_project_name,
        target_project_progress=target_project_progress,
        target_project_threshold=target_project_threshold,
        target_project_granted=project_grants.get(instance.pk, 0),
        source_beat_story_title=_source_beat_story_title(instance),
        source_beat_hint=_source_beat_hint(instance),
        tale=tale_text,
        can_tell_tale=(is_terminal and tale_text is None),
        last_unseen_count=last_unseen_count,
        report_to=report_to.get(instance.pk, ()),
    )


def _node_default_compass(
    instance: MissionInstance, node: MissionNode, sheet: CharacterSheet
) -> tuple[list[str], bool]:
    """Room names + anywhere-flag for a node's own location default."""
    names: list[str] = []
    anywhere = False
    if node.location_mode == NodeLocationMode.ANYWHERE:
        anywhere = True
    elif node.location_mode == NodeLocationMode.INSTANCE:
        if instance.spawned_room_id is not None:
            names = [instance.spawned_room.objectdb.db_key]
    elif node.location_mode == NodeLocationMode.ANCHOR:
        if instance.anchor_room_id is not None:
            names = [instance.anchor_room.objectdb.db_key]
    elif node.location_mode == NodeLocationMode.AREA:
        if node.target_area_id is not None:
            names = [node.target_area.name]
    elif node.location_mode == NodeLocationMode.HOME and sheet.current_residence_id is not None:
        names = [sheet.current_residence.objectdb.db_key]
    else:
        # NodeLocationMode.ROOMS, and HOME for a character with no home
        names = [room.objectdb.db_key for room in node.locations.all()]
    return names, anywhere


def _compass_for(
    instance: MissionInstance,
    node: MissionNode | None,
    options: list[MissionOption],
    sheet: CharacterSheet,
) -> tuple[tuple[str, ...], bool]:
    """Resolve the publicly-knowable places for ``instance``'s current beat.

    Mirrors the location-conjunct resolution in
    ``resolution.option_is_locally_live`` but collects room display names
    instead of testing membership, and applies the disclosure rule: an
    option's override rooms appear only when the option is ungated (empty
    ``visibility_rule``). Pure Python over prefetched rows.
    """
    if node is None:
        return (), False

    names: list[str] = []
    anywhere = False
    inherits_node_default = not options

    for option in options:
        override = list(option.locations.all())
        if not override:
            inherits_node_default = True
        elif not option.visibility_rule:  # ungated → publicly knowable
            names.extend(room.objectdb.db_key for room in override)
        # gated override rooms are never leaked by the journal

    if inherits_node_default:
        default_names, anywhere = _node_default_compass(instance, node, sheet)
        names.extend(default_names)

    deduped = tuple(dict.fromkeys(names))
    return deduped, anywhere

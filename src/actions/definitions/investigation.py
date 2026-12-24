"""Investigation actions (#1154) — searching a room for hidden clues."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.constants import ActionCategory
from actions.errors import TARGET_INVALID_MESSAGE, TARGET_MISSING_MESSAGE, RefusalReason
from actions.inputs.kinds import InputKind, Record
from actions.inputs.requirements import Miss, Requirement
from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, TargetType
from world.clues.constants import SEARCH_CHECK_TYPE_NAME

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.checks.models import CheckType
    from world.clues.models import Clue
    from world.conditions.models import ConditionInstance

# Placeholder cost magnitudes — tuned in a later author pass (#1143).
_SEARCH_AP_COST = 1
_SEARCH_FATIGUE_COST = 1

# PLACEHOLDER magnitude, tuned in a later author pass (matches the AP/fatigue
# placeholders above) — points of detect difficulty per point of concealment severity.
_CONCEALMENT_DETECT_DIFFICULTY_PER_SEVERITY = 10


def _concealed_difficulty(
    hider: ObjectDB,  # noqa: OBJECTDB_PARAM - any concealed body
    concealments: Iterable[ConditionInstance],
    search_check: CheckType,
) -> int:
    """The points one search roll must beat to find ``hider``: the larger of the two kinds.

    A hider who sneaks counts as the obstacle on the search check (#5405). Any other
    concealment (a magical one) counts its severity. The hider is undiscovered, so nothing
    about the difficulty is shown.
    """
    from world.checks.services import compute_obstacle_rating  # noqa: PLC0415
    from world.stealth.services import SNEAK_SOURCE  # noqa: PLC0415

    instances = list(concealments)
    others = [inst for inst in instances if inst.source_description != SNEAK_SOURCE]
    difficulties = []
    if others:
        severity = max(inst.effective_severity for inst in others)
        difficulties.append(severity * _CONCEALMENT_DETECT_DIFFICULTY_PER_SEVERITY)
    if len(others) < len(instances):
        difficulties.append(compute_obstacle_rating(hider, search_check))
    return max(difficulties)


def _held_clues(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[Clue]:
    """The leads the actor holds, oldest first."""
    from world.clues.models import CharacterClue  # noqa: PLC0415

    sheet = actor.character_sheet
    entry = None if sheet is None else sheet.roster_entry_or_none
    if entry is None:
        return []
    held = CharacterClue.objects.filter(roster_entry=entry).select_related("clue").order_by("pk")
    return [record.clue for record in held]


def _wants_research(clue: Clue) -> bool:
    """Whether a lab can work on this lead, and a finished project can pay it out."""
    from world.clues.constants import (  # noqa: PLC0415
        RESEARCHABLE_CLUE_TARGET_KINDS,
        ClueResolution,
    )

    return (
        clue.resolution_mode == ClueResolution.RESEARCH
        and clue.target_kind in RESEARCHABLE_CLUE_TARGET_KINDS
    )


def researchable_clues(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[Clue]:
    """The held leads that want researching at a lab, in the order ``search start`` lists them.

    A lead to a mission the actor has already held is used up: research pays a mission out
    once to each character (#5710).
    """
    from world.missions.models import MissionParticipant  # noqa: PLC0415

    leads = [clue for clue in _held_clues(actor) if _wants_research(clue)]
    missions = {clue.target_mission_id for clue in leads if clue.target_mission_id is not None}
    if not missions:
        return leads
    # The rule is ``world.clues.services.target_already_known``'s, which answers for one clue;
    # this asks the same for the whole list in one query. Change both together.
    already_held = set(
        MissionParticipant.objects.filter(
            character_id=actor.pk, is_contract_holder=True, instance__template_id__in=missions
        ).values_list("instance__template_id", flat=True)
    )
    return [clue for clue in leads if clue.target_mission_id not in already_held]


@dataclass(frozen=True)
class HeldLead(Shape):
    """A lead the actor holds: by its place in the list ``search start`` prints (``1``), by its
    name, or by its number on the web. The value is the ``Clue``."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.clues.models import Clue  # noqa: PLC0415

        return isinstance(value, Clue) and any(clue.pk == value.pk for clue in _held_clues(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        if typed.isascii() and typed.isdigit():
            listed = researchable_clues(actor)
            return [listed[int(typed) - 1]] if 1 <= int(typed) <= len(listed) else []
        return best_named(text, _held_clues(actor), lambda clue: [clue.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return researchable_clues(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.clues.models import Clue  # noqa: PLC0415

        clue_id = id_kwarg(raw_id)
        return None if clue_id is None else Clue.objects.filter(pk=clue_id).first()


@dataclass(frozen=True)
class WantsResearch(Requirement):
    """The lead is one that is researched at a lab: a research-mode lead about a secret, a
    codex entry or a mission. One a lab cannot work on is a found lead the act cannot
    use, and so is a lead to a mission the actor has already held, which the refusal says."""

    line: ClassVar[str] = TARGET_INVALID_MESSAGE

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
    ) -> Miss | None:
        from world.clues.constants import ClueTargetKind  # noqa: PLC0415
        from world.clues.models import Clue  # noqa: PLC0415
        from world.clues.services import target_already_known  # noqa: PLC0415

        if not isinstance(value, Clue) or not _wants_research(value):
            return (None, {})
        sheet = actor.character_sheet
        entry = None if sheet is None else sheet.roster_entry_or_none
        if (
            value.target_kind == ClueTargetKind.MISSION
            and entry is not None
            and target_already_known(value, entry)
        ):
            return (RefusalReason.MISSION_ALREADY_HELD, {"mission": value.target_mission.name})
        return None


@dataclass
class SearchAction(Action):
    """Search the current room for hidden clues (#1154).

    The thin action wrapper over ``world.clues.services.search_room``: charges the
    declarative AP + mental-fatigue cost (base ``run()``), resolves the seeded Search
    CheckType, and reports what the searcher turns up. All player-visible result text is
    PLACEHOLDER — rewrite in voice before launch.
    """

    key: str = "search"
    name: str = "Search"
    icon: str = "magnifying-glass"
    category: str = "investigation"
    target_type: TargetType = TargetType.SELF

    ap_cost: int = _SEARCH_AP_COST
    fatigue_cost: int = _SEARCH_FATIGUE_COST
    fatigue_category: str = ActionCategory.MENTAL

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.checks.models import CheckType  # noqa: PLC0415
        from world.clues.services import search_room  # noqa: PLC0415
        from world.room_features.trap_services import search_room_traps  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message="PLACEHOLDER There's nowhere to search.")
        try:
            room_profile = room.room_profile
        except RoomProfile.DoesNotExist:
            return ActionResult(
                success=False, message="PLACEHOLDER There's nothing to search here."
            )
        try:
            search_check = CheckType.objects.get(name=SEARCH_CHECK_TYPE_NAME)
        except CheckType.DoesNotExist:
            return ActionResult(success=False, message="PLACEHOLDER You can't search right now.")

        found = search_room(actor, room_profile, search_check)

        self._detect_concealed_characters(actor, search_check)

        # #3011: traps carry their own per-trap check type/difficulty, so this
        # is a sibling roll alongside the shared Search check above, not folded
        # into search_room itself — see search_room_traps' docstring.
        found_traps = search_room_traps(actor, room_profile)

        if not found and not found_traps:
            return ActionResult(success=True, message="PLACEHOLDER You search but turn up nothing.")
        lines = []
        if found:
            lines.append("PLACEHOLDER You uncover something:")
            lines += [f"  {clue.name} - {clue.description}" for clue in found]
        if found_traps:
            lines.append("PLACEHOLDER You spot a trap:")
            lines += [f"  {trap.name}" for trap in found_traps]
        return ActionResult(success=True, message="\n".join(lines))

    def _detect_concealed_characters(self, actor: ObjectDB, search_check: CheckType) -> None:
        """Roll the same Search check against every concealed character present,
        registering detection on success (#1225). Per-observer: does not affect
        other characters' ability to perceive the same target."""
        from world.checks.services import perform_check, settle_silent_find  # noqa: PLC0415
        from world.conditions.services import (  # noqa: PLC0415
            active_concealments,
            can_perceive,
            register_detection,
        )

        actor_sheet = actor.character_sheet
        if actor_sheet is None or actor.location is None:
            return
        detected_any = False
        for candidate in actor.location.contents:
            if candidate == actor or can_perceive(actor, candidate):
                continue
            concealments = active_concealments(candidate)
            if not concealments.exists():
                continue
            result = perform_check(
                actor,
                search_check,
                target_difficulty=_concealed_difficulty(candidate, concealments, search_check),
                silent=True,
            )
            if result.outcome is not None and result.outcome.success_level >= 0:
                settle_silent_find(actor, result)
                register_detection(actor_sheet, candidate)
                detected_any = True
        if detected_any and hasattr(actor, "send_room_state"):
            # A newly-detected character won't appear in the actor's room-occupant
            # list until the next natural refresh — push one now (#1225).
            actor.send_room_state()


@dataclass
class ListResearchLeadsAction(Action):
    """List the leads the actor holds that want researching at a lab (#1825).

    A listing: it changes nothing. The numbers it prints are the ones ``search start <#>`` reads.
    """

    key: str = "list_research_leads"
    name: str = "Research Leads"
    icon: str = "list"
    category: str = "investigation"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        clues = researchable_clues(actor)
        if not clues:
            return ActionResult(success=True, message="You hold no leads that want researching.")
        lines = ["|wLeads you could research:|n"]
        lines += [f"  {index}. {clue.name}" for index, clue in enumerate(clues, 1)]
        lines.append("Use |wsearch start <lead>|n at a research lab to open the investigation.")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class StartInvestigationAction(Action):
    """Open a collaborative investigation project at a research lab (#1825).

    The first player-facing start surface for RESEARCH projects: standing at an
    active LAB, holding a RESEARCH-mode clue — or physical crime evidence whose
    deed anchors a frame — opens the project that ``project/check`` contributions
    advance. Holding the evidence grants the counter-clue along the way (the
    physical item IS a lead). Duplicate active projects for the same clue are
    refused; join the existing one instead.
    """

    key: str = "start_investigation"
    name: str = "Start Investigation"
    icon: str = "folder-open"
    category: str = "investigation"
    action_category: ActionCategory = ActionCategory.MENTAL
    target_type: TargetType = TargetType.SELF

    # The lead is optional only because the web may name held physical evidence instead
    # (``evidence_id``); with neither, the action asks for a target. The web sends the lead as
    # ``clue_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "lead": Record(
            HeldLead(), optional=True, needs=(WantsResearch(),), kwarg_for_web="clue_id"
        ),
    }

    ap_cost: int = _SEARCH_AP_COST
    fatigue_cost: int = _SEARCH_FATIGUE_COST
    fatigue_category: str = ActionCategory.MENTAL

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.clues.research import start_research_project  # noqa: PLC0415
        from world.projects.constants import ProjectKind, ProjectStatus  # noqa: PLC0415
        from world.projects.models import Project  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        sheet = actor.character_sheet  # type: ignore[attr-defined] — typeclass property
        if sheet is None:
            return ActionResult(success=False, message="You have no character identity.")
        if not self._standing_at_lab(actor):
            return ActionResult(
                success=False,
                message="PLACEHOLDER You need a research lab to run an investigation from.",
            )
        clue = self._resolve_clue(sheet, kwargs)
        if isinstance(clue, ActionResult):
            return clue
        duplicate = Project.objects.filter(
            kind=ProjectKind.RESEARCH,
            status=ProjectStatus.ACTIVE,
            research_details__clue=clue,
        ).exists()
        if duplicate:
            return ActionResult(
                success=False,
                message="That trail is already under investigation; lend your checks to it.",
            )
        project = start_research_project(clue, active_persona_for_sheet(sheet))
        return ActionResult(
            success=True,
            message=(
                f"PLACEHOLDER You open an investigation: {clue.name}. "
                f"Advance it with |wproject/check {project.pk}|n contributions."
            ),
            data={"project_id": project.pk},
        )

    def _standing_at_lab(self, actor: ObjectDB) -> bool:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.room_features.constants import RoomFeatureServiceStrategy  # noqa: PLC0415
        from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

        room = actor.location
        if room is None:
            return False
        try:
            room_profile = room.room_profile
        except RoomProfile.DoesNotExist:
            return False
        return (
            RoomFeatureInstance.objects.filter(
                room_profile=room_profile,
                feature_kind__service_strategy=RoomFeatureServiceStrategy.LAB,
            )
            .active()
            .exists()
        )

    def _resolve_clue(self, sheet: Any, kwargs: dict[str, Any]) -> Any:
        """Resolve the investigation's clue from a held clue or held evidence.

        Returns the Clue, or a failure ActionResult (checked via isinstance by the
        caller — mirrors the guard-heavy action idiom).
        """
        from world.clues.services import acquire_clue  # noqa: PLC0415

        entry = sheet.roster_entry_or_none
        if entry is None:
            return ActionResult(success=False, message="You have no roster identity.")

        evidence_id = kwargs.get("evidence_id")
        if isinstance(evidence_id, int):
            clue_or_error = self._clue_from_evidence(sheet, evidence_id)
            if isinstance(clue_or_error, ActionResult):
                return clue_or_error
            acquire_clue(entry, clue_or_error)
            return clue_or_error

        clue = kwargs.get("lead")
        if clue is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        return clue

    def _clue_from_evidence(self, sheet: Any, evidence_id: int) -> Any:
        """The physical-evidence door: held frame evidence yields the accusation's clue."""
        from world.clues.constants import ClueTargetKind  # noqa: PLC0415
        from world.clues.models import Clue  # noqa: PLC0415
        from world.justice.models import AccusationCrimeClaim, CrimeEvidence  # noqa: PLC0415

        evidence = CrimeEvidence.objects.filter(pk=evidence_id).first()
        if evidence is None:
            return ActionResult(success=False, message="There's no such evidence.")
        instance = evidence.item_instance
        if instance is None or instance.holder_character_sheet != sheet:
            return ActionResult(success=False, message="You are not holding that evidence.")
        claim = (
            AccusationCrimeClaim.objects.filter(real_deed=evidence.deed)
            .select_related("secret")
            .first()
        )
        if claim is None:
            return ActionResult(
                success=False, message="That evidence anchors no accusation to unravel."
            )
        clue = Clue.objects.filter(
            target_kind=ClueTargetKind.SECRET, target_secret=claim.secret
        ).first()
        if clue is None:
            return ActionResult(
                success=False, message="No investigable trail leads from that evidence yet."
            )
        return clue

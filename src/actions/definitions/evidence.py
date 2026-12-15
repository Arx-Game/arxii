"""Evidence actions (#1825) — the criminal's post-crime moves, through the action seam.

Thin wrappers over ``world.justice.evidence``: **gather** claims the evidence lying at
a crime scene (a Skulduggery check that mints a real inventory item), **dispose**
destroys gathered evidence (dampening the deed's future pursuit-heat spread). The
tamper path is a Project (``world.justice.frame_jobs``), not an action here.

Each act names its evidence through an input (``evidence``, sent by the web as
``evidence_id``) found among the rows the actor may act on: what her own crime left in this
room, or what she holds. The listing prints the number each is named by.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.accusations import crime_kinds
from actions.definitions.row_inputs import RowByNumber
from actions.errors import TARGET_MISSING_MESSAGE
from actions.inputs.kinds import InputKind, Pair, PairValue, Record, Target, Text
from actions.inputs.shapes import FaceScope, KnownFace, NamedRow
from actions.types import ActionResult, PersonInput, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.justice.models import CrimeEvidence

# PLACEHOLDER cost magnitudes — tuned in a later author pass.
_EVIDENCE_AP_COST = 1
_EVIDENCE_FATIGUE_COST = 1

NO_HELD_EVIDENCE_MSG = "You hold no gathered evidence to doctor."


def _held_evidence_rows_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The gathered crime evidence the actor holds, as a queryset."""
    from world.justice.constants import EvidenceState  # noqa: PLC0415
    from world.justice.models import CrimeEvidence  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return CrimeEvidence.objects.none()
    return CrimeEvidence.objects.filter(
        state=EvidenceState.GATHERED,
        item_instance__holder_character_sheet=sheet,
        item_instance__destroyed_at__isnull=True,
    ).select_related("deed")


def held_evidence(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[CrimeEvidence]:
    """The gathered crime evidence the actor holds, in the order ``frame`` lists it."""
    return list(_held_evidence_rows_of(actor))


def _held_evidence_rows() -> NamedRow:
    from world.justice.models import CrimeEvidence  # noqa: PLC0415

    return NamedRow(CrimeEvidence, _held_evidence_rows_of, name_field="deed.title")


def _own_evidence_here_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """What the actor's own crime left lying in her room: she knows what she left behind, and
    finding someone else's is discovery's job."""
    from world.justice.constants import EvidenceState  # noqa: PLC0415
    from world.justice.models import CrimeEvidence  # noqa: PLC0415

    sheet = actor.character_sheet
    room = actor.location
    if sheet is None or room is None:
        return CrimeEvidence.objects.none()
    return CrimeEvidence.objects.filter(
        state=EvidenceState.AT_SCENE,
        room_profile_id=room.pk,
        deed__persona__character_sheet=sheet,
    ).select_related("deed")


def _held_any_evidence_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """Every piece of crime evidence the actor holds, gathered or produced."""
    from world.justice.models import CrimeEvidence  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return CrimeEvidence.objects.none()
    return CrimeEvidence.objects.filter(
        item_instance__holder_character_sheet=sheet,
        item_instance__destroyed_at__isnull=True,
    ).select_related("deed")


def _anchored_cases_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> Any:
    """The filed accusations the actor knows of that rest on a real deed."""
    from world.justice.models import AccusationCrimeClaim  # noqa: PLC0415
    from world.secrets.models import Secret  # noqa: PLC0415

    sheet = actor.character_sheet
    if sheet is None:
        return Secret.objects.none()
    return Secret.objects.filter(
        pk__in=AccusationCrimeClaim.objects.filter(real_deed__isnull=False).values("secret"),
        known_by__roster_entry__character_sheet=sheet,
    ).distinct()


def _evidence_here_rows() -> NamedRow:
    from world.justice.models import CrimeEvidence  # noqa: PLC0415

    return NamedRow(CrimeEvidence, _own_evidence_here_of, name_field="deed.title")


def _any_held_evidence_rows() -> NamedRow:
    from world.justice.models import CrimeEvidence  # noqa: PLC0415

    return NamedRow(CrimeEvidence, _held_any_evidence_of, name_field="deed.title")


def _anchored_cases() -> RowByNumber:
    from world.secrets.models import Secret  # noqa: PLC0415

    return RowByNumber(Secret, _anchored_cases_of)


@dataclass
class ListEvidenceAction(Action):
    """List the evidence of the actor's own crime lying here and the evidence she holds."""

    key: str = "list_evidence"
    name: str = "Evidence"
    icon: str = "list"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        lines: list[str] = []
        here = list(_own_evidence_here_of(actor))
        if here:
            lines.append("|wYour crime's leavings, here:|n")
            lines += [f"  {evidence.pk}. traces of: {evidence.deed.title}" for evidence in here]
        held = list(_held_any_evidence_of(actor))
        if held:
            lines.append("|wEvidence you hold:|n")
            lines += [
                f"  {evidence.pk}. {evidence.deed.title} ({evidence.get_state_display()})"
                for evidence in held
            ]
        if not lines:
            return ActionResult(
                success=True, message="No evidence of yours lies here, and you hold none."
            )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ListCaseEvidenceAction(Action):
    """List the filed cases the actor could pull evidence from."""

    key: str = "list_case_evidence"
    name: str = "Filed Cases"
    icon: str = "list"
    category: str = "investigation"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        cases = list(_anchored_cases_of(actor))
        if not cases:
            return ActionResult(
                success=True, message="You know of no filed cases with evidence to produce."
            )
        lines = ["|wFiled cases you could pull evidence from:|n"]
        lines += [f"  {secret.pk}. {secret.content}" for secret in cases]
        lines.append("Use |wevidence produce <#>|n (needs standing with the local law).")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class GatherEvidenceAction(Action):
    """Gather the evidence a crime left at this scene (#1825)."""

    key: str = "gather_evidence"
    name: str = "Gather Evidence"
    icon: str = "hand"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    ap_cost: int = _EVIDENCE_AP_COST
    fatigue_cost: int = _EVIDENCE_FATIGUE_COST
    fatigue_category: str = ActionCategory.PHYSICAL

    # Left out, the one trace her crime left here; with several she must name one.
    inputs: ClassVar[dict[str, InputKind]] = {
        "evidence": Record(_evidence_here_rows(), optional=True, kwarg_for_web="evidence_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.justice.evidence import EvidenceError, gather_evidence  # noqa: PLC0415

        evidence = kwargs.get("evidence")
        if evidence is None:
            here = list(_own_evidence_here_of(actor))
            if len(here) != 1:
                return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
            evidence = here[0]
        try:
            result = gather_evidence(actor, evidence)
        except EvidenceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if not result.success:
            return ActionResult(
                success=True,
                message="PLACEHOLDER You paw through the scene but come away with nothing usable.",
            )
        return ActionResult(
            success=True,
            message="PLACEHOLDER You quietly pocket what the crime left behind.",
            data={"evidence_id": evidence.pk},
        )


@dataclass
class DisposeEvidenceAction(Action):
    """Destroy gathered evidence, erasing the trail it would have fed (#1825)."""

    key: str = "dispose_evidence"
    name: str = "Dispose of Evidence"
    icon: str = "fire"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    ap_cost: int = _EVIDENCE_AP_COST
    fatigue_cost: int = _EVIDENCE_FATIGUE_COST
    fatigue_category: str = ActionCategory.PHYSICAL

    inputs: ClassVar[dict[str, InputKind]] = {
        "evidence": Record(_any_held_evidence_rows(), kwarg_for_web="evidence_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.justice.evidence import EvidenceError, dispose_evidence  # noqa: PLC0415

        evidence = kwargs["evidence"]
        try:
            result = dispose_evidence(actor, evidence)
        except EvidenceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if not result.success:
            return ActionResult(
                success=True,
                message="PLACEHOLDER You can't quite bring yourself to make it disappear cleanly.",
            )
        return ActionResult(
            success=True,
            message="PLACEHOLDER The evidence is gone, as far as anyone can prove.",
        )


@dataclass
class StartFrameJobAction(Action):
    """Open a frame-job project — doctor held evidence to pin the crime on a patsy (#1825).

    Thin over ``world.justice.frame_jobs.start_frame_job``: the workshop gate, the
    evidence/crime-kind/patsy guards, and the consent check all live in the service
    (and consent is re-checked at project completion).
    """

    key: str = "start_frame_job"
    name: str = "Start Frame Job"
    icon: str = "mask"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.MENTAL
    target_type: TargetType = TargetType.SINGLE
    # The frame is pinned on the face named, worn now or not; the culprit check compares faces,
    # so nothing it hands back ties that face to the character behind it (#5403).
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset()

    # PLACEHOLDER cost magnitudes — a heavier lift than the light smear.
    ap_cost: int = 2
    fatigue_cost: int = 1
    fatigue_category: str = ActionCategory.MENTAL

    # The patsy is the face named, worn now or not (a record about a person); the crime kind
    # and the claim are one input, ``<crime-kind> : <the claim>``. Left out, the evidence is
    # the most recent the actor gathered. The web sends ``evidence_id`` and
    # ``{"crime_kind_id": ..., "content": ...}``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(KnownFace(FaceScope.RECORD)),
        "crime": Pair(
            Record(crime_kinds(), kwarg_for_web="crime_kind_id"),
            Text(kwarg_for_web="content"),
            optional_second=True,
        ),
        "evidence": Record(_held_evidence_rows(), optional=True, kwarg_for_web="evidence_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.justice.evidence import EvidenceError  # noqa: PLC0415
        from world.justice.frame_jobs import start_frame_job  # noqa: PLC0415

        person = kwargs.get("target")
        crime = kwargs.get("crime")
        if not isinstance(person, PersonInput) or not isinstance(crime, PairValue):
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        content = (crime.second or "").strip()
        if not content:
            return ActionResult(success=False, message="Frame them for what? (say the claim)")
        # One held evidence = the obvious pick; several = the most recent gather.
        evidence = kwargs.get("evidence")
        if evidence is None:
            held = held_evidence(actor)
            if not held:
                return ActionResult(success=False, message=NO_HELD_EVIDENCE_MSG)
            evidence = held[0]
        target_persona = person.persona
        try:
            project = start_frame_job(
                actor,
                evidence=evidence,
                subject_persona=target_persona,
                crime_kind=crime.first,
                content=content,
            )
        except EvidenceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"PLACEHOLDER You spread the evidence across the workbench and set to work "
                f"on {target_persona.name}'s ruin. Advance it with |wproject/check {project.pk}|n."
            ),
            data={"project_id": project.pk},
        )


@dataclass
class ListFrameEvidenceAction(Action):
    """List the gathered evidence the actor holds that a frame job could doctor (#1825)."""

    key: str = "list_frame_evidence"
    name: str = "Evidence to doctor"
    icon: str = "list"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        held = held_evidence(actor)
        if not held:
            return ActionResult(success=True, message=NO_HELD_EVIDENCE_MSG)
        lines = ["|wEvidence you could pervert:|n"]
        lines += [f"  {evidence.pk}. {evidence.deed.title}" for evidence in held]
        lines.append("Use |wframe <character> = <crime-kind> : <the claim>|n at a workshop.")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ProduceCaseEvidenceAction(Action):
    """Pull a filed frame's evidence out of the case file for scrutiny (#1825).

    Authority-gated in the service (``has_local_authority`` — standing under the
    room's enforcing society; PLACEHOLDER predicate refined by #2378). Piloted
    characters only — nothing automated produces or examines evidence.
    """

    key: str = "produce_case_evidence"
    name: str = "Produce Case Evidence"
    icon: str = "box-archive"
    category: str = "investigation"
    action_category: ActionCategory = ActionCategory.MENTAL
    target_type: TargetType = TargetType.SELF

    ap_cost: int = _EVIDENCE_AP_COST
    fatigue_cost: int = _EVIDENCE_FATIGUE_COST
    fatigue_category: str = ActionCategory.MENTAL

    # The case is the filed accusation, named by the number ``evidence produce`` prints.
    inputs: ClassVar[dict[str, InputKind]] = {
        "case": Record(_anchored_cases(), kwarg_for_web="secret_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.justice.case_file import produce_case_evidence  # noqa: PLC0415
        from world.justice.evidence import EvidenceError  # noqa: PLC0415

        try:
            evidence = produce_case_evidence(actor, kwargs["case"])
        except EvidenceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                "PLACEHOLDER The clerk unseals the case file and lays the evidence in your hands."
            ),
            data={"evidence_id": evidence.pk},
        )


@dataclass
class ExamineEvidenceAction(Action):
    """Scrutinize produced evidence against the framer's tamper craft (#1825)."""

    key: str = "examine_evidence"
    name: str = "Examine Evidence"
    icon: str = "magnifying-glass-chart"
    category: str = "investigation"
    action_category: ActionCategory = ActionCategory.MENTAL
    target_type: TargetType = TargetType.SELF

    ap_cost: int = _EVIDENCE_AP_COST
    fatigue_cost: int = _EVIDENCE_FATIGUE_COST
    fatigue_category: str = ActionCategory.MENTAL

    inputs: ClassVar[dict[str, InputKind]] = {
        "evidence": Record(_any_held_evidence_rows(), kwarg_for_web="evidence_id"),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.justice.case_file import examine_evidence  # noqa: PLC0415
        from world.justice.evidence import EvidenceError  # noqa: PLC0415

        evidence = kwargs["evidence"]
        try:
            result = examine_evidence(actor, evidence)
        except EvidenceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if not result.success:
            return ActionResult(
                success=True,
                message="PLACEHOLDER You pore over it but can't say what, if anything, is off.",
            )
        if evidence.tamper_quality is not None:
            return ActionResult(
                success=True,
                message=(
                    "PLACEHOLDER Something IS off: the seams of a forger's hand. "
                    "You've found a thread worth pulling."
                ),
                data={"evidence_id": evidence.pk},
            )
        return ActionResult(
            success=True,
            message="PLACEHOLDER Nothing is off about it; the evidence is what it seems.",
        )

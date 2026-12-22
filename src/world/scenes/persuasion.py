"""Persuasion lifecycle shared by direct and consent resolution."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.utils import timezone

from world.mechanics.meters import advance, available, definition, project
from world.roster.services.activity import is_player_character
from world.scenes.action_models import PersuasionContest
from world.scenes.social_meters import PERSUASION

if TYPE_CHECKING:
    from collections.abc import Iterable

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.combat.models import CombatEncounter
    from world.magic.models import Technique
    from world.mechanics.meters import Transition
    from world.scenes.action_models import SceneActionRequest
    from world.scenes.models import Persona, Scene


@dataclass
class Attempt:
    """Called exactly when the main roll lands, before consequence selection."""

    contest: PersuasionContest
    resisted: bool
    round_number: int | None
    movement: Transition | None = None

    @property
    def inputs(self) -> dict:
        return {
            "event": "resist" if self.resisted else "argue",
            "actor": self.contest.target if self.resisted else self.contest.actor,
            "role": "target" if self.resisted else "initiator",
            "round_number": self.round_number,
        }

    def __call__(self, roll: CheckResult) -> bool:
        if self.movement is None:
            self.movement = advance(
                self.contest,
                PERSUASION,
                value=self.contest.progress,
                facts={"tier": roll.success_level},
                field="progress",
                start=True,
                **self.inputs,
            )
            if not self.movement.allowed:
                msg = "This attempt is unavailable."
                raise ValueError(msg)
            if self.movement.closed:
                close(self.contest)
        return self.permits("target_effects")

    def permits(self, operation: str) -> bool:
        return self.movement is not None and operation in self.movement.effects

    def projection(self) -> dict:
        bar = project(self.contest, PERSUASION, self.contest.progress)
        bar["closed"] = self.contest.closed_at is not None
        if self.permits("accept"):
            bar["stage"] = bar["upper_label"]
        elif self.permits("dismiss"):
            bar["stage"] = bar["lower_label"]
        return bar


def describe(bar: dict) -> str:
    return (
        f"{bar.get('stage', bar['label'])}: {bar['lower_label']} ({bar['low']}) "
        f"— {bar['value']} — {bar['upper_label']} ({bar['high']})."
    )


def close(contest: PersuasionContest) -> None:
    contest.closed_at = timezone.now()
    contest.save(update_fields=["closed_at"])


def existing(
    actor: CharacterSheet,
    target: CharacterSheet,
    scene: Scene | None,
    encounter: CombatEncounter | None,
) -> PersuasionContest | None:
    """Lock the initiator even before the first contest exists."""
    type(actor).objects.select_for_update().values_list("pk", flat=True).get(pk=actor.pk)
    contest = (
        PersuasionContest.objects.select_for_update()
        .filter(
            actor=actor, target=target, scene=scene, encounter=encounter, closed_at__isnull=True
        )
        .first()
    )
    if contest:
        contest.refresh_from_db()
        if contest.expires_at and contest.expires_at <= timezone.now():
            advance(contest, PERSUASION, "expire", contest.progress, field="progress")
            close(contest)
            return None
    return contest


def _continue_existing_contest(
    contest: PersuasionContest, request: SceneActionRequest | None, aim: str
) -> PersuasionContest | None:
    opening = contest.opening_request
    if opening and request is None:
        msg = "Continue through the original consent request."
        raise ValidationError(msg)
    if (
        opening
        and request
        and (
            opening.initiator_persona_id != request.initiator_persona_id
            or opening.target_persona_id != request.target_persona_id
            or opening.aim != request.aim
        )
    ):
        msg = "That request has changed."
        raise ValidationError(msg)
    if not opening and request:
        contest.opening_request = request
        contest.aim = ""
        contest.save(update_fields=["opening_request", "aim"])
    elif not opening and aim != contest.aim:
        close(contest)
        return None
    return contest


def prepare(  # noqa: PLR0913
    actor: CharacterSheet,
    target: CharacterSheet,
    *,
    scene: Scene | None = None,
    request: SceneActionRequest | None = None,
    aim: str = "",
    resisted: bool = False,
) -> Attempt:
    """Validate context and timing under the same lock that covers spending."""
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415
    from world.scenes.constants import ACTIVE_SCENE_ROUND_STATUSES  # noqa: PLC0415

    roller = target if resisted else actor
    if not is_player_character(roller):
        msg = "Only a player character can roll persuasion."
        raise ValidationError(msg)
    if scene and scene.is_finished:
        msg = "That scene has ended."
        raise ValidationError(msg)
    seat = (
        CombatParticipant.objects.filter(
            character_sheet=roller,
            status=ParticipantStatus.ACTIVE,
            encounter__status__in=ACTIVE_SCENE_ROUND_STATUSES,
        )
        .select_related("encounter")
        .order_by("-pk")
        .first()
    )
    encounter = seat.encounter if seat and scene is None else None
    contest = existing(actor, target, scene, encounter)
    if contest:
        contest = _continue_existing_contest(contest, request, aim)
    if not contest:
        contest = PersuasionContest.objects.create(
            actor=actor,
            target=target,
            scene=scene,
            encounter=encounter,
            opening_request=request,
            aim="" if request else aim,
        )
        if not scene and not encounter:
            duration = definition(contest, PERSUASION).duration_seconds
            contest.expires_at = timezone.now() + timedelta(seconds=duration)
            contest.save(update_fields=["expires_at"])
    attempt = Attempt(contest, resisted, seat.encounter.round_number if seat else None)
    if not available(contest, PERSUASION, facts={"tier": 0}, **attempt.inputs):
        msg = "Wait before trying persuasion again."
        raise ValidationError(msg)
    return attempt


def resume(  # noqa: PLR0913
    scene: Scene,
    initiator: Persona,
    target: Persona,
    aim: str,
    delivery: str,
    receivers: Iterable[Persona] | None,
    technique: Technique | None,
) -> SceneActionRequest | None:
    """Reuse the opening request while its aim, faces and audience still match."""
    from world.scenes.action_constants import ActionRequestStatus  # noqa: PLC0415
    from world.scenes.action_models import SceneActionRequest  # noqa: PLC0415

    contest = existing(initiator.character_sheet, target.character_sheet, scene, None)
    if not contest:
        return None
    opening = contest.opening_request
    if opening is None:
        if contest.aim != aim:
            close(contest)
        return None
    opening = SceneActionRequest.objects.select_for_update().get(pk=opening.pk)
    opening.refresh_from_db()
    if (
        opening.initiator_persona_id != initiator.pk
        or opening.target_persona_id != target.pk
        or opening.aim != aim
        or opening.delivery != delivery
        or opening.technique != technique
        or set(opening.delivery_receivers.values_list("pk", flat=True))
        != {r.pk for r in receivers or []}
    ):
        close(contest)
        return None
    if opening.status != ActionRequestStatus.RESOLVED:
        msg = "That request is still awaiting an answer."
        raise ValidationError(msg)
    return opening

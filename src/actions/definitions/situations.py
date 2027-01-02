"""JUNIOR-GM-tier Actions: place authored scenario content into the actor's room.

``SetSituationAction`` (#1895) instantiates a whole ``SituationTemplate``;
``PlaceChallengeAction`` (#2865) places a single authored ``ChallengeTemplate``
against a named thing in the room, for the impromptu beat no authored situation
covers. Both mint the same class of live ``ChallengeInstance`` row (ADR-0091),
so both gate at JUNIOR.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.gm_shift import challenge_level_label, resolve_severity_shift
from actions.inputs.kinds import InputKind, Record, Text
from actions.inputs.shapes import NamedRow
from actions.prerequisites import MinimumGMLevelPrerequisite
from actions.types import ActionContext, ActionResult, TargetType
from world.gm.constants import GMLevel
from world.mechanics.challenge_resolution import instantiate_challenge
from world.mechanics.models import ChallengeTemplate, SituationTemplate
from world.mechanics.situation_services import (
    create_challenge_target_object,
    instantiate_situation,
)

_TARGET_NAME_MAX_LENGTH = 100


def _situation_templates(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return SituationTemplate.objects.all()


def _challenge_templates(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return ChallengeTemplate.objects.all()


@dataclass
class SetSituationAction(Action):
    """JUNIOR-tier GM action: instantiate a SituationTemplate into the actor's current room.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="set_situation"``,
    ``situation_id=<SituationTemplate.pk>``.

    Gated on ``MinimumGMLevelPrerequisite(GMLevel.JUNIOR)`` (#2117; staff
    bypass preserved) -- this mints live ``Challenge``/``ChallengeInstance``
    rows (ADR-0091), one tier above bare approval.
    """

    key: str = "set_situation"
    name: str = "Set Situation"
    icon: str = "map"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "situation": Record(
            NamedRow(SituationTemplate, _situation_templates), id_keys=("situation_template_id",)
        )
    }

    def get_prerequisites(self) -> list:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        template = kwargs["situation"]
        try:
            instantiate_situation(template, actor.location, placed_by_sheet=actor.character_sheet)
        except ObjectDoesNotExist:
            return ActionResult(
                success=False,
                message="This room isn't set up to hold that situation's traps.",
            )

        return ActionResult(success=True, message=f"{template.name} is now part of this room.")


@dataclass
class PlaceChallengeAction(Action):
    """JUNIOR-tier GM action: place ONE authored ChallengeTemplate in this room (#2865).

    The lightweight path #2866 left missing. A JUNIOR GM funnelled off
    ``InvokeCatalogCheckAction`` (SENIOR-gated) previously had only
    ``SetSituationAction``, which needs a whole pre-authored ``SituationTemplate``
    — nothing to reach for when an impromptu moment needs real stakes right now.

    Dispatch convention
    -------------------
    REGISTRY ActionRef: ``registry_key="place_challenge"``,
    ``template_id=<ChallengeTemplate.pk>``,
    ``target="<what embodies it>"``, and optionally exactly one of
    ``edge_reason`` / ``setback_reason``.

    Still catalog-only (ADR-0110): the GM picks an *authored* challenge and names
    what embodies it. The approaches offered against it, its consequences, and its
    discovery type are the template's own — nothing here composes a challenge, an
    approach, or a consequence pool. The single adaptation permitted is the bounded,
    reason-carrying one-band shift the module invariant already allows, persisted on
    the instance so resolution and the audit trail read the same number.

    Mints a standalone ``ChallengeInstance`` (``situation_instance=None``) — a legal
    row shape since the field was made nullable, and the same shape the reactive
    combat challenges have always used.
    """

    key: str = "place_challenge"
    name: str = "Place Challenge"
    icon: str = "flag"
    category: str = "gm"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "template": Record(
            NamedRow(ChallengeTemplate, _challenge_templates), id_keys=("challenge_template_id",)
        ),
        "target": Text(text_keys=("target_object_name",)),
        "edge_reason": Text(optional=True, label="edge"),
        "setback_reason": Text(optional=True, label="setback"),
    }

    def get_prerequisites(self) -> list:
        return [MinimumGMLevelPrerequisite(GMLevel.JUNIOR)]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        template = kwargs["template"]
        target_name = str(kwargs["target"]).strip()[:_TARGET_NAME_MAX_LENGTH]

        location = actor.location
        if location is None:
            return ActionResult(success=False, message="You are nowhere to place that.")

        shift = resolve_severity_shift(
            template.severity_level,
            str(kwargs.get("edge_reason") or "").strip(),
            str(kwargs.get("setback_reason") or "").strip(),
        )
        if isinstance(shift, ActionResult):
            return shift
        adjustment, reason, shift_note = shift

        # One transaction: a failed adjustment write must not strand the target
        # object it was created for.
        with transaction.atomic():
            target = create_challenge_target_object(target_name)
            instance = instantiate_challenge(template, location=location, target_object=target)
            if adjustment:
                instance.severity_adjustment_tenths = adjustment
                instance.adjustment_reason = reason
                instance.save(update_fields=["severity_adjustment_tenths", "adjustment_reason"])

        hidden_note = "" if instance.is_revealed else " (hidden until discovered)"
        message = (
            f"{template.name} placed on {target_name} "
            f"({challenge_level_label(instance.effective_severity)}){shift_note}{hidden_note}."
        )
        return ActionResult(success=True, message=message)

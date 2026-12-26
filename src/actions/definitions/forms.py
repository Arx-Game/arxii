"""Form-shift actions — the ``shift_form`` / ``revert_form`` REGISTRY actions
(#1111 slice 4). Wraps ``world.forms.services.assume_alternate_self`` /
``revert_alternate_self`` so telnet and the web share one ``action.run()`` path.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record
from actions.inputs.requirements import HasCapability, Requirement
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.forms.models import AlternateSelf

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def own_alternate_selves(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - a scope takes the acting character
) -> QuerySet[AlternateSelf]:
    """The alternate selves the actor's sheet holds, oldest first, and none for an object with
    no sheet. The order is fixed so the number in a "More than one match" list (``2-the beast``)
    always names the same row."""
    sheet = actor.character_sheet
    if sheet is None:
        return AlternateSelf.objects.none()
    return AlternateSelf.objects.filter(character_id=sheet.pk).order_by("pk")


ALTERNATE_SELF = NamedRow(AlternateSelf, own_alternate_selves, name_field="display_name")

NO_SHEET_MESSAGE = "You have no character sheet."

# Safe message for the no-active-alt-self revert case. Mirrors the service's
# ``_NO_ACTIVE_ALT_SELF_MSG`` but kept here so the action never reaches into the
# service's private constant or — worse — leaks an exception's ``str()``.
_NO_ACTIVE_ALT_SELF_ACTION_MSG = "You have no alternate self to revert."
_REVERT_RESISTED_MSG = "You cannot change back."


@dataclass
class ShiftFormAction(Action):
    """Assume an alternate self — swap in form/persona facets, assume the
    stat + ability suites. NOT gated by ``in_control``: you can assume (or be
    forced into) an alternate self while not in control (moon madness, rage).

    The ``alternate_self`` input is an ``AlternateSelf`` owned by the actor's sheet, typed as
    its name and sent by the web as ``alternate_self_id``. A foreign or unknown one is refused
    as not found.
    The alt-self's optional ``persona`` FK must also belong to the actor's
    sheet — a cross-sheet persona (bad seed/admin edit) is rejected before
    reaching ``set_active_persona`` rather than raising an uncaught
    ``ActivePersonaError``.
    """

    key: str = "shift_form"
    name: str = "Assume Form"
    icon: str = "paw-print"
    category: str = "forms"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "alternate_self": Record(ALTERNATE_SELF, label="form")
    }
    needs: ClassVar[tuple[Requirement, ...]] = (HasCapability("at_will_shifting", minimum=1),)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.forms.constants import TransformationCause  # noqa: PLC0415
        from world.forms.services import (  # noqa: PLC0415
            AlternateSelfActiveError,
            FormOwnershipError,
        )
        from world.forms.services.transformation import (  # noqa: PLC0415
            trigger_transformation,
        )
        from world.scenes.services import ActivePersonaError  # noqa: PLC0415

        sheet = actor.sheet_data
        alt = kwargs["alternate_self"]
        # Defense in depth: the alt-self's ``form`` and ``persona`` FKs should
        # belong to this sheet too. ``switch_form`` raises ``FormOwnershipError``
        # and ``set_active_persona`` raises ``ActivePersonaError`` (both ValueError
        # subclasses) on a cross-sheet FK — catch them here and surface the safe
        # message instead of letting them propagate uncaught (``Action.run``
        # calls ``execute`` bare, so an uncaught exception becomes a 500 on the
        # web path). Routes through ``trigger_transformation`` (the cause-path
        # seam) so the at-will command shares the audit hook + variance path
        # with the technique/trigger cause-paths (#1604); ``instance_value``
        # defaults to 1.0 — except for a moon-bound shifter (#2845), whose form
        # drinks the moonlight: a shift under a clear full moon scales the whole
        # stat suite up (voluntary and forced shifts alike, ruled 2026-07-31).
        instance_value = self._moon_instance_value(actor, sheet)
        try:
            active = trigger_transformation(
                sheet, alt, cause=TransformationCause.COMMAND, instance_value=instance_value
            )
        except AlternateSelfActiveError as exc:
            # A different alt-self is already active — revert it first.
            return ActionResult(success=False, message=exc.user_message)
        except ActivePersonaError:
            return ActionResult(success=False, message=ActivePersonaError.user_message)
        except FormOwnershipError:
            return ActionResult(success=False, message=FormOwnershipError.user_message)
        return ActionResult(
            success=True,
            message=f"You assume {alt.display_name or 'an alternate self'}.",
            data={"active_alternate_self_id": active.pk, "alternate_self_id": alt.pk},
        )

    @staticmethod
    def _moon_instance_value(actor: ObjectDB, sheet: Any) -> float:
        """Moon-clarity multiplier for moon-bound shifters; 1.0 for everyone else."""
        from world.species.moon_pull import moon_clarity_instance_value  # noqa: PLC0415
        from world.species.moon_sensitivity import is_moon_bound  # noqa: PLC0415

        if not is_moon_bound(sheet):
            return 1.0
        return moon_clarity_instance_value(actor, actor.location)


@dataclass
class RevertFormAction(Action):
    """Revert the active alternate self — restore return anchors, delete the
    granted stat + ability suites. A character under a compulsion (rage) rolls its
    resist check to change back and stays as they are on a failed roll; a self Audere
    brought out that must be talked down holds her until an ally rallies her or she
    breaks free (``RevertBlockedError``); anyone else, including a character whose
    compulsion has ended, changes back freely (#4802, #4887).
    """

    key: str = "revert_form"
    name: str = "Revert Form"
    icon: str = "arrow-uturn-left"
    category: str = "forms"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.forms.services import (  # noqa: PLC0415
            AlternateSelfActiveError,
            FormOwnershipError,
            RevertBlockedError,
            attempt_revert_form,
        )
        from world.scenes.services import ActivePersonaError  # noqa: PLC0415

        sheet = actor.sheet_data
        try:
            attempt = attempt_revert_form(sheet)
        except RevertBlockedError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ActivePersonaError:
            # The active alt-self's persona FK points at another sheet (bad
            # seed/admin edit). Surface the safe message — never ``str(exc)``.
            return ActionResult(success=False, message=ActivePersonaError.user_message)
        except FormOwnershipError:
            # The active alt-self's form FK points at another character (bad
            # seed/admin edit). Surface the safe message — never ``str(exc)``.
            return ActionResult(success=False, message=FormOwnershipError.user_message)
        except AlternateSelfActiveError as exc:
            # Revert clears the active alt-self, so this shouldn't fire from
            # the service — but if it ever does, surface the safe message.
            return ActionResult(success=False, message=exc.user_message)
        except ValueError:
            # No active alt-self to revert. Safe constant — not ``str(exc)``,
            # which would leak the exception's text (CLAUDE.md: never ``str(exc)``
            # in responses).
            return ActionResult(success=False, message=_NO_ACTIVE_ALT_SELF_ACTION_MSG)
        if not attempt.allowed:
            message = attempt.line if attempt.waiting else f"{attempt.line} {_REVERT_RESISTED_MSG}"
            return ActionResult(success=False, message=message)
        return ActionResult(success=True, message="You revert to your true self.")


@dataclass
class ListAlternateSelvesAction(Action):
    """Say which alternate self the actor wears and which she holds (#1111).

    A listing: the active self, then each alternate self with the facets it grants, and the
    warning that changing back takes a roll while a compulsion holds her.
    """

    key: str = "list_alternate_selves"
    name: str = "Alternate Selves"
    icon: str = "list"
    category: str = "forms"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.conditions.control_loss import has_compulsion  # noqa: PLC0415
        from world.roster.services.activity import is_player_character  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=NO_SHEET_MESSAGE)
        lines: list[str] = [self._active_self_line(sheet)]
        alts = list(AlternateSelf.objects.filter(character_id=sheet.pk).order_by("display_name"))
        if alts:
            lines.append("Available alternate selves:")
            lines.extend(f"  {self._alt_label(alt)}" for alt in alts)
        else:
            lines.append("You have no alternate selves.")
        # Only a player character rolls; an NPC changes back with no roll.
        if has_compulsion(sheet.character) and is_player_character(sheet):
            lines.append("Something compels you. You must win a roll to change back.")
        return ActionResult(success=True, message="\n".join(lines))

    @staticmethod
    def _active_self_line(sheet: Any) -> str:
        """One line naming the active alternate self, or the true self."""
        from world.forms.models import ActiveAlternateSelf  # noqa: PLC0415

        active = (
            ActiveAlternateSelf.objects.filter(character=sheet)
            .select_related("alternate_self")
            .first()
        )
        if active is not None and active.alternate_self is not None:
            name = active.alternate_self.display_name or "an alternate self"
            return f"You are in {name}."
        return "You are in your true self."

    @staticmethod
    def _alt_label(alt: AlternateSelf) -> str:
        """Display label for one alternate self, annotated with its facets."""
        label = alt.display_name or "unnamed"
        facets: list[str] = []
        if alt.persona is not None:
            facets.append(f"persona {alt.persona.name}")
        if alt.form_id is not None:
            facets.append("form")
        if alt.combat_profile_id is not None:
            facets.append("combat profile")
        if facets:
            label += f" ({', '.join(facets)})"
        return label

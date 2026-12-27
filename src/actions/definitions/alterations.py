"""Magical alteration (Mage Scar) actions.

`ResolveAlterationAction` is the action.run() seam for resolving a pending
Mage Scar, shared by the web ``PendingAlterationViewSet.resolve`` action and the
upcoming telnet ``CmdMageScar``. It validates the pending alteration, dispatches
to ``validate_alteration_resolution`` + ``resolve_pending_alteration``, and
returns a user-safe ``ActionResult`` for both surfaces.

`SetScarLookAction` (#5403) changes where a resolved scar sits on the body and what a
magical sight reads of it, from the web ``MageScarViewSet``.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import logging
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.inputs.kinds import Choice, InputKind, Number, Record, Text, sent_as
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.conditions.models import DamageType
from world.items.constants import BodyRegion
from world.magic.models import MagicalAlterationTemplate, PendingAlteration
from world.magic.types import AlterationResolutionError

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet


class ScarVisibility(StrEnum):
    """Whether a scar shows at rest, as a player types it and as the web sends it."""

    YES = "yes"
    NO = "no"


def _open_pendings(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    """The pending Mage Scars the actor's character has not yet resolved."""
    from world.magic.constants import PendingAlterationStatus  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return PendingAlteration.objects.none()
    return PendingAlteration.objects.filter(
        character=sheet, status=PendingAlterationStatus.OPEN
    ).select_related("character", "origin_resonance")


def _library_entries(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return MagicalAlterationTemplate.objects.filter(is_library_entry=True).select_related(
        "condition_template"
    )


def _any_template(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return MagicalAlterationTemplate.objects.select_related("condition_template")


def _damage_types(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return DamageType.objects.all()


def _entry_lines(kwargs: dict[str, Any]) -> dict[str, str]:
    """The scar's entry line and the bearer's own line from the action's kwargs (#5422)."""
    return {
        "entry_line": str(kwargs.get("entry_line") or "").strip(),
        "own_entry_line": str(kwargs.get("own_entry_line") or "").strip(),
    }


@dataclass
class ResolveAlterationAction(Action):
    """Resolve a pending Mage Scar from the library or from scratch."""

    key: str = "resolve_alteration"
    name: str = "Resolve a Mage Scar"
    icon: str = "scar"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    # The pending scar is found by its number or its resonance's name; a library entry or a
    # parent by its number or its scar's name. The web sends each under ``<name>_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "pending": Record(NamedRow(PendingAlteration, _open_pendings, "origin_resonance.name")),
        "library_template": Record(
            NamedRow(MagicalAlterationTemplate, _library_entries, "condition_template.name"),
            optional=True,
            label="template",
        ),
        "name": Text(optional=True),
        "player_description": Text(optional=True, label="player"),
        "observer_description": Text(optional=True, label="observer"),
        "weakness_damage_type": Record(
            NamedRow(DamageType, _damage_types), optional=True, label="weakness"
        ),
        "weakness_magnitude": Number(minimum=0, optional=True, label="weakness size"),
        "resonance_bonus_magnitude": Number(minimum=0, optional=True, label="bonus size"),
        "social_reactivity_magnitude": Number(minimum=0, optional=True, label="reactivity size"),
        "is_visible_at_rest": Choice(ScarVisibility, optional=True, label="visible"),
        "parent_template": Record(
            NamedRow(MagicalAlterationTemplate, _any_template, "condition_template.name"),
            optional=True,
            label="parent",
        ),
        "region": sent_as("body_region", Choice(BodyRegion, optional=True)),
        "entry_line": Text(optional=True, label="entry"),
        "own_entry_line": Text(optional=True, label="own entry"),
    }

    def _resolve_library(  # noqa: PLR0913 - the pick, its actor and the refused entry lines
        self,
        pending: PendingAlteration,
        library_template: MagicalAlterationTemplate,
        account: AccountDB | None,
        is_staff: bool,
        sheet: CharacterSheet,
        entry_lines: dict[str, str],
    ) -> tuple[Any, str]:
        """Resolve via a library entry; return (resolution_result, error_message)."""
        from world.magic.services import (  # noqa: PLC0415
            resolve_pending_alteration,
            validate_alteration_resolution,
        )

        try:
            errors = validate_alteration_resolution(
                pending_tier=pending.tier,
                pending_affinity_id=pending.origin_affinity_id,
                pending_resonance_id=pending.origin_resonance_id,
                payload={"library_entry_pk": library_template.pk, **entry_lines},
                is_staff=is_staff,
                character_sheet=sheet,
                is_cosmetic=pending.is_cosmetic,
            )
            if errors:
                return None, "; ".join(errors)

            result = resolve_pending_alteration(
                pending=pending,
                name=library_template.condition_template.name,
                player_description=library_template.condition_template.player_description,
                observer_description=library_template.condition_template.observer_description,
                weakness_damage_type=library_template.weakness_damage_type,
                weakness_magnitude=library_template.weakness_magnitude,
                resonance_bonus_magnitude=library_template.resonance_bonus_magnitude,
                social_reactivity_magnitude=library_template.social_reactivity_magnitude,
                is_visible_at_rest=library_template.is_visible_at_rest,
                resolved_by=account,
                library_template=library_template,
            )
        except AlterationResolutionError as exc:
            return None, exc.user_message
        except Exception:
            logger.exception("Mage Scar resolution failed")
            return None, "Your Mage Scar could not be resolved. Contact staff."
        return result, ""

    def _resolve_scratch(
        self,
        pending: PendingAlteration,
        kwargs: dict[str, Any],
        account: AccountDB | None,
        is_staff: bool,
        sheet: CharacterSheet,
    ) -> tuple[Any, str]:
        """Resolve via player-authored scratch fields; return (result, error_message)."""
        from world.magic.services import (  # noqa: PLC0415
            resolve_pending_alteration,
            validate_alteration_resolution,
        )

        name = kwargs.get("name", "")
        player_description = kwargs.get("player_description", "")
        observer_description = kwargs.get("observer_description", "")
        weakness_damage_type = kwargs.get("weakness_damage_type")
        weakness_magnitude = kwargs.get("weakness_magnitude") or 0
        resonance_bonus_magnitude = kwargs.get("resonance_bonus_magnitude") or 0
        social_reactivity_magnitude = kwargs.get("social_reactivity_magnitude") or 0
        is_visible_at_rest = kwargs.get("is_visible_at_rest") == ScarVisibility.YES
        parent_template = kwargs.get("parent_template")
        is_library_entry = kwargs.get("is_library_entry", False)
        body_region = str(kwargs.get("body_region") or "")
        sight_text = str(kwargs.get("sight_text") or "").strip()
        entry_lines = _entry_lines(kwargs)
        missing = [
            word
            for word, value in (
                ("name", name),
                ("player", player_description),
                ("observer", observer_description),
            )
            if not str(value).strip()
        ]
        if missing:
            return None, f"To write your own Mage Scar, also give: {', '.join(sorted(missing))}."

        weakness_damage_type_id = weakness_damage_type.pk if weakness_damage_type else None
        parent_template_id = parent_template.pk if parent_template else None
        payload = {
            "tier": pending.tier,
            "origin_affinity_id": pending.origin_affinity_id,
            "origin_resonance_id": pending.origin_resonance_id,
            "name": name,
            "player_description": player_description,
            "observer_description": observer_description,
            "weakness_damage_type_id": weakness_damage_type_id,
            "weakness_magnitude": weakness_magnitude,
            "resonance_bonus_magnitude": resonance_bonus_magnitude,
            "social_reactivity_magnitude": social_reactivity_magnitude,
            "is_visible_at_rest": is_visible_at_rest,
            "parent_template_id": parent_template_id,
            "is_library_entry": is_library_entry,
            "body_region": body_region,
            "sight_text": sight_text,
            **entry_lines,
        }
        try:
            errors = validate_alteration_resolution(
                pending_tier=pending.tier,
                pending_affinity_id=pending.origin_affinity_id,
                pending_resonance_id=pending.origin_resonance_id,
                payload=payload,
                is_staff=is_staff,
                character_sheet=sheet,
                is_cosmetic=pending.is_cosmetic,
            )
            if errors:
                return None, "; ".join(errors)

            result = resolve_pending_alteration(
                pending=pending,
                name=name,
                player_description=player_description,
                observer_description=observer_description,
                weakness_damage_type=weakness_damage_type,
                weakness_magnitude=weakness_magnitude,
                resonance_bonus_magnitude=resonance_bonus_magnitude,
                social_reactivity_magnitude=social_reactivity_magnitude,
                is_visible_at_rest=is_visible_at_rest,
                resolved_by=account,
                parent_template=parent_template,
                body_region=body_region,
                sight_text=sight_text,
                **entry_lines,
            )
        except AlterationResolutionError as exc:
            return None, exc.user_message
        except Exception:
            logger.exception("Mage Scar resolution failed")
            return None, "Your Mage Scar could not be resolved. Contact staff."
        return result, ""

    def _resolve_pending(
        self,
        actor: ObjectDB,
        sheet: CharacterSheet,
        kwargs: dict[str, Any],
    ) -> tuple[Any, str]:
        """Dispatch the pending scar the inputs found; return (result, error_message)."""
        from world.scenes.scene_admin_services import resolve_actor_account  # noqa: PLC0415

        pending = kwargs["pending"]
        account = resolve_actor_account(actor)
        is_staff = bool(account and account.is_staff)
        library_template = kwargs.get("library_template")
        if library_template is not None:
            return self._resolve_library(
                pending,
                library_template,
                account,
                is_staff,
                sheet,
                _entry_lines(kwargs),
            )
        return self._resolve_scratch(
            pending,
            kwargs,
            account,
            is_staff,
            sheet,
        )

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ActionResult(
                success=False,
                message="Only characters can resolve Mage Scars.",
            )

        result, message = self._resolve_pending(actor, sheet, kwargs)
        if result is not None:
            return ActionResult(
                success=True,
                message=f"You resolve the Mage Scar '{result.template.condition_template.name}'.",
                data={"status": "RESOLVED", "event_id": result.event.pk},
            )
        return ActionResult(success=False, message=message)


@dataclass
class ListPendingAlterationsAction(Action):
    """List the Mage Scars the character has yet to resolve (#1490, #5350)."""

    key: str = "list_pending_alterations"
    name: str = "Pending Mage Scars"
    icon: str = "scar"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        pendings = list(_open_pendings(actor).select_related("origin_affinity", "triggering_scene"))
        if not pendings:
            return ActionResult(success=True, message="You have no pending Mage Scars.")
        lines = ["|wPending Mage Scars:|n"]
        for pending in pendings:
            scene = pending.triggering_scene
            scene_text = f" (scene {scene.pk})" if scene else ""
            cosmetic_text = " (cosmetic: no drawbacks, does not hold back advancement)"
            lines.append(
                f"  [#{pending.pk}] Tier {pending.get_tier_display()}: "
                f"{pending.origin_affinity.name}/{pending.origin_resonance.name}{scene_text}"
                f"{cosmetic_text if pending.is_cosmetic else ''}"
            )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class SetScarLookAction(Action):
    """Change a Mage Scar's spot on the body and its sight text (#5403).

    Kwargs: ``scar_id`` (the scar the character bears), ``body_region`` and ``sight_text``.
    A value that is not sent stays as it is; a blank one goes back to the scar template's.
    Any Mage Scar the character bears can be changed (``editable_scars``).
    """

    key: str = "set_scar_look"
    name: str = "Change a Mage Scar"
    icon: str = "scar"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.exceptions import ScarLookRefused  # noqa: PLC0415
        from world.magic.services.alterations import (  # noqa: PLC0415
            editable_scars,
            set_scar_look,
        )

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ActionResult(success=False, message=ScarLookRefused.user_message)
        scar_id = kwargs.get("scar_id")
        scar = (
            editable_scars([sheet.pk]).filter(pk=scar_id).first()
            if isinstance(scar_id, int)
            else None
        )
        if scar is None:
            return ActionResult(success=False, message=ScarLookRefused.user_message)
        body_region = kwargs.get("body_region")
        sight_text = kwargs.get("sight_text")
        try:
            set_scar_look(
                scar,
                body_region=None if body_region is None else str(body_region),
                sight_text=None if sight_text is None else str(sight_text).strip(),
            )
        except ScarLookRefused as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Saved {scar.condition.name}.",
            data={"scar_id": scar.pk},
        )

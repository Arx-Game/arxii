"""Deed-scene Actions — spread a tale and save a written deed account (#1503).

Both actions are `SCENE_ADAPTIVE` and return `None` from `round_declaration`, so they resolve
immediately while still participating in anti-spam gating and pose-order tracking.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import Choice, InputKind, Record, Text
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.fatigue.constants import EffortLevel
from world.scenes.models import Persona, Scene
from world.skills.models import Specialization
from world.societies.models import LegendEntry

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _own_faces(actor: ObjectDB) -> Any:
    """The faces the actor holds: the ones she may tell a tale or write an account as."""
    return Persona.objects.filter(character_sheet=actor.sheet_data)


def _scenes(actor: ObjectDB) -> Any:
    """The scenes a web client may name; the account's part in one is checked when it is used."""
    del actor
    return Scene.objects.all()


def _deeds_known(actor: ObjectDB) -> Any:
    """The deeds any face the actor holds knows, which are the ones she may name.

    The face she tells as or writes as may be one she is not wearing (the page names it), so
    which face knows the deed is asked again once that face is known (``_face_knows``).
    """
    from world.societies.spread_services import get_spreadable_deeds  # noqa: PLC0415

    known = {
        pk
        for face in _own_faces(actor)
        for pk in get_spreadable_deeds(face).values_list("pk", flat=True)
    }
    return LegendEntry.objects.filter(pk__in=known)


def _face_told_as(actor: ObjectDB, kwargs: dict[str, Any]) -> Persona:
    """The face the page named, else the one she wears."""
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    return kwargs.get("persona") or active_persona_for_sheet(actor.sheet_data)


def _face_knows(face: Persona, deed: LegendEntry) -> bool:
    from world.societies.spread_services import get_spreadable_deeds  # noqa: PLC0415

    return get_spreadable_deeds(face).filter(pk=deed.pk).exists()


_FACE_NOT_AWARE = "This persona is not aware of that deed."


def _spread_forms(actor: ObjectDB) -> Any:
    """The forms a teller may apply when spreading."""
    from world.societies.spread_services import get_spread_specializations  # noqa: PLC0415

    del actor
    return get_spread_specializations()


@dataclass
class SpreadTaleAction(Action):
    """Spread a tale about a deed the actor's persona knows.

    The face is the one the page names (``persona_id``, one of her own) and else the one she
    wears; the scene is the one the page names (``scene_id``) and else the one her room holds.
    inputs:
        deed: a deed that face knows, by title or number (the web sends ``deed_id``).
        effort: how hard she tells it, medium when left out.
        specialization: an optional Performance form (the web sends ``specialization_id``).
        pose: optional in-character pose text.
    """

    inputs: ClassVar[dict[str, InputKind]] = {
        "persona": Record(NamedRow(Persona, _own_faces), optional=True),
        "scene": Record(NamedRow(Scene, _scenes), optional=True),
        "deed": Record(NamedRow(LegendEntry, _deeds_known, name_field="title")),
        "effort": Choice(EffortLevel, optional=True),
        "specialization": Record(NamedRow(Specialization, _spread_forms), optional=True),
        "pose": Text(optional=True),
    }

    key: str = "spread_tale"
    name: str = "Spread a Tale"
    icon: str = "megaphone"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    @staticmethod
    def _resolve_account(actor: ObjectDB, scene: Any, kwargs: dict[str, Any]) -> Any:
        """Resolve the requesting account, or None if it isn't a scene participant."""
        account = actor.account
        if account is None:
            requester_id = kwargs.get("requester_account_id")
            if requester_id is not None:
                from evennia.accounts.models import AccountDB  # noqa: PLC0415

                account = AccountDB.objects.filter(pk=requester_id).first()
        if account is None or not scene.participants.filter(pk=account.pk).exists():
            return None
        return account

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.locations.activity_services import room_activity_band  # noqa: PLC0415
        from world.scenes.action_services import create_and_resolve_area_action  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
        from world.societies.spread_services import (  # noqa: PLC0415
            SPREAD_TALE_ACTION_KEY,
            get_or_create_spread_a_tale_template,
            spread_check_modifiers,
        )

        sheet = actor.sheet_data
        persona = _face_told_as(actor, kwargs)
        scene = kwargs.get("scene") or get_active_scene(actor.location)
        if scene is None:
            return ActionResult(success=False, message="There is no active scene here.")
        account = self._resolve_account(actor, scene, kwargs)
        if account is None:
            return ActionResult(success=False, message="You are not a participant in this scene.")

        deed = kwargs["deed"]
        if not _face_knows(persona, deed):
            return ActionResult(success=False, message=_FACE_NOT_AWARE)
        specialization = kwargs.get("specialization")
        extra_modifiers = spread_check_modifiers(sheet.character, specialization)
        template = get_or_create_spread_a_tale_template()

        try:
            result = create_and_resolve_area_action(
                scene=scene,
                initiator_persona=persona,
                action_template=template,
                action_key=SPREAD_TALE_ACTION_KEY,
                pose_text=kwargs.get("pose") or "",
                effort_level=str(kwargs.get("effort") or EffortLevel.MEDIUM.value),
                spread_deed_target=deed,
                extra_modifiers=extra_modifiers,
            )
        except ValidationError as exc:
            return ActionResult(success=False, message=exc.messages[0])
        except ValueError:
            return ActionResult(
                success=False,
                message="The tale could not be spread right now.",
            )

        main = result.action_resolution.main_result
        outcome = main.check_result.outcome_name if main and main.check_result else "Unknown"
        band = room_activity_band(scene.room).label
        return ActionResult(
            success=True,
            message=f"You spread the tale of {deed.title}.",
            data={"resolved": True, "outcome": outcome, "band": band},
        )

    def round_declaration(self, ctx: Any, **kwargs: Any) -> tuple[Any, dict[str, Any]] | None:
        """Immediate resolution only."""
        return None


@dataclass
class SaveDeedStoryAction(Action):
    """Save (or replace) the written account the actor's face holds of a deed.

    The face is the one the page names (``persona_id``, one of her own) and else the one she
    wears. inputs:
        deed: a deed that face knows, by title or number (the web sends ``deed_id``).
        text: The written account.
    """

    inputs: ClassVar[dict[str, InputKind]] = {
        "persona": Record(NamedRow(Persona, _own_faces), optional=True),
        "deed": Record(NamedRow(LegendEntry, _deeds_known, name_field="title")),
        "text": Text(),
    }

    key: str = "save_deed_story"
    name: str = "Save Deed Story"
    icon: str = "quill"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.spread_services import save_deed_story  # noqa: PLC0415

        persona = _face_told_as(actor, kwargs)
        text = str(kwargs["text"]).strip()
        if not text:
            return ActionResult(success=False, message="You must write something.")
        if not _face_knows(persona, kwargs["deed"]):
            return ActionResult(success=False, message=_FACE_NOT_AWARE)

        story = save_deed_story(author_persona=persona, deed=kwargs["deed"], text=text)
        return ActionResult(
            success=True,
            message="You record your account of the deed.",
            data={"story_id": story.pk, "author_name": persona.name, "text": story.text},
        )

    def round_declaration(self, ctx: Any, **kwargs: Any) -> tuple[Any, dict[str, Any]] | None:
        """Immediate resolution only."""
        return None

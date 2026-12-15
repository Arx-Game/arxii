"""Identity actions: wear, list, create and describe the actor's own faces (#1347, #1127).

``set_active_persona`` wraps ``world.scenes.services.set_active_persona`` (the sole mutator of
``CharacterSheet.active_persona``) so telnet (``CmdPersona``) and the web
``PersonaViewSet.set_active`` share one ``action.run()`` path. The listing, the two creations
and the guise bio are thin actions over the same ``scenes.services`` functions the web
``create-established`` / ``create-mask`` / ``profile`` routes call.

A face is one of the actor's own personas, found by name or number; a foreign or unknown one is
the shared not-found line, which names only what was typed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record, Text
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.character_sheets.models import CharacterSheet
from world.scenes.models import Persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

_GUISE_FIELDS = ("concept", "quote", "background")


def _own_personas(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The personas of the actor's own sheet, in the order they were made."""
    try:
        sheet = actor.sheet_data
    except CharacterSheet.DoesNotExist:
        return Persona.objects.none()
    return Persona.objects.filter(character_sheet_id=sheet.pk).order_by("pk")


# One of the actor's own faces, by its name (any case, else the start of one) or its number.
OWN_PERSONA = NamedRow(Persona, _own_personas)


@dataclass
class _PersonaAction(Action):
    """Shared metadata of the persona actions."""

    category: str = "identity"
    target_type: TargetType = TargetType.SELF


@dataclass
class SetActivePersonaAction(_PersonaAction):
    """Switch the actor's active persona (identity they present as).

    The ``persona`` input is one of the actor's own personas (the web sends ``persona_id``).
    A foreign or unknown one is not found, which says nothing about whether it exists.
    """

    key: str = "set_active_persona"
    name: str = "Wear Face"
    icon: str = "mask"

    inputs: ClassVar[dict[str, InputKind]] = {"persona": Record(OWN_PERSONA)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        persona: Persona,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.services import ActivePersonaError, set_active_persona  # noqa: PLC0415

        try:
            set_active_persona(actor.sheet_data, persona)
        except ActivePersonaError:
            return ActionResult(success=False, message=ActivePersonaError.user_message)
        return ActionResult(
            success=True,
            message=f"You present as {persona.name}.",
            data={"active_persona_id": persona.pk},
        )


@dataclass
class ListPersonasAction(_PersonaAction):
    """List the actor's own faces, marking the one she wears."""

    key: str = "list_personas"
    name: str = "List Faces"
    icon: str = "mask"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        sheet = actor.sheet_data
        active = active_persona_for_sheet(sheet)
        personas = list(sheet.personas.all())
        if not personas:
            return ActionResult(success=True, message="You have no personas.")
        lines = []
        for persona in personas:
            label = (
                f"{persona.name} ({persona.get_persona_type_display()}, "
                f"{persona.get_fame_tier_display()})"
            )
            if active is not None and persona.pk == active.pk:
                label += " ◄ active"
            lines.append(label)
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class CreatePersonaAction(_PersonaAction):
    """Mint a durable established identity for the actor."""

    key: str = "create_persona"
    name: str = "Create Identity"
    icon: str = "mask"

    inputs: ClassVar[dict[str, InputKind]] = {"name": Text()}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        name: str,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.services import PersonaCreationError, create_persona  # noqa: PLC0415

        # is_staff lives on the Account, not the puppeted Character.
        account = actor.account
        bypass = bool(account and account.is_staff)
        try:
            persona = create_persona(
                actor.sheet_data, name=name, persona_type="established", bypass_cap=bypass
            )
        except PersonaCreationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"Created established identity '{persona.name}'. "
                f"Switch with: persona {persona.name}"
            ),
            data={"persona_id": persona.pk},
        )


@dataclass
class CreateMaskAction(_PersonaAction):
    """Create a temporary anonymous mask and wear it."""

    key: str = "create_mask"
    name: str = "Don Mask"
    icon: str = "mask"

    inputs: ClassVar[dict[str, InputKind]] = {"name": Text()}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        name: str,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.services import PersonaCreationError, create_mask  # noqa: PLC0415

        try:
            mask = create_mask(actor.sheet_data, name=name)
        except PersonaCreationError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You don a mask: '{mask.name}'. You are now presenting as it.",
            data={"persona_id": mask.pk},
        )


@dataclass
class PersonaProfileAction(_PersonaAction):
    """View or author a cover identity's own (fabricated) bio (#1270).

    A cover identity carries its own bio so its absence does not out it as fake. With no field
    typed the action shows the guise; each field typed is written.
    """

    key: str = "persona_profile"
    name: str = "Guise Bio"
    icon: str = "mask"

    inputs: ClassVar[dict[str, InputKind]] = {
        "persona": Record(OWN_PERSONA),
        "concept": Text(optional=True),
        "quote": Text(optional=True),
        "background": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        persona: Persona,
        **kwargs: Any,
    ) -> ActionResult:
        from world.scenes.services import GuiseProfileError, set_persona_profile  # noqa: PLC0415

        # Each field the player typed is a string; one left out is None.
        fields = {key: kwargs[key] for key in _GUISE_FIELDS if kwargs.get(key) is not None}
        if not fields:
            return ActionResult(success=True, message=self._guise_text(persona))
        try:
            set_persona_profile(persona, **fields)
        except GuiseProfileError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Updated the guise bio for '{persona.name}': {', '.join(fields)}.",
            data={"persona_id": persona.pk},
        )

    @staticmethod
    def _guise_text(persona: Persona) -> str:
        """A persona's current guise bio, or a prompt to author one."""
        profile = persona.profile
        if profile is None:
            return (
                f"'{persona.name}' has no guise bio yet. Author one with: "
                f"persona profile {persona.name} concept=..."
            )
        lines = [f"|wGuise bio for {persona.name}:|n"]
        for field_name in _GUISE_FIELDS:
            value = getattr(profile, field_name)
            lines.append(f"  {field_name.title()}: {value or '(unset)'}")
        return "\n".join(lines)

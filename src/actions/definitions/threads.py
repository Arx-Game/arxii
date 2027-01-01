"""Thread-weaving as a real Action (telnet + web converge on action.run()).

Wraps the ``weave_thread`` service so the cross-cutting ``action.run`` machinery
(prerequisites, AP/fatigue, enhancements, events) applies uniformly — the #1331
ritual template applied to a direct-viewset mutation (#1337).

The web (``ThreadSerializer``) names its anchor with ``target_kind`` and ``target``, which
are not inputs and reach the action as sent. A typed line names exactly one anchor by its
own input (``trait``, ``track``, ``capstone``, ``facet``, ``technique``, ``role`` or
``mantle``); SANCTUM is woven by ``sanctum weave`` and GIFT is committed by the species-gift
pipeline, so neither has an input here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.magic_shapes import OwnThread
from actions.errors import (
    TARGET_INVALID_MESSAGE,
    TARGET_MISSING_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.kinds import InputKind, Pair, Record, Target, Text
from actions.inputs.shapes import NamedRow, PersonSeen, Shape
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, PersonInput, TargetType
from world.covenants.models import CovenantRole
from world.items.models import Mantle
from world.magic.constants import TargetKind
from world.magic.models import Facet, Resonance, Technique
from world.relationships.models import RelationshipCapstone, RelationshipType
from world.traits.models import Trait

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.relationships.models import CharacterRelationship


def _every(model: type[Any]) -> Any:
    """A scope that reads every row of ``model``: a catalog row is named by its name."""

    def scope(_actor: ObjectDB) -> QuerySet[Any]:  # noqa: OBJECTDB_PARAM - a scope takes the actor
        return model.objects.all()

    return scope


def _own_capstones(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[RelationshipCapstone]:
    """The capstones recorded on the actor's own relationships."""
    return RelationshipCapstone.objects.filter(relationship__source_id=actor.pk).select_related(
        "journal_entry"
    )


@dataclass(frozen=True)
class OwnCapstone(Shape):
    """One of the actor's own recorded capstones, by its number or its title.

    ``title`` is computed (a receipt has no authored title column: it derives from the journal
    entry's title or reads "Soul Tether Formation"), so a typed title is matched in Python
    against each capstone's ``title``, in any case and whole. The value is the capstone; the
    web sends its number as ``capstone_id``.
    """

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return (
            isinstance(value, RelationshipCapstone)
            and value.pk is not None
            and _own_capstones(actor).filter(pk=value.pk).exists()
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        typed = text.strip().lstrip("#")
        if not typed:
            return []
        rows = list(_own_capstones(actor))
        if typed.isascii() and typed.isdigit():
            return [row for row in rows if row.pk == int(typed)]
        return [row for row in rows if row.title.lower() == typed.lower()]

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return list(_own_capstones(actor))

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        row_id = id_kwarg(raw_id)
        return None if row_id is None else _own_capstones(actor).filter(pk=row_id).first()


# The web names its anchor with these two kwargs; a typed line names an input instead.
_TARGET_KIND = "target_kind"
_TRACK = "track"

# Each anchor input, with the thread anchor kind it names. ``track`` is the caller's own side of
# a relationship and is resolved in the action.
_ANCHOR_KINDS: dict[str, str] = {
    "trait": TargetKind.TRAIT,
    "capstone": TargetKind.RELATIONSHIP_CAPSTONE,
    "facet": TargetKind.FACET,
    "technique": TargetKind.TECHNIQUE,
    "role": TargetKind.COVENANT_ROLE,
    "mantle": TargetKind.MANTLE,
}


@dataclass
class WeaveThreadAction(Action):
    """Create a new Thread anchored to a target the actor is unlocked for."""

    key: str = "weave_thread"
    name: str = "Weave Thread"
    icon: str = "link"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "resonance": Record(NamedRow(Resonance, _every(Resonance))),
        "trait": Record(NamedRow(Trait, _every(Trait)), optional=True),
        # The partner here, then the kind of tie: ``track=Marcus:Trust``.
        "track": Pair(
            Target(PersonSeen()),
            Record(NamedRow(RelationshipType, _every(RelationshipType))),
            optional=True,
        ),
        "capstone": Record(OwnCapstone(), optional=True),
        "facet": Record(NamedRow(Facet, _every(Facet)), optional=True),
        "technique": Record(NamedRow(Technique, _every(Technique)), optional=True),
        "role": Record(NamedRow(CovenantRole, _every(CovenantRole)), optional=True),
        "mantle": Record(NamedRow(Mantle, _every(Mantle)), optional=True),
        "name": Text(optional=True),
    }

    def get_prerequisites(self) -> list:
        from actions.prerequisites import PendingRitualEffectPrerequisite  # noqa: PLC0415

        return [PendingRitualEffectPrerequisite("Rite of Weaving")]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Validate eligibility (in the service) and create the thread."""
        from world.covenants.exceptions import CovenantRoleNeverHeldError  # noqa: PLC0415
        from world.magic.exceptions import (  # noqa: PLC0415
            MantleNotClearedError,
            RelationshipBondNotOwned,
            RelationshipTierTooLow,
            TechniqueNotOwned,
            ThreadAnchorTakenError,
            WeavingUnlockMissing,
        )
        from world.magic.services import weave_thread  # noqa: PLC0415

        sheet = actor.sheet_data
        anchor = _anchor(sheet, kwargs)
        if isinstance(anchor, ActionResult):
            return anchor
        target_kind, target = anchor
        try:
            thread = weave_thread(
                character_sheet=sheet,
                target_kind=target_kind,
                target=target,
                resonance=kwargs["resonance"],
                name=kwargs.get("name", ""),
                description=kwargs.get("description", ""),
            )
        except (
            WeavingUnlockMissing,
            CovenantRoleNeverHeldError,
            MantleNotClearedError,
            RelationshipBondNotOwned,
            RelationshipTierTooLow,
            TechniqueNotOwned,
            ThreadAnchorTakenError,
        ) as exc:
            return ActionResult(success=False, message=exc.user_message)

        from world.magic.models import PendingRitualEffect  # noqa: PLC0415

        PendingRitualEffect.objects.filter(
            character=sheet, ritual__name__iexact="Rite of Weaving"
        ).delete()

        return ActionResult(
            success=True,
            message=f"You weave a new thread channeling {thread.resonance}.",
            data={"thread": thread},
        )


def _track_side(sheet: CharacterSheet, track: Any) -> CharacterRelationship | ActionResult:
    """The caller's OWN side toward the named partner, for the named ``RelationshipType`` (#3957),
    or the refusal when she holds no such tie. The tie is the one with the face in front of her
    (#5403)."""
    from world.relationships.faces import own_side_toward  # noqa: PLC0415

    person: PersonInput = track.first
    rel_type: RelationshipType = track.second
    side = own_side_toward(sheet, person.persona)
    if side is None or not side.open_labels().filter(type=rel_type).exists():
        refused = InputRefused(
            TARGET_INVALID_MESSAGE,
            RefusalReason.LACKS_PROPERTY,
            {
                "target": person.persona.name,
                "property": f"someone you hold a {rel_type.name} tie with",
            },
        )
        return ActionResult(success=False, message=refused.user_message)
    return side


def _anchor(sheet: CharacterSheet, kwargs: dict[str, Any]) -> tuple[str, Any] | ActionResult:
    """What the thread is anchored to, as ``(target_kind, target)``.

    The web sends the pair itself. A typed line names exactly one anchor input: none is a
    target left out, and more than one is not a valid target.
    """
    if _TARGET_KIND in kwargs:
        return kwargs[_TARGET_KIND], kwargs["target"]
    named = [name for name in (*_ANCHOR_KINDS, _TRACK) if kwargs.get(name) is not None]
    if not named:
        return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
    if len(named) > 1:
        return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
    if named[0] == _TRACK:
        side = _track_side(sheet, kwargs["track"])
        if isinstance(side, ActionResult):
            return side
        return TargetKind.RELATIONSHIP_TRACK, side
    return _ANCHOR_KINDS[named[0]], kwargs[named[0]]


@dataclass
class MoveThreadAction(Action):
    """Move a facet thread to another facet, for gold (#6164)."""

    key: str = "move_thread"
    name: str = "Move Thread"
    icon: str = "link"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "thread": Record(OwnThread()),
        "facet": Record(NamedRow(Facet, _every(Facet))),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.currency.constants import format_coppers  # noqa: PLC0415
        from world.magic.exceptions import (  # noqa: PLC0415
            ThreadAnchorTakenError,
            ThreadCannotMove,
        )
        from world.magic.services.threads import (  # noqa: PLC0415
            move_thread_to_facet,
            thread_move_cost,
        )

        thread, facet = kwargs["thread"], kwargs["facet"]
        left, cost = thread.target_facet, thread_move_cost(thread)
        try:
            move_thread_to_facet(thread, facet)
        except (ThreadAnchorTakenError, ThreadCannotMove) as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Your thread moves from {left.name} to {facet.name} for "
            f"{format_coppers(cost)}.",
            data={"thread": thread},
        )

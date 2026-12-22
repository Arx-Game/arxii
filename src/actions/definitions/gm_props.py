"""GM improv prop-staging actions (#2503) — "are there torches in here?" made real.

Mid-scene, a GM materializes a curated ``ItemTemplate`` as a physical prop in the
room (``StagePropAction``) or tags an existing object with a curated ``Property``
(``StagePropertyAction``). Both are name-curated (existing catalog rows only,
resolved by exact pk-or-name via ``resolve_model_by_pk_or_name`` — no freeform
creation) and gated to the room's active scene GM/owner or staff, mirroring
``dramatic_moments.py``'s ``_account_can_gm_scene`` predicate (staff, or
``scene.is_gm``/``scene.is_owner``) resolved from the room's active scene via
``world.scenes.interaction_services.get_active_scene`` — the same room-scoped
scene resolver ``endorse.py``/``react.py`` use.

A staged prop rides the same materialization chokepoint Task 2 built
(``world.items.services.materialize.materialize_item_game_object_in_room``), so
it carries its template's default ``ObjectProperty`` rows and is immediately
visible to Task 3's bare-object ``get_available_actions`` scan — no extra wiring.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.db.models import QuerySet

from actions.base import Action
from actions.errors import (
    NOT_ABLE_MESSAGE,
    NOT_IN_ROOM_MESSAGE,
    TARGET_INVALID_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.kinds import InputKind, Pair, PairValue, Record, Target
from actions.inputs.shapes import NamedRow, Present, Shape, best_named, perceives
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import Prerequisite
from actions.types import ActionResult, PersonInput, TargetType
from commands.utils.gm_resolution import resolve_account_or_none
from world.items.models import ItemTemplate
from world.magic.models import Resonance, Substance
from world.magic.types.substance import MarkOutcome
from world.mechanics.models import Property

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB


def _account_can_gm_room(actor: ObjectDB, account: AccountDB | None) -> bool:
    """True when ``account`` is staff, or the GM/owner of the actor's room's active scene."""
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    if account is None:
        return False
    if account.is_staff:
        return True
    scene = get_active_scene(actor.location)
    if scene is None:
        return False
    return bool(scene.is_gm(account) or scene.is_owner(account))


@dataclass
class RoomGMPrerequisite(Prerequisite):
    """The actor is staff, or the GM or owner of the active scene in their room (#2503).

    The refusal is the shared "You are not able to do that.".
    """

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        if _account_can_gm_room(actor, resolve_account_or_none(actor)):
            return True, ""
        return False, NOT_ABLE_MESSAGE


def _every_row_of(model: type[Any]) -> Any:
    def scope(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
        return model.objects.all()

    return scope


_ITEM_TEMPLATE = NamedRow(ItemTemplate, _every_row_of(ItemTemplate))
_PROPERTY = NamedRow(Property, _every_row_of(Property))
_SUBSTANCE = NamedRow(Substance, _every_row_of(Substance))


def _object_of(value: object) -> ObjectDB | None:
    """The object a ``Present`` value stands for: the character behind a person, else the thing."""
    return value.character if isinstance(value, PersonInput) else value


def _resolve_target_obj(actor: ObjectDB, kwargs: dict[str, Any]) -> ObjectDB | None:
    """Resolve the ``target`` kwarg -- a bound ``Present`` value, or ``target_id`` (web list).

    Falls back to the actor's own room (staging a property on the room itself —
    "this room is dark") when neither is supplied. Scoped to the actor's current
    location for the ``target_id`` case so a GM can't tag an object elsewhere.
    """
    target = kwargs.get("target")
    if target is not None:
        return _object_of(target)
    target_id = kwargs.get("target_id")
    if target_id is not None:
        from evennia.objects.models import ObjectDB as _ObjectDB  # noqa: PLC0415

        try:
            pk = int(target_id)
        except (TypeError, ValueError):
            return None
        return _ObjectDB.objects.filter(pk=pk, db_location=actor.location).first()
    return actor.location


@dataclass
class StagePropAction(Action):
    """GM improv: instantiate a curated ``ItemTemplate`` as a physical prop, here."""

    key: str = "stage_prop"
    name: str = "Stage Prop"
    icon: str = "sparkles"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "item_template": Record(_ITEM_TEMPLATE, label="prop"),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [RoomGMPrerequisite()]

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.items.services.staging import stage_prop  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        game_object = stage_prop(kwargs["item_template"], room)
        return ActionResult(
            success=True,
            message=f"Created {game_object.db_key} in this room.",
            data={"object_id": game_object.pk},
        )


@dataclass
class StagePropertyAction(Action):
    """GM improv: attach/refresh a curated ``Property`` on an object in the room.

    The target is anything in the room, or the room itself when none is named.
    """

    key: str = "stage_property"
    name: str = "Stage Property"
    icon: str = "tag"
    category: str = "items"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "property": Record(_PROPERTY),
        "target": Target(Present(room=True), optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [RoomGMPrerequisite()]

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.mechanics.services import stage_property  # noqa: PLC0415

        property_obj = kwargs["property"]
        target = _resolve_target_obj(actor, kwargs)
        if target is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        value = kwargs.get("value") or 1
        stage_property(target, property_obj, int(value))
        return ActionResult(
            success=True,
            message=f"{target.db_key} is now {property_obj.name}.",
            data={"object_id": target.pk, "property_id": property_obj.pk},
        )


_MARK_REPLIES = {
    MarkOutcome.MARKED: "{Label} is now present here for this scene.",
    MarkOutcome.ALREADY: "{Label} is already present here.",
    MarkOutcome.REMOVED: "The mark on {label} is removed.",
    MarkOutcome.NO_PLACE: "This place cannot hold a mark.",
}


def _cannot_now(reason: RefusalReason) -> ActionResult:
    """The shared "That cannot be done now." with the reason the GM's scene lacks."""
    from actions.errors import TARGET_UNAVAILABLE_MESSAGE  # noqa: PLC0415

    return ActionResult(
        success=False, message=InputRefused(TARGET_UNAVAILABLE_MESSAGE, reason).user_message
    )


@dataclass
class MarkSubstancePresentAction(Action):
    """GM improv (#5018, #5125): "is there fire here?" "Yes." Marks it present for the scene.

    The mark is a scene ``PrimumConjuring`` raising the place to the first step (Trace), and it
    clears when the scene ends, however it ends. No room line: the GM's own words are the
    answer. ``present`` (web) False takes the mark away, as ``stage absent`` does.
    """

    key: str = "stage_substance"
    name: str = "Mark Present Here"
    icon: str = "sparkles"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "substance": Record(_SUBSTANCE),
    }

    #: What ``present`` is when the caller sends none; ``stage absent`` is the one other value.
    present_by_default: ClassVar[bool] = True

    def get_prerequisites(self) -> list[Prerequisite]:
        return [RoomGMPrerequisite()]

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from actions.kwarg_parsing import truthy_kwarg  # noqa: PLC0415
        from world.magic.services.substance import mark_substance_present  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        room = actor.location
        scene = get_active_scene(room) if room is not None else None
        if scene is None:
            return _cannot_now(RefusalReason.NO_SCENE)
        substance = kwargs["substance"]
        present = truthy_kwarg(kwargs.get("present", self.present_by_default))
        outcome = mark_substance_present(
            scene=scene, substance=substance, room=room, present=present
        )
        name = substance.name
        message = _MARK_REPLIES[outcome].format(label=name, Label=name[:1].upper() + name[1:])
        return ActionResult(
            success=outcome in {MarkOutcome.MARKED, MarkOutcome.ALREADY, MarkOutcome.REMOVED},
            message=message,
            data={"substance_id": substance.pk, "outcome": outcome},
        )


@dataclass
class MarkSubstanceAbsentAction(MarkSubstancePresentAction):
    """GM improv (#5018): "the fire is gone." Takes the scene's mark on a substance away."""

    key: str = "stage_substance_absent"
    name: str = "Remove Mark"
    present_by_default: ClassVar[bool] = False


@dataclass
class GMListSubstancesAction(Action):
    """The GM Stage tab's list (#5018, #5125): every substance staff authored, and what this
    scene has marked present here."""

    key: str = "gm_list_substances"
    name: str = "List Substances"
    icon: str = "list"
    category: str = "items"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [RoomGMPrerequisite()]

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.models import Substance  # noqa: PLC0415
        from world.magic.services.substance import scene_substance_marks  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        scene = get_active_scene(actor.location) if actor.location is not None else None
        substances = [
            {"substance_id": row.pk, "label": row.name}
            for row in Substance.objects.order_by("name")
        ]
        marked = (
            [{"substance_id": row.pk, "label": row.name} for row in scene_substance_marks(scene)]
            if scene is not None
            else []
        )
        lines = [row["label"] for row in substances] or ["No substance is authored yet."]
        return ActionResult(
            success=True,
            message="Substances: " + ", ".join(lines),
            data={"substances": substances, "marked": marked},
        )


@dataclass(frozen=True)
class KindledStrength(Shape):
    """A strength staff named for a kindling, by its rank or its name (any case)."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.magic.models import KindledStrengthTier  # noqa: PLC0415

        return (
            isinstance(value, KindledStrengthTier)
            and KindledStrengthTier.objects.filter(pk=value.pk).exists()
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.magic.models import KindledStrengthTier  # noqa: PLC0415

        typed = text.strip()
        tiers = list(KindledStrengthTier.objects.order_by("rank"))
        if typed.isascii() and typed.isdigit():
            return [each for each in tiers if each.rank == int(typed)]
        return best_named(typed, tiers, lambda each: [each.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        from world.magic.models import KindledStrengthTier  # noqa: PLC0415

        return list(KindledStrengthTier.objects.order_by("rank"))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.magic.models import KindledStrengthTier  # noqa: PLC0415

        rank = id_kwarg(raw_id)
        return None if rank is None else KindledStrengthTier.objects.filter(rank=rank).first()


def _everyone_here(actor: ObjectDB) -> list[int]:  # noqa: OBJECTDB_PARAM - the acting GM
    """The sheet pks "everyone here" means: every played character in the GM's room, hidden or
    not, except the acting GM's own."""
    from world.roster.services.npc_lending import played_sheets_in_room  # noqa: PLC0415

    return [sheet.pk for sheet in played_sheets_in_room(actor.location) if sheet.pk != actor.pk]


def _sheet_ids(actor: ObjectDB, target: object) -> list[int]:  # noqa: OBJECTDB_PARAM - the GM
    """Whose resonances the acting GM may be shown: the one character ``target`` stands for, or
    everyone here when it is the room or left out, less anyone the GM does not perceive.

    The list is what the GM reads and what a refusal names, so a hidden character adds nothing
    to it. The kindling for everyone here reads ``_everyone_here``, hidden ones included.
    """
    found = None if target is None else _object_of(target)
    if found is None or (actor.location is not None and found.pk == actor.location.pk):
        sheet_ids = _everyone_here(actor)
    else:
        sheet_ids = [found.pk]
    if actor.location is None:
        return []
    seen = {
        each.pk for each in actor.location.contents if each.pk == actor.pk or perceives(actor, each)
    }
    return [pk for pk in sheet_ids if pk in seen]


def _held_by(sheet_ids: list[int]) -> QuerySet[Resonance]:
    """The resonances any of these characters holds, each once, in the resonance model's order."""
    return (
        Resonance.objects.filter(character_resonances__character_sheet_id__in=sheet_ids)
        .order_by("affinity__pk", "name")
        .distinct()
    )


@dataclass(frozen=True)
class ResonanceHeldByTarget(Shape):
    """A resonance held by whom the line aims at, by name or number: the character named
    before it, or anyone here the GM perceives for the room or no target.

    Inputs are bound before the GM gate runs, so for anyone who may not kindle here every
    resonance passes. The gate then refuses them with one line, whoever holds what.
    """

    def _rows(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Resonance]:
        if not _account_can_gm_room(actor, resolve_account_or_none(actor)):
            return list(Resonance.objects.all())
        return list(_held_by(_sheet_ids(actor, bound.get("target"))))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, Resonance) and any(
            row.pk == value.pk for row in self._rows(actor, bound)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        rows = self._rows(actor, bound)
        if typed.isascii() and typed.isdigit():
            by_number = [row for row in rows if row.pk == int(typed)]
            if by_number:
                return by_number
        return best_named(text, rows, lambda each: [each.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor, bound)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        pk = id_kwarg(raw_id)
        return None if pk is None else Resonance.objects.filter(pk=pk).first()


@dataclass
class KindleResonanceAction(Action):
    """GM improv (#5124): "is her Fury kindled?" "Yes." Kindles it for the rest of the scene.

    With no target, or the room (#5618), it kindles for everyone here: every played character
    in the room who holds the resonance, except the acting GM's own. That only raises, so a
    stronger GM kindling stays, and the reply names nobody and gives no count.

    Writes a GM ``Kindling`` for the character, resonance and the room's active scene at a
    strength the GM picks (a strength's name or its rank; the weakest when none is named).
    Kindling it again sets the new strength. It ends with the scene. The web sends
    ``resonance`` and ``strength`` (a rank) beside ``target_id``, or ``kindle={"resonance_id": 4,
    "strength_id": 2}``.
    """

    key: str = "stage_kindle"
    name: str = "Kindle Resonance"
    icon: str = "flame"
    category: str = "items"
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(Present(room=True), optional=True),
        # The Stage tab sends the two as ``resonance`` and ``strength`` beside ``target_id``.
        "kindle": Pair(
            Record(ResonanceHeldByTarget(), kwarg_for_web="resonance_id", text_keys=("resonance",)),
            Record(KindledStrength(), kwarg_for_web="strength_id", text_keys=("strength",)),
            optional_second=True,
        ),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [RoomGMPrerequisite()]

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.magic.models import KindledStrengthTier  # noqa: PLC0415
        from world.magic.services.kindling import kindle_by_gm, shown_names  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        scene = get_active_scene(actor.location) if actor.location is not None else None
        if scene is None:
            return _cannot_now(RefusalReason.NO_SCENE)
        named = kwargs.get("target")
        target = actor.location if named is None else _object_of(named)
        for_everyone = target.pk == actor.location.pk
        sheet = None if for_everyone else CharacterSheet.objects.filter(pk=target.pk).first()
        if sheet is None and not for_everyone:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        picked: PairValue = kwargs["kindle"]
        resonance = picked.first
        tier = picked.second or KindledStrengthTier.objects.order_by("rank").first()
        if tier is None:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        gm_sheet = CharacterSheet.objects.filter(pk=actor.pk).first()
        data = {"resonance_id": resonance.pk, "strength": tier.rank}
        if sheet is None:
            holders = CharacterSheet.objects.filter(
                pk__in=_everyone_here(actor), resonances__resonance=resonance
            )
            for holder in holders:
                kindle_by_gm(
                    sheet=holder,
                    resonance=resonance,
                    tier=tier,
                    scene=scene,
                    gm=gm_sheet,
                    raise_only=True,
                )
            return ActionResult(
                success=True,
                message=(
                    f"{resonance.name} is kindled, {tier.name.lower()}, for everyone here "
                    "who has it in their aura."
                ),
                data=data,
            )
        kindle_by_gm(sheet=sheet, resonance=resonance, tier=tier, scene=scene, gm=gm_sheet)
        shown = (
            shown_names(gm_sheet, [sheet.pk]).get(sheet.pk) if gm_sheet is not None else None
        ) or target.db_key
        return ActionResult(
            success=True,
            message=f"{shown}'s {resonance.name} is kindled, {tier.name.lower()}, for this scene.",
            data=data,
        )


@dataclass
class GMListKindlingAction(Action):
    """The GM Stage tab's Kindle list (#5124): the strengths staff named, the resonances the
    chosen character holds, and what the GM has kindled for this scene.

    With no target, or the room (#5618), the resonances are those anyone here the GM perceives
    holds, names only, and ``kindled`` is empty: it describes one character.
    """

    key: str = "gm_list_kindling"
    name: str = "List Kindling"
    icon: str = "list"
    category: str = "items"
    target_type: TargetType = TargetType.SINGLE

    def get_prerequisites(self) -> list[Prerequisite]:
        return [RoomGMPrerequisite()]

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.constants import KindlingSource  # noqa: PLC0415
        from world.magic.models import KindledStrengthTier, Kindling  # noqa: PLC0415
        from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

        scene = get_active_scene(actor.location) if actor.location is not None else None
        target = _resolve_target_obj(actor, kwargs)
        if target is None:
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        one_id = None if target is actor.location else target.pk
        # A web id can name someone hidden; it reads like an id nobody has.
        if one_id is not None and one_id != actor.pk and not perceives(actor, target):
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        strengths = [
            {"rank": tier.rank, "name": tier.name}
            for tier in KindledStrengthTier.objects.order_by("rank")
        ]
        held = _held_by(_sheet_ids(actor, target))
        kindled = (
            [
                {
                    "resonance_id": row.resonance_id,
                    "strength": row.strength,
                    "by_viewer": row.kindled_by_id == actor.pk,
                }
                for row in Kindling.objects.filter(
                    scene=scene, source=KindlingSource.GM, character_sheet_id=one_id
                )
            ]
            if scene is not None and one_id is not None
            else []
        )
        return ActionResult(
            success=True,
            message="Strengths: " + ", ".join(row["name"] for row in strengths),
            data={
                "strengths": strengths,
                "resonances": [{"id": row.pk, "name": row.name} for row in held],
                "kindled": kindled,
            },
        )

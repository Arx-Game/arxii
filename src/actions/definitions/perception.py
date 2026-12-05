"""Perception-related actions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, ClassVar, cast

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.definitions.item_helpers import emit_typed_item_intent, resolve_typed_item
from actions.definitions.room_target_helpers import (
    MENU_TARGET_KEY,
    UNAVAILABLE,
    RoomTargetPrerequisite,
    apply_room_enhancements,
    emit_room_intent,
    room_target,
)
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import Prerequisite
from actions.target_menu_types import MenuTargetKind, MenuTargetRequest
from actions.target_resolution import resolve_menu_target, resolve_persona_pk_to_character
from actions.types import ActionContext, ActionResult, TargetType
from core_management.permissions import is_staff_observer
from flows.consts import GLANCE_MODE
from flows.object_states.character_look import CharacterLookParts, format_character_look
from flows.object_states.character_state import CharacterState
from flows.scene_data_manager import SceneDataManager
from world.forms.types import NOTHING_REVEALED, AppearanceReveal

if TYPE_CHECKING:
    from actions.models import ActionEnhancement
    from flows.object_states.base_state import BaseState
    from typeclasses.types import ArxTypeclass
    from world.character_sheets.models import CharacterSheet
    from world.forms.services.appearance import FaceRead
    from world.items.models import ItemInstance
    from world.magic.types.sight import SightRead

_LOOK_AT_WHAT_MESSAGE = "Look at what?"
_GLANCE_AT_WHAT_MESSAGE = "Glance at what?"
LOOK_NOT_VISIBLE_MESSAGE = "You can't see them from here."
#: The chip beside a sight's name when the sight raises Perception while it lasts.
PERCEPTION_RAISED_CHIP = "Perception raised"


def look_target_visible(actor: ObjectDB, target: ObjectDB) -> bool:
    """Whether *actor* may look at *target* right now (#4030).

    True for the actor's own location (the bare-``look`` case) and for looking at
    themself — ``can_perceive``'s co-location check assumes an occupant/held item,
    not the room container, and a looker always perceives themselves regardless of
    their own concealment (mirrors ``get_display_characters``). Otherwise delegates
    to the real perception/concealment seam, ``can_perceive`` (#1225).

    The single source of the Look visibility rule — ``LookAction.execute()`` and
    the persona menu (``actions.persona_menu``) both call this so the two never
    drift (#4030 review: the persona menu had hand-copied a near-identical but
    not-quite-identical condition).
    """
    if target in (actor.location, actor):
        return True
    from world.conditions.services import can_perceive  # noqa: PLC0415

    return can_perceive(actor, target)


def persona_answers_for(actor: ObjectDB, persona_id: object) -> bool:
    """Whether a look or glance at this persona may show ``actor`` the character (#5403).

    Only the face being worn is answered, so a click on an old pose never connects one face
    to another. The character, staff, and a viewer whose ``PersonaDiscovery`` already links
    the two faces are answered for any of them. An id that names no persona answers True:
    there is no one behind it to give away.
    """
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import (  # noqa: PLC0415
        active_persona_for_sheet,
        persona_discovery_between,
    )

    pk = id_kwarg(persona_id)
    persona = None if pk is None else Persona.objects.filter(pk=pk).first()
    if persona is None:
        return True
    sheet = persona.character_sheet
    if sheet.pk == actor.pk or is_staff_observer(actor):
        return True
    try:
        worn = active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return False
    if worn.pk == persona.pk:
        return True
    viewer_sheet = actor.character_sheet
    return viewer_sheet is not None and (
        persona_discovery_between(persona, worn, viewer_sheet) is not None
    )


def _resolve_look_target(kwargs: dict[str, Any]) -> ObjectDB | None:
    """Resolve the look target from any dispatch shape (#3044, #4030).

    - Telnet passes an already-resolved ``target`` ``ObjectDB``.
    - The web room-objects panel sends ``target`` as an object pk (an ``int``).
    - The web persona menu sends ``target_persona_id`` (a ``Persona`` pk); it resolves
      to the character underneath through ``actions.target_resolution``. The perception
      gate and masked-name rendering in ``execute()`` still apply unchanged.
    REST dispatch does no ``ObjectDB`` resolution of its own, so resolve here.
    """
    target = kwargs.get("target")
    if isinstance(target, ObjectDB):
        return target
    if target is not None:
        return ObjectDB.objects.filter(pk=target).first()
    return resolve_persona_pk_to_character(kwargs.get("target_persona_id"))


def _character_look_worn_data(actor: ObjectDB, target: ObjectDB) -> dict[str, Any]:
    """Build current public equipment rows for an authorized character Look."""
    from world.items.serializers import VisibleWornItemSerializer  # noqa: PLC0415
    from world.items.services.appearance import visible_worn_items_for  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = target.character_sheet
    if sheet is None:
        return {}
    if not look_target_visible(actor, target):
        return {}
    try:
        persona = active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return {}
    rows = []
    for row in visible_worn_items_for(target, observer=actor):
        request = MenuTargetRequest(
            kind=MenuTargetKind.ITEMS,
            target_id=row.item_instance.pk,
            owner_persona_id=persona.pk,
        )
        if resolve_menu_target(actor, request) is not None:
            data = dict(VisibleWornItemSerializer(row).data)
            data["owner_persona_id"] = persona.pk
            rows.append(data)
    return {"visible_worn_items": rows}


def _with_primum_line(actor: ObjectDB, target: ObjectDB, description: str) -> str:
    """End a look at the actor's own room with what she senses there (#5125, #3771).

    The Primum sentence, then the charge sentence. Each names only what she has perceived; a
    room that holds nothing she senses adds nothing.
    """
    if target != actor.location:
        return description
    from world.magic.services.primum_perception import (  # noqa: PLC0415
        sense_line,
        sensed_primum,
    )
    from world.magic.services.resonance_charge import (  # noqa: PLC0415
        charge_line,
        charge_rows_for,
    )

    lines = [
        line
        for line in (
            sense_line(sensed_primum(actor, target)),
            charge_line(charge_rows_for(actor, target)),
        )
        if line
    ]
    return "\n".join([description, *lines]) if lines else description


def _unseen_refusal(
    actor: ObjectDB, target: ObjectDB, kwargs: dict[str, Any]
) -> ActionResult | None:
    """The refusal for a look or glance the actor is not answered, or None (#1225, #5403).

    One message for every reason, and it never names the target: the caller may hold only
    a mask, or a number. Telnet rewrites it to the not-found line with what was typed
    (``commands.evennia_overrides.perception``).
    """
    by_persona = kwargs.get("target") is None
    if look_target_visible(actor, target) and not (
        by_persona and not persona_answers_for(actor, kwargs.get("target_persona_id"))
    ):
        return None
    return ActionResult(success=False, message=LOOK_NOT_VISIBLE_MESSAGE)


def _dreamside_target(actor: ObjectDB, target: ObjectDB) -> ObjectDB:
    """The dream space in place of the actor's room when they perceive dreamside (#2287)."""
    if target != actor.location:
        return target
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.dreams.services import dreamspace_for  # noqa: PLC0415
    from world.vitals.services import perceives_dreamside  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        sheet = None
    if not perceives_dreamside(sheet):
        return target
    return dreamspace_for(sheet) or target


def _character_look_data(parts: CharacterLookParts) -> dict[str, Any]:
    """The parts of a look or glance as the web reads them. No detail keys are sent."""
    return {
        "box": [
            {"label": line.label, "value": line.value, "real": line.real} for line in parts.box
        ],
        "oddities": [{"text": odd.text, "revealed": odd.revealed} for odd in parts.oddities],
        "description": parts.description,
        "description_written": parts.description_written,
        "health": parts.health,
        "status": parts.status,
        "allegiance": parts.allegiance,
        "wearing": parts.wearing,
        "markings": [
            {"text": marking.text, "revealed": marking.revealed} for marking in parts.markings
        ],
        "extras": list(parts.extras),
        "aura": parts.aura,
        "scars": [
            {"eye_line": scar.eye_line, "sight_line": scar.sight_line} for scar in parts.scars
        ],
        "perks": [{"name": perk.staff_name, "line": perk.line} for perk in parts.perks],
    }


def _chosen_look_reveal(
    viewer_sheet: CharacterSheet, face: FaceRead
) -> tuple[AppearanceReveal, SightRead | None]:
    """What a look the player chose shows, and what a sight up adds to it.

    With a cast sight up the cast already made the check, so nothing is rolled (call 90).
    Otherwise this is the one place a look rolls. A sight no cast applied adds to what the
    roll found.
    """
    from world.conditions.sight import active_sight, cast_sights  # noqa: PLC0415
    from world.forms.services.looks import look_reveal  # noqa: PLC0415
    from world.magic.services.sight_reading import read_with_sight  # noqa: PLC0415

    target_sheet = face.sheet
    sight = active_sight(viewer_sheet)
    rolled = NOTHING_REVEALED
    if not cast_sights(sight):
        rolled = look_reveal(viewer_sheet, target_sheet, face=face)
    read = read_with_sight(viewer_sheet, target_sheet, sight=sight, face=face)
    if read is None:
        return rolled, None
    if read.replaces_roll:
        return read.reveal, read
    reveal = AppearanceReveal(
        keys=rolled.keys | read.reveal.keys,
        everything=rolled.everything or read.reveal.everything,
    )
    return reveal, read


def _sight_choices(viewer_sheet: CharacterSheet) -> list[dict[str, Any]]:
    """The sights the viewer can cast before looking again, each with its status chips."""
    from world.checks.perception_services import perception_check_type  # noqa: PLC0415
    from world.conditions.sight import sight_grants  # noqa: PLC0415
    from world.magic.models.techniques import (  # noqa: PLC0415
        ConditionTargetKind,
        TechniqueAppliedCondition,
    )
    from world.magic.services.sight_reading import known_sight_techniques  # noqa: PLC0415

    sights = known_sight_techniques(viewer_sheet)
    if not sights:
        return []
    check = perception_check_type()
    raising: set[int] = set()
    if check is not None:
        rows = TechniqueAppliedCondition.objects.filter(
            technique_id__in=[sight.technique_id for sight in sights],
            target_kind=ConditionTargetKind.SELF,
        ).select_related("condition")
        raising = {
            row.technique_id
            for row in rows
            if sight_grants(row.condition)
            and any(
                modifier.modifier_value > 0
                and (
                    modifier.check_type_id == check.pk
                    or modifier.check_category_id == check.category_id
                )
                for modifier in row.condition.cached_check_modifiers
            )
        }
    return [
        {
            "technique_id": sight.technique_id,
            "name": sight.name,
            "chips": [sight.name, PERCEPTION_RAISED_CHIP]
            if sight.technique_id in raising
            else [sight.name],
        }
        for sight in sights
    ]


def _render_character_look(
    actor: ObjectDB,
    target: ObjectDB,
    target_state: CharacterState,
    looker_state: BaseState,
    *,
    validate_target: Callable[[], bool] | None,
) -> ActionResult:
    """A look the player chose at a character with a sheet (#5403).

    Reactions get to cancel the examine first, so a cancelled look rolls nothing. Then it
    rolls once where there is something to reveal, adds what a sight up reads, and uses up
    the cast sights once the look has been shown. A look at herself, or by staff, reads
    everything without a sight, so it shows what the sight reads and leaves it up.
    """
    from actions.definitions.examine_extras import gather_examine_extras  # noqa: PLC0415
    from world.conditions.sight import consume_sight  # noqa: PLC0415
    from world.forms.services.appearance import FaceRead  # noqa: PLC0415
    from world.forms.services.looks import sees_everything  # noqa: PLC0415

    if validate_target is not None and not validate_target():
        return ActionResult(success=False, message=UNAVAILABLE)
    extras = gather_examine_extras(actor, target)
    if extras.cancelled:
        return ActionResult(success=True, message="")
    viewer_sheet = actor.character_sheet
    # One reading of the face for this look: the roll, the sight and the render share it.
    face = FaceRead(target.character_sheet)
    reveal, read = NOTHING_REVEALED, None
    if viewer_sheet is not None:
        reveal, read = _chosen_look_reveal(viewer_sheet, face)
    parts = target_state.appearance_parts(looker_state, reveal=reveal, face=face)
    assert parts is not None  # noqa: S101 - the caller sends only a character with a sheet
    parts = replace(parts, extras=list(extras.sections))
    if read is not None:
        parts = replace(parts, aura=read.aura, scars=read.scars, perks=read.perks)
    message = target_state.format_appearance(format_character_look(parts))
    data = _character_look_worn_data(actor, target)
    data["character_look"] = _character_look_data(parts)
    if viewer_sheet is not None:
        data["sights"] = _sight_choices(viewer_sheet)
        used = read is not None and read.replaces_roll
        if used and not sees_everything(viewer_sheet, target.character_sheet):
            consume_sight(viewer_sheet)
    return ActionResult(success=True, message=message, data=data)


def _render_physical_look(
    actor: ObjectDB,
    target: ObjectDB,
    context: ActionContext | None,
    *,
    validate_target: Callable[[], bool] | None = None,
) -> ActionResult:
    """Render physical Look, rechecking typed scope after initialization."""
    sdm = context.scene_data if context else SceneDataManager()
    target_state = sdm.initialize_state_for_object(cast("ArxTypeclass", target))
    looker_state = sdm.initialize_state_for_object(cast("ArxTypeclass", actor))
    if validate_target is not None and not validate_target():
        return ActionResult(success=False, message=UNAVAILABLE)
    if isinstance(target_state, CharacterState) and target.character_sheet is not None:
        return _render_character_look(
            actor, target, target_state, looker_state, validate_target=validate_target
        )
    description = target_state.return_appearance(mode="look", looker=cast(Any, looker_state))
    from actions.definitions.examine_extras import gather_examine_extras  # noqa: PLC0415

    if validate_target is not None and not validate_target():
        return ActionResult(success=False, message=UNAVAILABLE)
    extras = gather_examine_extras(actor, target)
    if extras.cancelled:
        return ActionResult(success=True, message="")
    if extras.sections:
        description = f"{description}\n" + "\n".join(extras.sections)
    description = _with_primum_line(actor, target, description)
    return ActionResult(
        success=True,
        message=description,
        data=_character_look_worn_data(actor, target),
    )


@dataclass
class LookAction(Action):
    """Look at a target entity to get its description."""

    key: str = "look"
    name: str = "Look"
    icon: str = "eye"
    category: str = "perception"
    target_type: TargetType = TargetType.SINGLE

    objectdb_target_kwargs: ClassVar[frozenset[str]] = frozenset({"target"})
    menu_kinds: ClassVar[frozenset[MenuTargetKind]] = frozenset(
        {MenuTargetKind.OBJECTS, MenuTargetKind.EXITS}
    )

    def is_applicable(self, actor: ObjectDB | None, *, kwargs: dict[str, Any]) -> bool:
        return room_target(actor, kwargs, self.menu_kinds) is not None

    def get_prerequisites(self) -> list[Prerequisite]:
        return [*super().get_prerequisites(), RoomTargetPrerequisite(self)]

    def _apply_enhancements(
        self,
        context: ActionContext,
        actor: ObjectDB | None,
        enhancements: list[ActionEnhancement] | None,
    ) -> None:
        apply_room_enhancements(
            context, actor, enhancements, super()._apply_enhancements, self.menu_kinds
        )

    def _emit_intent(self, context: ActionContext, actor: ObjectDB | None) -> ActionResult | None:
        return emit_room_intent(context, actor, super()._emit_intent, self.menu_kinds)

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        if MENU_TARGET_KEY in kwargs:
            resolved = room_target(actor, kwargs, self.menu_kinds)
            if resolved is None or resolved.game_object is None:
                return ActionResult(success=False, message=UNAVAILABLE)
            target = resolved.game_object

            def still_current() -> bool:
                fresh = room_target(actor, kwargs, self.menu_kinds)
                return fresh is not None and fresh.game_object == target

            return _render_physical_look(actor, target, context, validate_target=still_current)
        target = _resolve_look_target(kwargs)
        if target is None:
            return ActionResult(success=False, message=_LOOK_AT_WHAT_MESSAGE)

        # #1225: gate direct look-at-target on the real perception/concealment seam.
        # The bare-``look`` case (target is the room itself) and looking at oneself
        # are exempt (``look_target_visible``).
        refusal = _unseen_refusal(actor, target, kwargs)
        if refusal is not None:
            return refusal

        # #2287: an unconscious looker's perception is dreamside: looking at
        # "the room" shows the dream space, not the waking one.
        return _render_physical_look(actor, _dreamside_target(actor, target), context)


@dataclass
class GlanceAction(Action):
    """A short look: the details box and health (#5403).

    A glance never rolls and never uses a sight up. It shows what an earlier look found.
    A reaction that cancels an examine cancels it too.
    """

    key: str = "glance"
    name: str = "Glance"
    icon: str = "eye"
    category: str = "perception"
    target_type: TargetType = TargetType.SINGLE

    objectdb_target_kwargs: ClassVar[frozenset[str]] = frozenset({"target"})

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        target = _resolve_look_target(kwargs)
        if target is None:
            return ActionResult(success=False, message=_GLANCE_AT_WHAT_MESSAGE)
        refusal = _unseen_refusal(actor, target, kwargs)
        if refusal is not None:
            return refusal
        target = _dreamside_target(actor, target)
        from actions.definitions.examine_extras import emit_examine_pre  # noqa: PLC0415

        if emit_examine_pre(actor, target).cancelled:
            return ActionResult(success=True, message="")
        sdm = context.scene_data if context else SceneDataManager()
        target_state = sdm.initialize_state_for_object(cast("ArxTypeclass", target))
        looker_state = sdm.initialize_state_for_object(cast("ArxTypeclass", actor))
        if isinstance(target_state, CharacterState):
            parts = target_state.appearance_parts(looker_state, mode=GLANCE_MODE)
            if parts is not None:
                return ActionResult(
                    success=True,
                    message=target_state.format_appearance(format_character_look(parts)),
                    data={"character_look": _character_look_data(parts)},
                )
        message = target_state.return_appearance(mode=GLANCE_MODE, looker=cast(Any, looker_state))
        return ActionResult(success=True, message=message)


ITEM_LOOK_UNAVAILABLE_MESSAGE = "That isn't available to look at."
_ITEM_LOOK_MENU_TARGET_KEY = "menu_target"


@dataclass
class _TypedItemLookPrerequisite(Prerequisite):
    """Share typed item visibility between read checks and execution."""

    def is_met(self, actor, target=None, context=None):
        kwargs = (context or {}).get("kwargs", {})
        if _ITEM_LOOK_MENU_TARGET_KEY not in kwargs:
            return True, ""
        if resolve_typed_item(actor, kwargs) is None:
            return False, ITEM_LOOK_UNAVAILABLE_MESSAGE
        return True, ""


@dataclass
class LookAtItemAction(Action):
    """Examine a specific item — either worn on a character or in a container.

    Dispatched by ``CmdLook`` when the player uses one of the drilled forms:
    ``look bob's hat``, ``look hat on bob``, or ``look coin in pouch``.

    Visibility for worn items is enforced via
    :func:`world.items.services.appearance.visible_worn_items_for` — concealed
    items are hidden from non-self / non-staff observers. Closed containers
    refuse to reveal their contents.
    """

    key: str = "look_at_item"
    name: str = "Examine Item"
    icon: str = "eye"
    category: str = "perception"
    target_type: TargetType = TargetType.SINGLE

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        if _ITEM_LOOK_MENU_TARGET_KEY in kwargs:
            resolved = resolve_typed_item(actor, kwargs)
            if resolved is None:
                return ActionResult(success=False, message=ITEM_LOOK_UNAVAILABLE_MESSAGE)
            if resolved.game_object is not None:
                return _render_physical_look(actor, resolved.game_object, context)
            assert resolved.item is not None  # noqa: S101
            return ActionResult(success=True, message=self._render_item(resolved.item))

        item_name = kwargs.get("item_name")
        owner_id = kwargs.get("owner_id")
        container_id = kwargs.get("container_id")

        if not item_name:
            return ActionResult(success=False, message=_LOOK_AT_WHAT_MESSAGE)

        if owner_id is None and container_id is None:
            return ActionResult(success=False, message=_LOOK_AT_WHAT_MESSAGE)

        if owner_id is not None:
            return self._look_at_worn(actor, owner_id, item_name)

        assert container_id is not None  # noqa: S101
        return self._look_at_contained(actor, container_id, item_name)

    def get_prerequisites(self) -> list[Prerequisite]:
        return [*super().get_prerequisites(), _TypedItemLookPrerequisite()]

    def _emit_intent(self, context: ActionContext, actor: ObjectDB | None) -> ActionResult | None:
        """Adapt typed item intent while retaining the standard lifecycle."""
        return emit_typed_item_intent(context, actor, super()._emit_intent)

    def _look_at_worn(
        self,
        actor: ObjectDB,
        owner_id: int,
        item_name: str,
    ) -> ActionResult:
        from world.items.services.appearance import (  # noqa: PLC0415
            visible_worn_items_for,
        )

        try:
            owner = ObjectDB.objects.get(pk=owner_id)
        except ObjectDB.DoesNotExist:
            return ActionResult(success=False, message="They aren't here.")

        visible = visible_worn_items_for(owner, observer=actor)
        item = self._find_by_name(
            visible,
            item_name,
            key=lambda v: v.item_instance,
        )
        if item is None:
            return ActionResult(
                success=False,
                message=f"You don't see anything by that name on {owner.key}.",
            )

        return ActionResult(success=True, message=self._render_item(item))

    def _look_at_contained(
        self,
        actor: ObjectDB,
        container_id: int,
        item_name: str,
    ) -> ActionResult:
        from core_management.permissions import is_staff_observer  # noqa: PLC0415
        from flows.object_states.item_state import ItemState  # noqa: PLC0415

        try:
            container_obj = ObjectDB.objects.get(pk=container_id)
        except ObjectDB.DoesNotExist:
            return ActionResult(success=False, message="That isn't here.")

        try:
            container_instance = container_obj.item_instance
        except ObjectDB.item_instance.RelatedObjectDoesNotExist:
            return ActionResult(success=False, message="That isn't a container.")

        # Reach gate: clients can POST any container pk via the action
        # dispatcher. Without this check, an actor could read the contents
        # of any open container in the database. Staff bypass mirrors the
        # rest of the look pipeline (concealed worn items, etc.).
        if not is_staff_observer(actor):
            sdm = SceneDataManager()
            container_state = ItemState(container_instance, context=sdm)
            if not container_state.is_reachable_by(actor):
                return ActionResult(success=False, message="That isn't here.")

        if container_instance.template.supports_open_close and not container_instance.is_open:
            return ActionResult(success=False, message="That container is closed.")

        contents = list(container_instance.contents.all())
        item = self._find_by_name(contents, item_name)
        if item is None:
            container_label = container_instance.display_name
            return ActionResult(
                success=False,
                message=(f"You don't see anything by that name in the {container_label}."),
            )

        return ActionResult(success=True, message=self._render_item(item))

    @staticmethod
    def _find_by_name(
        items: list[Any],
        name: str,
        key: Callable[[Any], ItemInstance] = lambda x: x,
    ) -> ItemInstance | None:
        """Case-insensitive search by display_name. Returns None on miss."""
        target = name.lower().strip()
        for entry in items:
            instance = key(entry)
            if instance.display_name.lower() == target:
                return instance
        # Substring fallback
        for entry in items:
            instance = key(entry)
            if target in instance.display_name.lower():
                return instance
        return None

    @staticmethod
    def _render_item(item: ItemInstance) -> str:
        """Format the item appearance for the look output.

        Appends the item-scoped provenance/catering subset (#3084) so a drilled
        worn/container look (``look hat on bob``, ``look coin in pouch``) shows the
        same sections a direct ``look`` at the item would include.
        """
        text = f"{item.display_name}\n{item.display_description}"

        from actions.definitions.examine_extras import (  # noqa: PLC0415
            _maybe_render_catering_history,
            _maybe_render_crafted_provenance,
        )

        game_object = item.game_object
        if game_object is not None:
            provenance = _maybe_render_crafted_provenance(game_object)
            if provenance is not None:
                text = f"{text}\n{provenance}"
            catering = _maybe_render_catering_history(game_object)
            if catering is not None:
                text = f"{text}\n{catering}"
        return text


@dataclass
class InventoryAction(Action):
    """View the character's inventory."""

    key: str = "inventory"
    name: str = "Inventory"
    icon: str = "backpack"
    category: str = "perception"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sdm = context.scene_data if context else SceneDataManager()
        caller_state = sdm.initialize_state_for_object(cast("ArxTypeclass", actor))
        items = caller_state.contents
        burden = _burden_line(actor)
        if not items:
            text = "You are not carrying anything."
            return ActionResult(success=True, message=f"{text}\n{burden}" if burden else text)

        names = [it.get_display_name(looker=caller_state) for it in items]
        text = "You are carrying: " + ", ".join(names)
        if burden:
            text = f"{text}\n{burden}"
        return ActionResult(success=True, message=text)


def _burden_line(actor: ObjectDB) -> str:
    """How heavily laden the character is (#2862 gap close).

    Encumbrance was previously invisible — a player only learned of it by
    being told the load dragged at them, with no way to see how close the
    wall was. Silent when unladen, since being under capacity costs nothing
    and needs no commentary.
    """
    from world.items.services.encumbrance import (  # noqa: PLC0415
        EncumbranceBand,
        carried_load,
        carry_capacity,
        encumbrance_band,
    )

    band = encumbrance_band(actor)
    if band is EncumbranceBand.FREE:
        return ""
    load = carried_load(actor)
    capacity = carry_capacity(actor)
    if band is EncumbranceBand.ENCUMBERED:
        return f"|yYou are laden ({load}/{capacity}) — moving will tire you.|n"
    return (
        f"|rYou are massively overloaded ({load}/{capacity}) — every step costs "
        "dearly, and if you tire out you will not be able to move at all.|n"
    )

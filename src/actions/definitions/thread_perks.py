"""Thread perk actions: buy, refund and rename a perk on one of the actor's own threads (#4458),
and switch a held perk on or off for one of the actor's personas (#5403).

Telnet (``threads perk ...``), the web dispatcher and the REST ``ThreadPerkViewSet`` all converge
on ``action.run()``. Each action names its thread or held perk by number (``thread_id``,
``perk_id``, ``holding_id``), checks in its prerequisites that the thread or holding is the
actor's own, and calls the matching function in ``world.magic.services.perks``. A
``ThreadPerkError`` becomes the action's refusal, carrying the error's own ``user_message``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.magic_shapes import OwnThread
from actions.inputs.kinds import InputKind, Record, Text
from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import id_kwarg, truthy_kwarg
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite, resolve_actor_sheet
from actions.types import ActionResult, TargetType
from world.magic.exceptions import PerkNotHeld, ThreadPerkError
from world.magic.perk_text import counted

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Thread, ThreadPerk, ThreadResonance
    from world.magic.models.perks import ThreadPerkHolding
    from world.magic.types.perks import HeldPerkState, OpenPerk, ThreadPerkListing

#: The kwargs that carry the player's own text. A rename keeps the text of one left out.
CUSTOM_NAME_KWARG = "custom_name"
CUSTOM_DESCRIPTION_KWARG = "custom_description"
CUSTOM_LOOK_TEXT_KWARG = "custom_look_text"
CUSTOM_SIGHT_TEXT_KWARG = "custom_sight_text"


def own_holding(sheet: CharacterSheet, holding_id: Any) -> ThreadPerkHolding | None:
    """The perk holding ``holding_id`` when one of the sheet's threads holds it, else None."""
    from world.magic.models.perks import ThreadPerkHolding  # noqa: PLC0415

    number = id_kwarg(holding_id)
    if number is None:
        return None
    return (
        ThreadPerkHolding.objects.filter(pk=number, thread__owner=sheet)
        .select_related("thread", "thread__owner", "thread__resonance", "perk")
        .first()
    )


@dataclass(frozen=True)
class PerkOfferedToThread(Shape):
    """A perk a thread may buy, by its name or its number, as ``threads perks`` lists them.

    Reads the ``thread`` input. A perk the thread is not offered (above its level, for a
    resonance it lacks, behind an unmet requirement, or no perk at all) is not found, so the
    refusal never says that a hidden perk exists. The value is the ``ThreadPerk``; the web
    sends its number as ``perk_id``.
    """

    @property
    def reads(self) -> tuple[str, ...]:
        return ("thread",)

    def _open(self, bound: dict[str, Any]) -> list[ThreadPerk]:
        from world.magic.services.perks import perks_open_to  # noqa: PLC0415

        thread = bound.get("thread")
        return [] if thread is None else [row.perk for row in perks_open_to(thread)]

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        from world.magic.models import ThreadPerk  # noqa: PLC0415
        from world.magic.services.perks import perk_is_offered  # noqa: PLC0415

        thread = bound.get("thread")
        if not isinstance(value, ThreadPerk) or thread is None:
            return False
        return perk_is_offered(thread, value)

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        typed = text.strip().lstrip("#")
        rows = self._open(bound)
        if typed.isascii() and typed.isdigit():
            return [perk for perk in rows if perk.pk == int(typed)]
        return best_named(text, rows, lambda perk: [perk.name])

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return self._open(bound)

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        from world.magic.models import ThreadPerk  # noqa: PLC0415

        number = id_kwarg(raw_id)
        return None if number is None else ThreadPerk.objects.filter(pk=number).first()


@dataclass(frozen=True)
class HeldThreadPerk(Shape):
    """A perk held on one of the actor's threads, by the name she gave it, staff's name or its
    number, as ``threads perks`` lists them.

    With a ``thread`` input bound it reads that thread's held perks, and a typed number is the
    perk's. The web sends the holding's own number as ``holding_id`` with no thread. The value is
    the ``ThreadPerkHolding``.
    """

    @property
    def reads(self) -> tuple[str, ...]:
        return ("thread",)

    def _held(self, bound: dict[str, Any]) -> list[HeldPerkState]:
        from world.magic.services.perks import thread_perk_listing  # noqa: PLC0415

        thread = bound.get("thread")
        return [] if thread is None else thread_perk_listing(thread).owned

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        from world.magic.models.perks import ThreadPerkHolding  # noqa: PLC0415

        sheet = resolve_actor_sheet(actor)
        if sheet is None or not isinstance(value, ThreadPerkHolding):
            return False
        thread = bound.get("thread")
        if thread is not None and value.thread_id != thread.pk:
            return False
        return own_holding(sheet, value.pk) is not None

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        typed = text.strip().lstrip("#")
        states = self._held(bound)
        if typed.isascii() and typed.isdigit():
            found = [state for state in states if state.holding.perk_id == int(typed)]
        else:
            found = best_named(
                text, states, lambda state: [state.display_name, state.holding.perk.name]
            )
        return [state.holding for state in found]

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return [state.holding for state in self._held(bound)]

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        sheet = resolve_actor_sheet(actor)
        return None if sheet is None else own_holding(sheet, raw_id)


#: A perk to buy, among those the thread is offered.
OFFERED_PERK = PerkOfferedToThread()
#: A held perk, among those the thread holds.
HELD_PERK = HeldThreadPerk()


@dataclass
class OwnsHoldingPrerequisite(Prerequisite):
    """The ``holding_id`` kwarg names a perk held on a thread of the actor's own."""

    required_input_names: ClassVar[frozenset[str]] = frozenset({"holding_id"})

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        sheet = resolve_actor_sheet(actor)
        holding_id = (context or {}).get("kwargs", {}).get("holding_id")
        if sheet is None or own_holding(sheet, holding_id) is None:
            return False, PerkNotHeld.user_message
        return True, ""


@dataclass
class ThreadPerkAction(Action):
    """Shared shape of the thread perk verbs."""

    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    @staticmethod
    def _text(kwargs: dict[str, Any]) -> tuple[str, str]:
        """The custom name and description sent, trimmed; either may be left out."""
        return (
            str(kwargs.get(CUSTOM_NAME_KWARG) or "").strip(),
            str(kwargs.get(CUSTOM_DESCRIPTION_KWARG) or "").strip(),
        )

    @staticmethod
    def _line(kwargs: dict[str, Any], name: str) -> str | None:
        """One of the player's texts as sent, trimmed, or None when the kwarg is left out."""
        value = kwargs.get(name)
        return None if value is None else str(value).strip()


@dataclass
class BuyThreadPerkAction(ThreadPerkAction):
    """Buy a perk for one of the actor's threads with the thread's free perk points.

    Inputs: ``thread`` (one of hers, by name or number) and ``perk`` (one it is offered), and
    optionally ``custom_name``, typed ``name=<words>``. The web also sends ``custom_description``,
    ``custom_look_text`` and ``custom_sight_text``. On a perk bought again, a text left out is
    kept and a blank one clears it.
    A perk the thread is not offered (above its level, for a resonance it lacks, behind an unmet
    requirement, or no perk at all) is not found, so the refusal never says that a hidden perk
    exists.
    """

    key: str = "buy_thread_perk"
    name: str = "Buy Thread Perk"
    icon: str = "sparkles"

    inputs: ClassVar[dict[str, InputKind]] = {
        "thread": Record(OwnThread()),
        "perk": Record(OFFERED_PERK),
        "custom_name": Text(optional=True, label="name"),
    }

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.perks import (  # noqa: PLC0415
            buy_thread_perk,
            check_custom_text,
            display_text,
        )

        thread = kwargs["thread"]
        perk = kwargs["perk"]
        custom_name = self._line(kwargs, CUSTOM_NAME_KWARG)
        custom_description = self._line(kwargs, CUSTOM_DESCRIPTION_KWARG)
        look_text = self._line(kwargs, CUSTOM_LOOK_TEXT_KWARG)
        sight_text = self._line(kwargs, CUSTOM_SIGHT_TEXT_KWARG)
        try:
            check_custom_text(
                custom_name or "", custom_description or "", look_text or "", sight_text or ""
            )
            holding = buy_thread_perk(
                thread,
                perk,
                custom_name,
                custom_description,
                custom_look_text=look_text,
                custom_sight_text=sight_text,
            )
        except ThreadPerkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        name = display_text(holding)[0]
        return ActionResult(
            success=True,
            message=f"Bought {name}.",
            data={
                "holding_id": holding.pk,
                "perk_id": perk.pk,
                "thread_id": thread.pk,
                "points_spent": holding.points_spent,
            },
        )


@dataclass
class RefundThreadPerkAction(ThreadPerkAction):
    """Refund a held perk and return its points to the thread.

    Inputs: ``thread`` (one of hers, left out on the web) and ``holding``, the held perk, by
    name or number; the web sends the holding's number as ``holding_id``.

    Refused while a scene runs in the actor's room or she is in a fight, and while a held perk on
    the thread requires this one. The row and the text she wrote stay.
    """

    key: str = "refund_thread_perk"
    name: str = "Refund Thread Perk"
    icon: str = "undo"

    inputs: ClassVar[dict[str, InputKind]] = {
        "thread": Record(OwnThread(), optional=True),
        "holding": Record(HELD_PERK),
    }

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.perks import refund_thread_perk  # noqa: PLC0415

        holding = kwargs["holding"]
        try:
            returned = refund_thread_perk(holding)
        except ThreadPerkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You get {counted(returned, 'perk point')} back.",
            data={
                "holding_id": holding.pk,
                "perk_id": holding.perk_id,
                "thread_id": holding.thread_id,
                "points_returned": returned,
            },
        )


@dataclass
class RenameThreadPerkAction(ThreadPerkAction):
    """Set the words she gave a held perk, at no cost.

    Inputs: ``thread`` (one of hers, left out on the web), ``holding`` (the held perk, by name
    or number; the web sends ``holding_id``) and ``custom_name``, typed ``name=<words>``. The web
    also sends ``custom_description``, ``custom_look_text`` and ``custom_sight_text``. A blank
    field shows staff's own text again. A field that is not sent keeps the text she already wrote.
    """

    key: str = "rename_thread_perk"
    name: str = "Rename Thread Perk"
    icon: str = "pencil"

    inputs: ClassVar[dict[str, InputKind]] = {
        "thread": Record(OwnThread(), optional=True),
        "holding": Record(HELD_PERK),
        "custom_name": Text(optional=True, label="name"),
    }

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.perks import (  # noqa: PLC0415
            check_custom_text,
            display_text,
            rename_thread_perk,
        )

        holding = kwargs["holding"]
        custom_name, custom_description = self._text(kwargs)
        look_text = self._line(kwargs, CUSTOM_LOOK_TEXT_KWARG)
        sight_text = self._line(kwargs, CUSTOM_SIGHT_TEXT_KWARG)
        try:
            if kwargs.get(CUSTOM_NAME_KWARG) is None:
                custom_name = holding.custom_name
            if kwargs.get(CUSTOM_DESCRIPTION_KWARG) is None:
                custom_description = holding.custom_description
            # Only a text that is sent is checked: one she is not changing is already saved.
            check_custom_text(custom_name, custom_description, look_text or "", sight_text or "")
            holding = rename_thread_perk(
                holding,
                custom_name,
                custom_description,
                custom_look_text=look_text,
                custom_sight_text=sight_text,
            )
        except ThreadPerkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Saved {display_text(holding)[0]}.",
            data={
                "holding_id": holding.pk,
                "perk_id": holding.perk_id,
                "thread_id": holding.thread_id,
            },
        )


@dataclass
class ShowThreadPerkAction(ThreadPerkAction):
    """Switch a held perk on or off for one of the actor's personas (#5403).

    Kwargs: ``holding_id``, ``persona_id`` and ``shown`` (a yes/no kwarg, yes when not sent).
    A perk adds to how a persona looks only while it is switched on there.
    """

    key: str = "show_thread_perk"
    name: str = "Show Thread Perk"
    icon: str = "eye"
    required_input_names: ClassVar[frozenset[str]] = frozenset({"holding_id", "persona_id"})

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite(), OwnsHoldingPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.perks import display_text, set_perk_shown  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415

        holding = own_holding(actor.sheet_data, kwargs.get("holding_id"))
        persona_id = id_kwarg(kwargs.get("persona_id"))
        persona = Persona.objects.filter(pk=persona_id).first() if persona_id is not None else None
        shown = truthy_kwarg(kwargs.get("shown", True))
        try:
            if holding is None:
                raise PerkNotHeld
            set_perk_shown(holding, persona, shown)
        except ThreadPerkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Saved {display_text(holding)[0]}.",
            data={
                "holding_id": holding.pk,
                "persona_id": persona_id,
                "shown": shown,
                "thread_id": holding.thread_id,
            },
        )


def _resonance_mix(thread: Thread, rows: list[ThreadResonance]) -> str:
    """The resonances a thread holds, the leading one first, each with its share in words.

    One resonance reads as its name alone. Several read as ``Fury (most), Domination (a
    fifth)``: each row's part of what went into the thread, in words and never as a number
    (#5123). A resonance with nothing imbued is left out while another has something; a thread
    with nothing imbued yet lists its resonances by name.
    """
    from world.magic.services.drift import share_in_words  # noqa: PLC0415

    if not rows:
        return thread.resonance.name if thread.resonance else "???"
    imbued = [row for row in rows if row.amount > 0]
    if not imbued:
        return ", ".join(row.resonance.name for row in rows)
    if len(imbued) == 1:
        return imbued[0].resonance.name
    total = sum(row.amount for row in imbued)
    return ", ".join(
        f"{row.resonance.name} ({share_in_words(Decimal(row.amount) * 100 / total)})"
        for row in imbued
    )


def _owned_lines(owned: list[HeldPerkState]) -> list[str]:
    lines = []
    for state in owned:
        perk = state.holding.perk
        staff = f" ({perk.name})" if state.display_name != perk.name else ""
        lines.append(f"  {state.display_name}{staff} [number {perk.pk}]")
        if state.display_description:
            lines.append(f"    {state.display_description}")
        if not state.active:
            lines.append(f"    Inactive: {state.inactive_reason}")
    return lines


def _available_lines(available: list[OpenPerk]) -> list[str]:
    from world.magic.exceptions import PerkNeedsResonance, PerkPointsShort  # noqa: PLC0415

    lines = []
    for row in available:
        perk = row.perk
        lines.append(f"  {perk.name} [number {perk.pk}] - {counted(row.cost, 'perk point')}")
        if perk.description:
            lines.append(f"    {perk.description}")
        if row.resonance_points_have < row.resonance_points_needed:
            named = perk.resonance or perk.affinity
            short = PerkNeedsResonance(
                row.resonance_points_needed,
                row.resonance_points_have,
                named.name if named is not None else "",
            )
            lines.append(f"    {short.user_message}")
        if row.points_short:
            lines.append(f"    {PerkPointsShort(row.points_short).user_message}")
        if not row.requires_held and row.requires is not None:
            lines.append(f"    Requires {row.requires.name}")
    return lines


def _perk_screen(thread: Thread, listing: ThreadPerkListing) -> str:
    """The thread's perk screen as text: the counters, then Owned and Available."""
    from commands.utils.thread_lookup import anchor_labels, thread_label  # noqa: PLC0415

    points = listing.points
    anchor = anchor_labels([thread])[thread.pk]
    lines = [
        f"|w{thread_label(thread, anchor)}|n",
        f"{counted(points.earned, 'perk point')} earned, "
        f"{counted(points.spent, 'perk point')} spent, "
        f"{counted(points.free, 'perk point')} free",
        "|wOwned|n",
    ]
    lines.extend(_owned_lines(listing.owned) or ["  None"])
    lines.append("|wAvailable|n")
    lines.extend(_available_lines(listing.available) or ["  None"])
    return "\n".join(lines)


@dataclass
class ListThreadsAction(ThreadPerkAction):
    """List the actor's active threads, each with its resonances, its name and its level."""

    key: str = "list_threads"
    name: str = "List Threads"
    icon: str = "list"

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from commands.utils.thread_lookup import (  # noqa: PLC0415
            active_threads,
            anchor_labels,
            shared_name_pks,
            thread_label,
        )
        from world.magic.models import ThreadResonance  # noqa: PLC0415

        threads = active_threads(actor.sheet_data)
        if not threads:
            return ActionResult(success=True, message="You have no active threads.")
        anchors = anchor_labels(threads)
        shared = shared_name_pks(threads, anchors)
        # One query, read fresh: a prefetch would stay on the shared Thread instances.
        rows_by_thread: dict[int, list[ThreadResonance]] = {}
        for row in ThreadResonance.objects.filter(thread__in=threads).select_related("resonance"):
            rows_by_thread.setdefault(row.thread_id, []).append(row)
        lines = ["|wYour threads:|n"]
        for thread in threads:
            mix = _resonance_mix(thread, rows_by_thread.get(thread.pk, []))
            label = thread_label(thread, anchors[thread.pk], show_number=thread.pk in shared)
            lines.append(f"  {mix} {label} (level {thread.level})")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ThreadPerkListingAction(ThreadPerkAction):
    """Show one thread's perk points, the perks it holds and the perks it is offered."""

    key: str = "thread_perk_listing"
    name: str = "Thread Perks"
    icon: str = "list"

    inputs: ClassVar[dict[str, InputKind]] = {"thread": Record(OwnThread())}

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.perks import thread_perk_listing  # noqa: PLC0415

        thread = kwargs["thread"]
        return ActionResult(success=True, message=_perk_screen(thread, thread_perk_listing(thread)))

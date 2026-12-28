"""Staff Almanach de Catenys actions (#3983): the feudal ladder + house record.

Seventeen REGISTRY actions, all ``category="almanach"``, ``target_type=SELF``, gated
by ``StaffOnlyPrerequisite`` — the shared ``action.run()`` seam a future web
staff console and telnet alike will dispatch through, mirroring the shape of
the world-builder canvas (``world_builder.py``). Each is a thin wrapper over
``world.societies.houses.almanach`` (rungs, house record, demesne, estate,
household, public belief), ``world.societies.houses.services`` (fealty,
holdings), and — for ``almanach_edit_kin`` — the kinship writers in
``world.roster.services.kinship``. Every refusal is a plain
``ActionResult(success=False, message=...)`` sourced from a service's
``HousesServiceError``/``KinshipServiceError`` ``user_message`` or a locally
composed sentence, never ``str(exc)``. Every success carries the
created/touched rows' ids in ``data`` so a caller can chain a follow-up call
(e.g. name a freshly planted rung) without a refetch.

``almanach_edit_kin`` deliberately does NOT preset the freshly created
``Kinsperson.family`` to the house's family at creation time, even though its
kwargs mirror ``HouseClaimKin`` field-for-field: ``Kinsperson.family`` is
documented as a denorm "maintained by the membership services"
(``world/roster/models/families.py``), and ``recognize_birth`` skips a child
who already carries a family, so presetting it would keep the realm's birth
law from ever enrolling one. The relation-specific service calls
(``record_parentage`` + ``recognize_birth``, then a ``BORN`` ``add_membership``
when no rule enrolls the child (#5114), for ``child``; ``record_union`` +
``add_membership`` for ``spouse``; ``add_membership`` directly for ``head``)
are the sole writers of ``family``, exactly as they already are for every
other caller of those services.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.constants import ActionCategory
from actions.kwarg_parsing import truthy_kwarg
from actions.prerequisites import Prerequisite, StaffOnlyPrerequisite
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

_NO_SUCH_HOUSE = "No such house."


@dataclass
class _AlmanachAction(Action):
    """Shared shape for the staff Almanach de Catenys verbs (#3983)."""

    category: str = "almanach"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]


@dataclass
class AlmanachPlantRungAction(_AlmanachAction):
    """Plant a rung (and its seat chain) under an optional parent title.

    Kwargs: ``realm_id``, ``tier``, ``name`` (blank plants an unnamed rung),
    optional ``parent_title_id``, optional ``held_by_org_id``.
    """

    key: str = "almanach_plant_rung"
    name: str = "Plant Rung"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.realms.models import Realm  # noqa: PLC0415
        from world.societies.houses.almanach import plant_rung  # noqa: PLC0415
        from world.societies.houses.constants import TitleTier  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415

        realm = Realm.objects.filter(pk=kwargs.get("realm_id")).first()
        if realm is None:
            return ActionResult(success=False, message="No such realm.")
        tier = (kwargs.get("tier") or "").strip()
        if tier not in TitleTier.values:
            options = ", ".join(TitleTier.values)
            return ActionResult(success=False, message=f"No '{tier}' tier. Options: {options}.")
        parent_title_id = kwargs.get("parent_title_id")
        parent_title = None
        if parent_title_id:
            parent_title = Title.objects.filter(pk=parent_title_id).first()
            if parent_title is None:
                return ActionResult(success=False, message="No such parent title.")
        held_by_org_id = kwargs.get("held_by_org_id")
        held_by = None
        if held_by_org_id:
            held_by = Organization.objects.filter(pk=held_by_org_id).first()
            if held_by is None:
                return ActionResult(success=False, message=_NO_SUCH_HOUSE)
        rung_name = (kwargs.get("name") or "").strip()
        try:
            title = plant_rung(
                realm=realm, tier=tier, name=rung_name, parent_title=parent_title, held_by=held_by
            )
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{title.name or 'An unnamed rung'} planted (title #{title.pk}).",
            data={"title_id": title.pk},
        )


@dataclass
class AlmanachBatchUnclaimedAction(_AlmanachAction):
    """Plant a batch of unclaimed rungs under a parent title.

    Kwargs: ``parent_title_id``, ``tier``, ``count``, optional
    ``baronies_per_county``.
    """

    key: str = "almanach_batch_unclaimed"
    name: str = "Batch Plant Unclaimed Rungs"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import batch_unclaimed  # noqa: PLC0415
        from world.societies.houses.constants import TitleTier  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        parent_title = Title.objects.filter(pk=kwargs.get("parent_title_id")).first()
        if parent_title is None:
            return ActionResult(success=False, message="No such parent title.")
        tier = (kwargs.get("tier") or "").strip()
        if tier not in TitleTier.values:
            options = ", ".join(TitleTier.values)
            return ActionResult(success=False, message=f"No '{tier}' tier. Options: {options}.")
        try:
            count = int(kwargs["count"])
        except (KeyError, TypeError, ValueError):
            return ActionResult(success=False, message="Pick a count.")
        if count < 1:
            return ActionResult(success=False, message="Pick a count.")
        try:
            baronies_per_county = int(kwargs.get("baronies_per_county") or 0)
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Baronies per county must be a number.")
        try:
            titles = batch_unclaimed(
                parent_title=parent_title,
                tier=tier,
                count=count,
                baronies_per_county=baronies_per_county,
            )
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{len(titles)} unclaimed rung(s) planted.",
            data={"title_ids": [t.pk for t in titles]},
        )


@dataclass
class AlmanachNameRungAction(_AlmanachAction):
    """Name (or rename) a rung. Kwargs: ``title_id``, ``name``."""

    key: str = "almanach_name_rung"
    name: str = "Name Rung"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import name_rung  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        if title is None:
            return ActionResult(success=False, message="No such title.")
        rung_name = (kwargs.get("name") or "").strip()
        if not rung_name:
            return ActionResult(success=False, message="Name the rung.")
        try:
            title = name_rung(title, rung_name)
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{title.name} named.",
            data={"title_id": title.pk},
        )


@dataclass
class AlmanachAssignHolderAction(_AlmanachAction):
    """Seat an existing house on a rung. Kwargs: ``title_id``, ``org_id``.

    Wraps ``almanach.assign_holder``: the house takes the rung's whole chain, swears
    to its nearest liege, and vassals beneath that now owe it fealty are re-homed.
    Works on a vacant rung and on one already held (the rung changes hands).
    """

    key: str = "almanach_assign_holder"
    name: str = "Assign Holder"
    icon: str = "crown"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import assign_holder  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        if title is None:
            return ActionResult(success=False, message="No such title.")
        org = Organization.objects.filter(pk=kwargs.get("org_id")).first()
        if org is None:
            return ActionResult(success=False, message=_NO_SUCH_HOUSE)
        try:
            title = assign_holder(title, org)
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{org.name} holds {title.name or 'the rung'}.",
            data={"title_id": title.pk, "org_id": org.pk},
        )


def _holding(kwargs: dict[str, Any]):
    from world.societies.houses.models import DomainHolding  # noqa: PLC0415

    return DomainHolding.objects.filter(pk=kwargs.get("holding_id")).first()


_NO_SUCH_HOLDING = "No such holding."


@dataclass
class AlmanachSiteHoldingAction(_AlmanachAction):
    """Place a holding on the ground its kind calls for. Kwargs: ``holding_id`` and
    the site the kind needs: ``room_id`` (land), ``field_id`` (a farm), ``building_id``."""

    key: str = "almanach_site_holding"
    name: str = "Site Holding"
    icon: str = "map"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.services import (  # noqa: PLC0415
            HousesServiceError,
            resolve_holding_site,
            site_holding,
        )

        holding = _holding(kwargs)
        if holding is None:
            return ActionResult(success=False, message=_NO_SUCH_HOLDING)
        try:
            site = resolve_holding_site(
                room_id=_int_or_none(kwargs.get("room_id")),
                building_id=_int_or_none(kwargs.get("building_id")),
                field_id=_int_or_none(kwargs.get("field_id")),
            )
            site_holding(holding, **site)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{holding.name or holding.kind.name} placed.",
            data={"holding_id": holding.pk},
        )


@dataclass
class AlmanachRenameHoldingAction(_AlmanachAction):
    """Rename a holding. Kwargs: ``holding_id``, ``name``."""

    key: str = "almanach_rename_holding"
    name: str = "Rename Holding"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import rename_holding  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        holding = _holding(kwargs)
        if holding is None:
            return ActionResult(success=False, message=_NO_SUCH_HOLDING)
        try:
            holding = rename_holding(holding, kwargs.get("name") or "")
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{holding.name} renamed.",
            data={"holding_id": holding.pk},
        )


@dataclass
class AlmanachSetCapacityAction(_AlmanachAction):
    """Name a holding's capacity by hand, or clear it back to the terrain's (#5069
    slice 2): a capital city and a border fort sit on the same ground. Kwargs:
    ``domain_id``, ``capacity`` (a number, or null to read the terrain again)."""

    key: str = "almanach_set_capacity"
    name: str = "Set Capacity"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.demography import set_capacity_override  # noqa: PLC0415
        from world.societies.houses.models import Domain  # noqa: PLC0415

        domain = Domain.objects.filter(pk=kwargs.get("domain_id")).first()
        if domain is None:
            return ActionResult(success=False, message=_NO_SUCH_DOMAIN)
        raw = kwargs.get("capacity")
        capacity: int | None
        if raw in (None, ""):
            capacity = None
        else:
            try:
                capacity = int(raw)
            except (TypeError, ValueError):
                return ActionResult(success=False, message=_CAPACITY_IS_A_NUMBER)
            if capacity < 0:
                return ActionResult(success=False, message=_CAPACITY_IS_A_NUMBER)
        domain = set_capacity_override(domain, capacity)
        word = "reads the terrain again" if capacity is None else f"holds {capacity:,}"
        return ActionResult(
            success=True,
            message=f"{domain.name or domain.area.name} {word}.",
            data={"domain_id": domain.pk, "population_capacity": domain.population_capacity},
        )


_NO_SUCH_DOMAIN = "No such land."
_CAPACITY_IS_A_NUMBER = "Capacity is a whole number of people, or blank."


@dataclass
class AlmanachOpenRegionalEventAction(_AlmanachAction):
    """Open a regional event over an area (#5080): a blight, a war, a famine. The land
    beneath is rebased and reads the cut while it lasts; every awake house inside gets
    a crisis of the kind's type. Kwargs: ``kind_id``, ``area_id``, optional
    ``severity_pct`` (1-100, default 100), optional ``note`` (staff-only)."""

    key: str = "almanach_open_regional_event"
    name: str = "Open Regional Event"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.models import Area  # noqa: PLC0415
        from world.societies.houses.models import RegionalEventKind  # noqa: PLC0415
        from world.societies.houses.regional_events import open_regional_event  # noqa: PLC0415

        kind = RegionalEventKind.objects.filter(pk=kwargs.get("kind_id")).first()
        if kind is None:
            return ActionResult(success=False, message=_NO_SUCH_EVENT_KIND)
        area = Area.objects.filter(pk=kwargs.get("area_id")).first()
        if area is None:
            return ActionResult(success=False, message=_NO_SUCH_LAND)
        raw = kwargs.get("severity_pct", 100)
        try:
            severity = int(raw if raw not in (None, "") else 100)
        except (TypeError, ValueError):
            return ActionResult(success=False, message=_SEVERITY_IS_A_PERCENT)
        if not 1 <= severity <= _FULL_SEVERITY:
            return ActionResult(success=False, message=_SEVERITY_IS_A_PERCENT)
        event = open_regional_event(
            kind=kind,
            area=area,
            severity_pct=severity,
            note=str(kwargs.get("note") or ""),
            opened_by=actor.db_account,
        )
        return ActionResult(
            success=True,
            message=f"{kind.name} opens over {area.name}.",
            data={"event_id": event.pk, "area_id": area.pk},
        )


@dataclass
class AlmanachCloseRegionalEventAction(_AlmanachAction):
    """Close a regional event (#5080): the land beneath is rebased to the figure the
    cut left it at and climbs back by formula. Kwargs: ``event_id``."""

    key: str = "almanach_close_regional_event"
    name: str = "Close Regional Event"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.models import RegionalEvent  # noqa: PLC0415
        from world.societies.houses.regional_events import close_regional_event  # noqa: PLC0415

        event = (
            RegionalEvent.objects.filter(pk=kwargs.get("event_id"))
            .select_related("kind", "area")
            .first()
        )
        if event is None or not event.is_active:
            return ActionResult(success=False, message=_NO_SUCH_OPEN_EVENT)
        close_regional_event(event)
        return ActionResult(
            success=True,
            message=f"{event.kind.name} over {event.area.name} ends.",
            data={"event_id": event.pk, "area_id": event.area_id},
        )


_FULL_SEVERITY = 100
_NO_SUCH_EVENT_KIND = "No such kind of event."
_NO_SUCH_LAND = "No such land."
_SEVERITY_IS_A_PERCENT = "Severity is a whole number from 1 to 100."
_NO_SUCH_OPEN_EVENT = "No such open event."


@dataclass
class AlmanachRemoveHoldingAction(_AlmanachAction):
    """Remove a holding and its income stream. Kwargs: ``holding_id``."""

    key: str = "almanach_remove_holding"
    name: str = "Remove Holding"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import remove_holding  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        holding = _holding(kwargs)
        if holding is None:
            return ActionResult(success=False, message=_NO_SUCH_HOLDING)
        label = holding.name or holding.kind.name
        try:
            remove_holding(holding)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(success=True, message=f"{label} removed.", data={})


@dataclass
class AlmanachDeleteRungAction(_AlmanachAction):
    """Delete an empty, unheld rung. Kwargs: ``title_id``."""

    key: str = "almanach_delete_rung"
    name: str = "Delete Rung"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import delete_rung  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        if title is None:
            return ActionResult(success=False, message=_NO_SUCH_TITLE)
        realm_id = title.realm_id
        label = title.name or "The rung"
        try:
            delete_rung(title)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(success=True, message=f"{label} deleted.", data={"realm_id": realm_id})


@dataclass
class AlmanachMoveRungAction(_AlmanachAction):
    """Move a rung under another. Kwargs: ``title_id``, ``parent_title_id``."""

    key: str = "almanach_move_rung"
    name: str = "Move Rung"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import move_rung  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        parent = Title.objects.filter(pk=kwargs.get("parent_title_id")).first()
        if title is None or parent is None:
            return ActionResult(success=False, message=_NO_SUCH_TITLE)
        try:
            title = move_rung(title, parent, force=truthy_kwarg(kwargs.get("force")))
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{title.name or 'The rung'} moved under {parent.name or 'its new parent'}.",
            data={"title_id": title.pk},
        )


@dataclass
class AlmanachSetStationAction(_AlmanachAction):
    """Say what a title is: seated, titular or potential (#4983).

    Kwargs: ``title_id``, ``station``. A title that is not seated stops being claimable.
    """

    key: str = "almanach_set_station"
    name: str = "Set Title Station"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import set_station  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        if title is None:
            return ActionResult(success=False, message=_NO_SUCH_TITLE)
        try:
            title = set_station(title, str(kwargs.get("station") or ""))
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{title.name or 'The rung'} is {title.get_station_display().lower()}.",
            data={"title_id": title.pk, "station": title.station},
        )


@dataclass
class AlmanachSetPledgedLiegeAction(_AlmanachAction):
    """Name the crown a title's future holder swears to, or clear it (#4983).

    Kwargs: ``title_id``, ``liege_title_id`` (null clears).
    """

    key: str = "almanach_set_pledged_liege"
    name: str = "Set Pledged Liege"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import set_pledged_liege  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        if title is None:
            return ActionResult(success=False, message=_NO_SUCH_TITLE)
        liege = None
        if kwargs.get("liege_title_id") is not None:
            liege = Title.objects.filter(pk=kwargs.get("liege_title_id")).first()
            if liege is None:
                return ActionResult(success=False, message=_NO_SUCH_TITLE)
        try:
            title = set_pledged_liege(title, liege)
        except HousesServiceError as exc:
            return _refusal(exc)
        label = title.name or "The rung"
        message = (
            f"{label} is pledged to {liege.name or 'that crown'}."
            if liege is not None
            else f"{label} is pledged to no crown."
        )
        return ActionResult(success=True, message=message, data={"title_id": title.pk})


@dataclass
class AlmanachCharterFiefAction(_AlmanachAction):
    """Record that a title's charter holds a lower-tier title (#4983).

    Kwargs: ``title_id``, ``fief_title_id``, ``basis``.
    """

    key: str = "almanach_charter_fief"
    name: str = "Charter a Fief"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import charter_fief  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        fief = Title.objects.filter(pk=kwargs.get("fief_title_id")).first()
        if title is None or fief is None:
            return ActionResult(success=False, message=_NO_SUCH_TITLE)
        try:
            row = charter_fief(title=title, fief=fief, basis=str(kwargs.get("basis") or ""))
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{title.name or 'The title'}'s charter holds {fief.name or 'the fief'}.",
            data={"charter_id": row.pk, "title_id": title.pk, "fief_title_id": fief.pk},
        )


@dataclass
class AlmanachUncharterFiefAction(_AlmanachAction):
    """Take a fief out of a title's charter (#4983). Kwargs: ``title_id``, ``fief_title_id``."""

    key: str = "almanach_uncharter_fief"
    name: str = "Uncharter a Fief"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import uncharter_fief  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        fief = Title.objects.filter(pk=kwargs.get("fief_title_id")).first()
        if title is None or fief is None:
            return ActionResult(success=False, message=_NO_SUCH_TITLE)
        try:
            uncharter_fief(title=title, fief=fief)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{fief.name or 'The fief'} left {title.name or 'the title'}'s charter.",
            data={"title_id": title.pk, "fief_title_id": fief.pk},
        )


@dataclass
class AlmanachRecordClaimAction(_AlmanachAction):
    """Record a claim to rule a title (#4983): a character's (``sheet_id``) or, for a
    carried contested-title claim, a house's (``house_id``). Kwargs also ``title_id``, ``basis``.
    """

    key: str = "almanach_record_claim"
    name: str = "Record a Claim"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.societies.houses.almanach import record_claim  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        if title is None:
            return ActionResult(success=False, message=_NO_SUCH_TITLE)
        sheet = None
        house = None
        if kwargs.get("sheet_id") is not None:
            sheet = CharacterSheet.objects.filter(pk=kwargs.get("sheet_id")).first()
            if sheet is None:
                return ActionResult(success=False, message="No such character.")
        if kwargs.get("house_id") is not None:
            house = Organization.objects.filter(pk=kwargs.get("house_id")).first()
            if house is None:
                return ActionResult(success=False, message="No such house.")
        try:
            claim = record_claim(
                title=title, claimant=sheet, house=house, basis=str(kwargs.get("basis") or "")
            )
        except HousesServiceError as exc:
            return _refusal(exc)
        from world.societies.houses.almanach_reads import claimant_label  # noqa: PLC0415

        return ActionResult(
            success=True,
            message=f"{claimant_label(claim)} claims {title.name or 'the title'}.",
            data={"claim_id": claim.pk, "title_id": title.pk},
        )


@dataclass
class AlmanachWithdrawClaimAction(_AlmanachAction):
    """Strike a claim (#4983). Kwargs: ``claim_id``."""

    key: str = "almanach_withdraw_claim"
    name: str = "Withdraw a Claim"
    icon: str = "flag"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import withdraw_claim  # noqa: PLC0415
        from world.societies.houses.almanach_reads import claimant_label  # noqa: PLC0415
        from world.societies.houses.models import TitleClaim  # noqa: PLC0415

        claim = (
            TitleClaim.objects.filter(pk=kwargs.get("claim_id"))
            .select_related("title", "house", "claimant__character")
            .first()
        )
        if claim is None:
            return ActionResult(success=False, message="No such claim.")
        label = f"{claimant_label(claim)}'s claim on {claim.title.name or 'the title'}"
        title_id = claim.title_id
        withdraw_claim(claim)
        return ActionResult(
            success=True, message=f"{label} withdrawn.", data={"title_id": title_id}
        )


@dataclass
class AlmanachVacateHolderAction(_AlmanachAction):
    """Unseat a rung's holder. Kwargs: ``title_id``.

    Wraps ``almanach.vacate_holder``, the inverse of ``almanach_assign_holder``: the
    chain goes back to unheld and claimable, and houses sworn to the old holder by
    the land they hold beneath it are re-sworn upward.
    """

    key: str = "almanach_vacate_holder"
    name: str = "Vacate Holder"
    icon: str = "crown"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import vacate_holder  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        if title is None:
            return ActionResult(success=False, message="No such title.")
        try:
            title = vacate_holder(title)
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{title.name or 'The rung'} is vacant.",
            data={"title_id": title.pk},
        )


def _apply_succession_law(org, kwargs):
    """Set the house's default succession law from ``default_succession_law_id``
    (a falsy id clears it). Returns the field written, ``None`` when the kwarg is
    absent, or the refusal for an unknown law."""
    from world.societies.houses.models import SuccessionLaw  # noqa: PLC0415

    if "default_succession_law_id" not in kwargs:  # noqa: STRING_LITERAL
        return None
    law_id = kwargs["default_succession_law_id"]
    law = None
    if law_id:
        law = SuccessionLaw.objects.filter(pk=law_id).first()
        if law is None:
            return ActionResult(success=False, message="No such succession law.")
    org.default_succession_law = law
    return "default_succession_law"  # noqa: STRING_LITERAL - an update_fields name


def _apply_house_state(org, kwargs):
    """Set the house's state from ``house_state``. Returns the field written, ``None``
    when the kwarg is absent, or the refusal for an unknown state."""
    from world.societies.houses.constants import HouseState  # noqa: PLC0415

    house_state = kwargs.get("house_state")
    if house_state is None:
        return None
    if house_state not in HouseState.values:
        options = ", ".join(HouseState.values)
        return ActionResult(
            success=False, message=f"No '{house_state}' house state. Options: {options}."
        )
    org.house_state = house_state
    return "house_state"  # noqa: STRING_LITERAL - an update_fields name


def _prepare_house_edit(*, org, kwargs):
    """Resolve requested house fields and replacement collections before writes."""
    update_fields = []
    for field in ("name", "words", "colors", "sigil_description", "description"):
        if kwargs.get(field) is not None:
            setattr(org, field, kwargs[field])
            update_fields.append(field)
    colors = _apply_house_colors(org, kwargs)
    if isinstance(colors, ActionResult):
        return colors
    update_fields.extend(colors)
    for step in (_apply_house_state, _apply_succession_law, _apply_patron):
        written = step(org, kwargs)
        if isinstance(written, ActionResult):
            return written
        if written is not None:
            update_fields.append(written)

    collections = _resolve_house_collections(kwargs)
    if isinstance(collections, ActionResult):
        return collections
    return (update_fields, *collections)


def _resolve_house_collections(kwargs):
    """Resolve the replace-wholesale lists (aspects, features, observances) in
    that order, or return the first refusal. ``None`` for a list the caller
    did not send."""
    resolved = []
    for resolver, key in (
        (_resolve_house_facets, "facet_option_ids"),
        (_resolve_house_features, "feature_ids"),
        (_resolve_house_observances, "observances"),
    ):
        value = resolver(kwargs.get(key))
        if isinstance(value, ActionResult):
            return value
        resolved.append(value)
    return tuple(resolved)


def _resolve_house_observances(rows):
    """Read the requested days of remembrance (#4206) through the claim gate's
    own validator, or return its refusal. ``None`` leaves the house's rows alone;
    a list (even ``[]``) replaces them."""
    from world.societies.houses.creator import validate_observances  # noqa: PLC0415
    from world.societies.houses.services import HousesServiceError  # noqa: PLC0415
    from world.societies.houses.types import ClaimObservanceDraft  # noqa: PLC0415

    if rows is None:
        return None
    try:
        drafts = [
            ClaimObservanceDraft(
                ic_month=int(row.get("ic_month", 0)),
                ic_day=int(row.get("ic_day", 0)),
                name=str(row.get("name", "")),
                lore=str(row.get("lore", "")),
            )
            for row in rows
        ]
    except (AttributeError, TypeError, ValueError):
        return ActionResult(success=False, message="A day of remembrance needs a month and a day.")
    try:
        validate_observances(drafts)
    except HousesServiceError as exc:
        return ActionResult(success=False, message=exc.user_message)
    return drafts


def _resolve_house_facets(facet_option_ids):
    """Resolve requested aspect IDs or return their validation refusal."""
    from world.societies.houses.models import HouseCharterOption  # noqa: PLC0415

    if facet_option_ids is None:
        return None
    facet_options = list(
        HouseCharterOption.objects.filter(pk__in=facet_option_ids).select_related("definition")
    )
    if len(facet_options) != len(set(facet_option_ids)):
        return ActionResult(success=False, message="One of those house aspects doesn't exist.")
    return facet_options


def _apply_house_colors(org, kwargs):
    """Set the house's two real colors (#6002); ``""`` clears one, absent leaves it alone.

    Returns the fields written, or the refusal for a value that is not a color.
    """
    from world.forms.colors import is_hex  # noqa: PLC0415

    written = []
    for field in ("primary_color", "secondary_color"):
        if kwargs.get(field) is None:
            continue
        value = str(kwargs[field]).strip().lower()
        if value and not is_hex(value):
            return ActionResult(success=False, message="Enter a color as #rrggbb.")
        setattr(org, field, value)
        written.append(field)
    return written


_PATRON_BEING_ID = "patron_being_id"


def _apply_patron(org, kwargs):
    """Set or clear the house's patron (#5110): ``patron_being_id`` is a god the
    patron question of the house's realm offers, or ``None`` for no patron. Absent
    leaves it alone. Returns the field written, ``None``, or the refusal."""
    from world.societies.houses.creator import patron_choices_for_house  # noqa: PLC0415

    if _PATRON_BEING_ID not in kwargs:
        return None
    being_id = kwargs[_PATRON_BEING_ID]
    if being_id in (None, ""):
        org.patron = None
        return "patron"  # noqa: STRING_LITERAL - an update_fields name
    being = next((b for b in patron_choices_for_house(org) if str(b.pk) == str(being_id)), None)
    if being is None:
        return ActionResult(success=False, message="That is not one of the patrons to choose.")
    org.patron = being
    return "patron"  # noqa: STRING_LITERAL - an update_fields name


def _resolve_house_features(feature_ids):
    """Resolve requested feature IDs or return their validation refusal."""
    from world.societies.houses.models import HouseFeature  # noqa: PLC0415

    if feature_ids is None:
        return None
    features = list(HouseFeature.objects.filter(pk__in=feature_ids))
    if len(features) != len(set(feature_ids)):
        return ActionResult(success=False, message="One of those house features doesn't exist.")
    return features


@dataclass
class AlmanachEditHouseAction(_AlmanachAction):
    """Edit a house's charter record and identity facets.

    Kwargs: ``org_id``, optional ``name``/``words``/``colors``/
    ``sigil_description``/``description`` (absent leaves untouched),
    optional ``primary_color``/``secondary_color`` (``#rrggbb``, ``""`` clears, #6002),
    optional ``house_state``, optional ``default_succession_law_id`` (falsy
    clears it), optional ``patron_being_id`` (a god the realm's patron question
    offers; ``None`` clears it, #5110), and optional ``facet_option_ids``/``feature_ids``/
    ``observances`` lists — each, when present (even ``[]``), REPLACES the
    house's ``OrganizationFacet``/``OrganizationFeature``/
    ``OrganizationObservance`` rows wholesale (#3983 Decision 4; #4206). An
    observance row is ``{ic_month, ic_day, name, lore}``.
    """

    key: str = "almanach_edit_house"
    name: str = "Edit House"
    icon: str = "shield"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db import transaction  # noqa: PLC0415

        from world.societies.houses.models import (  # noqa: PLC0415
            OrganizationFacet,
            OrganizationFeature,
            OrganizationObservance,
        )
        from world.societies.models import Organization  # noqa: PLC0415

        org = Organization.objects.filter(pk=kwargs.get("org_id")).first()
        if org is None:
            return ActionResult(success=False, message=_NO_SUCH_HOUSE)

        # Resolve and validate EVERYTHING before the first write below — a
        # bare ``return`` inside ``transaction.atomic()`` does not roll it
        # back (only a propagating exception does), so a validation failure
        # discovered after a write would silently commit a partial edit.
        prepared = _prepare_house_edit(org=org, kwargs=kwargs)
        if isinstance(prepared, ActionResult):
            return prepared
        update_fields, facet_options, features, observances = prepared

        with transaction.atomic():
            if update_fields:
                org.save(update_fields=update_fields)
            if facet_options is not None:
                OrganizationFacet.objects.filter(organization=org).delete()
                OrganizationFacet.objects.bulk_create(
                    OrganizationFacet(organization=org, definition_id=opt.definition_id, option=opt)
                    for opt in facet_options
                )
            if features is not None:
                OrganizationFeature.objects.filter(organization=org).delete()
                OrganizationFeature.objects.bulk_create(
                    OrganizationFeature(organization=org, feature=feature) for feature in features
                )
            if observances is not None:
                OrganizationObservance.objects.filter(organization=org).delete()
                OrganizationObservance.objects.bulk_create(
                    OrganizationObservance(
                        organization=org,
                        ic_month=row.ic_month,
                        ic_day=row.ic_day,
                        name=row.name.strip(),
                        lore=row.lore,
                        display_order=index,
                    )
                    for index, row in enumerate(observances)
                )
        return ActionResult(success=True, message=f"{org.name} updated.", data={"org_id": org.pk})


@dataclass
class AlmanachSwearAction(_AlmanachAction):
    """Bind a house's fealty to a liege by staff fiat.

    Kwargs: ``vassal_org_id``, ``liege_org_id``, optional ``tithe_pct``
    (omitted uses the realm default, #3983 Decision 2).
    """

    key: str = "almanach_swear"
    name: str = "Swear Fealty"
    icon: str = "shield"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.services import (  # noqa: PLC0415
            HousesServiceError,
            swear_fealty,
        )
        from world.societies.models import Organization  # noqa: PLC0415

        vassal = Organization.objects.filter(pk=kwargs.get("vassal_org_id")).first()
        if vassal is None:
            return ActionResult(success=False, message="No such vassal house.")
        liege = Organization.objects.filter(pk=kwargs.get("liege_org_id")).first()
        if liege is None:
            return ActionResult(success=False, message="No such liege house.")
        tithe_pct = kwargs.get("tithe_pct")
        if tithe_pct is not None:
            try:
                tithe_pct = int(tithe_pct)
            except (TypeError, ValueError):
                return ActionResult(success=False, message="Tithe must be a whole percent.")
        try:
            swear_fealty(vassal=vassal, liege=liege, tithe_pct=tithe_pct)
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{vassal.name} swears fealty to {liege.name}.",
            data={"vassal_org_id": vassal.pk, "liege_org_id": liege.pk},
        )


@dataclass
class AlmanachDescribeDemesneAction(_AlmanachAction):
    """Write a demesne's public description, hall, and land shapes.

    Kwargs: ``domain_id``, ``description``, ``hall_name``,
    ``land_shape_names`` (list of names).
    """

    key: str = "almanach_describe_demesne"
    name: str = "Describe Demesne"
    icon: str = "map"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import describe_demesne  # noqa: PLC0415
        from world.societies.houses.models import Domain  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        domain = Domain.objects.filter(pk=kwargs.get("domain_id")).first()
        if domain is None:
            return ActionResult(success=False, message="No such demesne.")
        land_shape_names = list(kwargs.get("land_shape_names") or [])
        try:
            domain = describe_demesne(
                domain=domain,
                description=kwargs.get("description") or "",
                hall_name=(kwargs.get("hall_name") or "").strip(),
                land_shape_names=land_shape_names,
            )
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{domain.name or 'The demesne'} described.",
            data={"domain_id": domain.pk},
        )


@dataclass
class AlmanachAddHoldingAction(_AlmanachAction):
    """Attach a working holding to a demesne.

    Kwargs: ``domain_id``, ``holding_kind_id``, optional ``name``, and the site a
    sited kind needs (#4060): ``room_id`` (LAND), ``field_id`` (a farm),
    ``building_id`` (BUILDING). Staff may pass ``unsited`` to place it later.
    """

    key: str = "almanach_add_holding"
    name: str = "Add Holding"
    icon: str = "map"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.models import Domain, HoldingKind  # noqa: PLC0415
        from world.societies.houses.services import (  # noqa: PLC0415
            HousesServiceError,
            add_holding,
            resolve_holding_site,
        )

        domain = Domain.objects.filter(pk=kwargs.get("domain_id")).first()
        if domain is None:
            return ActionResult(success=False, message="No such demesne.")
        kind = HoldingKind.objects.filter(pk=kwargs.get("holding_kind_id")).first()
        if kind is None:
            return ActionResult(success=False, message="No such holding kind.")
        try:
            holding = add_holding(
                domain=domain,
                kind=kind,
                name=(kwargs.get("name") or "").strip(),
                unsited=bool(kwargs.get("unsited")),
                **resolve_holding_site(
                    room_id=kwargs.get("room_id"),
                    building_id=kwargs.get("building_id"),
                    field_id=kwargs.get("field_id"),
                ),
            )
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{holding.name} added to {domain.name or 'the demesne'}.",
            data={"domain_id": domain.pk, "holding_id": holding.pk},
        )


@dataclass
class AlmanachPlanEstateAction(_AlmanachAction):
    """Plant a house's estate Area under a city (or a named district).

    Kwargs: ``org_id``, ``city_area_id``, ``name``, ``description``,
    optional ``district_area_id``.
    """

    key: str = "almanach_plan_estate"
    name: str = "Plan Estate"
    icon: str = "map"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.areas.models import Area  # noqa: PLC0415
        from world.societies.houses.almanach import plan_estate  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415

        house = Organization.objects.filter(pk=kwargs.get("org_id")).first()
        if house is None:
            return ActionResult(success=False, message=_NO_SUCH_HOUSE)
        city_area = Area.objects.filter(pk=kwargs.get("city_area_id")).first()
        if city_area is None:
            return ActionResult(success=False, message="No such city.")
        district_area_id = kwargs.get("district_area_id")
        district = None
        if district_area_id:
            district = Area.objects.filter(pk=district_area_id).first()
            if district is None:
                return ActionResult(success=False, message="No such district.")
        estate_name = (kwargs.get("name") or "").strip()
        if not estate_name:
            return ActionResult(success=False, message="Name the estate.")
        estate = plan_estate(
            house=house,
            city_area=city_area,
            name=estate_name,
            description=kwargs.get("description") or "",
            district=district,
        )
        return ActionResult(
            success=True,
            message=f"{estate.name} planned for {house.name}.",
            data={"area_id": estate.pk, "org_id": house.pk},
        )


_KIN_UPDATE_ONLY_MESSAGE = (
    "Editing an existing kinsperson only changes name, gender, age, deceased "
    "status, and public belief — start a new entry to change relation, marriage, "
    "or family membership."
)

# Kwargs that mint a relation side effect (parentage/union/membership/household
# retainer) — refused outright alongside ``kinsperson_id`` (#3983 review fix 1):
# an update only ever touches the plain fields below.
_KIN_RELATION_ONLY_KWARGS = (
    "relation",
    "parent_kinsperson_id",
    "spouse_kinsperson_id",
    "relative_kinsperson_id",
    "born_into_family_id",
)


def _anchored_relations() -> tuple[str, ...]:
    """Relations that only mean anything relative to somebody already in the
    tree (#3983 review I3); ``relative_kinsperson_id`` names that somebody."""
    from world.societies.houses.constants import ClaimKinRelation  # noqa: PLC0415

    return (
        ClaimKinRelation.MOTHER,
        ClaimKinRelation.FATHER,
        ClaimKinRelation.SIBLING,
        ClaimKinRelation.GRANDPARENT,
    )


def _prepare_existing_kin_fields(node, kwargs: dict[str, Any]):
    """Resolve gender and age edits before writing an existing kinsperson."""
    from world.character_sheets.models import Gender  # noqa: PLC0415

    gender = node.gender
    if "gender_id" in kwargs:  # noqa: STRING_LITERAL
        gender = None
        if kwargs["gender_id"]:
            gender = Gender.objects.filter(pk=kwargs["gender_id"]).first()
            if gender is None:
                return ActionResult(success=False, message="No such gender.")
    age = node.age
    if "age" in kwargs:  # noqa: STRING_LITERAL
        age = kwargs["age"]
        if age is not None:
            try:
                age = int(age)
            except (TypeError, ValueError):
                return ActionResult(success=False, message="Age must be a number.")
    return gender, age


def _apply_existing_kin_fields(node, kwargs, gender, age) -> None:
    """Write requested plain fields and public-belief changes atomically."""
    from django.db import transaction  # noqa: PLC0415

    from world.societies.houses.almanach import record_public_belief  # noqa: PLC0415

    update_fields: list[str] = []
    with transaction.atomic():
        if "name" in kwargs:  # noqa: STRING_LITERAL
            node.name = (kwargs.get("name") or "").strip()
            update_fields.append("name")
        if "gender_id" in kwargs:  # noqa: STRING_LITERAL
            node.gender = gender
            update_fields.append("gender")
        if "age" in kwargs:  # noqa: STRING_LITERAL
            node.age = age
            update_fields.append("age")
        if "is_deceased" in kwargs:  # noqa: STRING_LITERAL
            node.is_deceased = bool(kwargs["is_deceased"])
            update_fields.append("is_deceased")
        if update_fields:
            node.save(update_fields=update_fields)
        if "believed_deceased" in kwargs:  # noqa: STRING_LITERAL
            record_public_belief(node, believed_deceased=bool(kwargs["believed_deceased"]))


def _edit_existing_kin(house, kwargs: dict[str, Any]) -> ActionResult:
    """Update the plain fields of an existing house kinsperson."""
    from world.roster.models import Kinsperson  # noqa: PLC0415

    if any(kwargs.get(field) for field in _KIN_RELATION_ONLY_KWARGS):
        return ActionResult(success=False, message=_KIN_UPDATE_ONLY_MESSAGE)
    node = Kinsperson.objects.filter(pk=kwargs.get("kinsperson_id")).first()
    if node is None:
        return ActionResult(success=False, message="No such kinsperson.")
    if node.family_id != house.family_id:
        return ActionResult(
            success=False, message="That kinsperson isn't part of this house's family."
        )
    prepared = _prepare_existing_kin_fields(node, kwargs)
    if isinstance(prepared, ActionResult):
        return prepared
    new_gender, new_age = prepared

    _apply_existing_kin_fields(node, kwargs, new_gender, new_age)
    return ActionResult(
        success=True,
        message=f"{node.name or 'The kinsperson'} updated.",
        data={"kinsperson_id": node.pk, "org_id": house.pk},
    )


def _resolve_anchored_kin(relation: str, kwargs: dict[str, Any]) -> dict[str, Any] | ActionResult:
    """Resolve a relative-based relation and its kinship edges."""
    from world.roster.models import Kinsperson, ParentageEdge  # noqa: PLC0415
    from world.societies.houses.constants import ClaimKinRelation  # noqa: PLC0415

    relative_id = kwargs.get("relative_kinsperson_id")
    relative = Kinsperson.objects.filter(pk=relative_id).first() if relative_id else None
    if relative is None:
        label = dict(ClaimKinRelation.choices)[relation].lower()
        return ActionResult(success=False, message=f"Pick whose {label} this is.")
    if relation == ClaimKinRelation.SIBLING:
        parents = [edge.parent for edge in ParentageEdge.objects.filter(child=relative)]
        if not parents:
            return ActionResult(success=False, message="Write that person's parents in first.")
        child = None
    elif relation == ClaimKinRelation.GRANDPARENT:
        if not ParentageEdge.objects.filter(parent=relative).exists():
            return ActionResult(
                success=False, message="A grandparent is a parent's parent: pick a parent."
            )
        child = relative
        parents = []
    else:
        child = relative
        parents = []
    from world.roster.constants import MembershipBasis  # noqa: PLC0415

    return {"parents": parents, "child": child, "basis": MembershipBasis.BORN}


def _resolve_kin_relation(relation: str, kwargs: dict[str, Any]) -> dict[str, Any] | ActionResult:
    """Resolve relation-specific objects before creating any kin rows."""
    from world.roster.models import Family  # noqa: PLC0415

    values = _resolve_relation_anchor(relation, kwargs)
    if isinstance(values, ActionResult):
        return values
    if relation in _anchored_relations():
        anchored = _resolve_anchored_kin(relation, kwargs)
        if isinstance(anchored, ActionResult):
            return anchored
        values.update(anchored)
    family_id = kwargs.get("born_into_family_id")
    if family_id:
        values["born_into"] = Family.objects.filter(pk=family_id).first()
        if values["born_into"] is None:
            return ActionResult(success=False, message="No such family.")
    return values


def _resolve_relation_anchor(
    relation: str, kwargs: dict[str, Any]
) -> dict[str, Any] | ActionResult:
    """Resolve child or spouse relation fields, leaving unrelated fields empty."""
    from world.roster.models import Kinsperson, UnionKind  # noqa: PLC0415
    from world.seeds.kinship import MARRIAGE_KIND_NAME  # noqa: PLC0415
    from world.societies.houses.constants import ClaimKinRelation  # noqa: PLC0415

    values: dict[str, Any] = {
        "parent": None,
        "parents": [],
        "child": None,
        "spouse": None,
        "marriage_kind": None,
        "basis": "",
        "born_into": None,
    }
    if relation == ClaimKinRelation.CHILD:
        parent_id = kwargs.get("parent_kinsperson_id")
        values["parent"] = Kinsperson.objects.filter(pk=parent_id).first() if parent_id else None
        if values["parent"] is None:
            return ActionResult(success=False, message="Pick the child's parent.")
    elif relation == ClaimKinRelation.SPOUSE:
        spouse_id = kwargs.get("spouse_kinsperson_id")
        values["spouse"] = Kinsperson.objects.filter(pk=spouse_id).first() if spouse_id else None
        if values["spouse"] is None:
            return ActionResult(success=False, message="Pick the spouse.")
        values["marriage_kind"] = UnionKind.objects.filter(name=MARRIAGE_KIND_NAME).first()
        if values["marriage_kind"] is None:
            return ActionResult(success=False, message="Staff have not set up marriage yet.")
    return values


def _resolve_new_kin_fields(kwargs: dict[str, Any]):
    """Resolve optional gender and age values for a new kinsperson."""
    from world.character_sheets.models import Gender  # noqa: PLC0415

    gender = None
    if kwargs.get("gender_id"):
        gender = Gender.objects.filter(pk=kwargs["gender_id"]).first()
        if gender is None:
            return ActionResult(success=False, message="No such gender.")
    age = kwargs.get("age")
    if age is not None:
        try:
            age = int(age)
        except (TypeError, ValueError):
            return ActionResult(success=False, message="Age must be a number.")
    return gender, age


def _record_new_kin(house, kwargs: dict[str, Any]) -> ActionResult:
    """Validate and record a new kinsperson or household vacancy."""
    from world.roster.services.kinship import KinshipServiceError  # noqa: PLC0415
    from world.societies.houses.almanach import open_household_position, record_kin  # noqa: PLC0415
    from world.societies.houses.constants import ClaimKinRelation  # noqa: PLC0415
    from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

    name = (kwargs.get("name") or "").strip()
    relation = (kwargs.get("relation") or "").strip()
    if relation == ClaimKinRelation.POSITION:
        try:
            vacancy = open_household_position(house=house, position=name)
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{vacancy.name} posted.",
            data={"vacancy_id": vacancy.pk, "org_id": house.pk},
        )

    if kwargs.get("is_household") and not name:
        label = dict(ClaimKinRelation.choices).get(relation, "household row").lower()
        return ActionResult(success=False, message=f"Name the {label}.")
    fields = _resolve_new_kin_fields(kwargs)
    if isinstance(fields, ActionResult):
        return fields
    gender, age = fields

    relation_values = _resolve_kin_relation(relation, kwargs)
    if isinstance(relation_values, ActionResult):
        return relation_values
    try:
        node, vacancy = record_kin(
            house=house,
            name=name,
            relation=relation,
            gender=gender,
            age=age,
            is_deceased=bool(kwargs.get("is_deceased")),
            believed_deceased=bool(kwargs.get("believed_deceased")),
            is_household=bool(kwargs.get("is_household")),
            **relation_values,
        )
    except (HousesServiceError, KinshipServiceError) as exc:
        return ActionResult(success=False, message=exc.user_message)
    data: dict[str, Any] = {"kinsperson_id": node.pk, "org_id": house.pk}
    if vacancy is not None:
        data["vacancy_id"] = vacancy.pk
    return ActionResult(
        success=True, message=f"{node.name or 'The kinsperson'} recorded.", data=data
    )


@dataclass
class AlmanachEditKinAction(_AlmanachAction):
    """Author a new node of a house's family tree, or update an existing one.

    Kwargs: ``org_id``, ``name``, ``is_deceased``, ``believed_deceased``,
    optional ``gender_id``, optional ``age``.

    **Create** (``kinsperson_id`` absent) additionally reads ``relation``,
    ``parent_kinsperson_id`` (``relation="child"``),
    ``spouse_kinsperson_id`` (``relation="spouse"``),
    ``relative_kinsperson_id`` (mother/father/sibling/grandparent — the
    person the new node is written relative to), optional
    ``born_into_family_id`` (a secondary, non-primary BORN membership
    regardless of ``relation``), and ``is_household`` (household retainer
    instead of family — no family membership is written for these, #3983
    Decision 1).

    Every relation is anchored to somebody (#3983 review I3): a mother,
    father or grandparent becomes a parent of ``relative_kinsperson_id``, a
    sibling shares that relative's own parents, and all four join the house
    on ``MembershipBasis.BORN``. Unanchored, such a node had no edge and no
    membership at all, so ``family_tree_for`` never listed it and nothing
    could reach it again. A grandparent's relative must itself be a parent
    of someone — a grandparent is a parent's parent.

    ``relation="position"`` is not a person at all: it posts an OPEN
    household Vacancy titled by ``name`` (``open_household_position``) and
    returns only its ``vacancy_id``.

    **Update** (``kinsperson_id`` given) changes ONLY a plain field
    (name/gender_id/age/is_deceased/believed_deceased) whose kwarg was
    actually passed — an absent kwarg leaves the existing value untouched,
    and a ``gender_id`` passed as falsy (e.g. ``None``) still clears the
    gender: it's the kwarg's ABSENCE, not its value, that makes a field a
    no-op (#3983 Task 10 fold-in). Relation, marriage, membership and
    household side effects run exactly once, at creation, and never re-fire
    on a later edit (#3983 review fix 1: a second edit used to re-mint a
    ``ParentageEdge``/``Union``, or downgrade a ``head``'s FOUNDING
    membership to BORN). Passing any of ``relation``/``parent_kinsperson_id``/
    ``spouse_kinsperson_id``/``born_into_family_id`` alongside ``kinsperson_id``
    is refused, and so is a ``kinsperson_id`` whose ``family_id`` isn't this
    house's own family (#3983 Task 10 fold-in).
    """

    key: str = "almanach_edit_kin"
    name: str = "Edit Kin"
    icon: str = "family"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.models import Organization  # noqa: PLC0415

        house = Organization.objects.filter(pk=kwargs.get("org_id")).first()
        if house is None:
            return ActionResult(success=False, message=_NO_SUCH_HOUSE)
        if house.family_id is None:
            return ActionResult(success=False, message="That house has no family on record.")
        if kwargs.get("kinsperson_id"):
            return _edit_existing_kin(house, kwargs)
        return _record_new_kin(house, kwargs)


@dataclass
class AlmanachPublishAction(_AlmanachAction):
    """Publish (or unpublish) a house to the Almanach. Kwargs: ``org_id``, ``publish``."""

    key: str = "almanach_publish"
    name: str = "Publish House"
    icon: str = "shield"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.houses.almanach import publish_house, unpublish_house  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415

        org = Organization.objects.filter(pk=kwargs.get("org_id")).first()
        if org is None:
            return ActionResult(success=False, message=_NO_SUCH_HOUSE)
        if kwargs.get("publish"):
            org = publish_house(org)
            message = f"{org.name} published to the Almanach."
        else:
            org = unpublish_house(org)
            message = f"{org.name} pulled back to draft."
        return ActionResult(success=True, message=message, data={"org_id": org.pk})


# ---------------------------------------------------------------------------
# #4239: every family, every person. Thirteen more verbs over the services in
# ``world.societies.houses.almanach`` (people, families, holders) and the turf
# authoring in ``world.societies.turf_services`` / ``crew_slots``. Same shape
# as the ten above: plain-int kwargs, StaffOnlyPrerequisite, refusals from
# ``user_message``, ids in ``data``.
# ---------------------------------------------------------------------------

_NO_SUCH_PERSON = "No such person."
_PC_LOCKED_MESSAGE = "A player character's name, tier and death are recorded from play, not here."
_NO_SUCH_FAMILY = "No such family."
_NO_SUCH_TITLE = "No such title."


def _int_or_none(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _person(kwargs: dict[str, Any], key: str = "node_id"):
    from world.roster.models import Kinsperson  # noqa: PLC0415

    return Kinsperson.objects.filter(pk=kwargs.get(key)).first()


def _refusal(exc: Exception) -> ActionResult:
    return ActionResult(success=False, message=exc.user_message)


@dataclass
class AlmanachCreateFamilyAction(_AlmanachAction):
    """Create Family. Kwargs: ``kind_id``, ``name``, ``realm_id``; optional
    ``template_id``, ``holding`` (create/vacant/none), ``title_tier``,
    ``title_name``, ``parent_title_id``, ``holder_id``, ``home_domain_id``."""

    key: str = "almanach_create_family"
    name: str = "Create Family"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.realms.models import Realm  # noqa: PLC0415
        from world.roster.models import FamilyKind  # noqa: PLC0415
        from world.societies.houses.almanach import create_family  # noqa: PLC0415
        from world.societies.houses.constants import HoldingChoice  # noqa: PLC0415
        from world.societies.houses.models import Domain, HouseTemplate, Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        kind = FamilyKind.objects.filter(pk=kwargs.get("kind_id")).first()
        if kind is None:
            return ActionResult(success=False, message="Pick a family type.")
        realm = Realm.objects.filter(pk=kwargs.get("realm_id")).first()
        template = HouseTemplate.objects.filter(pk=_int_or_none(kwargs.get("template_id"))).first()
        parent_title = Title.objects.filter(pk=_int_or_none(kwargs.get("parent_title_id"))).first()
        holder = _person(kwargs, "holder_id") if kwargs.get("holder_id") else None
        home_domain = Domain.objects.filter(pk=_int_or_none(kwargs.get("home_domain_id"))).first()
        holding = kwargs.get("holding") or HoldingChoice.NONE
        if holding not in HoldingChoice.values:
            return ActionResult(success=False, message="Holding is create, vacant or none.")
        try:
            made = create_family(
                kind=kind,
                name=str(kwargs.get("name") or ""),
                realm=realm,
                created_by=actor.account,
                template=template,
                holding=holding,
                title_tier=kwargs.get("title_tier") or None,
                title_name=kwargs.get("title_name") or None,
                parent_title=parent_title,
                holder=holder,
                home_domain=home_domain,
            )
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{made.family.name} is on record.",
            data={
                "family_id": made.family.pk,
                "org_id": made.organization.pk if made.organization else None,
                "title_id": made.title.pk if made.title else None,
            },
        )


@dataclass
class AlmanachFoundOrganizationAction(_AlmanachAction):
    """Create organization for a family that has people. Kwargs: ``family_id``, ``template_id``."""

    key: str = "almanach_found_organization"
    name: str = "Create Organization"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.roster.models import Family  # noqa: PLC0415
        from world.societies.houses.almanach import found_organization  # noqa: PLC0415
        from world.societies.houses.models import HouseTemplate  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        family = Family.objects.filter(pk=kwargs.get("family_id")).first()
        if family is None:
            return ActionResult(success=False, message=_NO_SUCH_FAMILY)
        template = HouseTemplate.objects.filter(pk=kwargs.get("template_id")).first()
        if template is None:
            return ActionResult(success=False, message="Pick a family type.")
        try:
            org = found_organization(family=family, template=template, created_by=actor.account)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{org.name} organization created.",
            data={"org_id": org.pk, "family_id": family.pk},
        )


@dataclass
class AlmanachCreateKinAction(_AlmanachAction):
    """Create Kin. Kwargs: ``family_id``, ``name``; optional ``tier``, ``gender_id``, ``age``."""

    key: str = "almanach_create_kin"
    name: str = "Create Kin"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.character_sheets.models import Gender  # noqa: PLC0415
        from world.roster.constants import DefinitionTier  # noqa: PLC0415
        from world.roster.models import Family  # noqa: PLC0415
        from world.societies.houses.almanach import create_kin  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        family = Family.objects.filter(pk=kwargs.get("family_id")).first()
        if family is None:
            return ActionResult(success=False, message=_NO_SUCH_FAMILY)
        gender = Gender.objects.filter(pk=_int_or_none(kwargs.get("gender_id"))).first()
        try:
            node = create_kin(
                family=family,
                name=str(kwargs.get("name") or ""),
                tier=kwargs.get("tier") or DefinitionTier.NAME_ONLY,
                gender=gender,
                age=_int_or_none(kwargs.get("age")),
                created_by=actor.account,
            )
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{node.name or 'An unnamed person'} is on record.",
            data={"kinsperson_id": node.pk, "family_id": family.pk},
        )


@dataclass
class AlmanachLinkKinAction(_AlmanachAction):
    """Link kin. Kwargs: ``node_id``, ``other_id``, ``link`` (parent/child/spouse);
    optional ``union_kind_id``, ``is_public_record``."""

    key: str = "almanach_link_kin"
    name: str = "Link Kin"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.roster.models import ParentageEdge, UnionKind  # noqa: PLC0415
        from world.societies.houses.almanach import link_kin  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        node = _person(kwargs)
        other = _person(kwargs, "other_id")
        if node is None or other is None:
            return ActionResult(success=False, message=_NO_SUCH_PERSON)
        union_kind = UnionKind.objects.filter(pk=_int_or_none(kwargs.get("union_kind_id"))).first()
        try:
            made = link_kin(
                node=node,
                other=other,
                link=str(kwargs.get("link") or ""),
                union_kind=union_kind,
                is_public_record=_bool(kwargs.get("is_public_record"), True),
            )
        except HousesServiceError as exc:
            return _refusal(exc)
        key = "edge_id" if isinstance(made, ParentageEdge) else "union_id"
        return ActionResult(
            success=True,
            message=f"{node.name} and {other.name} are linked.",
            data={key: made.pk, "kinsperson_id": node.pk, "other_id": other.pk},
        )


@dataclass
class AlmanachCorrectKinAction(_AlmanachAction):
    """Replace a wrong parentage edge. Kwargs: ``edge_id``, ``new_parent_id``."""

    key: str = "almanach_correct_kin"
    name: str = "Correct Kin"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.roster.models import ParentageEdge  # noqa: PLC0415
        from world.societies.houses.almanach import correct_parentage  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        edge = ParentageEdge.objects.filter(pk=kwargs.get("edge_id")).first()
        if edge is None:
            return ActionResult(success=False, message="No such link.")
        new_parent = _person(kwargs, "new_parent_id")
        if new_parent is None:
            return ActionResult(success=False, message=_NO_SUCH_PERSON)
        try:
            fixed = correct_parentage(edge=edge, new_parent=new_parent)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message="Corrected.",
            data={"edge_id": fixed.pk, "kinsperson_id": fixed.child_id},
        )


@dataclass
class AlmanachSetStatusAction(_AlmanachAction):
    """Status Alive / RIP / Missing. Kwargs: ``node_id``, ``status``; optional
    ``record_accurate``, ``obituary``."""

    key: str = "almanach_set_status"
    name: str = "Set Status"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.almanach import set_life_status  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        node = _person(kwargs)
        if node is None:
            return ActionResult(success=False, message=_NO_SUCH_PERSON)
        try:
            set_life_status(
                node=node,
                status=str(kwargs.get("status") or ""),
                record_accurate=_bool(kwargs.get("record_accurate"), True),
                obituary=str(kwargs.get("obituary") or ""),
            )
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True, message="Status recorded.", data={"kinsperson_id": node.pk}
        )


@dataclass
class AlmanachPromoteKinAction(_AlmanachAction):
    """Raise a person's NPC tier. Kwargs: ``node_id``, ``tier``."""

    key: str = "almanach_promote_kin"
    name: str = "Promote Kin"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.almanach import promote_kin  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        node = _person(kwargs)
        if node is None:
            return ActionResult(success=False, message=_NO_SUCH_PERSON)
        account = actor.account
        if account is None:
            return ActionResult(success=False, message="No account to mint for.")
        try:
            promote_kin(node=node, tier=str(kwargs.get("tier") or ""), gm_account=account)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{node.name} is {node.get_definition_tier_display()}.",
            data={"kinsperson_id": node.pk, "sheet_id": node.sheet_id},
        )


@dataclass
class AlmanachSetAppableAction(_AlmanachAction):
    """Appable No / Yes with constraints. Kwargs: ``node_id``, ``appable``; optional
    ``age_min``, ``age_max``, ``allowed_gender_ids`` (list), ``name_locked``."""

    key: str = "almanach_set_appable"
    name: str = "Set Appable"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.character_sheets.models import Gender  # noqa: PLC0415
        from world.societies.houses.almanach import set_appable  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        node = _person(kwargs)
        if node is None:
            return ActionResult(success=False, message=_NO_SUCH_PERSON)
        gender_ids = [
            g for g in (_int_or_none(v) for v in kwargs.get("allowed_gender_ids") or ()) if g
        ]
        try:
            set_appable(
                node=node,
                appable=_bool(kwargs.get("appable"), False),
                age_min=_int_or_none(kwargs.get("age_min")),
                age_max=_int_or_none(kwargs.get("age_max")),
                allowed_genders=list(Gender.objects.filter(pk__in=gender_ids)),
                name_locked=_bool(kwargs.get("name_locked"), False),
            )
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message="Open for claiming." if node.is_appable else "Closed.",
            data={"kinsperson_id": node.pk},
        )


@dataclass
class AlmanachAttachSheetAction(_AlmanachAction):
    """Link sheet. Kwargs: ``node_id``, ``sheet_id``."""

    key: str = "almanach_attach_sheet"
    name: str = "Link Sheet"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.societies.houses.almanach import attach_sheet  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        node = _person(kwargs)
        if node is None:
            return ActionResult(success=False, message=_NO_SUCH_PERSON)
        sheet = CharacterSheet.objects.filter(pk=kwargs.get("sheet_id")).first()
        if sheet is None:
            return ActionResult(success=False, message="No such sheet.")
        try:
            attach_sheet(node=node, sheet=sheet)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message="Sheet linked.",
            data={"kinsperson_id": node.pk, "sheet_id": sheet.pk},
        )


@dataclass
class AlmanachSetHolderAction(_AlmanachAction):
    """Who holds a title in person. Kwargs: ``title_id``, ``node_id``."""

    key: str = "almanach_set_holder"
    name: str = "Set Holder"
    icon: str = "crown"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.societies.houses.almanach import set_personal_holder  # noqa: PLC0415
        from world.societies.houses.models import Title  # noqa: PLC0415
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        title = Title.objects.filter(pk=kwargs.get("title_id")).first()
        if title is None:
            return ActionResult(success=False, message=_NO_SUCH_TITLE)
        node = _person(kwargs)
        if node is None:
            return ActionResult(success=False, message=_NO_SUCH_PERSON)
        try:
            set_personal_holder(title=title, node=node)
        except HousesServiceError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{node.name} holds {title.name}.",
            data={"title_id": title.pk, "kinsperson_id": node.pk},
        )


@dataclass
class AlmanachClaimWardAction(_AlmanachAction):
    """Claim ward. Kwargs: ``organization_id``, ``area_id``."""

    key: str = "almanach_claim_ward"
    name: str = "Claim Ward"
    icon: str = "map"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.areas.models import Area  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415
        from world.societies.turf_services import TurfAuthoringError, claim_ward  # noqa: PLC0415

        org = Organization.objects.filter(pk=kwargs.get("organization_id")).first()
        if org is None:
            return ActionResult(success=False, message="No such organization.")
        area = Area.objects.filter(pk=kwargs.get("area_id")).first()
        if area is None:
            return ActionResult(success=False, message="No such area.")
        try:
            turf = claim_ward(organization=org, area=area)
        except TurfAuthoringError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{org.name} holds {area.name}.",
            data={"turf_id": turf.pk, "organization_id": org.pk, "area_id": area.pk},
        )


@dataclass
class AlmanachAddGangAction(_AlmanachAction):
    """Add gang. Kwargs: ``family_org_id``, ``name``, ``neighborhood_area_id``."""

    key: str = "almanach_add_gang"
    name: str = "Add Gang"
    icon: str = "map"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.areas.models import Area  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415
        from world.societies.turf_services import TurfAuthoringError, add_gang  # noqa: PLC0415

        family_org = Organization.objects.filter(pk=kwargs.get("family_org_id")).first()
        if family_org is None:
            return ActionResult(success=False, message="No such organization.")
        neighborhood = Area.objects.filter(pk=kwargs.get("neighborhood_area_id")).first()
        if neighborhood is None:
            return ActionResult(success=False, message="No such area.")
        try:
            gang = add_gang(
                family_org=family_org, name=str(kwargs.get("name") or ""), neighborhood=neighborhood
            )
        except TurfAuthoringError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{gang.name} runs {neighborhood.name}.",
            data={"org_id": gang.pk, "family_org_id": family_org.pk, "area_id": neighborhood.pk},
        )


@dataclass
class AlmanachOpenCrewSlotAction(_AlmanachAction):
    """Open crew slot. Kwargs: ``gang_id``, ``name``, ``room_ids`` (list)."""

    key: str = "almanach_open_crew_slot"
    name: str = "Open Crew Slot"
    icon: str = "map"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.societies.crew_slots import CrewSlotError, open_crew_slot  # noqa: PLC0415
        from world.societies.models import Organization  # noqa: PLC0415

        gang = Organization.objects.filter(pk=kwargs.get("gang_id")).first()
        if gang is None:
            return ActionResult(success=False, message="No such organization.")
        room_ids = [r for r in (_int_or_none(v) for v in kwargs.get("room_ids") or ()) if r]
        rooms = list(RoomProfile.objects.filter(pk__in=room_ids))
        try:
            slot = open_crew_slot(gang=gang, name=str(kwargs.get("name") or ""), rooms=rooms)
        except CrewSlotError as exc:
            return _refusal(exc)
        return ActionResult(
            success=True,
            message=f"{slot.name} is open.",
            data={"crew_slot_id": slot.pk, "gang_id": gang.pk},
        )


@dataclass
class AlmanachEditPersonAction(_AlmanachAction):
    """Save a person's plain fields from their own page: ``node_id`` plus any of
    ``name``, ``gender_id``, ``age`` (an absent kwarg leaves the field alone).
    A player character's name is never edited from here."""

    key: str = "almanach_edit_person"
    name: str = "Edit Person"
    icon: str = "family"

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.roster.constants import DefinitionTier  # noqa: PLC0415

        node = _person(kwargs)
        if node is None:
            return ActionResult(success=False, message=_NO_SUCH_PERSON)
        if node.definition_tier == DefinitionTier.PC and "name" in kwargs:  # noqa: STRING_LITERAL
            return ActionResult(success=False, message=_PC_LOCKED_MESSAGE)
        prepared = _prepare_existing_kin_fields(node, kwargs)
        if isinstance(prepared, ActionResult):
            return prepared
        gender, age = prepared
        allowed = {k: v for k, v in kwargs.items() if k in ("name", "gender_id", "age")}
        _apply_existing_kin_fields(node, allowed, gender, age)
        return ActionResult(success=True, message="Saved.", data={"kinsperson_id": node.pk})


@dataclass
class AlmanachLayOutAction(_AlmanachAction):
    """Lay out a realm from a typed layout (#4983 slice 2, #4986).

    Kwargs: ``realm_id``, ``layout`` (the text, see ``houses.layout``), ``commit``
    (false previews: the same walk, nothing written). ``data`` carries the report.
    """

    key: str = "almanach_lay_out"
    name: str = "Lay Out Realm"
    icon: str = "map"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.realms.models import Realm  # noqa: PLC0415
        from world.societies.houses.layout import (  # noqa: PLC0415
            LayoutError,
            lay_out_realm,
            parse_layout,
            preview_layout,
        )
        from world.societies.houses.services import HousesServiceError  # noqa: PLC0415

        realm = Realm.objects.filter(pk=kwargs.get("realm_id")).first()
        if realm is None:
            return ActionResult(success=False, message="No such realm.")
        try:
            layout = parse_layout(str(kwargs.get("layout") or ""))
        except LayoutError as exc:
            return ActionResult(success=False, message=str(exc))
        if not layout.kingdoms:
            return ActionResult(success=False, message="The layout names no kingdom.")
        commit = truthy_kwarg(kwargs.get("commit"))
        try:
            report = lay_out_realm(realm, layout) if commit else preview_layout(realm, layout)
        except HousesServiceError as exc:
            return _refusal(exc)
        kingdoms = len(report.kingdoms)
        planted = sum(sum(k.planted.values()) for k in report.kingdoms if not k.refusals)
        refused = sum(1 for k in report.kingdoms if k.refusals)
        if commit:
            message = f"Laid out {kingdoms} kingdom(s): {planted} rung(s) planted."
        else:
            message = f"Previewed {kingdoms} kingdom(s): {planted} rung(s) would be planted."
        if refused:
            message += f" {refused} refused; see the report."
        return ActionResult(success=True, message=message, data=report.as_data())

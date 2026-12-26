"""In-play domain management actions (#2239) — the surface the deterministic
domain-growth machinery never had.

``add_holding`` / ``start_domain_improvement`` were callable only from CG and seeds;
these Actions make them reachable in play, gated on ``can_administer_domain`` (an org
leader OR the ``domain-steward`` office holder). The office lifecycle verbs
(``appoint``/``vacate``) are leadership-only — appointing a steward is a rank act.
All four are thin over the existing, correct services (wiring, not new logic).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.state_refusals import cannot_now
from actions.errors import RefusalReason
from actions.inputs.kinds import InputKind, Number, Record, Target, Text
from actions.inputs.shapes import FaceScope, KnownFace, NamedRow, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, TargetType
from world.societies.houses.models import Domain, DomainHolding, HoldingKind
from world.traits.models import Trait

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

_MSG_NO_ACTIVE_CHARACTER = "No active character."
_MSG_NO_DOMAIN = "No such domain."
_MSG_NOT_AUTHORIZED = "Only the house leader or the domain steward can run this domain."
_MSG_NOT_LEADER = "Only a house leader may appoint or vacate an office."
_MSG_NO_UNIT = "No such military unit."
_MSG_NO_ORG = "No such organization."
_MSG_NO_MATERIAL_CATEGORY = "No such material category."


def _resolve_active_persona(actor: ObjectDB) -> Any:
    """Return the actor's active persona, or ``None`` if unavailable."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None
    try:
        return active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        return None


def _administrable_domains(actor: ObjectDB) -> list[Domain]:
    """Every domain the actor's active persona may run in play."""
    from world.societies.houses.services import can_administer_domain  # noqa: PLC0415

    persona = _resolve_active_persona(actor)
    if persona is None:
        return []
    return [
        each
        for each in Domain.objects.select_related("owner_org").all()
        if can_administer_domain(persona, each)
    ]


@dataclass(frozen=True)
class AdministeredDomain(Shape):
    """A domain the actor's active persona may run, by its name.

    The value is the ``Domain``. The web sends its number under ``<name>_id``.
    """

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, Domain) and any(
            each.pk == value.pk for each in _administrable_domains(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return best_named(text, _administrable_domains(actor), lambda each: [each.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return _administrable_domains(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        domain_id = id_kwarg(raw_id)
        return next((each for each in _administrable_domains(actor) if each.pk == domain_id), None)


@dataclass(frozen=True)
class SoleDomain(AdministeredDomain):
    """The one domain she runs: left out of the line, an input is read from this, and with
    none or several to choose from nothing is offered."""

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        domains = _administrable_domains(actor)
        return domains if len(domains) == 1 else []

    def empty_reason(self, actor: ObjectDB, bound: dict[str, Any]) -> RefusalReason | None:
        return None if _administrable_domains(actor) else RefusalReason.NO_DOMAIN


@dataclass(frozen=True)
class HoldingOfDomain(Shape):
    """A holding of the domain named before it, by its name or number."""

    @property
    def reads(self) -> tuple[str, ...]:
        return ("domain",)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        domain = bound.get("domain")
        return (
            isinstance(value, DomainHolding) and domain is not None and value.domain_id == domain.pk
        )

    def _holdings(self, bound: dict[str, Any]) -> list[DomainHolding]:
        domain = bound.get("domain")
        return [] if domain is None else list(DomainHolding.objects.filter(domain=domain))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        holdings = self._holdings(bound)
        if typed.isascii() and typed.isdigit():
            by_number = [each for each in holdings if each.pk == int(typed)]
            if by_number:
                return by_number
        return best_named(text, holdings, lambda each: [each.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._holdings(bound)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return DomainHolding.objects.filter(pk=id_kwarg(raw_id)).first()


def _every_holding_kind(actor: ObjectDB) -> Any:
    del actor
    return HoldingKind.objects.all()


def _every_trait(actor: ObjectDB) -> Any:
    del actor
    return Trait.objects.all()


def _every_domain(actor: ObjectDB) -> Any:
    del actor
    return Domain.objects.select_related("owner_org").all()


_MY_DOMAIN = Target(AdministeredDomain(), default=SoleDomain())


def _resolve_domain(domain_id: Any) -> Any:
    """Resolve a ``Domain`` from an int pk (REST) or pass an instance through."""
    from world.societies.houses.models import Domain  # noqa: PLC0415

    if isinstance(domain_id, Domain):
        return domain_id
    return Domain.objects.filter(pk=domain_id).select_related("owner_org").first()


def _resolve_unit(unit_id: Any) -> Any:
    """Resolve a ``MilitaryUnit`` from an int pk (REST) or pass an instance through."""
    from world.military.models import MilitaryUnit  # noqa: PLC0415

    if isinstance(unit_id, MilitaryUnit):
        return unit_id
    return MilitaryUnit.objects.filter(pk=unit_id).first()


@dataclass
class AddDomainHoldingAction(Action):
    """Attach a working holding to a domain in play (#2239).

    Thin over ``houses.services.add_holding`` — resolves the domain + holding kind,
    gates on ``can_administer_domain``, and materializes the ``OrgIncomeStream``-backed
    holding through the untouched currency pipeline.
    """

    key: str = "add_domain_holding"
    name: str = "Add Domain Holding"
    icon: str = "landmark"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    # The site of a holding (``room_id``, ``building_id``, ``field_id``) is read from the
    # web's ids below; a line typed on telnet names none.
    inputs: ClassVar[dict[str, InputKind]] = {
        "domain": _MY_DOMAIN,
        "kind": Record(NamedRow(HoldingKind, _every_holding_kind)),
        "name": Text(optional=True),
    }

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.societies.houses.services import (  # noqa: PLC0415
            HousesServiceError,
            add_holding,
            can_administer_domain,
            resolve_holding_site,
        )

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        domain = kwargs["domain"]
        if not can_administer_domain(persona, domain):
            return ActionResult(success=False, message=_MSG_NOT_AUTHORIZED)
        kind = kwargs["kind"]

        # The site (#4060): a LAND kind needs ``room_id``, a farm ``field_id``, a
        # BUILDING kind ``building_id``; the service says what is missing.
        try:
            holding = add_holding(
                domain=domain,
                kind=kind,
                name=kwargs.get("name") or "",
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
            message=f"{domain.name} gains a new holding: {holding.name}.",
            data={"holding_id": holding.pk},
        )


@dataclass
class StartDomainImprovementAction(Action):
    """Commission a domain improvement in play (#2239).

    Thin over ``houses.services.start_domain_improvement`` — creates the funding
    Project + details row; the actor's active persona owns the project. Gated on
    ``can_administer_domain``.
    """

    key: str = "start_domain_improvement"
    name: str = "Start Domain Improvement"
    icon: str = "trending-up"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "domain": _MY_DOMAIN,
        "holding": Record(HoldingOfDomain(), optional=True),
        "cost": Number(minimum=0),
        "gross": Number(minimum=0, optional=True),
        "prosperity": Number(minimum=0, optional=True),
    }

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.societies.houses.services import (  # noqa: PLC0415
            HousesServiceError,
            can_administer_domain,
            start_domain_improvement,
        )

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        domain = kwargs["domain"]
        if not can_administer_domain(persona, domain):
            return ActionResult(success=False, message=_MSG_NOT_AUTHORIZED)

        try:
            project = start_domain_improvement(
                domain=domain,
                persona=persona,
                cost=int(kwargs["cost"]),
                gross_increase=int(kwargs.get("gross") or 0),
                prosperity_increase=int(kwargs.get("prosperity") or 0),
                holding=kwargs.get("holding"),
            )
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"An improvement project for {domain.name} begins.",
            data={"project_id": project.pk},
        )


@dataclass
class AppointDomainOfficeAction(Action):
    """Appoint a member to a house's domain-steward office (#2239).

    Leadership-only — installing a steward is a rank act, not a delegated one, so
    this gates on ``is_org_leader`` rather than ``can_administer_domain`` (an office
    holder can't name their own successor). Thin over ``office_services.appoint_office``.
    """

    key: str = "appoint_domain_office"
    name: str = "Appoint Domain Steward"
    icon: str = "user-check"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    # An office is given to somebody named from anywhere, under the face named.
    inputs: ClassVar[dict[str, InputKind]] = {
        "domain": _MY_DOMAIN,
        "holder": Target(KnownFace(FaceScope.ANYWHERE)),
        "title": Text(optional=True),
        "check": Record(NamedRow(Trait, _every_trait), optional=True),
    }

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.societies.houses.constants import DOMAIN_STEWARD_OFFICE  # noqa: PLC0415
        from world.societies.houses.services import is_org_leader  # noqa: PLC0415
        from world.societies.office_services import appoint_office  # noqa: PLC0415

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        org = kwargs["domain"].owner_org
        if not is_org_leader(persona, org):
            return ActionResult(success=False, message=_MSG_NOT_LEADER)
        holder = kwargs["holder"].persona

        office = appoint_office(
            organization=org,
            slug=DOMAIN_STEWARD_OFFICE,
            holder=holder,
            title=kwargs.get("title") or "",
            feeds_check=kwargs.get("check"),
        )
        return ActionResult(
            success=True,
            message=f"{holder.name} is appointed {office.title or office.slug}.",
            data={"office_id": office.pk},
        )


@dataclass
class VacateDomainOfficeAction(Action):
    """Clear a house's domain-steward office (#2239). Leadership-only."""

    key: str = "vacate_domain_office"
    name: str = "Vacate Domain Steward"
    icon: str = "user-x"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"domain": _MY_DOMAIN}

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.societies.houses.constants import DOMAIN_STEWARD_OFFICE  # noqa: PLC0415
        from world.societies.houses.services import is_org_leader  # noqa: PLC0415
        from world.societies.office_services import vacate_office  # noqa: PLC0415

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        org = kwargs["domain"].owner_org
        if not is_org_leader(persona, org):
            return ActionResult(success=False, message=_MSG_NOT_LEADER)

        vacate_office(organization=org, slug=DOMAIN_STEWARD_OFFICE)
        return ActionResult(success=True, message="The office of domain steward is now empty.")


@dataclass
class AssignGarrisonAction(Action):
    """Post a military unit to garrison a domain (#696 gap 5).

    Thin over ``houses.services.assign_garrison`` - gates on
    ``can_administer_domain``, and the service itself re-checks the unit's
    ``owner_org`` matches the domain's before creating the post. Combat
    semantics for what a garrison contributes are TehomCD's; this only wires
    the domain<->unit link.
    """

    key: str = "assign_garrison"
    name: str = "Assign Garrison"
    icon: str = "shield"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.societies.houses.services import (  # noqa: PLC0415
            HousesServiceError,
            assign_garrison,
            can_administer_domain,
        )

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        domain = _resolve_domain(kwargs.get("domain_id"))
        if domain is None:
            return ActionResult(success=False, message=_MSG_NO_DOMAIN)
        if not can_administer_domain(persona, domain):
            return ActionResult(success=False, message=_MSG_NOT_AUTHORIZED)
        unit = _resolve_unit(kwargs.get("unit_id"))
        if unit is None:
            return ActionResult(success=False, message=_MSG_NO_UNIT)

        try:
            post = assign_garrison(domain=domain, unit=unit)
        except HousesServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"{unit.name} now garrisons {domain.name}.",
            data={"post_id": post.pk},
        )


@dataclass
class RelieveGarrisonAction(Action):
    """Pull a military unit off garrison duty (#696 gap 5).

    Thin over ``houses.services.relieve_garrison`` - gates on
    ``can_administer_domain`` for the domain the unit currently garrisons.
    """

    key: str = "relieve_garrison"
    name: str = "Relieve Garrison"
    icon: str = "shield-off"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.societies.houses.models import DomainGarrisonPost  # noqa: PLC0415
        from world.societies.houses.services import (  # noqa: PLC0415
            can_administer_domain,
            relieve_garrison,
        )

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        unit = _resolve_unit(kwargs.get("unit_id"))
        if unit is None:
            return ActionResult(success=False, message=_MSG_NO_UNIT)
        post = DomainGarrisonPost.objects.filter(unit=unit).select_related("domain").first()
        if post is None:
            return ActionResult(success=False, message="That unit isn't garrisoning anywhere.")
        if not can_administer_domain(persona, post.domain):
            return ActionResult(success=False, message=_MSG_NOT_AUTHORIZED)

        domain_name = post.domain.name
        relieve_garrison(unit=unit)
        return ActionResult(
            success=True,
            message=f"{unit.name} is relieved from garrisoning {domain_name}.",
        )


@dataclass
class TransferFoodAction(Action):
    """Transfer food between domains (#2219).

    Gated on ``can_administer_domain`` for the source domain. Thin over
    ``transfer_food()`` — resolves source + target domains from pks
    (REST-safe), checks authorization, delegates to the service.
    """

    key: str = "transfer_food"
    name: str = "Transfer Food"
    icon: str = "arrow-left-right"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    # The food goes to any domain, so the destination is found among all of them.
    inputs: ClassVar[dict[str, InputKind]] = {
        "source": _MY_DOMAIN,
        "destination": Record(NamedRow(Domain, _every_domain)),
        "amount": Number(minimum=1),
    }

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.agriculture.services import transfer_food  # noqa: PLC0415
        from world.societies.houses.services import can_administer_domain  # noqa: PLC0415

        persona = _resolve_active_persona(actor)
        source = kwargs["source"]
        target = kwargs["destination"]
        amount = int(kwargs["amount"])

        error = self._validate(persona, source, amount, can_administer_domain)
        if error is not None:
            return error

        try:
            result = transfer_food(
                source_domain=source,
                target_domain=target,
                amount=amount,
                acting_persona=persona,
                character=actor,
            )
        except ValueError as exc:
            return ActionResult(success=False, message=str(exc))

        if result.cancelled:
            return ActionResult(
                success=False,
                message="The transfer was stopped. The food is still in the granary.",
                data={"cancelled": True},
            )

        msg = f"Transferred {result.landed} food from {source.name} to {target.name}."
        if result.overflow > 0:
            msg += f" ({result.overflow} lost because the granary is full)."

        return ActionResult(
            success=True,
            message=msg,
            data={
                "amount": result.amount,
                "landed": result.landed,
                "overflow": result.overflow,
            },
        )

    @staticmethod
    def _validate(persona, source, amount, can_administer_fn) -> ActionResult | None:
        """Return a failure ActionResult if preconditions are unmet, else None."""
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        if not can_administer_fn(persona, source):
            return ActionResult(success=False, message=_MSG_NOT_AUTHORIZED)
        if amount <= 0:
            return ActionResult(success=False, message="Amount must be positive.")
        return None


def _resolve_org(organization_id: Any) -> Any:
    """Resolve an ``Organization`` from an int pk (REST) or pass an instance through."""
    from world.societies.models import Organization  # noqa: PLC0415

    if isinstance(organization_id, Organization):
        return organization_id
    return Organization.objects.filter(pk=organization_id).first()


def _resolve_material_category(material_category_id: Any) -> Any:
    """Resolve a ``MaterialCategory`` from an int pk (REST) or pass an instance through."""
    from world.items.models import MaterialCategory  # noqa: PLC0415

    if isinstance(material_category_id, MaterialCategory):
        return material_category_id
    return MaterialCategory.objects.filter(pk=material_category_id).first()


@dataclass
class GrantMaterialAction(Action):
    """Grant house material stock to one chosen member (#696 gap 6).

    The steward's discretionary sibling of the automatic materials allowance -
    thin over ``items.services.org_materials.grant_material_stock`` (which gates on
    ``can_steward_org`` and re-checks the recipient's active membership). Kwargs:
    ``organization_id``, ``material_category_id``, ``amount``, ``recipient_sheet_id``.
    Copies the shape of the shipped personal ``sell_materials`` action (#2540 slice 2).
    """

    key: str = "grant_materials"
    name: str = "Grant Materials"
    icon: str = "hand-heart"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.items.exceptions import ItemError  # noqa: PLC0415
        from world.items.services.org_materials import grant_material_stock  # noqa: PLC0415

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        organization = _resolve_org(kwargs.get("organization_id"))
        if organization is None:
            return ActionResult(success=False, message=_MSG_NO_ORG)
        category = _resolve_material_category(kwargs.get("material_category_id"))
        if category is None:
            return ActionResult(success=False, message=_MSG_NO_MATERIAL_CATEGORY)
        amount = kwargs.get("amount")
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            return ActionResult(success=False, message="Grant how much?")
        recipient = CharacterSheet.objects.filter(pk=kwargs.get("recipient_sheet_id")).first()
        if recipient is None:
            return ActionResult(success=False, message="No such character to grant to.")
        try:
            entry = grant_material_stock(
                organization=organization,
                material_category=category,
                value=amount,
                to_sheet=recipient,
                granted_by=persona,
            )
        except ItemError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You grant {amount} worth of {category.name} from the house stock.",
            data={"ledger_entry_id": entry.pk},
        )


@dataclass
class SetAskingPriceAction(Action):
    """Set the house's asking price for a material category (#696 gap 6).

    Thin over ``items.services.org_materials.set_asking_price`` (which gates on
    ``can_steward_org`` and bounds the pct) - the rate the auto-sell liquidates
    that category's excess at; 0 means never sell. Kwargs: ``organization_id``,
    ``material_category_id``, ``pct``.
    """

    key: str = "set_asking_price"
    name: str = "Set Asking Price"
    icon: str = "badge-percent"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.items.exceptions import ItemError  # noqa: PLC0415
        from world.items.services.org_materials import set_asking_price  # noqa: PLC0415

        persona = _resolve_active_persona(actor)
        if persona is None:
            return ActionResult(success=False, message=_MSG_NO_ACTIVE_CHARACTER)
        organization = _resolve_org(kwargs.get("organization_id"))
        if organization is None:
            return ActionResult(success=False, message=_MSG_NO_ORG)
        category = _resolve_material_category(kwargs.get("material_category_id"))
        if category is None:
            return ActionResult(success=False, message=_MSG_NO_MATERIAL_CATEGORY)
        pct = kwargs.get("pct")
        if not isinstance(pct, int) or isinstance(pct, bool):
            return ActionResult(success=False, message="Set the price to what percent?")
        try:
            stock = set_asking_price(
                organization=organization,
                material_category=category,
                pct=pct,
                by=persona,
            )
        except ItemError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=(
                f"The house's asking price for {category.name} is now {stock.asking_price_pct}%."
            ),
            data={"stock_id": stock.pk},
        )


@dataclass
class ListDomainsAction(Action):
    """The domains the actor's active persona runs, with how each is faring (#2239)."""

    key: str = "list_domains"
    name: str = "List Domains"
    icon: str = "list"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        domains = _administrable_domains(actor)
        if not domains:
            return cannot_now(RefusalReason.NO_DOMAIN)
        lines = ["Domains you run:"]
        lines.extend(
            f"  {d.name}  [prosperity {d.prosperity} / unrest {d.unrest} / pop {d.population}]"
            for d in domains
        )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ShowDomainOfficesAction(Action):
    """The offices of the house that owns a domain, and who holds each (#2239)."""

    key: str = "show_domain_offices"
    name: str = "Domain Offices"
    icon: str = "list"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"domain": _MY_DOMAIN}

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.societies.models import OrganizationOffice  # noqa: PLC0415

        org = kwargs["domain"].owner_org
        offices = OrganizationOffice.objects.filter(organization=org).select_related("holder")
        # The house by name: ``str(org)`` reads "House Westrock (Society 2)" (#3657 tranche 15).
        if not offices:
            return ActionResult(success=True, message=f"{org.name} has no offices.")
        lines = [f"Offices of {org.name}:"]
        for office in offices:
            holder = office.holder.name if office.holder else "vacant"
            lines.append(f"  {office.title or office.slug}: {holder}")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ShowDomainStatureAction(Action):
    """The stature panel of the house that owns a domain (#3091): what the org page shows."""

    key: str = "show_domain_stature"
    name: str = "Domain Stature"
    icon: str = "list"
    category: str = "domains"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"domain": _MY_DOMAIN}

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        org = kwargs["domain"].owner_org
        try:
            stature = org.stature
        except ObjectDoesNotExist:
            return ActionResult(success=True, message=f"{org.name} has no stature yet.")
        band = stature.band
        lines = [f"Stature of {org.name}:"]
        if band is not None and band.headline_template:
            lines.append(f"  {band.headline_template.replace('{org}', org.name)}")
        if band is not None:
            trend = ""
            previous = stature.previous_band
            if previous is not None and previous.rank != band.rank:
                trend = " (rising)" if band.rank < previous.rank else " (falling)"
            lines.append(f"  Held {band.name}{trend}.")
        lines.append(
            f"  The world reckons them at {stature.perceived_total} "
            f"(in truth {stature.true_total})."
        )
        lines.append(
            f"  Renown {stature.renown_strength} / military {stature.military_strength} / "
            f"economy {stature.economic_strength} / allies {stature.allied_strength}"
        )
        if stature.crisis_penalty:
            lines.append(f"  Open troubles drag them by {stature.crisis_penalty}.")
        if stature.realm_rank is not None and stature.realm_cohort_size is not None:
            lines.append(
                f"  Ranked {stature.realm_rank} of {stature.realm_cohort_size} "
                "polities of the realm."
            )
        if stature.prestige_rank is not None:
            lines.append(f"  Prestige rank {stature.prestige_rank} among all companies.")
        return ActionResult(success=True, message="\n".join(lines))

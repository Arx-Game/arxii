"""The actions behind ``gm technique``, the staff technique-authoring workbench (#1496, #5350).

A staffer drafts a technique one step at a time: start a draft, set its fields, add the payload
rows (capability grants, damage, applied conditions, dispels, restrictions), price it and author
it. Each step is an action over the draft services in
``world.magic.services.technique_draft``; ``author`` runs ``AuthorTechniqueAction``. Every one
asks for the Builder permission, as the command's lock does, so reaching an action another way
(the web's dispatch) opens nothing the command did not.

``perform()`` of each action returns the lines the player is told; a ``CommandError`` it raises
is the refusal, kept in the words the command always used.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Number, Record, Text
from actions.inputs.shapes import NamedRow
from actions.models import ConsequencePool
from actions.prerequisites import HoldsPermissionPrerequisite, Prerequisite
from actions.types import ActionContext, ActionResult, TargetType
from commands.exceptions import CommandError
from commands.parsing import parse_choice
from world.conditions.models import CapabilityType, ConditionTemplate, DamageType
from world.magic.models import EffectType, Gift, Restriction
from world.magic.services.technique_draft import (
    add_draft_applied_condition,
    add_draft_capability_grant,
    add_draft_damage_profile,
    add_draft_removed_condition,
    add_draft_restriction,
    discard_draft,
    draft_to_design,
    get_active_draft,
    remove_draft_applied_condition,
    remove_draft_capability_grant,
    remove_draft_damage_profile,
    remove_draft_removed_condition,
    remove_draft_restriction,
    set_draft_fields,
    start_technique_draft,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from django.db.models import Model, QuerySet
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import TechniqueDraft

_BUILDER = "Builder"
_YES = "yes"
_NO = "no"
_NOTHING_TO_SET = "No valid fields found."


def _sheet(actor: ObjectDB) -> CharacterSheet:  # noqa: OBJECTDB_PARAM - the acting character
    return actor.sheet_data


def _draft(actor: ObjectDB) -> TechniqueDraft:  # noqa: OBJECTDB_PARAM - the acting character
    """The actor's active draft, or the refusal that says there is none."""
    from world.magic.exceptions import NoActiveTechniqueDraft  # noqa: PLC0415

    try:
        return get_active_draft(_sheet(actor))
    except NoActiveTechniqueDraft as exc:
        raise CommandError(exc.user_message) from exc


def _whole(value: object, label: str) -> int:
    """``value`` as a whole number, or the refusal naming ``label``."""
    try:
        return int(str(value))
    except (ValueError, TypeError) as exc:
        msg = f"'{label}' must be an integer."
        raise CommandError(msg) from exc


def _decimal(value: object, label: str) -> float:
    """``value`` as a number, or the refusal naming ``label``."""
    try:
        return float(str(value))
    except (ValueError, TypeError) as exc:
        msg = f"'{label}' must be a number."
        raise CommandError(msg) from exc


def _damage_size(value: str) -> int:
    """The value of the damage size named ``value`` (``large``).

    Only the sizes staff may author are accepted: a size above Major is reached through a vow's
    size step, never authored.
    """
    from world.checks.constants import AUTHORABLE_SIZE_CEILING, ModifierSize  # noqa: PLC0415

    sizes = {
        size.label.lower(): size.value for size in ModifierSize if size <= AUTHORABLE_SIZE_CEILING
    }
    return sizes[parse_choice("size", value, list(sizes))]


def _catalog_pools(_actor: ObjectDB) -> QuerySet:  # noqa: OBJECTDB_PARAM - the acting character
    """The consequence pools a technique may use: the magic and the combat catalogs (#1995).

    Both are listed flat, whatever the draft's action category is, because the category may be
    set before or after the pool; ``resolve_cast_action_template`` enforces the match at author
    time.
    """
    from world.magic.services.technique_builder import (  # noqa: PLC0415
        get_combat_offense_catalog,
        get_technique_cast_catalog,
    )

    ids = [
        *get_technique_cast_catalog().values_list("pk", flat=True),
        *get_combat_offense_catalog().values_list("pk", flat=True),
    ]
    return ConsequencePool.objects.filter(pk__in=ids)


def _all_of(model: type[Model]) -> Callable[[ObjectDB], QuerySet]:  # noqa: OBJECTDB_PARAM - the acting character
    """A scope listing every row of ``model``: a catalog staff author from."""

    def scope(_actor: ObjectDB) -> QuerySet:  # noqa: OBJECTDB_PARAM - the acting character
        return model.objects.all()

    return scope


def _named(model: type[Model], scope: Callable[[ObjectDB], QuerySet] | None = None) -> NamedRow:  # noqa: OBJECTDB_PARAM - the acting character
    return NamedRow(model, scope or _all_of(model))


_GIFT = _named(Gift)
_EFFECT_TYPE = _named(EffectType)
_RESTRICTION = Record(_named(Restriction))
_CAPABILITY = Record(_named(CapabilityType))
_DAMAGE_TYPE = Record(_named(DamageType))
_CONDITION_TEMPLATE = Record(_named(ConditionTemplate))
_CATALOG_POOL = _named(ConsequencePool, _catalog_pools)


@dataclass
class TechniqueDraftAction(Action):
    """The base of the workbench actions: a Builder's step on their own technique draft."""

    key: str = ""
    name: str = ""
    icon: str = "scroll"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HoldsPermissionPrerequisite(_BUILDER)]

    def execute(
        self,
        actor: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the acting character
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        try:
            lines = self.perform(actor, **kwargs)
        except CommandError as exc:
            return ActionResult(success=False, message=str(exc))
        return ActionResult(success=True, message="\n".join(lines))

    def perform(
        self,
        actor: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the acting character
        **kwargs: Any,
    ) -> list[str]:
        raise NotImplementedError


@dataclass
class TechniqueDraftStartAction(TechniqueDraftAction):
    """Start a draft, replacing the one the staffer had."""

    key: str = "technique_draft_start"
    name: str = "Start A Technique Draft"
    inputs: ClassVar[dict[str, InputKind]] = {"name": Text()}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        draft = start_technique_draft(_sheet(actor), name=str(kwargs["name"]).strip())
        return [f"Draft started: '{draft.name}'. Use |wgm technique set|n to configure it."]


def _grant_lines(draft: TechniqueDraft) -> list[str]:
    return [
        f"  Grant [{idx}]: {g.capability}  base={g.base_value}  mult={g.intensity_multiplier}"
        for idx, g in enumerate(draft.capability_grants.all().select_related("capability"), 1)
    ]


def _damage_lines(draft: TechniqueDraft) -> list[str]:
    return [
        f"  Damage [{idx}]: {p.damage_type}  size={p.damage_size_label}"
        for idx, p in enumerate(draft.damage_profiles.all().select_related("damage_type"), 1)
    ]


def _condition_lines(draft: TechniqueDraft) -> list[str]:
    lines = []
    for idx, c in enumerate(draft.applied_conditions.all().select_related("condition"), 1):
        duration = f"  duration={c.base_duration_rounds}" if c.base_duration_rounds else ""
        lines.append(f"  Condition [{idx}]: {c.condition}  severity={c.base_severity}{duration}")
    return lines


def _dispel_lines(draft: TechniqueDraft) -> list[str]:
    lines = []
    for idx, d in enumerate(draft.removed_conditions.all().select_related("condition"), 1):
        stacks = "all" if d.remove_all_stacks else "one"
        lines.append(
            f"  Dispel [{idx}]: removes {d.condition}  target={d.target_kind}"
            f"  minsl={d.minimum_success_level}  stacks={stacks}"
        )
    return lines


def _price_line(actor: ObjectDB, draft: TechniqueDraft) -> str:  # noqa: OBJECTDB_PARAM - the acting character
    """The live price line, or the notice that the draft cannot be priced yet."""
    from world.magic.exceptions import TechniqueDraftIncomplete  # noqa: PLC0415
    from world.magic.services.technique_builder import StaffPolicy, enforce_policy  # noqa: PLC0415

    try:
        design = draft_to_design(draft)
        breakdown = enforce_policy(design, StaffPolicy(), _sheet(actor))
    except TechniqueDraftIncomplete:
        return "  |wPrice:|n (incomplete: set all required fields to preview)"
    label = "|gwithin budget|n" if breakdown.within_budget else "|rover budget|n"
    return f"  |wPrice:|n {breakdown.total_cost}/{breakdown.budget} ({label})"


@dataclass
class TechniqueDraftShowAction(TechniqueDraftAction):
    """Show the current draft and its live price."""

    key: str = "technique_draft_show"
    name: str = "Show The Technique Draft"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        draft = _draft(actor)
        tier = str(draft.tier) if draft.tier is not None else "(unset)"
        lines = [
            f"|wTechnique Draft:|n {draft.name or '(unnamed)'}",
            f"  Description : {draft.description or '(none)'}",
            f"  Gift        : {draft.gift or '(unset)'}",
            f"  Effect type : {draft.effect_type or '(unset)'}",
            f"  Category    : {draft.action_category or '(unset)'}",
            f"  Tier        : {tier}",
            f"  Intensity   : {draft.intensity}",
            f"  Control     : {draft.control}",
            f"  Anima cost  : {draft.anima_cost}",
        ]
        restrictions = list(draft.restrictions.all())
        if restrictions:
            lines.append(f"  Restrictions: {', '.join(str(r) for r in restrictions)}")
        lines.extend(_grant_lines(draft))
        lines.extend(_damage_lines(draft))
        lines.extend(_condition_lines(draft))
        lines.extend(_dispel_lines(draft))
        lines.append(_price_line(actor, draft))
        return lines


_WHOLE_FIELDS = ("tier", "intensity", "control", "anima")
# The typed word of each whole-number field, and the draft column it sets.
_WHOLE_COLUMNS = {
    "tier": "tier",
    "intensity": "intensity",
    "control": "control",
    "anima": "anima_cost",
}


@dataclass
class TechniqueDraftSetAction(TechniqueDraftAction):
    """Set one or more fields of the draft."""

    key: str = "technique_draft_set"
    name: str = "Set Technique Draft Fields"
    inputs: ClassVar[dict[str, InputKind]] = {
        "name": Text(optional=True),
        "description": Text(optional=True),
        "gift": Record(_GIFT, optional=True),
        "effect": Record(_EFFECT_TYPE, optional=True),
        "category": Text(optional=True),
        "tier": Text(optional=True),
        "intensity": Text(optional=True),
        "control": Text(optional=True),
        "anima": Text(optional=True),
        "pool": Record(_CATALOG_POOL, optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from actions.constants import ActionCategory  # noqa: PLC0415

        fields: dict[str, Any] = {}
        for word in ("name", "description"):
            if kwargs.get(word) is not None:
                fields[word] = str(kwargs[word]).strip()
        for word, column in (
            ("gift", "gift"),
            ("effect", "effect_type"),
            ("pool", "consequence_pool"),
        ):
            if kwargs.get(word) is not None:
                fields[column] = kwargs[word]
        if kwargs.get("category") is not None:
            fields["action_category"] = parse_choice(
                "category", str(kwargs["category"]), ActionCategory.values
            )
        for word in _WHOLE_FIELDS:
            if kwargs.get(word) is not None:
                fields[_WHOLE_COLUMNS[word]] = _whole(kwargs[word], word)
        if not fields:
            raise CommandError(_NOTHING_TO_SET)
        set_draft_fields(_draft(actor), **fields)
        return [f"Draft updated: {', '.join(sorted(fields))}."]


@dataclass
class TechniqueDraftRestrictAddAction(TechniqueDraftAction):
    """Add a restriction to the draft."""

    key: str = "technique_draft_restrict_add"
    name: str = "Add A Draft Restriction"
    inputs: ClassVar[dict[str, InputKind]] = {"restriction": _RESTRICTION}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        restriction = kwargs["restriction"]
        add_draft_restriction(_draft(actor), restriction)
        return [f"Restriction '{restriction}' added."]


@dataclass
class TechniqueDraftRestrictRemoveAction(TechniqueDraftAction):
    """Remove a restriction from the draft."""

    key: str = "technique_draft_restrict_remove"
    name: str = "Remove A Draft Restriction"
    inputs: ClassVar[dict[str, InputKind]] = {"restriction": _RESTRICTION}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        restriction = kwargs["restriction"]
        remove_draft_restriction(_draft(actor), restriction)
        return [f"Restriction '{restriction}' removed."]


@dataclass
class TechniqueDraftGrantAddAction(TechniqueDraftAction):
    """Add a capability grant to the draft."""

    key: str = "technique_draft_grant_add"
    name: str = "Add A Draft Capability Grant"
    inputs: ClassVar[dict[str, InputKind]] = {
        "capability": _CAPABILITY,
        "base": Text(optional=True),
        "mult": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        draft = _draft(actor)
        base = _whole(kwargs.get("base") or "0", "base")
        mult = _decimal(kwargs.get("mult") or "0", "mult")
        capability = kwargs["capability"]
        row = add_draft_capability_grant(
            draft, capability=capability, base_value=base, intensity_multiplier=mult
        )
        return [f"Capability grant added [#{row.pk}]: {capability}  base={base}  mult={mult}"]


@dataclass
class TechniqueDraftGrantRemoveAction(TechniqueDraftAction):
    """Remove a capability grant row from the draft."""

    key: str = "technique_draft_grant_remove"
    name: str = "Remove A Draft Capability Grant"
    inputs: ClassVar[dict[str, InputKind]] = {"row": Number(minimum=0)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        _draft(actor)
        remove_draft_capability_grant(kwargs["row"])
        return [f"Capability grant #{kwargs['row']} removed."]


@dataclass
class TechniqueDraftDamageAddAction(TechniqueDraftAction):
    """Add a damage profile to the draft."""

    key: str = "technique_draft_damage_add"
    name: str = "Add A Draft Damage Profile"
    inputs: ClassVar[dict[str, InputKind]] = {"type": _DAMAGE_TYPE, "size": Text()}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        draft = _draft(actor)
        damage_type = kwargs["type"]
        size = _damage_size(str(kwargs["size"]))
        row = add_draft_damage_profile(draft, damage_type=damage_type, damage_size=size)
        return [f"Damage profile added [#{row.pk}]: {damage_type}  size={row.damage_size_label}"]


@dataclass
class TechniqueDraftDamageRemoveAction(TechniqueDraftAction):
    """Remove a damage profile row from the draft."""

    key: str = "technique_draft_damage_remove"
    name: str = "Remove A Draft Damage Profile"
    inputs: ClassVar[dict[str, InputKind]] = {"row": Number(minimum=0)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        _draft(actor)
        remove_draft_damage_profile(kwargs["row"])
        return [f"Damage profile #{kwargs['row']} removed."]


@dataclass
class TechniqueDraftConditionAddAction(TechniqueDraftAction):
    """Add an applied condition to the draft."""

    key: str = "technique_draft_condition_add"
    name: str = "Add A Draft Applied Condition"
    inputs: ClassVar[dict[str, InputKind]] = {
        "template": _CONDITION_TEMPLATE,
        "severity": Text(optional=True),
        "duration": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        draft = _draft(actor)
        condition = kwargs["template"]
        severity = _whole(kwargs.get("severity") or "1", "severity")
        duration = _whole(kwargs["duration"], "duration") if kwargs.get("duration") else None
        row = add_draft_applied_condition(
            draft, condition=condition, base_severity=severity, base_duration_rounds=duration
        )
        return [f"Applied condition added [#{row.pk}]: {condition}  severity={severity}"]


@dataclass
class TechniqueDraftConditionRemoveAction(TechniqueDraftAction):
    """Remove an applied condition row from the draft."""

    key: str = "technique_draft_condition_remove"
    name: str = "Remove A Draft Applied Condition"
    inputs: ClassVar[dict[str, InputKind]] = {"row": Number(minimum=0)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        _draft(actor)
        remove_draft_applied_condition(kwargs["row"])
        return [f"Applied condition #{kwargs['row']} removed."]


@dataclass
class TechniqueDraftDispelAddAction(TechniqueDraftAction):
    """Add a dispel row (a condition the technique removes) to the draft (#1585)."""

    key: str = "technique_draft_dispel_add"
    name: str = "Add A Draft Dispel"
    inputs: ClassVar[dict[str, InputKind]] = {
        "template": _CONDITION_TEMPLATE,
        "target": Text(optional=True),
        "minsl": Text(optional=True),
        "allstacks": Text(optional=True),
    }

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415

        draft = _draft(actor)
        targets = {
            "self": ConditionTargetKind.SELF,
            "ally": ConditionTargetKind.ALLY,
            "enemy": ConditionTargetKind.ENEMY,
        }
        target = str(kwargs.get("target") or "self").lower()
        if target not in targets:
            msg = f"Invalid target='{target}' (use self|ally|enemy)."
            raise CommandError(msg)
        minimum = _whole(kwargs.get("minsl") or "1", "minsl")
        stacks = str(kwargs.get("allstacks") or _YES).lower()
        if stacks not in {_YES, _NO}:
            msg = f"Invalid allstacks='{stacks}' (use yes|no)."
            raise CommandError(msg)
        condition = kwargs["template"]
        row = add_draft_removed_condition(
            draft,
            condition=condition,
            target_kind=targets[target],
            minimum_success_level=minimum,
            remove_all_stacks=stacks == _YES,
        )
        return [
            f"Dispel row added [#{row.pk}]: removes {condition}  target={target}"
            f"  minsl={minimum}  allstacks={stacks}"
        ]


@dataclass
class TechniqueDraftDispelRemoveAction(TechniqueDraftAction):
    """Remove a dispel row from the draft."""

    key: str = "technique_draft_dispel_remove"
    name: str = "Remove A Draft Dispel"
    inputs: ClassVar[dict[str, InputKind]] = {"row": Number(minimum=0)}

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        _draft(actor)
        remove_draft_removed_condition(kwargs["row"])
        return [f"Dispel row #{kwargs['row']} removed."]


def _design_of(draft: TechniqueDraft) -> Any:
    from world.magic.exceptions import TechniqueDraftIncomplete  # noqa: PLC0415

    try:
        return draft_to_design(draft)
    except TechniqueDraftIncomplete as exc:
        raise CommandError(exc.user_message) from exc


@dataclass
class TechniqueDraftPriceAction(TechniqueDraftAction):
    """Show a live budget breakdown of the draft, without authoring it."""

    key: str = "technique_draft_price"
    name: str = "Price The Technique Draft"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from world.magic.services.technique_builder import (  # noqa: PLC0415
            StaffPolicy,
            enforce_policy,
        )

        design = _design_of(_draft(actor))
        breakdown = enforce_policy(design, StaffPolicy(), _sheet(actor))
        lines = [f"|wPrice breakdown for '{design.name}' (Tier {design.tier}):|n"]
        lines.extend(f"  {line.label}: {line.power_cost}" for line in breakdown.lines)
        lines.append(f"  Gross: {breakdown.gross_cost}")
        if breakdown.refund:
            lines.append(f"  Restriction refund: -{breakdown.refund}")
        label = "|gwithin budget|n" if breakdown.within_budget else "|rover budget|n"
        lines.append(f"  |wTotal: {breakdown.total_cost}/{breakdown.budget}|n ({label})")
        return lines


@dataclass
class TechniqueDraftAuthorAction(TechniqueDraftAction):
    """Author the draft as a technique by the staff path, and discard the draft on success."""

    key: str = "technique_draft_author"
    name: str = "Author The Technique Draft"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        from actions.definitions.technique_authoring import AuthorTechniqueAction  # noqa: PLC0415

        design = _design_of(_draft(actor))
        result = AuthorTechniqueAction().run(actor=actor, design=design, as_staff=True)
        if not result.success:
            raise CommandError(result.message or "")
        discard_draft(_sheet(actor))
        return [result.message] if result.message else []


@dataclass
class TechniqueDraftDiscardAction(TechniqueDraftAction):
    """Delete the current draft."""

    key: str = "technique_draft_discard"
    name: str = "Discard The Technique Draft"

    def perform(self, actor: ObjectDB | None, **kwargs: Any) -> list[str]:  # noqa: OBJECTDB_PARAM - the acting character
        discard_draft(_sheet(actor))
        return ["Draft discarded."]

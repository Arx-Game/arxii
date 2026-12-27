"""Putting PLACEHOLDER in front of the name of a row nobody has written, and taking it off.

Players must not take a sample gift or mission for finished work, so staff mark it from the
Authoring Workbench. The mark goes into the row's own ``name``, so every page, telnet line and
log shows it. It is not writing the row: ``written_by`` stays empty.

A name can also be a key. ``plan_marks`` leaves a row out, with the reason, when:

- its table is not in ``MARKABLE_TABLES``: only tables checked to be found by id, by slug or
  by what a person types are there. The names of traits, conditions, resonances, species,
  codex entries and the like are stored in mission rules, room triggers, flows and links in
  other rows, and no scan of the code can see that;
- its name is written in the code (``names_in_code``), which covers the seeds, the required
  content and every ``get(name="...")``, or in the list of default rows;
- the code puts its name together from parts (``_COMPOSED_NAMES``);
- it belongs to a player or to a GM's story (``_OWNED_ROWS``);
- the new name is too long for its column, or taken.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from importlib.machinery import SourceFileLoader
from pathlib import Path
import re
from types import CodeType

from django.conf import settings
from django.contrib.admin.models import CHANGE, LogEntry
from django.db import models, transaction
from django.db.models import Q

from core.app_domains import credited_content_models, domain_of
from core.identity_map import CacheGuard
from core_management.content_fixtures import PLACEHOLDER_MARK
from web.admin.change_values import FieldChange, change_record
from web.admin.constants import MarkAction
from web.admin.paste_common import digest_of
from world.items.models import ItemInstance, ItemTemplate
from world.items.services.materialize import sync_item_object_key
from world.seeds.default_rows import default_specs
from world.seeds.default_rows.specs import RowSpec

NAME_FIELD = "name"
NAME_PREFIX = f"{PLACEHOLDER_MARK} "


#: Tables whose rows nothing finds by a name kept in another row. A table added here must
#: have been checked for that: predicate rules, flow steps, drafts and wiki links hold names.
MARKABLE_TABLES = frozenset(
    {
        "achievements.Achievement",
        "buildings.BuildingKind",
        "buildings.DecorationKind",
        "character_creation.Beginnings",
        "character_creation.EnemyReason",
        "character_creation.LifeBeat",
        "character_creation.OriginTemplate",
        "character_creation.OriginTemplateSlot",
        "character_creation.OriginTemplateSlotChoice",
        "character_creation.StartingArea",
        "classes.Path",
        "combat.CreatureTemplate",
        "combat.ThreatPoolEntry",
        "covenants.CovenantRole",
        "covenants.VowSituationalPerk",
        "distinctions.Distinction",
        "distinctions.DistinctionCategory",
        "items.ItemTemplate",
        "magic.Gift",
        "magic.GlimpseTag",
        "magic.PortalAnchorKind",
        "magic.Restriction",
        "magic.Ritual",
        "magic.Technique",
        "magic.TechniqueStyle",
        "magic.ThreadPerk",
        "magic.Tradition",
        "mechanics.ChallengeTemplate",
        "mechanics.SituationTemplate",
        "missions.MissionCategory",
        "missions.MissionTemplate",
        "missions.MissionTheme",
        "npc_services.NPCRole",
        "pacts.PactOffer",
        "relationships.RelationshipType",
        "societies.HoldingKind",
        "societies.HouseCharterOption",
        "societies.HouseCharterQuestion",
        "societies.HouseFeature",
        "societies.HouseTemplate",
        "societies.RegionalEventKind",
        "societies.SuccessionLaw",
        "worship.Pledge",
    }
)

#: Names the code builds from parts, which no single string in it holds.
_COMPOSED_NAMES = {
    # world.currency.services (coins); world.seeds.game_content.items and
    # world.seeds.styling (dyes)
    "items.ItemTemplate": re.compile(r".+ \(coin\)|Hair Dye: .+|.+ Dye", re.IGNORECASE),
    # world.seeds.character_creation, the gifts of the species the sun harms
    "magic.Gift": re.compile(r".+ Blood", re.IGNORECASE),
    # world.magic.effect_palette_content
    "magic.Technique": re.compile(r"Raise Rampart \(.+\)", re.IGNORECASE),
    # world.covenants.court_grant
    "npc_services.NPCRole": re.compile(r".+ - Court Master's Grant", re.IGNORECASE),
}

#: Rows a player or a GM made. They have no writer either, and are not sample content.
_OWNED_ROWS = {
    "magic.Gift": Q(creator__isnull=False),
    "magic.Technique": Q(creator__isnull=False),
    "magic.Ritual": Q(author_account__isnull=False),
    "missions.MissionTemplate": Q(story_scenario__isnull=False),
}

_TEST_FOLDERS = frozenset({"tests", "integration_tests"})


@dataclass(frozen=True)
class NameChange:
    """One row that gets a new name."""

    row: models.Model
    table: str
    before: str
    after: str


@dataclass(frozen=True)
class LeftOutRow:
    """One row that keeps its name, and why."""

    table: str
    name: str
    reason: str


@dataclass
class MarkPlan:
    """What a press would do. Nothing is written until ``apply_marks``."""

    action: MarkAction
    changes: list[NameChange] = field(default_factory=list)
    left_out: list[LeftOutRow] = field(default_factory=list)

    @property
    def digest(self) -> str:
        """Which rows get which names. The second press compares it with what was shown."""
        return digest_of([[c.table, c.row.pk, c.before, c.after] for c in self.changes])


def table_label(model: type[models.Model]) -> str:
    """The ``domain.Model`` label the backlog queue names a table by."""
    return f"{domain_of(model)}.{model.__name__}"


def named_credited_tables() -> dict[str, type[models.Model]]:
    """Every credited table with a ``name`` column, by its label."""
    return {
        table_label(model): model
        for model in credited_content_models()
        if any(f.name == NAME_FIELD for f in model._meta.concrete_fields)  # noqa: SLF001
    }


def _strings_of(constant: object) -> Iterator[str]:
    """Every string in a compiled constant, inside tuples, sets and nested functions too."""
    if isinstance(constant, str):
        yield constant
    elif isinstance(constant, CodeType):
        for inner in constant.co_consts:
            yield from _strings_of(inner)
    elif isinstance(constant, (tuple, frozenset)):
        for inner in constant:
            yield from _strings_of(inner)


@cache
def names_in_code() -> dict[str, str]:
    """Every string the server's code holds, case ignored, and the first file that holds it.

    Read from the compiled files Python keeps beside the source, which takes under a second;
    a file never imported is compiled first. The code does not change while the server runs.
    """
    root = Path(settings.GAME_DIR)
    found: dict[str, str] = {}
    for path in sorted(root.rglob("*.py")):
        inside = path.relative_to(root)
        if _TEST_FOLDERS & set(inside.parts) or path.name.startswith("test"):
            continue
        code = SourceFileLoader(path.stem, str(path)).get_code(path.stem)
        for text in _strings_of(code):
            found.setdefault(text.casefold(), str(inside))
    return found


def names_to_keep() -> dict[str, str]:
    """Each name the game finds a row by, case ignored, and why the row must keep it.

    A default row's name is read from the list itself, which puts some together from parts.
    One found by its slug keeps its name too: nobody has written it, and the press that made
    it never writes it again (ADR-5640).
    """
    reasons = {
        name: f"The code holds this name, in {holder}." for name, holder in names_in_code().items()
    }
    for spec in default_specs():
        written = spec.fields if isinstance(spec, RowSpec) else {}
        for name in (spec.lookup.get(NAME_FIELD), written.get(NAME_FIELD)):
            if isinstance(name, str):
                reasons.setdefault(name.casefold(), "It is a default row.")
    return reasons


def _unique_with_name(model: type[models.Model]) -> list[tuple[str, ...]]:
    """The columns that must be unique together and include the name."""
    meta = model._meta  # noqa: SLF001
    together = [tuple(columns) for columns in meta.unique_together]
    together += [
        tuple(constraint.fields)
        for constraint in meta.constraints
        if isinstance(constraint, models.UniqueConstraint)
    ]
    if meta.get_field(NAME_FIELD).unique:
        together.append((NAME_FIELD,))
    return [columns for columns in together if NAME_FIELD in columns]


class _Table:
    """The facts about one table that decide which of its rows keep their name."""

    def __init__(self, label: str, model: type[models.Model], keep: dict[str, str]) -> None:
        self.keep = keep
        self.label = label
        self.max_length = model._meta.get_field(NAME_FIELD).max_length  # noqa: SLF001
        self.composed = _COMPOSED_NAMES.get(label)
        owned = _OWNED_ROWS.get(label)
        self.owned = (
            set(model.objects.filter(owned).values_list("pk", flat=True)) if owned else set()
        )
        self.taken = {
            columns: set(model.objects.values_list(*columns))
            for columns in _unique_with_name(model)
        }

    def _is_taken(self, row: models.Model, name: str) -> bool:
        for columns, held in self.taken.items():
            attnames = [row._meta.get_field(column).attname for column in columns]  # noqa: SLF001
            wanted = tuple(
                name if attname == NAME_FIELD else row.serializable_value(attname)
                for attname in attnames
            )
            if wanted in held:
                return True
        return False

    def reason_to_keep(self, row: models.Model, before: str, after: str) -> str:
        """Why ``row`` must keep the name ``before``, or nothing."""
        if row.pk in self.owned:
            return "A player or a GM made it."
        if self.composed is not None and self.composed.fullmatch(before):
            return "The game makes this row and finds it by its name."
        if before.casefold() in self.keep:
            return self.keep[before.casefold()]
        if self.max_length is not None and len(after) > self.max_length:
            return f"The new name is too long: {len(after)} characters, {self.max_length} allowed."
        if self._is_taken(row, after):
            return f"Another row is already called {after}."
        return ""


def _new_name(action: MarkAction, row: models.Model) -> tuple[str, str]:
    """The name ``action`` gives ``row``, or why it does not apply to it."""
    name = row.name
    if action == MarkAction.UNMARK:
        if not name.startswith(NAME_PREFIX) or not name.removeprefix(NAME_PREFIX).strip():
            return "", f"Its name does not begin with {PLACEHOLDER_MARK}."
        return name.removeprefix(NAME_PREFIX), ""
    if PLACEHOLDER_MARK in name:
        return "", "It has the mark already."
    if row.written_by_id is not None:
        return "", "Somebody has written it."
    return f"{NAME_PREFIX}{name}", ""


def rows_of_table(action: MarkAction, model: type[models.Model]) -> models.QuerySet:
    """Every row of ``model`` that ``action`` is about."""
    rows = model.objects.order_by("pk")
    if action == MarkAction.UNMARK:
        return rows.filter(name__startswith=NAME_PREFIX)
    return rows.filter(written_by__isnull=True).exclude(name__contains=PLACEHOLDER_MARK)


def plan_marks(
    action: MarkAction, chosen: Iterable[tuple[type[models.Model], Iterable[models.Model]]]
) -> MarkPlan:
    """What ``action`` would do to the chosen rows of each table. It writes nothing."""
    plan = MarkPlan(action)
    keep = names_to_keep()
    for model, rows in chosen:
        label = table_label(model)
        table = _Table(label, model, keep) if label in MARKABLE_TABLES else None
        for row in rows:
            before = row.name
            if table is None:
                after, reason = "", "Other rows may find rows of this table by their name."
            else:
                after, reason = _new_name(action, row)
                reason = reason or table.reason_to_keep(row, before, after)
            if reason:
                plan.left_out.append(LeftOutRow(label, before, reason))
            else:
                plan.changes.append(NameChange(row, label, before, after))
    return plan


def _sync_items_of(templates: list[ItemTemplate], guard: CacheGuard) -> None:
    """Give the game objects of the templates' items the new names, which ``look`` shows."""
    items = ItemInstance.objects.filter(
        template__in=templates, custom_name="", game_object__isnull=False
    ).select_related("game_object", "template")
    for item in items:
        guard.keep(item.game_object)
        sync_item_object_key(item)


def apply_marks(plan: MarkPlan, *, user_pk: int) -> None:
    """Write every change of ``plan``, each with its line in the admin log, or none of them."""
    guard = CacheGuard()
    guard.keep(*(change.row for change in plan.changes))
    try:
        with transaction.atomic():
            for change in plan.changes:
                change.row.name = change.after
                change.row.save(update_fields=[NAME_FIELD])
                record = change_record([FieldChange("Name", change.before, change.after)])
                LogEntry.objects.log_actions(user_pk, [change.row], CHANGE, change_message=record)
            _sync_items_of([c.row for c in plan.changes if isinstance(c.row, ItemTemplate)], guard)
    except BaseException:
        guard.restore()
        raise

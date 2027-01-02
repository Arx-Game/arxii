"""Content pipeline core (#944, #2266): private authored content → fixture JSON.

The maintainers' content repository (never named in this repo — located via
the ``CONTENT_REPO_PATH`` env var) holds one file per entry: YAML
frontmatter for mechanical keys, markdown body for prose. This module
parses, validates, and emits Django fixture JSON serialized with natural
keys (no "pk" key), identity-stable across database wipes, pk churn, and
migration rebuilds.

Honest ``loaddata`` semantics (#946, #2266 review fix): every domain's model
now carries ``NaturalKeyMixin``, so ``loaddata`` on the emitted JSON
correctly *resolves* an existing same-name row rather than raising
``IntegrityError`` on a blind INSERT — but on a `SharedMemoryModel`,
``loaddata`` still cannot **update** that resolved row. The identity map
returns the cached instance, `loaddata` writes the incoming field values
onto it, then Django's `save(force_insert=False)` path re-fetches from the
cache and the new values never land in the DB (verified cross-process,
#946). So the emitted fixture JSON is **fresh-DB / insert-or-resolve only**
— safe to `loaddata` against an empty table or a table whose rows it
already matches, but never a reliable way to push edited content onto rows
that already exist with different values. ``load_entries`` (below), which
drives both ``tools/build_content_fixtures.py --load`` and the admin "Load
private content repo" button, calls ``update_or_create`` directly against
the live model manager instead of going through ``loaddata`` — that is the
**only** update-safe path for re-authored content.

Import-safe without Django configured (the tools wrapper and tests use it
standalone). ``build_all()`` stays DB-free for every domain EXCEPT
``npc_roles/``'s optional ``faction_affiliation`` field: resolving an
org-by-name reference requires a live database, so that one builder does a
deferred Django import and touches the DB — only when a file actually sets
the key — to raise ``ContentError`` (naming the file + the missing org) at
validate time, mirroring how a bad ``category`` is caught today. Every other
builder (including the same domain's other fields) stays pure. Only
``load_entries`` performs the actual upsert I/O.

Optional-field update semantics (#2266 Q1): a builder OMITS an optional key
from the returned ``fields`` dict entirely when the frontmatter doesn't set
it — it never fills in `None`/0/"" as a stand-in. This is deliberate:
``load_entries`` upserts via ``update_or_create(name=..., defaults=fields)``,
and Django only touches the fields present in ``defaults`` — on CREATE, an
absent key falls through to the model field's own default; on UPDATE, an
absent key leaves the existing row's value untouched. So "key omitted from
frontmatter" already means "don't touch this field" for free, with no extra
mechanism needed. This is the convention every scalar optional field in this
module follows (``default_rapport_starting_value``,
``default_description_template``, ``value``, ``weight``) — keep it when
adding more.

Three-state convention for clearable FK-by-name fields (``faction_affiliation``,
#2266 review fix): a scalar field has only "omit" vs "set"; a nullable FK-by-name
field genuinely needs a third state — "clear the existing value" — that "omit"
can't express (omit already means "leave it alone"). So ``faction_affiliation``
is handled distinctly from the scalar fields above:

- key ABSENT from frontmatter → omitted from ``fields`` → untouched on UPDATE
  (same as every scalar field).
- key PRESENT but null/empty (``faction_affiliation:`` or ``faction_affiliation:
  null``) → emitted as ``fields["faction_affiliation"] = None`` → UPDATE sets the
  FK to null, clearing it. Requires the target field to be nullable
  (``NPCRole.faction_affiliation`` is, per spec); a future clearable FK-by-name
  field that ISN'T nullable must raise ``ContentError`` for the explicit-null
  case instead of emitting ``None``.
- key PRESENT with a non-empty string → resolved/validated as an Organization
  name and emitted using Django's own natural-key fixture convention — a
  one-element list (``["Org Name"]``) — rather than a resolved pk or model
  instance, so the generated JSON stays plain-JSON-serializable
  (``write_fixtures`` just calls ``json.dumps``) and also stays loadable by a
  real ``loaddata`` against a fresh DB, since ``Organization`` already carries
  ``NaturalKeyMixin`` (``world/societies/models.py``) — no new natural-key
  infrastructure needed. ``_resolve_natural_key_fields`` (used by
  ``load_entries``) resolves that list back into a real instance immediately
  before the write; a bare ``None`` passes through untouched (not a list, so
  the resolver skips it and ``update_or_create`` receives the null directly).

Domains: ``stats``/``skills`` → ``traits.Trait`` rows (name, type, category,
description); ``npc_roles`` → ``npc_services.NPCRole`` (name, description,
optional faction/rapport/flavor-template); ``items`` →
``items.ItemTemplate`` (name, description, optional value/weight);
``building_kinds`` → ``buildings.BuildingKind`` and ``decoration_kinds`` →
``buildings.DecorationKind`` (name, description only — mechanical flags stay
admin/seeder-authored). Every domain's model has a DB-unique ``name``, so
``load_entries``'s natural key stays a bare ``name`` for all of them; a
future domain without one (e.g. Area — see #2266) needs a configurable
natural-key field list before it can onboard.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
import json
from pathlib import Path
import re
from typing import TYPE_CHECKING
import unicodedata

import yaml

if TYPE_CHECKING:
    from django.db import models

    from core_management.grid_import import GridImportResult

PLACEHOLDER_MARK = "PLACEHOLDER"
FRONTMATTER_DELIMITER = "---"

# Corpus rename directive (#3162): <content_root>/fixtures/RENAMES.json, same
# resolution shape as content_health.KNOWN_DRIFT_FILENAME.
RENAMES_FILENAME = "RENAMES.json"

# Mirrors world.traits.models.TraitType / TraitCategory values without
# importing Django models (import-safety). Validated against the real
# enums in core_management.tests.test_content_fixtures. TRAIT_TYPES is the
# subset this pipeline PRODUCES, not the full enum.
TRAIT_TYPES = {"stat", "skill"}
TRAIT_CATEGORIES = {
    "physical",
    "social",
    "mental",
    "meta",
    "magic",
    "combat",
    "general",
    "crafting",
    "war",
    "other",
}

# Optional frontmatter field names, factored out to module constants so a
# repeated ``key in entry.meta`` membership check doesn't trip the
# bare-string-literal-as-identifier lint (tools/lint_string_literal.py).
FIELD_FACTION_AFFILIATION = "faction_affiliation"
FIELD_DEFAULT_RAPPORT_STARTING_VALUE = "default_rapport_starting_value"
FIELD_DEFAULT_DESCRIPTION_TEMPLATE = "default_description_template"
FIELD_VALUE = "value"
FIELD_WEIGHT = "weight"

# Credit keys (#2980). Written to prose-domain frontmatter and read back by every
# builder, so a writer can record authorship in the lore repo and a staff member
# can record it in admin, with either side surviving the round trip.
FIELD_WRITTEN_BY = "written_by"
FIELD_WRITTEN_ON = "written_on"
FIELD_REVIEWED_BY = "reviewed_by"
FIELD_REVIEWED_ON = "reviewed_on"

CREDIT_META_KEYS = (FIELD_WRITTEN_BY, FIELD_WRITTEN_ON, FIELD_REVIEWED_BY, FIELD_REVIEWED_ON)
CREDIT_NAME_KEYS = (FIELD_WRITTEN_BY, FIELD_REVIEWED_BY)
CREDIT_DATE_KEYS = (FIELD_WRITTEN_ON, FIELD_REVIEWED_ON)

# Prose fields for the multi-section domains (#2688). A domain whose model
# carries more than one long-form text field maps ``## Heading`` sections in
# the markdown body onto these, instead of the whole-body-to-one-field rule
# every single-prose domain uses.
FIELD_DESCRIPTION = "description"
FIELD_LORE_CONTENT = "lore_content"
FIELD_MECHANICS_CONTENT = "mechanics_content"
FIELD_SUMMARY = "summary"
FIELD_SUBJECT = "subject"

HEADING_DELIMITER = "## "

# _upsert_fixture_object()/load_entries()/load_world_content() outcome tokens
# (#2448) — module constants for the same reason as the FIELD_* group above:
# every use is a return value or an ``==`` comparison, which the
# bare-string-literal-as-identifier lint rejects.
OUTCOME_CREATED = "created"
OUTCOME_UPDATED = "updated"
OUTCOME_SKIPPED = "skipped"
OUTCOME_DEFERRED = "deferred"
OUTCOME_CONFLICT = "conflict"


class ContentError(Exception):
    """A content file failed validation. Message carries file + reason."""


class UnresolvedNaturalKeyError(ContentError):
    """A natural-key-list FK value did not resolve to an existing row (#2448).

    Narrower than the base ``ContentError`` ``_resolve_natural_key_fields``
    otherwise raises — only its two "not found" sites use this subclass, never
    the "list-valued field but not relational" shape error. That narrowness is
    what lets ``load_entries(..., defer_unresolved=True)`` DEFER only a
    genuine missing-target failure (e.g. a ``StartingArea`` fixture naming a
    room that the grid bundles haven't loaded yet) and still skip every other
    ContentError immediately, unchanged — see ``load_world_content``, which
    sequences content fixtures before grid bundles specifically to give a
    deferred object a second chance once the room it names exists.
    """


@dataclass
class ContentEntry:
    """One parsed content file."""

    path: Path
    domain: str
    meta: dict
    body: str

    @property
    def has_placeholder(self) -> bool:
        return PLACEHOLDER_MARK in self.body or any(
            isinstance(v, str) and PLACEHOLDER_MARK in v for v in self.meta.values()
        )


@dataclass
class BuildResult:
    """Outcome of a build/validate pass."""

    fixtures: dict[str, list[dict]] = field(default_factory=dict)  # output path -> objects
    entries: list[ContentEntry] = field(default_factory=list)
    placeholder_counts: dict[str, int] = field(default_factory=dict)  # domain -> count
    # output path -> source file per object, same order as fixtures[output].
    # Lets load_entries name the originating file in a resolution error.
    source_paths: dict[str, list[Path]] = field(default_factory=dict)
    # Human-readable warnings for objects that were skipped (stale models,
    # missing NaturalKeyMixin, etc.). Collected during build, surfaced to the
    # operator by the CLI / admin button.
    skipped: list[str] = field(default_factory=list)
    # Credited rows (written_by set) whose incoming values differ - left
    # untouched by the load, resolved only via the admin delete-then-reload
    # flow (#3017). Separate from ``skipped``: not a corpus-health failure.
    conflicts: list[str] = field(default_factory=list)


def parse_content_file(path: Path, domain: str) -> ContentEntry:
    """Parse one frontmatter+markdown file; raise ContentError on shape errors.

    Line-based (no regex): the opening line must be ``---``; frontmatter runs
    to the next ``---`` line; everything after is the body.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != FRONTMATTER_DELIMITER:
        msg = f"{path}: missing YAML frontmatter block (--- ... ---)."
        raise ContentError(msg)
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == FRONTMATTER_DELIMITER), None)
    if end is None:
        msg = f"{path}: unterminated YAML frontmatter block (--- ... ---)."
        raise ContentError(msg)
    try:
        meta = yaml.safe_load("\n".join(lines[1:end])) or {}
    except yaml.YAMLError as exc:
        msg = f"{path}: invalid YAML frontmatter: {exc}"
        raise ContentError(msg) from exc
    if not isinstance(meta, dict):
        msg = f"{path}: frontmatter must be a mapping."
        raise ContentError(msg)
    body = "\n".join(lines[end + 1 :]).strip()
    return ContentEntry(path=path, domain=domain, meta=meta, body=body)


def _require_name_and_body(entry: ContentEntry) -> str:
    """Validate the two fields every domain requires; return ``name``.

    Shared by every per-domain builder below — one non-empty string
    ``name`` and one non-empty markdown body (PLACEHOLDER text satisfies
    the body requirement, same as today).
    """
    name = entry.meta.get("name")
    if not name or not isinstance(name, str):
        msg = f"{entry.path}: 'name' (string) is required."
        raise ContentError(msg)
    if not entry.body:
        msg = f"{entry.path}: description body is required (PLACEHOLDER is fine)."
        raise ContentError(msg)
    return name


def _prose_sections(entry: ContentEntry, field_by_heading: dict[str, str]) -> dict[str, str]:
    """Split a markdown body into prose fields keyed by ``##`` heading (#2688).

    Only for domains whose model carries more than one long-form text field.
    Every single-prose domain keeps the existing whole-body-to-one-field rule
    via ``_require_name_and_body`` — this function is not involved there, so
    those domains are unaffected.

    Headings match case-insensitively. Rules, each chosen so the round trip
    (markdown -> fixture -> DB -> markdown) cannot silently lose prose:

    - Body text before the first ``##`` is an error rather than being assigned
      to some default field, because there is no way to write it back out.
    - An unrecognised ``##`` heading is an error naming the file and the
      heading, mirroring how an invalid ``category`` is reported.
    - At least one declared section must carry text. Individual sections stay
      optional: ``CodexEntry.clean()`` requires only ONE of ``lore_content`` /
      ``mechanics_content``, and 25 of the 28 authored entries have no
      mechanics content, so requiring all declared sections would reject
      nearly the whole corpus.

    Returns only the sections actually present, so absent optional fields are
    omitted from ``fields`` entirely — which the loader already reads as
    "leave this column alone" (see the module docstring on optional fields).
    """
    lookup = {heading.casefold(): field for heading, field in field_by_heading.items()}
    sections: dict[str, list[str]] = {}
    current: str | None = None

    for line in entry.body.splitlines():
        if line.startswith(HEADING_DELIMITER):
            heading = line[len(HEADING_DELIMITER) :].strip()
            field = lookup.get(heading.casefold())
            if field is None:
                msg = (
                    f"{entry.path}: unknown section heading '{heading}'. "
                    f"Expected one of: {', '.join(sorted(field_by_heading))}."
                )
                raise ContentError(msg)
            current = field
            sections.setdefault(current, [])
            continue
        if current is None:
            if line.strip():
                msg = (
                    f"{entry.path}: body text appears before the first '## ' heading. "
                    f"Every line must sit under a section: "
                    f"{', '.join(sorted(field_by_heading))}."
                )
                raise ContentError(msg)
            continue
        sections[current].append(line)

    prose = {field: "\n".join(lines).strip() for field, lines in sections.items()}
    prose = {field: text for field, text in prose.items() if text}
    if not prose:
        msg = (
            f"{entry.path}: needs at least one non-empty section "
            f"({', '.join(sorted(field_by_heading))}). PLACEHOLDER text is fine."
        )
        raise ContentError(msg)
    return prose


def _fixture_model_label(model: type[models.Model]) -> str:
    """Return ``"<app_label>.<modelname>"`` for a builder's ``"model"`` fixture key.

    Must be ``model._meta.app_label`` (real Django app label — ``"arxii"`` post-
    #2906), not ``core.app_domains.domain_of``. The value here is not cosmetic:
    Django's own ``loaddata`` — used directly (not through ``resolve_fixture_model``)
    for fresh-DB seeding, see the module docstring's "fresh-DB / insert-or-resolve
    only" contract — resolves the "model" key via ``apps.get_model(app_label,
    model_name)``, which raises ``LookupError`` on anything but a real installed
    label. ``resolve_fixture_model``/``load_entries`` ignore this value entirely
    (name-only resolution), so using the real label doesn't affect that path.
    """
    return f"{model._meta.app_label}.{model.__name__.lower()}"  # noqa: SLF001


def _build_trait_fixture(entry: ContentEntry, *, trait_type: str) -> dict:
    """Map a stats/ or skills/ entry to a traits.Trait fixture object.

    No "pk" key: with NaturalKeyManager.get_by_natural_key on the model,
    loaddata resolves existing rows by name and UPDATES them.
    """
    from world.traits.models import Trait  # noqa: PLC0415

    name = _require_name_and_body(entry)
    category = entry.meta.get("category")
    if category not in TRAIT_CATEGORIES:
        msg = f"{entry.path}: 'category' must be one of {sorted(TRAIT_CATEGORIES)}."
        raise ContentError(msg)
    fields: dict = {
        "name": name,
        "trait_type": trait_type,
        "category": category,
        "description": entry.body,
    }
    _apply_credit_meta(entry, fields)
    return {
        "model": _fixture_model_label(Trait),
        "fields": fields,
    }


def _build_npc_role_fixture(entry: ContentEntry) -> dict:
    """Map an npc_roles/ entry to an npc_services.NPCRole fixture object.

    Required: ``name``. Optional: ``faction_affiliation`` (an Organization
    name, resolved eagerly below — raises ContentError if not found, same
    error-collection shape as a bad ``category``), ``default_rapport_starting_value``
    (int), ``default_description_template`` (string; the class-1 nameless-NPC
    flavor line, distinct from ``description`` — ratified Q1: a second
    optional key on the same file, body stays the full ``description``).

    ``faction_affiliation`` is three-state (#2266 review fix; see the module
    docstring): key ABSENT from frontmatter omits the field (UPDATE leaves the
    existing value untouched); key PRESENT but null/empty emits ``None``
    (UPDATE clears it — ``NPCRole.faction_affiliation`` is nullable); key
    PRESENT with a non-empty string resolves/validates it as an Organization
    name. Without this, a builder that only checked truthiness would make the
    field one-way-sticky — content could set it but never clear it back out.
    """
    name = _require_name_and_body(entry)
    fields: dict = {"name": name, "description": entry.body}

    if FIELD_FACTION_AFFILIATION in entry.meta:
        faction = entry.meta[FIELD_FACTION_AFFILIATION]
        if not faction:
            # Explicit null/empty: clear the FK on UPDATE. NPCRole.faction_affiliation
            # is nullable (null=True, blank=True), so a bare None is a valid
            # update_or_create default.
            fields[FIELD_FACTION_AFFILIATION] = None
        elif not isinstance(faction, str):
            msg = f"{entry.path}: 'faction_affiliation' must be a string (org name)."
            raise ContentError(msg)
        else:
            from world.societies.models import Organization  # noqa: PLC0415

            try:
                Organization.objects.get_by_natural_key(faction)
            except Organization.DoesNotExist:
                msg = f"{entry.path}: 'faction_affiliation' organization {faction!r} not found."
                raise ContentError(msg) from None
            # Django's own natural-key fixture convention (a 1-element list) —
            # keeps this JSON-serializable; load_entries resolves it back to an
            # instance right before the write.
            fields[FIELD_FACTION_AFFILIATION] = [faction]

    if FIELD_DEFAULT_RAPPORT_STARTING_VALUE in entry.meta:
        value = entry.meta[FIELD_DEFAULT_RAPPORT_STARTING_VALUE]
        if not isinstance(value, int) or isinstance(value, bool):
            msg = f"{entry.path}: 'default_rapport_starting_value' must be an int."
            raise ContentError(msg)
        fields[FIELD_DEFAULT_RAPPORT_STARTING_VALUE] = value

    if FIELD_DEFAULT_DESCRIPTION_TEMPLATE in entry.meta:
        template = entry.meta[FIELD_DEFAULT_DESCRIPTION_TEMPLATE]
        if not isinstance(template, str):
            msg = f"{entry.path}: 'default_description_template' must be a string."
            raise ContentError(msg)
        fields[FIELD_DEFAULT_DESCRIPTION_TEMPLATE] = template

    from world.npc_services.models import NPCRole  # noqa: PLC0415

    _apply_credit_meta(entry, fields)
    return {"model": _fixture_model_label(NPCRole), "fields": fields}


def _build_item_template_fixture(entry: ContentEntry) -> dict:
    """Map an items/ entry to an items.ItemTemplate fixture object.

    Required: ``name``. Optional: ``value`` (int), ``weight`` (decimal).
    Mechanical/balance flags (is_consumable, container sizing, etc.) stay
    admin/seeder-authored — this pipeline is for prose + identity, not
    tuning (matches the stats/skills precedent).
    """
    name = _require_name_and_body(entry)
    fields: dict = {"name": name, "description": entry.body}

    if FIELD_VALUE in entry.meta:
        value = entry.meta[FIELD_VALUE]
        if not isinstance(value, int) or isinstance(value, bool):
            msg = f"{entry.path}: 'value' must be an int."
            raise ContentError(msg)
        fields[FIELD_VALUE] = value

    if FIELD_WEIGHT in entry.meta:
        weight = entry.meta[FIELD_WEIGHT]
        if not isinstance(weight, int | float) or isinstance(weight, bool):
            msg = f"{entry.path}: 'weight' must be a number."
            raise ContentError(msg)
        fields[FIELD_WEIGHT] = str(weight)

    from world.items.models import ItemTemplate  # noqa: PLC0415

    _apply_credit_meta(entry, fields)
    return {"model": _fixture_model_label(ItemTemplate), "fields": fields}


def _build_building_kind_fixture(entry: ContentEntry) -> dict:
    """Map a building_kinds/ entry to a buildings.BuildingKind fixture object.

    Required: ``name``. Body → ``description``. Descriptive flags
    (is_residential, is_commercial, ...) stay admin/seeder-authored.
    """
    from world.buildings.models import BuildingKind  # noqa: PLC0415

    name = _require_name_and_body(entry)
    fields: dict = {"name": name, "description": entry.body}
    _apply_credit_meta(entry, fields)
    return {
        "model": _fixture_model_label(BuildingKind),
        "fields": fields,
    }


def _build_decoration_kind_fixture(entry: ContentEntry) -> dict:
    """Map a decoration_kinds/ entry to a buildings.DecorationKind fixture object.

    Required: ``name``. Body → ``description``. ``amenity``/affinity
    magnitudes stay admin/seeder-authored.
    """
    from world.buildings.models import DecorationKind  # noqa: PLC0415

    name = _require_name_and_body(entry)
    fields: dict = {"name": name, "description": entry.body}
    _apply_credit_meta(entry, fields)
    return {
        "model": _fixture_model_label(DecorationKind),
        "fields": fields,
    }


# domain dir -> {builder callable, output fixture path relative to src/}
def _require_meta_natural_key(entry: ContentEntry, key: str) -> list:
    """Return a frontmatter FK value as Django's natural-key list form.

    Accepts either a plain scalar (``starting_area: The City of Arx``), which
    is what authors should write for a single-field natural key, or an explicit
    list for multi-field keys (``subject: [Magic, null, Resonance]``).
    ``_resolve_natural_key_fields`` resolves either at upsert time.
    """
    value = _optional_meta_natural_key(entry, key)
    if value is None:
        msg = f"{entry.path}: '{key}' is required."
        raise ContentError(msg)
    return value


def _optional_meta_natural_key(entry: ContentEntry, key: str) -> list | None:
    """Same as ``_require_meta_natural_key`` but returns None when unset.

    Used for FK columns the model allows to be null. Returning None means the
    key is omitted from ``fields`` entirely, which the loader already reads as
    "leave this column alone" rather than "set it to null".
    """
    value = entry.meta.get(key)
    if value is None or value == "":
        return None
    return list(value) if isinstance(value, list) else [value]


def _apply_credit_meta(entry: ContentEntry, fields: dict) -> None:
    """Copy any credit keys from frontmatter into *fields* (#2980).

    Absent keys stay absent, which ``load_entries`` already reads as "leave this
    column alone" (see the module docstring on optional fields), so an entry that
    says nothing about authorship never clears a credit set in admin.

    Dates are coerced to ISO strings: ``yaml.safe_load`` turns an unquoted
    ``2026-08-04`` into a ``datetime.date``, and ``write_fixtures`` serializes
    the builder's output with ``json.dumps``, which raises ``TypeError`` on a
    date object. A quoted date arrives as a string already and passes straight
    through; Django accepts either form on a ``DateField``.

    This function only stages the raw values into *fields* - it does not resolve
    them. Resolution is deliberately special-cased for credit (ADR-0196
    Consequences, Tehom's ruling 2026-08-05): a ``written_by``/``reviewed_by``
    naming a ``ContentContributor`` not present in the corpus, or a malformed
    ``written_on``/``reviewed_on``, must NOT be able to fail the whole row the
    way any other unresolved FK-by-name value still does - a credit is
    editorial metadata, not content, and editorial metadata must not be able to
    cost the content it describes. ``_resolve_or_drop_credit_fields`` (in
    ``_upsert_fixture_object``, before the general FK/scalar pass) is where
    that happens: it drops just the offending credit key and records a
    diagnostic in ``result.skipped``, and the row loads with everything else
    intact.
    """
    for key in CREDIT_NAME_KEYS:
        value = _optional_meta_natural_key(entry, key)
        if value is not None:
            fields[key] = value
    for key in CREDIT_DATE_KEYS:
        if key not in entry.meta:
            continue
        value = entry.meta[key]
        if value is None or value == "":
            continue
        fields[key] = value.isoformat() if hasattr(value, "isoformat") else str(value)


def _build_codex_entry_fixture(entry: ContentEntry) -> dict:
    """Map a codex_entries/ entry to a codex.CodexEntry fixture object (#2688).

    The only multi-prose domain: ``## Lore`` -> ``lore_content`` and
    ``## Mechanics`` -> ``mechanics_content``, at least one required.

    Deliberately carries ONLY author-owned fields. Every tuning and
    publication column (``share_cost``, ``learn_cost``, ``learn_difficulty_level``,
    ``learn_threshold``, ``display_order``, ``is_public``, ``is_featured``,
    ``featured_order``) plus ``prerequisites``, ``modifier_target`` and ``art``
    is admin-owned and omitted, so a load never overwrites values tuned in the
    admin. Omission already means "leave this column alone" — see the module
    docstring on optional-field semantics.
    """
    from world.codex.models import CodexEntry  # noqa: PLC0415

    name = entry.meta.get("name")
    if not name or not isinstance(name, str):
        msg = f"{entry.path}: 'name' (string) is required."
        raise ContentError(msg)
    fields: dict = {
        "name": name,
        FIELD_SUBJECT: _require_meta_natural_key(entry, FIELD_SUBJECT),
    }
    summary = entry.meta.get(FIELD_SUMMARY)
    if summary:
        fields[FIELD_SUMMARY] = summary
    fields.update(
        _prose_sections(
            entry,
            {"Lore": FIELD_LORE_CONTENT, "Mechanics": FIELD_MECHANICS_CONTENT},
        )
    )
    _apply_credit_meta(entry, fields)
    return {"model": _fixture_model_label(CodexEntry), "fields": fields}


def _build_beginnings_fixture(entry: ContentEntry) -> dict:
    """Map a beginnings/ entry to a character_creation.Beginnings object (#2688).

    Natural key is (starting_area, name), so ``starting_area`` is required.
    Body is the ``description`` — these run past 1,000 characters, which is
    the whole reason this domain moves out of JSON string literals.
    """
    from world.character_creation.models import Beginnings  # noqa: PLC0415

    name = _require_name_and_body(entry)
    fields: dict = {
        "name": name,
        "starting_area": _require_meta_natural_key(entry, "starting_area"),
        FIELD_DESCRIPTION: entry.body,
    }
    _apply_credit_meta(entry, fields)
    return {"model": _fixture_model_label(Beginnings), "fields": fields}


def _build_starting_area_fixture(entry: ContentEntry) -> dict:
    """Map a starting_areas/ entry to character_creation.StartingArea (#2688).

    ``realm`` and ``default_starting_room`` are both OPTIONAL, matching the
    model (both are ``null=True``). Neither may be required here:

    - The canonical bootstrap area is created without a realm, so requiring it
      would make ``export_to_content_repo`` emit a file that this builder then
      rejects — the round trip must not be able to produce unreadable output.
    - ``default_starting_room`` is structural bootstrap wiring rather than
      admin tuning, and ``load_world_content`` deliberately defers it until the
      grid bundles have loaded. Dropping it would break the fallback-room
      guarantee, so it round-trips even though it is a FK.

    Genuinely admin-owned placement columns (``sort_order``, ``access_level``,
    ``is_active``) stay out.
    """
    from world.character_creation.models import StartingArea  # noqa: PLC0415

    name = _require_name_and_body(entry)
    fields: dict = {"name": name, FIELD_DESCRIPTION: entry.body}
    for key in ("realm", "default_starting_room"):
        value = _optional_meta_natural_key(entry, key)
        if value is not None:
            fields[key] = value
    _apply_credit_meta(entry, fields)
    return {"model": _fixture_model_label(StartingArea), "fields": fields}


def _build_tradition_fixture(entry: ContentEntry) -> dict:
    """Map a traditions/ entry to a magic.Tradition fixture object (#2688)."""
    from world.magic.models import Tradition  # noqa: PLC0415

    name = _require_name_and_body(entry)
    fields: dict = {"name": name, FIELD_DESCRIPTION: entry.body}
    _apply_credit_meta(entry, fields)
    return {"model": _fixture_model_label(Tradition), "fields": fields}


DOMAIN_BUILDERS: dict[str, dict] = {
    "stats": {
        "builder": partial(_build_trait_fixture, trait_type="stat"),
        "output": "world/traits/fixtures/content_stats.json",
    },
    "skills": {
        "builder": partial(_build_trait_fixture, trait_type="skill"),
        "output": "world/traits/fixtures/content_skills.json",
    },
    "npc_roles": {
        "builder": _build_npc_role_fixture,
        "output": "world/npc_services/fixtures/content_npc_roles.json",
    },
    "items": {
        "builder": _build_item_template_fixture,
        "output": "world/items/fixtures/content_items.json",
    },
    "building_kinds": {
        "builder": _build_building_kind_fixture,
        "output": "world/buildings/fixtures/content_building_kinds.json",
    },
    "decoration_kinds": {
        "builder": _build_decoration_kind_fixture,
        "output": "world/buildings/fixtures/content_decoration_kinds.json",
    },
    # Prose-bearing domains (#2688). Nested under ``content/`` because build
    # domains and reference-canon directories share one namespace in the
    # content repo, and several of these names already exist there as prose
    # directories — registering them flat would make ``build_all`` try to
    # parse world-bible documents as entries. ``build_all`` computes
    # ``content_root / domain``, so a separator in the key resolves through
    # pathlib with no code change.
    "content/codex_entries": {
        "builder": _build_codex_entry_fixture,
        "output": "world/codex/fixtures/content_codex_entries.json",
    },
    "content/beginnings": {
        "builder": _build_beginnings_fixture,
        "output": "world/character_creation/fixtures/content_beginnings.json",
    },
    "content/starting_areas": {
        "builder": _build_starting_area_fixture,
        "output": "world/character_creation/fixtures/content_starting_areas.json",
    },
    "content/traditions": {
        "builder": _build_tradition_fixture,
        "output": "world/magic/fixtures/content_traditions.json",
    },
}


#: Models whose content lives as per-entry markdown rather than fixture JSON
#: (#2688). ``export_to_content_repo`` writes these back as markdown and MUST
#: NOT emit ``fixtures/<app>/<model>.json`` for them, or the generated JSON
#: would compete with the markdown source and reintroduce two homes per model.
#:
#: ``meta`` lists the ONLY fields written to frontmatter and ``prose`` the only
#: body sections. Everything absent is admin-owned and is deliberately never
#: round-tripped — omitting a key already means "leave this column alone" on
#: load, so a full-field export would silently convert admin-owned tuning
#: columns (costs, difficulty, display order, publication flags) into
#: markdown-owned ones across the whole corpus. The credit keys (#2980,
#: ``CREDIT_META_KEYS``) are the one exception carried by every domain here:
#: a writer/reviewer name + date, author-owned like the rest of ``meta``.
MARKDOWN_EXPORT_DOMAINS: dict[str, dict] = {
    "codex.codexentry": {
        "domain": "content/codex_entries",
        "meta": ["name", FIELD_SUBJECT, FIELD_SUMMARY, *CREDIT_META_KEYS],
        "prose": [("Lore", FIELD_LORE_CONTENT), ("Mechanics", FIELD_MECHANICS_CONTENT)],
        # Nest by the entry's own subject so the tree stays navigable as this
        # domain grows; ``build_all`` uses rglob, so depth costs nothing.
        "subdir_from": FIELD_SUBJECT,
    },
    "character_creation.beginnings": {
        "domain": "content/beginnings",
        "meta": ["name", "starting_area", *CREDIT_META_KEYS],
        "prose": [(None, FIELD_DESCRIPTION)],
    },
    "character_creation.startingarea": {
        "domain": "content/starting_areas",
        # default_starting_room is bootstrap wiring, not admin tuning — the
        # fallback-room guarantee depends on it surviving the round trip.
        "meta": ["name", "realm", "default_starting_room", *CREDIT_META_KEYS],
        "prose": [(None, FIELD_DESCRIPTION)],
    },
    "magic.tradition": {
        "domain": "content/traditions",
        "meta": ["name", *CREDIT_META_KEYS],
        "prose": [(None, FIELD_DESCRIPTION)],
    },
}


def content_slug(value: str) -> str:
    """Filename/directory slug for an exported entry. ASCII, lowercase, hyphens."""
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[-\s]+", "-", text) or "entry"


def render_entry_markdown(fields: dict, spec: dict) -> str:
    """Render one record's author-owned fields as frontmatter + markdown body.

    Inverse of the domain's builder. Only ``spec["meta"]`` and ``spec["prose"]``
    are emitted; every other column stays admin-owned (see
    ``MARKDOWN_EXPORT_DOMAINS``).
    """
    head: list[str] = []
    for key in spec["meta"]:
        value = fields.get(key)
        if value is None or value == "":
            continue
        # Collapse a one-element natural key to a plain scalar — nicer to author,
        # and ``_require_meta_natural_key`` accepts either form back.
        if isinstance(value, list) and len(value) == 1 and isinstance(value[0], str):
            value = value[0]
        head.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")

    body: list[str] = []
    for heading, prose_field in spec["prose"]:
        text = (fields.get(prose_field) or "").strip()
        if not text:
            continue
        if heading:
            body.extend([f"{HEADING_DELIMITER}{heading}", ""])
        body.extend([text, ""])

    return "---\n" + "\n".join(head) + "\n---\n\n" + "\n".join(body).rstrip() + "\n"


def build_fixture_json(content_root: Path, result: BuildResult) -> None:
    """Scan ``content_root/fixtures/`` for raw Django fixture JSON files.

    Each ``.json`` file is an array of ``{"model": "app.model", "fields": {...}}``
    objects (optionally with a ``"pk"`` key that is stripped — upsert is by
    natural key, not pk). Objects are appended into ``result.fixtures`` using
    the source file path as the key, with corresponding ``source_paths`` for
    error reporting.

    Fully dynamic: no hardcoded model list. Models are resolved at load time
    in ``load_entries`` via ``apps.get_model``. Stale labels (renamed/removed
    models) are skipped there with a warning in ``result.skipped``.

    FK values that are lists (Django's natural-key fixture convention, e.g.
    ``"resonance": ["resonance", "Insidia"]``) are left as-is in the fields
    dict — ``_resolve_natural_key_fields`` resolves them at upsert time.

    ``fixtures/grid/`` is excluded (#2448): ``grid_export.export_grid_bundles``
    writes one JSON file per AUTHORED area there, but in a different shape (a
    single ``{"format": ..., "area": ..., "rooms": [...], ...}`` bundle dict,
    not an array of fixture objects) — ``load_grid_bundles`` is the only
    reader for that subtree. Without this exclusion, any content repo with
    authored grid content would fail every ``build_all`` call (including
    ``--check``) with "expected a JSON array of fixture objects."

    ``RENAMES.json`` is excluded for exactly the same reason (#3162 added it,
    this exclusion was missed). It lives at ``fixtures/RENAMES.json`` — inside
    the scanned tree — and is a mapping of ``{"app.model": {"old": "new"}}``,
    not an array, so a corpus that has one failed every load with that same
    error. ``_apply_renames`` is its only reader. The name is reserved corpus-
    wide rather than only at the top level: a nested one would be ignored by
    the renames reader anyway, so failing the whole load over it helps nobody.
    """
    fixtures_dir = content_root / "fixtures"
    if not fixtures_dir.is_dir():
        return
    grid_dir = fixtures_dir / "grid"
    for path in sorted(fixtures_dir.rglob("*.json")):
        if path.is_relative_to(grid_dir) or path.name == RENAMES_FILENAME:
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            msg = f"{path}: invalid JSON: {exc}"
            raise ContentError(msg) from exc
        if not isinstance(raw, list):
            msg = f"{path}: expected a JSON array of fixture objects."
            raise ContentError(msg)
        if not raw:
            continue
        key = str(path.relative_to(content_root))
        result.fixtures[key] = raw
        result.source_paths[key] = [path] * len(raw)


def _build_domain_entries(
    domain: str,
    domain_dir: Path,
    config: dict,
    result: BuildResult,
    errors: list[str],
) -> tuple[list[dict], list[Path]]:
    """Parse+build every ``*.md`` entry under one domain directory.

    Extracted from ``build_all`` (S3776) — same per-file parse/build/record
    loop, same behavior, just named on its own. Appends to ``result.entries``
    and ``result.placeholder_counts`` and to ``errors`` exactly as the
    inlined loop did; returns the built ``(objects, paths)`` pair for the
    caller to fold into ``result.fixtures``/``result.source_paths``.
    """
    objects: list[dict] = []
    paths: list[Path] = []
    for path in sorted(domain_dir.rglob("*.md")):
        try:
            entry = parse_content_file(path, domain)
            objects.append(config["builder"](entry))
            paths.append(entry.path)
            result.entries.append(entry)
            if entry.has_placeholder:
                result.placeholder_counts[domain] = result.placeholder_counts.get(domain, 0) + 1
        except ContentError as exc:
            errors.append(str(exc))
    return objects, paths


def build_all(content_root: Path) -> BuildResult:
    """Walk known domains under ``content_root``; parse, validate, build.

    Also scans ``content_root/fixtures/`` for raw Django fixture JSON files
    (the lore repo's primary content format). Unknown directories are
    reference canon — ignored by design. Raises ``ContentError`` (with every
    failing file listed) when validation fails.

    Also raises ``ContentError`` when ``content_root`` contains NEITHER any
    known domain directory NOR a ``fixtures/`` directory — this is not a
    legitimately empty corpus, it is a path that names nothing that looks
    like a content corpus at all. The likely cause is ``CONTENT_REPO_PATH``
    pointing at a parent of the actual corpus root (e.g. a repo checkout
    root) rather than the corpus root itself: every domain lookup would
    then silently miss, and a load would report "0 created, 0 updated"
    with no error. An empty-but-present corpus (a ``fixtures/`` directory
    with no JSON files, or a domain directory with no entries) does NOT
    raise — that is a legitimately empty load.
    """
    result = BuildResult()
    errors: list[str] = []
    found_any_domain_dir = False
    for domain, config in DOMAIN_BUILDERS.items():
        domain_dir = content_root / domain
        if not domain_dir.is_dir():
            continue
        found_any_domain_dir = True
        objects, paths = _build_domain_entries(domain, domain_dir, config, result, errors)
        if objects:
            result.fixtures[config["output"]] = objects
            result.source_paths[config["output"]] = paths
    if not found_any_domain_dir and not (content_root / "fixtures").is_dir():
        msg = (
            f"{content_root}: no known content domain directories and no "
            "fixtures/ directory found. This path does not look like a "
            "content corpus root. Likely cause: CONTENT_REPO_PATH points "
            "at a parent of the actual corpus root instead of the corpus "
            "root itself."
        )
        raise ContentError(msg)
    # Raw fixture JSON from the lore repo's fixtures/ directory.
    try:
        build_fixture_json(content_root, result)
    except ContentError as exc:
        errors.append(str(exc))
    if errors:
        msg = "Content validation failed:\n" + "\n".join(errors)
        raise ContentError(msg)
    return result


def _resolve_natural_key_fields(model, fields: dict, source_path: Path | None) -> None:
    """Swap any natural-key-list field values in *fields* for real instances.

    A builder emits an FK-by-name value as a 1-element list (Django's own
    fixture natural-key convention — see the module docstring); this
    resolves it back into the related model's instance immediately before
    the upsert, using that related model's own ``get_by_natural_key``
    (``NaturalKeyMixin`` — no bespoke lookup table here). Raises
    ContentError, naming the source file, if the target no longer exists
    (build-time validation already checked this once; re-checking here is
    the only way to guarantee correctness against a DB that may have
    changed between build and load).

    Guard (#2266 review fix): ``isinstance(value, list)`` alone only tells us
    a builder emitted a list; it says nothing about whether the *field* is
    relational. A plain (non-FK) model field that happened to be list-valued
    would fall through to ``get_field(...).related_model`` and raise a bare
    ``AttributeError`` (regular ``Field`` has no ``related_model`` attribute
    — only relation fields do), crashing ``load_entries`` mid-batch instead
    of failing cleanly. So this checks ``field.is_relation`` first and raises
    a normal ``ContentError`` naming the field (and the source file, when
    known) for a non-relational list value, matching every other validation
    failure's error style in this module.

    Narrowed by #3056: a ``JSONField`` is exempt — its value can legitimately be a
    list (e.g. ``DistinctionEffect.scaling_values``), so it passes through verbatim.
    """
    for field_name, value in list(fields.items()):
        if not isinstance(value, list):
            continue
        field = model._meta.get_field(field_name)  # noqa: SLF001
        location = source_path if source_path is not None else model._meta.label  # noqa: SLF001
        if not field.is_relation:
            from django.db.models import JSONField  # noqa: PLC0415

            if isinstance(field, JSONField):
                # A JSONField's value can legitimately BE a list (#3056:
                # DistinctionEffect.scaling_values) — natural-key resolution
                # only applies to relation fields, so pass it through and let
                # _coerce_scalar_fields / the DB layer validate it.
                continue
            msg = (
                f"{location}: {field_name!r} on {model._meta.label} is a list-valued "  # noqa: SLF001
                "field but not a relational one — natural-key resolution only "
                "supports FK-by-name values (a 1-element list)."
            )
            raise ContentError(msg)
        related_model = field.related_model
        from django.core.exceptions import (  # noqa: PLC0415
            ObjectDoesNotExist as _ObjectDoesNotExist,
        )

        try:
            fields[field_name] = related_model.objects.get_by_natural_key(*value)
        except related_model.DoesNotExist:
            msg = f"{location}: {field_name!r} {related_model.__name__} {value!r} not found."
            raise UnresolvedNaturalKeyError(msg) from None
        except _ObjectDoesNotExist as exc:
            # A nested FK resolution (inside get_by_natural_key →
            # _resolve_fk_arg) raises a DIFFERENT model's DoesNotExist —
            # not related_model.DoesNotExist. Catch the base class to
            # cover that case too.
            msg = (
                f"{location}: {field_name!r} {related_model.__name__} "
                f"{value!r} not found (nested: {exc})."
            )
            raise UnresolvedNaturalKeyError(msg) from None


def _pop_m2m_fields(model, fields: dict) -> dict[str, list]:
    """Pop many-to-many field values out of *fields*, keyed by field name.

    A many-to-many field with natural keys serializes as a LIST OF natural-key
    lists (e.g. ``"resonances": [["Insidia"], ["Ember"]]``, or ``[]`` when
    empty — Django's own serializer always emits the key, even for an
    untouched m2m). That value shape doesn't fit ``_resolve_natural_key_fields``,
    which resolves exactly one related instance per field (a to-one FK's
    natural key). Nor can it be passed through ``update_or_create``'s
    ``defaults``: assigning a many-to-many field requires an already-saved
    instance, so ``_upsert_fixture_object`` applies these via ``.set()`` after
    the row is upserted (see ``_resolve_m2m_fields``). Checking
    ``field.many_to_many`` (true only for ``ManyToManyField``, never for a
    ``ForeignKey``) keeps this purely structural — no reliance on the value's
    shape, unlike the FK-vs-non-relational check in
    ``_resolve_natural_key_fields``.

    Stale-field tolerance (#2474 review fix): a fixture field naming a
    removed/renamed model field makes ``get_field`` raise
    ``FieldDoesNotExist`` — NOT a ``FieldError`` subclass, so it would
    otherwise escape this function uncaught and crash the entire
    ``load_entries`` run for every object, not just the offending row (this
    function is called before ``_upsert_fixture_object``'s guarded
    try/except). A field that doesn't exist on the model definitely isn't an
    m2m field, so it's simply left in *fields* untouched — the existing
    schema-drift handling downstream (the ``FieldError``/``TypeError`` catch
    in ``_upsert_fixture_object``) skips that row with a diagnostic exactly
    as it already does for a stale field on a model with no m2m fields at
    all.
    """
    from django.core.exceptions import FieldDoesNotExist  # noqa: PLC0415

    m2m_fields: dict[str, list] = {}
    for field_name in list(fields):
        try:
            field = model._meta.get_field(field_name)  # noqa: SLF001
        except FieldDoesNotExist:
            continue
        if field.many_to_many:
            m2m_fields[field_name] = fields.pop(field_name)
    return m2m_fields


def _resolve_m2m_fields(
    model, m2m_fields: dict[str, list], source_path: Path | None
) -> dict[str, list]:
    """Resolve each m2m field's natural-key-list values into model instances.

    Mirrors ``_resolve_natural_key_fields``'s not-found handling (raises
    ``UnresolvedNaturalKeyError``, the one failure mode ``load_world_content``
    defers) but resolves a LIST of related instances per field instead of one.
    """
    resolved: dict[str, list] = {}
    for field_name, values in m2m_fields.items():
        field = model._meta.get_field(field_name)  # noqa: SLF001
        related_model = field.related_model
        location = source_path if source_path is not None else model._meta.label  # noqa: SLF001
        instances = []
        for value in values:
            from django.core.exceptions import (  # noqa: PLC0415
                ObjectDoesNotExist as _ObjectDoesNotExist,
            )

            try:
                instances.append(related_model.objects.get_by_natural_key(*value))
            except related_model.DoesNotExist:
                msg = f"{location}: {field_name!r} {related_model.__name__} {value!r} not found."
                raise UnresolvedNaturalKeyError(msg) from None
            except _ObjectDoesNotExist as exc:
                msg = (
                    f"{location}: {field_name!r} {related_model.__name__} "
                    f"{value!r} not found (nested: {exc})."
                )
                raise UnresolvedNaturalKeyError(msg) from None
        resolved[field_name] = instances
    return resolved


def _extract_natural_key(model, fields: dict, source_path: Path | None) -> dict:
    """Pop the natural-key fields from *fields* and return them as a lookup dict.

    For models with ``NaturalKeyMixin``, pops each field listed in
    ``NaturalKeyConfig.fields`` from *fields* (so they are NOT passed in
    ``defaults`` to ``update_or_create`` — passing them would be a no-op on
    UPDATE but would shadow the lookup on CREATE for auto-gen fields).

    For models WITHOUT ``NaturalKeyMixin``, raises ``ContentError`` naming
    the model and source file. The loader cannot upsert without a natural key
    — ``loaddata``'s pk-based INSERT is the only other option, and that path
    is unsafe for ``SharedMemoryModel`` (see ``load_entries`` docstring).
    """
    from core.natural_keys import NaturalKeyMixin  # noqa: PLC0415

    if not issubclass(model, NaturalKeyMixin):
        location = source_path if source_path is not None else model._meta.label  # noqa: SLF001
        msg = (
            f"{location}: model {model.__name__} lacks NaturalKeyMixin — "
            "cannot upsert by natural key. Add NaturalKeyMixin to the model "
            "or skip this fixture."
        )
        raise ContentError(msg)

    config = model.NaturalKeyConfig
    lookup: dict = {}
    for field_name in config.fields:
        if field_name not in fields:
            location = source_path if source_path is not None else model._meta.label  # noqa: SLF001
            msg = (
                f"{location}: natural-key field {field_name!r} not found in "
                f"fixture fields for {model.__name__}."
            )
            raise ContentError(msg)
        lookup[field_name] = fields.pop(field_name)
    return lookup


def _case_insensitive_lookup(model, lookup: dict) -> dict:
    """Return *lookup* with text components switched to ``__iexact``.

    Natural keys are case-insensitive (#2687), so the upsert must match an
    existing row regardless of casing. Kept separate from the create path: the
    plain ``lookup`` is what a newly created row is written with, preserving the
    fixture's own casing.
    """
    from core.natural_keys import _text_lookup_key  # noqa: PLC0415

    result = {}
    for field_name, value in lookup.items():
        field = model._meta.get_field(field_name)  # noqa: SLF001
        result[_text_lookup_key(field, field_name, value)] = value
    return result


def _find_existing_case_insensitive(model, lookup: dict):
    """Return the existing row matching *lookup* case-insensitively, or None.

    A hand-rolled get instead of folding this into ``update_or_create``
    (#2687): Django's ``update_or_create`` can't take an ``__iexact`` lookup -
    it drops ``LOOKUP_SEP`` keys when building the create-path params, so the
    row would be created with that field unset.

    Kept as its own function, scoped to ONLY the lookup (#2687 review) - a
    ``model.DoesNotExist`` raised from inside a custom ``save()`` override on
    the update path must not be misclassified as "row not found" and silently
    retried as a create.
    """
    try:
        return model.objects.get(**_case_insensitive_lookup(model, lookup))
    except model.DoesNotExist:
        return None


def _apply_or_create(model, existing, lookup: dict, fields: dict) -> tuple:
    """Apply *fields* to *existing*, or create a new row with the fixture's casing.

    Returns ``(instance, created)``. Split out of the old
    ``_get_or_create_case_insensitive`` (#3017) so the credited-row conflict
    check in ``_upsert_fixture_object`` can run between the lookup
    (``_find_existing_case_insensitive``) and the write - a conflict must
    never reach this function at all.
    """
    if existing is None:
        return model.objects.create(**lookup, **fields), True
    for field_name, value in fields.items():
        setattr(existing, field_name, value)
    existing.save()
    return existing, False


def fields_differing(model, instance, resolved_fields: dict) -> list[str]:
    """Names of fields in *resolved_fields* whose values differ from *instance*.

    Values must already be resolved/coerced (FKs are model instances, scalars
    are field-native types). FKs compare by pk via ``attname`` so an idmapper
    instance and a freshly resolved one never false-positive.
    """
    differing: list[str] = []
    for name, value in resolved_fields.items():
        field_obj = model._meta.get_field(name)  # noqa: SLF001
        if field_obj.is_relation:
            current = getattr(instance, field_obj.attname)
            incoming = value.pk if value is not None else None
        else:
            current = getattr(instance, name)
            incoming = field_obj.to_python(value)
        if current != incoming:
            differing.append(name)
    return differing


def _credited_conflicts(model, existing, fields: dict, resolved_m2m: dict) -> list[str]:
    """Differing field names when *existing* is a credited row, else [].

    Only a row that is both (a) an instance of a ``CreditedContent`` subclass
    and (b) actually has ``written_by`` set is guarded (#3017) - an
    uncredited row upserts exactly as before. The any-diff rule applies to
    every incoming field, not just prose: a mechanical/flag field differing
    freezes the row the same as a prose field, since the guard exists to
    protect a human's editorial pass over the whole row, not just its text.
    """
    from world.contributors.models import CreditedContent  # noqa: PLC0415

    if existing is None or not issubclass(model, CreditedContent):
        return []
    if existing.written_by_id is None:
        return []
    differing = fields_differing(model, existing, fields)
    for name, instances in resolved_m2m.items():
        current = set(getattr(existing, name).values_list("pk", flat=True))
        if current != {inst.pk for inst in instances}:
            differing.append(name)
    return differing


def _coerce_scalar_fields(model, fields: dict) -> None:
    """Normalize JSON-native scalar values into the types their model fields expect.

    ``json.loads`` only ever produces ``str``/``int``/``float``/``bool``/``None``/
    ``list``/``dict`` — types that happen to satisfy most Django field types
    unmodified (``CharField``, ``IntegerField``, ``BooleanField``, ``DateField``,
    ``DateTimeField`` and ``DecimalField`` all self-correct: their own
    ``get_prep_value``/``get_db_prep_value`` calls ``to_python`` internally).
    ``DurationField`` does not — its ``get_db_prep_value`` requires an actual
    ``timedelta`` and calls ``.days``/``.seconds`` on whatever it is given, so a
    still-a-string value blows up with a bare ``AttributeError`` deep in the SQL
    compiler (#2470: ``MissionTemplate.cooldown`` was the first content model
    field to hit this). Django's own fixture deserializer
    (``django.core.serializers.python.Deserializer``) avoids the whole class of
    bug by calling ``field.to_python(value)`` on every scalar field; this loader
    bypasses that deserializer entirely (it needs upsert-by-natural-key, not
    ``loaddata``'s pk-based insert — see the module docstring), so it has to redo
    the same per-field normalization here. Calling ``to_python`` on a value that
    is already the right type is a harmless no-op for every field above, so this
    runs unconditionally rather than special-casing ``DurationField``.

    Relational fields are skipped: a to-one FK's natural-key list has already
    been swapped for a real instance by ``_resolve_natural_key_fields`` by the
    time this runs, and m2m fields are popped out of *fields* before either
    function ever sees them. A fixture field naming a removed/renamed model
    field is left untouched here too (mirrors ``_pop_m2m_fields``'s stale-field
    tolerance) — the existing schema-drift handling downstream still catches it.
    """
    from django.core.exceptions import FieldDoesNotExist  # noqa: PLC0415

    for field_name, value in fields.items():
        if value is None:
            continue
        try:
            field = model._meta.get_field(field_name)  # noqa: SLF001
        except FieldDoesNotExist:
            continue
        if field.is_relation:
            continue
        fields[field_name] = field.to_python(value)


def _resolve_or_drop_credit_fields(
    model: type, fields: dict, source_path: Path | None, result: BuildResult
) -> None:
    """Resolve the four credit fields separately; drop a bad one instead of
    failing the row (#2980, Tehom's ruling).

    A credit is editorial metadata: who wrote or reviewed a row's prose. It has
    no bearing on whether the row itself is valid content, so it must never be
    able to cost the content it describes. Every OTHER FK-by-name or scalar
    field in this pipeline still fails (and skips) the whole row on a bad value
    - right for a field the row's own meaning depends on - but a misspelled
    ``written_by`` or a malformed ``written_on`` must not delete an entry's
    prose over a typo in a byline.

    Runs BEFORE ``_resolve_natural_key_fields``/``_coerce_scalar_fields`` (the
    general FK/scalar pass), and pops each of ``CREDIT_NAME_KEYS``/
    ``CREDIT_DATE_KEYS`` out of *fields* first, so the general pass never sees a
    credit field at all. A value that resolves cleanly is put straight back
    already resolved/coerced - identical to what the general pass would have
    done, so the happy path is unchanged. A value that fails is left OUT of
    *fields* entirely: "key absent" is already this module's convention for
    "leave this column alone" on ``update_or_create`` (see the module docstring
    on optional-field semantics), so a dropped credit never clears one already
    set on the row, and every other field on the row still loads normally.

    Failures are not silent: each is appended to ``result.skipped``, the same
    per-row diagnostic list the CLI (``tools/build_content_fixtures.py``) and
    the admin ("Load private content repo" button) already surface.

    A model that carries no ``key`` field at all (this function runs for every
    upsert, not only ``CreditedContent`` models) is left untouched, same
    schema-drift tolerance ``_coerce_scalar_fields`` already has - there is
    nothing credit-specific to resolve there, so it falls through to the
    general pass exactly as before this function existed.
    """
    from django.core.exceptions import (  # noqa: PLC0415
        FieldDoesNotExist,
        ObjectDoesNotExist,
        ValidationError,
    )

    location = source_path if source_path is not None else model._meta.label  # noqa: SLF001

    for key in CREDIT_NAME_KEYS:
        value = fields.get(key)
        if value is None:
            continue
        try:
            field = model._meta.get_field(key)  # noqa: SLF001
        except FieldDoesNotExist:
            continue
        related_model = field.related_model
        del fields[key]
        try:
            fields[key] = related_model.objects.get_by_natural_key(*value)
        except ObjectDoesNotExist:
            result.skipped.append(
                f"{location}: {model.__name__} credit {key!r} not applied - "
                f"{related_model.__name__} {value!r} not found. The row still "
                "loads; only the credit is missing."
            )

    for key in CREDIT_DATE_KEYS:
        value = fields.get(key)
        if value is None:
            continue
        try:
            field = model._meta.get_field(key)  # noqa: SLF001
        except FieldDoesNotExist:
            continue
        try:
            field.to_python(value)
        except ValidationError as exc:
            del fields[key]
            result.skipped.append(
                f"{location}: {model.__name__} credit {key!r} not applied - "
                f"{value!r} is not a valid date ({exc}). The row still loads; "
                "only the credit is missing."
            )


def _upsert_fixture_object(  # noqa: C901 — one branch per distinct skip reason, see docstring
    model: type,
    obj: dict,
    source_path: Path | None,
    result: BuildResult,
    *,
    defer_unresolved: bool = False,
) -> str:
    """Upsert one already-model-resolved fixture object.

    Returns ``"created"``, ``"updated"``, ``"skipped"``, or ``"deferred"``.
    Factored out of ``load_entries`` (#2448) so ``load_world_content``'s
    deferred-retry pass (after the grid bundles load) reuses this exact upsert
    body instead of a second hand-maintained copy. ``model`` is already
    resolved via ``apps.get_model`` — the stale-model-label skip stays at each
    call site, since that is a lookup failure that happens before any
    per-object upsert logic runs.

    Only ``UnresolvedNaturalKeyError`` defers, and only when
    ``defer_unresolved`` is true — every other failure mode (bad shape, stale
    field, constraint violation, or an unresolved FK when the flag is false)
    still lands in ``result.skipped`` with the exact same message text as
    before this function was factored out.
    """
    from django.core.exceptions import FieldError, ValidationError  # noqa: PLC0415
    from django.db import IntegrityError, transaction  # noqa: PLC0415

    from core.natural_keys import NaturalKeyConfigError  # noqa: PLC0415

    fields = dict(obj["fields"])
    # Strip pk if present — upsert is by natural key, not pk.
    fields.pop("pk", None)
    try:
        lookup = _extract_natural_key(model, fields, source_path)
    except ContentError as exc:
        result.skipped.append(str(exc))
        return OUTCOME_SKIPPED

    # Many-to-many values (#2474) can't be resolved/assigned the same way as a
    # to-one FK's natural key — pulled out here so _resolve_natural_key_fields
    # below never sees them, and applied via .set() after a successful upsert.
    m2m_fields = _pop_m2m_fields(model, fields)

    # Credit fields (#2980, Tehom's ruling) resolve on their own, separately
    # from and BEFORE every other FK/scalar field: an unresolvable written_by/
    # reviewed_by or a malformed written_on/reviewed_on is dropped and
    # diagnosed, never allowed to fail the whole row the way any other bad FK
    # or scalar still does below. See _resolve_or_drop_credit_fields.
    _resolve_or_drop_credit_fields(model, fields, source_path, result)

    # Resolve natural-key-list FK values in both the lookup (the natural-key
    # fields themselves) and the remaining defaults. Each except clause below
    # only sets skip_msg (never returns directly) so this function keeps a
    # single skip-vs-success branch at the end, rather than one return per
    # exception type (ruff PLR0911) — the only early return is the
    # UnresolvedNaturalKeyError-and-deferring case, which is a genuinely
    # distinct outcome ("deferred") from every other skip.
    created = False
    skip_msg: str | None = None
    instance = None
    resolved_m2m: dict[str, list] = {}
    try:
        _resolve_natural_key_fields(model, lookup, source_path)
        _resolve_natural_key_fields(model, fields, source_path)
        resolved_m2m = _resolve_m2m_fields(model, m2m_fields, source_path)
        _coerce_scalar_fields(model, fields)
        # Case-insensitive upsert (#2687): match an existing row regardless of
        # casing, but write a NEW row with the fixture's own casing. See
        # _find_existing_case_insensitive's docstring for why this can't be a
        # plain update_or_create call.
        existing = _find_existing_case_insensitive(model, lookup)
        # Credited-row guard (#3017): a row a human has credited (written_by
        # set) whose incoming values differ from what's on disk is left
        # untouched rather than silently overwritten - the only way back is
        # the admin's typed-confirmation delete-then-reload flow. An
        # uncredited row, or a credited row whose incoming values are
        # byte-for-byte identical, upserts exactly as before this guard.
        conflict_fields = _credited_conflicts(model, existing, fields, resolved_m2m)
        if conflict_fields:
            location = source_path if source_path is not None else model._meta.label  # noqa: SLF001
            key_display = ", ".join(str(v) for v in lookup.values())
            result.conflicts.append(
                f"{location}: {model.__name__} [{key_display}] is credited "
                "(written_by is set) and differs from the incoming entry on: "
                f"{', '.join(conflict_fields)}. The row was left untouched. To "
                "take the repo version, resolve it in admin (Load conflicts): "
                "delete the row with typed confirmation and it reloads from the corpus."
            )
            return OUTCOME_CONFLICT
        # A savepoint, because the whole load is one transaction and a refused row is skipped.
        with transaction.atomic():
            instance, created = _apply_or_create(model, existing, lookup, fields)
    except UnresolvedNaturalKeyError as exc:
        # Must be caught before the broader ContentError clause below (it's a
        # subclass) — this is the ONLY failure mode ever deferred.
        if defer_unresolved:
            return OUTCOME_DEFERRED
        skip_msg = f"{source_path}: {model.__name__} could not be loaded: {exc}"
    except NaturalKeyConfigError as exc:
        # Arity mismatch (wrong number of natural-key values). Must be caught
        # before the broader (ValueError, TypeError) clause below —
        # NaturalKeyConfigError IS a ValueError subclass, so without this
        # dedicated clause it would silently fall into the pk-based-FK-
        # reference branch and report the wrong skip reason (Sonar python:S1045
        # flagged the resulting dead tuple member once this line changed).
        skip_msg = f"{source_path}: {model.__name__} could not be loaded: {exc}"
    except (ValueError, TypeError) as exc:
        # A FK value that is a raw integer (pk-based fixture) rather than a
        # natural-key list causes a ValueError on assignment. These fixtures
        # can't be upserted by natural key — skip.
        skip_msg = (
            f"{source_path}: {model.__name__} could not be loaded "
            f"(likely pk-based FK reference): {exc}"
        )
    except (ContentError, FieldError, ValidationError) as exc:
        # FK resolution failure or schema drift. ContentError covers every
        # OTHER re-raised failure from _resolve_natural_key_fields (the
        # non-relational-list-field case) plus _extract_natural_key's own
        # errors; FieldError covers fixture fields that no longer exist on
        # the model. ValidationError covers a scalar value
        # ``_coerce_scalar_fields`` can't parse into its field's type (e.g. a
        # malformed duration string).
        skip_msg = f"{source_path}: {model.__name__} could not be loaded: {exc}"
    except model.DoesNotExist as exc:
        # The model's own DoesNotExist. The case-insensitive get()/create()
        # miss above is handled inline (that's the expected create path), so
        # this clause only fires for some OTHER DoesNotExist raised by this
        # model during the try block — defensive, not a known live path today.
        skip_msg = f"{source_path}: {model.__name__} could not be loaded (lookup failed): {exc}"
    except IntegrityError as exc:
        # DB constraint violation (e.g. a unique constraint on a
        # non-natural-key field that the fixture data violates). The record
        # can't be loaded — skip it.
        skip_msg = (
            f"{source_path}: {model.__name__} could not be loaded (constraint violation): {exc}"
        )

    if skip_msg is not None:
        result.skipped.append(skip_msg)
        return OUTCOME_SKIPPED
    for field_name, instances in resolved_m2m.items():
        getattr(instance, field_name).set(instances)
    return OUTCOME_CREATED if created else OUTCOME_UPDATED


def resolve_fixture_model(model_key: str) -> type[models.Model]:
    """Thin readability wrapper over ``core.app_domains.resolve_model_by_name``.

    The real name->model resolution lives in ``core.app_domains`` (not here)
    because it's needed in three places — fixture loading (this module), the
    admin pin/exclude toggles, and content export — and duplicating it per
    call site would be exactly the sprawl this refactor exists to remove.
    """
    from core.app_domains import resolve_model_by_name  # noqa: PLC0415

    return resolve_model_by_name(model_key)


def load_entries(
    result: BuildResult, *, defer_unresolved: bool = False
) -> tuple[int, int, list[tuple[dict, Path | None]]]:
    """Upsert built objects into the database; returns (created, updated, deferred).

    Deliberately NOT ``loaddata``: SharedMemoryModel's identity map
    intercepts construction-by-pk and returns the cached old instance,
    silently discarding a fixture's new field values — so natural-key
    loaddata can INSERT but never UPDATE idmapper models (verified
    cross-process, #944). ``update_or_create`` mutates the live instance
    explicitly, which the identity map handles correctly. The emitted
    fixture JSON remains valid for FRESH-database seeding (pure inserts).

    Handles two sources of objects in ``result.fixtures``:

    - **YAML frontmatter entries** (built by the per-domain builders) — use
      ``name`` as the natural key (every frontmatter domain's model has a
      DB-unique ``name``).
    - **Raw fixture JSON** (loaded by ``build_fixture_json``) — resolve the
      natural key from the model's own ``NaturalKeyConfig.fields`` via
      ``_extract_natural_key``, so models with composite keys (e.g.
      ``ConditionStage`` keyed on ``condition`` + ``stage_order``) work too.

    Both paths share the same ``_resolve_natural_key_fields`` pass for FK
    natural-key-list values, via the per-object ``_upsert_fixture_object``.

    Model resolution goes through ``resolve_fixture_model``, which resolves by
    model *name* and ignores the label half of ``obj["model"]`` entirely — a
    fixture written under a since-renamed app label still loads (#2906
    collapsed every first-party app label into ``arxii``). Only a genuinely
    unknown model name (renamed or removed) is skipped, with a warning written
    to ``result.skipped`` — the load does not fail, but the skip is visible to
    the operator.

    ``defer_unresolved`` (#2448): when true, returns a THIRD tuple element —
    ``deferred``, a list of ``(obj, source_path)`` pairs that failed only on
    an ``UnresolvedNaturalKeyError`` (a natural-key FK target that doesn't
    exist YET, e.g. a room the grid bundles haven't imported). Every other
    failure mode still lands in ``result.skipped`` exactly as when the flag
    is false (the default) — this method's return shape and every skip
    message are otherwise byte-for-byte identical to before this flag
    existed. ``load_world_content`` is the only caller that sets it; it
    retries the deferred pairs to a FIXED POINT after the grid bundles have
    loaded — repeated passes until a pass makes no further progress (#2474
    review fix), not just a single retry — since a deferred object can itself
    depend on another deferred object (e.g. a ``Technique`` naming a ``Gift``
    that was ALSO deferred).

    When ``defer_unresolved`` is false the ``deferred`` element is an empty
    list — the tuple shape is always ``(created, updated, deferred)``.

    Requires Django to be configured; imports are deferred so the module
    stays import-safe for pure validation.
    """
    created_count = 0
    updated_count = 0
    deferred: list[tuple[dict, Path | None]] = []

    # ContentContributor rows load before everything else. Credit fields are
    # the one drop-not-defer resolution path (#2980: a bad byline drops the
    # credit, never the row), so an entry whose ``written_by`` names a
    # contributor that loads LATER in this same pass would lose its credit on
    # the first load and only pick it up on the next one - which on a fresh
    # database (the Big Button presses once) means silently uncredited rows.
    # The markdown domains build before the raw fixture JSON, so without this
    # reorder every frontmatter credit hits exactly that window. Contributors
    # are dependency-free by design (ADR-0010), so hoisting them is safe.
    def _contributors_first(item: tuple[str, list[dict]]) -> bool:
        _, objects = item
        return not all(obj.get("model", "").endswith(".contentcontributor") for obj in objects)

    for output_path, objects in sorted(result.fixtures.items(), key=_contributors_first):
        paths = result.source_paths.get(output_path, [])
        for obj, source_path in zip(objects, paths, strict=False):
            try:
                model = resolve_fixture_model(obj["model"])
            except LookupError:
                result.skipped.append(
                    f"{source_path}: stale model {obj['model']!r} (renamed or removed) — skipped."
                )
                continue
            outcome = _upsert_fixture_object(
                model, obj, source_path, result, defer_unresolved=defer_unresolved
            )
            if outcome == OUTCOME_CREATED:
                created_count += 1
            elif outcome == OUTCOME_UPDATED:
                updated_count += 1
            elif outcome == OUTCOME_DEFERRED:
                deferred.append((obj, source_path))
            # OUTCOME_SKIPPED / OUTCOME_CONFLICT: message already appended to
            # result.skipped / result.conflicts - no counter to bump.
    return created_count, updated_count, deferred


@dataclass
class WorldLoadResult:
    """Outcome of ``load_world_content``'s full content-fixtures + grid load (#2448).

    ``created``/``updated`` are the FINAL counts after the deferred-retry
    passes (plural — retried to a fixed point, #2474 review fix) — an object
    that resolved on any retry pass counts as created/updated here, not
    separately. ``deferred_resolved`` is how many of those came from a retry
    pass (visibility into how much the content-then-grid ordering mattered
    this run). ``skipped`` is the terminal skip list: an object still
    unresolved after retrying stopped making progress is a genuine gap, not a race.
    ``conflicts`` is separate from ``skipped``: a credited row (written_by
    set) whose incoming values differ was left untouched (#3017) - not a
    corpus-health failure, just a row waiting on the admin delete-then-reload
    flow to take the repo's version.
    ``renames_applied`` (#3162) lists every corpus rename ``apply_content_renames``
    applied THIS run, ``"Model: Old -> New"`` per entry - empty on a run where
    every directive was already applied or there was no ``RENAMES.json``.
    """

    created: int
    updated: int
    grid: GridImportResult
    skipped: list[str]
    deferred_resolved: int
    conflicts: list[str]
    renames_applied: list[str] = field(default_factory=list)


def _retry_deferred(
    deferred: list[tuple[dict, Path | None]], result: BuildResult
) -> tuple[int, int, int]:
    """Retry deferred fixture objects to a fixed point (#2474/#2486).

    A single retry pass is not enough: catalog fixtures chain natural-key
    dependencies ≥ 2 levels deep against alphabetical load order (grant →
    technique → gift → resonance), so each pass runs with deferral ON until a
    pass resolves nothing new (each productive pass strictly shrinks the
    list — bounded, no retry knob). One final pass with deferral OFF then
    turns every still-blocked object into a terminal, diagnosed entry in
    ``result.skipped`` instead of looping forever.

    Module-level (not nested in ``load_world_content``) so the multi-pass
    behavior is directly unit-testable. Returns
    ``(created, updated, deferred_resolved)``.
    """
    created = updated = deferred_resolved = 0

    def _retry_pass(
        pending: list[tuple[dict, Path | None]], *, defer_unresolved: bool
    ) -> list[tuple[dict, Path | None]]:
        """One pass over *pending*; returns the objects still deferred."""
        nonlocal created, updated, deferred_resolved
        still_pending: list[tuple[dict, Path | None]] = []
        for obj, source_path in pending:
            try:
                model = resolve_fixture_model(obj["model"])
            except LookupError:
                result.skipped.append(
                    f"{source_path}: stale model {obj['model']!r} (renamed or removed) — skipped."
                )
                continue
            outcome = _upsert_fixture_object(
                model, obj, source_path, result, defer_unresolved=defer_unresolved
            )
            if outcome == OUTCOME_CREATED:
                created += 1
                deferred_resolved += 1
            elif outcome == OUTCOME_UPDATED:
                updated += 1
                deferred_resolved += 1
            elif outcome == OUTCOME_DEFERRED:
                still_pending.append((obj, source_path))
            # OUTCOME_SKIPPED / OUTCOME_CONFLICT: message already appended to
            # result.skipped / result.conflicts. A conflict is terminal on
            # first detection (the guard runs only after every FK resolved),
            # so it is never re-deferred here - it falls through exactly like
            # OUTCOME_SKIPPED, not appended to still_pending.
        return still_pending

    pending = deferred
    while pending:
        next_pending = _retry_pass(pending, defer_unresolved=True)
        if len(next_pending) == len(pending):
            # Fixed point: this pass resolved and skipped nothing — every
            # remaining object is still blocked for the same reason. One
            # last pass with deferral off turns each into a terminal,
            # diagnosed skip instead of looping forever.
            _retry_pass(next_pending, defer_unresolved=False)
            break
        pending = next_pending

    return created, updated, deferred_resolved


def _apply_renames_for_model(model: type[models.Model], mapping: dict) -> list[str]:
    """Apply one model's ``{"Old Name": "New Name", ...}`` rename mapping.

    Extracted from ``apply_content_renames`` (S3776) — same idempotent
    rename-by-natural-key loop, same behavior, just named on its own.
    """
    applied: list[str] = []
    for old_name, new_name in mapping.items():
        if model.objects.filter(name__iexact=new_name).exists():
            continue
        try:
            instance = model.objects.get(name__iexact=old_name)
        except model.DoesNotExist:
            continue
        instance.name = new_name
        instance.save()
        applied.append(f"{model.__name__}: {old_name} -> {new_name}")
    return applied


def apply_content_renames(content_root: Path) -> list[str]:
    """Apply corpus rename directives from ``<content_root>/fixtures/RENAMES.json``.

    A no-cruft rename mechanism: renaming a content row (e.g. a Language) in the
    lore repo would otherwise leave the OLD name orphaned in anyone's dev database
    until a fresh load happens to re-key it - and ``load_entries``' upsert never
    renames a row on its own (it only creates or updates by natural key). This
    directive closes that gap by applying the rename directly.

    Shape: ``{"<app_label.model>": {"Old Name": "New Name", ...}}``. Model
    resolution goes through ``resolve_fixture_model`` (label-agnostic, same as
    ``load_entries``). For each entry: a row whose single-field natural key
    matches ``Old`` is renamed to ``New`` UNLESS a row already named ``New``
    exists (idempotent - a second run over an already-applied rename, or one
    where the operator already hand-renamed the target, is a no-op) or no row
    named ``Old`` exists (nothing to rename). Only single-field ``"name"``
    natural keys are supported (``NaturalKeyConfig.fields == ["name"]``); a
    directive naming a composite-natural-key model raises ``ContentError`` -
    fail loud rather than silently skip, since a composite-key rename would
    need more than a bare string pair to identify the row anyway.

    Absent ``RENAMES.json`` returns an empty list. A malformed JSON file also
    raises ``ContentError``. Requires Django to be configured (delegates to
    ``resolve_fixture_model``); import deferred so this module stays
    import-safe for pure validation callers that never load.
    """
    renames_path = content_root / "fixtures" / RENAMES_FILENAME
    if not renames_path.is_file():
        return []

    try:
        directives = json.loads(renames_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        msg = f"{renames_path}: malformed RENAMES.json: {exc}"
        raise ContentError(msg) from exc

    from core.natural_keys import NaturalKeyMixin  # noqa: PLC0415

    applied: list[str] = []
    for model_key, mapping in directives.items():
        try:
            model = resolve_fixture_model(model_key)
        except LookupError as exc:
            msg = f"{renames_path}: {exc}"
            raise ContentError(msg) from exc

        field_names = model.identity_fields() if issubclass(model, NaturalKeyMixin) else None
        if field_names != ["name"]:
            msg = (
                f"{renames_path}: {model.__name__} has a composite or non-'name' "
                f"natural key ({field_names!r}) - RENAMES.json only supports "
                "single-field 'name' natural keys."
            )
            raise ContentError(msg)

        applied.extend(_apply_renames_for_model(model, mapping))
    return applied


def content_models_with_rows() -> list[str]:
    """The ``CONTENT_MODELS`` labels whose table has a row. Empty means a new database."""
    from core_management.content_export import CONTENT_MODELS  # noqa: PLC0415

    return sorted(
        label for label in CONTENT_MODELS if resolve_fixture_model(label).objects.exists()
    )


def refusal_to_load() -> str | None:
    """Why the content repo may not be loaded into this database, or None (ADR-0238)."""
    labels = content_models_with_rows()
    if not labels:
        return None
    return (
        f"This database already has content ({', '.join(labels[:3])}), so the content repo "
        "was not loaded. A load replaces what staff wrote, so it only runs on an empty "
        "database. To refresh a developer's copy, run `just pull-prod`."
    )


def load_world_content(content_root: Path) -> WorldLoadResult:
    """Sequence renames -> content fixtures -> grid -> deferred retry (#2448, #3162).

    Start a load with ``world.seeds.database.load_content_into_empty_database``, which
    refuses a database that has content. This function overwrites.

    Closes the circular dependency between content fixtures and the grid:
    e.g. a ``StartingArea`` fixture's ``default_starting_room`` names a room
    by its ``RoomProfile`` natural key (``fixture_key``), but that room only
    exists once the grid bundles (Task 4's ``load_grid_bundles``) import —
    and the grid bundles are a separate file tree from the content fixtures.
    Neither can safely load first if the other's target might not exist yet,
    so this driver:

    0. Applies ``apply_content_renames`` FIRST, before anything else loads —
       a rename must land before the fixtures below try to create/update rows
       under either the old or new name, or the two would race for identity.
    1. Builds + loads the content fixtures with ``defer_unresolved=True`` —
       an unresolved natural-key FK target (only that failure mode) is queued
       instead of skipped.
    2. Loads the grid bundles (creating the rooms/areas/exits those FK
       targets may have named).
    3. Retries the deferred set inside step 2, once the rooms exist and before
       the clue and anchor rows: a portal anchor names its kind, and that kind
       may name a hub room (#6274). It retries to a FIXED POINT (#2474 review
       fix), not just once: a multi-hop chain (e.g. ``PathGiftGrant.starter_techniques`` names
       a ``Technique``, which itself names a ``Gift`` that was ALSO deferred)
       can need more than one retry pass to fully resolve, since alphabetical
       file order can attempt the grant before the technique it depends on
       even within the retry set. Each pass keeps ``defer_unresolved=True`` so
       a still-blocked object stays queued rather than skipping early; the
       pass loops while it makes progress (the deferred set shrinks — either
       something resolved or a genuinely different failure permanently
       skipped it). Once a pass resolves/skips nothing new, one final pass
       runs with ``defer_unresolved=False`` so every object still stuck lands
       in ``skipped`` with a diagnostic — exactly the same terminal shape as
       today's single-pass skip, just reached only once retrying stops paying off.

    Requires Django to be configured (delegates to ``build_all``/
    ``load_entries``/``load_grid_bundles``, all of which need it); imports of
    those are deferred so this module stays import-safe for pure validation
    callers that never load.
    """
    from core_management.grid_import import load_grid_bundles  # noqa: PLC0415

    renames_applied = apply_content_renames(content_root)

    result = build_all(content_root)
    created, updated, deferred = load_entries(result, defer_unresolved=True)
    deferred_resolved = 0

    def retry_deferred() -> None:
        nonlocal created, updated, deferred_resolved
        retry_created, retry_updated, deferred_resolved = _retry_deferred(deferred, result)
        created += retry_created
        updated += retry_updated

    grid = load_grid_bundles(content_root, rooms_loaded=retry_deferred)

    return WorldLoadResult(
        created=created,
        updated=updated,
        grid=grid,
        skipped=result.skipped,
        deferred_resolved=deferred_resolved,
        conflicts=result.conflicts,
        renames_applied=renames_applied,
    )


def write_fixtures(result: BuildResult, src_root: Path) -> list[Path]:
    """Write fixture JSON files under ``src_root``; returns written paths.

    Output dirs are inside the gitignored ``**/fixtures/`` tree — generated
    artifacts, never committed; the content repo is the durable source.
    """
    written: list[Path] = []
    for rel_path, objects in result.fixtures.items():
        out = src_root / rel_path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(objects, indent=2, ensure_ascii=False) + "\n", "utf-8")
        written.append(out)
    return written

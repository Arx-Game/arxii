# Web Admin - Reference

Reference detail moved verbatim from `CLAUDE.md` in this folder (#5486): what each admin page,
builder and dashboard does, its files, URLs, tests and change history. Rules and traps stay in
`CLAUDE.md`; a few of their sentences are repeated here in place. The system docs are
`docs/systems/content-authoring.md` and `docs/systems/tuning.md`.

# Web Admin - Django Admin Customizations


## Import hub (#5001) and the Export/Import System

**Purpose:** the header's **Import Data** button opens one page (`_import/` → `admin_import_hub`,
`web/admin/import_hub/views.py`, `templates/admin/import_hub.html`; `staff_member_required`)
listing every way authored content comes in, each with its own preview and confirm: the table
pastes (superuser-only cards: distinctions, `admin_distinction_paste`; place names,
`admin_place_name_paste`; a grid, `admin_grid_paste`), the JSON fixture upload (`admin_import_upload`, unchanged, labelled
disaster recovery because its merge/replace can overwrite credited rows, ADR-0201), and the
private content-repo load (`admin_content_load`, empty databases only). Game Setup's import
links point at the hub.


- **Place names from a table** - `web/admin/import_hub/place_names.py` (`place_name_paste`,
  template `import_hub/place_names.html`): `culture | name | weight` rows; the culture is
  resolved case-insensitively and must exist (unknown or ambiguous is an error); a dash in a
  name, a name over 100 characters, or a weight outside 1 to 1000 is an error; a name already a
  PLACE entry on that culture (matched case-insensitively; the note names the spelling that
  exists), or repeated earlier in the table, is skipped; a name a `Title` bears creates with a note (the layout tool skips it at
  draw). Create writes one transaction and one admin `LogEntry` per culture. This is how the
  banks reach production; `world/seeds/place_names.py` loads them on an empty database.

- **Grid from a table** (#5866) - `web/admin/import_hub/grid.py` (`grid_paste`, `admin_grid_paste`,
  template `import_hub/grid.html`): `area`, `room` and `exit` rows, told apart by the first cell. The
  page lists each kind's columns. An area is found by its `slug` and a room by its `fixture_key`
  (`area-slug/room-slug`). One that exists is skipped; an exit row makes the pair, there and back.
  Errors: a name that resolves to nothing, a map square already taken, a way out already in use, an
  area no smaller than its parent, an area staff did not build. Rooms go through
  `grid_services.create_room` as AUTHORED drafts, open-air when marked outdoors. The "Open the new
  rooms to players now" box publishes them, and owned buildings that waited for a street open on
  the new ones (`open_waiting_ways_in`). Creates wait for each other, so a double press makes one
  grid. A slug or key used twice in one table is an error. The preview makes four queries however long the table
  is. One admin `LogEntry` per area counts its rooms and exits. This is how a city's outline reaches production; its text never
  enters this repository.

**Export Data** (the header's other button) saves game configuration as a portable JSON
fixture; the fixture upload on the hub loads one.

## Game Setup Hub (#1333)

**Purpose:** Superuser-only landing page for a freshly-cloned Arx instance — the "can I configure an Arx pls ty??" entry point. Wayfinding for the clone→seed→tweak→export flow plus a per-cluster content inventory so a new host can see what their game contains and where the gaps are.

**Location:** Header link ("Game Setup") visible to superusers, next to the "Load sane defaults" Big Button. The Big Button's post-seed redirect lands here.

- `game_setup_views.py` — `game_setup` view; `@staff_member_required` + superuser gate (same gate as the Big Button, ADR-0022). Read-only.
- `templates/admin/game_setup.html` — extends `base_site.html`. Three regions: (1) the flow (Seed defaults → Author content → Load private content repo → Tune mechanics [#1221] → Monitor live game → Export/Import), (2) a per-cluster content inventory table with live row counts (via `seeded_models_by_cluster()`), (3) "Jump to authoring" links named for eight content sub-packages, each to the one `arxii` app page.
- URL: `_game_setup/` → name `admin_game_setup`.

### External Content-Repo Load (#1220)

**Purpose:** superuser button to build + upsert the maintainers' private
content repository (never named here; located via the `CONTENT_REPO_PATH` env
var, already loaded into the process by the `arx` CLI's dotenv handling) into
the database. Mirrors the seed button's confirm/run shape but is an upsert
(`update_or_create` by natural key), not create-if-missing — the confirm page
copy says so.

- `content_load_views.py` — `content_load_confirm` (GET) + `content_load_run`
  (POST, superuser-only), which drive
  `core_management.content_fixtures.load_world_content` the same way
  `tools/build_content_fixtures.py --load` does. Content-repo path resolution
  (`resolve_content_root()` — env lookup + directory check, also used by
  `game_setup_views.game_setup` for the `content_repo_configured` flag) lives
  in `core_management.content_repo`, the canonical location shared by every
  export/push/load call site (#2448).
- `templates/admin/content_load_confirm.html` — mirrors `seed_confirm.html`.
- URLs: `_content_load/` → `admin_content_load` (GET confirm);
  `_content_load_run/` → `admin_content_load_run` (POST run).
- The Game Setup hub shows a "Load content repo" link when configured, else a
  hint to set `CONTENT_REPO_PATH` in `src/.env` (the Import Data hub's fixture
  upload remains the path for ad-hoc fixture files either way).

### Reviewed delete (#4064)

**Purpose:** Django's delete view stops at a `PROTECT` link and offers nothing. For a
row staff deliberately want gone (a placeholder organization that owns a domain, is
liege to a house and is named by a template) that was a dead end, and `Domain` and
`FealtyEdge` had no admin page to go to. `ReviewedDeleteMixin`
(`web/admin/reviewed_delete.py`) turns the dead end into a plan a superuser decides
row by row; `PROTECT` itself is untouched, so every other delete path (shell,
services, the inline tickbox, the bulk action) is still refused.

- **The plan** - `build_delete_plan(root, choices, admin_site)` runs Django's own
  `NestedObjects` on the root, then on each blocking row chosen for delete, round by
  round to a fixpoint, so a chosen row's cascade joins "deleted with it" and its own
  protectors join the blocking list. Each `BlockingRow` carries its links (the
  `PROTECT` fields pointing at rows being removed), whether detach is offered (every
  link nullable AND a copy of the row with them cleared passes `clean()` +
  `validate_constraints()`; the identity-mapped instance is never mutated), its choice,
  and whether the cascade already removes it (`forced`). Never stored: rebuilt from
  the posted `choice-<app.model:pk>` fields on every request, so a row added between
  review and confirm shows up undecided and refuses the confirm.
- **The view** - `delete_view` defers to the stock view for a non-superuser, a row
  nothing blocks, or a missing delete permission. Otherwise GET and POST `review=update`
  render `admin/reviewed_delete_confirmation.html` (extends
  `admin/delete_confirmation.html`, overrides `delete_protected`, links `forms.css`
  itself, #3667); POST `review=confirm` refuses (re-render, nothing written) on an
  undecided row, a choice not offered for its row, or a typed name that is not the row's
  `name`; else in one `transaction.atomic()`: clear detached links, delete chosen rows
  deepest round first through `delete_blocking_row` (overridable: `OrganizationAdmin`
  routes a `FealtyEdge` through `release_fealty`), delete the root, one `LogEntry` per
  row touched. A `ProtectedError`/`IntegrityError` inside rolls back and re-renders.
- **Applied to** `OrganizationAdmin` only. Applying it to another admin is one mixin.
- **The society page's inline** (`OrganizationInline.get_formset`) keeps Django's
  refusal for a ticked blocked row and ends the message with a link to that
  organization's delete view, `target="_blank"` so the society's unsaved edits stay.
- **Domain and fealty pages** - `DomainAdmin` (owner autocomplete, holdings inline, no
  add: domains are minted by `create_domain`/`plant_rung`) and `FealtyEdgeAdmin` (no
  add: oaths are sworn by `swear_fealty`; delete goes through `release_fealty`) in
  `world/societies/admin.py`.
- Tests: `web/admin/tests/test_reviewed_delete.py` (the liege journey through the
  HTTP views, the refusals, the inline link, the two pages). Decision record:
  ADR-0326.


- **Keep** - a `CacheGuard` (same module; also the Soulfray Stage Builder's) is set for the
  length of each admin POST in a `ContextVar`, since Django calls the binding hooks from
  inside its own view. `_create_formsets` keeps the change form's row and every inline row
  once bound and before any validates; the list edit's formset (`get_changelist_formset`)
  keeps its rows in `full_clean` before validating. A kept row's column values and
  `_state.fields_cache` are copied; a row kept while unsaved is only remembered.
- **Restore** - on the same objects, so a row that already held the instance reads the stored
  values too: after a refused change form renders (`render_change_form` on a POST is reached
  only on a refusal; the page shows the posted values first), after a refused list edit
  renders (a `TemplateResponse` instead of the redirect), and after any exception out of the
  POST (Django's `transaction.atomic` has rolled the database back; a list-edit POST gets
  one transaction of its own around the whole view, since Django's covers only the save
  loop). A row the failed save had created and cached is evicted, a one-to-one target a
  form picked loses the back-pointer the pick cached on it, and a row the failed save
  deleted loses its `_is_deleted` mark. `restore` is idempotent.
- **Guard** - `web/admin/tests/test_refused_save_restore.py` walks the live registry and fails
  for any admin over shared rows without the mixin (so an admin put in the registry around
  `register` is caught). Journeys: `integration_tests/test_refused_admin_saves_journeys.py`
  (an inline refusal on the codex entry page, a blank name on the Path page then the
  corrected save, a held known-technique row after a refused Technique save, a save that
  raises part way, a refused Tradition list edit, a list edit that raises after writing,
  a refused rename on Evennia's object page). Decision record: ADR-4626. Reviewer:
  `tools/agents/idmapper-form-binding-reviewer.md`.


### Combat roles panel on the front page (#4857, slice 1 of #4843)

`ArxAdminSite.index` adds `combat_roles_links` (`web/admin/combat_roles.py`), and
`templates/admin/index.html` draws it as the first app group, above Pinned: Vow pages (a
`RowPicker` select of every vow and an Open button, GET to `admin_vow_builder_pick`,
superusers only, #4880), Covenant roles,
Vow perks, Thread perks, Vow added effects, Vow situational perks, Combat styles, Conditions and
Properties (each with its row count), the perk refund cost (the `ThreadPerkConfig`
singleton's change page, or its list with the default before the row exists; a GET never
creates it), and Missing combat content (`admin_combat_content`, superusers only, its note
"N open flags", #4906). A row whose page would refuse the viewer (no view or change permission on its model) is left out. A row holds any number of
`RowPicker`s (`CombatRolesLink.pickers`); the Combo map row (#4891) has no page of its own (blank
`url`) and holds a property picker and a condition picker, each shown only to staff who can view
that model (`combat_roles.can_view`). The Kit view row (#4918) is the same shape: no page of
its own, one `RowPicker` of every character holding a live primary vow (sheet pk and
character name, one query), shown to staff who can view `CharacterSheet`, note "one
character, read only". Every combat role authoring page belongs
here, so staff never hunt for one (owner ruling 2026-11-01). Tests:
`tests/test_combat_roles_panel.py` follows every link.

### The page list shows the pages in use (#5600)

Previously the front page and the sidebar listed every registered page, about 870. Now
they list the pages in use, and every other page is one search or one link away.

- **In use** - a pinned page (`AdminPinnedModel`, shared by all staff), or a page the
  signed-in account added, changed or deleted a row on in the last 90 days
  (`pages_in_use.RECENTLY_USED_DAYS`). The saves are read from Django's `LogEntry` with
  one query per list build (`pages_in_use.recently_saved_on`). A row of an Evennia table is
  saved as its typeclass, which has no page; that save counts for the table's page. An account with nothing
  pinned and nothing saved on has every page in use.
- **Marked** - `get_app_list` calls `pages_in_use.mark_pages_in_use`, which sets
  `model["in_use"]` on every page before blocks are folded. `each_context` adds
  `some_pages_hidden`.
- **Front page** - `templates/admin/index.html` draws every page inside `#page-list`
  and gives a row `page-in-use` when it is. `arx_admin.css` hides the other rows, and a
  block or group with none left, while `#page-list` has the class `only-in-use`. The
  link "All pages" is `?all=1`, which draws the list without that class, so it needs no
  script; the link then reads "Pages I use".
- **Front page search (#5623)** - the box "Find a page" (`#page-search`) is the first
  thing on the page, above the Combat roles panel and every group. It searches every
  page by name, in use or not. While it holds text, `arx_admin.js` lists the matches in
  one block right under it (`#page-matches`, headed "Matches"): each match is a copy of
  its row with its Add and Change links and the name of its block. A name that starts
  with the text comes first, and a shorter name before a longer one. A pinned page is
  listed once, under its own block. The groups below stay as they are, so a match shows
  whether or not its group is folded. Nothing matching reads "No page has that in its
  name."
- **Sidebar** - `templates/admin/nav_sidebar.html` and `templates/admin/app_list.html`
  are Django's own with the same marks. The page a person is on always shows
  (`current-model`). While Django's filter box holds text, the script takes
  `only-in-use` off the sidebar, so the filter searches every page. "All pages" under
  the box opens the front page's full list.
- **Not changed** - the app page (`/admin/arxii/`) lists everything. No page is
  unregistered and no permission changes.
- The pinned block is headed "Pinned" and the list page's button reads "Pin" or "Unpin";
  they read "Recent" and "Pin to Recent" before, which would now be taken for the
  recently used pages. The block's key is still `_recent`.
- Tests: `tests/test_pages_in_use.py`.

### Front page groups and folded blocks

The front page (and the sidebar) draws one block per first-party sub-package, split out of
the single `arxii` app by `core.app_domains.domain_of`, plus one per separate installed
app. `ArxAdminSite` (`web/admin/__init__.py`) sorts and folds them with three tables:

- **`APP_GROUPS`** lists each block key under one of eight groups, and `GROUP_NAMES` gives
  the headings and the order they are drawn in: Characters, Magic and faith, Combat and
  rules, Society and economy, Grid, Stories and play, Players and safety, System. A block
  listed nowhere is drawn in "Other" at the end. A new sub-package with an admin page must
  be added to a group: `test_every_block_on_the_front_page_has_a_group` fails until it is.
- **`BLOCK_MERGES`** folds a small block into a neighbour's block (`messengers` and
  `boards` into `channels`; `objects`, `scripts`, `comms`, `sites` and others into `server`;
  `realms` into `societies`). Evennia's `comms` sits in Server and not in Communication
  because its `ChannelDB` is also titled "Channels": no block may list one name twice, and
  the front page test fails for a fold that makes it so. The folded block is not drawn and takes the holding block's
  group. `_merge_blocks` makes the holding block when the viewer can see none of its own
  models, so a folded model is never dropped.
- **`BLOCK_NAMES`** gives a block its heading where the titled key would misread ("GM") or
  where the block holds more than its key names ("Communication", "Currency and Estates").


### Save as new on every change form (#4094)

`web/admin/apps.py:_enable_save_as_new` sets `save_as = True` on every registered
admin for an `arxii` model at ready(), beside the other registry-wide extras. Django
then swaps the change form's "Save and add another" for **"Save as new"**: the form is
posted as it stands, inlines included, and a new row is made from it, so entering rows
that differ by one field is "change the field, Save as new" (Arx I had it on). The add
form keeps "Save and add another" (next section). An admin whose `has_add_permission`
is False never shows the button; Evennia's and Django's own admins keep their defaults.
Tests: `tests/test_save_as_new.py`.


### Save and add another keeps the saved row's values (#5594)

Previously "Save and add another" on an add form saved the row and opened an empty add
form, so a run of similar rows that starts on the add form was typed out in full each
time. Now it opens the add form again holding the saved row's values, with one filled-in
row for each row the saved row's inlines hold, so the next row is "change the field,
save".

`web/admin/add_another.py:AddAnotherKeepsFieldsMixin`, which `ArxAdminSite.register`
puts first in the MRO of every admin for an `arxii` model (the set "Save as new"
covers) through `web.admin.with_mixin_first`, the one helper that also builds the
refused-save restore and credit defaults admins:

- `response_add` adds `?_copy_of=<pk of the saved row>` to the button's redirect.
- `get_changeform_initial_data` fills the form from that row (`model_to_dict`), and
  `get_formsets_with_inlines` gives each inline one extra form per row under it, on a
  GET only. The post that follows is an ordinary add: no row is bound to an existing
  one, so nothing saved before is touched.
- A row the viewer may not view or change, and a `_copy_of` that names no row, open an
  empty form. The "Add" links never carry the parameter.

What is and is not carried: every editable model field on the form; a unique field
comes back filled in and Django refuses the save until it is changed. Not carried:
credit, which is on no form and is set for whoever saves the new row (#5596), a form
field that is not a model field, a read-only field, and the rows of a generic inline (one tied to its
parent by content type; no admin page uses one today). An inline row whose every
value equals the model's defaults is not saved, which is Django's rule for any add
form. Tests: `tests/test_add_another_keeps_fields.py`.


### Load Conflict Resolution (#3017)

**Purpose:** the admin-side counterpart to the credited-row load guard in
`core_management.content_fixtures._upsert_fixture_object` — a credited row
(`written_by` set) whose incoming corpus value differs from the DB is left
untouched by a load rather than silently overwritten. This surface lists
every current such conflict and resolves one at a time by deleting the row
and reloading it from the corpus, gated on typing the row's own natural key
back exactly. Deliberately no bulk resolve: clearing a human's credited edit
is a one-row, one-typed-confirmation action every time.

- `content_conflict_views.py` — `content_conflicts` (GET, list every current
  conflict via `core_management.load_conflicts.scan_load_conflicts`),
  `content_conflict_detail` (GET, one conflict's field-by-field diff plus the
  typed-confirmation form; querystring `model` + `key`), and
  `content_conflict_resolve` (POST, superuser-only; refuses a wrong typed key
  with the row untouched, otherwise deletes the row and reloads exactly that
  one entry from the corpus inside one transaction — a `ProtectedError` or a
  failed reload rolls the whole thing back and flashes an error). All three
  resolve the content-repo path via the same `resolve_content_root()` as the
  load view.
- `templates/admin/content_conflicts.html`, `content_conflict_detail.html` —
  mirror `content_load_confirm.html`'s structure: plain tables, no JS.
- URLs: `_content_conflicts/` → `admin_content_conflicts` (GET list);
  `_content_conflict/` → `admin_content_conflict_detail` (GET detail,
  `?model=&key=`); `_content_conflict_resolve/` →
  `admin_content_conflict_resolve` (POST resolve).
- The Game Setup hub's "Load private content repo" step links here beside
  the load/export/push links.

### Content-Repo Export & Push (PR #2425; grid bundles added #2436/#2448)

**Purpose:** the maintainers'-only inverse of the content-repo load above —
write the DB's authored content back out to the private lore repo as JSON
fixtures, then commit + push that repo. Two separate superuser buttons
(export writes files; push commits/pushes them), so an operator can review
the working-tree diff in between.

- `content_export_views.py` — `content_export_preview` (GET, model inventory
  + record counts from `core_management.content_export.CONTENT_MODELS`, plus a
  `_grid_preview_context()` block showing authored area/room counts) and
  `content_export_run` (POST, superuser-only; carries an **"Also push rows the
  content repo doesn't have yet"** checkbox, off by default — see ADR-0191) — drives
  `core_management.content_export.export_to_content_repo` (flat
  natural-key-serialized fixtures) **and**
  `core_management.grid_export.export_grid_bundles` (the graph-aware
  area/room/exit/sidecar bundles, one JSON file per `origin=AUTHORED` area at
  `fixtures/grid/<area-slug>.json`) in the same run, surfacing grid area/room/
  written-file/error counts alongside the flat-model results.
- `content_push_views.py` — `content_push_preview` (GET, git
  status/diff-stat summary of the content-repo working tree so the operator
  can review before pushing) and `content_push_run` (POST, superuser-only) —
  drives `core_management.content_push.push_content_to_repo` the same way
  `tools/push_content.py` does (commit + push the export output).
- Both view modules resolve the repo path via the same canonical
  `core_management.content_repo.resolve_content_root()` as the load view.
- URLs: `_content_export/` (GET preview) / `_content_export_run/` (POST run);
  `_content_push/` (GET preview) / `_content_push_run/` (POST run).
- Tests: `tests/test_content_export_views.py`, `tests/test_content_push_views.py`
  (view-level HTTP tests added #2448 — both buttons shipped untested in
  PR #2425 originally).

**When Asked About**

If an agent is asked about any of these topics, this is the system:
- "the admin landing page for a new game"
- "where do I configure a fresh Arx instance"
- "content inventory / what's seeded"
- "Game Setup button at the top of Django admin"

### Row export and content session (#3018)

**Purpose:** a row-level counterpart to the whole-corpus export above. A
superuser editing one record in any change form can send that single row's
corpus form to the lore checkout, review its diff, and commit it - without
running a full export/push over every content model. Rows accumulate on one
shared branch until the operator opens a pull request for the batch, instead
of every single row needing its own PR.

- **The button** - `templates/admin/change_form.html` (site-wide override of
  Django's stock change form, extending it the same way
  `change_list.html` extends its own stock template - see that file's
  docstring precedent) adds an `object-tools-items` entry: a small POST form
  to `admin_content_export_row` carrying the row's `<domain>.<model_name>`
  label and pk as hidden fields. It only renders for a superuser, on a
  change form (not add), for a model the new
  `web/admin/templatetags/content_export_tags.py` filters
  (`content_exportable`, `content_model_label`) recognize as corpus-owned -
  registered in `core_management.content_export.CONTENT_MODELS` or
  `core_management.content_fixtures.MARKDOWN_EXPORT_DOMAINS`.
- **Write + diff confirm** - `content_row_export_views.py`:
  `content_export_row` (POST from the button) ensures the session branch
  (below) and writes the row via
  `core_management.content_export.export_single_row`, then redirects to
  `content_export_row_diff` (GET), which renders the working-tree diff
  behind a sha256 digest of that diff text.
  `content_export_row_confirm` (POST, `action=confirm|discard`) re-checks
  the posted digest against a freshly recomputed one before doing anything -
  a mismatch means the tree changed since the diff page rendered and is
  refused unconditionally, the same idiom as the load-conflict resolve
  page. An addition (the row's natural key is not yet in the corpus) also
  requires an explicit "new_row" checkbox, mirroring the corpus-wide
  export's addition gate (ADR-0191) at row scope. Addition-ness is derived
  straight from git `HEAD` at both diff-render and confirm time
  (`content_session.row_is_addition_at_head`, fail-closed on any git/parse
  trouble), not read out of the request session - a session record only
  ever answered for the browser that ran the export, so a second browser
  hitting either URL directly used to see a default of "not an addition"
  and could commit a genuine addition with no checkbox at all (#3018
  review). Every "back to the change form" link/redirect
  (`content_export_row`'s refusals, the diff page's back-link, discard) goes
  through `_change_url`, which builds the target model's admin change-form
  URL **only when that model is in `admin.site._registry`** and returns
  `None` otherwise - not every credited+exportable model has a registered
  `ModelAdmin` (#3831 registered the config and catalog tables; what stays
  unregistered is inline-only payload rows such as `checks.ConsequenceEffect`),
  and building that URL for one used to raise
  `NoReverseMatch` and 500 the diff page. Every caller degrades `None` to
  `web/admin/authoring/links.py:workbench_editor_url` - an Authoring
  Workbench editor deep-link, which always resolves regardless of the admin
  registry.
- **One session branch, one pending export at a time** -
  `core_management.content_session` (`ensure_session_branch`,
  `commit_row_export`, `discard_row_export`) keeps every exported-but-not-
  yet-PR'd row as its own small commit on a fixed branch,
  `content-export-session`, created fresh off `origin/main` (or reused if
  its prior pull request has not merged yet). Git state, not a database
  table, is the source of truth: `ensure_session_branch` refuses to start a
  new row export while the working tree is already dirty, which is how at
  most one pending export exists at a time across browsers and operators.
- **The session page and its pull request** - `content_session_views.py`:
  `content_session` (GET, `admin_content_session`) shows the branch's
  commit list and full diff against `origin/main`, naming the currently
  pending row (if any) with a link straight to its diff page.
  `content_session_pr` (POST, `admin_content_session_pr`) pushes the branch
  and opens (or reuses) its pull request via
  `core_management.content_session.open_session_pr`, one REST call through
  the shared `core_management.github_rest.github_request` client
  (`settings.GITHUB_ISSUE_TOKEN`, falling back to the `GH_TOKEN` env var;
  no token configured is refused with a plain message). The target
  owner/repo is parsed from the checkout's own `origin` remote URL - the
  lore repo is never named anywhere in this code.
- The corpus-wide push (`content_push_run` above) now stages `content/` as
  well as `fixtures/` when committing, so the markdown prose domains travel
  with the same pipeline as the flat JSON fixtures.
- URLs: `_content_export_row/` (POST write), `_content_export_row_diff/`
  (GET diff), `_content_export_row_confirm/` (POST commit/discard),
  `_content_session/` (GET session page), `_content_session_pr/` (POST open
  pull request).
- Tests: `tests/test_content_row_export_views.py`,
  `tests/test_content_session_views.py`,
  `tests/test_change_form_export_button.py`.
- Deliberate no-ADR: the decisions here were recorded in the approved #3018
  spec, and ADR-0191/ADR-0201 already carry the addition-gate and credited-
  row-freeze rationale this flow reuses.

**When Asked About**

If an agent is asked about any of these topics, this is the system:
- "export one row from the admin"
- "the Export to content repo button on a change form"
- "content session / session branch / one PR per session"

## Authoring Workbench (#3019)

**Purpose:** a superuser-only dashboard for writing and reviewing the prose
backlog across every credited content model in one place - a worst-first
queue (placeholder text first, then unwritten, then unreviewed), a row
editor whose heading is the row's own name, editable, for any model
`identity_field_for` names (else the plain title), plus its prose fields,
and reference search - instead of a writer hunting through the stock Django
admin's per-model change lists one model at a time.

**Location:** header link ("Authoring Workbench" button, superuser-only,
beside Tuning/Ops) and a "Author content" link on the Game Setup hub, both
to `_authoring/` (`admin_authoring`).

- **Backlog data tier** - `web/admin/authoring/backlog.py`:
  `build_backlog(scope=None)` scans every model
  `core.app_domains.credited_content_models()` returns, skips any with no
  `core_management.prose_fields.prose_fields_for` fields, and issues one
  `values_list` per remaining model (pk, natural-key fields, the
  `written_by_id`/`reviewed_by_id` credit columns, every prose field).
  `credited_content_models()` is deliberately broader than
  `core_management.content_export.CONTENT_MODELS` - three builder-domain
  models (`ItemTemplate`, `BuildingKind`, `DecorationKind`) carry
  `CreditedContent` but sit outside the export registry (`NPCRole` left the
  exclusion 2026-08-07: missions name it by natural key, so it now rides
  the catalog). Rows sort
  worst-first: placeholder-marked, then unwritten, then unreviewed; within a
  tier, by domain, then **model**, then **pk**. The model term is what keeps a
  tier readable - sorting straight to identity interleaved every model in a
  domain into one alphabetical soup, so no two adjacent rows shared a shape -
  and pk within a model is authoring order, which for an ordered set like
  `OriginTemplateSlot` tracks its own `sort_order`. Alphabetical-by-identity is
  arbitrary even inside one model and is the tiebreak nowhere. A model still
  appears in up to three clumps, one per tier; the queue's model filter is what
  collapses that to one model's rows worst-first. An FK-typed natural-key field spans
  one hop into the related row's own first natural-key field for display
  (`"The Sleeper's Rest, Sleeper"`, not a raw related pk) - still one query
  per model, since the span is a SQL join; a related field that is itself
  FK-typed is left as its raw id (documented non-recursive limitation).
  `scope`, when given, narrows every model's queryset uniformly - the seam a
  future GM-restricted variant can use without this module knowing who is
  asking.
- **Placeholder text outside credit (#4557)** - `backlog.uncredited_placeholder_rows`
  covers every concrete first-party model with `prose_fields_for` fields and no
  credit columns (spy `TaskTemplate`, `DomainCrisisType`, `StanceArchetype`,
  `EdictKind` and the rest): one query per model, filtered in the database to
  rows whose prose `__contains` `PLACEHOLDER_MARK`, each a `BacklogRow` with
  `credited=False`, identified by natural key, else `name`, else pk. Ruled on the
  issue: no credit fields and no "rewritten" flag on these tables, so a row is
  listed while its text carries the mark and leaves when a save removes it.
  `views._queue_rows` appends them after the credited backlog only for the
  `placeholder` and `all` statuses, so a credited row keeps its `pos` whichever
  status opened it, and the queue and `_queue_nav` read the same list. The queue
  links such a row's identity to its admin change form (no editor link, no
  Unwritten badge); Next on the row before one hands off to that form
  (`_QueueNav.next_admin_url`, "Next: <row>, in admin"). The stats panel stays
  a credit rollup and never counts them. Tests:
  `tests/test_authoring_uncredited_placeholders.py`.
- **Dashboard + stats/queue fragments** - `authoring_dashboard` (GET) renders
  the setup panel in place of the stats/queue skeleton for an unlinked
  account (see the setup gate below), else the two HTMX panels:
  `authoring_stats_fragment` (per-domain rows / to write / to review /
  word-count rollup; `DomainStats.to_review` is written-and-not-reviewed) and
  `authoring_queue_fragment` (the worst-first queue itself, filterable by
  `?domain=`, `?model=` (a full `domain.Model` label), `?status=` -
  `web.admin.constants.BacklogStatusFilter`: `unwritten` "To write" /
  `unreviewed` "To review" (written and not reviewed) / `placeholder` / `all` - and
  `?q=` against the row's identity string, one Python-side scan over
  `build_backlog()`'s already-sorted rows, capped at 100 displayed rows with
  a "Showing 100 of N" note when truncated). **An absent `?status=` means
  `unwritten`** (`DEFAULT_BACKLOG_STATUS`, #3828): a writing session opens on
  the work, and `all` is the explicit everything. `QueueFilters` (views.py)
  is the one parser/serializer of those four params - the fragment's own
  form, the `HX-Replace-Url` header the fragment answers with (the dashboard
  URL plus the active filters, so a reload reopens the same list;
  `dashboard.html` forwards its querystring into the first queue load), and
  the `queue=` param each row link hands the editor all go through it. The
  panel title carries a **headline count** (`{{ total }} to write · magic`):
  the size of the filtered list, never the backlog, so finished work never
  inflates what is left (#3828). **The filter form re-submits itself** on
  `authoring-backlog-changed` (the `HX-Trigger` a credit/review stamp
  fires), so the refresh carries the live filter values; the dashboard
  section only fires the first `load`. Before #3828 the section owned the
  refresh with no params and a writer lost their domain on every credited
  row. The `?model=` dropdown's options
  come from `_model_options`, built off those same scanned rows and narrowed
  to the picked domain, so it can never offer a model with no rows behind it.
  Each row carries two links: the identity cell `hx-get`s the prose editor
  into `#authoring-editor` via `_editor_url` (`?model=&pk=&queue=<the filter
  querystring>&pos=<the row's index in the filtered list>`, what the
  editor's Next control resolves from), and an "Edit in admin" cell
  (`_queue_row` -> `links.admin_change_url`) opens the stock change form -
  how an author reaches the fields the prose-only editor deliberately does
  not expose. That cell renders empty for a credited model with no
  registered `ModelAdmin` rather than a dead link. Each `<tr>` carries
  `data-row="<label>:<pk>"`; `dashboard.html`'s one script toggles
  `queue-row-current` on the row matching the editor root's `data-current`
  after either panel swaps. The queue's editor link and the
  related/mentions/reference panels' links all anchor
  `href="#authoring-editor"` and swap with `show:top`. Since #3828 the
  editor panel sits **above** the queue, directly under the page heading
  (then queue, stats, builders, reference), so an opened row lands at the
  top of the page and Next keeps the writer there.
- **Guided first-run contributor setup gate** - `authoring/contributors.py`:
  `current_contributor(user)` reads `request.user -> PlayerData ->
  ContentContributor`, `None` at any missing link; `link_contributor(user,
  *, name="", existing_pk=None)` creates-or-picks one atomically and links
  it. The dashboard shows the setup panel (pick an existing unlinked
  contributor from a `<select>`, or type a new name, prefilled with the
  account's username) instead of the stats/queue skeleton until this link
  exists - every downstream panel assumes a contributor identity. No silent
  auto-create: a blank name, an em/en-dash name, a name already linked to
  another account, or an `existing_pk` already linked elsewhere all refuse
  with a coherent message rather than creating or reassigning anything.
  Picking from the list wins over the text field when both are submitted.
  Race-idempotent: a truly concurrent double-submit that gets past the
  sequential no-op check races unique-constraint writes inside
  `link_contributor`'s `transaction.atomic()` block; the resulting
  `IntegrityError` is caught after rollback and resolved by re-reading
  `current_contributor` - if the race already linked this same account, that
  is returned as success, otherwise the caller gets a "claimed a moment ago"
  `ValueError`, never a raw 500. `authoring_setup` (POST-only) is the panel's
  submit handler, always redirecting back to the dashboard with a flash.
- **The prose row editor** - `authoring_editor` (GET, `?model=<domain
  .Model>&pk=`) via the shared `_resolve_target` gate (unknown model, a
  model outside `credited_content_models()`, or a missing row all render the
  same flash-in-fragment error instead of the form). One textarea per prose
  field **in field-declaration order** (`prose_fields_for` iterates
  `model._meta.get_fields()`, e.g. `CodexEntry` renders `summary`,
  `lore_content`, `mechanics_content` in that order, never alphabetized).
  **Layout (#3828):** heading row (the row's own name in an editable input
  when `identity_field_for(model)` returns one, else the plain title, #3890
  + a `Row N of M to write · <domain>` position line), notices, then the
  prose form - first textarea `autofocus`
  (htmx honours it on swapped content) - with the action row, then the
  mechanical fields and credit columns in a closed `<details
  class="editor-details">`, then related entries and mentions. The editor
  root carries `data-current="<label>:<pk>"` for the queue's row shading.
  **Next (#3828):** the editor GET and all three POSTs read `queue=` (the
  queue's filter querystring, one opaque param because the editor already
  uses `model` for the row and the queue uses it for the model filter) and
  `pos=` (the row's index) - from the querystring on open, from hidden inputs
  on every action - and `_queue_nav` resolves the successor from the same
  `build_backlog()` scan the queue does: the row at `i + 1` when the current
  row is still in the filtered list (so skipping moves past, never back to
  the head); `filtered[pos]`, the row that shifted into its slot, once a
  credit or review has removed it; `filtered[0]` for a deep link with no
  context; otherwise an end-state line ("Nothing left to write in magic.")
  with a widen link that clears the domain and model filters. The Next link
  is an `hx-get` of `_editor_url` for the successor with the same `queue` and
  the successor's `pos`. `_QueueNav` is the context object; every editor
  request now costs one backlog scan, the same as the queue panel.
  `_apply_edits` (#3890, renamed from `_apply_prose_edits`) assigns
  `prose_fields_for(model)` keys present in the POST body plus `name` when
  `identity_field_for(model)` returns one and the POST carries it -
  allowlist-only: nothing else in the POST is ever assigned. A posted name
  carrying an em or en dash is refused by code point before it ever reaches
  `full_clean()`; otherwise it flows into the same `full_clean()` + `save()`
  prose already uses, so a blank or duplicate name is refused the ordinary
  way. `authoring_editor_save` (POST) runs `_apply_edits` and fires the
  `authoring-backlog-changed` `HX-Trigger` when the name actually changed;
  a validation failure re-renders with nothing persisted. `_apply_edits`
  assigns the posted values onto the identity-mapped row before
  `full_clean()`, so a refused Save or credit (a `full_clean()` failure or a
  dashed name) goes through `_render_refused_edit`: it renders the posted
  text back, then drops the row with `flush_refused_instances` so every
  later reader gets the stored text. The edit save and the credit and review
  stamps save through `_save_or_flush`, which drops the row before
  re-raising a `ValidationError` (a model `save()` that calls `clean()`) or
  `DatabaseError` (#4543; guard:
  `TestARefusedEditLeavesTheCachedRowAsStored`; reviewer:
  `tools/agents/idmapper-form-binding-reviewer.md`).
  `authoring_editor_credit` (POST) runs the same `_apply_edits` when prose
  or the name was posted, then stamps `written_by`/`written_on` from the
  operator's own linked contributor. `authoring_editor_review` (POST) only
  ever stamps `reviewed_by`/`reviewed_on` and never reads posted prose or a
  posted name - **credit and review stamping are separate actions**, so
  confirming review never silently overwrites an in-flight, unsaved edit.
  Either POST view falls back to the setup-gate guidance line (no stamp
  written) when the operator has
  no linked contributor, since this editor is reachable by direct URL and
  is not itself behind the dashboard's setup gate. A `full_clean()` failure
  keyed on a mechanical field or Django's own `"__all__"` key has no
  textarea to render next to, so it surfaces in a **mechanical-error
  banner** above the form instead of vanishing silently. After a successful
  credit stamp, the freeze clause ("This row is now credited: content loads
  will not overwrite it until the corpus catches up.") always renders, and
  the export handoff form (reusing
  `content_export_tags.content_exportable`/`content_model_label` from the
  row-export system above) plus its own export clause ("Export it to the
  content repo to close the loop.") render only **inside the
  `content_exportable` branch** - the three builder-domain models carry
  credit but are not exportable at all, so they show the sentence "This
  model stays in the database only; the content repo does not carry it."
  in the handoff form's place instead (#3019 review: the freeze and export
  clauses used to be one sentence, rendering the export clause even for a
  non-exportable model directly above the "stays in the database only"
  line it contradicted). `content_exportable` only rules out the three
  builder-domain models here - it says nothing about whether an
  *exportable* model has a `ModelAdmin` to link back to. Some credited+exportable
  models still have none (inline-only payload rows such as
  `checks.ConsequenceEffect`; #3831 registered the config and catalog tables) -
  that gap is closed one layer down, in the row-export system's own
  `_change_url` (below), not by this gate.
- **Related-entries pane + prose mentions** - `authoring/relations.py`:
  `related_entries(instance, cap=50)` walks every forward FK/O2O/M2M field
  and every reverse FK/O2O/M2M relation (a `related_name="+"` relation is
  already absent from `_meta.get_fields()`'s default `include_hidden=False`
  list, so no extra check is needed), loading automatically below the
  editor. `prose_mentions(name, exclude=None, cap=200, scope=None)`
  OR-`icontains` scans every credited model's `prose_fields_for` columns for
  `name`, excluding the edited row's own `(model, pk)`; it only runs on the
  operator's explicit "Search for mentions" click, since it is real query
  work a page load should not pay unconditionally. `scope`, when given,
  narrows every model's queryset the same way `build_backlog`'s does (#3019
  review, Item 4) - workbench callers pass nothing. Both use **bounded
  per-relation slices**, never materializing more than a relation's share of
  the cap before iterating: `related_entries` slices each many-relation's
  queryset to `[: remaining + 1]` (the `+1` a discard-after-use overflow
  sentinel) and, on overflow, issues one exact `.count()` on that relation
  alone so the returned truncated-count is precise, never a lower bound;
  `prose_mentions` slices each model's queryset to `[: cap - len(entries)]`
  before iterating. Each entry links to its workbench editor (only when its
  model is itself credited) and to its Django admin change form (only when
  that model has a registered `ModelAdmin` - three of the four builder-
  domain models never were).
- **Reference search** - `authoring/reference.py`: `db_search(query,
  scope=None)` is an `icontains` scan across every credited model's prose
  fields, **on by default**; `scope`, when given, narrows every model's
  queryset the same way `build_backlog`'s does (#3019 review, Item 4) -
  workbench callers pass nothing. `file_search(query, roots)` covers two
  **opt-in** file
  corpora - this repo's own staff docs (`design/`, `world_bibles/` under the
  content root) and the maintainers' Arx I dump (the content root's sibling
  `arx1/` directory) - both **default off**, resolved via
  `reference_roots(staff_docs=, arx1=)`. `file_search` is a minimal,
  deliberately duplicated port of the private lore repo's
  `tools/write_editor/reference.py` search semantics (fixed-string,
  case-insensitive, per-line): a **2MB per-file size cap** skips any
  candidate before it is ever opened, a wall-clock **30-second budget**
  (`time.monotonic`) is checked at the per-directory, per-file, and
  per-line level so no single oversized file or line can blow through it on
  its own, and a **symlink escape guard** (`resolved.is_relative_to(root)`)
  keeps a symlinked file from reading outside its configured root. A missing
  or unconfigured `CONTENT_REPO_PATH`, or any individual root that does not
  exist, is silently omitted rather than raised - DB search still works with
  no content repo configured at all.
- **URLs** (`_authoring/...`, all superuser-only): `_authoring/` ->
  `admin_authoring` (dashboard), `_authoring/stats/` ->
  `admin_authoring_stats`, `_authoring/queue/` -> `admin_authoring_queue`
  (`?domain=&model=&status=&q=`, answers with `HX-Replace-Url`),
  `_authoring/setup/` -> `admin_authoring_setup` (POST), `_authoring/editor/`
  -> `admin_authoring_editor` (`?model=&pk=`, plus optional `&queue=&pos=`
  for Next; the three POSTs below take the same two as hidden inputs),
  `_authoring/editor/save/` ->
  `admin_authoring_editor_save` (POST), `_authoring/editor/credit/` ->
  `admin_authoring_editor_credit` (POST), `_authoring/editor/review/` ->
  `admin_authoring_editor_review` (POST), `_authoring/related/` ->
  `admin_authoring_related` (`?model=&pk=`), `_authoring/mentions/` ->
  `admin_authoring_mentions` (`?model=&pk=`), `_authoring/reference/` ->
  `admin_authoring_reference` (`?q=&db=&staff_docs=&arx1=`).
- Tests: `web/admin/tests/test_authoring_backlog.py`,
  `test_authoring_views.py`, `test_authoring_setup.py`,
  `test_authoring_editor.py`, `test_authoring_relations.py`,
  `test_authoring_reference.py`.
- Deliberate no-ADR: the decisions here were recorded in the approved #3019
  spec, the same precedent #3018 set above.

### Credit on a stock admin page is automatic (#5596)

Previously every add and change form for credited content showed a "Credit" block of
four fields (written by, written on, reviewed by, reviewed on), every credited inline
row repeated them as four columns, and every list page carried a credit status column
and filter. Now none of those is on a stock admin page (owner ruling 2026-12-18), and
`web/admin/automatic_credit.py` does the crediting:

- **On no form, inline or list** - `AutomaticCreditMixin.get_exclude` and
  `get_inline_instances` leave the four fields off the page's form and off each
  credited inline's form, keeping any `exclude` the form itself declares.
  `ArxAdminSite.register` applies the mixin to every admin whose model or declared
  inline is credited content; no admin lists it.
- **Set on save** - a new row is written and reviewed by the operator, dated today
  (ruling 2026-12-08). The first change to a row with no writer credits it the same
  way. A row that has a writer keeps its credit whoever edits it, and a save that
  changes nothing credits nothing. Inline rows follow the same rule, each on its own.
  An operator with no linked contributor is linked to one named after the account
  (`paste_common.paste_contributor`, the table pastes' rule); where that name belongs
  to another account's contributor, the row saves with no credit and the page says so.
- **Shown on the History page** - `templates/admin/object_history.html` puts a
  "Credit" table above Django's change list: who wrote and reviewed the row and when,
  and the same for each row its credited inlines hold. Staff with change permission
  see a "Change credit" link there.
- **Changed by hand on the credit page** - `<pk>/credit/` (`admin:arxii_<model>_credit`,
  `templates/admin/credit_form.html`) holds the four fields and nothing else, needs
  change permission, writes a History entry, and returns to History. Its form
  (`CreditForm`) is a plain form, so a refused post never writes a posted value onto
  the shared row (#4626) and the row's own `clean()` is not run.
- **Enforced** - `web_admin.E001` (`checks.py:check_credit_fields_off_admin`) fails
  an admin or inline for credited content that names a credit field in `fieldsets`,
  `fields`, `readonly_fields`, `list_display`, `list_filter`, `raw_id_fields`,
  `autocomplete_fields` or its form's `Meta.fields`. Until #5596 the same id meant
  the reverse (#3020, ADR-5596).
- **Unchanged** - the database columns, the Authoring Workbench and its "Save and
  credit me" and review stamps, the table pastes, the builders, the content-load
  freeze on credited rows (ADR-0201), and the Help entry page's read-only "Written
  by" line.
- Tests: `tests/test_automatic_credit.py` (the Consequence page and its effects
  inline, through the admin's views, plus a walk of every registered admin and
  inline), and the E001 class in `tests/test_admin_checks.py`.

### History lists what each save changed (#5599)

Previously a row's History page said which fields a save changed ("Changed Label.") and
never what they held. Now each entry made by a stock admin save lists every changed field
with its value before and after, and a changed row under the parent is listed under its
own name.

- **Recorded** - `web/admin/change_values.py`. `RecordsChangedValuesMixin` overrides
  `construct_change_message`; `ArxAdminSite.register` applies it to every first-party
  admin. Each "changed" item of Django's change record (`LogEntry.change_message`, a
  JSON list) gains `values`: the field's label, its value before (the form's `initial`)
  and after (its `cleaned_data`), as the text a person reads. A choice reads as its
  label, a related row as its name, a list of related rows as their names in order, a
  tick box as Yes or No, a time in the current time zone, nothing as an empty string.
  The text is stored untranslated, as Django stores the labels. Django's reader ignores the key,
  so every sentence is unchanged. No table and no migration (ADR-5599).
- **Shown** - `templates/admin/object_history.html` draws a Field, Before, After table
  under the entry's sentence, through the filter `before_and_after`
  (`templatetags/history_tags.py`). The template holds Django's own list markup, since
  Django's template has no block inside the list.
- **Not recorded** - a new row ("Added.") and a deleted row list no values. A password
  box is named in the sentence and its value is never stored. An entry saved before
  #5599 shows its sentence alone. Saves made on the Authoring Workbench, the builder
  pages and the table pastes write no History entry, as before.
- The Change credit page (#5596) records its values through the same `with_values`.
- Tests: `tests/test_change_values.py`.

### Rarely used boxes are folded away (#5622)

The eleven most used change forms show fewer boxes: 42 are folded away and 16 are off
the form or hidden. No column is deleted and no box is renamed. The helpers are in
`world/admin_utils.py`, because admins never import other admins.

- **A closed block** - `FoldedFieldsMixin` and `folded_fields` on an admin with no
  `fieldsets`: the named boxes move to one block headed "Rarely changed"
  (`RARELY_CHANGED`) at the foot of the form, drawn closed (`CLOSED`, Django's
  `collapse` class). The other boxes keep the default order, so a new column still
  appears. An admin with its own `fieldsets` adds the block itself (Distinctions,
  Beginnings). Django draws a closed block open when a box in it has an error.
- **Folded columns** - `FoldedColumnsMixin` and `folded_fields` on a table inline. The
  table is drawn by `templates/admin/edit_inline/tabular_folded.html`, which wraps
  Django's own table, hides the named columns with a style rule keyed on the table's
  prefix, and adds the button "Show N more columns" (`templatetags/fold_tags.py`,
  `arx_admin.js`). The cells stay in the form, so their values post. A table with an
  error in a folded column loads with its columns shown.
- **A table closed while empty** - `ClosedWhileEmptyMixin` on an inline: the table is
  drawn closed while it holds no row. A saved row, a row "Save and add another" copied
  in, and a row typed on a refused save each count, so nothing entered is hidden.
- **Modifier targets** - twelve boxes each belong to some categories
  (`world.mechanics.constants.MODIFIER_TARGET_LINK_CATEGORIES`). The category select
  carries that map as `data-boxes-shown-for`, with category ids
  (`world.mechanics.admin._boxes_by_category_attrs`), and `arx_admin.js` shows a box
  when the picked category is one of its own, or the box holds a value or an error.
  The link "Show the boxes other categories use" shows them all, because the category
  is custom and not a rule for seven of the twelve. The server leaves no box out, so
  with scripting off every box shows. The ten scope boxes sit in a block "Scope". It
  is closed unless the target has a scope, the one closed block that opens for a value:
  a maneuver effect target is its scope. A scope just posted or copied in counts.
- **Off the form** - Beginnings' Beat mode and a gate's Gate role each hold one value,
  which the column's default supplies. A check type's Owner sheet is a read-only line,
  drawn only on a check that has an owner. An action template's Pipeline is set by the
  save: gated when the template has a gate, single when it has none
  (`actions.admin.ActionTemplateForm` and `ActionTemplateAdmin.save_related`). A
  template takes one gate for each role and there is one role, so the gates table
  offers one row and `OneGateFormSet` refuses a second with "A template takes one
  gate." The hidden column can no longer make Django's duplicate check do that.

| Page | Folded away | Off the form or hidden |
|---|---|---|
| Distinctions | Slug; seven effect columns (Modifier size and the six Amount columns); the Crashout conditions and Social fatigue presence rule tables while empty | |
| Modifier targets | Display order, Spent at creation, Is styleable, Styleable adjective; the ten scope boxes | The twelve category boxes, by category |
| Modifier categories | Display order | |
| Check types | Display order | Owner sheet |
| Beginnings | Art, Sort order, Starting room override; the enemy offers' Reach override column | Beat mode |
| Skills | Is public, Display order; the specializations' Display order column | |
| Social consent categories | Display order | |
| Action templates | Difficulty tier modifier, Grants entry flourish, Settles allegiance | Pipeline; the gates' Gate role column |

The audit also read the Aspects, Name cultures and Realms forms and proposed no fold
or hide on them.

- Tests: `tests/test_folded_forms.py`, which also walks the registry and fails for a
  folded name its form does not draw.

### Workbench links on the stock admin (#3020)

- **Change-form deep link** - `templatetags/authoring_tags.py:workbench_url`
  + a superuser-only "Open in Authoring Workbench" object-tool `<li>` in
  `change_form.html`, beside the #3018 export button, for credited models
  with prose fields. It links to the workbench PAGE with the row to open
  (`links.py:workbench_page_url`, `admin_authoring?model=&pk=`; the dashboard
  issues the editor `hx-get` on load), never to the editor fragment: served as
  a document the fragment has no htmx and "Save and credit" dropped the edit
  on production (#4155). `authoring_editor` redirects a document navigation
  (`Sec-Fetch-Dest: document`) to that page. The in-page `hx-get` links (queue,
  related, mentions, reference) keep the fragment builder
  `links.py:workbench_editor_url` (promoted from `content_row_export_views`).
  Reviewer: `tools/agents/fragment-as-page-reviewer.md`. Its inverse lives beside it:
  `links.py:admin_change_url` (`(model_label, pk) -> str | None`, promoted
  from `authoring.views._admin_change_url`) is the outward link the
  related-entries pane and the backlog queue both build - it returns `None`,
  never a dead link, for a credited model with no registered `ModelAdmin`.
- Tests: `tests/test_change_form_workbench_link.py`, `tests/test_authoring_links.py`.

### Builders panel (#3675 Task 10)

**Purpose:** every builder page is one click from the workbench and from the
row it edits (Decision 11 of the #3675 spec) - a "Builders" table on the
dashboard itself, plus outgoing cross-links each builder page draws to the
others.

- **The panel** - `web/templates/admin/authoring/_builders_panel.html`,
  included in `dashboard.html` right after the intro paragraph (before the
  stats panel), rendered only when setup is not required - a plain include
  on the initial GET, not an HTMX fragment, since its five option lists never
  refresh on their own. `authoring_dashboard`'s `_builders_context()` builds
  them in five queries total (never per row): active `Distinction`s and
  active `Beginnings`, both by name; active `OriginTemplate`s as
  `{"pk": ..., "label": "{beginning} › {name}"}` dicts, ordered by beginning
  then name; every Soulfray stage (`world.magic.services.soulfray
  .soulfray_stages()`, ladder order, #4089); and the active `GlimpseTag`
  count.
- **Five rows** - Distinction Builder (a `<select>` of distinctions + Open,
  plus a "New distinction" link to `admin_distinction_builder_new` and, since
  #3709, an "Add from a table" link to `admin_distinction_paste`);
  tradition slate (a `<select>` of Beginnings + Open); Upbringing Builder (a
  `<select>` of Upbringings + Open, plus a second `<select>` of Beginnings +
  "New Upbringing" - `admin_upbringing_builder_new?beginning=` already reads
  that param, no new view needed for it); Soulfray Stage Builder (a `<select>`
  of stages, each option labelled `"{stage_order}. {name}"`, + Open, #4089);
  Glimpse tags (a link to `admin:arxii_glimpsetag_changelist` naming the
  active count); Skills (#5006: "New skill", the Trait add form with
  `?trait_type=skill`, whose Skill section authors the skill in the same Save,
  and "All skills"). Each row carries one line of fixed help copy under it.
- **Pick routes** - each `<select>` posts nothing; picking a row and clicking
  Open is a plain GET to a `*_pick` view (`distinction_builder_pick`,
  `tradition_slate_pick`, `upbringing_builder_pick`, `soulfray_builder_pick`,
  living beside their own builder's other views): `_distinction_builder/pick/?pk=`
  -> `admin_distinction_builder_pick`, `_tradition_slate/pick/?pk=` ->
  `admin_tradition_slate_pick`, `_upbringing_builder/pick/?pk=` ->
  `admin_upbringing_builder_pick`, `_soulfray_builder/pick/?pk=` ->
  `admin_soulfray_builder_pick`. Each redirects to the matching builder
  page for that pk, or 400s on a missing or unknown one - never a silent
  redirect to a stale or absent row.
- **Cross-links between builder pages** - a `builder_link` simple tag
  (`web/admin/templatetags/authoring_tags.py`, alongside the existing
  `workbench_url` filter) wraps `links.builder_url`/`builder_label` into
  `<a href="...">label</a>` (or `""`); the tradition slate page's
  "Carries"/"Grants" cells use it to link a standard line's Distinction back
  to its own Builder page. The Distinction Builder's own "Opened by" cell
  gets a second, purpose-built link (`distinction_builder.live.opener_link`,
  a `distinction_builder_tags.opener_link` filter) to wherever the offer's
  opener is actually edited - a Glimpse tag's own change form
  (`admin:arxii_glimpsetag_change`), an Upbringing answer's own question on
  its Upbringing Builder page (`builder_url(origin_choice.slot.template)`,
  anchored `#question-<slot pk>` - `_question.html`'s module `<div>` now
  carries that id for a saved question), or, for a schooling-line opener
  (whose standard lines are shared by every Beginning, so no one page owns
  them), the tradition slate page of the first active Beginning by name
  (`live.default_slate_url()`, computed once per page render and passed to
  every offer row rather than queried per row).
- **The duplicate-offer guard, deduplicated** - the Upbringing Builder's
  `_OfferBaseFormSet` (`upbringing_builder/forms.py`) and the Glimpse tag
  admin's `GlimpseTagOfferFormSet` (`world/magic/admin.py`) had each
  implemented an identical "no distinction offered twice by this owner"
  `clean()` (Task 9 review), differing only in the noun naming the owner in
  the message. Both now mix in `web.admin.authoring.offers
  .DistinctionOfferFormSetMixin` and set their own `owner_noun`.
- Tests: `web/admin/tests/test_authoring_builders_panel.py` (the panel's five
  rows and their option lists, the setup-gate absence, the four pick
  routes' redirects and 400s, and the panel's own styling guard); the
  cross-link assertions live beside each builder's own tests
  (`test_distinction_builder.py`, `test_tradition_slate.py`,
  `test_upbringing_builder.py`).
- Deliberate no-ADR: recorded in the approved #3675 spec, the same precedent
  the Builder pages set above.

**When Asked About**

If an agent is asked about any of these topics, this is the system:
- "authoring workbench / prose backlog queue in admin"
- "who still needs to write or review this content model"
- "the row editor for credited content"
- "reference search across the content database / staff docs / Arx I dump"
- "the Builders panel / how to get to a builder page from the dashboard"
- "cross-links between the Distinction Builder, tradition slate and Upbringing Builder"
- "the Soulfray Stage Builder / authoring a Soulfray stage's consequences"

## Upbringing Builder (#3660)

**Purpose:** author a whole Upbringing route (the `OriginTemplate`, every
`OriginTemplateSlot` question, and every `OriginTemplateSlotChoice` answer hanging
off it) on one admin page, in one transaction, rather than the stock admin's separate
change forms and inlines for each. Pattern mirrors the Authoring Workbench above:
`superuser_required`, the contributor gate, plain Django forms, `base_site.html`.

**Ways in (#4037):** the Builders panel on `/admin/_authoring/` (pick an Upbringing),
the "Open in Upbringing Builder" object-tool button on an Upbringing's admin change
page, and the "Open in builder" column on the Upbringings list. The bare
`/admin/_upbringing_builder/` redirects to the Builders panel; `_upbringing_builder/pick/`
is only that panel's `?pk=` redirect target. The stock admin's questions inline shows
each question's `kind` read-only; answers and their distinction offers are edited only
in the builder.

- **Files** - `web/admin/upbringing_builder/`: `views.py` (`upbringing_builder`,
  `upbringing_builder_preview`, `upbringing_builder_review`), `forms.py`
  (`UpbringingForm` - now also carrying `closed_distinctions`
  (`FilteredSelectMultiple`), #3675; its `closed_reason` line went with #4979 - `QuestionFormSet`,
  `AnswerFormSet` via `inlineformset_factory`, `answer_formset_for` for the
  per-question `a<slot.pk>`-prefixed formset, and `OfferForm`/`OfferFormSet`/
  `offer_formset_for` for the per-answer `o<choice.pk>`-prefixed offers
  formset (#3675) - `OfferForm` forces `chapter=LINEAGE` in `__init__` (never
  a select) and drops CARRIED from `arrives_as`'s choices, since an answer's
  own offer is a priced choice or bundled free, never carried by something
  else), `live.py` (the right rail: `for_template` -> `LivePanel`,
  `rail_counts` - now also `closed_distinctions`, #3675), `credit.py`
  (`stamp_written`, `stamp_reviewed`, looping every `DistinctionOffer` hung
  off the route's own answers alongside the template/slots/choices, #3675).
  Templates in `web/templates/admin/upbringing_builder/`: `page.html` (the
  form, wiring up "Add question"/"Add answer"/"+ Offer" against the shared
  clone-a-formset-row helpers in `web/static/admin/js/builder_formsets.js`
  (also loaded by the tradition slate page, #3675) - there is no saved row to
  fetch an HTMX fragment for until the whole route is saved; also links
  `admin/css/widgets.css` and the jsi18n script for the closes module's
  `FilteredSelectMultiple`), `_question.html`, `_answers.html` (the answers
  table's "Offers" column nests one small offers table per saved answer,
  "Closes" is a static link to the route-level module below - never
  per-answer), `_rail.html`, `_setup.html`, `_preview.html`, `_css.html`.
- **Rendering** - the page draws its fields through Django's own
  `admin/includes/fieldset.html`, off `UPBRINGING_FIELDSETS`/`QUESTION_FIELDSETS` in
  `forms.py` and the `upbringing_fieldsets`/`question_fieldsets` filters in
  `web/admin/templatetags/upbringing_builder_tags.py`. That is where the label column,
  the model's help lines, the checkbox rows, the required markers and the per-field
  error markup come from, and a field left out of those tuples does not render at all.
  `_css.html` adds only what admin has no class for: the two-column shell (route left,
  live rail right), the question header chips, the live lines, the checks list and the
  rail's stat rows. #3660 shipped `{{ form.as_div }}` and hand-written `<p><label>`
  rows instead, which admin's stylesheet does not target, so the page rendered with
  browser defaults on production (#3667). `BuilderStylingTest` is the guard: it asserts
  the admin contract and that every class the templates emit has a rule on the
  rendered page.
- **URLs** (all superuser-only): `_upbringing_builder/new/` ->
  `admin_upbringing_builder_new` (`?beginning=<id>`), `_upbringing_builder/pick/` ->
  `admin_upbringing_builder_pick` (`?pk=`, GET redirect, 400 on a missing/unknown
  pk - the Builders panel's own picker, #3675 Task 10), `_upbringing_builder/<pk>/` ->
  `admin_upbringing_builder`, `_upbringing_builder/<pk>/review/` ->
  `admin_upbringing_builder_review` (POST), `_upbringing_builder/<pk>/preview/` ->
  `admin_upbringing_builder_preview` (read-only, the questionnaire the way
  `CGOriginTemplateSerializer` hands it to a player, picking a GROUP question's first
  offered group for display since there is no real draft here).
- **Gate** - `@superuser_required`, then `current_contributor(request.user)`; an
  unlinked operator sees the setup guidance (`_setup.html`, generic wording and a
  generic `#panel-builder-setup` id - it is `{% include %}`d by the tradition
  slate page and the Distinction Builder too, not just this page, since review
  round 1) instead and nothing is saved, mirroring the Workbench's own gate.
- **Credit** - a POST that validates saves the whole route (`UpbringingForm`,
  `QuestionFormSet`, every question's `AnswerFormSet`) inside one
  `transaction.atomic()` block, then `stamp_written` credits every row on the route
  (the template, every slot, every choice) to the operator's linked contributor in
  the same request - no separate "save" then "credit" step, unlike the Workbench's
  prose editor. "Mark reviewed" (`upbringing_builder_review`) is a separate POST that
  stamps `reviewed_by`/`reviewed_on` on every row and never touches authorship or
  unsaved edits.
- **Right rail (`live.py`)** - live-match lines for a POOL/LISTED group question
  (SAME_AS/SERVED_HOUSE/OWN_FAMILY need a draft to resolve against and stay empty
  here), a placeholder-group count, how many open Vacancies this route can reach
  today (built on an unsaved `CharacterDraft`, never written to the database),
  authoring checks (`("ok"|"warn", text)`: a group question has a source, a
  `same_anchor_as`/`follow_up_to` points at an earlier question, a branch condition
  has a follow-up target to gate it, a `DistinctionOffer` opened by one of this
  route's answers is active (#3675: reads offers, not a field on the answer), an
  OWN_FAMILY group question warns when a claimable family has no house org for it to
  resolve through, #3660 fix round 2 ruling L; a distinction both closed by
  `closed_distinctions` and still offered by one of this route's own active
  answers - a contradiction - #3675; the blank-reason check went with #4979), and backlog counts (questions, groups asked about,
  people named, answers, distinctions used - a count of distinct active
  offers, not a name list, closed by this route, cheapest/dearest/
  largest-refund cost spread over required questions).
- **"This route closes" module (#3675)** - a route-level panel, not per-answer:
  `closed_distinctions` (`FilteredSelectMultiple`) names Distinctions this
  route never offers in any chapter (a question here, a Glimpse tag, a
  tradition step - `world.character_creation.offers._closed_ids` reads it for
  every chapter alike). A closed distinction is absent for the player and named nowhere:
  the `closed_reason` line and the chapters' closed hint were removed by #4979 (owner
  ruling 2026-11-03, ADR-4979). Saved with `UpbringingForm` in the same
  transaction as everything else; the answers table's own "Closes" column
  is a static link to this module (`#closes-module`), never a per-answer field.
- **The route, not a pick (#4395):** the Upbringing pick retired from creation; the
  `OriginTemplate` this page authors is the beginning's one family route, assigned
  with the beginning. A write-in question asked on every path ("Every path" +
  "Write an answer" + nothing to pick) never shows to a player any more; the
  `applies_to` choice label says so, and the route's pick-lists on every path and
  its path-scoped questions still show.
- **What is authored here:** the Upbringing itself, its questions (including the
  `#3660` kind/connection/anchor/follow-up fields), their answers (including
  `reputation_seed`), and now (#3675) each answer's own `DistinctionOffer` rows
  (chapter forced to LINEAGE, `origin_choice` forced to the answer) plus the
  route's closed list - the same `DistinctionOffer` rows remain editable from
  the Distinction Builder's own "Where it is offered" table too (either side
  can add one). **What is not:** a Vacancy - membership in a staff family is
  still authored on the `Organization`/`Vacancy` admin page (Recipes 11-12 in
  `family-authoring-recipes.md`), not on this one.
- Deliberate no-ADR for the page-layout/formset decisions: recorded in the approved
  #3660 spec review, the same precedent #3019 set above; ADR-0277 covers the
  questionnaire model itself.

## Tradition Slate (#3675)

**Purpose:** author the standard tradition-step lines once (shared by every
Beginning), and one Beginning's own slate (which traditions it offers, in
which state, with which own wording), on one admin page. Pattern mirrors the
Upbringing Builder: `superuser_required`, the contributor gate, plain Django
forms, `base_site.html`, a page-owned `extrastyle` link to `forms.css`.

- **Files** - `web/admin/tradition_slate/`: `views.py` (`tradition_slate`,
  `tradition_slate_review`), `forms.py` (`TraditionStateLineForm`/
  `SchoolingLineForm` - each carries its own identity field (`state`/`rank`)
  as a `HiddenInput`, never a free select - plus the two factory functions
  `state_line_formset`/`schooling_line_formset` that build a fresh
  `modelformset_factory` class per request, sized `extra=len(missing)`;
  `SlateForm`/`SlateFormSet`, an `inlineformset_factory(Beginnings,
  BeginningTradition, extra=1, can_delete=True)`, the one formset actually
  scoped to the page's Beginning), `live.py` (`rail_counts`, `checks`,
  `preview_line`, `price_text` - re-exported from the shared
  `web/admin/authoring/copy.price_text` (Distinction Builder review round 1
  promoted this page's own copy of it out; this page's own call sites are
  unchanged, its default `per_rank=False`), `state_line_display`/
  `schooling_line_display` for the derived-price + help-text pair each
  standard line's row shows).
  Templates in `web/templates/admin/tradition_slate/`: `page.html`, `_css.html`,
  `_rail.html`, `_preview.html` (the entry-line preview, a fragment included
  inside "The slate" module - deliberately not excluded from the styling
  guard's class scan, unlike the Upbringing Builder's standalone
  `_preview.html`). Both this page's and the Upbringing Builder's inline
  "clone a formset row" scripts were promoted to one shared file,
  `web/static/admin/js/builder_formsets.js` (`window.arxBuilderFormsets`:
  `nextFormIndex`/`announceFormsetAdded`/`cloneFromTemplate`, the last taking
  a `wrapperTag` - `"div"` for a whole panel, `"tbody"` for a bare `<tr>`,
  since a `<tr>` parsed into a plain `<div>` is silently dropped by the
  browser's own HTML parser) - #3675 review: this page had shipped a verbatim
  copy of that script.
- **A GET never writes to the database** (#3675 demo-fidelity ruling: a
  `get_or_create` on every GET is a guard by another name). `views._missing_states`/
  `_missing_ranks` diff the current DB against the fixed vocabulary
  (`TraditionState.values`, ranks 0-2); `forms.state_line_formset`/
  `schooling_line_formset` render one form per existing row plus one unsaved
  `extra` form per still-missing state/rank, each extra row's identity fixed
  by the formset's own `initial=` (never typed in, never a free select). A
  still-unauthored row is only written to the database the moment Save
  actually changes one of its visible fields - an author who leaves a new
  row entirely blank saves nothing for it. The three-plus-three sentinel
  the removed write used to stand in for now lives in `required_content.py`
  (below).
- **Character creation gap probes (#4104)** - the six rows the first roster PC
  stock-take found missing, each a REQUIRED dependency on the same panel:
  Beginnings that allow no species, Beginnings with no tradition on their slate,
  realms in the canon particle table (`CANON_NOBILIARY_PARTICLES`) with no
  `NobiliaryParticle` row, no `AppearanceSection` headings, a striking quality with no
  modifier target (#5283: `_probe_striking_quality_targets` asks
  `forms.services.striking.quality_targets()`, the game's own lookup, for allure, menace
  and majesty; it replaced the row for the three per-feature distinctions), and no
  `EnemyReason` (since #5255 a gap only once an active card asks for an enemy:
  `_probe_enemy_reasons`, which names the asking cards).
  Each names the rows in `missing` so a realm can be filled from the panel rather
  than by walking a draft into every stage.
- **Required-content sentinel** (`web/admin/tuning/required_content.py`) -
  `_probe_tradition_state_lines`/`_probe_schooling_lines`, both
  `DependencyTier.REQUIRED`: report a missing `TraditionStateLine`/
  `SchoolingLine` row for any `TraditionState` value / rank 0-2, and treat a
  row with a blank `entry_line`/`name` as missing too - the standard lines
  are shared by every Beginning, so a gap here is silent everywhere, not
  just on one Beginning's slate page.
- **Thread perk rows (#4458)** - two Required content rows in `required_content.py`.
  `thread-perk-points` (`REQUIRED`, `_probe_perk_points_lane`) is missing when no row of
  `ModifierLane.THREAD_PERK_POINTS` has a baseline above 0, the rows `perks._earned` can turn into
  points; it links the lane's rows. `thread-perks-that-do-nothing` (`TUNING`,
  `_probe_perks_that_do_nothing`) lists each `ThreadPerk` that no vow row names (`VowAddedEffect`,
  `VowStatScaling` or `VowSituationalPerk` by `focus_pick`), whose condition has no mechanic
  `inspect_condition_template` recognises (or has none), and that has no cast payload (non-zero
  `flat_intensity_delta`, a `sight_text` that a magical sight reads off the cast, a damage profile
  or an applied condition). The cast
  payload counts only for a perk with no thread kind or the technique kind, because only a technique
  thread reads it (`perk_casts._active_holdings`). A fixed number of queries however many perks
  (the condition prefetches). Tests: `ThreadPerkProbeTests` in `tests/test_required_content.py`.
- **Magical training points (slice 2 of #4659; replaced the #4457 Magic skill floor)** - a
  schooling stance has no training input on this page. Its points are the granted distinction's
  `magic_training_points` effect (`character_creation` modifier category) at the stance's rank,
  authored on the Distinction Builder; `CharacterDraft.magic_training_pool` sums them for a draft.
  Under each rank 1 and 2 row the page prints "Derived, read-only: " and then
  `live.schooling_training_preview(points)` ("grants <n> magical training points." or "grants no
  magical training points."); `views._render_page` reads every row's points in one query through
  `world.character_creation.offers.schooling_training_points(lines)` (keyed by rank, also used by
  the CG tradition serializer's `training_points`) and passes the preview as the fourth element of
  each `schooling_rows` tuple. Rank 0 reads "Rank 0 trains none.". Three TUNING Required content
  rows (`schooling-magic-skill-floors`, now listing each rank 1+ stance whose distinction has no
  `magic_training_points` effect, the key kept so the dashboard row is stable;
  `magic-skill-courses`; `path-suggestions-name-magic-skills`) list what is unset. Since #5326 two
  more TUNING rows sit beside them: `affinity-skills-taught` (`_probe_affinity_skills_are_taught`: Heroism
  and Villainy that no active Tradition on some Beginning's slate ticks on `Tradition.taught_skills`, or
  whose skill is inactive), `governed-skills-taught` (`_probe_governed_skills_are_taught`: an affinity's
  or fighting style's skill no active Tradition teaches) and `courses-taught-by-their-tradition`
  (`_probe_courses_taught_by_their_tradition`: a `SKILL_COURSE` offer on an active role whose Tradition does
  not teach its skill, each row `offer: role, skill`), and the consequence of `magic-skill-courses` now says
  that without a course characters raise those skills only through a mentor whose Tradition teaches them,
  unless a distinction lets them teach themselves. Tests:
  `web/admin/tests/test_tradition_slate.py`, `test_magic_skill_probes.py`.
- **Stats on each active Path (#5394, ADR-5394)** - the TUNING row `path-stat-counts`
  (`_probe_path_stat_counts`, label "Stats on each active Path", admin model `Path`) lists every
  active Path whose number of stats (`Path.stats`) is not its stage number. A magic check adds
  every stat of the roller's Path, and the ruled count is the stage number (1 for a Prospect
  Path, up to 6 for a Transcendent one). The list is a many-to-many saved after its row, so no
  database constraint holds the count: the Path admin form refuses more stats than the stage
  number and allows fewer, and a fixture load checks neither, which is why the probe exists.
  Each flagged row links the Path's edit page and says what to do (`_path_stat_count_text`:
  "<Path> has no stat: choose 1", "<Path> has 1 stat: choose 1 more", "<Path> has 2 stats:
  remove 1"). A Path with no stat is a legal state while staff decide it, and its magic check
  rolls with the technique's skill alone, so the Path stays listed until its count matches.
  The shared "Magic Check" check type has no row here: it is created by code and ensured by
  `world/seeds/config_prerequisites.py` (`magic_check`). Tests:
  `web/admin/tests/test_required_content.py`.
- **Credit** - `web/admin/authoring/credit.py:stamp_written`/`stamp_reviewed`
  take a single `CreditedContent` row rather than a whole route; the
  Upbringing Builder's own `credit.py` was generalised to loop its route's
  rows through these instead of stamping inline. The tradition slate page
  calls them directly on every `TraditionStateLine`/`SchoolingLine` a save
  actually changed (via each formset's own `.save()` return value) and on
  every `DistinctionOffer` row `_sync_schooling_offers` touches (below) - a
  `DistinctionOffer` is `CreditedContent` in its own right, not just the line
  that opens it (#3675 review Important 1: this was missing on first cut).
  `BeginningTradition` carries no authorship fields, so slate rows are never
  stamped. "Mark reviewed" likewise stamps every standard line, not the
  Beginning's own slate rows - the standard lines are shared, so review here
  is not per-Beginning.
- **A refused save drops the lines from the identity map** - validating a ModelForm writes
  the posted values onto the shared `SchoolingLine`/`TraditionStateLine`/`BeginningTradition`
  instances, so `_save_slate` renders the errors first and then calls
  `web.admin.authoring.identity_map.flush_refused_instances` over the three formsets (the
  Distinction Builder and Upbringing Builder do the same). Without it the next load showed
  the refused values and the corrected save found no change and skipped the write while
  reporting success (#4457 real-testing). Guard:
  `SchoolingFloorTest.test_a_correction_after_a_refused_save_is_written_to_the_database`.
  Reviewer: `tools/agents/idmapper-form-binding-reviewer.md`.
- **Stock admin pages** are covered site-wide; see "A refused stock admin save is put back
  in place" below.
- **Save-time side effect (`views._sync_schooling_offers`)** - a POST that
  validates saves all three formsets in one `transaction.atomic()` block,
  then keeps every `SchoolingLine`'s TRADITION_STEP `DistinctionOffer` in
  step with its `grants`: creates the offer (and credits it) for a line that
  gained a grant, keeps an existing offer's `distinction` and `is_active`
  in step (reactivating and crediting it if it had gone inactive), and
  **deactivates** (and credits) an existing active offer for a line whose
  grant was cleared - #3675 review Important 3: a cleared grant used to
  leave its offer active forever. A newly-created offer also flashes a
  message naming it. Its `name`/`player_line` are set from the schooling
  line's own at creation and corrected back to match on every later sync
  pass too - a TRADITION_STEP offer's wording is never typed on the
  Distinction Builder's own offer row, and the Distinction Builder's save
  view runs the mirror-image correction the other direction (Distinction
  Builder review round 1, Demo-fidelity defect A).
- **Reachability** - `web/admin/authoring/links.py:builder_url`/`builder_label`
  (generalised from `upbringing_builder_tags.builder_url`, which now
  delegates to it) resolve the "Open the tradition slate" object tool on the
  `Beginnings` change form (`admin_tradition_slate`, keyed by the Beginning's
  own pk) the same way they resolve "Open in Upbringing Builder" for
  `OriginTemplate`.
- **URLs** (superuser-only): `_tradition_slate/pick/` ->
  `admin_tradition_slate_pick` (`?pk=`, GET redirect, 400 on a missing/unknown pk -
  the Builders panel's own picker, #3675 Task 10), `_tradition_slate/<beginning_pk>/` ->
  `admin_tradition_slate`, `_tradition_slate/<beginning_pk>/review/` ->
  `admin_tradition_slate_review` (POST).
- **Checks (`live.checks`)** - every self-taught/teachers-gone standard line
  carries a drawback; those two drawbacks are each other's
  `mutually_exclusive_with` (worded without naming that attribute, since it
  is staff-facing copy); how many of this Beginning's slate lines are still
  at the model's default state (living masters); every schooling line with a
  grant has its active TRADITION_STEP offer (a warn that clears itself once
  the page is saved, since save is what creates/reactivates the offer); a
  schooling line with **no** grant but a still-active offer (a warn that
  only ever fires for a row edited outside this page, or one from before the
  deactivation fix shipped - saving this page always self-heals it).
- **What is authored here:** the three `TraditionStateLine` rows, the three
  `SchoolingLine` rows, and one Beginning's `BeginningTradition` slate
  (state, own wording, sort order). **What is not:** the `Tradition` row
  itself (name, description) - authored on its own stock admin page - and a
  `DistinctionOffer`'s own fields beyond what this page derives for the
  TRADITION_STEP chapter.
- Deliberate no-ADR: recorded in the approved #3675 spec, the same precedent
  #3660 set above.

## Distinction Builder (#3675, #3709)

**Purpose:** author one `Distinction` - its fields, every `DistinctionEffect`,
its `mutually_exclusive_with` M2M, and every `DistinctionOffer` that shows it
in a CG chapter - on one admin page in one transaction, fully replacing the
stock `DistinctionAdmin` for authoring. Pattern mirrors the Upbringing
Builder and the tradition slate page: `superuser_required`, the contributor
gate, plain Django forms, `base_site.html`, a page-owned `extrastyle` link.

- **Openers per chapter and the first look (#3709)** - the "Where it is
  offered" row renders every opener widget (`schooling_line`, `glimpse_tag`,
  `origin_choice`, `prompt`, `enemy_reason`, `enemy_degree`,
  `appearance_section`, `beat`, and since #4846 `unlocked_by`, the
  Final Touches chapter's card; the personality chapter, #5381 (the Identity chapter of
  #5255, moved to Final Touches), accepts none, so its row
  shows no opener and the "not opened by anything" check skips it; a card has one line
  there and it is always a choice, both refused by the model; the Builder's offers
  formset (`BaseDistinctionOfferFormSet`) counts the personality rows itself, because an
  inline formset leaves the parent key out of each row's validation and the unique
  constraint would otherwise surface as an `IntegrityError` page (cards that already exist
  are placed there many at once by the Distinction list's "Offer in the personality grid"
  action, `authoring.offers.offer_in_personality_grid`: superusers only, credited to the
  operator with a contributor linked on the spot as the paste does, one log entry per card;
  a card already placed, switched off there, or not active is left as it is and named; tests
  `tests/test_offer_in_personality_grid.py`); since #4872 each row also carries `group`, the heading a
  Backgrounds answer is listed under, and the "More" fieldset `asks_figure_name`) and
  `page.html`'s cascade shows the one(s) the row's
  chapter accepts (`live.opener_field_map` is chapter -> list now; the enemy
  chapter lists two). `OfferForm.__init__` limits `enemy_degree` to the two
  marking degrees. A "First look for" column (`OfferForm.first_look`, a
  `ModelMultipleChoiceField` of active Beginnings declared outside
  `Meta.fields`) is written by `views._set_first_look_pins` after the row is
  saved (`offer.first_look.set(...)` on the through model), never by
  `save_m2m`. `live._opener_checks` warns on a line with no opener ("not
  opened by anything; a player never sees it"). The reason and section
  pickers are `AutocompleteSelect`s, which is why `EnemyReasonAdmin` and
  `AppearanceSectionAdmin` (`world/character_creation/admin.py`) carry
  `search_fields`; `live.opener_link` links either to its change form.
- **Add from a table (#3709)** - `web/admin/distinction_builder/paste.py`
  (`distinction_paste`, one URL `admin_distinction_paste`; template
  `paste.html`; listed on the Import Data hub, #5001, and built on the shared
  paste scaffold above): superuser-only, additions-only bulk entry. `parse_table`
  reads pipe-separated rows in `COLUMNS` order (name, category, cost per
  rank, max rank, player line, description, effects as `+Target; -Target;
  immune:Target`, offered under as `personality|reason:<name>|
  degree:ruined|degree:destroy|appearance:<section>|glimpse:<tag>|
  lineage:<answer>|schooling:<line>|beat:<stage>/<beat name>|unlocked:<card>`
  (`personality` is a card in the personality grid of Final Touches, #5381; it takes no
  heading and one such token per row; the `rules`, `devotions`, `fears` and `identity`
  tokens went with their chapters), first look for
  as Beginning names; a `beat:` token (#4655) looks up an existing Life beat by
  life stage and name and creates the Backgrounds answer on it, never the beat; an
  a leading star on a first-look name (`*Reavers`, #4865) also marks that pin as part of the
  beginning's suggested life (`OfferFirstLook.preselected`); an
  `unlocked:` token (#4846) names the existing card that unlocks a Final Touches line,
  so a card made earlier in the same table is not found yet; an effect token whose
  target is `prestige` (`+150 prestige`, `-300 prestige`, #4852) makes the card's
  `societies.DistinctionPrestigeGrant` sidecar instead of a modifier effect, one per
  card and never without an amount; the effect token `figure` (#4872) sets
  `Distinction.asks_figure_name`, a person card the player names; a `beat:` token's third
  segment, `beat:childhood/Influences/Treatment`, is the `DistinctionOffer.group` heading
  the answer is listed under on the life page),
  resolves every name against existing rows (`_one`: unknown or ambiguous is
  an error), marks a row `create`, `skip` (slug exists, or the slug repeats
  in the table) or `error`; `table_digest` hashes every column of every row as
  it was read, so an edit after the preview is refused; the create POST re-parses, refuses a stale digest, any error row, or a username
  that is already another account's contributor (an operator with no contributor is linked
  to one on the spot, #5001), then `_create_rows` writes
  everything in one `transaction.atomic()` (distinction, effects, offer
  lines, pins; `stamp_written` on each; one admin `LogEntry` per
  distinction). No update path, no delete path, no created reference rows;
  a bulk edit would need its own ruling (ADR-0282).

- **Files** - `web/admin/distinction_builder/`: `views.py`
  (`distinction_builder`, `distinction_builder_review`), `forms.py`
  (`DistinctionForm` - every field the stock `DistinctionAdmin` fieldsets
  expose today, plus `is_active`/`tags`/`secret_by_default`/
  `default_secret_level` so this page can fully replace it, with
  `mutually_exclusive_with` widgeted `FilteredSelectMultiple`;
  `EffectForm`/`DistinctionEffectFormSet` and `OfferForm`/
  `DistinctionOfferFormSet` via `inlineformset_factory`, `OfferForm` also
  carrying `sort_order` - a small numeric input, the offer table's own
  ordering column), `live.py` (`price_text` - a thin wrapper over the shared
  `web/admin/authoring/copy.price_text(value, *, per_rank=False)`, promoted
  out of a duplicate this page had re-implemented from the tradition slate
  page's own `price_text` in review round 1; `effect_reads`,
  `opener_field_map`, `rail_counts`, `checks`, `sorted_offer_forms`; the
  chapter-ordering key and the offer preview itself
  (`CHAPTER_ORDER`/`offer_sort_key`/`PreviewLine`/`preview_from_offers`) were
  promoted out to the shared `web/admin/authoring/offers.py` (Task 9, #3675) -
  the Glimpse tag admin's own preview picks the same way among a tag's own
  offers, so `preview_line` here is now a one-line delegation to
  `preview_from_offers`). Templates in
  `web/templates/admin/distinction_builder/`:
  `page.html`, `_css.html`, `_rail.html`. The offer preview itself is the
  shared fragment `web/templates/admin/authoring/_offer_preview.html`
  (included inside "Where it is offered"; carries its own self-contained
  `<style>` rather than this page's `#distinction-builder-root` scope, so the
  Glimpse tag admin's change form - which has no such root - renders it
  correctly too), not a page-local `_preview.html` (retired, Task 9).
  `templatetags/distinction_builder_tags.py`
  carries `effect_reads` (the template-side wrapper: "" for an unsaved
  formset row rather than raising on a null `target`).
- **Stylesheets** - the page links `admin/css/forms.css` (form-row/help/
  submit-row - not linked outside `change_form.html`, #3667) **and**
  `admin/css/widgets.css` directly, matching what `change_form.html` links
  for the same `FilteredSelectMultiple` widget the "Cannot be held with"
  module uses (`forms.css` `@import`s `widgets.css` too, but this page asks
  for both rather than relying on the transitive import). The widget also
  needs the jsi18n catalog (`{% url 'admin:jsi18n' %}` in `extrahead`,
  loaded automatically by `change_form.html` but not by `base_site.html`).
- **Every field the form saves is drawn (#5241).** `DistinctionForm` is a ModelForm, so a
  field it lists and `page.html` does not draw is posted absent and saved as off, 0 or
  blank. The page shipped without `final_touches_prompt` and two fields since removed
  (#5283): none could be authored here, and every save cleared them.
  `BuilderEveryFieldTest` walks `DistinctionForm.base_fields` against the rendered page.
  The slug is not required: blank means "made from the name" (`clean_slug`, as the table
  paste makes it), because a required field under the folded "More" cannot be focused and
  the browser then stops Save with no message.
- **Rendering** - the top module's five main fields and the collapsed "More"
  fieldset (every other field the stock admin exposes) are plain
  `tuning-table` rows, not `admin/includes/fieldset.html` - "More" is a bare
  `<details>`/`<summary>`, native disclosure needing no admin collapse JS.
  Effects and offers are `tuning-table`-styled formsets; "+ Add an effect" /
  "+ Offer it somewhere else" clone the formset's own empty form client-side
  via the shared `web/static/admin/js/builder_formsets.js` helpers (there is
  no saved row to fetch a fragment for until the whole page is saved).
- **The opener cascade** - an offer row always renders all three opener
  widgets (`schooling_line` select, `glimpse_tag` autocomplete, `origin_choice`
  autocomplete), each wrapped `<span class="db-opener" data-opener="...">`;
  `page.html`'s inline script reads a `chapter -> opener field` map
  (`live.opener_field_map()`, `json_script`-embedded, built off
  `DistinctionOffer.opener_field`'s own public per-instance lookup rather than
  its private `_OPENER_FOR_CHAPTER` table) and hides the two the row's current
  `chapter` selection does not want, re-run on every `chapter` change and on
  every cloned row. Server-side validation is unchanged: the model's own
  `DistinctionOffer.clean()`, run automatically by `ModelForm._post_clean()`.
- **`origin_choice`'s autocomplete label** reads
  `"{template.name} › Q{slot.sort_order + 1} · {slot.name} › {choice.name}"`
  via `OriginTemplateSlotChoice.__str__` itself
  (`world/character_creation/models.py`) - both the AJAX search results and
  the widget's own pre-selected-option render call plain `str(obj)`, so
  overriding `__str__` covers both without a custom `AutocompleteJsonView`. A
  bare slot name is not unique across Upbringings, unlike the old
  `"{slot}: {name}"` form; the ordinal (matching the demo's own "Q2 · Who
  taught you") was folded in on review round 1.
- **A TRADITION_STEP offer's `name`/`player_line` are derived, not authored
  here.** They always mirror the schooling line's own wording - the save
  view's `_sync_tradition_step_offer_copy` overwrites whatever the form
  posted for those two fields on every TRADITION_STEP row after the formsets
  save (not just rows this request touched), and the tradition slate page's
  own `_sync_schooling_offers` does the same when a schooling line's wording
  changes there instead, so both writers agree (review round 1, Demo-fidelity
  defect A). `page.html`'s inline script swaps the "player reads" cell
  between an editable pair of inputs and read-only text plus the help "read
  from the schooling set; edit it there" the moment the row's `chapter`
  select's opener resolves to `schooling_line` - matching what the server
  will do to it on save, so the row never invites an edit that gets thrown
  away.
- **Autocomplete registrations** - `origin_choice`/`glimpse_tag` need their
  target models registered with `search_fields` (Django's autocomplete view
  404s otherwise): `GlimpseTag` already was (`world/magic/admin.py`);
  `OriginTemplateSlotChoice` got a standalone `ModelAdmin` registration
  (`world/character_creation/admin.py`) alongside its existing
  `OriginTemplateSlotChoiceInline` - the inline alone gives it no
  `search_fields` of its own.
- **URLs** (superuser-only): `_distinction_builder/new/` ->
  `admin_distinction_builder_new`, `_distinction_builder/pick/` ->
  `admin_distinction_builder_pick` (`?pk=`, GET redirect, 400 on a missing/unknown pk -
  the Builders panel's own picker, #3675 Task 10), `_distinction_builder/<pk>/` ->
  `admin_distinction_builder`, `_distinction_builder/<pk>/review/` ->
  `admin_distinction_builder_review` (POST).
- **Gate** - `@superuser_required`, then `current_contributor(request.user)`;
  an unlinked operator sees the setup guidance instead and nothing is saved.
- **Credit** - a POST that validates saves `DistinctionForm`, the effects
  formset and the offers formset in one `transaction.atomic()` block, then
  `stamp_written` (`web/admin/authoring/credit.py`) credits the distinction
  and every effect/offer the save actually touched - all three inherit
  `CreditedContent`. "Mark reviewed" stamps the distinction plus every one of
  its effects and offers in a separate POST.
- **Reachability** - `web/admin/authoring/links.py:builder_url`/
  `builder_label` add a `Distinction` branch ("Open in Distinction Builder"),
  read generically by `change_form.html`'s object-tools block the same way
  as `OriginTemplate`/`Beginnings`.
- **Checks (`live.checks`)** - offered somewhere (any active offer); every
  effect names a modifier target that exists (the FK is required, so this
  only ever warns for a row that reached the database some other way);
  description does not start with `PLACEHOLDER`; a LINEAGE offer whose
  `origin_choice` answer has gone inactive; a TRADITION_STEP offer whose
  `schooling_line` now grants a different distinction than this one.
- **Offer ordering** - both the offers table (`live.sorted_offer_forms`,
  reordering the formset's already-fetched `forms` in Python rather than its
  `queryset`, which stays in DB order for `is_valid()`/`save()`) and
  `preview_line` (via the shared `offers.preview_from_offers`, picking
  `min(offers, key=offer_sort_key)` over the fetched rows) sort by
  `OfferChapter`'s own declared sequence
  (TRADITION_STEP, GLIMPSE, LINEAGE, APPEARANCE, PERSONALITY) then `sort_order`
  then id - `chapter` is a plain `CharField`, so a DB `.order_by("chapter",
  ...)` sorts alphabetically, wrong order entirely (review round 1,
  Demo-fidelity defect B).
- **Rail modules, top to bottom:** "This distinction" (stat tiles), "Checks",
  "Preview" (the fixed line "The CG line, drawn as the player sees it,
  above.", matching the demo), "Credit" (written/reviewed-by plus "Mark
  reviewed").
- **What is authored here:** the distinction's own fields, its effects, its
  `mutually_exclusive_with` exclusions, and every `DistinctionOffer` line
  naming it. **What is not:** the standard tradition-step lines themselves
  (authored on the tradition slate page) or an Upbringing's questions/answers
  (authored on the Upbringing Builder) - this page only adds/edits the offer
  row that links a distinction to one of those.
- Deliberate no-ADR: recorded in the approved #3675 spec, the same precedent
  #3660/#3675 set above.

## Thread perk admin pages (#4458)

**Purpose:** one catalog of thread perks, edited on one form. `world/magic/perk_admin_shared.py` holds
the form, fieldsets and inlines both pages build on (`ThreadPerkAdminBase`), because admins never
import other admins: the Thread perk page (`world.magic.admin.ThreadPerkAdmin`, every perk) and the
Vow focus pick page (`world.covenants.admin.VowFocusPickAdmin`, the proxy, which fixes the thread kind
to the covenant role and leaves the Thread kind field off). `ThreadPerkConfigAdmin` (the refund
action point cost singleton) lives in `world.magic.admin` and points to the Scaling settings page for
perk points; its field cannot be 0 (`MinValueValidator(1)`).

- **Fieldsets** - What it is, Which threads it fits (Thread kind, the seven target fields, the two
  relationship type fields, Soul Tether role, Trait type, Resonance, Affinity, Required facet), When it
  can be bought (Minimum thread level, Resonance points needed, Requires), What it costs (Value, and a
  read-only Cost in perk points, worked out by `perk_cost` from the prefetched limits), What it does
  (Condition, a read-only list of the condition's recognised effects with an edit link, Intensity
  change, Cast line), Extras (Creation point cost, Discovery achievement, Codex entry, and a read-only
  Held by count: held rows only, one query).
- **Inlines** - limits, damage profiles and applied conditions on a technique thread (the Thread perk
  page only), perk-only situational bonuses (`VowSituationalPerk` rows with no role, through its
  `focus_pick` foreign key to the proxy, each with a change link to its own page for situations and
  rungs), and one inline per requirement model that can name a perk (`PERK_REQUIREMENT_INLINES`; the
  multi-class requirement has its own rows and is left to its own page).
- **Form rules** (`ThreadPerkAdminForm.clean`) - a target that does not fit the Thread kind, a second
  target, a relationship type on a kind that is not a relationship, a Soul Tether role on a kind that is
  not the capstone, and a `requires` chain that leads back to the perk, each a field error in plain
  words. The database constraints stay the backstop.
- **Prefetch** - the list reads each perk's limits with a plain `Prefetch` (no `to_attr`:
  `cached_limits` falls back to `limits.all()`, which the prefetch fills), so the Cost column costs no
  query per row.
- Tests: `world/magic/tests/test_thread_perk_admin.py`.

## Vow page (#4880, slice 2 of #4843)

**Purpose:** author one vow (a `CovenantRole`) on one page in one save: its own fields, its
`CovenantRoleTechniqueSpecialty` rows, its vow perks (`VowFocusPick`, the proxy of `ThreadPerk`
for the covenant role kind) grouped by the thread level each opens at, any level allowed, and
each perk's `ThreadPerkLimit` rows. Pattern mirrors the Distinction Builder:
`superuser_required`, the contributor gate, plain Django forms, `base_site.html`, a
page-owned `extrastyle` link to `forms.css` and `widgets.css`. Demo screens 2 and 7 of the
#4843 spec; flags are slice 4, the power preview slice 6 (#4930) and the style module
slice 7 (#4932).

- **Files** - `web/admin/vow_builder/`: `views.py` (`vow_builder`, `vow_builder_pick`,
  `vow_builder_review`), `forms.py` (`VowForm`, `SpecialtyFormSet`, `PickFormSet`,
  `LimitFormSet` and `limit_formset_for`, the per-pick `l<pick.pk>`-prefixed formset, like
  the Upbringing Builder's answers), `live.py` (pure reads: `picks_by_level`,
  `holders_by_pick`, `undeletable_pick_names`, `rides_summary`, `payload_summaries`,
  `stored_picks`, `holder_impact`, `pick_changes`, `description_clause`; dataclasses
  only). Templates in
  `web/templates/admin/vow_builder/`: `page.html`, `_pick.html` (one pick as a `<details>`),
  `_styles.html` (the combat styles module, #4932), `_rail.html`, `_css.html`.
- **Payload rows are not edited here.** `VowAddedEffect`, `VowSituationalPerk` and
  `VowStatScaling` rows show as one plain line each (an added effect through
  `summarize_vow_added_effect`; a perk from its beneficiary, kind, situations and magnitude,
  then each rung as "rung 1: <extra situation>, <magnitude> tenths"; a stat scaling from its target and bonus) with an "edit" link to the stock
  change form, and "+ Add" links to the stock add form prefilled
  `?covenant_role=<pk>[&focus_pick=<pick pk>]&_popup=1` (Django prefills FK fields from the
  query string; the autocompletes render the preselected option). Their child rows are
  edited there, following the 2026-11-01 ruling to reuse the stock forms through the popup.
  The page defines `dismissAddRelatedObjectPopup`, `dismissChangeRelatedObjectPopup` and
  `dismissDeleteRelatedObjectPopup`, which admin's `popup_response.js` calls on the opener
  after a popup save or delete: the popup closes and the page reloads, asking first with
  `confirm()` when the page holds unsaved edits.
- **Layout** - the vow's name is admin's own content title (no second heading); "The vow"
  module's chip is the covenant type and the description's first clause; the sub-roles row
  names each sub-role, linked to its own vow page; each specialty row shows how many
  techniques it rides. The vow perks table has a Level, Pick, Value, Limits, Cost (in perk
  points), Payload, Held by header row over collapsed `<details>` rows, whose Payload cell is the
  first payload line plus "+N more". One submit row: "Discard changes" (admin's
  `closelink`, back to the GET page) and Save, or "Save anyway" in Save's place while the
  holder warning shows.
- **Live cost** - the server shows the stored cost on a GET; `page.html`'s inline script
  refreshes the collapsed row's value and price on every value or limit edit, reading
  "3 (was 2)" when the price differs from the stored one (`data-stored-price`), and
  recomputes it with the same formula as
  `world.covenants.focus_picks.price_for`, reading the limit kind groupings and constants
  from a `json_script` (`views._price_rules`) built off `world.covenants.constants`, so the
  two cannot drift. New perks are cloned from the formset's empty form with
  `builder_formsets.js`: "+ Add perk at level N" for the habitual levels 10, 20 and 30
  (`views` passes `quick_add_levels`, which no longer limits the page), and a number box with
  "+ Add perk at that level" for any other level. A section is drawn for every level a perk
  sits at, in numeric order (`data-level-section`), and the script makes the section of a new
  level in order. A perk has no limits or payload until it is saved. The perk's full form (every
  target, requirement, condition and the cast payload) is its own admin page.
- **Held-pick warning** - a POST reads `live.stored_picks(role)` before any form binds
  (validation writes the posted values onto the identity-mapped picks and limits), then,
  once every form is valid, works out each saved pick's new price from the bound forms
  (`views._new_prices`, unsaved `ThreadPerkLimit` rows through `price_for`; a deleted pick
  is `None`). `live.holder_impact` lists every live holder of a changed pick: a vow thread
  (not retired) that holds it (`ThreadPerkHolding.objects.held()`), with the holder's key and
  every perk the thread holds with the points spent on each.
  `live.pick_changes` groups that by pick for the "Before you save" block (header chip
  "unsaved changes: N"): "Kneel's cost goes from 2 to 3 perk points. Two characters hold it.", then per
  holder "<N> points paid stay spent.", naming the other perks the thread holds. While
  it shows, the submit row's Save becomes "Save anyway" (`confirm_holders`); a POST without
  that field writes nothing. Nobody's perks are changed by the save: what a holder paid is
  stored on the holding (`points_spent`). A pick that a thread holds or once held cannot be
  deleted (`ThreadPerkHolding.perk` is PROTECT): `live.undeletable_pick_names` names them
  and the page refuses the save with that message.
- **Refused and warned saves** - the vow page restores in place, like the Soulfray Stage
  Builder, rather than flushing: `_VowForms.cache_guard()` keeps the vow, every specialty,
  pick and limit a form is bound to (a `CacheGuard`, plus `watch_created` on the three
  child models) before anything validates, and every POST path that does not commit (the
  setup gate, a refusal, the held-pick warning, an error in `_new_prices` or
  `live.pick_changes`, a save that raises) restores the kept values onto the same objects
  after the page renders. Flushing was not enough: a character's covenant-role handler
  holds memberships loaded with `select_related("covenant_role")` for the life of the
  process, a sub-role's `parent_role` and a holder row's `pick` point at the same objects,
  and combat reads blend weights, speed rank and flags off them. A pick marked for delete that still has payload rows is refused by the
  pick formset (their `focus_pick` is RESTRICT), naming the pick.
- **Credit** - one `transaction.atomic()` saves `VowForm`, the specialties, the picks and
  every surviving pick's limits, then `stamp_written` credits the vow, every created or
  changed pick (a pick whose limits changed counts) and every saved limit, and writes one
  admin `LogEntry` (CHANGE) for the vow. "Mark reviewed" stamps the vow, its picks and their
  limits in a separate POST.
- **Rail** - "Techniques this vow
  rides" (each specialty, which rides every catalog technique carrying its function, then
  the vow's added effects grouped by function and narrowing; a count and three names linked
  to their admin change pages, from one `world.covenants.added_effects
  .techniques_by_function` query narrowed by `effect_rides_technique`, the match the cast
  path uses), then "Power preview" (#4930), then Credit.
- **Power preview** - `web/admin/authoring/power_preview.py` `vow_power_preview(role)`,
  headed "Power preview . <vow name>" (a middle dot): the techniques the vow's added effects
  ride, by name, the first three priced (`PREVIEW_TECHNIQUES`) and the rest counted ("+N
  more"). Per technique: "No vow: N DE", "With base vow, level L: N DE" (rows with no focus
  pick riding it), then "With <pick>: N DE" (base plus that pick) for each pick with a row
  riding it; then the catalog rank row, "Catalog rank, level <level> <function>
  techniques: <n>th of <m>" (or "Catalog rank: the only level <level> <function>
  technique" when nothing compares); then a "Run the fight simulator" link to
  `admin_tuning?technique=&covenant_role=#panel-simulation`, or, for a technique with no
  action template, a muted line saying the simulator cannot cast it. L is the vow's highest
  pick level, or 10 with no picks, said in a muted line; then the line on what DE is and
  "Situational perks and stat scaling are not priced." Each figure is
  `evaluate_technique(...).baseline_de` with the vow term (`vow_effects`,
  `vow_thread_level`; see `docs/systems/tuning.md`), rounded, at the Techniques panel's
  default context and reference (`technique_analytics.default_context_and_reference`,
  cached by catalog revision).
- **Catalog rank** - the technique's best with-vow figure (its highest line) against the
  rounded baseline DE of every catalog technique with the same `level` carrying the
  function the vow rides it by (the first in `TechniqueFunction` order when several). The
  catalog figures are the Techniques panel's own corpus at its default knobs
  (`technique_analytics.default_catalog_reports`, `_evaluate_corpus`: its cache for the
  current catalog revision, else evaluated once and cached as the panel does). The
  technique counts once, at its with-vow figure; ties share the better rank
  (`catalog_rank`); `ordinal` and `rank_line` word it.
- **Preview queries** - one for the effects (payloads prefetched), one for the picks, one
  for the function tags, the priced techniques with their payload prefetches, one for the
  rank peers (`TechniqueFunctionTag` by function and level, `_peer_figures`), then the
  evaluator's own reads. The count is the same with one shown technique or three, and a
  fourth, unshown one adds none (`VowPowerPreviewTests`); the first load on a new catalog
  revision also evaluates the catalog once.
- **Combat styles that work with this vow (#4932)** - a main-column module after the focus
  picks, read only: Style (linked to its change page) / Works with this vow (a "works" or
  "does not work" chip, `.vb-fit`) / Skill / Holders using it (this vow's live primary
  memberships, `left_at` null and not secondary, whose sheet's `combat_style` is the style;
  a character in two covenants counts once) / What a mismatch costs (only for "does not
  work": "A holder fighting this style loses <skill> on attack and defense rolls; its hit
  stat and defense type still apply.", or, for a style with no active skill, "No style skill
  to lose; its hit stat and defense type apply as usual."). "No combat styles are authored
  yet." with none. Read by `web/admin/authoring/combat_styles.py` `styles_for_vow(role) ->
  list[StyleRow]`: whether a style works is `style_fit.styles_listing_vow(role)`, the
  batched form of `style_lists_vow` (a sub-role counts by its anchor), so the page and the
  roll's lapse test share one rule. Three queries however many styles.
- **URLs** (superuser-only): `_vow_builder/pick/` -> `admin_vow_builder_pick` (`?pk=`, GET
  redirect, 400 on a missing or unknown pk), `_vow_builder/<pk>/` -> `admin_vow_builder`,
  `_vow_builder/<pk>/review/` -> `admin_vow_builder_review` (POST).
- **Ways in** - the Combat roles panel's "Vow pages" picker, a "Vow page" column on the
  `CovenantRole` changelist, and the change form's object tool (`links.builder_url` /
  `builder_label`, "Open the vow page").
- **Not done here** - a perk's level change is not warned for (only cost changes and
  deletes are), and a new vow is made on the stock add form.
- Tests: `web/admin/tests/test_vow_builder.py` (journeys through the test client, the
  refused and warned saves leaving the cached pick as stored, `VowBuilderStylingTest`: in
  both states every class under `#vow-builder-root`, `<template>` contents included, has a
  rule reaching the page, no bare `<button>` in a `.submit-row`, one `<h1>` in `#content`)
  and `test_vow_builder_live.py` (holders by pick, holder impact, pick changes).
  `VowPageRestoreTests` checks each refusal shape and a save that raises through a fresh
  read, a membership the handler loaded before the POST and a sub-role's `parent_role`.
  Deliberate no-ADR: the page layout and the warn-then-confirm save follow the approved
  #4843 spec and its 2026-11-01 rulings.

## Power Builder (#5066 item 8)

A superuser admin page for "I want people to be able to do X": one page per `Application`.
`web/admin/power_builder/` (`views.py`: `power_builder`, `power_builder_pick`,
`power_builder_review`; `forms.py`; `live.py`, pure reads; `constants.py`: `SourceKind`,
`GrantMode`), templates in `web/templates/admin/power_builder/` (`page.html`, `_rail.html`,
`_css.html`). URLs: `_power_builder/pick/` (`?pk=`, 400 on a missing or unknown pk),
`_power_builder/new/` (`?capability=` preselects the capability), `_power_builder/<pk>/`,
`_power_builder/<pk>/review/` (POST).

- **What people can do** - the Application's own fields (name, capability, needs the property,
  where, way of moving, dodges, description) edited in place, and a plain sentence of what it
  means (`live.plain_words`).
- **Compare at** - a GET form (`?power=&trait=&rank=&severity=`, defaults 6 / 3 / 2 / 1),
  never stored. Strength at reference: a technique is
  `TechniqueCapabilityGrant.calculate_value(effective_power=power)` and one level better
  `scaled_strength(value, 2)`; trained ability `TraitCapabilityDerivation.calculate_value(trait)`;
  a condition its value times severity when it scales with severity, else its value; a
  distinction `DistinctionEffect.get_value_at_rank(rank)`.
- **Techniques that do it** - every technique granting the capability and carrying the needed
  property: gift and path (the paths whose `PathGiftGrant.starter_techniques` list it, else "no
  path"; a minor gift is labelled), its properties as ticks, the grant's base and per power,
  strength, "a cast: N anima, its own roll" (the technique's own `anima_cost`), "edit all",
  and a "remove grant" tick (also on the near misses that grant it) that deletes the
  `TechniqueCapabilityGrant` on save.
- **Other ways to do it** - every `TraitCapabilityDerivation`, every `ConditionCapabilityEffect`
  with a positive value (its condition template's properties as ticks, once per condition) and
  every `DistinctionEffect` whose target's `target_capability` is the capability, with
  strength, "N physical fatigue" (`MovementConfig.dodge_fatigue_cost`, field default without a
  row), and whether it does the application ("no property", or no strength at this reference).
- **One step away** - techniques granting the capability without the property (tick it), and
  techniques carrying the property without a grant ("grant it" plus base and per power).
- **Add a technique that does this** - gift, path (only paths with a `PathGiftGrant` for that
  gift, or "no path"), name, the application's property pre-ticked, grant base and per power. The gift's substance
  property is carried by every technique of the gift (#5125), so there is no tick for it; a note
  on the gift choice names it, and a technique that carries the application's property that way
  lists as doing it (`technique_marks.substance_property_ids_by_technique`). Created through
  `create_technique` (shared cast template, level 1, intensity 1, control 1, physical, the effect
  type of the first technique that does it, else the first by name, and that type's
  `base_anima_cost`), then the grant, then added to the path grant's techniques.
- **Rail** - the capability's other applications (way of moving, where, needed property, how
  many sources do it) and "+ New application of <capability>"; the `MovementConfig` reach bands
  with a link to Movement settings; Credit with "Mark reviewed".
- **Save** - one `transaction.atomic()`; writes only what changed, credits the Application and
  each credited row it touched (a technique, a condition template, a distinction effect) with
  `stamp_written`, one admin `LogEntry`. Source rows are plain forms; the Application's
  `ModelForm` and every row the save can write are kept in a `CacheGuard` before validating
  and restored on every path that does not commit (refusal, setup gate, an error).
- **Ways in** - the Authoring Workbench's Builders panel ("Let people", every Application by
  capability labelled by `live.picker_label`, e.g. "Evade (dodges, lands by blinking)", Open,
  "New application"), and "Open in the Power Builder" on the Application change
  form (`links.builder_url`).
- Journey: `src/integration_tests/test_power_builder_journeys.py`.

Full reference: `docs/systems/mechanics.md` "Power Builder".

## Volatile object kind builder (#4154)

A superuser admin page for one kind of volatile object: the `Property`, its
`PropertyDetonation` (consequence pool and `amplify_percent`) and the `Application` rows
that pair a capability with it, on one page in one save. `web/admin/volatile_kind_builder/`
(`views.py`: `volatile_kind`, `volatile_kind_pick`; `forms.py`; `live.py`, pure reads;
`save.py`), templates in `web/templates/admin/volatile_kind_builder/`. URLs
`_volatile_kind/pick/` (`?pk=` a property with a detonation, 400 otherwise),
`_volatile_kind/new/`, `_volatile_kind/<property_pk>/`. The existing separate admins stay.

- **Four fieldsets** - The property (name, category, short description); When it goes off
  (the pool, its entries read-only by outcome tier with each consequence's effects on one
  line and its narration, the amplify percent); Which capabilities can set it off (one row per
  `Application` whose `target_property` is this property, plus a blank row and "+ add
  another"); Where it is used (read-only: objects carrying the property, in how many rooms,
  and situation templates whose challenge templates list it). The submit row is admin's own
  three buttons (Save, Save and add another, Save and continue editing).
- **Plain forms, so a refusal writes nothing** - every form is a `Form`, not a `ModelForm`;
  the view assigns cleaned values only after all are valid, inside one `transaction.atomic()`,
  with every row the save can write kept in a `CacheGuard` and restored on any path that does
  not commit.
- **A default challenge lists the property** - saving an application with a default template
  also get-or-creates a `ChallengeTemplateProperty` (value 1, the plain "acts on this
  property" link the seeders write) for that template and property: the combat path offers
  and re-validates a set-off only when the template lists the property. The builder never
  removes an old `ChallengeTemplateProperty` link when an application's default template
  changes, because the template may be shared or the link may have been authored by hand; remove
  a stale one in the existing admin. The save also creates the application's
  `ChallengeApproach` on that template (`_ensure_approach`), copying the check type from the
  template's first approach and crediting it; a template with no approach to copy from is
  refused by name ("<template> has no approach to copy a check type from. Give it one
  first."). The default-template field's help text says the template's own success effects
  also apply when the object is set off.
- **Credit** - the property and each application the save wrote are `stamp_written` to the
  operator's contributor; an unlinked operator sees the setup guidance and nothing saves.
- **Ways in** - the "Open in the Volatile object kind builder" object tool on a
  `PropertyDetonation` change form (`links.builder_url`) and an object tool on its changelist
  (`admin/arxii/propertydetonation/change_list_object_tools.html`).
- Links `admin/css/forms.css` itself (#3667). Journeys:
  `src/integration_tests/test_volatile_object_kind_builder_journeys.py`.

## Combo map (#4891, slice 3 of #4843)

**Purpose:** one read-only page per condition property and per condition template: the
conditions carrying the property (on the template, or "(stage N only)"), then Set by (every
authored row that lands one of those conditions: Source, Kind, Lands) beside Read by (every
row play reads it through: Reader, Kind, Does), each row linked to its admin change page.
Demo screen 3 of the #4843 spec.

- **Files** - `web/admin/combo_map/`: `sources.py` (`SETTER_SOURCES`, `READER_SOURCES`,
  `EXCLUDED_FIELDS`: one entry per model field pointing at `Property`, `ConditionTemplate` or
  `ConditionStage`, each source naming its kind label, its field, the row its label links to
  and its Lands/Does text; an exclusion says why), `live.py` (pure reads:
  `conditions_carrying`, `properties_carried`, `setters_for_conditions`,
  `readers_for_property`, `readers_for_properties`, `readers_for_condition`, `property_map`,
  `condition_map` -> `ComboMap` with `set_by_nothing`/`read_by_nothing`), `views.py`.
  Templates in `web/templates/admin/combo_map/`: `page.html`, `_css.html`.
- **Thread perks on the map (#4458)** - a perk of any kind is a setter through its `condition_template` and its
  `ThreadPerkAppliedCondition` rows (linked to its `ThreadPerk` page), and a perk-only situational row reads a
  property under its perk's name (the readers select `perk__focus_pick`, so a perk-only label needs no lookup per
  row). `VowFocusPick.condition_template` is an excluded field: the proxy shares the `ThreadPerk` column.
- **Setters and readers** - a setter lands a template (play starts it at its first stage; no
  authored row lands a stage). Config singletons count (Soulfray, Drift, Fury, Standoff,
  Vitals, Social maneuver, Audere, and since #5381 the quirk config's Dismay link). #5381's
  personality cards are on the map too: a distinction that gives its holder a condition
  (`Distinction.granted_condition`) and a distinction's crashout rows
  (`DistinctionCrashoutCondition`, linked to the distinction's page) are setters, and a
  condition percent target (`ModifierTarget.target_condition`) is a reader whose Does line
  says which of the three percents it is: the build rate, the penalty percent, or the
  control percent, which no rule uses yet. Draft rows, removers, play-state rows, a condition's own
  effect rows and properties used in another sense (standoff drives, battle-unit, item and
  persona properties, object-property-only matches) are excluded with their reason. A field
  can be both: `ConditionOnCheckConfig.immunity_condition` lands immunity and gates on it.
- **Completeness guard** - `tests/test_combo_map_sources.py` walks every model field that
  points at the three models and fails, naming `Model.field`, on one in none of the lists, and
  on a listed field that no longer exists. A new setter or reader has to be classified.
- **Condition page** - the properties it carries (linked to their property pages), its
  setters, then Read by grouped: readers naming the condition itself (or one of its stages),
  then one group per property it carries.
- **Marks** - a carrying condition nothing lands reads "Set by nothing" in the Set by table;
  an empty reader group reads "Read by nothing". Flags only, drawn where the data shows a side
  empty; per-row engine gaps (the demo's "damage doesn't read target conditions") have no
  authored row behind them and are not drawn.
- **URLs** (GET only; staff with view or change permission on `Property` /
  `ConditionTemplate`, 403 otherwise): `_combo_map/property/<pk>/` ->
  `admin_combo_map_property`, `_combo_map/condition/<pk>/` -> `admin_combo_map_condition`,
  `_combo_map/property/pick/` and `_combo_map/condition/pick/` (`?pk=`, redirect, 400 on a
  missing or unknown pk).
- **Ways in** - the Combat roles panel's Combo map row (two pickers), and a "Combo map" object
  tool on the property and condition change forms (`links.combo_map_url`, the
  `authoring_tags.combo_map_url` filter in `change_form.html`).
- Tests: `tests/test_combo_map_live.py` (carriers, setters, readers, marks),
  `tests/test_combo_map.py` (both pages through the client, the gate, the pick routes, the
  change-form links, a query count that stays flat as rows are added, and the styling
  test: every class under `#combo-map-root` has a rule reaching the page, with and without
  gap marks).
  Deliberate no-ADR: the page follows the approved #4843 spec.
- **Batched reads (#4906)** - `properties_carried_by(templates)` and
  `readers_for_conditions(templates)` answer for many conditions at once, keyed by pk;
  `properties_carried` and `readers_for_condition` call them. `SetterRow.condition_pk`
  carries the landed template, so nothing joins setters to conditions by name.
- **What a source costs to read (#5352)** - no query per source field. A source's table is
  a staff-written lookup unless the source says `read_by_query=True`. `live._rows_naming`
  loads a lookup whole once per process through `cached_all(field, *related)`, which joins
  what the rows point at into that one load, and filters it in memory on every later read.
  The `read_by_query` sources are the tables play writes or that hold a row per character
  or item (worn items, techniques, alternate selves, mage scars, story beats) and the one
  M2M join table (threat pool conditions), which has no identity map. `live._queried_rows`
  reads those together: one UNION query finds the matching rows in all of them, then one
  query per source that has any loads them. A new source on a table play writes must say
  `read_by_query=True`; `tests/test_combo_map_sources.py` fails a lookup source whose
  manager has no `cached_all`. A setter's `narrow` is a test run on the row, not a `Q`.
  Rows written by another process (a shell, a deploy step) reach the map on the next
  restart, as with every `cached_all` table.

## Missing combat content (#4906, slice 4 of #4843)

**Purpose:** demo screen 6. Five Required content flags on a vow's combat kit, on their
own page with a link to fix each flagged row. Flags only: nothing is blocked, no save
path changes.

- **Flags** - `web/admin/tuning/combat_role_flags.py`, each a `CustomProbe` on a `TUNING`
  `ContentDependency` in `combat_role_declarations()` (also in the Ops Required content
  panel): Vow with no picks (none of its own, nor on its anchor for a sub-role; vow page),
  Condition set, never read and Condition carrying a read property, set by
  nothing (both through the combo map's batched reads; the condition's combo map), Pick
  with a blank payload (a vow perk no stat scaling, situational row, added effect or condition
  names; a situational row counts whether or not it names a vow; vow page), and Style nothing uses (#4932: a `CombatStyle` no
  `Tradition` teaches, "<style> (taught by no Tradition)", or with no `compatible_roles`,
  "<style> (works with no vow)", one row naming both when it has both, and neither for a style ticked as taught by every
  Tradition or working with every vow (#5961); one query; the
  style's change page). Each names its rows in `ProbeResult.flagged`
  (`FlaggedRow(text, url)`) as well as `missing`.
- **Page** - `tuning/combat_content_views.py` `combat_content`, `_combat_content/` ->
  `admin_combat_content`, superuser-only (`superuser_required`). Template
  `templates/admin/tuning/combat_content.html` (extends `base_site.html`, includes
  `_panel_css.html` for `tuning-panel`/`tuning-table`, its one own class styled inline):
  breadcrumb Home > Ops > Required content > Combat roles, an admin module headed "Combat
  roles" with the tag "flags only, nothing blocked", then a Flag / What / Fix it table of
  the open flags: one table row per flagged row, the flag's label spanning them, and a Fix it
  link per row whose text is the flag's `FIX_LABELS` entry ("vow page", "their picks",
  "combo map", "style") and whose `aria-label` names the row. With nothing open, "Nothing is flagged."
- **Panel** - `combat_roles._missing_combat_content_link` runs
  `collect_combat_role_flags()` on every front-page load for a superuser. The count is
  `CombatRolesLink.flag_count`, drawn as a `.combat-roles-flagdot` pill (`arx_admin.css`)
  before the note.
- **Queries (#5352)** - a repeat load of the five flags makes at most 9 queries, plus one for
  each `read_by_query` combo map table that has a matching row, however many vows, picks
  or conditions there are and however many source fields the combo map lists. The
  first load in a process also reads each staff-written source table once. The two
  condition flags share one read of the map: `combat_role_declarations()` hands both the
  same cached `_condition_wiring`, which lasts for that one list of declarations.
  `tests/test_combat_role_flags.py` `QueryCountTest` holds the bound
  (`REPEAT_LOAD_QUERIES`), checks that a new source field adds no query, and checks what
  the flags add to the front page and to this page.
- Tests: `tests/test_combat_role_flags.py` (each flag's positive and negative cases and
  links), `tests/test_combat_content_page.py` (the page through the client, the gate, the
  links opening, and the styling test), `tests/test_combat_roles_panel.py` (the row's
  count). Deliberate no-ADR: the page follows the approved #4843 spec.

## Kit view (#4918, slice 5 of #4843)

**Purpose:** demo screen 4. One real character's combat kit on one read-only page: each
technique it knows with what its vows add, the perks its threads hold with the
points spent on them, and the sheet facts beside them, the combat style among them (slice 7, #4932).

- **Files** - `web/admin/kit_view/`: `live.py` (pure reads, frozen dataclasses: `kit_for(sheet)
  -> Kit`, built from `known_techniques`, `vow_levels`, `technique_lines`, `pick_levels`,
  `held_vows`, `sheet_facts`), `views.py` (`kit_view`, `kit_view_pick`). Templates in
  `web/templates/admin/kit_view/`: `page.html`, `_css.html` (classes under `#kit-view-root`).
- **Techniques, with what the vow adds** - Technique (linked, its function tag labels under
  it) / Base (the technique's `cached_effect_summary` line) / Vow adds (level N, when the
  character holds one primary vow). The vow lines come from
  `world.covenants.added_effects.vow_added_effects_on_techniques`, the static view, which
  ignores unlock level, context, situation and frequency by design: "Base: <line>" first,
  then "<pick>: <line>" per chosen pick (by level, then name); with more than one live vow
  the base group is named "<vow> base". Each line is `summarize_vow_added_effect`. A row
  whose `unlock_thread_level` is above the character's thread level on that vow is
  still listed, chipped "unlocks at level N"; a row whose beneficiary is not the holder's
  own casts is chipped "rides <beneficiary>". A technique with no line reads "nothing: <vow>
  adds nothing to <function>" ("it carries no function tag" / "no engaged vow" otherwise).
  A fourth column, Preview (#4930), is the technique's DE with those vow lines
  (`power_preview.preview_de`) at the highest thread level among their vows (a secondary
  vow's lines are priced at full potency), the technique's own DE with no line, and "n/a"
  for a technique with no function tag.
- **Vow perks held** - per live primary vow and perk level with a held perk: "Level N
  . <picks>" (each linked to its `VowFocusPick` change page) and "<spent> points", the sum of
  `points_spent` over the held perks on the vow's thread (`ThreadPerkHolding.objects.held()`,
  one query). Links to the vow page.
- **Perks on other threads** (`live.other_perks`) - every perk held on one of the character's live
  threads that is not a vow thread: "<thread> . <kind> . <perk>" (linked to its `ThreadPerk` change
  page) with "<spent> points", and "not working yet" when the perk is not active. The thread reads as
  its own name, else the name of the trait, technique, gift, facet or mantle it is woven on, else
  its kind. One query for the held rows (anchors selected with them), plus the batch active
  reader `active_perk_levels_by_sheet` (one more query) when any perk is held.
- **Sheet** - Path . Gift (newest path history row, gift names), each live vow (linked to its
  vow page, thread level, "not engaged" chip; secondary vows labelled), and Defense: the
  defense type of the sheet's combat style (#4975, the same for every vow held), or "No combat
  style". Then Style
  (#4932): the sheet's `combat_style` linked to its change page, then per held primary vow
  " . works with <vow>" or " . not a style for <vow>: its skill does not count on attack and
  defense rolls" (just " . not a style for <vow>" for a style with no active skill), the
  resolved sub-role tested with `style_fit.style_lists_vow` through
  `authoring.combat_styles.style_on_vow` (`HeldVow.style`, `SheetFacts.style` and
  `style_lines`); "No combat style" with none, the name alone with no primary vow. A
  character
  with no vow, no technique or a secondary vow only renders and says what is absent.
- **Queries** - fixed however many techniques, added effects or picks (a styled sheet adds
  the style's own reads and one query per primary vow; an unstyled one adds none): 25 for
  the kit reads
  (`tests/test_kit_view_live.py` `KIT_QUERIES`, four of them the preview frame), 26 when the
  character also holds a perk on a non-vow thread (`KIT_QUERIES_WITH_OTHER_PERKS`), 32 for the
  whole request (`tests/test_kit_view.py` `PAGE_QUERIES`, mostly admin chrome). A technique
  whose own or vow rows apply conditions costs the evaluator's per-row lookups. Function tags are read with
  one `values_list` (`function_tags_by_technique`), never prefetched onto the identity-mapped
  techniques (ADR-0263).
- **URLs** (GET only; staff with view or change permission on `CharacterSheet`, 403
  otherwise): `_kit_view/<sheet_pk>/` -> `admin_kit_view` (404 for an unknown sheet),
  `_kit_view/pick/` -> `admin_kit_view_pick` (`?pk=`, redirect, 400 on a missing or unknown
  pk).
- **Ways in** - the Combat roles panel's Kit view row, and a "Kit view" object tool on the
  `CharacterSheet` change form, through `links.kit_view_url` and the
  `authoring_tags.kit_view_url` filter in `change_form.html`.
- Tests: `tests/test_kit_view_live.py` (base and pick lines, an unchosen pick absent, the
  unlock and rider marks, nothing added, held points, no vow, secondary only, a sub-role
  holder's anchor picks, the query pin), `tests/test_kit_view.py` (each module through the
  client, the gate, the pick route, the sheet change-form link, the request query pin, and the
  styling test: every class under `#kit-view-root` has a rule reaching the page, with and
  without a vow), `tests/test_combat_roles_panel.py` (the row and its picker). Deliberate
  no-ADR: the page follows the approved #4843 spec.

## Standoff Profile Builder (#4354)

**Purpose:** author one creature template's standoff profile - its `cause` and
`cause_margin_percent`, every `CreatureDrive` and every template-owned `FactionRule` - on one
page in one transaction, replacing the two stock inlines the creature template change page
used to carry. Same pattern as the Builders above: `superuser_required`, the contributor gate
(an unlinked operator sees the shared setup guidance and nothing saves), `base_site.html`
with `forms.css`/`widgets.css` linked by the page itself, `builder_formsets.js` for "+ Add".

- **Files** - `web/admin/standoff_profile/`: `forms.py` (`StandoffProfileForm` with the
  affiliation (#4361), `CreatureDriveFormSet`, `FactionRuleFormSet`; `FactionRule.rule` uses the
  predicate rule widget since #4361), `live.py` (`drive_context`: each drive's property
  description and the approaches and terms that reach it; `grade_preview`: each approach and
  terms graded for an example character of `?level=` against one member of that level,
  through the shared `social_target_difficulty` with no actor; `cause_check`: a plain-text
  reading against an example party of `?party=`; `placements`), `views.py`
  (`standoff_profile`). Templates in `web/templates/admin/standoff_profile/`: `page.html`,
  `_rail.html`, `_css.html`.
- **Ways in** - the "Open the Standoff Profile Builder" object tool on the creature
  template's change page (`links.builder_url`'s `CreatureTemplate` branch).
- **URL** - `_standoff_profile/<template_pk>/` -> `admin_standoff_profile`.
- **Credit** - a valid save credits the template (`stamp_written`); drives and faction rules
  are not credited content. A refused save drops the template and the posted drive and rule
  rows from the identity map, since validating a ModelForm writes the posted values onto the
  shared instance.
- **Guard** - `web/admin/tests/test_standoff_profile_builder.py`'s styling test, the same
  "the rule must reach the page" check as the other Builders.

## Placement page, Faction Rules page and the predicate widget (#4361)

- **Placement page** - `web/admin/standoff_placement/` (`views.py`: `beat_line_placement`,
  `mission_line_placement`; `forms.py`: `BeatLineForm`/`MissionLineForm`, `DrivesForm` (one
  "Here" pick per template drive: same, a strength, Remove), `AddedDriveFormSet`,
  `SuppressionsForm`). Templates `web/templates/admin/standoff_placement/` (`page.html`,
  `_rail.html`). Writes the opponent line's placement fields, its `OpponentLineDrive` and
  `OpponentLineFactionRuleSuppression` rows through `world.standoffs.services.placement
  .save_placement` in one transaction (a `ValidationError` from it lands on the rules form and
  the line is flushed from the identity map). URLs `_placement/beat/<line_pk>/` ->
  `admin_placement_beat`, `_placement/mission/<line_pk>/` -> `admin_placement_mission`.
  Reached from `BeatOpponentLineInline`'s "Edit placement" column and the mission line change
  page's object tool (`links.builder_url`). Lines are not credited; no contributor gate.
- **Faction Rules page** - `web/admin/faction_rules/` (`views.py`:
  `organization_faction_rules`, `society_faction_rules`; `forms.py`: `OrganizationRuleFormSet`,
  `SocietyRuleFormSet` reusing the builder's `FactionRuleForm`, `CharacterTestForm`; `live.py`:
  `organization_reach`, `society_reach`, `find_character`). Templates
  `web/templates/admin/faction_rules/`. Rail: inherited rules with the precedence rule, reach,
  and a GET "test a character" run through `standoffs.services.faction_rules
  .run_rules_against` with `explain_leaf_for_staff` reasons. URLs
  `_faction_rules/organization/<org_pk>/`, `_faction_rules/society/<society_pk>/`. Reached
  from the Organization and Society change pages' "Edit its faction rules" object tool.
- **Predicate rule widget** - `web/admin/predicate_widget.py` (`PredicateRuleWidget`,
  `PredicateRuleField`) and `web/static/admin/js/predicate_widget.js`: draws the mission
  studio's builder over a hidden JSON textarea from `world.predicates.catalog.leaf_catalog()`
  (json_script beside each widget), re-inits on `formset:added` for cloned rows, and leaves
  the raw textarea showing when the JSON does not parse. Used by `FactionRuleForm`, so the
  Standoff Profile Builder gets it too.
- **Shared styling** - all three standoff pages include
  `admin/standoff_profile/_css.html`, now scoped to a `.sp-root` class (each page's root keeps
  its own id), which also carries the widget's `.pred-*` rules.
- **Guard** - `web/admin/tests/test_faction_rules_page.py` (render, save, character test,
  links, and the same styling test for both new template directories).

## Being Service builder and Answer builder (#4333)

**Purpose:** a staff-owned being's service (Ruling 8: the one place its pledge types and
answers are written). Same pattern as the Builders above: `superuser_required`, the
contributor gate, `base_site.html` with `forms.css`/`widgets.css` linked by the page,
`builder_formsets.js` for "+ Add".

- **Being Service builder** (slice 2) - `web/admin/being_service/` (`views.py`, `forms.py`,
  `live.py`), templates `web/templates/admin/being_service/`. Writes `BeingResonance`,
  `BeingFacet` and `Pledge` rows together; opens on `_being_service/<being_pk>/`
  (`admin_being_service`). Each saved pledge type shows "N of 5 outcome tiers written" with a
  link into the Answer builder; the rail counts held answers; a check warns on a pledge
  type no answer can be drawn for.
- **Answer builder** (slice 3) - `web/admin/answer_builder/` (`views.py`: `answer_builder`,
  `answer_builder_review`, `answer_builder_delete`; `forms.py`: `AnswerForm` with
  autocomplete clue and pool pickers, which is why `AnswerAdmin` is registered;
  `SacrificeLineFormSet`; `live.py`: coverage, linked-row context, preview, checks, credit),
  templates `web/templates/admin/answer_builder/` (`page.html`, `_row.html`, `_rail.html`,
  `_css.html`). URL `_being_answers/<being_pk>/?pledge=<pk|none>&tier=<outcome pk>&answer=<pk|new>`
  (`admin_answer_builder`), plus `.../review/<answer_pk>/` and `.../delete/<answer_pk>/`
  (POST). The cell's being, pledge type and tier come from the query, never the form, so
  `Answer.clean` checks the tier rules for the cell being edited. Save credits the answer;
  "Save and edit <next tier>" moves along the row. A held answer refuses delete (PROTECT).
- **Ways in** - the being's change form (`admin/arxii/worshippedbeing/change_form_object_tools.html`
  adds "Open the Answer builder" beside `change_form.html`'s Being Service link), each
  builder's object tools, and the Deity Editor's Overview card.
- **Guards** - `web/admin/tests/test_being_service_builder.py` and
  `web/admin/tests/test_answer_builder.py`, each with the "the rule must reach the page"
  styling test.

## Soulfray Stage Builder (#4089)

Which template is "Soulfray" is `SoulfrayConfig.condition` (#4122), read through
`world.magic.services.soulfray.soulfray_stages()`, so renaming the template does not
empty the builder. With the field unset the builder lists nothing and the Required-content
row `soulfray-condition` flags it.

**Purpose:** author one Soulfray `ConditionStage`'s whole consequence ladder - its own
fields, its on-entry conditions, the `ConditionCheckModifier` penalty tied to it, its
consequence pool (its own rows, plus optionally one shared parent pool), every row of
"what the roll can draw" (own or shared), and each own row's effects - on one admin
page in one transaction. Pattern mirrors the Distinction and Upbringing Builders:
`superuser_required`, the contributor gate, plain Django forms, `base_site.html`.

- **Ways in** - the Builders panel's "Soulfray Stage Builder" row (above); the "Open in
  Soulfray Stage Builder" object-tool button on a Soulfray stage's own `ConditionStage`
  change form (`web/admin/authoring/links.py:builder_url`'s generic `ConditionStage`
  branch, gated by `world.magic.services.soulfray.is_soulfray_stage`; it renders nothing
  on a non-Soulfray stage); both Required-content rows below, whose `admin_url` opens
  straight into the stage with the gap; the bare `_soulfray_builder/` opens the first
  stage by `stage_order`, or redirects to the Authoring Workbench with an error when no
  Soulfray stages exist yet.
- **Files** - `web/admin/soulfray_builder/`: `views.py` (`soulfray_builder`,
  `soulfray_builder_review`, `soulfray_builder_index`, `soulfray_builder_pick`),
  `forms.py` (`StageForm`; `OnEntryFormSet`; `PenaltyForm`; `PoolForm` - picks the
  stage's pool or names a new one, and its one-level-deep shared parent. The pool select
  offers only `stage_pool_choices()`: Soulfray stage pools plus pools nothing else uses
  (`held_pool_ids()` walks every reverse relation onto `ConsequencePool`, hidden
  `related_name="+"` ones included, so a technique's clash pool, a trap's or an item's never
  shows; a pool some non-Soulfray stage holds, or some pool other than a Soulfray stage's
  own inherits from, is held too). The relations are UNIONed into one subquery, so the
  list is one query however many pools or consumers exist (pinned by `assertNumQueries`).
  The parent select never offers the stage's own pool. A switched pool whose parent
  select the author left alone keeps its own parent (`clean` swaps it in, and the page
  script resets the select to the chosen pool's parent from the `sf-pool-parents` JSON), and
  a parent change on a pool another stage or consumer holds is refused; `TableRow`/
  `consequence_table` - the stage's own rows merged with its parent's, the same merge
  `actions.services.merge_pool_entries` uses, so the table always matches the draw;
  `ConsequenceRowForm`/`ConsequenceRowFormSet` via `BaseConsequenceRowFormSet` - a
  **plain** formset, not model-backed, since a row is either this stage's own
  `ConsequencePoolEntry` or one shared from the parent pool, and the two save
  differently. A shared row's form disables `outcome_tier`, `label`, `character_loss`
  and `theater` (`SHARED_ROW_READ_ONLY_FIELDS`, set per row by the formset's
  `get_form_kwargs`), so Django ignores whatever is posted for them;
  `EffectForm`/`EffectFormSet` via `inlineformset_factory`, served either from an own
  saved row's `e<consequence pk>` prefix or an added row's unsaved `new<row index>`
  prefix (a shared row gets none); `BuilderForms` bundles every layer), `save.py`
  (`cache_guard_for` over the shared `authoring.identity_map.CacheGuard`, `save_stage`,
  `require_pool_for_new_rows`, `pool_switch_conflict`, `live_new_rows`), `live.py` (pure reads over
  `world.magic.services.soulfray.soulfray_ladder_summary()`: `ladder_rows`, `danger`,
  `stage_counts`, `checks`, `table_line`, `kill_odds`, `effect_line` - the same helper
  the Required-content probes and the game's non-lethal cap read, so the page, the
  panel and the game never disagree). Templates in
  `web/templates/admin/soulfray_builder/`: `page.html`, `_css.html`, `_ladder.html`,
  `_stage.html`, `_penalty.html`, `_consequences.html`, `_effect_editor.html`,
  `_effect_row.html`, `_effect_toggle.html`, `_effect_editor_row.html`, `_form_row.html`,
  `_rail.html`. A row's "+ effect" (`_effect_toggle.html`) opens its effect editor in a
  full-width `colspan="8"` row under it (`_effect_editor_row.html`, `hidden` until opened,
  open by itself when its formset has errors), so the editor never squeezes into the
  Effects cell or scrolls the table sideways. Like the other builder views, the page
  merges `admin.site.each_context(request)` (site header, user tools, theme toggle) and
  turns the app-list sidebar off so its two columns keep their width.
- **Stylesheets** - the page links `admin/css/forms.css` and `admin/css/widgets.css`
  itself, in its own `extrastyle` block (the same obligation every custom admin page
  extending `base_site.html` carries, #3667), plus the jsi18n script and the shared
  `admin/js/builder_formsets.js`. `SoulfrayBuilderStylingTest`
  (`web/admin/tests/test_soulfray_builder.py`) is the guard - it asserts the stylesheet
  link reaches the page, never that a class name merely appears in the markup.
- **Rendering** - every form row is admin's aligned row (`_form_row.html`, the markup
  `admin/includes/fieldset.html` emits): the label and an `.sf-field` holding the widget
  share one `.flex-container`, so `forms.css` puts the label in its 160px column with the
  widget beside it, and the help line sits under the widget. A row with a second widget
  (Resist check and its difficulty, Applied on entry, the pool and its "inherits" pick)
  keeps them inside the one `.sf-field`, whose own labels `_css.html` sizes to their text.
  The styling test reads the rendered tree for that shape and requires the forms.css rules
  that lay it out; #4089's demo-fidelity review caught the first build stacking every label
  above its field because the `.flex-container` was missing.
- **URLs** (all superuser-only): `_soulfray_builder/` -> `admin_soulfray_builder_index`;
  `_soulfray_builder/pick/` -> `admin_soulfray_builder_pick` (`?pk=`, GET redirect, 400
  on a missing, unknown or non-Soulfray pk - the Builders panel's own picker);
  `_soulfray_builder/<int:stage_pk>/` -> `admin_soulfray_builder`;
  `_soulfray_builder/<int:stage_pk>/review/` -> `admin_soulfray_builder_review` (POST).
- **Gate** - `@superuser_required`, then `current_contributor(request.user)`; an
  unlinked operator sees the setup guidance (the shared `upbringing_builder/_setup.html`)
  instead and nothing is saved.
- **Credit** - a POST that validates saves every layer in one `transaction.atomic()`
  block (`save_stage`), then `stamp_written` credits every `CreditedContent` row the
  save actually touched: the stage, the pool (only when the save touched it), every own
  row's `Consequence` the save created or edited, and the effects of a row this stage
  owns. A shared row (one the parent pool owns) is never credited here even when its
  weight or Remove changes on this page - its own pool's authoring owns its credit.
  "Mark reviewed" (`soulfray_builder_review`, its own POST) stamps the stage, its pool,
  and the pool's own consequences and their effects under a `CacheGuard`, so a failure
  part way puts every stamped identity-mapped row back - "own" meaning rows this pool
  holds that its parent does not, so a shared row is reviewed wherever its own pool is
  reviewed - and never touches authorship or unsaved edits.
- **What one save writes** - the consequence table's columns (Roll result / What
  happens / Weight / Can kill / Spin the wheel / Effects / From / Remove) are one row
  per draw candidate. The stage form, the on-entry formset and the penalty modifier
  always save; the pool form creates a new pool when one is named and none is picked,
  or re-parents/re-targets an existing one; each existing row either edits its own
  `Consequence` fields (an own row) or writes a child `ConsequencePoolEntry` carrying
  the reweight/drop (a shared row: its content is never written, ruling RF-1); a row added on the page ("+ Add a consequence" or
  "Copy rows from &lt;stage&gt;") creates its `Consequence`, its pool entry, its copied
  effects (when copied from another stage's own row) and the effects typed into its own
  `new<index>` formset - all inside the one transaction (spec story 5: one Save).
- **Row semantics** - an own row (no `shared_from`) edits its `Consequence` directly,
  and Remove deletes its `ConsequencePoolEntry` only: the `Consequence` itself is
  authored content and stays. A shared row (inherited from the parent pool) can only be
  reweighted or dropped from THIS stage's table (a child `ConsequencePoolEntry` with
  `weight_override`/`is_excluded`) - never edited at the source, since its wording and
  effects belong to whichever stage owns the parent pool, and every stage sharing it
  would see the edit (spec story 7, ruling RF-1). The page draws its Roll result and text
  as text, Can kill and Spin the wheel as disabled boxes, and its effects as read-only
  lines with no effect editor; `save._update_row` writes only its child entry, whatever
  the POST carries. "Copy rows from &lt;stage&gt;" prefills unbound new rows from
  another stage's own (non-shared) rows; saving one clones its effects onto a fresh
  `Consequence`.
- **Editable effect types** (`BUILDER_EFFECT_TYPES`): `DEAL_DAMAGE`,
  `APPLY_CONDITION`, `REMOVE_CONDITION`, `MAGICAL_SCARS`, `ADD_PROPERTY`,
  `REMOVE_PROPERTY`, `GRANT_DISTINCTION` - the effect kinds whose required fields are
  all on `EffectForm`, so the model's own `clean()` can never name a field the form
  lacks. A consequence's other effect types (anything outside that list) are listed
  read-only with a link to the stock Consequence admin change form.
- **Checks (`live.checks`)** - warnings never block a save (authored content is never
  refused by its own checklist, spec C.6): every roll result draws something at this
  stage, or names which ones draw nothing; some stage can kill across the whole ladder;
  every stage has consequences; a stage reachable by a non-lethal cast that sits one
  below a death stage (check its warning text says so); a pool also shared by another
  stage (an edit here changes that stage too). The row table's own "Spin the wheel"
  column carries the game-wide rule as its help text: a roll result spins the #924
  outcome wheel when any of its options is ticked (`Consequence.theater`) or can kill
  (`character_loss`) - the same rule every other check-outcome wheel in the game uses,
  never a Soulfray-specific one (ADR-4089-B).
- **Required-content sentinel** (`web/admin/tuning/required_content.py`) - two
  `DependencyTier.REQUIRED` rows read `soulfray_ladder_summary()`, the same helper this
  page's ladder reads, so the panel and the page never disagree: "Soulfray stage
  consequence pools" (`_probe_soulfray_stage_pools` - flags any stage whose effective
  pool draws no consequence at all, own rows and inherited rows together) and "Some
  Soulfray stage can kill" (`_probe_soulfray_death_risk` - flags a ladder with no
  `character_loss` row anywhere, inherited rows included). Both set
  `ProbeResult.admin_url` (`_soulfray_builder_link`) to the exact stage the gap is on -
  the first stage with no consequences, or this page's bare index when every stage has
  rows but none kill - so the Required-content panel's own link opens straight into
  this builder instead of a model changelist.
- **What is authored here:** a Soulfray stage's own fields, its on-entry conditions,
  its resilience-check penalty, its own `ConsequencePoolEntry`/`Consequence` rows, a
  shared parent pool's reweight/drop from this stage, and each own row's
  `BUILDER_EFFECT_TYPES` effects. **What is not:** a shared row's own wording and
  effects (authored on whichever stage's own pool is the parent, or the stock
  Consequence admin directly), or the Soulfray `ConditionTemplate`/`SoulfrayConfig`
  rows themselves (stock admin).
- Deliberate no-ADR for the page-layout/formset decisions: the same precedent the
  other Builder pages above set. The Crossing-authoring-checklist ruling is
  ADR-4089-A and the outcome-wheel rulings are ADR-4089-B.

## Glimpse Tag Admin Offers (#3675, Task 9)

**Purpose:** the third and last "authored from either side" surface for
`DistinctionOffer` (the tradition slate page's schooling lines and the
Upbringing Builder's answers are the other two) - a stock `GlimpseTag`
change form, extended, **not** a new builder page: `GlimpseTagAdmin` already
existed (`world/magic/admin.py`); this only adds an inline and a preview line.

- **Files** - `world/magic/admin.py`: `GlimpseTagOfferForm` (forces
  `chapter=GLIMPSE` in `__init__`, never a select - `glimpse_tag` itself
  needs no forcing, since Django's own `BaseInlineFormSet._construct_form`
  stamps the parent tag's pk onto a new row's fk attribute before validation
  runs, the same plumbing every admin inline relies on; also sets a
  per-instance `help_text` linking the selected Distinction to its own
  Builder page, via `web.admin.authoring.links.builder_url`),
  `DistinctionOfferInline` (`TabularInline`, `fk_name="glimpse_tag"`, headed "The
  card it gives", one row at most; fields `distinction` (autocomplete) / `arrival`
  (read-only: a Glimpse card always comes free with its answer, #5292, and the model
  sets it bundled on save) / `name` / `player_line` / `sort_order` / `is_active`;
  `GlimpseTagOfferFormSet` refuses a second active row, and `GlimpseTagOfferForm
  ._post_clean` moves the model's refusals about the answer onto the row, since the
  inline's parent key is a hidden field a tabular inline draws no error for), and `GlimpseTagAdmin.render_change_form`
  (injects `context["offer_preview"]`, built from
  `web.admin.authoring.offers.preview_from_offers` over the tag's own active
  offers) + `GlimpseTagAdmin.save_formset` (credits every saved offer via
  `web.admin.authoring.credit.stamp_written`, mirroring the Builder pages'
  own save). `GlimpseTagAdmin.change_form_template` points at
  `web/templates/admin/magic/glimpsetag/change_form.html`, which extends the
  site's own `admin/change_form.html` override (not Django's stock one - see
  that file's own docstring precedent) and only adds one thing in
  `after_related_objects`: `{% include "admin/authoring/_offer_preview.html" %}`.
- **The preview fragment is shared, not copy-pasted** - both this page and
  the Distinction Builder draw "the first active offer, as a player reads it"
  off the same `web.admin.authoring.offers.preview_from_offers`, and both
  render it through the same `web/templates/admin/authoring/_offer_preview.html`
  fragment (its own self-contained `<style>`, since this page has no
  `#distinction-builder-root` to scope under).
- **Credit** - `save_formset` runs `formset.save(commit=False)`, deletes
  `formset.deleted_objects`, then saves and `stamp_written`s each surviving
  instance individually (only when the operator has a linked
  `ContentContributor` - an unlinked operator's save simply isn't credited,
  there is no setup-guidance gate on a stock change form the way the Builder
  pages have one).
- **What is authored here:** a Glimpse tag's own `DistinctionOffer` rows
  (chapter forced to GLIMPSE, `glimpse_tag` forced to this tag). **What is
  not:** the tag's own fields (already on this same stock change form,
  unchanged) or the distinction's own fields/effects/exclusions (the
  Distinction Builder).
- Deliberate no-ADR: recorded in the approved #3675 spec, the same precedent
  the Builder pages set above.

## Lever rows page and the "Create card levers" action (#5581)

**Purpose:** staff no longer type the modifier categories and targets the code finds by name.

- **Page** - the Modifier target list has a superuser-only **"Create the missing lever
  rows"** button (`templates/admin/mechanics/modifiertarget/change_list.html`). It opens
  `create-lever-rows/` (`admin:arxii_modifiertarget_create_lever_rows`,
  `world.mechanics.admin.ModifierTargetAdmin.create_lever_rows_view`, template
  `admin/mechanics/modifiertarget/create_lever_rows.html`, which links `forms.css` itself).
  A GET lists each `LEVER_TARGETS` pair the database lacks and writes nothing. A POST creates
  them through `world.mechanics.lever_rows.create_missing_lever_rows`. A non-superuser gets
  403.
- **Action** - the Condition template list's **"Create card levers"** creates the build
  rate, penalty and fade rate targets the selected conditions lack
  (`create_condition_card_levers`); it is removed from a non-superuser's action list.
- **Rules both keep** - create only: no row is changed or deleted, and a second press
  creates nothing. Rows are credited to the operator (`paste_contributor`) and each press
  writes `LogEntry` additions.
- **Required content** - the `lever-rows` row (tuning tier) lists the missing pairs and
  links to the page.
- **Tests** - `tests/test_lever_rows.py`.

## Default rows page (#5607, #5609, #5640)

**Purpose:** staff write lore, names and descriptions and adjust numbers. They no longer type the
rows the code finds by a name, a key or a tier, the settings the authoring guide gives in full, or
the values a new row was left with by the code that made it. The list is the package
`world.seeds.default_rows`; each file's docstring says what it holds.

- **Page** - **"Create the missing default rows"**, superuser-only, at `_default_rows/`
  (`admin_default_rows`, `web/admin/default_rows_views.py`, template `admin/default_rows.html`,
  which links `forms.css` itself). A GET lists each pending write under its group and writes
  nothing. Each group has a tick box, and all start unticked. A POST does the writes of the ticked
  groups through `create_missing_default_rows`; with no box ticked it does nothing and says so. A
  non-superuser gets 403.
- **Beside a group** - one sentence when its rows change play as soon as they exist
  (`notes.GROUP_NOTES`), and the names of the other groups whose rows it needs.
- **Four kinds of write, one spec each** - `RowSpec` creates a missing row. `FillSpec` fills one
  column of a row that exists while it is null or blank. `LinkSpec` adds one many-to-many link the
  row lacks. `ChangeSpec` changes a listed value, and the page shows the old and the new one before
  the press. It writes only while the row still holds the listed old value.
- **Each write is done once** - `DefaultRowRecord` holds the list's key for a write and the id of the
  row it was done to. A row staff renamed is still the listed one. A row they deleted stays deleted,
  and so does a link they removed, a field they blanked or a value they set back. The first press
  records every listed row it finds, in every group, and reads the admin log for the rows that
  presses before #5640 made and staff have renamed since. A row deleted by mistake is typed again in
  admin; the page does not offer it.
- **Never** - the press deletes nothing and removes no link. Staff delete junk rows in admin (owner
  ruling, 2026-12-21). The one page that removes rows is the fighting styles page below. The one write beside a created row is `is_styleable` on the bonus row a new
  skill makes (`ensure_skill_target`), and only on a row the press itself created.
- **Text** - required text is `PLACEHOLDER`, text that may be blank stays blank, and no prose is
  written. A row that needs a name takes `PLACEHOLDER` and a few words saying what it does.
- **Blocked** - a write whose row or target is missing is listed with what it waits on and skipped (a
  feeling's link to a condition not written yet, say). The next press after the row exists does it. A
  row the model's own validation refuses is reported and skipped; a fill or a change that is refused
  leaves the row as it was.
- **After a press** - the page says how many rows it created, fields it filled, links it added and
  values it changed, by group. Each created row is a `LogEntry` addition, and each of the others is a
  `LogEntry` change on the row (a changed value with its before and after, `change_values.py`).
  Created rows are credited to the operator where the model carries a credit; a row that existed
  keeps its own.
- **The anima ritual teacher** (#5603) - an NPC role with its offer, outcome pool and outcomes. The
  group is not listed once any role offers the lesson, so staff who wrote their own teacher get no
  second one. No NPC is placed, so players see nothing until staff place one.
- **Required content** - the `default-rows` row (tuning tier) names each group with how many writes
  it lacks and links to the page. A write waiting on content staff have not written is left off it.
- **Adding a row** - put a spec in the file for its kind of row, after the specs whose rows it needs,
  since a press makes them in the order listed. The lookup must be the key the code finds the row by,
  and a name read from the database goes in as the id. If the row changes play by itself, give its
  group a sentence in `notes.py`.
- **Tests** - `tests/test_default_rows.py`: one scenario of what staff authored before the press, one
  after a press; its safety test edits every created row, deletes some and checks that a press
  changes nothing but a column that was blank.

## Fighting styles page (#5961)

**Purpose:** replace the placeholder fighting styles with the starting ones in one press.

- **Page** - **"Replace the placeholder fighting styles"**, superuser-only, at `_fighting_styles/`
  (`admin_fighting_styles`, `web/admin/fighting_style_views.py`, template
  `admin/fighting_styles.html`, which links `forms.css` itself), linked from the default rows page.
- **A GET writes nothing.** It lists every `CombatStyle` that is not a listed one, with its defense,
  gear, characters and drafts, a tick box, and the new style its characters move to (the closest one
  is chosen first). A style whose name starts with "placeholder" starts ticked. Any other starts
  unticked, since somebody named it.
- **A POST** makes the missing listed rows through `create_missing_default_rows`, then runs
  `world.seeds.fighting_styles.replace_fighting_styles` for each ticked style: sheets, drafts, skill
  ratings (the higher of the two) and training plans move, and the old style goes with its skill
  and bonus row. A skill something else still points at is switched off instead, and the page says
  so. An old style stays, and the page says why, when staff deleted the new one picked for it or
  cleared its skill. The page names each waiting application with a Tradition and no style, before
  and after the press, since it cannot be approved until its player chooses one.
  It is one transaction. Each created row is a `LogEntry` addition and each removed style a
  deletion.
- **Tests** - `tests/test_fighting_styles_page.py`.

## Starter techniques page (#5965)

**Purpose:** make the placeholder techniques every Gift starts with and clear the old ones.

- **Page** - **"Replace the old techniques"**, superuser-only, at `_starter_techniques/`
  (`admin_starter_techniques`, `web/admin/starter_technique_views.py`, template
  `admin/starter_techniques.html`, which links `forms.css` itself), linked from the default rows page.
- **A GET writes nothing.** It lists the techniques of every major Gift some Path grants, apart from
  the listed ones and ultimates, with what still uses each. A reviewed technique starts unticked
  and every other starts ticked.
- **A POST** makes the rows of `world.seeds.default_rows.starter_technique_rows` through the
  default-rows press, then runs `world.seeds.starter_techniques` for each ticked technique. One that
  nothing uses is deleted. One that something uses is kept and leaves the Path and Tradition lists,
  so new characters are not offered it. While any listed row is missing, no old one is touched.
- The rows are not on the default rows page, which 1,200 lines would bury.
- **Tests** - `tests/test_starter_techniques_page.py`.

## Game Tuning & Game Ops Dashboards (#1221)

**Purpose:** Two superuser-only, admin-hosted HTMX dashboards linked from the Game Setup
hub's "Tune mechanics" / "Monitor the live game" steps. Built on the existing `ArxAdminSite`
with `django-htmx` + a vendored `htmx.min.js` rather than `django-unfold` (see ADR-0093,
which narrows ADR-0022's admin-hosted decision) — unfold would replace the stock-admin
template tree this app already customizes (Game Setup hub, export/import, pin/exclude).

**Game Tuning** (`_tuning/` → `admin_tuning`) — four HTMX-fragment panels, each its own
sub-URL (`tuning/views.py`): checks-analytics (`tuning_checks_fragment`,
`checks_analytics.py`), consequence-pool inspector (`tuning_consequences_fragment`,
`consequence_analytics.py`), condition danger ranking (`tuning_conditions_fragment`,
`condition_analytics.py`), and Monte Carlo party-vs-boss simulation
(`tuning_simulation_fragment`, `SimulationRunForm` + `world.combat.simulation`; optional
technique and vow picks, which the dashboard forwards from its own `?technique=` /
`?covenant_role=` into the panel's first load, #4930). Read+preview
only — sliders/forms re-render fragments via `hx-get`; the simulation run itself writes
nothing persistent (isolation contract in `world/combat/simulation.py`'s module docstring).

**Scaling settings panel** (`_tuning/scaling/` → `admin_tuning_scaling`, #5093): read-only; every
rank-means-level row (baselines, tiers, level share, size fractions, development cost, fatigue,
pools and caps, buff sizes) with an edit link each. A pool row can carry a note under it: the
Thread perk points row says a thread earns the points of the highest row at or below its level
and none below the lowest row, so a row at level 0 and one at every tenth level is enough (a thread
starts at level 0; `ModifierLevelBaseline.clean()` accepts a row at level 0 in this lane only,
`LANES_READ_FROM_LEVEL_ZERO`, since #4458).
`web/admin/tuning/scaling_settings.py`;
details in `docs/systems/tuning.md`.

**Game Ops** (`_ops/` → `admin_ops`) — five HTMX-fragment panels (`tuning/ops_views.py`):
progression, economy, story/GM, and reports-queue analytics (`tuning/metrics.py`), plus a
refresh-on-demand Technical Health panel (`tuning/tech_health.py`: idmapper RAM via
`evennia_extensions.observability.idmapper_gauge`, process RSS/CPU via `psutil`, open
`SystemErrorReport` count, deploy git SHA / Sentry-configured flag).

Both dashboards gate every view through `web.admin.tuning.views.superuser_required`
(`@staff_member_required` + explicit `is_superuser` check, mirroring the Game Setup hub's
gate). CSRF on every HTMX request goes through one `hx-headers` attribute on each
dashboard's root wrapper div — no hand-written fetch/CSRF JS. Shared panel CSS lives in
one include, `templates/admin/tuning/_panel_css.html`, using Django admin's CSS custom
properties so panels inherit light/dark theming.

**When Asked About**

If an agent is asked about any of these topics, this is the system:
- "difficulty tuning / balance dashboard in admin"
- "Monte Carlo combat simulation"
- "Game Ops / live-game analytics dashboard"
- "technical health panel / idmapper memory in admin"

**Details:** `docs/systems/tuning.md`.

### Key Files

- `services.py` - `analyze_fixture()` dry-run analysis and `execute_import()` atomic pipeline
- `views.py` - `export_preview()`, `export_data()`, `import_upload()`, `import_execute()` views
- `models.py` - `AdminExcludedModel` and `AdminPinnedModel`
- `templates/admin/export_preview.html` - Model inventory with include/exclude checkboxes
- `templates/admin/import_upload.html` - File upload form
- `templates/admin/import_preview.html` - Per-model dry-run analysis with merge/replace/skip controls
- `templates/admin/import_results.html` - Post-import results summary
- `tests/test_export_import.py` - Comprehensive tests for the analysis and import pipeline

### How It Works

**Export (multi-step):**
1. Click "Export" link in admin header -> Export Preview page
2. Preview shows all models with record counts, natural key status, and include/exclude checkboxes
3. Select models to export and click "Download Export"
4. Downloads selected models as JSON with natural keys
5. Filename: `arx-config-YYYY-MM-DD.json`
6. Uses `use_natural_foreign_keys=True` and `use_natural_primary_keys=True`

**Import (multi-step):**
1. Click "Import" link in admin header -> Upload page
2. Upload a fixture JSON file
3. `analyze_fixture()` parses the file and compares against current DB state
4. Import Preview shows per-model breakdown: new/changed/unchanged/local-only records
5. Per-model action controls: Merge (default) / Replace / Skip
6. Merge: update existing by natural key, create new, preserve local-only
7. Replace: delete all then re-insert
8. `execute_import()` runs in `transaction.atomic()` with full rollback on any error
9. Records are deserialized per-model in dependency order (parents before children)

**Blocklist Approach:**
- New models export by default (no code changes needed)
- Exclude specific models via `AdminExcludedModel` table or checkboxes in export preview

### Excluded by Default

Django system apps:
- `sessions`, `contenttypes`, `django_migrations`, `admin`

Evennia internal apps:
- `server`, `scripts`, `comms`, `help`, `typeclasses`

Defined in `services.py` as `HARDCODED_EXCLUDED_APPS` (canonical location, imported by views).

### URLs

- `_export_preview/` - Export preview page with model inventory
- `_export/` - POST endpoint that accepts selected models and returns fixture JSON
- `_import/` - the Import Data hub (#5001); `_import/grid/` - a grid from a table (#5866); `_import/place_names/` - place names from a table
- `_import_upload/` - File upload form / fixture analysis
- `_import_execute/` - Execute import with per-model actions
- `_exclude/` - Toggle model exclusion
- `_excluded/` - Check exclusion status
- `_pin/` - Toggle model pinning
- `_pinned/` - Check pin status
- `_seed/` - "Load sane defaults" confirm page (superuser; #651)
- `_seed_run/` - POST: runs `seed_dev_database()` then redirects to the Game Setup hub (superuser)
- `_content_load/` - "Load private content repo" confirm page (superuser; #1220)
- `_content_load_run/` - POST: builds + upserts the external content repo, then redirects to the Game Setup hub (superuser)
- `_content_conflicts/` - "Load conflicts" list page (superuser; #3017)
- `_content_conflict/` - one conflict's field-by-field diff + typed-confirmation
  form (superuser; `?model=&key=`)
- `_content_conflict_resolve/` - POST: typed-confirmation delete-then-reload
  for one conflict (superuser)
- `_content_export/` - "Export to content repo" preview page (superuser; PR #2425), model inventory + grid area/room counts
- `_content_export_run/` - POST: writes flat fixtures + grid bundles to the content repo (superuser)
- `_content_push/` - "Push content to lore repo" preview page (superuser; PR #2425), git status/diff-stat
- `_content_push_run/` - POST: commits + pushes the content-repo working tree (superuser)
- `_content_export_row/` - POST: writes one row's corpus form to the session branch, then
  redirects to its diff page (superuser; #3018)
- `_content_export_row_diff/` - GET: one pending row export's diff behind a digest
  (superuser; `?model=&pk=`; #3018)
- `_content_export_row_confirm/` - POST: commits or discards one pending row export
  after the digest re-checks out (superuser; #3018)
- `_content_session/` - GET: the content session page - commit list, full diff, open-PR
  form (superuser; #3018)
- `_content_session_pr/` - POST: pushes the session branch and opens (or reuses) its
  pull request (superuser; #3018)
- `_game_setup/` - "Game Setup" hub: wayfinding + per-cluster content inventory (superuser; #1333)
- `_tuning/` - Game Tuning dashboard skeleton (superuser; #1221); `_tuning/checks/`,
  `_tuning/consequences/`, `_tuning/conditions/`, `_tuning/simulation/` - the four HTMX panel fragments
- `_ops/` - Game Ops dashboard skeleton (superuser; #1221); `_ops/progression/`, `_ops/economy/`,
  `_ops/story/`, `_ops/reports/`, `_ops/tech/` - the five HTMX panel fragments

### When Asked About

If an agent is asked about any of these topics, this is the system:
- "export/import in admin"
- "backup game data"
- "fixture system"
- "how to save/restore configuration"
- "the buttons at top of Django admin"

### Cross-Instance Portability

The export uses natural keys so data can be:
1. Exported from Production
2. Imported into Dev/Staging
3. All relationships resolve correctly (using names, not IDs)

This requires all config models to have `NaturalKeyMixin` from `core.natural_keys`.

### Trial builder (#4513, slice 2 of #4343)

**Purpose:** one custom page per CHECK `MissionOption` that edits its whole trial: the header (codex
entry, technique trained, meter size), then one fieldset per outcome tier (next node, label, outcome
text, codex effect none/lead/known, training points or grant outright, cost scar/condition, cosmetic
reward, deliberately free with reason). `web/admin/trial_builder/`: `state.py` (read saved routes),
`forms.py` (plain forms, so validating never writes onto identity-mapped rows), `proposal.py`
(unsaved rows checked by slice 1's rules, `checks.trial_rules`), `live.py` (rail), `save.py`,
`views.py`. URLs `_trial_builder/`, `_trial_builder/<option>/` (+ `check/`, `delete/`). Linked from the
option's change page through `authoring.links.builder_url`.

- The rail is rendered from the same code on page load and by `trial_builder_check` (JS posts the
  form after each edit); blocking messages are slice 1's own text. Save re-runs it and writes nothing
  when anything blocks.
- The page owns four effect slots per tier (codex 0, training 1, cost 2, reward 3); other effects on
  the consequence are left and moved after them. A consequence another row also uses is read-only.
- Links `admin/css/forms.css` itself (#3667); `StylingTests` assert the stylesheet reaches the page.

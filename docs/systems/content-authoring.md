# Content Authoring Workflow (operator guide)

How staff load the game's authored content into a database, find what still
needs writing, edit and credit it, and save it back to the private content
repo. This is the operator walkthrough; the implementation detail lives in
`src/web/admin/CLAUDE.md` and the per-part specs on issues #3017-#3020.

The mental model: **the database is your working copy, the content repo is
the durable source of truth, and credit stamps are the lock between them.**

## One-time setup

The private lore repo is a two-game monorepo: one repo, two top-level game
directories. The Arx II corpus lives in the `arx2/` subdirectory
(`arx2/fixtures/`, `arx2/content/`, plus the domain directories such as
`arx2/items/`, `arx2/skills/`). `CONTENT_REPO_PATH` must point at `arx2/`,
not at the repo checkout root — the checkout root has no `fixtures/` or
domain directories of its own, so every content lookup at that level
silently finds nothing.

1. Clone the private content repo somewhere on the machine.
2. In `src/.env`, set `CONTENT_REPO_PATH` to the `arx2/` subdirectory of
   that checkout (not the checkout root). Every surface below resolves the
   path through the same helper
   (`core_management.content_repo.resolve_content_root()`); if it is unset,
   loading/export surfaces hide themselves and show a setup hint instead of
   erroring. A path with neither known domain directories nor a `fixtures/`
   directory (for example, the checkout root by mistake) now raises a clear
   error naming the path instead of silently loading zero rows.
3. If this machine will open session pull requests (see below), make a
   GitHub token available: `GITHUB_ISSUE_TOKEN` in settings, or the
   `GH_TOKEN` env var. Local commits work without it; only the open-PR
   action needs it. The target repo is parsed from the checkout's own
   `origin` remote, so the content repo is never named in this codebase.
4. Optional, for reference search: place the Arx I dump as a sibling
   `arx1/` directory next to the content root.

First time in the Authoring Workbench, it will ask you to link your account
to a contributor identity (pick an existing unlinked one or type a name).
Credit stamps come from that link.

## Prod

The checkout is provisioned **on demand, not automatically on every
deploy**. `standup.yml`'s `content_repo` role is dormant by default (it
carries `site.yml`'s special `never` tag); to actually clone/refresh the
private lore repo onto the box, trigger `standup.yml` (Actions → "Stand up
infra" → Run workflow) with the **"Also refresh the private lore-repo
checkout"** `workflow_dispatch` input checked — this appends
`--tags all,content_repo` to the converge, running the ordinary deploy as
usual plus this role. `CONTENT_REPO_PATH` is always set for the app process
(a fixed path, pointing at the `arx2/` subdirectory of the checkout, not the
checkout root — see `infra/ansible/roles/content_repo/defaults/main.yml`);
the checkout itself only exists after the on-demand refresh has been run at
least once. Expect to use this once during alpha bootstrap and
maybe again after a full alpha rebuild — not as part of routine ongoing
operation. See `infra/README.md`'s "Content-repo checkout credential"
section for the one-time credential setup.

**Loading content into the database stays a manual step** (unchanged from
local dev): Admin → Game Setup → **Load private content repo**, which refuses
once the database has content (#6203). Nothing loads automatically on
deploy — see #2236 Phase 4 for why (protects in-progress prod-admin edits
from being silently clobbered by an unattended load).

Uncommitted export output sitting in the prod checkout (from prod-admin
content authoring) blocks the next content-repo refresh until it's
committed or cleaned up — the `content_repo` role's clone/pull task refuses
to run over local modifications, and its failure message names this as the
first likely cause.

## Loading content into a database

Admin header, then **Game Setup**, then **Load private content repo**. The
load is an upsert by natural key: existing rows update, missing rows are
created, and rows the corpus does not know are left alone.

One deliberate exception (#3017): a **credited row is frozen against
loads**. If a row has `written_by` set and any of its values differ from
what the corpus says, the load leaves the whole row untouched and it
appears on the **Load conflicts** page instead. Resolving a conflict is
one row at a time: read the field-by-field diff, then type the row's own
natural key back to confirm replacing the database version with the corpus
version. There is no bulk resolve on purpose; clearing a human's credited
edit is always a deliberate, single-row act.

## Finding what needs writing

Two doors into the same backlog:

- **The Authoring Workbench** (header link, superuser) is the writer's
  door: one worst-first queue across every credited model - placeholder
  text first, then unwritten, then written but unreviewed - with per-domain
  stats and domain/model/status/text filters. You never need to know which
  model a piece of prose lives in. The queue opens on **To write** (rows with
  no author) and the number beside its title is the count under your current
  filters, so it falls as you credit rows and never counts finished work.
  **To review** lists written rows awaiting review; **Placeholder** lists rows
  whose prose still carries the placeholder mark; **All** shows everything.
  **Placeholder** and **All** also reach tables that carry no credit at all
  (spy task templates, crisis types, proclamation stances, edicts and the
  like): their rows still saying PLACEHOLDER come after the credited ones and
  open on the row's own admin form. There is nothing to tick for them; a row
  leaves the list the moment you save it without the word (#4557).
  Your filters survive a credit or review stamp and a page reload (they live
  in the page URL), so a session on one domain never re-picks it.
- **The stock admin pages** credit rows for you (#5596). No add form, change
  form, inline row or list page shows a credit field. A row you add is written
  and reviewed by you, dated today, and the first change you save to a row
  nobody has written credits it to you the same way; a row that already has a
  writer keeps it. To see who wrote and reviewed a row, open its **History**
  page: the credit sits above the list of changes, and **Change credit** there
  opens the four fields for crediting someone else. Each entry in that list
  also shows what the save changed: every changed field with its value before
  and after (#5599), for saves made on these pages from then on. To find what still needs
  writing, use the workbench queue above; the list pages no longer carry a
  credit status column or filter. Every change form still has an **Open in
  Authoring Workbench** button.
- **Rarely used boxes are folded away** on the eleven most used forms (#5622).
  A block headed **Rarely changed** at the foot of a form opens when you press
  its heading. A table with **Show N more columns** above it has columns folded
  away; the button shows them. An empty table is drawn closed. On a modifier
  target the form shows the boxes the picked category uses, and **Show the
  boxes other categories use** shows the rest. An action template has no
  Pipeline box: saving it with a gate makes it gated, and without one single.
  The list of boxes is under "Rarely used boxes are folded away" in
  `src/web/admin/REFERENCE.md`.

## Marking unwritten rows as PLACEHOLDER

So that players do not take a sample gift or mission for finished work, a superuser can put
the word in front of its name. On the workbench queue, tick rows, or choose a model and tick
**Every row**, then press **Mark as PLACEHOLDER**. The page that opens shows how many names
change, the new names, and the rows left out with the reason. Nothing is written until you
press the button there, and nothing at all if the rows changed in between. **Take the mark
off** works the same way. A row whose table has no name column has no box to tick.

The mark goes into the row's own `name` (`PLACEHOLDER <name>`), so every place that reads the
name from the row shows it. Items already made from an item template take the new name too,
unless they have a name of their own. The row stays unwritten, and each one gets a line in
the admin log. When you rename a marked row in the admin, it is credited to you as usual. A
player who types a marked technique's name types the mark too.

A row keeps its name when:

- its table is not in `MARKABLE_TABLES`. Traits, check types, conditions, capabilities,
  properties, resonances, modifier targets, codex entries, species, flows and tarot cards are among
  those left out, because mission rules, room triggers, flow steps, drafts and codex links in other rows
  hold their names. Add a table only after checking that nothing stores its rows' names;
- its name is a string in the server's code (`names_in_code`, read from the compiled files
  of everything but tests), or it is a default row;
- the code builds the name from parts (`_COMPOSED_NAMES`). A new `name=f"..."` lookup on a
  markable table has to be added there. A journey marks every table and runs the Big
  Button's seeds again, and fails when a seed's name is missing;
- a player or a GM made it (`_OWNED_ROWS`), somebody wrote it, or it has the mark;
- the new name is too long for the column, or taken.

The view is `authoring_placeholder_marks` (POST, `_authoring/placeholder-marks/`,
`admin_authoring_placeholder_marks`). The rules are in
`src/web/admin/authoring/placeholder_marks.py` and the tests in
`src/integration_tests/test_placeholder_marks_journeys.py`.

## Editing, crediting, reviewing

The workbench editor sits at the top of the page, above the queue. For a row
whose identity is a `name` column (most credited models), the heading itself
is that name in an editable text input, with "Editing <model> #<pk>" as a
small caption beside the queue position; a model with no `name` column (a
handful, like `MissionNode`) keeps the plain heading instead. Opening a row puts its prose textareas next, with
the cursor already in the first one; the row's mechanical fields and credit
columns sit in a collapsed block under the form, and cannot be submitted
through it at all. A **Next** control beside the action buttons opens the row
after this one in the queue you are looking at (the heading says "Row N of M
to write in <domain>"), and keeps pointing at that same row after you credit
the current one; when a filter runs dry the editor says so and offers to
widen it. Actions:

- **Save** writes the prose, and a changed name if you renamed the row. A
  rename goes through the model's own validation the same way a prose edit
  does - a blank or duplicate name is refused in place with the model's own
  message - and an em or en dash in the name is refused outright before
  validation even runs, so a rename can never leave the row unfindable by
  keyboard (the same identifier rule enforced everywhere else in the
  codebase). A successful rename refreshes the queue below, the same as a
  credit or review stamp.
- **Save and credit me** additionally stamps `written_by`/`written_on`
  from your linked contributor. From that moment the row is frozen against
  loads (above) until the corpus catches up. A posted rename applies here
  too, before the stamp; a rename by itself is not a prose edit, but a
  credit stamped alongside one still means "the prose was written."
- **Mark reviewed** stamps `reviewed_by`/`reviewed_on` and never touches
  prose, a pending rename, or authorship; writing and reviewing are
  separate acts.

There is no stored status enum anywhere: unwritten / written / reviewed is
always derived from those two links, so it can never drift.

For mechanical edits other than the name, use the ordinary change form; the
deep links run in both directions.

## Saving back to the content repo

From a change form's **Export to content repo** button (or the workbench's
export handoff after crediting): the row's corpus form is written into the
content checkout, you review the resulting diff, and confirming commits it
onto the shared session branch (`content-export-session`). A row whose
natural key is not in the corpus yet additionally requires the explicit
new-row checkbox (the row-scoped form of the addition gate, ADR-0191).
Only one row export can be pending confirmation at a time; git state, not
a table, is the bookkeeping.

Rows accumulate as small commits across a writing session. When you are
done, the **Content session** page shows the branch's commits and its full
diff against main, and one click pushes and opens (or reuses) the pull
request for the whole batch. Merge that PR in the content repo and the
loop closes: the corpus now matches the database, so the freeze on those
rows dissolves naturally - the next load finds no difference.

A few builder-domain models (ItemTemplate, BuildingKind,
DecorationKind) carry credit but are database-only; the editor says so in
place of the export handoff, and that is expected.

## Bulk export and push

Game Setup also carries the corpus-wide **Export to content repo** and
**Push content to lore repo** buttons (all flat fixtures plus grid
bundles, then commit and push, with the same addition gate as a checkbox).
That is the maintainer bulk path; the expected day-to-day rhythm is the
row-level one: load once, write all session, export as you credit, one PR
per session.

## Reference search while writing

The workbench's reference panel searches the content database's prose by
default. Two file corpora are opt-in per search: the staff docs inside the
content repo (`design/`, `world_bibles/`) and the Arx I dump (`arx1/`
sibling directory). Missing roots are silently omitted, so database search
works with no content repo configured at all.

## How a load works

`load_world_content` (`core_management/content_fixtures.py`) is the one driver behind the
admin button and `tools/build_content_fixtures.py --load`. It runs in this order:

1. Renames from `fixtures/RENAMES.json` (`{"app_label.model": {"Old": "New"}}`), because a
   load by natural key never renames a row. Only a single-field `name` key can be renamed.
2. The content files, with an unresolved natural-key link queued instead of skipped.
3. The grid bundles (`core_management/grid_import.py`), which create the rooms that content
   files may name (ADR-0140).
4. The queued rows again, pass after pass while a pass still resolves something, then once
   with skipping on, so a real gap is reported.

A link to many rows that cannot be resolved defers or skips the whole entry, so no row is
written half filled. An entry that names a field the model no longer has is skipped
whole, with a warning, and the rest still load.

`--strict` (with `--load`) exits 7 when a skipped entry matches no line of
`fixtures/KNOWN_DRIFT.txt`. The command-line load always prints a health report of the
skips.

**A database that has content is never loaded into** (ADR-0238, #6203). A database has content
when any `CONTENT_MODELS` table has a row (`content_models_with_rows`). The admin button, the
command line and the dev seed all start a load with `load_content_into_empty_database`
(`world/seeds/database.py`). It raises `ContentError` on a database that has content. It runs the
config prerequisites and `load_world_content` in one transaction, so a load that fails writes
nothing and can be tried again. To refresh a developer's copy, run `just pull-prod`. To load a
corrected repo, start from an empty database.

On an empty database, `seed_dev_database()` loads content before any seed cluster and raises
`ContentError` when `CONTENT_REPO_PATH` is unset or invalid (ADR-0142).

### What the content repo holds

- Flat fixture JSON under `fixtures/`, and build domains listed in `DOMAIN_BUILDERS`.
- Four prose domains written as one markdown file per entry: `content/codex_entries`,
  `content/beginnings`, `content/starting_areas`, and `content/traditions`. A codex entry
  has a `## Lore` section, a `## Mechanics` section, or both. These four are exported as
  markdown only, and only the fields an author owns, so values tuned in admin are not
  written back or overwritten.
- One grid bundle per authored area, `fixtures/grid/<area-slug>.json`. An authored room must
  sit in an authored area, or the export refuses it
  (`grid_export.find_unhoused_authored_rooms`). A load never deletes an authored area, room,
  or exit that the bundles lack; it reports it.

`CONTENT_MODELS` is an allowlist by model. `EXPORT_FILTERS` and `EXPORT_FIELD_EXCLUSIONS`
(`content_export.py`) also keep per-player rows and some columns out of an export (ADR-0171).

## The dev seed

`seed_dev_database()` (`world/seeds/database.py`) fills a developer install. It is
idempotent, and the seed clusters create only what is missing. On a database that has content it
skips the content repo and its weather files and still adds missing defaults (#6203). Some
seeders also set their own rows back to the code's values (`update_or_create`), so never run it on
production. It runs from `arx seed dev`
and from the superuser **Load sane defaults** button (`web/admin/seed_views.py`).

1. `CONFIG_PREREQUISITES` (`config_prerequisites.py`) creates the rows the code names by
   string, before the content load, so a content fixture for the same row wins (ADR-0171).
2. The content repo loads, if the database had no content before step 1.
3. Each seeder in `CLUSTER_SEEDERS` (`clusters.py`) runs in order. `checks` is first, and a
   new cluster is a new entry there. `character_creation` comes after `magic`, whose starter
   Gift and resonance it needs.

The **Game Setup** hub shows what each cluster holds (`seeded_models_by_cluster`); see
`src/web/admin/REFERENCE.md`. Sample world content is made only under `SEED_SAMPLE_CONTENT`
(ADR-0142, ADR-0168).

## Where the deeper detail lives

- `src/web/admin/CLAUDE.md` and `src/web/admin/REFERENCE.md` - the full
  admin-surface reference (load conflicts, row export, session branch,
  workbench, stock-admin complement).
- `src/core_management/CLAUDE.md` - credit, additions withheld from an export,
  load conflicts, and the session branch.
- ADR-0191 (export addition gate), ADR-0201 (credited-row load freeze),
  ADR-0142 (content vs config in the dev seed).
- Issues #3017-#3020 - the approved specs for each part of this program.

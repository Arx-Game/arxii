# Web Admin - Django Admin Customizations

Reference detail for this folder is in `REFERENCE.md` beside this file (what each page, builder and
dashboard does, with files, URLs and tests); the system docs are `docs/systems/content-authoring.md` and
`docs/systems/tuning.md`.

Custom Django admin interface with game data export/import functionality.

## Import hub (#5001) and content load rules

**Table pastes share one scaffold** (`web/admin/paste_common.py`: the `create`/`skip`/`error`
statuses, `one()`, `counts()`, `digest_of()`, `paste_contributor()`; the preview and confirm
block is `templates/admin/_paste_preview.html`). Each paste keeps its own columns, parser,
digest payload and create step. The rules every paste keeps (ruled 2026-09-08): never updates,
never deletes, never creates a referenced row, previews before it writes, writes all or
nothing, superuser-only. **Credit** (owner ruling 2026-11-07): whatever a paste creates is
credited to the operator, and a superuser with no contributor is linked to one named after
the account on the spot (`link_contributor(user, name=user.username)`); a username that is
already another account's contributor refuses with that message. Rows that are not credited
content (place names) stamp nothing.

**Purpose:** the header's **Import Data** button opens one page (`_import/` → `admin_import_hub`,
`web/admin/import_hub/views.py`, `templates/admin/import_hub.html`; `staff_member_required`)
listing every way authored content comes in, each with its own preview and confirm: the table
pastes (superuser-only cards: distinctions, `admin_distinction_paste`; place names,
`admin_place_name_paste`), the JSON fixture upload (`admin_import_upload`, unchanged, labelled
disaster recovery because its merge/replace can overwrite credited rows, ADR-0201), and the
private content-repo load (`admin_content_load`, empty databases only). Game Setup's import
links point at the hub.

### Load Conflict Resolution (#3017)

Deliberately no bulk resolve: clearing a human's credited edit is a one-row, one-typed-confirmation action every time.

- This guard does not reach the generic Import Data surface below (`services.execute_import`):
  its merge/replace pipeline can overwrite a credited row's fields with no credit check at all.
  That is deliberate, not a gap - the fixture upload (staff-gated, reached from the Import Data
  hub) is disaster-recovery tooling with its own dry-run diff preview, not the content pipeline
  this freeze protects. See ADR-0201's trade-offs section and the "Import hub" section above.

## Rules every admin page keeps

### A refused stock admin save is put back in place (#4626)

Validating an admin form writes the posted values onto the identity-mapped row it edits, the
one object every reader in the process shares (ADR-0008). `ArxAdminSite.register`
(`web/admin/__init__.py`) therefore builds every admin whose model, or a declared inline's
model, is a `SharedMemoryModel` as `RefusedSaveRestoreMixin` + the admin's own class
(`web.admin.authoring.identity_map.with_refused_save_restore`); the mixin is first in the MRO,
so an admin's own `changeform_view`/`render_change_form`/`changelist_view` runs inside it. No
admin lists the mixin itself. It covers Evennia's admins too (they register on our site); the
only admins left without it are plain-model ones (Django's `Group`, allauth's, `Site`,
`FlatPage`, the requirement tables), which have no identity map.

- **Not covered** - a shared row an admin's own `save_model`/`save_related`/`save_formset`
  override writes that no form is bound to (`ItemInstanceAdmin`'s game-object key sync, the
  character sheet admin's profile writes, the roster admin's person and union services), on
  the exception path only (nothing writes on a refusal); a row a failed save deleted is
  usable again but out of the cache, so the next read loads a second object for it.

`web/admin/tests/test_refused_save_restore.py` walks the live registry and fails for any admin over shared rows without the mixin (so an admin put in the registry around `register` is caught). Reviewer: `tools/agents/idmapper-form-binding-reviewer.md`.

### Help text with a placeholder in angle brackets (`help_text.py`)

Admin renders help text as HTML, so `'Compulsion: <resonance>'` reaches the page as
`'Compulsion: '`. A model whose help text is prose with `<placeholders>` has its admin (or
inline) list those fields in `literal_help_fields` and take `LiteralHelpTextMixin`, which
escapes them at the form field; the model and its migrations stay as they are. A new field
can also avoid angle brackets altogether. `tests/test_help_text_placeholders.py` walks every
registered admin's add form and inlines and fails for a help text the browser would swallow
part of.

### Front page groups and folded blocks

A new sub-package with an admin page must
  be added to a group: `test_every_block_on_the_front_page_has_a_group` fails until it is.

Evennia's `comms` sits in Server and not in Communication
because its `ChannelDB` is also titled "Channels": no block may list one name twice, and
the front page test fails for a fold that makes it so.

Folding is display only. `get_app_list` stamps every model with `model["domain"]` before
any block is folded, and the export tick in `templates/admin/index.html` posts that domain,
not the block's key. Pins (`AdminPinnedModel`), export exclusions (`AdminExcludedModel`)
and the content repo's `fixtures/<domain>/` folders all stay keyed on the model's own
domain. A block that holds a folded one has no `app_url`, because Django's own app page
would list only the one real app. The template groups by the group's key, which is one
word, so it is a valid element id and the name `arx_admin.js` remembers a collapsed group
by. Tests: `tests/test_admin_site.py`.

### Combat roles panel on the front page (#4857)

Every combat role authoring page belongs here, so staff never hunt for one (owner ruling 2026-11-01).

### A one-row config admin asks `cached_exists()`, never `exists()` (#5352)

Every admin page builds the sidebar's app list, which calls `has_add_permission` on every
registered admin, and the front page builds it twice. An admin for a one-row config table
offers Add only while the row is missing, so it answers
`return not TheConfig.objects.cached_exists()` (`core.managers.CachedAllMixin`): the table
is loaded once per process and the answer comes from the identity map after that, and a
row staff create or delete is seen at once. `TheConfig.objects.exists()` there is one
query per config admin on every admin page (51 of them before #5352). Tests:
`tests/test_admin_site.py` `AdminPageQueryCountTest` bounds a repeat load of the front
page, the Missing combat content page and a changelist, and names any admin whose Add
check still makes a query.

### Row export and content session (#3018)

Every "back to the change form" link/redirect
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

Git state, not a database table, is the source of truth: `ensure_session_branch` refuses to start a new row export while the working tree is already dirty, which is how at most one pending export exists at a time across browsers and operators.

### Authoring Workbench (#3019) and its links

`authoring_editor_review` (POST) only
  ever stamps `reviewed_by`/`reviewed_on` and never reads posted prose or a
  posted name - **credit and review stamping are separate actions**, so
  confirming review never silently overwrites an in-flight, unsaved edit.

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

### Builder pages (Upbringing, Tradition Slate, Distinction, Vow, Power, Combo map, Kit view, Soulfray and the rest)

- **Stylesheets** - the page links `admin/css/forms.css` itself, in its own
  `extrastyle` block. `admin/base.html` links only `base.css`, `dark_mode.css` and
  `responsive.css`; `forms.css` - where `.form-row`, `.aligned label`,
  `.flex-container`, `.checkbox-row` and `.submit-row` are defined - is linked by
  `change_form.html`. Any custom admin page that renders form rows has the same
  obligation, and without it admin's markup has no rules behind it (#3667). Do not
  test this by looking for the class name: `responsive.css` mentions every one of
  those names in media queries, so the name-presence check passes with the layout
  entirely absent. `BuilderPageCase.open` (`src/integration_tests/builder_pages.py`) names the
  stylesheet instead, so a new page gets the check when its journey extends
  `BuilderPageCase`.

Upbringing Builder (#3660), Rendering:

#3660 shipped `{{ form.as_div }}` and hand-written `<p><label>` rows instead, which admin's stylesheet does not target, so the page rendered with browser defaults on production (#3667).

Tradition Slate (#3675):

**A GET never writes to the database** (#3675 demo-fidelity ruling: a `get_or_create` on every GET is a guard by another name). A still-unauthored row is only written to the database the moment Save actually changes one of its visible fields - an author who leaves a new row entirely blank saves nothing for it.

Thread perk admin pages (#4458):

`world/magic/perk_admin_shared.py` holds
the form, fieldsets and inlines both pages build on (`ThreadPerkAdminBase`), because admins never
import other admins: the Thread perk page (`world.magic.admin.ThreadPerkAdmin`, every perk) and the
Vow focus pick page (`world.covenants.admin.VowFocusPickAdmin`, the proxy, which fixes the thread kind
to the covenant role and leaves the Thread kind field off).

Combo map (#4891), `live.py` sources:

A new source on a table play writes must say `read_by_query=True`; `tests/test_combo_map_sources.py` fails a lookup source whose manager has no `cached_all`.

Kit view (#4918):

Function tags are read with one `values_list` (`function_tags_by_technique`), never prefetched onto the identity-mapped techniques (ADR-0263).

Soulfray Stage Builder (#4089), `live.checks`:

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

Soulfray Stage Builder (#4089), row semantics:

A shared row (inherited from the parent pool) can only be reweighted or dropped from THIS stage's table (a child `ConsequencePoolEntry` with `weight_override`/`is_excluded`) - never edited at the source, since its wording and effects belong to whichever stage owns the parent pool, and every stage sharing it would see the edit (spec story 7, ruling RF-1).

Volatile object kind builder (#4154), "A default challenge lists the property":

The builder never removes an old `ChallengeTemplateProperty` link when an application's default template
changes, because the template may be shared or the link may have been authored by hand; remove
a stale one in the existing admin.

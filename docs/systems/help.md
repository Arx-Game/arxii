# Help entries

Out-of-character explanations of what a heading or a field label on a page means
(#5346). A player rests the mouse on the word to read the mouse-over text and clicks it to
read the entry beside the page. Telnet `help <name>` prints the same entry.

**The codex is game lore and never holds these** (owner ruling 2026-11-29, ADR-5346). A
purely mechanical explanation is a help entry. The optional mechanics text on a codex entry
stays, for a lore entry that also needs a mechanical note.

## Where an entry lives

- **Evennia's `HelpEntry`** (`evennia.help.models`) is the one store: a unique name, a
  category, the main text, aliases (tags) and locks. It is on the staff admin and Evennia's
  `help` command reads it. Nothing in this repo copies it.
- **`world.help.models.HelpHoverText`** holds what Evennia's table lacks: the mouse-over
  text, one row per entry at most, sharing the entry's primary key. It carries the credit
  columns (`CreditedContent`). Telnet never prints it.
- **`world.help.models.HelpTextVersion`** keeps each text a save replaced (`field` is
  `HelpTextField.TEXT` or `HOVER`), with the account whose save replaced it.
- **`world.character_creation.models.CGExplanationVersion`** does the same for a heading or
  paragraph of character creation.

Help entries are not in the content export: Evennia's table has no natural key. They live in
the database and its backups (ADR-0238).

## How a word finds its entry

A heading or label finds its entry by the words it shows, ignoring letter case and
surrounding spaces; a name wins over an alias. Two headings with the same words share one
entry. A word with no entry renders exactly as it did before help existed: no button, no
mouse-over, nothing to focus. Staff add help to a heading by writing an entry with its name.

Nothing that is already clickable is ever linked (a card, an entry row, a choice, a radio or
switch label). `HelpWord` is put only inside headings and plain field labels.

## Services (`world/help/services.py`)

- `readable_help_entries(account)`: every entry whose `read` and `view` locks both pass for
  the account. Telnet reads an entry by name on `read` and lists it on `view`; the web list
  is the index and carries the mouse-over text, so it asks for both.
- `find_help_entry(name, account=None)`: the entry a name or alias reaches.
- `name_conflict(names, entry=None)`: the first name another entry already answers to.
- `save_help_entry(...)`: creates or changes an entry's name, two texts and aliases. It keeps
  each text it replaces and never writes a lock or a category. A save names all four; one
  that left the mouse-over text or the aliases out would blank them, so the API refuses it.
- `restore_help_text(version, ...)`: puts an earlier version back through the same save.
- `keep_text_version`, `set_aliases`, `hover_text_of`: the pieces the admin page shares.
- `heading_rename_conflict`, `follow_heading_rename`: a reworded heading keeps its entry. The
  entry is renamed to the new words and the old name stays as an alias; a rename onto another
  entry's words is refused before anything is written.
- `staff_contributor(account)`: who a staff save is credited to, linked on the spot when the
  account has none (the rule the admin pastes follow).

`world/character_creation/cg_copy.py` saves a row of character creation copy:
`save_cg_copy`, `restore_cg_copy`, `rename_conflict` and `before_text_change`, which names
the account on the kept version.

**The models are the net under every writer.** `CGExplanation.save` keeps the text it
replaces and renames a reworded heading's help entry, and `CGExplanation.clean` refuses a
rename onto another entry's words; `HelpHoverText.save` keeps the mouse-over text it
replaces. So the Authoring Workbench, which edits both tables with a plain `full_clean()`
and `save()`, cannot lose a text either. The services and admin pages record first, with the
account that saved, and `keep_version` / `HelpTextVersion.keep` record a text only once.

## API

| Route | Who | What |
|---|---|---|
| `GET /api/help/entries/` | signed in | id, name, category, aliases, mouse-over text. Filters: `name` (name or alias), `category`. Paginated. |
| `GET /api/help/entries/{id}/` | signed in | the same plus the main text |
| `POST /api/help/entries/`, `PUT .../{id}/` | staff | name, text, hover_text, aliases, all required. Nothing else is read. No `PATCH`. |
| `GET .../{id}/versions/`, `POST .../{id}/restore/` | staff | earlier versions, and putting one back |
| `GET /api/character-creation/copy/`, `GET .../copy/{key}/` | staff | rows of CG copy |
| `PUT /api/character-creation/copy/{key}/` | staff | save the words for a key; creates the row. `previous_text` is the wording the page showed when no row exists yet |
| `GET .../copy/{key}/versions/`, `POST .../copy/{key}/restore/` | staff | earlier versions, and putting one back |

No route accepts a delete. Players read CG copy through the open
`GET /api/character-creation/explanations/`, unchanged.

## Staff-only saves

"Staff" is the account's staff flag, the test the character sheet's Edit switch uses. The
server decides: `HelpEntryViewSet` is `IsStaffOrReadOnly` with its `versions` and `restore`
actions staff-only, and `CGCopyViewSet` is staff-only for every method. The page's Edit switch
only decides what is drawn. `OnlyStaffSaveTests` walks both routers, so a route added later
without the gate fails it.

The card editor (#5654) saves through two more route sets, `/api/distinctions/card-words/` and
`/api/mechanics/target-words/`, both `web.api.kept_text_views.KeptTextViewSet`: staff only for
reads and writes, text fields only, no create and no destroy. `OnlyStaffTouchTheEditor`
(`integration_tests/test_card_words_journeys.py`) walks those two routers the same way. See
`distinctions.md` "Rewording a card from the web" and `mechanics.md` "Rewording a target from
the web".

## Admin

`world/help/admin.py` replaces Evennia's registration of `HelpEntry` with a subclass whose
form adds "Mouse-over text" and a comma-separated "Aliases" field. Its save keeps each text
it replaces and credits the operator's contributor when one is linked. `CGExplanationAdmin`
runs `before_text_change`, so an edit there keeps versions and keeps a reworded heading's
help entry too.

**Telnet `help <word>` shows the command before the category.** `combat`, `travel`, `account`,
`gm` and `progression` are the names of both a command and a category. `CmdHelp` in
`commands/evennia_overrides/help.py` answers with the command. The plain `help` list still shows
each category.

**Telnet `sethelp` adds an entry and nothing else** (owner ruling 2026-11-29).
`commands/evennia_overrides/help.py` replaces Evennia's command: it is locked to staff
(`cmd:is_staff()`, a lock function in `server/conf/lockfuncs.py` that reads the account's
staff flag, the test the API uses), refuses every switch (`/delete`, `/replace`, `/append`,
`/extend`, `/locks`, `/category`, `/edit`) and refuses a topic or alias that already has an
entry. So no telnet path changes or removes an entry, and none needs to keep a version.

**What is not covered.** The main text of a help entry lives in Evennia's own table, whose
`save` this repo cannot change, so its earlier versions are kept by the two writers that
exist: the web editor and this admin page. Deleting an entry or a CG copy row on the admin
page deletes its versions with it.

## Frontend (`frontend/src/help/`)

- `HelpProvider` (mounted at the app root): loads the list once for a signed-in account,
  answers which entry a word has, and holds the one open entry or the staff editor.
- `HelpWord`: wraps the words of a heading or label. `copyKey` and `paragraphKey` name the
  `CGExplanation` rows the words and the paragraph under them come from, when staff can edit
  them in place. `hoverDelayMs` is the wait before the mouse-over (half a second by default).
- `HelpPanelSlot`: a page's own place for the panel. `ChapterLeaf` puts it at the top of its
  side panel. A page with no slot, or narrower than 74rem, gets the panel in a sheet from the
  right edge (from the bottom under 40rem).
- `HelpEditSwitch`, `HelpEditor`: staff only. With the switch on, each wrapped word carries
  an Edit mark that opens the editor: the heading's words, the paragraph under it and its help
  entry (the help entry alone for a label fixed in the code). A save that empties or changes
  existing text asks first and shows what was there. Each field lists its earlier versions
  with Restore. There is no delete control and no lock or category field.
- `CardWordsEditor` (#5654): staff only. With the switch on, each card `ChapterOffers` draws
  carries an Edit mark (`CardEditMark`) that opens this editor in the same panel
  (`HelpEditTarget.distinctionId`): the card's name and description, and for each effect the
  words on its line and its hover text. An effect's words box left empty reads as the words in
  code, shown as its placeholder. The hover text of an effect on a statistic, a skill or an
  aspect is shown disabled and labelled with the row that owns it. The ask-before-replace
  step and the version lists are the heading editor's. A save reloads the page's offers, the
  Review stage's sheet and the draft's picks. Its calls are in `cardWordsApi.ts`.
- `HelpText`: draws a text as plain paragraphs. Help text is staff-written and shown to every
  player, so it is only ever rendered as text nodes.

## Tests

- `src/integration_tests/test_help_entry_journeys.py`: reading on the web and by telnet,
  saving, restoring, the staff gate over every route, the in-place editing rules, and the two
  admin pages.
- `frontend/src/help/__tests__/help.test.tsx`: the word, the mouse-over, the panel and the
  editor.
- `frontend/e2e/evidence/help-entries-5346.spec.ts` with
  `integration_tests.live_seeds.seed_help_entries_spec`: the same in a real browser.

# Roster System

Character lifecycle management with web-first applications, player anonymity, and tenure-based ownership.

**Source:** `src/world/roster/`
**API Base:** `/api/roster/`

---

## Enums (models/choices.py)

```python
from world.roster.models import (
    ApplicationStatus,      # PENDING, APPROVED, DENIED, WITHDRAWN
    PlotInvolvement,        # HIGH, MEDIUM, LOW, NONE
    RosterType,             # ACTIVE, INACTIVE, AVAILABLE, RESTRICTED, FROZEN, PENDING, NPC
    CreationProvenance,     # STAFF, GM_TABLE, PLAYER (viewable quality/trust signal, #1506)
    ApprovalScope,          # ALL, HOUSE, STORY, NONE
    ValidationErrorCodes,   # Error code constants for DRF serializers
    ValidationMessages,     # User-friendly validation message constants
)
```

---

## Staff and GM character minting (#3741)

`world.roster.services.staff_characters.mint_gm_character` and
`mint_story_npc` create their characters through the shared
`_mint_character_working_set` helper. The helper resolves the canonical fallback
room with `world.seeds.character_creation.ensure_canonical_fallback_room` and
assigns it as both the character's `home` and `location`. This keeps a newly
minted GM or staff presence playable immediately, even when no character
creation draft supplied a starting room.

## Playing major NPCs: owners, loans and the NPC roster (#4418, ADR-4418)

A story NPC is a character on the `RosterType.NPC` shelf (a GM or Staff OOC
character also sits there but is excluded by typeclass; `is_story_npc` in
`services/activity.py`). The rules follow the character, never who plays it. A GM
or a Guide plays one with an ordinary tenure or an active loan.

One rule reads who plays it (#5439, ADR-5439): a story NPC that a staff account holds
answers for itself. `answers_for_itself(sheet)` is true for a player character and for a
story NPC whose `current_player_of` has `is_staff`; `is_staff_held_story_npc(sheet)` is the
second half alone. Callers ask it only about a TARGET that would get a consent prompt, a
refusal or a hold. `is_player_character`, `is_story_npc` and `is_pvp_protected_victim` do
not change for a staff-held NPC.

**Models** (`models/npc_lending.py`, constants in `constants.py`):

- `StoryNPCSettings` (O2O on `RosterEntry`, created by `mint_story_npc`):
  `listed_on_npc_roster`, `lend_policy` (`NPCLendPolicy`: not lent / on request /
  without asking), `borrow_audience` (`NPCBorrowAudience`: GMs / GMs and Guides),
  `notes_for_player`, `is_template` (a template has no tenure, counts against no cap
  and is copied, never lent).
- `NPCLoan`: `roster_entry`, `borrower`, `offered_by`, nullable `scene` (set for a
  scene-scoped offer that ends with the scene), `status` (`NPCLoanStatus`: offered,
  requested, active, declined, ended), `created_at`, `started_at`, `ended_at`. A
  partial unique constraint allows one ACTIVE loan per entry.
- Owner is `RosterEntry.created_by_account`. `mint_story_npc` stamps `GM_TABLE` plus the
  creator. The roster shows the owner by the GM's character name, never an account:
  `world.scenes.cast_list_services.player_names` is the one batched reader for how an
  account is shown (a GM or Staff character's name, else the Guide's `display_name`,
  else the role: "Guide", "GM" or "Staff"), used by the roster rows, the NPC detail,
  offers, `mine`'s loan line and the cast list.
- `GuideProfile` lives in `world.gm` (see [gm.md](gm.md#guides)).

**Services:**

- `services/npc_lending.py`: `offer_npc(entry, guide, scene, by)` (`by` owns the NPC
  and runs the scene: staff, its GM or an owner, `can_create_encounter_for_scene`),
  `request_borrow(entry, borrower)`, `answer_loan(loan, accept, by)`,
  `end_loan(loan, by)`, `end_scene_loans(scene)` (called from `Scene.finish_scene` and from
  `conclude_battle`, which writes the scene's end directly; so every finish, an event's
  completion and a concluded battle included, ends the scene's loans),
  `may_end_loan`, `playable_entries`, `active_loans_touching`,
  `guide_hand_off_counts(account, since)` (a `HandOffCounts` of accepted, declined and
  taken back early; the Guide admin's Last 30 days). The Guide admin
  (`world.gm.admin.GuideProfileAdmin`) shows Who (granted by set on save), Right now
  (active loans with a per-loan Return to GM page) and Last 30 days.
  Their actions (`actions/definitions/npc_lending.py`): `offer_npc`, `answer_npc_loan`,
  `take_back_npc`, `request_npc_borrow`.
- `MyRosterEntrySerializer.is_story_npc` (`entry_is_story_npc`, no query per row) is
  the NPC tag's test; `roster_type` alone also matches a GM's own GM or Staff character.
  Activation is race-safe, takes the NPC from its owner while lent (owner cannot play
  it), unpuppets the other side's sessions and clears any saved selection. Errors
  raise `NPCLendingError` with a `user_message`.
- `services/npc_copy.py`: `copy_npc_section(source, target, section, by)` for an
  `NPCSection` (identity, description, background, powers, regard, preferences, all)
  and `copy_npc_as_new(source, by, name, as_template)`. Copying keeps the copier as
  owner. `all` carries `notes_for_player` only when `by` owns the source or is staff,
  so a copy of another GM's listed NPC never has its notes. Copied regard rows are a
  direct write plus one audit event; PC gauges are never mirrored.
- `services/npc_placement.py`: `place_npc_in_scene(entry, scene, by)` moves the NPC
  into the scene's room through the real move (hooks run); templates and other GMs'
  NPCs are refused with `NPCPlacementError`.
- `services/staff_characters.py`: `ensure_playable_lock` gives a minted character the
  `puppet` lock `can_play() or perm(Developer) or pperm(Developer)`. `can_play`
  (`server/conf/lockfuncs.py`) defers to `Account.can_puppet_character`, so a lent NPC
  is playable by the borrower and by its owner when not lent.
  Character creation applies it too (#4544): `finalize_character` and
  `finalize_gm_character` both create their character through
  `character_creation.services._create_playable_character`, so a player who holds the
  tenure can puppet it. `create_character_with_sheet` itself leaves Evennia's default
  lock, because it also builds characters nobody plays (the narrator, functionaries,
  NPC assets, trainers).
  `mint_story_npc(..., as_template, count_against_cap)`; a crowd voice is minted
  uncapped and never counts against the GM's story-NPC cap, and neither does the GM's
  own GM or Staff OOC character (`check_story_npc_cap` follows `is_story_npc`).
  `describe_crowd` (`world.combat.services.crowd_voice`) writes a voiced crowd's new
  description to its voice through `set_physical_description`, which the cast row shows.
- `NPCDetailSerializer.open_requests`: each waiting borrow request's `id`, `status` and
  `requester_name` (from `player_names`, never an account name).
- `services/gallery.py`: `_sync_npc_persona_portrait` sets both `Persona.thumbnail`
  and `Persona.thumbnail_url` from the worn look of a story NPC (PCs untouched).
  `can_manage_gallery` also lets the owner of a story NPC (`can_edit_npc_sheet`, held or
  not, template or not) dress it; their upload there is character art they may delete again.
- `RosterEntryViewSet` (`/api/roster/entries/`) shows a non-staff caller an NPC-shelf
  entry they hold or own (`created_by_account`), so a GM reads the sheet of an NPC they own.

**Availability seams.** NPC loans join `PlayerData.get_available_roster_entries`
(through `PlayerData.cached_npc_loans`) and `Account.cached_roster_entries`, so the
web tab strip, posting and consent responses follow the borrower.
`Character.active_account` returns the ACTIVE loan's borrower while the NPC is lent
(a Guide never inherits the owner's GM standing); owner checks use
`created_by_account`. `played_character_sheet_ids` stays tenure-only. The scene
log's party pins (`Interaction.writer_account`, a receiver's account, scene
participation) read `world.scenes.interaction_services.playing_accounts_for_sheets`,
the same rule, so a borrower's poses and whispers are the borrower's.
A story NPC leaves the grid when its last session leaves, as a player character does
(#6006): a logout, a disconnect, a take-back or a loan that ends takes it out of the room
and off the cast list. While it is lent or offered for the scene its row stays, so the GM
can take it back. Whoever plays it next finds it in the room it left. An NPC that a GM
placed in a scene without playing it stands there until somebody moves it or plays it. A
fight or battle waits for an NPC that left with its player, on either side of the fight, and
the GM can let it go on; an NPC that stands there unplayed holds nothing (`players_away`).

**Roster entry payload.** `GET /api/roster/entries/mine/` rows carry `loan`
(`{id, scene_title, offered_by_name}` or null), `npc_notes` (the owner's notes for a
borrowed NPC, else null) and `is_crowd_voice`.

**Telnet.** A borrower plays a lent NPC with the usual character switch. Offers, the
cast list, the NPC form and the NPC roster are web-only.

---

## Applying these migrations

`Roster.roster_type` (#2728) is `null=False` with no default — migration 0011
(`alter_roster_roster_type`) fails with `column "roster_type" contains null values`
on any database that already has `Roster` rows.

**Dev databases only, and only for a database still stranded before migration 0011.**
The delete-and-reseed below was written under ADR-0013, whose no-backfill premise
ADR-0237 has since superseded: production is durable, `RosterEntry` and its tenures
cascade off `Roster`, and this statement would take real characters with it. Never run
it against production; a production database in this state needs a `RunPython`
backfill, per ADR-0237.

```sql
DELETE FROM roster_roster;
```

then re-run `world.roster.seeds.ensure_rosters()` (e.g. via the roster or
character_creation seed cluster) — it creates all seven canonical shelves keyed by
`roster_type`.

`ensure_rosters()` is for seeding only. Service code looks a shelf up with
`Roster.objects.get(roster_type=...)` and never calls it at runtime.

---

## Activity, inactivity, and auto-release (#671, #2728)

Two orthogonal axes, both on `CharacterSheet`: `activity_state` is **OOC** (is the
player showing up), `lifecycle_state` is **IC** (what is true in the fiction). A
captured character and a lapsed player are different facts and neither implies the
other.

**`activity_requirement` is authored per character, on `RosterEntry`.** It follows
from the nature of the character and the stories it is tied to, so staff set and
change it by hand in the admin. It is deliberately *not* on `Roster`: approval moves
a character from Available onto the Active shelf, which would flatten every
character's requirement to whatever that one shelf carried.

It governs two things — **which signals count** (HIGH = any-persona IC action *plus*
account login; LOW = account login only) and **whether inactivity also releases the
character**. It does *not* decide whether a character is swept: every character is
flagged INACTIVE at 30 days so nothing accrues income or takes decay for someone
who isn't there.

### The sweep is demotion-only

`world.roster.services.activity.sweep_activity_states` (weekly cron) walks
characters on the **Active shelf** and demotes those past the 30-day bar. Story NPCs
sit on the NPC shelf and are excluded by construction rather than by a special case.

Promotion is **event-driven**: `mark_character_active` fires from `at_post_puppet`,
so a returning player is ACTIVE immediately instead of waiting up to a week. The
sweep therefore never examines a non-ACTIVE sheet to catch a return.

Hiatus expiry runs *after* demotion, deliberately. A player's decay clock keeps
running through a declared absence, so expiring and demoting in one tick would flag —
and for a roster character, release — someone the instant their vacation ended,
before they could log back in. Expiring last leaves them ACTIVE until the next run.

**A swept character costs writes only.** The sweep's population is the whole active
playerbase, so its per-character cost is the number that matters. Everything the loop
reads is fetched in bulk — the shelf and `true_profile` via `select_related`, the
tenures and their player account via `Prefetch(..., to_attr="cached_tenures")` —
because `decay_tier` otherwise walks `roster_entry → current_tenure → player_data →
account` once per sheet. `world.roster.tests.test_sweep_query_slope` pins this by
measuring two population sizes: reads must not grow at all, writes must be exactly
the four inherent row updates per released character.

**Bulk callers must clear up after themselves.** `RosterEntry.cached_tenures` is a
`cached_property`, so `to_attr="cached_tenures"` fills it directly (and leaves
`entry.tenures` a live relation for everyone else). But `SharedMemoryModel` hands the
same instance to the next reader in the process, so a fill left in place would answer
with a mid-sweep snapshot indefinitely. Call `RosterEntry.invalidate_tenure_cache()`
after any bulk fill and after any tenure mutation — the sweep does it for every
character it examines, including ones it decides not to demote.

### Account-level caches (#3597, ADR-0260)

`request.user` is the identity-mapped `Account` typeclass, so account facts are
`cached_property` entries on it, computed once per account per process and never
memoized on a view or a request: `cached_roster_entries` (current tenures),
`cached_selected_entry` (the durable selection with its sheet and character, #4413; what
`selected_character` reads, cleared by the `PlayerData` save that changes it),
`cached_persona_ids` (every persona type on those sheets), `cached_codex_knowledge`
(`roster_entry_id -> entry_id -> CharacterKnowledge`), beside the older
`played_character_sheet_ids`. Invalidation is `related_cache_fields`: any
`RosterTenure` save clears them all; `CharacterCodexKnowledge` and `Persona`
each walk `... -> current_tenure -> player_data -> account` on
save/delete. "Available" (active roster, not retired) stays one definition:
`PlayerData.get_available_roster_entries()`, which `get_available_characters()` maps over.
These two `related_cache_fields` walks read `RosterEntry.current_tenure`, which is
served from `RosterEntry.cached_tenures` (see "Bulk callers must clear up after
themselves" above), so a bulk tenure fill or mutation that skips
`invalidate_tenure_cache()` would clear the wrong account's caches (never leak another
account's data, since every read re-derives from the account's own tenures).

### Release is narrower than the flag

| | Flagged INACTIVE at 30d | Auto-released |
|---|---|---|
| `activity_requirement` HIGH | yes | **yes** |
| `activity_requirement` LOW | yes | **yes** |
| `activity_requirement` NONE | yes | no |
| Original characters (entry `creation_provenance` PLAYER) | yes | **never** |
| NPCs (NPC shelf) | not swept | n/a |

The flag is broad because its job is to stop accrual for an absent player. The
release is narrow because taking a character away is only justified when someone
else is waiting for it. On release the tenure is **ended, never deleted** and the
entry moves back to Available.

**A returning player is re-seated, not renumbered.** Applications are staff-approved,
so approval — not application order — is the decision point, and losing applications
result in nothing. If the original player is the one approved,
`RosterApplication.approve` reopens their existing tenure rather than minting a
second one, which would otherwise announce them as "2nd player of X" when they are
the same person.

**Approval binds staff-seeded ties (#4229).** Labels staff declared on the character while
nobody played it carry no tenure and count toward nothing; `approve` runs
`bind_staff_seeded_labels(tenure)`, so they are live from pickup (ADR-4229).

Consumers should ask the shared vocabulary on `CharacterSheet.objects`
(`.active()` / `.claimable()` / `.dormant()` / `.inactive_at_least(tier)`) rather
than deriving absence from timestamps. Mothballing (90d) reads
`inactive_at_least(LONG_INACTIVE)` — a *consequence* of inactivity, not a rival
definition of it.

---

## Character slots (#3996, ADR-0317)

**One service counts.** `world.roster.services.slots.character_slots(account)` returns a
`CharacterSlots` ledger: `total` (`settings.CHARACTER_SLOTS_BASELINE`, default 4, plus
`PlayerData.extra_character_slots`; `None` for an exempt staff account), `used`, the one
`activity_total` slot with `activity_used`, and `holders`. A slot is used by a current
tenure whose character is neither `FROZEN` nor `RETIRED`, by an open `CharacterDraft`
and by a pending `RosterApplication`, so the slot is reserved the moment work starts.
`assert_slot_available(account, wants_activity_requirement=...)` raises
`SlotsFullError` (`slots_full` / `activity_slot_full`) with a message that names what
to free, a pending application as an application (#5751). Callers: `can_create_character`, `RosterApplicationCreateSerializer`,
`RosterApplication.approve` (re-checked with the application left out), the account
payload (`character_slots`, and `can_create_characters` now also needs a free slot),
telnet `@characters`.

**Roster versus original character is provenance.** `RosterEntry.creation_provenance`
STAFF or GM_TABLE is a roster character; PLAYER is an original character. Character
creation leaves a player-made entry with `activity_requirement=NONE`. The former
`CharacterSheet.is_oc` / `created_by` columns are gone (`0159_is_oc_to_provenance` carried
the flag onto provenance, `0159_remove_charactersheet_is_oc_created_by` dropped them).

**An original character is reserved to its creator.** `reserving_account_id(entry)` is the
entry's `created_by_account` when `creation_provenance` is PLAYER, else none;
`is_reserved_against(entry, account_id)` is true for every other account. The application
serializer refuses such an application (`reserved_for_creator`) and `can_apply` is false for
them. The beta cutover relies on this to leave original characters on the Available shelf
(#3055, ADR-3055).

**Freeing a slot.** An original character is *frozen* (`freeze_character`, 30-day thaw
cooldown, `activity_state=FROZEN`; the tenure stays) and later *thawed*. A thaw refused
during the cooldown counts the wait in whole days, rounded up (#5839). A roster
character is *given up* (`release_tenure`): the tenure ends and the entry returns to
the Available shelf, refused while the character is puppeted. Both are player actions
on the Hall card and the new-character tile, over `POST /api/roster/entries/{id}/freeze/`,
`/thaw/` and `/give-up/`.

## Models

### Core Roster

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Roster` | Character category groups (Active, Inactive, etc.) — keyed by `roster_type` (#2728); `name` is a display label only | `roster_type` (unique, `RosterType`, the key), `name` (unique, display label), `description`, `is_active`, `is_public`, `allow_applications`, `sort_order` |
| `RosterEntry` | Bridge linking characters to rosters (1:1 with CharacterSheet) | `character_sheet` (OneToOne CharacterSheet — retargeted from ObjectDB in #2608), `roster` (FK), `profile_picture` (FK TenureMedia), `joined_roster`, `previous_roster`, `last_puppeted`, `activity_requirement` (`ActivityRequirement`, #2728 — **authored per character**, not derived from the shelf), `gm_notes`, `creation_provenance` (`CreationProvenance`, #1506), `created_by_account` (FK AccountDB), `created_for_table` (FK gm.GMTable — set for GM_TABLE) |

### Tenures & Anonymity

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `RosterTenure` | Player-character relationship with anonymity — `Meta.ordering = ["-start_date"]` (#2728), so the lazy and prefetched fills of `RosterEntry.cached_tenures` agree on sort without either restating it | `player_data` (FK PlayerData), `roster_entry` (FK), `player_number`, `start_date`, `end_date` (null = current), `applied_date`, `approved_date`, `approved_by` (FK PlayerData), `photo_folder` |
| `RosterApplication` | Application workflow before tenures | `player_data` (FK PlayerData), `character` (FK CharacterSheet — retargeted from ObjectDB in #2608), `status` (TextChoices), `application_text`, `review_notes`, `reviewed_by` (FK PlayerData) |
| `PlayerData` (`evennia_extensions`) | Extends `AccountDB`; holds `selected_entry` (FK `RosterEntry`, `SET_NULL`, #3412) — the durable, offscreen "which character has this account taken up" fact (state 2.5 substrate). **Selection is not presence**: set only via `world.roster.services.selection.set_selected_entry`, which triggers zero lifecycle/session/puppeting writes. Must be one of `get_available_characters()`'s own-current population; a foreign entry is rejected. | `account` (OneToOne AccountDB, pk), `selected_entry` (FK RosterEntry, nullable), `display_name`, `karma`, `gm_notes`, ... |

### Settings & Media

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `TenureDisplaySettings` | Per-tenure UI preferences (1:1) | `tenure` (OneToOne), `public_character_info`, `show_online_status`, `allow_pages`, `allow_tells`, `appear_offline` (quiet/hidden mode #1463 — drops off where/who + unpageable except allowlist; read via `world.scenes.presence.character_appears_offline`, written via `world.roster.services.display.set_appear_offline`), `rp_preferences`, `plot_involvement` |
| `TenureMedia` | One picture in a character's Gallery (#4151): a file and this character's use of it | exactly one of `tenure` (FK, a player's own upload, leaves with them) or `roster_entry` (FK, **character art**: staff-commissioned, survives every change of player); `media` (FK Media); `crop_x`/`crop_y`/`crop_width` (a picture with a crop is a **look**, height derived as width x 5/4, all-or-none CHECK); `look` (FK MoodOption, the mood it shows); `sort_order`. CHECK `tenuremedia_one_owner` |
| `HiddenCharacterArt` | One tenure has hidden one piece of character art (#4151) | `tenure` (FK), `picture` (FK TenureMedia, character art only). Unique per pair. The next tenure starts with the art visible |

### Mail

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `PlayerMail` | Tenure-targeted mail with threading. A player may write to a tenure `listed_for` them or one that wrote to them (#5692) | `sender_tenure` (FK, nullable), `recipient_tenure` (FK), `subject`, `message`, `sent_date`, `read_date`, `archived`, `in_reply_to` (FK self) |

### Families

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Family` | Family/house definition (SharedMemoryModel) | `name` (unique), `kind` (FK `FamilyKind`, #3617), `influence` (0 = holds no authority; player-named families are always 0), `description`, `is_playable`, `created_by_cg`, `created_by` (FK AccountDB), `origin_realm` (FK Realm) |
| `FamilyKind` | Authored kind of family: Commoner, Noble, Crime, or any kind staff add (#3617) | `name` (unique), `styles_as_house`, `description`, `is_active`, `sort_order` |

---

## Key Methods

### RosterEntry

```python
from world.roster.models import RosterEntry

# Get current tenure (most recent without end_date)
entry.current_tenure  # Returns RosterTenure or None

# Check if character accepts applications
entry.accepts_applications  # True if roster allows apps AND no current tenure

# Move character to a different roster
entry.move_to_roster(new_roster)  # Saves previous_roster, updates joined_roster

# Cached tenures (ordered by -start_date)
entry.cached_tenures
```

### RosterTenure

```python
from world.roster.models import RosterTenure

# Anonymous display name
tenure.display_name  # "2nd player of Ariel"

# Check if tenure is current
tenure.is_current  # True if end_date is None

# Convenience character access
tenure.character  # roster_entry.character

```

### RosterApplication

```python
from world.roster.models import RosterApplication

# Approve application (creates RosterTenure, sends email)
tenure = application.approve(staff_player_data)

# Deny application (sends denial email)
application.deny(staff_player_data, reason="Not suitable at this time")

# Player withdraws their own application
application.withdraw()

# Get policy review info for reviewer display
application.get_policy_review_info()  # Delegates to RosterPolicyService
```

### PlayerMail

```python
from world.roster.models import PlayerMail

mail.is_read       # True if read_date is not None
mail.mark_read()   # Sets read_date to now

# Get all messages in a thread (finds root, returns chronological)
mail.get_thread_messages()
```

---

## Telnet Surface (#2122)

Roster browsing and applying stay web-only, by design. The one telnet exception is
**own-status only** — a player checking on applications they've already submitted, which
needs no listing/browsing UI:

- `roster` / `roster status` (`commands/account/account_info.py`, `CmdRoster`, registered in
  `AccountCmdSet`) — reads `self.account.player_data.get_pending_applications()` (the same
  `PlayerData` method the web `/api/user/` payload's `pending_applications` field already
  calls). Scoped to the caller's own `PlayerData` — no id-based lookup exists on the command,
  so one account's applications can never surface another's.

The telnet front door itself (connection screen + the characterless post-login message,
`server/conf/connection_screens.py` / `typeclasses/accounts.py::at_post_login`) now points at
`settings.FRONTEND_URL` so a telnet-only player has a path to the web roster/application/chargen
flow in the first place.

**Login puppets the account's character (#3812, ADR-0294).** `Account.at_post_login` no
longer renders Evennia's OOC screen and waits for `@ic`; it resolves the durable selection
(`PlayerData.selected_entry`), else Evennia's `_last_puppet`, else a sole character, and
puppets it — on telnet and on the web socket alike. Several characters with nothing recorded
get a one-line list, never a silent first pick. `@ic <name>` remains for switching and is a
no-op for the session's own puppet (the web client sends it on every socket open). Sessions
share a character (`MULTISESSION_MODE = 3`, unlimited simultaneous puppets): a second window
on the same character joins it rather than being refused or kicking the first, and the
"came online"/"went offline" hooks fire on the first/last session only.

### Custom Managers

```python
from world.roster.models import RosterEntry, RosterApplication, RosterTenure

# RosterEntry manager
RosterEntry.objects.active_rosters()                        # In active rosters
RosterEntry.objects.on_public_active_roster()               # On the Active roster, when players may see it
RosterEntry.objects.available_characters()                  # Accepting applications, no current player
RosterEntry.objects.exclude_dormant()                       # Active and alive characters only
RosterEntry.objects.by_roster_type(RosterType.ACTIVE)       # Filter by the roster's typed key
RosterEntry.objects.exclude_characters_for_player(player)   # Exclude player's current/pending chars
RosterEntry.objects.for_account(account)                    # Entries this account plays now
RosterEntry.objects.currently_played()                      # Entries somebody plays now
RosterEntry.objects.currently_played(player_data__looking_for_table=True)  # ...narrowed

# RosterApplication manager
RosterApplication.objects.pending()                         # Status = pending
RosterApplication.objects.for_character(character)           # For specific character
RosterApplication.objects.for_player(player_data)            # By specific player
RosterApplication.objects.awaiting_review()                  # Pending, ordered by date
RosterApplication.objects.recently_reviewed(days=7)          # Reviewed in last N days

# RosterTenure manager
RosterTenure.objects.current()                              # end_date is null
RosterTenure.objects.ended()                                # end_date is not null
RosterTenure.objects.for_player(player_data)                 # For specific player
```

### Who plays a character (#5585)

The walk from a character sheet through its roster entry and open tenure to the player's
account is written in one place, `open_tenure_q` in `world/roster/managers.py`. No other
package spells `roster_entry__tenures__...` in a lookup. A query on any other table uses the
two filters in `world/roster/selectors.py`:

```python
from world.roster.selectors import current_tenure, played_by, sheets_played_by_players

Persona.objects.filter(played_by(account))                    # model with a character_sheet FK
CharacterSheet.objects.filter(played_by(account, ""))         # the sheet table itself
CovenantRank.objects.filter(
    played_by(account, "covenant__memberships__character_sheet"),
    covenant__memberships__left_at__isnull=True,
)
BoardPost.objects.exclude(
    author_persona__character_sheet__in=sheets_played_by_players(blocked_ids)
)
```

The second argument is the lookup path from the queried table to its character sheet.
`current_tenure` asks whether anybody plays the character now, and its keyword arguments
narrow that same tenure. Inside a `Q` that is OR-ed with another, pass `pk__isnull=False`:
the join becomes a left join there, and a character with no tenure would otherwise match.

Hide rows by who plays their character with `sheets_played_by_players(player_ids)`, a
subquery of the sheets those players play now. Never pass `current_tenure` or `played_by`
to `exclude()`: Django tests each condition of an `exclude()` against a different tenure
row, so a block on a character's former player would also hide its current player's rows.
The board and journal feeds did that until #5585.

---

## API Endpoints

### Rosters (`/api/roster/rosters/`)
- `GET /api/roster/rosters/` - List active rosters (read-only). Staff see every
  active roster; everyone else is narrowed to `is_public=True`, so staff-only
  shelves (e.g. NPC) never surface to players (#2728).

### Entries (`/api/roster/entries/`)
- `GET /api/roster/entries/` - List roster entries with character data; `?gender=` compares
  the gender's key (`male`, `female`, `non_binary`), #5788
- `GET /api/roster/entries/{id}/` - Entry detail
- `GET /api/roster/entries/mine/` - Current user's characters (authenticated).
  `MyRosterEntrySerializer` annotates `unread_narrative_count` (#3412 slice 2 — the
  Hall's per-character tidings badge) via one aggregated `Count(...filter=...)` JOIN
  over unacknowledged `NarrativeMessageDelivery` rows, not a per-row query. The same
  serializer backs the unannotated `select` response fragment
  (`selected_entry`/`SelectedEntryResultSerializer`), so the field is a
  `SerializerMethodField` reading the annotation off `obj.__dict__` when present and
  falling back to a direct count (one extra query, single-object path only) when not.
  Also exposes `lifecycle_state` (#3412 slice 3 — a plain read-only `CharField` mirror
  of `CharacterSheet.lifecycle_state`, no annotation, no migration) so the Hall's
  OffscreenActsPlate can branch on a degraded state (CAPTURED/DEAD/RETIRED/UNKNOWN)
  without a new endpoint. The server-side gate on offscreen acts is
  `actions.offscreen_gate.offscreen_act_state` (ADR-0246). Deliberately does NOT expose the unconscious overlay (a
  conditions-system read, not a sheet column) — recorded as an open seam, not built.
  Also exposes presence (#4321, ADR-4321): `session_count` (sessions puppeting the
  character right now, read from Evennia's session handler through
  `world.roster.services.presence.session_count`, never a column) and `room_name`
  (the character's location's key while `session_count > 0`, else null; the view
  joins `character_sheet__character__db_location` so it costs no query per row).
  Presence is a server fact: a browser tab knows only the socket it opened, so a
  second tab or device used to say "Not in the world" about a character standing in
  a room. The header chip and the Hall card read these through
  `useCharacterPresence` when the tab holds no socket.
- `POST /api/roster/entries/{id}/disconnect/` - Disconnect the character everywhere
  (#4321): `world.roster.services.presence.disconnect_everywhere` closes every session
  puppeting the account's own entry with the `quit` reason, which the web client
  already reads as leaving the world (`SERVER_QUIT_CLOSE_REASONS`), so each tab that
  held one ends its session and goes to the Hall as a typed `quit` does. Response
  `{"closed": n}`. The way a tab with no socket of its own takes the character off
  the grid, and the "Every connection" choice from a tab that has one. Foreign or
  unknown ids are refused like `select`.
- `POST /api/roster/entries/{id}/apply/` - Apply for a character (requires verified email;
  `message` of 50 to 2000 characters, which the form counts and states)
- `POST /api/roster/entries/{id}/set_profile_picture/` - Wear a look (`tenure_media_id`), through `wear_look`: only a look that is not NSFW, not hidden, and is the current tenure's upload or the character's art. Its player or staff only
- `POST /api/roster/entries/select/` - Set/clear the account's durable character selection
- `POST /api/roster/entries/{id}/freeze/`, `/thaw/`, `/give-up/` - Slot actions on the
  account's own entry (#3996): freeze/thaw an original character, give up a roster
  character. Refusals come back as the service's message.
  (`{entry_id}` or `null`) — the state 2.5 substrate (#3412). Mirrors the persona
  set-active endpoint's shape: the entry must be one of `mine`'s own-current-entries
  population, a foreign/unknown id is rejected uniformly, and `entry_id: null` always
  clears. **Selection is NOT presence** — no lifecycle/session/puppeting side effects
  fire. Sole mutator: `world.roster.services.selection.set_selected_entry` — which
  `Account.puppet_object` also calls, so puppeting records the selection and login
  puppets it (#3812, ADR-0294; the guarantee runs one way). Response
  mirrors the `/api/user/` payload fragment (`selected_entry_id` + `selected_entry`).
  **Every web request names its character in one header (#5593, ADR-5593):** the
  frontend's request function (`apiFetch`) sends the tab's character as
  `X-Character-ID`, and a view reads `self.acting_persona`
  (`ActingPersonaMixin`, `src/web/api/mixins.py`). The character must be one the
  account can control now (`Account.get_available_roster_entries`; anything else is
  a uniform `PermissionDenied`) and wins over the column; no header falls back to
  `selected_character()`. The column is the default, not the only identity. A
  character a page is about (the sheet page showing another of the player's
  characters) is named by `?character_sheet=` and guarded by `PlaysCatalogSheet`.

  Pages that act or keep state for the tab's character: an NPC conversation
  (`/api/npc-services/interactions/`) is one per character in `request.session`, and
  `start` replaces the one that character left, and writes no rapport when it does
  (each choice has already added what it moved, on the web and at the command line); the room character picker
  lists her room; favorites, organization applications, the crisis judgment and the speaker offered on joining a channel are
  hers. Item, outfit and purse reads and item writes ask `account_may_play`, so a
  lent NPC's things are its borrower's while the loan runs and not its owner's.

**Filters:** `RosterEntryFilterSet` via DjangoFilterBackend — `gender`, `char_class`, `name`,
`roster`, and `realm` (#3725: a realm slug, matched on the sheet's true profile
`origin_realm`; an unknown slug matches nothing). The roster page reads `?realm=` and
offers a realm select; a realm page's Characters section hands off with it.

**Who is listed:** `RosterEntry.objects.listed_for(user)`. Staff see every entry; anyone
else sees an NPC-shelf entry only when they hold its active tenure or created it (#3426).
The entries and the tenure search below both start from it, and so do the fields that name a
character by its tenure or entry: `allowed_tenure` and `blocked_tenure` of the consent lists
and `friend` of the friends list. Any other id is answered like one that does not exist
(#5692).

### Tenures (`/api/roster/tenures/`)
- `GET /api/roster/tenures/` - List tenures with search by character name, of the entries
  `listed_for` the caller (#5692)
- `GET /api/roster/tenures/mine/` - Current user's active tenures (for dropdown selection)

### Mail (`/api/roster/mail/`) — the OOC player-to-player mail surface (#2160, ADR-0226)
- `GET /api/roster/mail/` - List received mail (newest first)
- `POST /api/roster/mail/` - Send mail (validates sender_tenure ownership); fires
  `notify_mail_arrived(recipient_tenure, mail)` via `transaction.on_commit`, pushing a
  `WebsocketMessageType.MAIL_ARRIVED` payload (`mail_id`/`sender_display`/`subject` — no
  account identifiers) to the recipient's account. Fail-soft: an offline recipient's
  `account.msg` is a harmless no-op; a push failure never blocks the send.
- `POST /api/roster/mail/{id}/mark-read/` - Mark this mail read (idempotent; recipient-only,
  enforced by the scoped queryset in `get_object()`)
- `GET /api/roster/mail/unread-count/` - Count of unread, unarchived mail across the
  requester's tenures (`UnreadMailCountSerializer`)

Web-only surface: compose at `/profile/mail` or in-scene via `MessagePlayerDialog` (pre-fills
`ComposeMailForm` from the character card's "Message the player" quick action), unread badge
in the header (`UnreadMailBadge`), mark-read-on-open in `ReceivedMailList`. No telnet mail
command. An unsent letter is kept in the tab's pose draft store (`useDraftStore`) until the
server has taken it, the player empties it or signs out. While it is on its way every form that
shows it is locked (`useSendMail`), and a refused one stays. It belongs to the chosen sender,
or to the character being played until a sender is chosen; a reply is kept with the letter it
answers.

In-character letters are a different, built system (persona-addressed, delayed,
can carry coin and items): see [missives.md](missives.md).

### Applications (`/api/roster/applications/`) - staff review queue (#3265) and withdrawal (#5751)
- `GET /api/roster/applications/` - List applications; `?status=` filters by
  `ApplicationStatus` (`pending`/`approved`/`denied`/`withdrawn`), defaulting to
  pending-only when omitted (`RosterApplicationFilterSet.qs`) so the queue opens on
  what needs action
- `GET /api/roster/applications/{id}/` - Application detail (full text, `policy_review_info`)
- `POST /api/roster/applications/{id}/review/` - `{"action": "approve"|"deny",
  "review_notes"}` drives `RosterApplication.approve()`/`.deny()`
- `GET /api/roster/applications/pending-count/` - Count of pending applications, for
  the staff alert and badges (`useWaitingApplicationCount`)
- `POST /api/roster/applications/{id}/withdraw/` - The player who applied takes back a
  pending application (`RosterApplication.withdraw()`), which frees its slot (#5751). 204;
  400 with a `detail` once staff have answered it. Gated by `IsApplicant`: nobody else
  passes, staff included. The **Withdraw** button is on the pending notice of the character
  page (`ApplicationSlot`), and the full Hall tile links there

The other four routes are staff-only, gated by `CanApproveApplications`
(`PlayerData.can_approve_applications()` - staff only; #3726 removed the
trust-evaluation placeholders that used to sit beside it). Distinct from `character_creation`'s DraftApplication review: this
queue is players applying for staff-authored characters already on the Available
shelf, not new player-made characters going through CG.

A player can hold only one PENDING application per character (a partial unique constraint,
#2162), so a denied or withdrawn one does not block applying again. The create serializer
answers the two-tab race with the same `DUPLICATE_PENDING_APPLICATION` code.

### Player invites (`/api/roster/invites/`, #2483, ADR-0141)

`GameInvite` lets any signed-in player invite a friend with a message. The services are
`create_game_invite`, `resolve_invite`, `claim_game_invite` and `revoke_game_invite`
(`services/invite_services.py`; the `GMRosterInvite` of [gm.md](gm.md) is a different thing).
The only gate is `RegistrationConfig.registration_open` (#3182): while registration is closed,
create and claim refuse (403 at the API) and resolve answers nothing, so a player invite is
never a side door around the staff `AccountInvite` gate. When the invitee submits a character
application, `annotate_application` sets `DraftApplication.invited_via` and the inviter gets an
`invitee_submitted` websocket push.

Backend only: the web client has no page that creates or claims a `GameInvite`. The
`?invite=` field of the registration page is the staff `AccountInvite` token.

### Families (`/api/roster/families/`)
- `GET /api/roster/families/` - List playable families
- `GET /api/roster/families/{id}/` - Family detail
- `GET /api/roster/families/{id}/tree/` - Complete family tree with members

**Query Parameters:** `has_open_kin_slots=true` (filter families with open kin slots; renamed from `has_open_positions`, #3648)

Each family row carries `has_open_seat` (#5130): an unclaimed open seat or a pool with openings left. Character creation offers only families that have one. `GET /api/roster/families/{id}/slots/` lists those seats with each one's `head_relation` and the house head's `head_name`.

### Media (`/api/roster/media/`)

The account's own file store, which the world-builder's art dialog also reads. Every
read needs an account (#3904 item 0, #4151).

- `GET /api/roster/media/` - List user's media (staff sees all)
- `POST /api/roster/media/` - Upload image via Cloudinary, validated by `MediaUploadSerializer`
  (#3164): a 400 with a fixed message on a file over the per-file cap (`image_file`
  never reaches the service) or on quota exceeded (the service's own check);
  `multipart/form-data` request body (`image_file`, `media_type`, `title`, `description`,
  `created_by`)
- `DELETE /api/roster/media/{id}/` - Delete a file: `perform_destroy` calls
  `CloudinaryGalleryService.delete_media`, so the Cloudinary asset goes with the row
  (#4151; the stock destroy used to leave it stored)
- A face portrait's private copy (public id under `FACE_PORTRAIT_FOLDER`, `faces/`) belongs to its
  face: `MediaViewSet` never lists, fetches, deletes, attaches or makes a profile picture of it
  (#4889). Its bytes count in `media_bytes_used` like any other file
- `POST /api/roster/media/{id}/associate_tenure/` - Link media to a tenure (staff and scripts)
- `POST /api/roster/media/{id}/set_profile_picture/` - Set as account profile picture
  (`PlayerData.profile_picture`, the player's own avatar, not a character's look)

### One upload limit (`gallery_services`, #3164, #4889)

Every stored player file goes through `enforce_player_media_limits(player_data,
incoming_bytes=)`: the per-file limit and the quota, staff exempt. `upload_image` and
`copy_image` take `lock_player_media` (a `select_for_update` on the `PlayerData` row, inside
`transaction.atomic`) before the check, so two simultaneous uploads by one player run one
after the other and cannot both pass the quota. `upload_image(folder=)` stores under a given
Cloudinary folder with no player or tenure number; `copy_image(player_data, source, *, folder)`
stores a new copy of one of the player's pictures (used by face portraits, folder
`FACE_PORTRAIT_FOLDER`). Both take `freed_bytes`, the size of the old copy a replaced face
portrait deletes once the new one is stored, so a swap is judged on the total after it, inside
the lock and checks again with the size Cloudinary reports, destroying the asset
and refusing when that passes the quota. SQLite does not lock rows, so the concurrency is
proved on Postgres. Both refuse with "Cloudinary is not configured" while Cloudinary's own
configuration (`cloudinary.config().cloud_name`, set in `settings.py` from the
`CLOUDINARY_CLOUD_NAME` environment variable) has no cloud name. Until #4889 the guard read a
Django setting of that name, which only the test settings defined, so a running server with
the secrets set still refused every upload. Tests set the cloud name on Cloudinary's config
object; the test settings blank it so no test can reach a real account.

### Gallery (`/api/roster/tenure-media/`, #4151)

A character's Gallery: the current tenure's uploads plus the character's art, in order.
Reads need an account; writes need the character's current player, staff, or the
story NPC's owner (`CanManageGallery`). Every write goes through `world.roster.services.gallery`.

- `GET ?roster_entry=<id>` (required) - The pictures (`GalleryPictureSerializer`: `url`,
  `look_url` (the 4:5 crop), `title`, `caption`, `is_nsfw`, `mood`/`mood_id`, `crop`,
  `is_look`, `is_character_art`, `is_worn`, `is_hidden`, `can_delete`, `also_on`).
  Character art the current player hid is left out for everyone but that player and staff
- `POST` (multipart `roster_entry` + `images[]`) - Upload into the Gallery. A staff upload
  on a character they are not playing becomes character art, as does an NPC owner's
  upload on a story NPC they own
- `PATCH /{id}/` - `title`, `caption`, `is_nsfw`, `mood`, `crop` (`{x, y, width}` makes or
  re-frames a look; `null` makes it a plain picture), `wear`
- `DELETE /{id}/` - The one Delete: deletes the file (freeing quota) unless another
  character's gallery holds it, then only unlinks; returns `{outcome: deleted|unlinked}`.
  Players delete only their own files; character art is staff's
- `POST /reorder/` - `{roster_entry, ids}`, exactly the gallery's pictures
- `POST /{id}/hide/`, `/{id}/show/` - The current player hides or shows character art
- `GET /usage/` - The requester's storage (`media_bytes_used` of `media_quota_bytes`)

The mood picker reads `GET /api/character-sheets/mood-options/` (active `MoodOption`s).

### NPC roster (`/api/roster/npcs/`, #4418)

Staff, GMs and active Guides (`IsGMOrGuide`). Web-only authoring and borrowing tools.

- `GET /` - Listed, non-template NPCs, paginated (`NPCRosterRowSerializer`: `id`,
  `name`, `thumbnail_url`, `description`, `owner_name`, `lend_policy`, `borrow_audience`,
  `can_borrow`). Filter and `search` by name. A caller who is not a GM or Guide gets a 403
  with a plain message
- `GET /{id}/` - Detail (`NPCDetailSerializer`) for the owner, an active borrower or staff
  (anyone else 404): adds `listed_on_npc_roster`, `notes_for_player` (owner, borrower and
  staff only), `is_template`, `open_requests` (owner side), `preferences`
  (`{trait_id, trait_name, valence}`) and `regard` (`{target_type, target_id, target_name,
  value, reason}`). `PATCH` changes `listed_on_npc_roster`, `lend_policy`,
  `borrow_audience`, `notes_for_player` (owner or staff)
- `GET /templates/` - Templates the caller owns plus staff-owned ones
- `POST /{id}/borrow/` - Ask to borrow (`request_borrow`); 201 with the loan
- `GET /offers/` - Paginated scene offers waiting for the requesting Guide
  (`NPCOfferSerializer`: scene title, who offered by public player name, NPC, notes).
  Gated like the rest of the viewset
- `POST /answer/` - `{loan_id, accept}`; the owner answers a request, the borrower an offer
  (404 for a loan the caller is not part of; staff see all)
- `PUT /{id}/regard/` - `{target_type, target_id, value, reason}` author one regard row
- `PUT /{id}/preferences/` - `{preferences: [{trait, valence}]}` replace what works on the NPC
- `POST /{id}/copy-section/` - `{source_entry, section}`; the source is an NPC the caller
  owns, a staff-owned template, or any NPC listed on the roster (staff: any)
- `POST /{id}/copy-as-new/` - `{name, as_template}`; 201 `{id}`, caller is the owner; works
  on the same sources. A copy from an NPC the caller does not own leaves out its notes

Owner-only writes (`regard`, `preferences`, `copy-section`, settings `PATCH`) are scoped to
`created_by_account` (staff to all).

Related reads: `GET /api/gm/guides/` (GMs and staff, active Guides by `display_name`) and
`GET /api/npc-services/personality-traits/` (the trait picker for preferences).

---

## Permissions

| Permission Class | Used For | Rule |
|-----------------|----------|------|
| `IsOwnerOrStaff` | Media modification | `obj.player_data.account == request.user` or staff |
| `CanManageGallery` | Gallery (`/tenure-media/`) | Reads: any account. Writes: the character's current player, staff, or a story NPC's owner (`can_manage_gallery`) |
| `IsPlayerOrStaff` | Roster entry modifications | Active tenure for the entry or staff |
| `ReadOnlyOrOwner` | (no longer used by media; #4151 made media reads need an account) | Safe methods for all; write requires ownership |
| `StaffOnlyWrite` | Roster management | Safe methods for all; write requires staff |
| `IsGMOrGuide` | NPC roster (`/npcs/`, #4418) | Staff, an account with a `GMProfile`, or an active `GuideProfile` |
| `CanApproveApplications` | Application review queue (#3265) | `PlayerData.can_approve_applications()` (staff today) |

---

## Integration Points

- **PlayerData** (`evennia_extensions.PlayerData`): Extends AccountDB with `player_data` reverse relation; tenures link to PlayerData, not AccountDB directly
- **Media** (`evennia_extensions.Media`, renamed from `PlayerMedia` #2408): Actual media storage (player uploads and staff-authored art, derived by `player_data` nullability, see ADR-0146); TenureMedia bridges to character tenures. `file_size_bytes` (nullable, #3164) records the upload backend's reported size for player-uploaded rows; null for pre-#3164 rows and staff-pasted art. `PlayerData.media_quota_bytes` (default `settings.DEFAULT_PLAYER_MEDIA_QUOTA_BYTES`, per-account editable) caps the sum of a player's owned `Media.file_size_bytes`; `settings.MAX_PLAYER_MEDIA_FILE_BYTES` is the separate per-file cap. Both are enforced in `CloudinaryGalleryService.upload_image` (#3164) before the Cloudinary call: the per-file cap raises first, then the quota check against the sum of the account's existing `Media.file_size_bytes` (a null row counts as 0); `player_data.account.is_staff` skips both checks. A successful upload sets `Media.file_size_bytes` from the upload result's reported byte count, and (#4151) `Media.width`/`height` from its pixel size, which bound a look's crop. The quota sum is `media_bytes_used(player_data)`, shared by the upload check and the Gallery's storage line; it counts the uploader's files, so character art a staff member uploaded costs whoever plays the character nothing. `Media.is_nsfw` (#4151) is set by the owner: it veils the picture for anyone who is not a friend, and keeps it from ever being a look (`MediaScanService` is the hook that will also set it).
- **Gallery services** (`world.roster.services.gallery`, #4151): the only writers of a look's crop, the worn look, the gallery's order and hides. `gallery_for(entry, include_hidden=)`, `set_look`, `clear_look`, `update_picture`, `reorder_pictures`, `add_pictures`, `delete_picture` (`DeleteOutcome`), `hide_character_art`/`show_character_art`, `wear_look`, `worn_look`, `portrait_url` (query-free worn-look URL for list surfaces) and `look_url` (inserts `c_crop,x_,y_,w_,h_` after `/upload/` in the stored Cloudinary URL). Anything that takes the worn look away re-picks the next showable look, or none. Refusals are `GalleryError` subclasses carrying a `user_message`.
- **`MediaUploadSerializer`** (`world.roster.serializers.media`, #3164): validates an upload before `MediaViewSet.create` calls the service. `image_file` is required and `FileExtensionValidator`-checked against the extensions the service's content-type allowlist maps to (jpg, jpeg, png, gif, webp); `media_type` defaults to `photo`; `title`/`description` default to blank; `created_by` is an optional `Artist` id. `validate_image_file` rejects a file over `settings.MAX_PLAYER_MEDIA_FILE_BYTES` with the same fixed message the service raises ("This file is larger than the per-file limit."), so an oversized upload is rejected before the network call; staff bypass this check too, matching the service's staff bypass. The quota check stays service-only (it needs a DB aggregate). The serializer's `create()` calls `CloudinaryGalleryService.upload_image` and translates any `django.core.exceptions.ValidationError` it raises into a DRF 400 carrying the same fixed message ("This upload would exceed your media quota." for the quota case). `MediaViewSet` accepts `multipart/form-data` (and `application/x-www-form-urlencoded`, and JSON) for `create` alongside the project's JSON-only default, since `image_file` travels as a real file upload.
- **Scenes System**: Personas reference characters via ObjectDB, which have `roster_entry` for identity resolution
- **Character Creation**: `Family` and `Kinsperson` (see [kinship.md](kinship.md)) used during CG for family selection; families filtered by `origin_realm`

---

## Frontend: Selection Chrome (#3412 slice 1, ADR-0241; per-tab identity #3479, ADR-0302)

Web-only; no telnet surface (selection is a web-first state substrate, not a
command). The account column is the default; each tab's browsing identity is
the tab's own.

- **Per-tab browsing identity (#3479, ADR-0302).**
  `frontend/src/store/browsingIdentity.ts` keeps `{ entryId, tabId }` in
  `sessionStorage` (per tab by the browser's contract: a reload keeps it, a new
  tab starts empty; every read and write sits in try/catch). `gameSlice.browsingEntryId`
  mirrors it; `useBrowsingIdentity()` (`frontend/src/roster/useBrowsingIdentity.ts`)
  returns `{ entryId, entry, name }` for the ambient pages (Hall, tidings, journal,
  wardrobe, magic, missions, NPC interactions, weather), which pass `entryId` as
  `entry_id` on their reads. `useAccountQuery`'s hydration effect SEEDS the tab from
  the column only when the tab has no identity or its stored entry is no longer one
  of the account's; later refetches leave it alone, so one tab's switch never moves
  another's. `active`/`sessions` stay the live-session fields (ADR-0247's Gatefold
  redirect and every in-game component read those). Writers: the Hall picker
  (`CharactersBand`) and the end of an NPC loan (`useLoanEndFallback`) write the tab
  identity and the column without connecting; every switch of a tab that brings the
  character into the world goes through `switchTabCharacter`.
- **One function switches a tab (#5844).** `switchTabCharacter`
  (`frontend/src/store/switchTabCharacter.ts`) is called by the header avatars, the
  puppet tabs and the trade, whisper and consent notices. It writes the tab identity,
  sets it in the store, brings up or starts the session and, when the character has no
  open connection, saves the column and waits for that before it connects (login puppets
  the column, ADR-0294). A failed save still connects. A notice reads the roster and the
  sessions when it is pressed: an ended session is started again, and a character the
  player no longer has is left alone. The whisper and trade notices know a character by
  its session's name, so for a name the roster no longer lists (a rename while played)
  they only bring up the session already open under it.
- **A socket that opens by itself saves first (#5844).** The automatic reconnect (the
  wake resume included) always saves the socket's character before it opens. The game
  page's arrival (a reload) saves unless an account read in the last 10 s already names
  it. Both give up on a save after 3 s and connect. Two tabs that reconnect together can
  still cross; `isAnotherCharactersEntry` in `useGameSocket.ts` keeps the other
  character's room off the page. After a restart of the server a socket can stay listed
  under the character it first logged in as, so the guard also drops that character's
  rooms once the socket's own has arrived. Its text lines still arrive. A typed `ic`
  is not dropped: the switch line names the new character to that session alone, and
  its rooms are shown. The game
  page's Reconnect and Retry buttons go through `switchTabCharacter`, so they save too.
  Every button or notice that asks for a connection uses `useGameSocket().reconnect`, not
  `connect`: both Reconnect buttons, "Try again", the character pictures and tabs, and
  "View" and "Switch" on a notice. It also replaces a socket that is open but never entered
  (the server refused the character, or has not answered), which `connect` leaves alone.
  "Try again" replaces the socket of a character who had entered too, after saving the
  choice. After a refusal a scene's banner shows the server's own sentence.
- **A switch asks the server again (#5831).** Most query keys do not name the
  character, so `useRefetchOnCharacterSwitch` (`frontend/src/store/`, mounted by
  `AuthProvider`) marks every kept answer but `['account']` old when this tab's
  character changes, cancels the requests still out, and refetches what is on the
  screen. The first character of a fresh tab is no switch, and neither is leaving the
  world, which keeps the tab's stored character. After "Clear Active
  Character", a list that already shows something is refetched once the account
  says that none is saved, because a request with no header is answered for the
  saved one.
- **`gameSlice`** (`frontend/src/store/gameSlice.ts`) mirrors
  `PlayerData.selected_entry_id`/`selected_entry` as `active`/`activeEntryId`
  beside `browsingEntryId`. **Known wart:** the slice keys sessions by character
  *name*, not `RosterEntry` id, a pre-existing shape deliberately not refactored
  (25-surface change, out of slice scope; see the #3412 roadmap entry's
  "known seams").
- **`SelectedCharacterChip`** (`frontend/src/components/SelectedCharacterChip.tsx`)
  — docked-portrait chip in `Header`, rendered app-wide (not just inside
  `/game`) whenever a selection exists. Shows portrait + name, reuses the same
  `PersonaSwitcher` `GameTopBar` mounts in-game (re-mounted here so
  identity-switching works before entering `/game`), an "Enter the world" link,
  and a "step away" control that clears the selection via
  `useSelectCharacterMutation`. PLACEHOLDER copy throughout — final wording is
  a separate pass; see the "Taken Up" glossary entry.
- **`RequireCharacter`** (`frontend/src/components/RequireCharacter.tsx`) — route
  guard gaining a second remedy (#3412 hygiene fold-in): offers both "Browse the
  roster" and "Create a character," mirroring `WelcomePanel`'s zero-character
  card instead of offering only one path.
- **Enter-the-world auto-start** — the one deliberate selection→presence
  crossing. `SelectedCharacterChip`'s "Enter the world" link never puppets
  anything itself; `GamePage`'s own mount-path effect (`frontend/src/game/GamePage.tsx`)
  auto-starts the session on arrival when a selection exists but no session is
  live yet, keeping the selection/puppeting distinction intact even at the one
  place they meet.
- **Degradation sweep (#3412 hygiene fold-in):** loading states for tidings and
  wardrobe panels, a mute-settings link, three message-tab fixes, notification
  badge routing corrections, nine feed-kind labels, and consent-notifier gating
  — all pre-existing gaps surfaced while wiring selection-aware chrome, fixed in
  the same slice rather than filed separately (repo convention: fold in, don't
  file).

## Admin

- `RosterAdmin` - List/filter by active status and application permission
- `RosterEntryAdmin` - Autocomplete for characters; fieldsets for status, history, notes, timestamps
- `RosterTenureAdmin` - Autocomplete for entry/player_data; date hierarchy on start_date; displays `is_current` boolean
- `RosterApplicationAdmin` - Bulk approve/deny actions; autocomplete for character/player_data; date hierarchy on applied_date. No longer the only review surface: staff also review from `/staff/applications` (beside new characters' applications) via `RosterApplicationViewSet` (#3265)
- `TenureDisplaySettingsAdmin` - Grouped fieldsets for display, communication, and roleplay preferences
- `TenureMediaAdmin` - Autocomplete for tenure, roster entry (character art), media and mood; a Look fieldset for the crop
- `HiddenCharacterArtAdmin` - Autocomplete for tenure and picture
- `PlayerMailAdmin` - Search by sender/recipient character names; date hierarchy on sent_date; `is_read` boolean display
- `FamilyAdmin` - List/filter by family kind, playability, CG-created status

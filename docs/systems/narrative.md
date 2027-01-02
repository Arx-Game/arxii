# Narrative System

General-purpose IC message delivery. `NarrativeMessage` rows carry GM/staff/automated messages to characters; `NarrativeMessageDelivery` rows fan one message out to many recipients with per-recipient delivered/acknowledged state.

Used by the stories system for beat completions and episode resolutions, but not stories-specific — also available for atmosphere messages, visions, happenstance events, and any future IC-message use case.

**Source:** `src/world/narrative/`
**API Base:** `/api/narrative/`

---

## Enums

```python
from world.narrative.constants import NarrativeCategory

# TextChoices:
NarrativeCategory.STORY          # Beat completions, episode resolutions, story-driven informs
NarrativeCategory.ATMOSPHERE     # GM-authored ambient world messages
NarrativeCategory.VISIONS        # Dreams, visions, prophetic flashes
NarrativeCategory.HAPPENSTANCE   # Random incidents, unexpected arrivals
NarrativeCategory.SYSTEM         # System notifications
NarrativeCategory.COVENANT       # Covenant news
NarrativeCategory.RENOWN         # Renown, including entry lines gated on fame or deeds
NarrativeCategory.WEATHER        # Weather emits
NarrativeCategory.ABILITY        # Gained or lost techniques and capabilities, first-ever discoveries
NarrativeCategory.JUSTICE        # Justice
```

```python
from world.narrative.constants import GemitReach

# TextChoices — how wide a gemit broadcasts (#1450):
GemitReach.GAME_WIDE      # every online session (the classic gemit)
GemitReach.SPECIFIED      # members of any mix of the linked societies and/or organizations
```

---

## Models

### NarrativeMessage

A single IC message. Immutable after send. Per-recipient state lives on `NarrativeMessageDelivery`.

| Field | Type | Notes |
|-------|------|-------|
| `body` | TextField | Player-facing IC content |
| `ooc_note` | TextField | Staff/GM-only OOC context; never shown to players |
| `category` | CharField | One of `NarrativeCategory` values |
| `sender_account` | FK to `accounts.AccountDB`, nullable | Null = automated/system-sourced |
| `related_story` | FK to `stories.Story`, nullable | Optional context for stories-emitted messages |
| `related_beat_completion` | FK to `stories.BeatCompletion`, nullable | Populated when this message informs of a beat completion |
| `related_episode_resolution` | FK to `stories.EpisodeResolution`, nullable | Populated when this message informs of an episode resolution |
| `sent_at` | DateTimeField | `auto_now_add` |

### NarrativeMessageDelivery

Per-recipient delivery state. Unique per `(message, recipient_character_sheet)`.

| Field | Type | Notes |
|-------|------|-------|
| `message` | FK to `NarrativeMessage` | Cascade delete |
| `recipient_character_sheet` | FK to `character_sheets.CharacterSheet` | Cascade delete |
| `delivered_at` | DateTimeField, nullable | Set when the message was pushed to the recipient's puppeted session; null until delivered |
| `acknowledged_at` | DateTimeField, nullable | Set when the player acknowledges the message via the API |

### Gemit (#1450)

A staff/GM real-time broadcast, persisted for retroactive (reach-scoped) viewing. Does **not** fan out into `NarrativeMessageDelivery` rows — gemit is broadcast, not per-recipient. The body is **hand-authored verbatim** (colour codes and all); nothing is generated.

| Field | Type | Notes |
|-------|------|-------|
| `body` | TextField | Verbatim broadcast text |
| `reach` | CharField (`GemitReach`) | Audience scope; default `GAME_WIDE` |
| `reach_societies` | M2M to `societies.Society` | Targets when `reach=SPECIFIED` (combinable with orgs) |
| `reach_organizations` | M2M to `societies.Organization` | Targets when `reach=SPECIFIED` (combinable with societies) |
| `sender_account` | FK to `accounts.AccountDB`, nullable | Null = system-generated |
| `related_era` / `related_story` | FK, nullable | Optional context links |
| `sent_at` | DateTimeField | `auto_now_add` |

### AmbientEmit (#2988)

A periodic room-linger flavor line — plain roaming atmosphere or a room-state risk telegraph,
distinguished only by whether `gate_stat_key` is set (one model, no second mechanism). Sibling
of `AmbientEmoteLine` (entry-triggered) but fires while occupants *remain* in a room, driven by
`world.narrative.ambient_texture.roll_and_echo_ambient_texture` on the `game_clock` scheduler.
See "Ambient Room Texture" below for the full mechanism.

| Field | Type | Notes |
|-------|------|-------|
| `key` | CharField, nullable, unique | Stable identity (`<pool-slug>-<nnn>`), #2980 convention |
| `text` | TextField | The line shown. PLACEHOLDER pending the content pass |
| `weight` | PositiveIntegerField | Weighted-random selection within its scope pool |
| `cooldown_minutes` | PositiveIntegerField | Per-row re-fire throttle |
| `last_fired_at` | DateTimeField, nullable | Runtime only — never exported |
| `area` / `room_profile` | FK, nullable | Plain nullable scope (not a `DiscriminatorMixin` pair) — neither set = generic pool |
| `gate_stat_key` | CharField (`StatKey`), blank | The `world.locations` axis this row telegraphs; blank = ungated |
| `gate_min` / `gate_max` | SmallIntegerField, nullable | Single-axis threshold band |
| `in_spring`…`in_winter`, `at_dawn`…`at_night` | BooleanField | Season/phase gates, `WeatherEmit`'s exact shape |

Inherits `NaturalKeyMixin` + `CreditedContent` + `SharedMemoryModel` (mirrors `WeatherEmit`).

---

## Service Functions

### `send_narrative_message`

```python
def send_narrative_message(
    *,
    recipients: Iterable[CharacterSheet],
    body: str,
    category: str,
    sender_account: AccountDB | None = None,
    ooc_note: str = "",
    related_story: Story | None = None,
    related_beat_completion: BeatCompletion | None = None,
    related_episode_resolution: EpisodeResolution | None = None,
) -> NarrativeMessage
```

Creates a `NarrativeMessage` and one `NarrativeMessageDelivery` per recipient in a single transaction. After commit, real-time pushes the message to each recipient's puppeted session (if online) via `character.msg((text, {"type": "narrative", "category": <category>}))` with the `|R[NARRATIVE]|n` color tag. The one exception is a VISIONS message (#3779): it carries `|G[VISION]|n` instead, the treatment reserved for a god's vision (Arx 1 coloured its dream-visions green), and the web client files a `narrative` frame whose `category` is `visions` as its own `vision` feed kind rather than ambience. The type rides Evennia's tuple form, whose dict becomes the `text` frame's kwargs on the web (#3856); the earlier `msg(text, type=...)` keyword left as a separate frame the client never attached to the line, which is why the web's ambience lane could only ever be exercised by fixtures. `broadcast_gemit` types its frames `gemit` the same way; the client files both as `ambience` notes. Offline recipients' delivery rows stay queued (`delivered_at=None`) until the next login triggers `deliver_queued_messages`.

One message can fan out to many recipients (GM sends covenant message to 5 of 8 members → one message, five delivery rows).

A live push marks the delivery `delivered_at` and, after commit, sends a
`story_messages_changed` frame, on which the web client reads the messages and unread counts
again.

**Muting.** A recipient who muted the category (`set_category_mute`) or the related story gets no
live push. The delivery row is still created, so the message stays readable.

### `deliver_queued_messages`

```python
def deliver_queued_messages(character_sheet: CharacterSheet) -> int
```

Pushes all unread queued deliveries for a character and marks them `delivered_at=now`. Called from `Character.at_post_puppet` via `stories.services.login.catch_up_character_stories`. Returns the count of deliveries attempted.

### `broadcast_gemit` (#1450)

```python
def broadcast_gemit(
    *,
    body: str,
    sender_account: AccountDB,
    reach: str = GemitReach.GAME_WIDE,
    societies: Iterable[Society] | None = None,
    organizations: Iterable[Organization] | None = None,
    related_era: Era | None = None,
    related_story: Story | None = None,
) -> Gemit
```

Creates a `Gemit`, records its reach + targets, and pushes the green `|G[GEMIT]|n` broadcast. `GAME_WIDE` reaches every connected session; `SPECIFIED` reaches only sessions whose **active persona** is a member of any target society **or** organization (the two combine freely — one gemit can target a House and a Society together), resolved once via `OrganizationMembership`, then matched per session — a TEMPORARY mask holds no membership, so the disguised fall out of scope by design. Push failures are swallowed so a broadcast error never rolls back the record. Faces: telnet `gemit` (`CmdGemit`, staff `perm(Admin)`) and web `POST /api/narrative/gemits/`; the gemit history list (`GemitViewSet`) is reach-scoped so a scoped gemit never leaks to non-members (staff see all).

---

## API Endpoints

### `GET /api/narrative/my-messages/`

Paginated list of one character's deliveries, ordered by `-message__sent_at`. The character is
named by `?character_sheet=<id>` (required) and must be one the requester can act as
(`PlaysCatalogSheet`): the sheet page shows any of the player's characters, not only the one the
tab plays (ADR-5593, #5796). Missing id is a 400, another player's character a 404.

Supports further query params (via `NarrativeMessageDeliveryFilter`):
- `category` — filter by message category (one of `NarrativeCategory` values)
- `related_story` — filter by related story pk
- `acknowledged` — boolean; true to show only acknowledged deliveries, false for unacknowledged

Player payload excludes `ooc_note`, and says of the sender only `sent_by_person` (true when an
account sent it, false for the game): no account number or name, here, on `send-ooc` or on gemits
(#5833). Each delivery also carries `can_open_story`: whether the story it is about opens for the
reader as the character the request acts as (`stories_readable_by`, one query for the page; staff
read every story). The page shows "View story" only then. Staff/GM-facing rendering should use `NarrativeMessageWithOOCSerializer` in custom views.

### `POST /api/narrative/deliveries/{pk}/acknowledge/`

Marks a delivery `acknowledged_at=now` (idempotent — calling twice leaves the first timestamp unchanged).

Permission: recipient (via `IsDeliveryRecipientOrStaff`) or staff. Non-recipient accounts receive 403/404.

---

## Integration with Stories

The stories system emits narrative messages automatically at two points:

1. **BeatCompletion** — after `_evaluate_and_record_beat` (auto flip), `record_gm_marked_outcome`, or `record_aggregate_contribution` creates a BeatCompletion row, `stories.services.narrative.notify_beat_completion` fans out a `NarrativeMessage` with `category=STORY`, `related_beat_completion` populated, and `body=beat.player_resolution_text` (fallback to a minimal default).

2. **EpisodeResolution** — after `resolve_episode` commits an EpisodeResolution, `notify_episode_resolution` fans out a `NarrativeMessage` with `related_episode_resolution` populated and `body=transition.connection_summary` (fallback to `episode.summary`, then a minimal default).

Recipients resolve by story scope:
- CHARACTER → the story's owning `character_sheet`
- GROUP → `characters_seated_for` the story at `story.primary_table`: each character seated there once. A covenant's story counts only the covenant's members and those who take part in the story.
- GLOBAL → active `StoryParticipation` members' sheets

---

## Frontend (shipped)

The React surface lives in `frontend/src/narrative/`: `MessagesSection.tsx` +
`MessageRow.tsx` (the messages of the sheet's own character, "Load more" adding below; the sender
reads "GM" or "System", and "View story" links to `/stories/:id`),
`UnreadNarrativeBadge.tsx` (unread count of the character that is played, linking to her sheet at
`?section=growth#messages`, as the Hall's "Story messages" row does). `useGameSocket` refreshes the
messages, their counts and the gemits when a message or gemit arrives.
`SendGemitDialog.tsx`, and per-category muting via `CategoryMuteToggles.tsx` /
`MuteSettingsPage.tsx`. Acknowledge goes through
`/api/narrative/deliveries/{id}/acknowledge/`.

---

## Ambient room reactions (entry lines)

An `AmbientEmoteLine` is an authored line that may fire when a character arrives in a room. It is
attached to a room or to an area, and has a bystander text, an arriver text, a weight, a chance to
fire and a cooldown. Its `AmbientEmoteCondition` rows (species, resonance at least, public
distinction, fame tier, has common-knowledge deeds) are joined by one connector, AND or OR, with
no nesting. A line with no conditions always matches.

- **Conditions are matched by the trigger system, not by narrative code.** `compile_line_filter`
  turns a line's conditions into a filter, using the `Character` methods
  `has_resonance_at_least`, `has_public_distinction`, `fame_tier_at_least` and
  `has_legend_deeds`. Lines of one scope with an identical filter form one group, and each group
  gets one derived `TriggerDefinition` and `FlowDefinition` on the `MOVED` event
  (`ambient_triggers.ensure_ambient_group_trigger`). `deliver_ambient_group` then only picks one
  of the group's own lines by weight and rolls its chance. It never re-checks a condition.
- A room's own group replaces an area group with the identical filter on that room.
- The derived rows come from content, so they must be rebuilt when content changes. The grid
  import does it (`core_management.grid_import._install_ambient_triggers`); the world-builder
  authoring actions and the admin call `resync_room_ambient_triggers` or
  `resync_area_ambient_triggers`. Without a resync a new or edited line is not delivered.
- A `TriggerDefinition` with `written_by` set is not overwritten; the difference is reported.
  Orphaned definitions are never deleted.
- A line gated on fame tier or deeds is delivered under `RENOWN`, any other under `ATMOSPHERE`.
- The deeds condition counts only common-knowledge, non-secret deeds of the arriving persona,
  read through the cached `Persona.legend_murmur` handler.

## Species conditions on entry lines read the species shown (#5403)

An ambient entry line with a species condition compiles to the filter path
`character.item_data.shown_species.name` (`ambient_content.SPECIES_FILTER_PATH`): the species the
persona presents, never the character's real one, because bystanders receive the line. A compiled
filter is frozen into the room's `Trigger` row, so `ambient_triggers.resync_stale_species_triggers()`
runs at server start (`at_server_start`) and re-derives any room that still reads the old
`character.item_data.species.name` path. Distinction and resonance conditions still read the real
character, a mask included.

## Entry lines and a sneaking arrival (found under #5422)

An entry line's bystander text may use two slots that say who the arriver is: `{name}`, her
persona name, and `{deeds}`, her deeds (a deed points at who she is). They are listed once, in
`ambient_content.IDENTIFYING_SLOTS`, and `_render_body` fills them. Pronoun slots do not identify
her and are not in the set. Arrivals announce but sneaking hides who (ADR-0228, #3288), so
`_deliver_text` does not deliver a bystander line whose template uses an identifying slot while
`world.stealth.services.is_sneaking(character)` holds. The check reads the template's slots,
never the rendered text, and runs after the arrival's concealment re-roll, so a failed re-roll
(the stance is stripped) delivers the line as usual. A bystander line that uses no identifying slot
still fires for a sneaking arrival, and the arriver's own line (`arriver_body`) is unaffected.
Journey: `integration_tests/test_entry_line_sneak_journeys.py`.

A line whose slot cannot be filled is not sent at all (#5422): `_render_body` returns None for no
sheet, no persona, or `{deeds}` for a persona with no deeds, and `_deliver_text` skips that voice.
Before #5422 such a line went out with the raw `{name}` or an empty deeds gap. Any other word in
braces is refused when a line is saved: `ambient_content.entry_line_problem(text)` ("Braces are
reserved for keywords. Valid keywords: {name}, {deeds}"), run by `AmbientEmoteLine.clean()` on
both voices.

## One delivery path for entry lines

Every entry line reaches the room through `ambient_content.send_entry_text(text, character, room,
*, wait_keys)`. `text` is an `EntryText` (`world/narrative/types.py`): the bystander and arriver
bodies, the category, the wait in minutes and the start of the staff-only `ooc_note`.
`send_entry_text` fills the slots, applies the sneaking rule (`_deliver_text`), sends to the other
characters in the room and to the arriver, and, only when something was sent, starts a wait of
`text.cooldown_minutes` under each of `wait_keys` in the room's `line_cooldowns`. Two callers:

- `deliver_ambient_group(*, payload, line_ids)`: a room or area line, after its derived trigger
  matched. It skips lines waiting in this room, picks one by weight, rolls its `fire_chance` and
  sends it with `wait_keys=[ambient_emote_line_key(line.pk)]`.
- `deliver_scar_lines(character, room)`: a Mage Scar's line (next section).

## A Mage Scar's entry line (#5422)

A Mage Scar carries two text fields (`MagicalAlterationTemplate.entry_line`, what the room reads
when the bearer arrives, and `own_entry_line`, what she reads; 500 characters each,
`SCAR_ENTRY_LINE_MAX_LENGTH`). The owner ruled on PR #5505 (2026-12-11): "The scar gets two text
fields, the room's line and the bearer's line. Arrival runs them through the same delivery code
room lines use: sneaking check and the room's in-memory cooldown. The entry-line table goes back to
rooms and areas only. Scar lines lose per-line chance and conditions."

- **Validation.** `magic.services.alterations.scar_entry_line_field_problems(entry_line,
  own_entry_line)` is the one set of rules, run by `MagicalAlterationTemplate.clean()` (the admin)
  and the resolve serializer: at most 500 characters, only `{name}` and `{deeds}` in braces (the
  shared "Braces are reserved for keywords. Valid keywords: {name}, {deeds}"), and the bearer's
  line needs a room line.
- **Delivery.** `Character.at_post_move` calls `deliver_scar_lines(self, room)` through
  `run_safely`. It reads her active, unsuppressed conditions from her condition handler (cached)
  and takes each one's `magical_alteration` that has an `entry_line`. Nothing is sent unless
  another character with a sheet is in the room, or while she is waiting in the room
  (`scar_bearer_key`). Scars whose line is waiting in the room (`scar_line_key`) are skipped. The
  rest are tried in random order until one line is sent through `send_entry_text`, which starts
  both waits, `SCAR_ENTRY_LINE_WAIT_MINUTES` (60) each. So her several scars send one line per
  arrival, a shared library scar's line waits only in the room it fired in, and a line silenced by
  sneaking or an unfilled slot starts no wait and lets the next scar try. The staff-only
  `ooc_note` names the scar and the bearer's character. A scar line has no chance roll and no
  conditions.
- **Who writes it.** A player writes it while resolving a pending scar from scratch (see
  `docs/systems/magic.md`); staff write a library scar's text, or correct a reported one, as plain
  fields on the scar's admin page.

Journeys: `integration_tests/test_scar_entry_line_journeys.py`; properties:
`integration_tests/fuzz/test_scar_entry_line_properties.py`.

## Line cooldowns: how a line waits (PR #5505)

The cooldown mechanism for lines. The owner asked for it on PR #5505 (2026-12-11): "why isn't it a
dict in a room that is in memory and like records when lines fired or something and eventually
clears? Like we'll clearly need cooldown mechanics there".

- **Where.** Each room holds one `LineCooldowns` (`world/narrative/line_cooldowns.py`), reached as
  `Room.line_cooldowns` (a `cached_property` on `typeclasses.rooms.Room`). It maps a key to the
  moment its wait ends. It is never saved: a server restart, or the identity map dropping the room,
  clears it, and a line may then fire early.
- **How.** `is_waiting(key, now)` answers and forgets a wait that has ended; `start(key, now,
  minutes)` starts one (0 minutes records nothing) and forgets every ended wait.
- **Keys.** `ambient_emote_line_key(line_pk)`: a room or area entry line waits per room, for its own
  `cooldown_minutes`, so an area line waits in each room apart. `scar_line_key(scar_pk)`: a Mage
  Scar's line waits per room. `scar_bearer_key(character_pk)`: a Mage Scar's bearer waits per
  room. Another kind of line with a cooldown adds a key function there. `free_feeling_key(sheet_pk,
  mood_pk)` (kind `FREE_FEELING`, #5614) is not a wait: it records a feeling a character declared with
  no reason, for `FREE_FEELING_MINUTES`, and `Scene._forget_scene_memory` forgets the kind when the
  scene finishes. `failed_try_key(sheet_pk, kind, entry_pk)` (kind `FAILED_TRY`, #5618) records a failed
  roll about a goal or a quirk the same way, so the next try there is known to be another try.
  `waiting(kind, now)` lists a kind's live keys and `forget(key)` drops one.
- **Before.** An entry line's wait was `AmbientEmoteLine.last_fired_at`, one per row, so an area
  line waited in every room at once. It is gone (migration `0184_scar_entry_lines` drops it; play
  state, so nothing is carried). `AmbientEmit.last_fired_at` (room texture, below) is a separate
  code path and is unchanged.

## Ambient Room Texture (#2988)

Two design-tenet promises off one substrate: roaming flavor for streets/markets/taverns
(silent between poses, previously) and a room-state risk telegraph off the same
`world.locations` crime/order stats — both are `AmbientEmit` rows, distinguished only by
whether `gate_stat_key` is set. **Text only** — no NPC/encounter spawning (that's #2378's job,
consuming the same telegraphed state).

**Selection** (`world.narrative.ambient_texture.select_ambient_emit(room, *, season=None,
phase=None, now=None)`): resolves the room's most-specific **non-empty scope pool** — a
room-scoped row set shadows an area-scoped set, which shadows the generic (scope-free) pool,
mirroring the `world.locations` cascade's most-specific-wins convention without reusing its
walk (this is pool selection, not a stat/resonance axis). Within the chosen pool: filters to
rows flagged for the current IC season *and* phase (or the
ones the room's area is held in, #6056, #6267), excludes rows still in
`cooldown_minutes`, excludes rows whose `gate_stat_key` doesn't clear against
`world.locations.services.effective_value(room, stat_key=...)`, then weighted-random picks
(`world.checks.outcome_utils.select_weighted`, the same helper `deliver_ambient_group` uses).

**Driver** (`roll_and_echo_ambient_texture`, registered on the `game_clock` scheduler exactly
like `roll_and_echo_weather`): checked every tick, no-ops unless the IC time-of-day phase
transitioned since the task's last stamped run (shared guard,
`game_clock.task_registry.phase_transitioned_since_last_run` — extracted #2988 so weather and
ambient texture share the exact guard shape against their own task keys). On fire: derives the
candidate room set from **currently-connected sessions' locations** (`evennia.SESSION_HANDLER`,
deduped to distinct rooms) — never a grid-wide room scan, so per-tick cost is bounded by
online-player count, not map size. For each such room, selects and delivers one `AmbientEmit`
via `send_narrative_message` (durable, squelchable — never `message_location`, which is
ephemeral actor-driven scene text) under `NarrativeCategory.ATMOSPHERE`. Frequency variance between a sleepy alley and a bustling
market is authored per-row via `weight` + `cooldown_minutes`, not a second cron interval.

**Risk telegraph is just a gated row.** An author writes "the crowd here thins fast when
trouble starts" with `gate_stat_key=CRIME, gate_min=60` — no separate mechanism, model, or
delivery path.

**Content round-trip splits by scope** (mirrors `AmbientEmoteLine`/`WeatherEmit` exactly):
room/area-scoped rows ride the grid-import bundle (tied to concrete grid rooms); scope-free
gated-pool rows ride `content_export.py`'s natural-key round trip
(`CONTENT_MODELS` entry `narrative.ambientemit`, row-filtered via `EXPORT_FILTERS` to
`area`/`room_profile` both null). **Grid-import wiring for scoped rows is not yet built** — an
`AmbientEmit` with a room/area scope today is admin-authored only; the bundle-side install step
(mirroring `_install_ambient_triggers`'s sibling pass) is a follow-up, not a structural gap in
the model.

---

## Player Tales (#2047)

A mission run's mechanical outcome is the player's to narrate. Every participant
of a resolved, completed, or abandoned run can write a **tale** — free-text
prose describing what their character did — via `mission tale <id> <text>`
(telnet) or `POST /api/missions/journal/{id}/tale/` (web). The policy is
**permissive canonicity**:

- **Canon by default.** A player's narration of a mechanical success is
  canon unless it contradicts what the dice/mechanics established.
- **Braggadocio rule.** Elaborations exceeding the character's demonstrated
  capability are *non-canonical fabrications* — in-world braggadocio — not
  moderation cases. The character told a taller tale than the truth; the
  world reacts accordingly.
- **Never parsed for mechanics.** Tales are never read by the engine for
  mechanical effects. They are narrative flavor only (see the
  `docs/roadmap/missions.md` invariant).
- **Staff never pre-approve.** There is no content gate, no review queue.
  The policy IS the mechanism — the same precedent as `save_deed_story`.

On a legend-minting run, saving a tale seeds the author's `LegendDeedStory`
for any unstoried `LegendEntry` linked to the run's deeds (seed, never
overwrite). See ADR-0105 for the rationale and the rejected staff-curation
alternative.

# Scenes System

Roleplay session recording with persona-based identity, message logging, and real-time broadcasting.

**Source:** `src/world/scenes/`
**API Base:** `/api/scenes/`, `/api/personas/`, `/api/messages/`, `/api/reactions/`

---

## Enums (constants.py)

```python
from world.scenes.constants import (
    MessageContext,  # PUBLIC, TABLETALK, PRIVATE
    MessageMode,     # POSE, EMIT, SAY, WHISPER, OOC
)
```

---

## Models

### Scene Recording (SharedMemoryModel + models.Model)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `Scene` | Primary scene entity (SharedMemoryModel, cached) | `name`, `description`, `location` (FK `arxii.RoomProfile`, #4217 off the #2608 audit; `scene.room` is the Evennia room object for presence, broadcast and teardown work, and takes one back on assignment), `date_started`, `date_finished`, `is_active`, `is_public`, `running_beat` (FK `arxii.Beat`, nullable, SET_NULL, #3425 — the story beat this scene is currently running, written by `RunBeatAction` and cleared by `finish_scene_full`) |
| `SceneClock` | An authored countdown on the beat a scene is running (#3567) | `scene` (FK, CASCADE - where it was opened), `beat` (FK `arxii.Beat`, CASCADE - the key: a staged battle's private scene runs the same beat and reads the same clock), `size`/`filled` (PositiveSmallIntegerField), `created_at`, `closed_at` (nullable), `closed_reason` (`SceneClockClosedReason`: FILLED/COMPLETED/SCENE_ENDED). `UniqueConstraint` on `beat` where `closed_at__isnull=True` - one open clock per beat. Play state: resettable |
| `SceneParticipation` | Links accounts to scenes with roles | `scene` (FK), `account` (FK AccountDB), `is_gm`, `is_owner`, `joined_at`, `left_at` |
| `Persona` | A face the character shows the world | `character_sheet` (FK), `name`, `persona_type`, `is_fake_name`, `description` (#4033: a mask's own prose, read only by `look` and the sheet through `mask_description`, empty for PRIMARY), `thumbnail` (FK Media) and `thumbnail_url` (the text copy poses read; both set together by `sync_persona_portrait`), `profile` (FK, the Guise Sheet) |
| `FacePlaceholderConfig` (#4889) | The one picture a face with no portrait shows. A pk=1 singleton staff set in the admin (`get_face_placeholder_config()`); until they choose one the built-in grey silhouette shows | `placeholder` (FK `Media`, `SET_NULL`, staff-authored art only), `updated_at`, `updated_by` |
| `DistinctionPersonaGrant` (#4856, slice 6 of #4813) | A card's second face: worn (Presumed Dead) opens character creation's Officially dead door, which shows to no other draft; not worn (Shady Alter Ego) a second ESTABLISHED face minted unworn from `draft_data.alter_ego`. Written once by creation's finalize through `create_persona` | `distinction` (O2O `Distinction`, `related_name="persona_grant"`), `worn` |
| `SceneCheckModifier` | A scene's surroundings bonus or penalty to one check type, gathered by `collect_check_modifiers(scene=...)` as SCENE | `scene` (FK), `check_type` (FK), `modifier_value` (flat), `modifier_level` + `modifier_size` (#4638: both set reads the check value table at that level; both blank keeps the flat value; Paramount refused). One row per (scene, check type). Play state: resettable |

### Messages

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `SceneMessage` | A message sent during a scene | `scene` (FK), `persona` (FK), `content`, `context` (TextChoices), `mode` (TextChoices), `receivers` (M2M Persona), `timestamp`, `sequence_number` |
| `SceneMessageSupplementalData` | Extra metadata for messages (1:1) | `message` (OneToOne, primary_key), `data` (JSONField) |
| `SceneMessageReaction` | Emoji reaction to a message | `message` (FK), `account` (FK AccountDB), `emoji` |
| `ReactionEmoji` | Staff-editable reaction-emoji catalog (#1699); nonzero valence also fires an ambient relationship bump at the pose's author | `emoji` (unique), `valence` (`ReactionValence` +1/0/−1), `is_active`, `sort_order` |

---

## Key Methods

### Scene

```python
from world.scenes.models import Scene

# Check if scene is finished
scene.is_finished  # property: date_finished is not None

# Check ownership
scene.is_owner(account)  # True if account has is_owner participation

# Finish a scene (sets date_finished, is_active=False)
scene.finish_scene()

# Cached participations (avoids repeated queries)
scene.participations_cached  # list of SceneParticipation with select_related("account")
```

### Read-Visibility Surface (canonical)

These are the **single source of truth** for scene read-access. All read gates in the
codebase consume one of these two forms — never inline the logic elsewhere.

```python
from world.scenes.models import Scene

# Queryset form — use in get_queryset() / filter() chains
Scene.objects.viewable_by(account)
# staff        → all scenes
# authenticated non-staff → public OR participant
# anonymous / None → public only

# Predicate form — use for per-instance object-permission checks
scene.is_viewable_by(account)
# Same semantics; reads participations_cached (zero queries when the scene
# is already in the identity map — same approach as is_gm / is_owner).
```

**Interaction** read-access has its own canonical queryset surface (the pose-level tiers:
room-heard public, pinned party, present/participated scenes, GM-of-scene; very-private
excluded except for the party themselves):

```python
from world.scenes.models import Interaction

# Single source of truth for interaction read-visibility. A player's read goes through
# `readable_by`, which is `visible_to` plus the viewer's blocks (#3751). Preserves any
# prefetches on the chain. Callers pass the account's CURRENT persona ids (empty for
# anonymous) and an optional `since` bound.
Interaction.objects.readable_by(account, persona_ids=persona_ids, since=since)
```

**Consumers:**
- `SceneViewSet.get_queryset()` calls `Scene.objects.viewable_by(request.user)` for the
  `list` action (`src/world/scenes/views.py`); retrieve is gated separately via the
  object-permission path below.
- `ReadOnlyOrSceneParticipant.has_object_permission()` calls `scene.is_viewable_by()`
  to gate read access on the scene detail / retrieve (`src/world/scenes/permissions.py`).
- `CombatEncounterViewSet._filter_readable()` calls `Scene.objects.viewable_by(user)`
  as the sole encounter read-gate: staff bypass OR `scene__in=Scene.objects.viewable_by(user)`.
  The participant union is gone — every encounter carries a required scene, so scene
  visibility subsumes participant membership (`src/world/combat/views.py`).
- `InteractionViewSet.get_queryset()` calls `Interaction.objects.readable_by(...)`
  (`src/world/scenes/interaction_views.py`).
- `SceneViewSet.highlight_reel()` calls `Interaction.objects.readable_by(...)` so the reel
  can never surface a pose the viewer cannot see — not even as a sealed slot (#1241).

### `InteractionVisibility` tiers

`Interaction.visibility` (`world.scenes.constants.InteractionVisibility`) is a per-row
privacy override that can only escalate, never reduce. Three tiers, three enforcement
surfaces per tier: `InteractionQuerySet.visible_to` and `readable_by` (queryset reads — the scene
log, search, context and the REST detail, which has no object permission of its own since #3751),
and `can_view_interaction` (`world/scenes/interaction_services.py` — the IC
scene-reaction witness gate, "did this persona actually perceive the event").

| Tier | Admits | Enforcement notes |
|------|--------|--------------------|
| `DEFAULT` | Room-heard: everyone who could plausibly witness the pose (subject to the usual scene/room read rules) | Baseline — no receiver-row restriction. |
| `PERCEIVED_ONLY` (#2710, ADR-0170) | Writer + `InteractionReceiver` rows (the personas who actually perceived the event), plus staff, plus — **on the scene-log read only** — a non-staff GM of that scene | `visible_to`'s `gm_visible` branch admits a non-staff GM, and the REST list, search, context and detail all share it. `can_view_interaction` (the reaction-witness gate) admits **staff only** for this tier, so a non-staff GM is still refused there, same as `VERY_PRIVATE`. |
| `VERY_PRIVATE` | Writer + `InteractionReceiver` rows only | No exception on any of the three surfaces — not even staff. The strictest tier; deliberately not interchangeable with `PERCEIVED_ONLY`. |

`PERCEIVED_ONLY` was introduced for concealed spellcasting (`world.magic.services
.cast_observation.resolve_cast_audience`, see `docs/systems/magic.md`) but the tier
itself is a general scenes primitive, not magic-specific — any future feature needing
"only the characters who actually perceived this" can reuse it directly.

A favorite belongs to one character: the one the request acts as (`acting_persona`,
#5593). The list, the toggle and `is_favorited` in the feed all read that character.

**Not perception-gated:** favoriting (`InteractionFavoriteViewSet`) and emoji-reacting
(`InteractionReactionViewSet`) to an interaction — the OOC reader-appreciation layer
from #1341 — are a private bookmark and an account-keyed emoji reaction, not a claim of
in-character presence. Being able to react to a scene your character wasn't present for
is intentional product behavior. Only `react_to_window` (the IC reaction-window system,
`world/scenes/reaction_services.py`) is perception-gated. Both still need a line the account may
read (#5695, #5741). `InteractionQuerySet.markable_by` is the check. On the website
`ReadableInteractionField` (`interaction_serializers.py`) asks it, and answers a line it refuses and
a missing one with the same words, "You can't react to that line or favorite it." On telnet the
numbered pose list (`visible_poses_of_faces`, `world/magic/services/gain.py`) asks it, so `endorse
poses`, `endorse pose` and every `react` verb reach only lines the player may read. A number keeps
counting the lines left out. A pick already made keeps its number (`pose_number_in_scene`), so
`endorse accept`, `endorse decline` and `endorse withdraw` still find it after the pose is hidden.
An endorsement sent by the website asks `create_pose_endorsement`, which has its own rule: the
endorser took part in the scene. A whisper also needs a receiver row there, so a GM or staff member
does not list other people's whispers. `markable_by` is `visible_to` and not `readable_by`, because
a player who has been blocked must not learn of the block from a refusal (#2996).

### The actor in the line (#3858, ADR-0299)

A pose or a say reads as a whole sentence with its actor in it on every protocol:
`Apostate is testing`, `Apostate says, "Test"`. On the web that sentence is the
whole line (#4128, ADR-4128): no header row, the avatar an indent, the time on
hover. `world/scenes/line_rendering.render_line` is the one formatter: a pose opens
with the name (semipose glue for `'s`/`,`; a pose that already opens with the name of
the face worn is left alone; so is one that opens with its first name alone
(`Persona.first_name`), unless another capitalized word follows, as in "Lord Harth bows."
from Lord Varro; a mask, another form and a companion have no first name, because "Grey
Wolf" opens with an ordinary word; a reader of the web history who knows the face by other
words reads those in its place), say/whisper/mutter/shout quote the text after their verb and name
the language, emit/action/outcome pass through. Two lead-ins (#4128): a whisper
whose text opens with `:` is the emote form, `Quietly, Nyx leans in`, and anything
said or posed at a place opens with the place, `At the long table, Bram deals`
(`place_name`). It runs at display time only; `Interaction.content` stays what was
typed, and threading, muting, comprehension and search keep reading it.

- **Web, live:** `InteractionPayload.line`, built by `_build_interaction_payload`
  from the display name (the attributed companion's, else the persona's) and rebuilt
  per object by `_send_to_objects` when a comprehension renderer rewrites the content,
  so a garbled listener reads a garbled sentence.
- **Web, REST:** `InteractionListSerializer.line` (`get_line`), from the per-viewer
  name `get_persona` resolves (#1109) and the per-viewer content `get_content`
  produces (a muted row stays blank). Telnet has no row to blank, so a reader who IC-muted the
  writer is sent no line at all (`message_location`, `mute_services.listeners_told_nothing_by`).
- **Telnet:** `broadcast_pose` (`src/actions/definitions/communication.py`) sends a pose for
  both `PoseAction` and the web's `submit-pose` (#5759). It broadcasts `render_line("{caller}",
  POSE, text, place_name=..., actor_name=<persona name>)` through `message_location`, whose
  mapping resolves `{caller}` per looker; `actor_name` is what the already-named
  check reads, since the placeholder can never match typed text. Whisper, mutter
  and the companion emote use the formatter too. Every typed word goes in through
  `as_written` (`src/core/message_text.py`, #5759), so a brace, a dollar sign or a backslash
  is shown as typed and never read as a marker. In a line the game writes itself, a brace
  that names no key of its `mapping` stays as text (`fill_template`). Say keeps `$You() $conj(say)`
  (the speaker's second-person echo, #2993 M2).
- **Readers:** `ActorLine` (`frontend/src/scenes/components/ActorLine.tsx`) renders
  `line ?? content` as the body in `PoseUnit` and `ExplorationReader`, setting the
  actor's name, or the first name alone, semibold when the line opens with it, after any lead-in;
  `ThreadedNarrativeReader`'s thread excerpts read the line. The per-pose collapse
  is gone (#4128): the fold (`FeedBlockFrame`) is the one way a line shrinks.

### The viewer of a mask is the character you are on (#4413, ADR-4413-A)

The per-viewer name (`world/scenes/persona_display.py`: `build_persona_display_map`,
`resolve_display_for_viewer`, `identity_revealed_to_viewer`) is resolved for ONE sheet, the
character doing the looking, never the account's set of characters. "Your own face" means a
persona on that sheet; a discovery (`PersonaDiscovery.discovered_by`) counts only when it is
that sheet's. Sight (#4396) no longer reveals a face here (#5337): it eases that sheet's
identification check. A player on
Hobb meets as a stranger the mask Maud unmasked, a reminder that Hobb does not know. Staff
stay universal discoverers (#1279). Callers hand the resolvers the viewer: `obj.character_sheet`
for a puppet or an actor (`look`, the room listing, give and use-item menus, telnet boards and
`gm prompts`), and the sheet of the request's acting persona (`ActingPersonaMixin`, #5593) for a web read
(the feed's serializer context `viewer_sheet`, the sheet API, board posts, the GM prompt
queue), which is the tab's character, or with no tab identity the account's durable
selection, kept in step with the puppet by login and
`@ic` (`Account.puppet_character_in_session`) and read off `Account.cached_selected_entry`
(one query per account per process, so the feed's cold budget is one higher and its warm
floor unchanged). The sheet API asks only when a mask or a tie needs the viewer. A request
that plays nobody reads as a stranger, never as an account-wide aggregate. The feed context's `viewer_sheet_ids` (the
account's sheets) stays for the OOC reads: language comprehension, a private pose's content
to its own writer, a dramatic-moment tag on one's own sheet. Where none of
those sheets has a line in the scene, language comprehension reads with `viewer_sheet`, and only
in a public scene or outside one (see `species.md`).

**The short description's noun is the gender the face presents (#5403).** `compose_sdesc`
reads it through `forms.services.appearance.face_kinds`, so a mask or kit that claims no
gender reads "a person wearing ...", whatever the character's own gender is. A mask's name gets
"a" or "an", and a name that begins with "the" keeps it and gets no other article.

**`page` answers from what the sender can see.** The sender always reads their own line back.
When the person does not seem to be online, a second line says so: "X does not seem to be online.
This may not reach them." That is so while no session plays the character
(`roster.services.presence.session_count`), while they are concealed from the sender
(`is_concealed` and not `can_perceive`), while they wear a face that the sender has not traced to
them, and in quiet mode. The page still reaches somebody who is concealed or masked. The answer
never depends on whether a block, a mute or quiet mode held the page back, so a page tells nobody
of any of the three, nor that somebody hidden is here.

### Watching a transformation (#5403, ADR-5403-D)

When an alternate self is assumed or reverted and the face changes
(`world.forms.services.assume_alternate_self`, `_revert`, and the Audere swap, which counts as
one change), each conscious character in the room who can perceive the character before and
after (`can_act`, `conditions.services.can_perceive`) gets a `PersonaDiscovery` linking the
face before to the face after, through `record_persona_discovery`. A watcher who already had a
face linked to the one before is linked to the new face too. Ties, Rally and every other
reader of `faces_known_as` then count toward the new face for that watcher. Someone who
arrives later learns nothing. A mask or a disguise kit writes no discovery. A link between two
faces that are not the character's own tells the watcher they are one figure, not who: only
links that reach the PRIMARY face clear a viewer (`identity_revealed_to_viewer`).

### Looking at a character, and what a cast tells a sight (#5403)

`look` and `glance` (`actions/definitions/perception.py`) answer a persona id only for the
persona the target wears now, unless the viewer is that character, is staff, or holds a
`PersonaDiscovery` linking the two. Every target the viewer cannot see gets one refusal that
never names it. What each shows is in
[appearance_and_identity.md](appearance_and_identity.md) §"The single render composition".

A cast line carries no perk text. After the cast commits, `perk_casts.tell_perk_sights_of_cast`
sends a private line to each onlooker who can attribute the cast and whose magical sight reads
perks. An overt cast reaches the room, and a concealed cast only the audience that can
attribute it. A viewer who blocked or IC-muted the persona, or whom it blocked, is not told
(`mute_services.account_ids_hiding_ic_rows`).

The look window's Report link names the face by id: `PlayerReportCreate` takes
`reported_persona` as an alternative to `reported_persona_name`, since the name a viewer reads
may be a description that no name lookup resolves.

### Companion pose attribution (#3294)

`Interaction.attributed_companion` — nullable FK -> `companions.Companion`
(`on_delete=SET_NULL`, migration `0163_interaction_attributed_companion`,
added post-partition like `language`/`fury_committed` — see
`tools/check_partition_sql_drift.py`'s `POST_PARTITION_COLUMNS`). Set by
`create_interaction`/`record_interaction`'s `attributed_companion` kwarg when
an owner poses *as* their bonded companion (`actions.definitions.companions
.CompanionEmoteAction`, see `docs/systems/companions.md`).

**Purely cosmetic.** `Interaction.persona` is unconditionally the writer's own
worn face — exactly the same resolution every other pose uses
(`active_persona_for_sheet`) — so block/mute/consent/moderation, and every
existing read-visibility surface above, key on `persona` precisely as they do
for a normal pose. `attributed_companion` only changes rendering: the
serializer (`InteractionListSerializer.get_attributed_companion`) exposes
`{id, name}` alongside the already-per-viewer-resolved `persona` field, and
the frontend (`PoseUnit.tsx`) shows the companion as the visible actor with
an owner tell built from that same resolved `persona.name` — never a second
identity-resolution path, so a masked owner's companion pose still shows the
mask, never the real name.

### SceneMessage

```python
from world.scenes.models import SceneMessage

# Auto-assigns sequence_number on save using MAX aggregate
message = SceneMessage(scene=scene, persona=persona, content="text")
message.save()  # sequence_number auto-set
```

### SceneMessageReaction

```python
from world.scenes.models import SceneMessageReaction

# Reactions use unique_together on (message, account, emoji)
# Toggle behavior implemented in the viewset's create method
```

### Services

```python
from world.scenes.services import broadcast_scene_message

# Tells the characters in the scene's room, each on the pages that play them, an NPC that
# somebody is playing included. The player's other characters are not told (#5774). A GM or
# staff member who takes part in the scene or plays somebody in the room is also told on a
# page that plays nobody, or a GM or staff character whose own room has no scene.
# Caches active_scene on the room object for performance
broadcast_scene_message(scene, "start")   # Sets location.active_scene = scene
broadcast_scene_message(scene, "update")  # Sends update payload
broadcast_scene_message(scene, "end")     # Sets location.active_scene = None
```

```python
from world.scenes.place_services import leave_places_elsewhere

# Give up a character's seats, under any of their faces, in rooms they are not in (#5774).
# Called by Character.settle_into_room, the one step every change of room shares, so a caller
# never clears a seat itself. The seats are kept on the sheet (cached_place_seats).
leave_places_elsewhere(character)

# Logging out keeps the seat, because the character comes back to the same room. What is said
# at the table meanwhile is not theirs: Place.listeners is the seats whose character stands in
# the place's room, and only they receive or can be addressed there. A change of face keeps the
# seat too: set_active_persona calls carry_seat_to_face.
```

```python
from world.scenes.place_services import ensure_scene_for_location

# Find or create the active scene for a room.  If an active scene already
# exists the caller's privacy_mode is ignored and the existing scene is
# returned unchanged.  When a new scene is created, privacy_mode is derived
# from the room when omitted — PUBLIC if the room is publicly listed, else
# PRIVATE.  Used by combat encounter-start to guarantee every encounter
# carries a scene.
scene = ensure_scene_for_location(room, privacy_mode=ScenePrivacyMode.PRIVATE)
```

### Scene Privacy ↔ Room-Publicness Invariant (#1287)

**The rule (one-directional):** a `Scene` whose `location` is a publicly-listed
room **must** have `privacy_mode == PUBLIC`. Hosting a PRIVATE or EPHEMERAL scene
in a space anyone can enter would allow RP-leak. The constraint is one-directional:
scenes in non-public rooms, scenes with no location, and scenes in rooms that lack
a `RoomProfile` are completely unconstrained.

**Publicness test:** a room is "publicly listed" when
`room.room_profile.is_public` is `True`. A missing `RoomProfile` is treated as
not-public (fail-closed), so unconfigured rooms impose no constraint.

**EPHEMERAL is stricter than PRIVATE.** Both PRIVATE and EPHEMERAL are forbidden
in publicly-listed rooms; the rule blocks anything that is not PUBLIC.

**Two enforcement points:**

1. `ensure_scene_for_location(room)` (`place_services.py`) — when `privacy_mode`
   is omitted, the default is derived from the room: `PUBLIC` if
   `room_is_publicly_listed(room)`, else `PRIVATE`. This is the creation
   chokepoint; callers that pass an explicit mode get no derivation, but the
   `Scene.save()` guard (below) will still fire if the mode violates the invariant.

2. `Scene._validate_privacy_against_room()` wired into both `Scene.save()` and
   `Scene.clean()` — raises `ValidationError({"privacy_mode": "..."})` when a
   non-PUBLIC scene has a publicly-listed-room `location`. Every ORM `save()`
   call, including serializer `.save()`, hits this guard.

**Shared helper:**

```python
from evennia_extensions.models import room_is_publicly_listed

room_is_publicly_listed(room) -> bool
# Returns room.room_profile.is_public, or False when the RoomProfile is absent.
# Single source of truth consumed by Scene validation and ensure_scene_for_location.
```

**Sceneless-interaction reconciliation:** the invariant governs scenes that
*exist*. Combat no longer creates null-scene encounters (every encounter now
carries a required scene). However, non-scene interactions legitimately remain
sceneless — the `scene__isnull=True` branch in `Interaction.objects.visible_to`
(`world/scenes/managers.py`) treats them as public-visible and this is intentional,
unchanged behaviour.

**Deleting a scene (#5741):** a line outlives its scene and a line in no scene is public, so a scene
that is not public and holds lines is not deleted. `SceneQuerySet.holding_private_lines` is the rule.
`Scene.delete` and `SceneQuerySet.delete` raise `SceneHoldsLinesError` (`world/scenes/exceptions.py`),
the API answers 409 with its `user_message`, and `SceneAdmin.get_deleted_objects` shows the same line on
the delete page and for the bulk action. One such scene in a bulk delete stops all of it. The admin page
of a line shows its scene read-only while that scene is not public. Cutting a pre-scene line back out
(`truncate_precaptured`) is not affected: that line returns to what it was before the scene.

**Events obey the invariant:** The rule is enforced at config time (create/edit)
and at start time. `Event.is_public` is *calendar visibility* (a different axis
from `RoomProfile.is_public`, which governs room listing).

*Config time:* `Event.clean()` (wired into the admin ModelForm) and
`_EventScheduleMixin.validate()` (shared by `EventCreateSerializer` and
`EventUpdateSerializer`) both reject a private event (`is_public=False`) whose
`location.is_public` is `True`. This means a GM cannot save or submit a private
event for a publicly-listed room — they hit the error at create or edit, not at
start.

*Start time:* `start_event` (`world/events/services.py`) enforces the rule again
as the events chokepoint. When `start_event` derives `privacy_mode` as PRIVATE
(i.e. the event is not public on the calendar), it checks `event.location.is_public`;
if the room is publicly listed, it raises `EventError.PRIVATE_IN_PUBLIC_ROOM` before
the `Scene` is created. The `Scene.save()` guard remains the final backstop for any
path that bypasses both chokepoints.

**Who may hold an event in a room (#5034):** anyone may hold one in a publicly listed
room. In any other room the primary host needs TENANT standing or better, or the acting
account is staff or the GM who owns the story area or scene room (`may_hold_event_in`).
`create_event` and `start_event` both ask, because standing can end in between. When a GM
schedules a session, the host's own tenancy counts only if the GM plays the host. The host
may start that session in a room that is the story GM's.
`start_event` also refuses (`EventError.SCENE_ALREADY_ACTIVE`) while any scene is active
in the room, public or not: a room has one scene at a time, as with Start Scene, and the
event needs a scene of its own, which completing the event finishes.

**Who owns an event's scene (#5795):** in the transaction that creates it, `start_event`
makes every present character's account a co-owner and flags present table GMs, with the
functions `StartSceneAction` uses. A host elsewhere gets no `SceneParticipation` row, because
the weekly random scene and death kudos read one as having shared the scene. Such a host
finishes the scene by completing the event.

**Which character an event request acts as (#5795):** creating one uses the character the
tab plays (`ActingPersonaMixin`), with the face they wear. Hosting and being invited count
every face of the account's characters (`Account.cached_persona_ids`,
`is_event_host`). An answer to an invitation is given by the character it names, under
whichever face (`respond_to_invitation` compares character sheets).

**Invitations (#5795):** `invited_by` is always recorded: the `by=` face, which must be one
of the sender's own (staff may name any), else the sender's own host face, else (a staff
sender) the primary host. Only the invitee is told who asked (`invited_by_name`). An invitee who blocked
that sender's player, or muted that face, gets no notice and does not see the invitation or a private
event through it (`invitations_not_hidden`, `invited_event_ids`); the sender is not told.
`GET /api/events/invitations/?answerable=true` lists the pending invitations the account
can answer now, which the Hall shows. `viewer_character_id` is filled only on the viewer's
own invitations. The typed `event` list holds scheduled and active events, soonest first,
and the viewer's own drafts.

**Out of scope:**

- No retroactive re-derivation: if a room's `is_public` flag flips *after* a scene
  has been created, existing scenes are not automatically updated. The guard fires
  only at `save()` / `clean()` time on the `Scene` instance itself.
- `bulk_create` bypasses `save()` and therefore bypasses the guard. Do not use
  `Scene.objects.bulk_create` to create scenes without manually enforcing the
  invariant.

```python
from world.scenes.interaction_services import ensure_scene_participation

# Create a SceneParticipation for the character's account in the scene if one
# does not already exist.  Public API — callable by any system that must record
# a character as a first-class scene participant.  Combat calls this from
# _create_participant so every fighter is a recorded scene participant, and a
# standalone cast made in the scene's room calls it for its caster (#3771).
ensure_scene_participation(scene, character)
```

---

## A repeat say and a repeat step read nothing (#5557)

The owner's rule for a look (`docs/systems/forms.md`, "A repeat look reads nothing") holds for
speaking and walking too. The first `say` in a room and the first step through an exit may read
the database, and so may the first one after a write. A second `say` runs only the insert of its
line and the savepoints around it. A second step runs only the update of the walker's location
and its savepoint. Every read on either path is a cached list, and each list's writers clear it.

**Say.**

- `create_interaction` gives the new row empty child lists (`Interaction.start_without_children`),
  because no reaction, endorsement, reaction window, resonance reach, dramatic-moment tag or act
  mark can point at a row that did not exist a moment ago. A child saved later clears its list.
- The audience's hearing is worked out from sheets the room's objects already hold
  (`listener_sheets`, then `speech_bands`), and the writer's account is read off the character
  (`Character.active_account`).

**Step.** A list lives on the row a step already holds, and the child model names it in
`parent_cached_rows` (`PopsParentRowsMixin`), so a save, a delete or an `update_with_reason`
clears it:

- On the walker's `CharacterSheet`: `cached_carried_bodies`, `cached_primum_conjurings`,
  `cached_primum_sightings` and `cached_character_gifts`. The walker's conditions come from the
  object's `conditions` handler, and `PrimumStep` and `ConditionTemplate` are read whole through
  `cached_all()`.
- On the room's `RoomProfile` and on each `Area` above it (`world/locations/row_lists.py`):
  `cached_location_overrides`, `cached_location_modifiers`, `cached_location_ownerships` and
  `cached_location_tenancies`. The area chain is `containing_areas(area)`, a walk up the parents
  that are already in memory. A tenancy that runs out by the clock is checked again on each read.
- On the room's `RoomProfile` (`world/room_features/row_lists.py`):
  `cached_room_feature_instances`, `cached_ward_details`, `cached_alarm_details`,
  `cached_armed_traps`, `cached_clue_triggers`, `cached_decorations`, `cached_expulsion_bars`,
  `cached_npc_assignments`, `cached_functionaries`, `cached_instance_data` and
  `cached_active_speaker_queues`.
- On the exit: `cached_challenge_instances`, the active challenges standing at it.
  `blocking_exit_challenges` reads it. The loader leaves an ended challenge out, because
  sudden harm and a plummet end one with a raw update that leaves the row in memory marked
  active.
- On the walker's `Persona`: `cached_organization_memberships`, `cached_heat_rows` and
  `cached_exile_decrees`. An exile decree that ends by the clock is checked on each read.
- The room's active scene is `get_active_scene(room)`, which the room keeps and any `Scene` save
  clears. A kept scene that a queryset delete removed has no pk, and the room reads its scene
  again. `maybe_finish_empty_scene` reads the scene there. When the room has an active scene,
  that function still asks the database whether a combat encounter is attached.
- The walker's sun tier reads each held distinction's `cached_tags`. Every writer of a
  distinction's tags drops that list (`Distinction.drop_cached_tags`): `add_tag` for the
  seeds, the admin's `save_related` and the Distinction Builder's save.

A list is only as fresh as the rows in it. A raw `update_with_reason` changes the table and
never the row in memory, so a writer whose column a reader checks in Python either saves each
row (`set_primary_home` clears the old home this way) or copies the new values onto the rows
in memory (`heat_decay_tick`).

One read stays as it was. A room with an armed trap still reads who has detected it, one
query for all of that room's traps, because `Trap.detected_by` is a many-to-many with no model
of its own. A room with no armed trap asks nothing.

The journeys are `integration_tests/test_repeat_reads_journeys.py` (the two rules) and its
siblings `test_repeat_reads_sheet_journeys.py`, `test_repeat_reads_location_journeys.py`,
`test_repeat_reads_room_journeys.py` and `test_repeat_reads_scene_journeys.py`. Each sibling
test walks the loop first, makes one write through a real service or model, and shows that the
next read sees it.

## Nobody watches a scene unannounced (#5534, ADR-5534)

The scene badge "an unseen observer is present" (`has_unseen_observer` on the room-state
scene payload) and the scene page's `SceneDetailSerializer.has_unseen_presence` are both read
from the scene's room through `world.conditions.services.has_unseen_presence`, so they follow
whoever is hidden there now and clear when they leave. Both are per viewer: the room-state
badge uses the recipient's character, the scene page the requesting account's character in
the room (none: an account that has detected nobody), so a hider is never shown his own badge. A finished scene reports False. The
scene page shows the same nameless "Unseen presence" row as the room panel, preferring the
live room state when the viewer's character stands in the scene's room. Public-scene reads
over the API and staff or GM reads are not watching (owner ruling, 2026-12-14) and announce
nothing.

## Scene level (#5405, ADR-5405)

A check with no target is measured from the scene's level. `Scene.level` is a nullable column
(1 to 30) for a one-off scene. `world/scenes/level_services.py` answers it: `scene_level(scene)`
is `Scene.level`, else the running beat's `target_level`, else 1; `scene_for_character(character)`
finds the scene of the character's active fight, else battle, else room.

- **Who sets it:** the scene's GM (owner or not) and staff, through
  `PATCH /api/scenes/{id}/` with `level`. `IsSceneOwnerOrStaffOrGMSettingLevel`
  (`world/scenes/permissions.py`) lets a GM who is not the owner send a change that holds `level`
  and nothing else. The serializer refuses a viewer with no GM rank and a level above the GM's
  rank limit (`check_level_refusal`).
- **What the web reads:** the scene detail carries `level`, `beat_level` and
  `viewer_can_set_level`; a viewer who may not set the level reads no number. The scene header's
  edit form shows a "Level" field. While the running beat has a level, a blank field shows it as a
  grey number and uses it; a typed level replaces it until the field is cleared.

---

## Scene Action Requests

Social actions within a scene require OOC consent. The `SceneActionRequest` model
owns the full lifecycle (dispatch → consent → resolution → result recording) for
**primary-target** requests; `SceneActionTarget` rows extend the same request to
**additional targets**, each with its own independent consent and result.

**Source:** `src/world/scenes/action_models.py`, `action_services.py`,
`action_views.py`, `action_serializers.py`, `action_filters.py`

### Effort / Difficulty split

- **Initiator declares effort** at dispatch via `effort_level` (`EffortLevel` TextChoices,
  default `"medium"`). This is forwarded from `create_action_request` → stored on
  `SceneActionRequest.effort_level`. At resolution `_resolve_action_against_persona`
  passes it to `perform_check`, which adds `effort_check_modifier` (see `fatigue.md`), then
  charges the initiator social fatigue via `apply_fatigue`. This applies on **both**
  the plain and the technique-enhanced (`_resolve_enhanced_action` → `use_technique`)
  branches (#1293): effort is a check-roll modifier, orthogonal to the technique's
  anima/intensity/fury levers (which scale cast power).
- **Initiator says what the roll is about** (#5381): `tag_goal_id`, `tag_quirk_id` and
  `spend_reverie` on the create request (and on the cast request). `create_action_request`
  keeps them with the request in a `StoredCheckContext` (`world.quirks`), and
  `_resolve_action_against_persona` opens it as the roll happens, on the plain and the
  technique-enhanced branch, and settles it against the result line. The reverie and the
  goal's bonus are taken at the roll, never at the declaration; a refused request takes
  nothing. One request is one tagged check, on its first roll. `resolved_difficulty`
  stays what the target chose: the tag's difficulty step is added only to the roll. See
  `docs/systems/quirks.md`, "The check context".
- **Taunt (#5328).** `taunt` is a social template action (`TauntAction`, template `Taunt`, consent
  group `taunt`) that is also the fight's declared taunt. In a scene it is an ordinary request; the
  `taunt` resolver (`world/scenes/taunt_resolver.py`, registered through `register_resolver`)
  lays the designated Taunted on the target at the taunter's success level once the roll
  lands, for a player character's answer and for an NPC resolved at once. See
  [combat.md](combat.md#social-maneuvers).
- **The scene reads that she is trying it** (#5381, owner rulings 2026-12-05 and
  2026-12-06, ADR-5381-M). While a request waits for its target, the feed row of the
  interaction it was sent with carries `pending_actions: [{action_name, target_name, line}]`,
  and `line` reads "<Actor> is trying to <attempt phrase>[ <aim>]." ("Tehom is trying to
  intimidate Ser Aldric.", "Sharlotte is trying to seduce Ser Aldric into leaving with
  her."; placeholder wording, `pending_actions.ATTEMPT_LINE`).
  - **The attempt phrase** is `ActionTemplate.attempt_phrase`, one staff-written field with
    the target placed in it (`intimidate {target}`, `flirt with {target}`,
    `calm {target} down`; `{they}`, `{them}` and `{their}` give the target's pronouns, the
    neutral ones unless the reader may see who is behind the face the target presents,
    `identity_revealed_to_viewer`: a mask or a named alternate identity whose link stays
    hidden reads neutral). `ActionTemplate.clean` refuses an unknown placeholder and a
    phrase with no `{target}`. A blank phrase reads as the action's name in lower case
    followed by the target. `actions/attempt_phrases.py` holds the rules. The seeder writes a
    starting phrase on a new row only; an existing row's phrase is staff's.
  - **The aim** is `SceneActionRequest.aim`: one optional line of up to 120 characters the
    initiator writes, the tail of the sentence. `clean_aim` checks it in the create
    serializer and again in `create_action_request`, so telnet (`aim=<what for>`) is
    covered. Only an action on someone takes one. The target reads the whole sentence on
    the consent prompt (`SceneActionRequestSerializer.attempt_line`).
  - **The stored link.** `SceneActionRequest.source_interaction` is the pose, say, whisper
    or table talk the request was sent with. The web sends that send's `client_request_id`
    as `interaction_request_id`; the view finds the initiator's own `PoseSubmission` under
    it, and `create_action_request` checks the interaction is in the request's scene and
    was written by a face of the initiator's own character. Nothing is guessed on read.
  - **Who reads it.** The line rides that interaction's row, so its readers are that row's
    readers and no second rule decides: the room for a pose or a say, the target and the
    writer for a whisper, the table for table talk. How the action's result will be
    delivered does not decide it. A request sent with no interaction (the action panel's
    set-up card, a telnet verb) shows nothing until its result, and so does a request in an
    ephemeral scene, which stores no interaction. A reader who is not signed in gets none.
  - **Who reads the result.** A request that names no `delivery` and was sent with a
    whisper, a mutter or table talk is routed like that interaction
    (`_route_like_source_interaction`, called first by `_route_delivery`): the result
    reaches the people recorded as having received the interaction, plus the target, and
    nobody else. A pose or say to the room decides nothing, so the action row's
    `default_delivery` applies there. The composer also names `delivery: "whisper"` (or
    `"table_talk"`) on an action written in that mode (`carriedDelivery`,
    `CommandInput.tsx`), because a scene that stores no interaction has none to follow;
    where the interaction is stored, its recorded receivers still decide who is told
    (`_source_interaction_decides`). Any other explicit `delivery`, or one that names its
    own receivers, wins. Previously a whispered Seduce's result went to the whole room,
    because the action's row routes to the room by default.
  - The line carries the act, the target and the aim, never the difficulty, the effort or
    the check context. The target is named as the reader knows them (`shown_names`, the
    naming an act mark's label uses), so a mask stays a mask; the actor is the name the row
    already gives. The room-wide live frame carries an empty list, and
    `notify_request_interaction_changed` sends the ids-only `interaction_changed` frame to
    the interaction's own audience when such a request is made, accepted or refused, so
    each page reads the row again. After the answer the line is gone and the result is its
    own row, as before. The lookup costs a feed page one query.
- **A thread pull on a scene action** (#1919): the create request takes
  `pull {tier, thread_ids, payers}` (`CastPullRequestSerializer`, no burn), kept as a
  `SceneActionPullDeclaration` and charged once when the target accepts
  (`_charge_primary_pull_flat_bonus` -> `_charge_social_pull` -> `spend_resonance_for_pull`),
  its flat bonus joining the roll's modifiers. Only a request resolved through its
  template's check is charged: a treatment, a standalone cast and a templateless ritual
  resolve elsewhere. Since #5381 the web action panel sends it (see
  `frontend/src/scenes/CLAUDE.md`).
- **Defender authors difficulty** via a plausibility band (`DifficultyChoice`) at consent
  time — not the initiator. The defender's choice is stored as `difficulty_choice` on
  the per-target row (`DefenderConsentFields.difficulty_choice`, default `NORMAL`).
  Three frontend labels map to bands: "It works" → `EASY`, "Hard but possible" → `HARD`,
  "No way" → `DAUNTING` (accept-but-daunting, distinct from deny).
- **The initiator's check card (#5373).** `SceneActionRequestSerializer.check_card` is the action's
  check as its initiator will roll it (`_initiator_check_card` builds it with `describe_check`
  from the template's check type and consequence pool, the fatigue penalty, the effort and the
  modifiers the roll gathers). Only the initiator's own account receives it, and a request an NPC
  makes of a PC who resists has none. While the target has not answered, `resolved_difficulty` is
  empty and the card shows the check and its outcomes with no word and no chances; once it is set
  the card reads at it. `resolved_difficulty` is not a field of the request payload. Before any
  request exists, `GET /api/actions/characters/<id>/available/` gives each social template action
  the same card with no difficulty (`attach_template_cards` in `world/checks/display.py`), which the
  action panel's target picker draws above the list of targets.
- **Active resistance (optional).** When the defender selects "Dig in (costs stamina)",
  `resist_effort_level` (`EffortLevel`) is also stored at consent. On resolution,
  `compute_resist_increment(defender, resist_effort)` in `world.checks.services` resolves
  the `Composure` CheckType (willpower-weighted) and combines it with the effort modifier.
  The base is the difficulty word at the target's level (`points_against_target`,
  `world/scenes/social_difficulty.py`, #5405). What the increment carries relative to that level's
  bare strength is added to it to form `difficulty_override`: below 0 for an NPC's penalty such
  as Flustered, held at 0 or more for a player character; a technique-carried
  action instead takes fixed points and the whole increment. The defender is charged
  `RESIST_FATIGUE_BASE` units of social fatigue.
- **NPC/area fallback.** When there is no consenting player, `difficulty_choice` defaults
  to its authored value (never an initiator pick); area actions use their own field.

### A target's settings close a social action (#5412)

Previously `create_action_request` read no consent setting, so a sender a player's settings
excluded still opened a request and the target was asked anyway (a blacklisted sender who typed
`intimidate Ysmay` still opened one). Now `_validate_request_preconditions` refuses, before any
row exists, every social action that the target's settings close to the sender. The refusal
runs right after `_refuse_untagged_action_on_pc`, through `_refuse_closed_social_targets`, for
the primary target and every additional target; the request is refused whole and names the
first closed target.

**Which targets are asked (#5439, ADR-5439).** Previously a request aimed at any Story NPC
resolved at creation. Now `_target_answers_for_itself` decides for each target: a player
character and a Story NPC that a staff account holds stay PENDING, read their consent
settings, pick their own difficulty and resist effort, and take no NPC Boon band; every other
Story NPC and a character nobody holds resolve at once in `_auto_resolve_npc_targets`. The
initiator's side still reads `_persona_is_npc`, so a staff-held NPC acts as an NPC.

- **The decision** is `social_action_closed_to_sender` (and `social_actions_closed_to_sender`
  for several templates at once), in `world/scenes/action_services.py`. Its order, the disguise
  rule and the block and IC mute rule are in `docs/systems/consent.md`.
- **The sentence** is `NOT_RECEPTIVE_REFUSAL`, `<target> is not receptive.`, the same for a
  group mode, a blacklist row, the master switch, a block and an IC mute. A contested social
  template with no consent group keeps "That action can't be used on a player character yet.".
  The 400 body is `{"detail": ["<name> is not receptive."]}`; nothing is written and the target
  is told nothing. A blocked pair still gets its staff flag, written before the refusal.
- **The scene payload says nothing of a target's settings.** `PersonaSerializer` sends no
  persona-level `allow_social_actions`, so the scene detail and `/api/personas/` read the same
  whether a character's master switch is on or off (#5412).
- **Three callers ask the one decision.** The request service above; `SocialConsentPrerequisite`
  on every `_SocialTemplateAction`, so `Action.run()` (websocket `execute_action`, REST
  dispatch) refuses with the same sentence; and the persona menu, which drops a closed social
  action for the clicked persona without a word and also drops the four Boon asks, which it
  cannot send (issue #5430 covers their design).
- **The action panel is unchanged.** `AvailableActionsView` still lists every social action and
  the panel still shows its target picker for each. A closed pick reads the server's sentence as
  an error toast, and so do the two "Attach to Pose" handlers.

### Models

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `DefenderConsentFields` | Abstract base — per-defender consent fields shared by primary and additional targets | `difficulty_choice` (DifficultyChoice), `resolved_difficulty`, `resist_effort_level` (EffortLevel) |
| `SceneActionRequest` | Primary targeted (or area) social action request | `scene`, `initiator_persona`, `target_persona` (nullable), `action_key`, `action_template`, `technique`, `status` (ActionRequestStatus), `effort_level` (EffortLevel), `delivery`, `pose_text`, `created_at`, `resolved_at`, `target_condition_instance` (SET_NULL), `target_condition_template` / `target_condition_name` (snapshot of the treated condition, #4475) — plus all `DefenderConsentFields` columns |
| `SceneActionTarget` | One additional non-primary target in a multi-target request | `action_request` (FK → SceneActionRequest), `target_persona`, `status`, `result_interaction`, `resolved_at` — plus all `DefenderConsentFields` columns |
| `SceneActionPullDeclaration` | Paid thread-pull declared alongside a social action request (a standalone cast charges its pull at once; no benign cast waits, ADR-5347-C) | `request` (OneToOne, `related_name="pull_declaration"`), `tier`, the burn as `PullBurnPart` rows (`burn_parts`, #5347), `threads` (M2M through `ScenePullThread`), `charged_at` |
| `ScenePullThread` (#5123) | One pulled thread and the resonance paying for it | `declaration` (FK, `related_name="pull_threads"`), `thread` (FK), `paying_resonance` (FK to `Resonance`, PROTECT; a held resonance with no `ThreadResonance` row may pay). Unique `(declaration, thread)` |
| `Boon` (#2540) | Structured social-ask payload — what the asker wants, named up front | `action_request` (OneToOne), `kind` (BoonKind), `sum_tier`, `amount`, `item_instance`, `deed_text`, `material_category`, `fulfilled_at` |

`SceneActionTarget` has a `UniqueConstraint` on `(action_request, target_persona)` —
a persona cannot appear as an additional target more than once per request.

### Per-Target Resolver Semantics (#1178)

When an action has a registered resolver (`action_resolvers.get_resolver(action_key)`),
it fires **once per accepted target**:

- `respond_to_action_request(action_request, decision)` — fires the resolver for the
  primary target when the decision is ACCEPT (line ~340 in `action_services.py`).
- `respond_to_action_target(action_target, decision)` — fires the same resolver for
  each accepted additional target row, independently of the primary and of sibling rows.

**Idempotency contract:** a resolver registered for a multi-target action is invoked
once per accepted `SceneActionTarget`; any cast-level side-effects (e.g. anima deduction,
kudos, renown) must therefore be idempotent with respect to invocation count across targets.
NPC targets — both the primary and any additional-target rows — are auto-accepted at
dispatch time via `_auto_resolve_npc_targets()` (#2214 extended this from
additional-targets-only to always run, so a lone NPC primary target resolves too,
guarded by a resolvability check so a request with no real resolution path — no
matching `ActionTemplate`, no custom resolver, not a standalone cast — stays PENDING
instead of raising).

### Every action reaches somebody (#5777)

A request waits for its target, so one that names nobody would wait forever.

- **The create endpoint refuses it.** An action for one person with no target gets a 400,
  "Choose a target first." (`_validate_cardinality`). An `action_key` that is in no registry
  counts as one for one person. An entrance worked with a technique never becomes a request
  (`_create_technique_entrance`).
- **Every web control asks for the target first.** The action panel's boosts and the composer's
  general list open the same `TargetPicker` as a plain action. The panel makes way for its
  picker and opens again on the action's card, or on the cast.
- **`actionRoute` (`frontend/src/scenes/actionRoute.ts`) says how an action leaves the page**,
  from `ref.backend`: `turn` (a fight's technique, which only the turn panel can declare),
  `resolve` (a challenge, or a capability used on an object) or `ask`. The action panel offers
  `ask` and `resolve`; the persona menu and the composer offer `ask`. An action with no
  `target_spec`, such as a GM's "Set the stage", goes to the dispatch endpoint too.
- **A dead character** gets telnet's words from the create and cast endpoints
  (`actions.base.dead_gate_reason`), since neither reaches `Action.run()`.
- **A target on telnet is told** (`world/scenes/request_prompts.py`, `tell_waiting_target`): one
  line with what is asked, by the face the target sees, and the replies to type. It goes to
  sessions with no web page open, and never to a player who has blocked or muted the one who
  asks. A Boon is left out until the line can say what is asked (#5430). `accept` finds a
  request aimed at any face of the character, and a refused answer reads the same there as on
  the web (`request_refusal_text`).
- **"Awaiting their response"** is said only of a request that waits (`awaiting_note`). For an
  NPC nobody plays, the player reads the result and the change in the NPC's regard. On the web
  every control that sends an action shows both through `showActionResponse`.

**A cast** asks `technique_performable` once, at the start of `request_technique_cast`, so a
character whose Path's style or the technique itself needs a capability they lack is refused
with what is missing ("You are not able to do that. Speaking needs a voice.") before anything
is charged, before a hostile cast starts a fight and before one waits for its target. It is not
asked again when the target agrees. A technique for one ally cast with nobody named
("Self / Room") lands on the caster (`resolve_targets`); an attack with nobody named still
strikes nobody.

A technique that harms everybody in a room is refused outside a fight
(`HOSTILE_AREA_MESSAGE`) only while somebody else is in the caster's room, the hidden
included. Alone, it is cast like any other and reaches nobody.

### Played NPCs: no consent, a flipped roll, and the cast list (#4418, ADR-4418)

`_persona_is_npc` reads `not is_player_character(sheet)`, and `is_player_character`
is False for a story NPC (a character on the NPC shelf) whoever plays it. So an
action aimed at a GM- or Guide-played NPC is auto-accepted like one aimed at an
unheld NPC. A story NPC that a staff account holds is the exception (#5439, ADR-5439):
its requests wait for the staff member, as described under "Which targets are asked".

**When an NPC acts on a PC** (`npc_acts_on_pc`; primary and extra targets alike):

- Only a *contested social template* (`is_contested_social_template`: category social,
  single target) is changed. Other templates an NPC uses keep today's path.
- `ActionTemplate.resist_check_type` (nullable FK to `CheckType`) is the check the PC
  rolls. `_pc_resists` is true when the template has one. The NPC never rolls. The PC's
  roll runs through `start_resisted_action_resolution` against a difficulty from the
  NPC's own rating in the template's `check_type` (`_resisted_difficulty`, shifted by
  `difficulty_tier_modifier`), at the effort the PC picked, which costs social fatigue.
  The PC's outcome is mirrored (`checks.services.mirrored_outcome`) only to choose the
  template's consequences; the one wheel for the request names the PC as its roller and lands
  on their own roll.
- `request_is_resist_only` is true for such a request unless the template's
  `consent_category`, or an ancestor, has `refusable_from_npcs` (romantic and children;
  `SocialConsentCategory.is_refusable_from_npcs`). A resist-only request stays PENDING
  until the PC picks an effort; DENY raises `ResistOnlyError` on every seam (REST answers
  400, telnet `consent` answers in words). The request and target serializers expose
  `resist_only` and, when set, the template's resist check, so the response card offers
  Roll or Believe and no refusal.
- `_refuse_untagged_action_on_pc` refuses at creation when the template has no
  `resist_check_type` or no `consent_category` ("That action can't be used by an NPC on a
  player character yet."), so an untagged template can never become resist-only. Since
  #5412 it also refuses a player character's contested social template with no
  `consent_category` aimed at a player character ("That action can't be used on a player
  character yet."), and the seed puts Seduce in Romantic. `actions.player_interface` also
  stops offering such a template to whoever plays an NPC. The Required content dashboard lists
  those templates under `npc-resist-checks`.
- A Story NPC's action is not refused by a player's consent settings in a group that players
  cannot refuse from NPCs (`social_actions_closed_to_sender` skips the consent read there);
  in Romantic, the one group refusable from NPCs, the settings apply. A block or an IC mute
  closes the action whoever sends it.

**Cast list** (`cast_list_services.scene_cast_list`, `GET /api/scenes/{id}/cast-list/`).
Derived, no table. Rows are `CastListEntry`: `kind` `npc` (a story NPC standing in the
scene's room, not a template, not a crowd's voice) or `crowd` (non-persona opponents of
the scene's unfinished encounters still active, grouped by `voice_persona`, else by
threat pool for mooks, else one row each; a swarm is one row with a body count), plus
`name`, `roster_entry_id`, `persona_id`, `thumbnail_url`, `played_by`, `loan_id`,
`loan_status`, `tier`, `count`, `description`, `opponent_ids`. `played_by` is the
borrower of this scene's ACTIVE or OFFERED loan, else any ACTIVE loan, else the tenure
holder, shown as a GM or Staff character name, a Guide's `display_name`, or a role label;
never an account name or a PC's name. `played_by_role` (`PlayedByRole`: `gm`, `guide`,
`staff`, or null) is the role that player plays in, from the same lookup
(`shown_players`; staff first, then GM, then Guide). The response is a plain list, not
paginated. Only the scene's GM, a co-owner or staff may read it (everyone else gets
404). The query count does not grow with the rows.

**Web or telnet** (`interaction_services.non_web_sessions`). The plain text lines for
telnet (the involvement mark, an outcome's text, a check's result line) go only to
sessions whose `protocol_key` is not in `WEB_PROTOCOL_KEYS` (`websocket`,
`ajax/comet`, the keys Evennia's `init_session` gives a live browser session). The
`webclient/...` value on a protocol instance is overwritten before any session exists.

**Cast panel tools** (`actions/definitions/npc_lending.py`, `npc_cast.py`), all gated by
`RunsScenePrerequisite`, which takes the `scene_id` the panel names (the GM may be
standing elsewhere): `offer_npc`, `take_back_npc`, `voice_crowd` (a crowd gets a minted
voice character and `CombatOpponent.voice_persona`, so its poses are ordinary
interactions), `describe_crowd` (rename and describe a crowd, renaming its voice) and
`place_npc_in_scene` (the GM's NPC joins the scene's room). `answer_npc_loan` and
`request_npc_borrow` use `IsGuidePrerequisite(or_gm=True)`.

**Guide play.** A Guide who accepts an offer gets the NPC as a tab beside their own
characters. `GET /api/roster/entries/mine/` rows carry the `loan`, the owner's `npc_notes`
and `is_crowd_voice`. Open response cards follow `Character.active_account`, which
returns the borrower during a loan. `finish_scene_full` ends the scene's loans.

### Key Service Functions

```python
from world.scenes.action_services import (
    create_action_request,
    respond_to_action_request,
    respond_to_action_target,
)

# Create a request (primary + additional targets).
# NPC targets (primary or additional) are auto-resolved immediately at creation (#2214),
# except a story NPC a staff account holds, whose row stays PENDING (#5439).
# The primary's result, when auto-resolved, is available via the create-endpoint response's
# "result" key (or, calling the service directly, via the transient
# request._auto_resolve_result attribute) — not via this function's return value, which
# stays a bare SceneActionRequest for backward compatibility with existing callers.
# effort_level is the initiator's declared EffortLevel value (default "medium").
request = create_action_request(
    scene=scene,
    initiator_persona=persona,
    target_persona=primary_target,      # None for area actions
    action_key="intimidate",
    additional_target_personas=[p2, p3],
    effort_level="high",                # optional; controls check modifier + initiator fatigue
)

# Primary-target consent.
# difficulty: DifficultyChoice value authored by the defender (plausibility band).
# resist_effort: optional EffortLevel for active resistance (costs defender fatigue).
result = respond_to_action_request(
    action_request=request,
    decision=ConsentDecision.ACCEPT,
    difficulty="hard",            # defender's plausibility band
    resist_effort="high",         # optional active resistance
)

# Additional-target consent — same signature, never touches siblings or the primary status.
result = respond_to_action_target(
    action_target=target_row,
    decision=ConsentDecision.ACCEPT,
    difficulty="normal",
    resist_effort="",
)
```

`ConsentResponseSerializer` accepts `difficulty` (DifficultyChoice choice string) and
`resist_effort` (EffortLevel choice string) in the POST body of
`POST /api/action-requests/{id}/respond/`.

`_resolve_action_against_persona(action_request, target, difficulty_override=None)` is
the single check-and-fatigue resolution point; `difficulty_override` is the numeric value
produced by combining the defender's plausibility base with any active-resistance increment.

### Result delivery (#3807)

A resolved request's result row is not only persisted, it is delivered live. The
targeted/area result row (and, for a MUTTER delivery, the room-heard fragment row) from
`_create_result_interaction`, a treatment outcome from `_resolve_treatment_request`, and a
cast outcome pose from `create_cast_outcome_pose` (`cast_services.py`) all call
`deliver_outcome_interaction(interaction, location=...)` (`interaction_services.py`) once
the target rows are written, so the live push's involvement mark already carries
`target_persona_ids`. `deliver_outcome_interaction` registers a `transaction.on_commit`
callback: it pushes the WebSocket payload via `push_interaction`, then sends the same
`interaction.content` as plain text to the non-web sessions of exactly the objects the push
reached (telnet parity). That text half is its own function,
`send_outcome_text_to_non_web(interaction, *, location)`, for a caller that must push
synchronously instead: every combat OUTCOME line (`broadcast_action_outcome`) pushes via
`_broadcast_to_location` and then sends the text at once, because `complete_encounter` pushes
the aftermath digest immediately after the encounter line and a deferred push would land
behind the digest (#4091; every per-action line too since #4640).

A resolved scene action records each rolled step as a `ConsequenceOutcome` against the result
row (`_record_template_consequence_outcomes`, under the sheet that rolled it: the initiator's,
or the resister's for a resisted step), so the row's `check_lines` describe it. Previously a
social-check result scheduled one success-level wheel for the roller and target and a second
staged wheel for the pool. Now `_schedule_check_outcome_theater` delivers one two-level wheel per
rolled step through `deliver_wheel`, on commit, to everyone the result row reaches
(`outcome_recipients`), and a Soulfray stage wheel held back by the cast plays after the action's
own wheel to the same audience. Whether a wheel spins is the one rule `should_spin`; see "One
check display" in `docs/systems/checks.md`.

**Check lines on every Interaction payload (#5373).** `InteractionListSerializer.check_lines` and the
live `interaction` frame both carry `check_lines`, the public part of each roll recorded against the
row (`CheckLineSerializer`: check, difficulty word, rank gap, success level, the selected outcome's
label, a can-kill mark and a critical mark). They hold no modifiers, so they are the same for every
reader. The roller reads their own modifier list through
`GET /api/checks/consequence-outcomes/`.

`push_interaction` gained an optional `location` kwarg (#3807): when omitted it still
resolves from the writer persona's own character location, byte-identical to before; a
caller passes it explicitly for a Narrator-authored row, since the Narrator's character is
never physically placed anywhere.

The live `interaction` frame carries the same room-wide feed fields the REST feed does
(`_feed_fields_payload`): `visibility`, `pose_kind`, `endorsee_sheet_id`,
`endorsable_resonances`, `conversation`, `availability`, `pose_endorsers`, `entry_endorsers`,
`reactions`, `reaction_windows`, `dramatic_moment_tags` and `check_lines`
(`test_push_payload_parity.py` keeps the two in step). Viewer-specific fields stay out.
An endorser badge in `pose_endorsers` and `entry_endorsers` shows the face the endorser wore
when endorsing (`endorser_persona` on the endorsement, #5290), so a masked endorser reads as the
mask and keeps reading so after taking it off; a row made before that column existed falls back
to the endorser's PRIMARY persona (`_endorser_badges` in `interaction_serializers.py`).
What changes afterwards is announced by `notify_interaction_changed(interaction)`: an ids-only
`interaction_changed` frame (`interaction_id`, `scene_id`) sent on commit to the pose's
audience. Endorsing and retracting a pose endorsement, a scene-entry endorsement (every ENTRY
pose of the endorsee), a dramatic-moment tag, and reactions and reaction windows all send it.
Each page refetches the row through `GET /api/interactions/{id}/` (which fills entry endorsers
without `?scene=`) and patches it into the scene feed cache. (#4508)

### A scene-less line carries its room (#5482)

`Interaction.room` (nullable FK to `RoomProfile`, `SET_NULL`, no reverse accessor) is set by
`create_interaction` and `record_interaction` for a row written with no scene
(`interaction_services.room_profile_of(character.location)`), and left null for a scene row.
The play reader's conversation key for a scene-less line without a place or whisper is
`room:<id>`, so two rooms no longer pool into one "General conversation"; the old key `room`
now means "no scene, no place and no room recorded". Rows written before the column keep a null
room, are labelled honestly, and are not backfilled: play state is resettable, and a backfill
could only guess. The rail and the live push (`conversation_for`) still key every scene-less
line `room`, since the rail is built per session from one room. The column was added after
partitioning (ADR-0308) with a plain `AddField`, and `tools/check_partition_sql_drift.py` lists
`room_id` in `POST_PARTITION_COLUMNS`.

### An ephemeral scene writes no line (#5373)

An `EPHEMERAL` scene (`Scene.is_ephemeral`) stores no content. `record_interaction` and the
whisper and room-line recorders push and return `None`. Every other writer goes through
`create_interaction` or `create_action_interaction_core`, and both return a row that exists
only in memory (`Interaction.unstored`): it has a negative id, it holds its receivers
(`unstored_receivers`), targets and recorded rolls, and its `save()` writes nothing.

- **Delivery is the same.** `push_interaction`, `deliver_outcome_interaction`, the telnet
  senders and the roll's wheel read an unstored row's receivers from memory, so a concealed
  line reaches only those who perceived it. The live frame says `availability: temporary` and
  carries the row's check lines. `reply_to` raises `InteractionThreadError`.
- **A foreign key never points at it.** A writer that links to a row assigns
  `Interaction.stored`, which is `None` for an unstored row: the Durance receipt's and the
  Audere Majora crossing's declaration row, the crossing result's `declaration_interaction_id`
  and the cast response's `outcome_interaction` all hold the stored row's id or none, never the
  negative stand-in. `add_interaction_receivers`,
  `write_target_personas`, the power ledger writers and the witness reaction window write no
  row for one.
- **A fight keeps its numbers.** `record_consequence_outcome` stores the roll with its
  timestamp, no interaction link and an empty `summary`. `CombatRoundAction` keeps
  `interaction_timestamp`, which the Strike breakdowns group rolls by.
  `checks.filters.ephemeral_fight_rolls` finds a fight's unlinked rolls for the turn panel
  and for readers who took part in the scene.
- **Other fight text is left out.** A dramatic surge stores no `cause`, and a consider
  reading stores no `prose` (it is told again from the reported band).
- **A resolved cast is listed to its initiator alone.** With no result row there is no
  record of who perceived a cast, so the action request list shows another player a resolved,
  undeclared technique cast from an ephemeral scene to nobody but its initiator.
- **What a stored row would also have held is gone.** Such a line has no scene log entry,
  reactions, power ledger, action-outcome details or witness window.

Rows a fight still writes with text on them: the roll's snapshot labels on
`ConsequenceOutcome` (`weapon_label`, `weapon_kind`, `stat_label`, `style_name`,
`style_lapse_note`, `against_label`), `ConsequenceOutcomeModifier.source_label`,
`DramaticSurgeRecord.reason` and `StandoffMoraleRuling.reason` (typed by a GM),
`StandoffGroup.proposal_reason`, `SceneActionRequest.pose_text` and `invoke_line` (typed by a
player), `CombatPullResolvedEffect.narrative_snippet` and legend deeds (authored text), and a
`GMPrompt`'s prepared `room_text` and `private_text`.

### Good-Sport Kudos Accrual

When a defender accepts an action request, `_accrue_engagement_for_primary` (primary target)
and `_accrue_engagement_for_persona` (additional targets) record a social-engagement credit.
The credit amount is `KudosDifficultyWeight.weight_for(band) × KudosSourceCategory.default_amount`
and is added to the defender's `WeeklySocialEngagement` pending ledger via
`progression.services.engagement.accrue()`. Anti-farm guards: NPC defenders/initiators and
self-targeting are skipped. At weekly rollover (`grant_social_engagement_kudos()`), each
ledger rolls the diminishing-chance curve once for each accepted act and is marked granted;
the curve is in `consent.md`, "Good-sport kudos curve" (#1698).

### Boon: the structured social ask (#2540)

A `Boon` (see the scenes `AGENT_GLOSSARY`) rides a `SceneActionRequest` 1:1, naming what the
asker wants up front so a target can gauge plausibility before consenting. Five kinds:
MONEY, HELD_ITEM, VAULT_ITEM, DEED, MATERIAL. A held-item or vault-item ask requires the
asker to hold a prior knowledge pointer to the named item (`character_has_item_pointer`) —
every non-pointer-holding path returns identical output, the oracle-closure rule recorded in
ADR-0235. A MATERIAL ask against a target's empty bucket is honestly refused
(`BoonUnavailable`, surfaced as a 200 `boon_refused` response) rather than rejected as
invalid — see ADR-0235 for why this refines rather than breaks the visibility-=-eligibility
tenet. Four action keys share the one payload: plain `boon` (Persuasion) plus the ask
flavors `boon_con`/`boon_charm`/`boon_menace` (Con/Seduction/Intimidation checks). Difficulty
against an NPC target sums the relative-cost band with a standing-gap shift — both NPC-only;
a piloted target's own `difficulty_choice` always rules. A granted Boon permanently drains
the target's affection for the asker, stacking per ask. Fulfillment mechanics and the full
decision record: `world/scenes/CLAUDE.md` and ADR-0235.

---

## API Endpoints

### Scenes (`/api/scenes/`)
- `GET /api/scenes/` - List scenes (public + participant's private scenes)
- `POST /api/scenes/` - Create scene (auto-creates owner participation, auto-generates unique name)
- `GET /api/scenes/{id}/` - Scene detail with messages and personas
- `PUT/PATCH /api/scenes/{id}/` - Update a scene's `name`, `description` and `level` (owner/staff; a
  scene GM may also PATCH `level` alone, #5405). Every other field is read-only in an edit
  (`SceneUpdateSerializer`, #5695): the room or the event sets `privacy_mode` when the scene starts,
  and an edit changes neither it, the location nor whether the scene is over
  (`SetScenePrivacyAction` changes the privacy while the scene runs)
- `DELETE /api/scenes/{id}/` - Delete scene (staff only, #5695; 409 for a scene that is not public and
  holds lines, #5741)
- `POST /api/scenes/{id}/finish/` - Finish an active scene (owner/GM/staff)
- `GET /api/scenes/spotlight/` - Active scenes + recently finished (last 7 days)
- `GET /api/scenes/{id}/highlight-reel/` - Highlight reel (#1241, re-ranked #2161): one
  **fully sealed** featured moment + a ranked index, ids plus `reaction_count` only.
  Featured = highest-ranked GM-tagged pose (headlines even at 0 nominations/reactions —
  curation primacy), else the single most-ranked pose; index = remaining poses with ≥1
  nomination or reaction, ranked by all-time `Nomination` count first (#3738; persists past
  weekly settlement — a pose's standing outlives the week it was posed in; never shown,
  since a nomination is invisible to its nominee), reaction count as tie-break, and
  recency last, capped at 10. Source set is filtered through `Interaction.objects.readable_by`,
  so hidden poses never appear. Reveal a pose via `GET /api/interactions/{id}/`.
- `GET /api/scenes/{id}/gm-rail/` - GM story rail (#3434): the running beat's authored
  material + protected subjects + room clue placements, composed per-viewer. View-level
  gate (`world.scenes.rail_services.viewer_qualifies_for_rail`) - staff, or
  `scene.is_gm(user)` at JUNIOR+ GM trust (`HasGMTrust`); denies 403 (the scene itself is
  already visible via the plain detail endpoint, so this refuses a sub-resource, not the
  scene's existence). Payload (`world.scenes.rail_services.build_gm_story_rail_payload`,
  no models/writes/migration):
  - `beat` - null when no `running_beat`; else id/kind/risk/outcome/predicate_type/
    authored `clock_size` (#3567)/pools-authored booleans for any qualifying viewer,
    plus `internal_description`/
    `opponent_lines`/`staged_templates`/`staged_battle` (else null) gated on story
    standing - `staged_battle` (#3569) carries `blueprint_name`/`name`/
    `party_side_role`/`unit_line_count`, null when the running ENCOUNTER beat
    has no `BeatStagedBattle` or the viewer lacks story standing
  - `protected_subjects` - active `StoryProtectedSubject` rows for the running beat's
    story, same scoping `stories.permissions.user_owns_or_leads_story` enforces
    (never widened - see `IsProtectedSubjectStoryOwnerOrStaff`'s "no carve-out" invariant)
  - `stakes` (#3561) - gated the same as `internal_description`/`protected_subjects`
    (story standing required): the running beat's `Stake` rows, each with
    `id`/`player_summary`/`severity`/`subject_kind` and its fired `outcome`
    (`{column, outcome_key, resolution_summary}`, or `null` while unresolved) -
    lets the GM narrate what the machine decided without opening the editor.
    Branch contents for an *unresolved* stake are not included; only what
    already fired is shown
  - `activation` (#3561) - same gate: the running beat's locked-contract state,
    `{locked_at, effective_risk, is_ready}` or `null` if the beat has never
    activated. Prefers the open activation, falling back to the most recent one
    so a resolved contract still shows its lock instead of disappearing
  - `clue_placements` - the room's active `RoomClue` placements, staff-only
  - `participants` - characters currently present in the scene's room
    (location-derived, same room-contents read `Scene.has_character_present` uses)

  No secrets data at any tier. Frontend: `GMStoryRail`
  (`frontend/src/scenes/components/GMStoryRail.tsx`), mounted from `SceneDetailPage` as a
  `CombatRail`-pattern sibling whenever `scene.viewer_can_gm`; renders a "no beat running"
  hint when there's no running beat, and tolerates a denied per-participant
  conditions/vitals fetch without breaking the rest of the rail. **Stakes section (#3561):**
  lists each stake's `player_summary`/severity and, once fired, its outcome column and
  narrative summary, plus the activation strip (`locked_at`/`effective_risk`/`is_ready`)
  when the beat has ever activated.
- `GET /api/scenes/{id}/stakes-summary/` (#3561) - what the scene's running beat wagers,
  for the party's opt-in prompt. `IsAuthenticated` + `ReadOnlyOrSceneParticipant` (the
  same participant/staff floor `scenario`/`gm-rail` use). Composed read only - no models,
  no writes, no migration: resolves `scene.running_beat` server-side and delegates to the
  same `stakes_summary_for_beat` builder `GET /api/beats/{id}/stakes-summary/` uses (see
  [stakes.md](stakes.md)'s "Opt-in & Visibility Surfaces" section), so it exists purely
  because a player never receives the running beat's id from any scene payload
  (`SceneListSerializer`/`SceneDetailSerializer` deliberately omit `running_beat`) - the
  beat-scoped endpoint is unreachable without one. With no running beat, returns the same
  shape with `declared_risk`/`effective_risk` null and an empty `stakes` list. Frontend:
  `SceneHeader.tsx`'s `DeclaredRiskBadge` is a toggle button - clicking it opens "What is
  wagered", a panel listing each stake's `player_summary` + severity label and the
  effective risk (`data-testid="scene-header-stakes-panel"`); branch contents are never
  part of the payload.

**Filters:** `is_active`, `is_public`, `location`, `participant`, `status` (active/completed/upcoming), `gm`, `player`

### Personas (`/api/personas/`)
A list that is not narrowed to one `scene` is the type-ahead behind the web's person pickers: it
holds primary and established faces, the account's own faces, and every face for staff
(`known_faces.browsable_by`, #5403). A temporary mask is not in it, worn or not. `?scene=` shows
who spoke in that scene, masks included.
- `GET /api/personas/` - List personas (`PersonaSerializer` carries `believed_deceased`,
  read-only, #4396: the world believes this face dead)
- `POST /api/personas/` - Create persona in a scene (participant/staff only)
- `POST /api/personas/set-description/` (#4033) - `{persona_id, description}`: write a mask's own
  prose (blank clears it, at most 4000 characters). Own-sheet personas only; PRIMARY and a foreign
  or unknown id are refused (one uniform "That is not one of your identities.")
- `POST /api/personas/set-portrait/` (#4889) - `{persona_id}` plus exactly one of `media_id` (one
  of the requester's own, non-NSFW pictures, copied), `image_file` (a new upload, multipart) or
  `clear: true`. Both routes go through `enforce_player_media_limits` under the player's row
  lock; a refusal stores nothing and says "This upload would exceed your media quota." or
  "This file is larger than the per-file limit." (the request serializer applies the per-file
  check first, through `validate_player_image_file`, so a staff upload skips it as the Gallery's
  does)
- Both writes (and the alternate self's `set-portrait`) refuse while the character cannot act at
  all: the offscreen-act state gate `set_active` runs (dead, unconscious, captured, retired or
  unaccounted for), through `face_services._require_face_editable`. A pick has no rate limit.
- `GET /api/personas/portrait-choices/` (#4889) - The requester's own pictures a portrait may be
  picked from (`id`, `url`, `title`, `file_size_bytes`), paginated; their storage line is the
  Gallery's `tenure-media/usage/`. Face copies and NSFW pictures are never listed
- The persona menu (`GET /api/actions/characters/{id}/personas/{pid}/menu/`) carries the face's
  `description` for the face card on a face that is not on the public roster

**Filters:** `scene`, `participation`, `account`, `character`

### Messages (`/api/messages/`)
- `GET /api/messages/` - List messages (cursor-paginated)
- `POST /api/messages/` - Create message (scene must be active, uses `persona_id` write field)
- `PUT/PATCH /api/messages/{id}/` - Edit message (sender/staff, scene must be active)
- `DELETE /api/messages/{id}/` - Delete message (sender/staff)

**Filters:** `scene`, `persona`, `context`, `mode`

### Reactions (`/api/reactions/`)
- `POST /api/reactions/` - Toggle reaction (creates or removes based on existing state)
- `DELETE /api/reactions/{id}/` - Remove reaction

### Interaction reactions + emoji catalog (#1699)
- `POST /api/interaction-reactions/` - Toggle an emoji reaction on an Interaction. When
  the emoji is an active `ReactionEmoji` with nonzero valence, the create additionally
  dispatches `RelationshipBumpAction` at the pose's author (response carries
  `bump_applied`; a deduped bump never blocks the chip, un-reacting never reverts one)
- `GET /api/reaction-emoji/` - The active catalog (`emoji`, `valence`, `sort_order`)
  the scene footer renders; staff edit rows in admin, no deploy needed

### Action Requests (`/api/action-requests/`)
- `GET /api/action-requests/` - List requests where the caller is initiator or primary target
- `POST /api/action-requests/` - Dispatch a new action request (single- or multi-target)
- `POST /api/action-requests/cast/` - Cast a technique in a scene
- `GET /api/action-requests/boon-options/` - What the initiator could ask a target for
- `POST /api/action-requests/{id}/respond/` - Accept or deny a primary-target request; also handles additional-target consent when `target_persona_id` is included in the payload

**Who a target may be (#5431):** a persona id sent with a request, a cast or a boon-options read,
and each of the `delivery_receiver_ids` who are to hear a whispered action, must name somebody the
initiator can see where they stand, or the initiator. "Can see" is `perceives`
(`world/scenes/name_search.py`), the rule of the people-here list, so a GM or staff character may
name a hidden person that list offers. The face is the one
worn there now; staff, and somebody who knows who is under it, may name another of that person's
faces (`face_reaches`). The rule holds in a battle too, whose scene has no room. Any other id gets
one 400, `You can't see them from here.`, whether it names a person elsewhere, a hidden person, a
face not worn or nobody (`actions.target_resolution.character_in_front_of`).

**Filters:** `scene`, `status`, `initiator`, `target`, `role` (#2166 — `incoming`/
`outgoing`, mirroring `world.combat.filters.DuelChallengeFilter.role` verbatim;
narrows the queryset's already-account-scoped `Q(initiator_persona_id__in=...) |
Q(target_persona_id__in=...)` — every persona across every character the
account has ever played, via `get_account_personas` — down to just the
`target_persona_id__in=...` side for `incoming`). `GET
/api/action-requests/?status=pending&role=incoming` is what
`ConsentAttentionNotifier` polls for an account-wide "pending requests
addressed to any of my played characters" view; no `scene` param needed, and
it never surfaces another account's requests.

### Action Targets (`/api/action-targets/`)

Read-only listing of a player's pending additional-target consent rows (#1177).

- `GET /api/action-targets/` - List `SceneActionTarget` rows where the caller controls the target persona

**Filters:** `scene`, `status`

**Typical use:** `GET /api/action-targets/?scene={id}&status=pending` — fetched by `ConsentPrompt` every 5 seconds to surface the additional-target consent queue alongside the primary-request queue. Accepting or denying dispatches to `POST /api/action-requests/{id}/respond/` with `target_persona_id` set.

**Response shape** (`SceneActionTargetSerializer`): `action_target_id`, `action_request_id`, `target_persona_id`, `status`, `initiator_persona`, `initiator_name`, `scene`, `action_key`, `action_template`, `technique`, `technique_name`, `pose_text`, `strain_commitment`, `created_at`, `combat_risk_level`.

`combat_risk_level` is computed from the row's own target persona — mirroring the primary-request field — so additional targets of a hostile AOE cast receive the same combat-risk warning in `ConsentPrompt` as the primary target does (#1259).

### Play API (narrative reader) (#3759)

Reader contracts for the play-history workspace (`src/world/scenes/play_views.py`). All six
endpoints require authentication (`IsAuthenticated`). Five of the six read from the same
authorized `Interaction` queryset the scene feed itself uses — `InteractionQuerySet.readable_by`
(via `InteractionViewSet.get_queryset()`, reused for masking, language comprehension, and
block/mute rules) — so this surface introduces no separate visibility rule for them.
`POST /api/play/read/` is the exception: it doesn't gate reads at all — it privately records this
account's own read state and is never serialized to any other viewer (see its entry below).
Cursor-paginated endpoints use an opaque base64 `(timestamp, id)` boundary token (`before`/`after`)
rather than offset pagination.

The reader's per-pose nested data (persona resonances, an endorser's primary persona (the fallback face for an endorsement with no `endorser_persona`), endorsements,
target personas, favorites, receivers, reactions, linked actions and their combat-round rows,
reaction windows and their reactions, dramatic-moment tags and pending suggestions — 13 distinct
relations) is batched via `Prefetch(..., to_attr="cached_*")` calls onto `PrunedCachedProperty`
properties (`world/scenes/models.py`, `world/scenes/reaction_models.py`, and — for
`cached_resonances` and `cached_primary_persona` — `world/character_sheets/models.py`), not plain
attributes or handler wrappers. `CharacterSheet.cached_primary_persona` is the one fed twice:
once nested under endorsements on the `Interaction` queryset, once more on the separate
`SceneEntryEndorsement` queryset built in `get_serializer_context()` — 14 `Prefetch(to_attr=...)`
calls in total feeding those 13 properties. This is the sanctioned shape (ADR-0298): a genuine
`cached_property` is the one `to_attr` target Django's own cold-instance freshness check gets right,
and `PrunedCachedProperty` additionally re-filters any row whose pk has gone falsey (a
`Collector.delete()` zombie) on every read. It does not by itself keep a cached list fresh across
writes made elsewhere in the same request or process — most relations' write sites mutate the
cached list directly or clear it via `related_cache_fields`/`RelatedCacheClearingMixin`;
`cached_primary_persona` is the one exception, with no write-side invalidation wired at all — a
PRIMARY persona is effectively immutable once created, so no write site needs to clear it.

- `GET /api/play/conversations/` (#3759, #5482) - Authorized conversation summaries, one row per
  scene, place, whisper set or scene-less room, **newest first**. The first page is the newest 300
  authorized lines grouped into conversations; `before` pages back to older ones and `after`
  pages forward again, on the same signed `(timestamp, id)` cursor, so lines that share a
  timestamp are seen once. A conversation that straddles a page edge appears on both pages, each
  with the lines that page holds. Each row carries a real `title`, up to four `participants`
  (latest speaker first, per-viewer masks through `build_persona_display_map`) and an `excerpt`
  of the newest line (`play_titles.ConversationNames`). A scene is named only when
  `Scene.objects.viewable_by(user)` shows it; otherwise it reads "Private scene" (no name
  leaks), and a scene with no name reads "Untitled scene". A place reads "<place> in <room>", a
  whisper "Whisper with <names>", a scene-less room "<room> (no scene)", and an older scene-less
  line with no room recorded "Earlier talk outside a scene (room not recorded)". `relevant=1`
  (what the History panel sends by default) keeps what the viewer wrote, was addressed in or
  received, plus every line of a scene she took part in; the panel's "Show all my accessible
  history" toggle drops it. A `character` filter also exists and is not wired to a control.
  `GET /api/play/search/` is newest first on the same cursor and titles each hit by its
  conversation, with the `speaker`.
- `GET /api/play/threads/` (#3759, #3772, #3787) - Server-grouped, cursor-paginated
  (20/page) exchange summaries for one `conversation`, each carrying a per-account unread
  count via `read_state_services.has_read`. Returns **exchanges only**: an interaction
  carries a thread only when it is an explicit reply, so poses nobody answered are not
  emitted as single-pose groups (#3772; before that fix a 47-pose scene with 3 reply
  chains reported 47 threads across 3 pages). Grouping is by EXCHANGE, not by thread
  (#3787): `play_views._exchange_keys` resolves each page's thread ids to
  `root_id or pk` and each exchange to its root thread's anchor in two flat queries, so a
  nested back-and-forth is one group, and the answered row is prepended to its members
  when the viewer can see it (it is the thread's anchor, not one of its members). A viewer
  who cannot see the anchor simply gets the earliest visible reply leading, which is what
  `firstVisible` already means. Consumed by `ConversationThreadList` in the History
  navigator's conversation drill-down.
- `GET /api/play/poses/` - Raw authorized poses using the existing enriched interaction DTO
  (`InteractionListSerializer`, whose `line` field carries the rendered sentence, #3858),
  cursor-paginated 100/page.
- `GET /api/play/context/` (#3759) - A ±25-pose context window around one `id`+`timestamp` pose
  reference (optionally narrowed by `conversation`), plus `before`/`after` cursors so a client can
  page further in either direction without re-deriving the boundary. A missing or unauthorized
  reference returns an identical 404 (`"This pose is no longer available."`) — the two are never
  distinguished. Frontend (#3751): `GamePage`'s historical reference is a `useInfiniteQuery`
  (`play-reference`) whose first page is this window (or the conversation's latest page) and whose
  `before`/`after` cursors feed "Load earlier history" and "Load later history" in
  `ThreadedNarrativeReader`, repeating the first request's filters because the cursor is bound to
  them. A failed earlier or later page leaves the passage already read on screen; only a reference
  with nothing loaded shows the unavailable or retry states.
- `GET /api/play/search/` (#3759) - Case-insensitive substring search over authorized,
  already-rendered content. Requires a 2-200 character query AND at least one of `conversation`/
  `kind`/`from`/`to`/`until`/`participant` (an unbounded scan is rejected with 400); cursor-paginated
  30/page.
- `POST /api/play/read/` (#3759) - Two request-body shapes, both creating private
  `InteractionReadReceipt` rows for the calling account and both idempotent (already-read poses are
  silently skipped, not errors). Neither is visibility-gated on its own output (a read receipt is a
  private per-account marker never serialized to any other viewer):
  - `{"poses": [{"id", "timestamp"}, ...]}` - Marks up to `MAX_POSES_PER_BATCH` (100) explicit pose
    references read (`read_state_services.mark_poses_read`); callers are expected to only mark poses
    they were actually shown.
  - `{"conversation": "<ref>", "before": "<ISO-8601 timestamp>"}` (mark-all-before-snapshot bulk
    dismissal, spec section 7) - Marks every interaction the account can see in that conversation with
    `timestamp <= before` read in one call, without the client enumerating poses. Routes the read
    through the SAME authorized `_rows()`/`_queryset()` path every other play view uses (never a raw
    `Interaction.objects.filter(...)`), pushing the `timestamp <= before` bound into the DB query via
    `_queryset`'s `to` alias before any row is fetched. Capped at `MAX_CONVERSATION_MARK_READ` (5000,
    `read_state_services.mark_conversation_read`) — keeping the newest poses over cap, since those are
    likeliest still unread. Frontend: `ThreadedNarrativeReader`'s "Mark conversation read" toolbar
    button (`playQueries.markConversationRead`), which sends the latest visible pose's timestamp as
    `before` and optimistically clears local unread badges pending the next natural refetch.

### Cross-device attention counting (#3774)

`account_attention(*, account, entries) -> AccountAttention` (`world/scenes/attention_services.py`)
answers what is waiting for each of an account's characters (`CharacterAttention.direct`/`.ambient`,
keyed by `character_sheet_id`) in six queries total, none per character and none per row. It
deliberately never calls `InteractionQuerySet.visible_to` - that queryset's staff/player branches
return far more than one account's own waiting attention, which would make a badge meaningless and
disclose volume - and instead builds the count from rows already scoped to the account (directed
receipts/targets, and room-heard poses in scenes the account still participates in). An open scene
is attributed to a specific character two ways, UNIONed: pose authorship, and physical presence in
the scene's room right now (`ObjectDB.db_location_id`, since `CharacterSheet` shares `ObjectDB`'s
primary key) - the latter catches a character who has a `SceneParticipation` row from being present
when the scene opened or from joining a combat encounter (`add_present_as_co_owners`,
`ensure_scene_participation`) but has never posed there, who would otherwise never see the ambient
badge that scene produces (Finding 1, #3774 final review). Consumed by
`RosterEntryViewSet.mine`, which populates `MyRosterEntrySerializer`'s `unread_direct`/
`has_ambient_unread`/`attention_as_of_id` once per request via serializer context - the frontend's
`characterAttention()` (`frontend/src/game/attention.ts`) then adds each session's own live delta on
top of that server baseline.

The badge obeys the same privacy rules as the feed (#3751). A whisper counts only through the
`InteractionReceiver` row pinned to the account asking (`account=account`), so a character's next
player never inherits the old player's whispers as a badge. The target side counts only room-heard
poses (`room_heard_q()`), since a whisper writes a target row beside its receiver row. Faces the
account's blocks hide (`hidden_persona_ids_for_viewer`, staff bypass) are excluded from all three
queries, which costs one extra query for the block list.

### The one read gate (`InteractionQuerySet.readable_by`, #3751)

`readable_by(account, persona_ids=, since=)` is `visible_to` minus the faces the viewer's blocks hide,
and every read of an interaction goes through it: the interaction list and detail
(`InteractionViewSet.get_queryset`), every `/api/play/` surface built on that queryset (poses,
search, context, conversation and thread summaries, mark-read), a reply's parent chip
(`InteractionListSerializer._visible_parents`, so a blocked author's pose never leaks as a chip), the
scene highlight reel, the reply-target check (`thread_services`), the nomination check
(`progression/services/nominations.py`) and the combat outcome detail. `tools/lint_interaction_visible_to.py`
rejects a bare `.visible_to(` anywhere else, and the `read-gate-reviewer` agent covers the shapes a
lint cannot see (a count, badge or chip built from its own query). What decides a read is whether the viewer's account was there. A persona-presence grant (a
character they now hold was in the scene) counts only for what happened inside the account's own
`RosterTenure` on that character, so a roster character's next player reads none of the previous
player's private-scene poses, while an account that was in the scene (a `SceneParticipation` row, a
pinned writer or receiver) keeps its history. The REST detail has no object permission of its own
(`CanViewInteraction` was removed), so it opens exactly what the list shows.

Every arm of `visible_to` reads up to one day ahead of the clock and no further. The interaction
table has a partition for each month until the end of 2030, and a read with no upper bound makes
Postgres plan all of them. A new arm, or a new sub-query on the table, takes the same bound. A
filter on top of the gate matches lines by id (`pk__in`, as `relevant=1` does): joined to a table
with many rows for one line, the statement needs a `DISTINCT` and takes longer to plan than to run.

Deleting a line (`delete_interaction`) and marking it very private (`mark_very_private`) ask two
things (#5741): the line is this player's own, and the player still plays that character. The next
player of the character may do neither, and a player who has left may do neither. `InteractionQuerySet.written_by_player` finds
the lines a player wrote, and `of_party` adds the ones they were told. The account recorded on the line
decides. A line with no account recorded goes to the account whose tenure covers its time
(`in_own_tenure`, which reads share). Anyone else gets a 403.

An account-level block takes every character of either player out of the other's reads, live
lines, room list, `who` and `where` (`block_services.characters_hidden_from` and
`listeners_kept_from`, ADR-6074). A lifted block ends an hour later, and the same character cannot
be blocked again for `REBLOCK_COOLDOWN` after that. Staff read each block and its reason in admin.

Muted faces stay in:
their rows come back with the text blanked
(`get_content`), and the detail endpoint is the one deliberate reveal. The journeys in
`src/integration_tests/test_play_reader_authorization_journeys.py` hold each rule (block, mute,
VERY_PRIVATE, language, mask, inherited character) against list, detail, search, context,
conversation summaries and the top-bar badge.

---

## Scene participation and the threshold (#3867, ADR-0300)

Where a character stands is presence: the room's contents, the Here panel, the exits.
Whether they are in the scene is participation, and participation begins with the first
pose. It is read off the log, never stored: `world/scenes/participation.py`'s
`has_entered(scene, character_sheet_id)` and `entered_sheet_ids(scene)` answer from the
scene's own rows in `ENTRANCE_MODES` (pose, say, emit; whispers and mutters are directed
and enter nothing). A character present in the room without such a line stands at the
**threshold**: listed in the Here panel with a mark (`in_scene: false` on their
`room_state` entry; the viewer's own `viewer_entered: false` on the scene block), able to
see everything, and not addressable room-heard: `persona_can_receive`'s room-heard branch
requires presence and entry, and the tag refusal names it ("<name> has not joined the
scene yet."). A whisper, directed by construction, still reaches them. Leaving without
posing records nothing.

`SceneParticipation` answers a different question (admin co-ownership and read
membership) and is not consulted here. A scene that formalises around people already
posing takes their recent room lines in through `capture_prescene_interactions`, so they
are in at once and nobody silent is. An ephemeral scene keeps no log and has no threshold.

**Who took part is read off the log, never off the accounts (#5288).** A participation row
is per account, and one account can play several characters, so "every character of a
participating account" counted a second character who never posed. `ScenePersonaHandler
.took_part_sheets()` and `.took_part_personas()` (`world/scenes/persona_handlers.py`) return
the characters who posed (`entered_sheet_ids`); an ephemeral scene, which keeps no log, falls
back to the played characters standing in its room. Scene end's scene-scoped condition
expiry and attraction clearing, and the combat and entrance-flourish `at <name>` lookups,
read these. Deed witnesses are wider on purpose (#902): `scene_witness_personas`
(`world/societies/knowledge_services.py`) lists the personas that wrote an interaction, plus
the presented face of each participating account's character who stands in the scene's room
without posting. A second character on the account standing elsewhere is not a witness. An
ephemeral scene stores no interactions, so its witnesses are the faces of the played
characters standing in its room (`took_part_personas`).

## The entrance (#904, #2183, #3867)

The entrance is the first pose, not a toggle. `record_interaction` marks a writer's first
room-heard line in a scene `pose_kind=ENTRY` whatever the client sent, demotes any later
"entry" to standard, opens the ENTRANCE reaction window on it (#904; telnet entrances
included) and refreshes every occupant's `room_state` so the mark leaves the entrant's
row. One entrance per character
per scene makes the acclaim grant's earliest-`ENTRY` lookup correct by construction and
its per-scene dedupe a real rule (`world/magic/services/gain.py`). The composer shows the
entrance as a state before the first pose (`CommandInput.tsx`, `isEntrance` derived from
`viewer_entered`), with the technique attachment (#2183) beside it; the entry flourish
(`docs/systems/magic.md`) stays the entrant's own follow-up.

## GM narration of mechanical events (#4101)

Big mechanical moments (an Audere surge, an Audere Majora Crossing, a miracle, a death, a
resolved stake) used to fire with generic authored text and the GM running the scene got no
signal. `world.gm.models.GMPrompt` is one queue, carrying a `kind` (`GMPromptKind`): the
original #2183 confirm-only `dramatic_moment` kind, plus six **narration** kinds
(`audere_surge`, `audere_ultimate`, `crossing`, `miracle`, `death`, `stake_outcome`). Six
event sources (`world.magic.audere`, `world.magic.audere_majora`,
`world.magic.services.ultimates`, `world.worship.services`, `world.vitals.services`,
`world.stories.services.stake_resolution`) resolve their own authored or prepared text, then
call `world.gm.prompt_services.route_narratable_event(NarratableEvent(...))`. That function
asks `recipients_excluding_subject` which GMs opted in (per-`GMPromptGroup` filter via
`GMPromptFilter`, minus the event's own subject's currently-playing account via the
roster's `get_account_for_character`); with at least one recipient it creates one PENDING
`GMPrompt` per GM (sharing one `event_group` UUID) and returns them; with none it returns
`[]` and the **caller** delivers the resolved text unprompted, byte-identical to
pre-#4101 behavior. A scene that is no longer active prompts nobody (`prompt_recipients`
returns `[]` for it): its scene-end sweep has already run and nobody can narrate from it, so
an event that lands there (a Crossing accepted after its offer's scene finished) is
delivered unprompted.

### Narrating and closing a prompt

A GM narrates a prompt through an ordinary EMIT (room line) or PEMIT (private line, an
explicit receiver list) `Interaction`, created by `EmitAction`/`PemitAction` with a
`prompt` kwarg (telnet `emit prompt=<id> <text>` / `pemit/prompt <id>
<name>[,<name>...]=<text>`, or the web composer's two send buttons:
`NarrationComposer.tsx`, `POST /api/gm/prompts/{id}/narrate/`). A `GMPromptNarration` side
row (`(prompt, interaction)`, never one-to-one: a GM may narrate one prompt any number of
times) links the Interaction back to the prompt via
`world.gm.prompt_services.link_prompt_narration`.

**Ephemeral scenes refuse prompt narration (ruling RF-1).** An ephemeral scene stores no
Interaction, so a line could never be linked to its prompt and the close would release the
default on top of it. `narration_prompt_for` refuses a `prompt` narration whenever the
scene active where the GM stands is ephemeral, before anything is sent, and the prompt is left
as it was; the GM marks it done (which releases the prepared text) or narrates without the
prompt.

**A GM's narration never releases the prompt's authored defaults by itself (controller
ruling R6-1).** The room default and the private default go out independently, and only
once each, when the prompt's event CLOSES: explicitly dismissed, marked "done" after
narrating, or expired at scene end (`expire_scene_prompts`), never merely because a GM
narrated one leg. A first narration moves a PENDING prompt to NARRATED and leaves it open
for more lines (controller ruling R6-2: a NARRATED prompt stays in the GM's queue, listed by
both `visible_prompts_for` (REST) and `visible_prompts_for_location` (telnet), until closed).
Close is the one function, `dismiss_gm_prompt`, for both "nobody ever narrated this" and
"I'm done adding lines"; only the GM-facing label differs. Closing re-derives, fresh, which
leg(s) still need releasing from the linked `GMPromptNarration` rows (a room EMIT with no
receivers covers the room leg; an EMIT/WHISPER whose receivers include any persona of the
subject's character covers the private leg: coverage is by character, not persona, so a GM
who addressed the disguise face the subject wore still covers it, ruling RF-3), under a `select_for_update` lock on every sibling prompt of the same
`event_group`, in pk order (`_lock_siblings`). A dismiss racing scene-end's own sweep, or
two tabs closing the same prompt, serializes on that lock rather than double-sending. The
status every close and every link checks is the locked row's database value, read by that
same locking query, never a status already sitting on an identity-map instance.
Release itself (`release_prompt_defaults`) runs via `transaction.on_commit` (registered
`robust=True`: Django logs a delivery error with its traceback and it cannot abort whatever
committed the close, such as the rest of `finish_scene_full`), against the
prompt's own `scene` (never one re-derived from the character's current location), and
only once every sibling GM's own copy of the event has also reached DISMISSED.

### The frozen subject face

`GMPrompt.subject_persona` (nullable FK, `SET_NULL`) freezes the persona the event's subject
was presenting as at the moment `route_narratable_event` ran (`active_persona_for_sheet`,
resolved once per event, shared by every addressed GM's own copy). A later persona switch
(removing a disguise, wearing a different mask) never rewrites what an already-routed or
already-narrated prompt says about who it concerns. Null when no character sheet was
attached at event time (a scene-less `stake_outcome` prompt) or the persona was later
deleted.

The player-facing `narrates` field on `InteractionListSerializer` (a
`NarratedEventPayload`: `prompt_id`, `kind`, `kind_label`, and, only when
`subject_persona` is set, `subject_name`/`subject_persona_id`) names this frozen persona
through the feed's own per-viewer persona display map
(`_persona_display_map`/`build_persona_display_map`), the same masking every other name on
the feed goes through: never the subject's current or primary face. When there is no
frozen persona, the payload carries `kind`/`kind_label` only; it fails closed to that, never
to a bare unmasked name. The live WebSocket push (`world.gm.prompt_services
.narrated_event_payload`, peeked from the `cached_prompt_narrations` link cache seeded
synchronously by `link_prompt_narration`, never a query on the hot path) carries the same
unmasked `subject_name`/`subject_persona_id` the REST serializer then overrides per viewer;
there is no per-viewer concept on the live push today, same as every other field on that
frame.

### Delivering and viewing a prompt

`notify_gm_prompt` pushes a new prompt to its addressed GM (a `dramatic_moment` has no
addressee, so it goes to every GM of its scene who has not muted the group, once
`maybe_suggest_dramatic_moments` commits the row): a `gm_prompt` WS frame
(`{prompt_id, scene_id, kind}`, `web.webclient.message_types.WebsocketMessageType.GM_PROMPT`,
`frontend/src/hooks/types.ts`'s `GM_PROMPT`) for a web session, one formatted telnet line for
a non-web session. `GET /api/gm/prompts/?scene=<id>` (`GMPromptViewSet`) and telnet `gm
prompts` both read `visible_prompts_for`/`visible_prompts_for_location`, the one visibility
source for every listing surface: narration kinds show only to their addressed GM (this
scene, or scene-less: a `stake_outcome` prompt follows its Lead GM anywhere), gated on
`GMPromptFilter`; `dramatic_moment` keeps the original #2183 scene-GM/owner/staff gate.
`POST .../{id}/confirm/` / `.../dismiss/` / `.../narrate/` dispatch by `GMPrompt.kind`
(`ConfirmDramaticMomentSuggestionAction`/`DismissDramaticMomentSuggestionAction` for
`dramatic_moment`, `DismissGMPromptAction`/`EmitAction`/`PemitAction` for the narration
kinds). A chosen-receiver ("Chosen people") narration additionally requires the receiver be
physically present: `narration_location_for` (the prompt's own scene location, falling back
to the actor's current room for a location-less Battle scene or a scene-less prompt) plus
`present_characters_in_room`, one batched query, shared by the REST serializer and telnet's
`gm prompt send`.

**Decision prompts (#4354, ADR-4354-A).** `STANDOFF_CAUSE` is a decision kind
(`DECISION_PROMPT_KINDS`): addressed to one GM like a narration kind (visibility reads
`ADDRESSED_PROMPT_KINDS`), but resolved by `gm_standoff_confirm`/`_hold`/`_override` instead of
narrated or dismissed. `POST .../confirm/` branches on kind; `.../hold/` and `.../override/`
(`{reason}`, required) are standoff-only. The row carries `standoff_group_name`,
`standoff_cause_label`, `standoff_reason` and, once decided, `resolution_note`. Scene end
closes any still pending. See `docs/systems/standoffs.md`. `BEING_ANSWER` (#4333 slice 4) is
the second decision kind: a scene-less prompt to a stewarded being's table GM, answered from the
table page (`/api/worship/steward-prompts/{id}/answer/`) or telnet `gm prompt answer`; its queue
row carries `being_answer_summary` and `being_answer_table`, and `dismiss` (`dismiss_gm_prompt`)
draws one of the being's authored answers instead of releasing default lines. A rite
performed in a GM-run scene (#4333 slice 5) raises the same kind with the scene set and
`rite_performance` instead of `pledge`: its row carries `being_answer_live`, the panel opens in
the queue (`/api/worship/live-answers/{id}/`), and dismissing sends nothing. See
`docs/systems/worship.md`.

**Who the queue says it concerns (ruling RF-2).** A queue row's `subject_name` and
`subject_persona_id` come from the frozen `subject_persona` (falling back to the subject's
primary persona, and to no name at all if even that is missing), resolved for the page by
`prompt_subject_names` through `build_persona_display_map`. The addressed GM, a GM of the
scene and staff resolve as universal discoverers, so a mask reads `"<mask> (<real>)"`; any
other viewer of the row (a scene co-owner looking at a dramatic moment) gets exactly what the
feed would show them. Telnet `gm prompts` uses the same function, and labels a
dramatic-moment row with the `moment confirm|dismiss <id>` verbs that resolve it.

**Telnet parity:** `gm prompt send <id>` narrates whichever of the two authored defaults
(room, private) isn't already covered (`prompt_narration_coverage`, re-derived fresh, never
re-computed differently from what a close reads) through the linked `EmitAction`/
`PemitAction`, then closes the prompt. Every line it sends is covered by the time the close
runs, so a GM using `send` never needs a separate `done`. `gm prompt dismiss|done <id>`
close directly. See `src/commands/CLAUDE.md` for the full command grammar.

**Composer (`NarrationComposer.tsx`, demo Screen 2):** each send button fixes its own
audience. "Send to the room" (room EMIT) and "Send privately"/"Send as is" (PEMIT to the
chosen people) are two independent sends, not a single audience toggle (ruling R10-1); the
people picker only edits who "Chosen people" means for the private send. A failed send
keeps its own draft and leaves the dialog open so the GM can retry or make the other send.

Full model reference (fields, migrations, prepared-text layering): `docs/systems/magic.md`'s
"GM Prompt Queue" section; decision record: ADR-4101.

## Scene Administration (#1445)

**Source:** `src/world/scenes/scene_admin_services.py`, `src/actions/definitions/scenes.py`,
`src/actions/definitions/rounds.py`, `src/commands/scene.py`

### Co-ownership model

All characters **present in the room at scene creation** become co-owners (`is_owner=True` on
their `SceneParticipation`). Latecomers who join after the scene has started are non-owner
participants — they cannot inadvertently acquire admin rights by entering a room mid-scene
(anti-grab rule). A GM or staff character bypasses the ownership check entirely; they can
administer any scene regardless of participation. Co-ownership is the admin question only:
whether someone is *in* the scene is read off the log (see "Scene participation and the
threshold", #3867).

### Permission helper

```python
from world.scenes.scene_admin_services import actor_can_administer_scene

# True if actor may administer the scene (finish it, change round mode, etc.)
actor_can_administer_scene(actor, scene) -> bool
```

Authorization tiers (first match wins):

1. `actor.is_story_runner` — `GMCharacter` and `StaffCharacter` set this to `True`
   (`src/typeclasses/gm_characters.py`); no account lookup is performed.
2. The actor's controlling account is a staff user (`account.is_staff`).
3. The actor's controlling account has `is_owner=True` on a `SceneParticipation` row for
   this scene.
4. The actor's controlling account has `is_gm=True` on one. The web's finish endpoint
   admits the same accounts through `IsSceneGMOrOwnerOrStaff`. Its round-mode endpoint runs
   `SetRoundModeAction`, which calls this helper.

`actor_owns_scene(actor, scene)` is the first three tiers alone. Truncating the poses
captured before a scene uses it.

```python
from world.scenes.scene_admin_services import resolve_actor_account

# Return the controlling AccountDB for actor (PC tenure path), or None for GM/Staff/NPC.
resolve_actor_account(actor) -> AccountDB | None
```

### Service functions

```python
from world.scenes.scene_admin_services import add_present_as_co_owners

# Mark every present character with a controlling account as a scene co-owner.
# Walks room.contents; skips NPCs, props, and characters without a controlling account.
# Called by StartSceneAction immediately after scene creation.
add_present_as_co_owners(scene, room) -> None
```

```python
from world.scenes.scene_admin_services import finish_scene_full

# Full scene-finish orchestration. Idempotent: returns at once on a finished scene.
# Every step and its order is listed in the function's docstring.
# The one path a room's scene ends by, a completed event and an emptied room included (#5774).
# A fight or duel does not end its scene. Telnet players in the room are told in a line of text.
finish_scene_full(scene, by_account=None) -> None
```

```python
from world.scenes.round_services import maybe_finish_empty_scene

# Auto-close (#1361): finishes room's active scene via finish_scene_full if no
# PC other than `leaving` remains in room.contents. No-ops if no active scene.
# Skips a scene with a live CombatEncounter/Battle attached (that scene's
# lifecycle belongs to the encounter/battle outcome, not room emptiness — and
# such scenes lack the account/participant data finish_scene_full needs).
# Called from Room.at_object_leave (walking out) through finish_scene_walked_out_of, and
# from finish_empty_scene_after_wait once its wait is over.
maybe_finish_empty_scene(room, *, leaving=None, played_only=False) -> None
```

```python
from world.scenes.round_services import (
    end_scene_left_to_a_stranger,
    finish_empty_scene_after_wait,
    finish_scene_walked_out_of,
    wait_on_scenes_left_running,
)

# A character who leaves the game (a lost connection, a page loaded again, quitting) does
# not end the scene at once: maybe_finish_empty_scene is asked about the room after
# EMPTY_SCENE_WAIT_SECONDS (120). The wait is kept in memory, as a mark on the room, so
# only the latest departure's timer counts, and only for the scene it was started for. The
# mark stays when the scene goes on, because it holds the players who left during that scene.
# A server start forgets it. No table. The end of a wait leaves the scene of an ACTIVE event
# alone, because the event cannot start again, unless a player walked out during the wait.
# Otherwise complete_event finishes it. Deleting a room ends
# its scene (Room.at_object_delete, end_scene_of_deleted_room), because nobody can come back.
finish_empty_scene_after_wait(room, left: AccountDB | None) -> None
# Walking out ends an empty scene at once, but a character nobody plays never ends the scene
# of an ACTIVE event by leaving. While a wait runs, the wait decides instead:
# somebody whose page is loading may be back in a moment.
finish_scene_walked_out_of(room, leaving) -> None
# Called from at_server_start: timers die with a server, so every running scene's room
# gets the wait again, and only a character with a session holds it there (a killed server
# leaves characters on the grid). A scene nobody comes back to then ends.
wait_on_scenes_left_running() -> None
# Called when somebody who plays a character walks in (Room.at_object_receive), enters the
# game (Character.at_post_puppet) or is put there with no walk (Character.place_directly_in,
# a deeper dream). A pose makes its writer a participant, who reads the whole log, so a
# stranger who is alone in the room of a private scene ends it. No stranger is a participant,
# a player who left the game there while the scene ran (EmptySceneWait, the mark on the room,
# names the scene and holds their accounts), a guest of the scene's event, or whoever may
# read a line of it. A public scene and a scene with no line kept go on. A running event's
# scene ends here too: its guests can begin another one, and the stranger reads nothing of
# theirs.
end_scene_left_to_a_stranger(room, arriving) -> None
```

### GM enrollment (#2113)

`SceneParticipation.is_gm` is the single predicate every GM-combat surface gates on
(`Scene.is_gm`, `_actor_may_gm_encounter` in `actions/definitions/gm_combat.py`,
`IsEncounterGMOrStaff`/`can_view_encounter_effects` in `world/combat/permissions.py`). Before
#2113 the only production writer was the crossover-event path
(`_enroll_lead_gm_on_scene`, `world/stories/services/crossover.py`, untouched by this work) — an
ordinary trust-tier GM (the #1999/#2000 GMLevel ladder) running their own table's session never
got flagged. Two writers now cover the gap:

```python
from world.scenes.scene_admin_services import enroll_present_table_gms

# Auto-flag is_gm=True for any present account that owns an ACTIVE GMTable AND has at
# least one OTHER present character whose active persona holds an active
# GMTableMembership on that same table. Bare table ownership is not enough — a GM
# merely passing through a stranger's room must not auto-become that scene's
# adjudicator. Idempotent (update_or_create); never flips is_gm back to False.
enroll_present_table_gms(scene, room) -> None
```

Called from `StartSceneAction.execute()` right after `add_present_as_co_owners` (new scene),
on the mid-scene join branch (existing scene), and by `Room.at_object_receive` for every
character who arrives while a scene runs. So the GM runs the scene whoever was in the room first:
a GM who starts a session from the event's page and walks in, or who begins the scene alone and
waits for the players.

A check such a GM calls is answered from `CheckCallPromptCard`, on the scene's page and on the
game page, where the players are.

**`GrantSceneGMAction`** (`key="grant_scene_gm"`, `src/actions/definitions/scenes.py`) is the
fallback for cases auto-detection can't reach (pickup games, guest players, an Assistant GM the
scene owner wants to co-adjudicate). Gated: the actor must already administer the scene
(`actor_can_administer_scene`) and the named, present target account must hold a `GMProfile`
(any level — approval is itself the trust gate, no `GMLevel` tier check here).
`update_or_create`s the target's `SceneParticipation.is_gm=True`. Telnet: `scene gm <name>`
(`CmdScene`, `src/commands/scene.py`). Web reaches the same Action through the generic
available-actions dispatcher (mirrors `set_the_stage`); a minimal "Grant GM" control lives next
to the co-owner list in `SceneHeader.tsx`, visible only when `actor_can_administer_scene` is true
for the viewer.

### Session prep: Run Beat (#3425)

`Scene.running_beat` (FK → `arxii.Beat`, nullable, SET_NULL) is the first-class "this scene is
running this beat" pointer — see `stories.md`'s "Session prep" section for the full
`BeatOpponentLine`/`BeatStagedTemplate`/`RunBeatAction`/`GMListRunnableBeatsAction` contract.
Written only by `RunBeatAction` (`src/actions/definitions/gm_story.py`); cleared by
`finish_scene_full`. Exposed on `SceneListSerializer` (and so on `SceneDetailSerializer`,
which inherits it) as `running_beat` (`{id, risk, clock_size}`, GM/staff viewers only -
mirrors `viewer_can_gm`'s gate; every other viewer gets `null`). Web surface: the
`GMAdjudicationPanel`'s "Run Beat" tab (`frontend/src/scenes/components/GMAdjudicationPanel.tsx`)
authors it; the running beat's authored material then rides the GM story rail (#3434,
`GET /api/scenes/{id}/gm-rail/`, see "API Endpoints" above) for referee-time reference.

### Scene clock (#3567)

An authored countdown on the beat a scene is running - see `stories.md`'s "Scene
clock" (in the Run Beat section) for the full model/lifecycle. `RunBeatAction`
opens a `SceneClock` (`world.scenes.clock_services.start_scene_clock`) when
`beat.clock_size > 0`; it fills from two sources:

- **Combat round starts** - `begin_declaration_phase` (`world.combat.services`)
  ticks the running beat's clock by 1 every round via `tick_scene_clock`. Battle
  rounds (`begin_battle_round`, `world.battles.services`) never call
  `begin_declaration_phase`, so a staged battle's own rounds do **not** tick the
  clock.
- **The GM's `advance_clock` gesture** (`AdvanceClockAction`, `actions/definitions
  /gm_story.py`) - spends an explicit `by` tick count; telnet `story clock [n]`,
  web the GM story rail's Advance button.

`tick_scene_clock` runs in the caller's own transaction: it stamps the clock
FILLED and closed there, but schedules the beat's EXPIRED completion with
`transaction.on_commit` rather than completing inline - a lock-then-check
callback (`_complete_filled_clock_beat`) that re-verifies the beat is still
UNSATISFIED before calling `complete_beat_expired`, so a later failure in the
same round pipeline can never roll back a completion already broadcast to
players (ADR-0264). `finish_scene_full` closes (`SCENE_ENDED`, no completion)
every clock opened **in that scene** via `close_scene_clocks` - a battle
scene's own clock row (same beat, different `scene` FK) survives its GM table
scene finishing, and vice versa, since both share the beat-keyed clock but each
opened their own row.

`SceneDetailSerializer.clock` (`SceneClockSerializer`, `{size, filled}`) is the
player-visible face - visible to **every** viewer, unlike `running_beat` above:
it names no beat and no consequence, only how much time is left (#3567 Decision
4). `get_clock` resolves the scene's running beat (`running_beat_for_scene`)
and its open `SceneClock` (`open_clock_for_beat`); `null` when the scene runs
no beat or that beat has no open clock (including `clock_size == 0`). Frontend:
`SceneClockPips` (`frontend/src/scenes/components/SceneClockPips.tsx`) renders
one pip per tick, filled pips first, mounted from `SceneHeader.tsx` whenever
`scene.clock` is non-null. The GM story rail additionally shows the beat's
*authored* `clock_size` (`rail.beat.clock_size`, distinct from the live
`scene.clock.filled`/`size` pair) alongside an Advance control when a clock is
running.

### Declared-risk badge (#3433)

`SceneDetailSerializer.declared_risk` is the **player-visible** sibling of the GM/staff-gated
`running_beat` field above - a `SerializerMethodField` carrying the `RenownRisk` tier string
only, never the beat's id/name/internals. No new model, no migration. Precedence chain:

1. `scene.running_beat.risk` (#3425) - set while a beat is actively run.
2. else the scene's active (not-yet-completed) `CombatEncounter.story_beat.risk`
   (`scene.combat_encounters.filter(completed_at__isnull=True)`, mirroring the accessor in
   `round_services.py`'s active-encounter check).
3. else the scene's PENDING `DecisiveCheckMarker.beat.risk` (one PENDING marker per scene by
   constraint, see "Decisive checks" below).
4. else `null` - no badge.

`RenownRisk.NONE` also resolves to `null`: undeclared risk is not the same as "safe," so nothing
renders rather than implying a false all-clear. **Reads `story_beat.risk` (`RenownRisk`, the
narrative stakes tier) - never `CombatEncounter.risk_level`** (the unrelated `RiskLevel` enum
that drives the combat acknowledgement gate; a same-named field one hop away on the same model).
Query cost: `select_related` on the encounter/marker hops; scoped to `SceneDetailSerializer`
only (not the list serializer) since the detail view is single-object but a list view would pay
an extra query per row for the encounter/marker fallback lookups.

Web surface: `SceneHeader.tsx`'s `DeclaredRiskBadge`, mounted beside the existing "In Combat"
badge, `data-testid="scene-header-risk-badge"`, copy `"<TIER> stakes"`. Tier maps to the existing
`Badge` variants by severity (`low` → outline, `moderate` → secondary, `high` → default,
`extreme` → destructive) rather than introducing a new badge component or variant. Per-check
stakes tags were considered and rejected (2026-08-29 ruling) - stakes consent already happens at
beat activation via the boundaries/stakes-contract flow, so a header-only read of authored data
is the whole surface; no per-roll noise.

**"What is wagered" panel (#3561).** The badge is now a toggle: clicking it opens a small
panel (`data-testid="scene-header-stakes-panel"`) polling `GET /api/scenes/{id}/stakes-summary/`
(see "API Endpoints" above) and listing each stake's `player_summary` + severity label plus
the effective risk - the player-visible half of the contract, at the same opt-in moment
[stakes.md](stakes.md)'s "Opt-in & Visibility Surfaces" section describes. Branch contents
(what a WIN/LOSS/WITHDRAWAL actually does) are never part of the payload.

### Room art backdrop (#3556)

`SceneDetailSerializer.art_url` threads the scene room's art onto the scene page. No new
authoring surface and no model change - it delegates straight to
`world.locations.services.resolve_area_art` (the room's own `ObjectDisplayData.thumbnail`
first, else the nearest ancestor area's `Area.art`, #3477), the same read side the
world-builder already uses. `null` when the scene has no location or neither the room nor
any ancestor area designates art.

Web surfaces (both render-or-vanish - no image, no backdrop, never a card):

- `SceneHeader.tsx` renders it as a full-bleed banner behind the title/badges
  (`data-testid="scene-header-backdrop"`), scrimmed by a `bg-gradient-to-t
  from-background via-background/85 to-background/40` overlay (theme tokens only) so
  text stays legible over any art.
- `TacticalMap.tsx` (`frontend/src/areas/components/`) takes an optional `artUrl` prop,
  rendered as a dimmed backdrop (`data-testid="tactical-map-backdrop"`, `bg-background/70`
  scrim) behind the node graph; `SceneTacticalMap.tsx` is the only caller that passes it
  (`scene.art_url`). Position nodes already render on opaque `bg-card` boxes, so their
  legibility is unaffected either way. The React Flow dot `<Background>` is skipped when a
  backdrop is present (the dots and the art fought visually) and restored otherwise - so
  `CombatTacticalMap.tsx`, which never passes `artUrl` (since #4670 it draws `BattleMap`, not `TacticalMap`), renders byte-identical to before.

### Lifecycle Actions

**`StartSceneAction`** (`key="start_scene"`, `src/actions/definitions/scenes.py`)

Creates a scene in the actor's current room via `ensure_scene_for_location`, then calls
`add_present_as_co_owners` and `enroll_present_table_gms` so every present PC is a co-owner and
any table-owning GM with a present member is auto-flagged `is_gm`. If an active scene already
exists, the actor is recorded as a non-owner participant and `enroll_present_table_gms` runs
again for the room. Ungated — any character may invoke it.

**Web convergence (#3069):** `SceneViewSet.perform_create` (`src/world/scenes/views.py`) dispatches
`StartSceneAction().run(actor=actor)` — the same seam `RoomPanel`'s "Start Scene" button and
telnet's `scene start` both now go through, instead of a bespoke `Scene.objects.create` that
always defaulted `privacy_mode` to PUBLIC and enrolled no one but the requester. The actor is
resolved from the requesting account's active roster tenure (not a live Evennia puppet session,
which a plain web request need not have), and a `location_id` the actor isn't standing in is
rejected — the action only ever acts on `actor.location`. Reposting to an already-active room
joins the actor as a participant (201, same scene id) rather than erroring, matching telnet's
"already active" idempotence; an account with no active character gets a clean 400.

**`SetScenePrivacyAction`** (`key="set_scene_privacy"`, `src/actions/definitions/scenes.py`)

Makes the running scene in the actor's room public or private. Gate:
`account_can_gm_scene` (this scene's GM, an owner, or staff). A GM with no part in the scene is
refused, though `FinishSceneAction` lets them end it. Read access is worked out from `Scene.privacy_mode` on every read, so the
change covers the poses already written: made public, anyone may read them; made private, only
staff and the people who took part. The Narrator tells the room, and that line stays in the log.
Refused for an EPHEMERAL scene, and for a private scene in a publicly-listed room (#1287). The
room panel shows the scene's privacy and carries the button.

**`FinishSceneAction`** (`key="finish_scene"`, `src/actions/definitions/scenes.py`)

Finishes the active scene in the actor's room. Gated by `actor_can_administer_scene` — only
a GM character, staff account, scene co-owner, or the scene's GM succeeds. Delegates to `finish_scene_full`
for full orchestration.

### Pre-scene RP capture (#3069 sub-item 4)

`record_interaction` writes `scene=None` when no active scene exists at the room
(`interaction_services.py`) — organic lead-in RP is common before anyone remembers to hit
"Start Scene." Tehom's ruling (2026-08-08): on scene start, capture the prior unattached
interactions of the people who are IN the new scene by default; anyone NOT in the new scene
needs explicit consent first; the starter gets truncate/cutoff controls. All of it lives in
`world/scenes/precapture_services.py`, wired into `StartSceneAction.execute()`'s new-scene
branch (right after `enroll_present_table_gms` — see above) so telnet and web converge on the
one call site (post-#3074).

**Capture** — `capture_prescene_interactions(scene, room, starter)`:

- Candidates: `Interaction.objects.filter(scene__isnull=True, timestamp__gte=scene.date_started
  - PRECAPTURE_WINDOW, timestamp__lt=scene.date_started)`, written in the scene's own room
  (`_lines_before`, shared with the accept-time query). `PRECAPTURE_WINDOW` (24h) is an
  implementation constant, not a tuning knob — it only keeps the candidate list sane; truncation
  is the real cutoff mechanism.
- **The room** (#5774) is `Interaction.room`, or the room of `Interaction.place` for a line spoken
  at a place. A line that holds neither joins no scene: a whisper, which records no room, or a line written
  before the column existed.
  A line from another room is never gathered, and its writer is not asked. "Present" is resolved by
  the candidate's pinned `writer_account` (#1219 party identity) matching an account controlling a
  present, sheeted character (the same room walk `add_present_as_co_owners` does).
- A present author's candidates attach immediately (`interaction.scene = scene`). Everyone else
  gets one `PrecaptureConsentRequest` row per (scene, account) — never per interaction; nothing
  attaches until they accept.
- **Across a block or an IC mute** (#5846): every character whose lines the request would take is
  judged against the starter. When one of them is closed, the player is not asked and none of
  their lines are taken. The request row does not store the starter, so accepting could not tell
  that character's lines from the others.
- A candidate with no `writer_account` (pre-#1219 rows, or an account-less NPC-only persona) is
  skipped outright — left unattached, never guessed into either bucket.

**Consent** — `world/scenes/precapture_models.py`'s `PrecaptureConsentRequest` (`scene`, `account`,
`status` reusing `ActionRequestStatus` PENDING/ACCEPTED/DENIED — the same three-state vocabulary
`SceneActionRequest` already uses in this app). `respond_to_precapture_consent(request,
accept=...)` re-derives the exact same candidate window from `request.scene.date_started` (no
window needs to be stored on the row) and attaches on accept, or simply leaves everything
unattached on decline — a declined or ignored (never responded) request reads identically as
"stays unattached," so there is no timeout/expiry sweep to build.

Telnet and web share ONE consent surface: `world/scenes/precapture_offer_handler.py`'s
`PrecaptureConsentOfferHandler` registers with the generic `commands.offer_registry` (the same
`accept <keyword>` / `decline <keyword>` routing `SoulfrayPendingHandler`/`OrgInviteHandler`
already use — see `world/scenes/apps.py`), giving telnet `accept precapture` / `decline
precapture` for free. The web surface is `PrecaptureConsentRequestViewSet`
(`/api/precapture-consent-requests/`, list = the account's own pending requests with a
`candidates` preview of exactly what would attach — **the requester's own content only**, per
the privacy invariant below — plus `POST .../respond/`), backed by
`frontend/src/scenes/components/PrecaptureConsentNotifier.tsx` (a site-wide toast, mirroring
`DuelChallengeNotifier`; no character-session resolution needed since the ask is account-level,
not persona-targeted).

**Privacy invariants:** a non-member's interactions never appear in the scene log before they
accept (`scene` stays `None` until then); the consent preview shows only the requester's own
candidate interactions; declining reveals nothing to the scene or its participants.

**Truncation** — the starter (or staff)'s cutoff control, gated by `actor_owns_scene`
via the new `TruncatePrecaptureAction` (`key="truncate_precapture"`). "Pre-scene-captured" needs
no separate flag: the captured lines are simply `scene.interactions.filter(timestamp__lt=
scene.date_started)` — a live in-scene pose is always recorded with `scene` already set at write
time, so its timestamp is always `>= date_started` by construction; only capture ever backdates a
pose's `scene` FK below that line, and it never rewrites the original timestamp. Truncating
("start scene from here") detaches (`scene=None`, never deletes) every captured pose before the
chosen one. Web: `POST /api/scenes/{id}/truncate-precapture/` (`{interaction_id}`) plus `GET
/api/scenes/{id}/precapture/` for the listing, both `IsSceneOwnerOrStaff`-gated. The listing
(`list_precaptured`) holds only room-heard lines (`room_heard_q`), so table talk or a private line is
never in it, and a line left out of it is not counted among the dropped (#5695). Surfaced by
`frontend/src/scenes/components/PrecapturePanel.tsx` on `SceneDetailPage` (owner-only). Telnet:
`scene capture` lists (1-indexed), `scene capture <n>` truncates before the nth pose
(`commands/scene.py`) — `TruncatePrecaptureAction` resolves an explicit `scene_id` kwarg first
(the web path, since the starter may have long since walked away from the room) and falls back to
the actor's current room's active scene otherwise (the telnet path).

### Round-mode service — active_round_for_room

```python
from world.scenes.round_services import active_round_for_room

# Return the active (non-completed) SceneRound for a room, or None.
# Relies on the one-active-scene-round-per-room DB constraint, so .first() is
# unambiguous.  Public service — promoted from the private _active_round_for_room
# helper that was previously inlined in SetRoundModeAction (#1467).
active_round_for_room(room) -> SceneRound | None
```

### Round-mode control

```python
from world.scenes.round_services import set_scene_round_mode, RoundModeError

# Apply mode and/or knob changes to scene_round in-place.
# Guard (raises RoundModeError):
#   - Leaving STRICT while pending non-immediate declarations exist is blocked;
#     caller must force-resolve first. (#1466 removed the DANGER-specific block —
#     a danger round is an ordinary STRICT round whose mode/knobs are settable.)
# Only supplied (non-None) fields are written (update_fields pattern).
set_scene_round_mode(
    scene_round,
    *,
    mode=None,                   # SceneRoundMode value (OPEN/POSE_ORDER/STRICT)
    advance_quorum_pct=None,     # int — quorum % to advance the pose-order round
    max_actions_per_round=None,  # int — per-participant action cap per round
    per_target_repeat_lock=None, # bool — block repeat targeting of the same persona
) -> SceneRound
```

**`SetRoundModeAction`** (`key="set_round_mode"`, `src/actions/definitions/rounds.py`)

Changes the mode and/or knobs of the active scene round. Guard order in `execute()`:

1. Actor must be in a room.
2. The room must have an active scene (requires scene context — start one first).
3. The actor must be a scene admin per `actor_can_administer_scene`.
4. The room must have an active round to modify.
5. While somebody in the round is in danger, the actor must be the scene's GM or staff (#5034).
6. `set_scene_round_mode` validates the mode transition (STRICT-exit blocked by pending deferred
   declarations).

`costs_turn = False` — mode changes do not consume a round action.

**`StartRoundAction`** (`key="start_round"`, `src/actions/definitions/rounds.py`) — extended
in this feature: if any knob override (`mode`, `advance_quorum_pct`, `max_actions_per_round`,
`per_target_repeat_lock`) is supplied, the actor must be a scene admin before the round is
created with those overrides applied at creation time.

### Telnet command — `CmdScene`

**Source:** `src/commands/scene.py`

```
scene                                     — show active scene + round status
scene status                              — same
scene start [name]                        — StartSceneAction (name optional)
scene finish                              — FinishSceneAction
scene privacy public|private              — SetScenePrivacyAction
scene round [open|pose_order|strict]      — SetRoundModeAction; any knobs optional
         [quorum=<pct>] [cap=<n>] [lock=on/off]
scene decisive <beat-id>                  — MarkDecisiveCheckAction (#1748)
scene decisive cancel                     — cancel the pending decisive marker
scene decisive status                     — show pending decisive marker
```

Example: `scene round strict quorum=70 cap=2 lock=on`

No business logic lives in `CmdScene` — all routing is delegated to the Actions above.
Mode tokens (`open` / `pose_order` / `strict`) are mapped to `SceneRoundMode` values by
`_parse_round_args`. Lock values: `on` / `true` / `yes` / `1` → True; anything else → False.

#### Decisive checks (#1748)

A GM may mark the next graded social check in a scene as **decisive** for a
linked `Beat` (predicate type `OUTCOME_TIER`). When that check resolves, its
`CheckOutcome` propagates to `record_outcome_tier_completion` — the same seam
combat encounters and mission completions use. Marker creation also activates
stakes contracts on the scene's staked beats (the freeform-scene equivalent of
encounter creation). See ADR-0128.

### Web endpoint

`POST /api/scenes/{id}/set-round-mode/` — coarse-gated by `IsSceneGMOrOwnerOrStaff`; the
authoritative permission check runs inside `SetRoundModeAction`. The viewset resolves the
requesting account's active character as the action actor so that telnet and web converge on
the same `action.run()` seam. Returns the updated scene detail on success.

### Web round-mode control — RoundSettingsDialog (#1467)

`RoundSettingsDialog` (`frontend/src/scenes/components/RoundSettingsDialog.tsx`) is the
React-side parity for `scene round` (telnet, #1445).

**Gate:** rendered only when `scene.viewer_can_gm && scene.is_active`; matches the backend
`IsSceneGMOrOwnerOrStaff` coarse gate on `POST /api/scenes/{id}/set-round-mode/`.

**Behaviour:**
- When `scene.active_round` is `null` (no active round), the dialog body shows an
  informational message; Save is disabled.
- When a round exists, the dialog exposes mode (Select), advance quorum % (Input),
  max actions per round (Input), and repeat-target lock (Switch). All controls are
  editable for every round, including danger rounds — since #1466 a danger round is an
  ordinary STRICT round and `set_scene_round_mode` accepts knob/mode changes for it like
  any other round (web/telnet parity, #1328, #1476). While somebody in the round carries a
  danger condition, `SetRoundModeAction` takes changes only from the scene's GM or staff, as
  `EndRoundAction` and `ForceResolveRoundAction` do (`round_holds_danger`, #5034). The one in
  danger cannot leave the round (`peril_rides_on`), and a new danger seats them again if they had
  left (`seat_in_round`, which `JoinRoundAction` uses too). When
  `active_round.is_danger` is true the dialog shows a note that says so; it does **not** lock
  anything itself.
- On Save, dispatches `useSetRoundMode` → `POST /api/scenes/{id}/set-round-mode/` with a
  `SetRoundModePayload`; closes the dialog on success.

**Wire-point:** `RoundSettingsDialog` is rendered by `SceneHeader.tsx` alongside the
Edit and End Scene buttons.

**Read-side serialization:** `SceneDetailSerializer` exposes `active_round` as a nullable
nested field serialized by `SceneRoundSerializer` (read-only). Fields:

| Field | Type | Notes |
|-------|------|-------|
| `mode` | string | `SceneRoundMode` value (`open` / `pose_order` / `strict`) |
| `advance_quorum_pct` | int | % of distinct actors needed to advance a POSE_ORDER round |
| `max_actions_per_round` | int | Per-participant action cap per round |
| `per_target_repeat_lock` | bool | Block repeat targeting of the same persona |
| `status` | string | `RoundStatus` value |
| `round_number` | int | Current round counter |
| `is_danger` | bool | Derived: `True` when `start_reason == DANGER` |

`active_round` is `null` when the scene has no location or no active round exists.

The `is_danger` field remains a read-side hint: the dialog uses it only to show the
informational note above, never to disable controls (#1476 cleared the old danger lock).

### Web GM adjudication panel — GMAdjudicationPanel (#3070)

Before this, the GM adjudication toolkit (`gm_invoke_check`/`gm_award_progression`/
`gm_apply_condition`/`set_situation`/`place_challenge` — see
[the adjudication toolkit](gm.md#adjudication-toolkit)) had zero web callers: a GM had to type
`gm ...` into the scene composer, which poses the text to the room as an IC line instead of
running the action.

`GMAdjudicationPanel` (`frontend/src/scenes/components/GMAdjudicationPanel.tsx`) closes
that gap. **Gate:** the panel is for whoever `scene.viewer_can_gm` names, and it shows only
the tabs the server would accept. The character's available actions carry one entry for each
tool whose own prerequisites pass (`_gm_tool_actions`, `actions/player_interface.py`), so no GM
level is written in the page. With no entry there is no panel, and a player who only started
the scene has no GM tab in the fight rail either. The generic action menus leave these entries
out (`isMapOnlyAction`). A new tab needs its action in `_GM_PANEL_TOOL_KEYS` and in
`GM_TOOL_ACTION_KEYS` (`combat/roundActionHelpers.ts`), which that filter reads.

**Dispatch seam:** these actions carry no `ActionTemplate`; the listing above only says which
of them would be accepted. The panel builds its `ActionRef`s directly and fires
them through the plain REGISTRY REST path (`useDispatchPlayerAction` ->
`POST /api/actions/characters/{id}/dispatch/`), mirroring `PersonaContextMenu.tsx`'s
pre-existing `challenge`/`identify` items.

**Target resolution:** the REST dispatch path (`dispatch_player_action` ->
`_dispatch_registry`) does no ObjectDB resolution of its own, and neither does the websocket
inputfunc. `_resolve_gm_target`
(`actions/definitions/gm_adjudication.py`) now resolves the `target` kwarg from either
an already-resolved `ObjectDB` (telnet) or a plain int pk; the panel's participant
picker reads `scene.personas[].character_sheet` (a `CharacterSheet`'s pk equals its
owning `ObjectDB`'s pk) and sends that id directly as `target`.

**Tabs:**
- **Call Check** — searches `checks.CheckTypeViewSet` (new, `GET
  /api/checks/check-types/`, `IsGMOrStaff`), picks a GM word (`GET /api/checks/difficulty-words/`
  lists the six, each with the rank gap it stands for), and an
  optional mutually-exclusive edge/setback reason; dispatches `gm_invoke_check`. A called
  check shows the GM, per named roller, the word and gap that roller will see
  (`CheckCallPicker`, `GET /api/checks/call-preview/`; see "The GM's words" in
  `docs/systems/checks.md`).
- **Award** — a kind picker (xp/development/favor_token/stat/technique) plus per-kind
  fields; `trait_ref`/`org_ref`/`technique_ref` are plain text inputs resolved
  server-side pk-or-name (mirroring telnet's own `gm award` grammar) rather than
  catalog pickers — no general `Trait` list endpoint exists, and duplicating one for
  three free-text fields was judged out of scope for this pass. Dispatches
  `gm_award_progression`.
- **Condition** — searches `conditions.ConditionTemplateViewSet`
  (`/api/conditions/templates/`, pre-existing, reused as-is); dispatches
  `gm_apply_condition` with the condition's exact name (`condition_ref` — resolved via
  `ConditionTemplate.get_by_name`, not by pk).
- **Situation** — a placement-kind toggle between a whole `SituationTemplate`
  (`mechanics.SituationTemplateViewSet`, pre-existing) and a single
  `ChallengeTemplate` against a GM-named target object
  (`mechanics.ChallengeTemplateViewSet`, pre-existing), with the same edge/setback
  shift as Call Check on the Challenge path. Dispatches `set_situation` or
  `place_challenge`. Both act on the GM's own room (`target_type=SELF`), so this tab
  has no participant picker.

**Wire-point:** rendered by `SceneDetailPage.tsx`, gated a second time at the mount
site (`{scene?.viewer_can_gm && <GMAdjudicationPanel scene={scene} tabs={...} />}`).
Since #3557 the panel takes a `tabs` prop (`GM_TOOL_TABS`, `COMBAT_GM_TOOL_TABS`,
`NON_COMBAT_GM_TOOL_TABS` exported alongside it) and mounts twice while an encounter
is active: in `CombatRail`'s GM tab (`frontend/src/combat/components/CombatGMTab.tsx`)
with Condition, Dramatic Beat and Traps, and in the header's folded "Scene tools"
accordion with the other eight, so every lever has one home mid-fight. Idle, the
header mounts all eleven. See ADR-0274.

---

## UI Composition — `/game` One Play Surface (#2156)

Before #2156, the scene toolset (threading, action attachment, places, consent,
composer modes) was built but mounted only on the `/scenes/:id` record page; the
live `/game` view rendered a flat monospace log with no threading. `/game` is now
the one play surface — the full toolset composes there, and `/scenes/:id` remains
the unchanged record/detail page (`SceneInteractionPanel`).
Once a scene has ended that page offers nothing to play with: no map, seats, tavern games,
speaker line, cast panel or Start Encounter. Of the GM tools it keeps the two that pay out for what
was played: Grant Item and Award, each only when the server would accept it. An award needs a
running scene unless staff make it.

**`GamePage`** (`frontend/src/game/GamePage.tsx`) is the composition root: it
derives the active session's `sceneId`/`roomName`, calls `useSceneInteractions` +
`useThreading` **once**, and threads the results down as props to
`ConversationRail` (the far-left column, #4129), `GameWindow` (center feed + composer), and the
scene toolset (`ActionPanel`, `PlaceBar`, `ConsentPrompt`, `CharacterCardDrawer`) —
no child re-fetches the same scene/roster data.

**Feed presentation:** `PoseUnit` (`frontend/src/scenes/components/PoseUnit.tsx`)
renders each interaction as one prose line (#4128): the avatar as an indent, the
sentence, the time on hover, reactions below — never monospace/terminal
styling (ratified presentation bar; terminal-style rendering on the primary feed is
a defect, not a variant). `GameWindow` renders this structured line feed whenever
the active session has a scene; with no active scene it renders `ExplorationReader`
(`frontend/src/game/components/ExplorationReader.tsx`). Since #3856 both readers
also show the session's typed text lines (`FeedNote`s: look results, item lines,
errors, arrivals and departures, narrative emits) at their time among the poses,
rendered by `FeedNoteBlock`; the collapsed `SystemLane` strip that used to hold
untyped text is gone. Above the column sit the player's filter chips (#3856 PR 2,
`frontend/src/game/feedChips.ts`, `FeedChipStrip.tsx`): each chip owns a set of
kinds, a press shows or hides them, All is the master switch, a right-click edits
the chip (name, kinds, wake, delete), up to three custom chips; a kind no chip owns
still shows unless All is off. Below 768px the chips are one row that scrolls sideways, with
All always in sight, and the empty writing box is two lines and not five, so that the story
keeps the height; the box still grows with what is written. Showing and waking are separate: only kinds under a
chip set to wake badge the top bar and puppet tabs. Any block minimizes to a stub or
leaves the viewer's own view (`FeedBlockFrame`); nothing is deleted for others. In the
live column, `Show hidden` below the chips clears the active character's dismissed
blocks in one action, without a reload or socket reconnect. Retained blocks return
in their original order, subject to chip and conversation-tab filters; historical
reference views have no dismissal or recovery controls. Dismissal state is local
to the character's current browser-tab session and resets on reload. The chip
layout persists separately per account, per browser, in `PlayPreferences`. This
restyle also
closes the markdown-rendering gap the #2155 audit flagged: the feed now renders
`FormattedContent`, so `RichTextInput`'s markdown output actually displays as
formatted prose instead of raw text.

**Threading + per-thread unread:** the conversation rail (`ConversationRail`,
rows from `railRows.ts`) lists every conversation from the `ThreadingState`
`GamePage` composes, plus the quiet room's ambient interactions grouped the same way
and the session's pages; with no scene it lists the room row alone. Per-thread unread counts are backed by
`Session.threadLastSeen` (per-thread last-seen **interaction ids**, persisted in
Redux via `markThreadSeen`) rather than stubbed to 0. A thread key with no
last-seen entry — i.e. a thread that's new since the session started — falls back
to `Session.sceneBaselineId`, a single scene-load baseline scalar set once via
`setSceneBaseline`; this is what lets a brand-new mid-session thread badge
correctly as unread from its first message, rather than needing its own baseline
established retroactively. Both `GamePage`'s baseline-capture effect and its
threading-filter/mute reset (`useThreading.resetForNewScene`) are keyed on
`[active, sceneId]`, so a puppet switch or scene change never strands a stale
filter/mute or wipes an already-baselined puppet's accumulated unread (the
baseline gate reads the per-puppet Redux `sceneBaselineId` directly, not a
single scalar ref). With neither a per-thread entry nor a baseline (e.g.
`/scenes/:id`, which passes no threading options at all), unread is 0 — unchanged
behavior for the record page.

**Character-card drawer:** clicking a `PoseUnit` avatar opens `CharacterCardDrawer`
(`frontend/src/game/components/CharacterCardDrawer.tsx`) in place (a `Sheet`
drawer over the conversation, not a page navigation) with Friend/Whisper quick
actions. **Privacy rule:** the persona payload carried by an `Interaction` has no
roster-entry or character-sheet id — only id/name/thumbnail — deliberately, so a
disguised or temporary persona can't be de-anonymized through the card. The drawer
resolves identity **only** via the public `AllowAny` roster search
(`useRosterEntryByNameQuery`, the same endpoint `RosterListPage` uses) and requires
an exact name match; no match (disguise, temporary persona, unlisted character)
renders name + avatar + a "not on the public roster" notice with no sheet data and
no `FriendButton`. Never resolve through `receiver_persona_ids`, scene
participation, or any other non-public linkage.

**Backend — which scene takes a pose, and place presence:** a pose makes its writer a
participant, and a participant reads the whole log, so `submit_pose` (`interaction_views.py`)
asks `scene_takes_pose_from` (`interaction_services.py`, #5695) about the `scene_id` it is given
and refuses (400, `detail`) any other. The scene must be the one running
in the character's room (`get_active_scene`). A running scene that resolver leaves out (a
battle's, or one with no location) takes poses only from those already in it: for a battle, the
characters who enlisted in it and the GM's account, wherever they stand; for any other, its participants. A finished scene takes none. A retry of a pose
that already landed skips the check and is answered as a replay. `PlaceSerializer.viewer_is_present`
(`place_views.py`) says whether that place is where the character the tab plays sits
(`ActingPersonaMixin`, `place_services.current_place_for`, #5774). Scene poses submitted from
`/game` take the REST `submit-pose` path, keyed by `scene_id` — a pose belongs to
a scene, not a room, so this is unrelated to room id.

**Whose seat (#5774).** `join` and `leave` act for that same character, and `PlaceBar` shows
the server's refusal. A seat counts only in the room the character stands in: `tt`, the pose's
place, the place menu, `places leave`, `viewer_is_present` and the tavern games read it through
`place_services.current_place_for`. A seat an older move left in another room says and hears
nothing, and the next move removes it. The seat is the character's under any face: speaking,
leaving, playing and sitting down elsewhere all find one that was taken before a mask went on.
Of two such seats in one room, only the one taken last counts
(`place_services.counted_seats`): the room list, the count at each table, who hears and who can be
addressed all read it, and leaving a table gives up every seat in the room. The face at a
table is the one its character wears now (`place_services.faces_seated_at`), so that is the face
a line can be addressed to. An action's table-talk result reads `kept_place_for`: when the
person who tried it has logged out, the result still goes to their table and not to the room.

**A feed row's `check_context` (#5381).** `submit-pose` takes `tag_goal_id` and
`tag_quirk_id`, a tag on a pose with no roll. Every feed row carries `check_context`,
built for the one reader by `world.quirks.readers.check_context_payload`: the goal and
the like or struggle go to their own player and to staff, "a reverie was spent" goes to
the roller, the scene's GM and staff, a very private row's record is its player's alone,
and everyone else gets `null`. The live `interaction` frame carries no such field. The
rows come from `Interaction.cached_tagged_checks`, which the feed queryset prefetches.

**Pose/action authorship is the worn face, derived server-side (#981 audit fix):**
the client's `persona_id`/`initiator_persona` only *selects the acting character*
(ownership-validated); `submit_pose`, the action-request create path, and the
technique-cast create path all re-derive the recorded persona via
`active_persona_for_sheet`, and `record_interaction`'s no-persona fallback (the
telnet/WS path) does the same — never `primary_persona` directly, so a client
passing the primary id can never unmask a worn ESTABLISHED alt or TEMPORARY mask.
Frontend mirrors this with `actingPersonaId()` (`frontend/src/roster/persona.ts`)
everywhere a persona id feeds an IC write or self-matching read (attention
routing, own-pose exclusion).

**Places query room-id vs scene-id (fold-in fix, unrelated to the above):**
`PlaceBar`'s `sceneId` prop is actually used as the ROOM id by
`fetchPlaces(?room=)` (confirmed by reading `PlaceBar.tsx` + `actionQueries.ts`)
— so `/game` derives `placesRoomId`/`isAtPlace` from the scene's room
(`roomData.id`), not the scene id. `SceneDetailPage` still passes the scene id
there; that's a separate, pre-existing latent bug on that page, left untouched
by this slate.

**#4129 conversation rail (replaced #2165's conversation tabs):** every
conversation the character is in sits in a rail on the far left of the play shell
(`ConversationRail.tsx`, `GameLayout`'s `rail` prop): **All** on top, then **Here**
(the room, its threads, places and whispers, and the quiet room's out-of-scene
whispers and tabletalk grouped by the same `getThreadKey`) and **OOC Pages** (one
row per correspondent; `CmdPage` types both frames `page` with
`from_persona_id`/`from_name`, the echo `outgoing`); **Channels** is reserved for
#3299 and not drawn. One row is selected at a time — `activeThreadTab` in
`gameSlice`'s per-character `Session`, `null` for All — and a picked row shows
that conversation **in full** (lines hidden or folded in All are shown there),
clears its count, and locks the composer to it; the kind chips keep filtering
inside it. The right sidebar keeps Here and History only. The composer's audience is
**derived from the selection and locked**, never stored independently —
`tabKeyToComposerMode` (in `threadToComposerMode.ts`) translates the selected key
into a locked `ComposerMode` every render (a page row to `page <name>=`), which is
the mis-send guard (a stale composer audience surviving a switch is the failure
mode this closes). In a whisper, table talk, a page or a channel, a line that opens with a
verb ("say nothing to her") is a sentence of that conversation, unless it is `page` or
`whisper` with a name and `=`. A typed command is never posted to a channel and never posed
by a companion: it goes as the character's own. A companion's pose is refused in a whisper,
table talk and a page, since the room would read it. The composer is mounted anew for each character (`key`), and `useAttachedAction`
lets go of its action, so nothing one character picked goes out with the next one's line.
The find box at the rail's foot narrows what the session holds
to lines containing the text, within the selection and chips, matches marked
(`feedFind.ts`); History's search is untouched. All's
own default is derived the same way (#3857): with no mode chosen it is Pose, so a
typed line is a pose and never a raw command; a line starting with `/` is the
command after the slash. `+`, and `@` with a command the character has, mark a
command too (#4346); `@` with someone in the room addresses them (in a scene the
composer sends the names as the pose endpoint's `target_names` and keeps them in
the text; a say and table talk carry `target_names` on their action). The target is the
longest name of someone here that the line spells out in full, else one word, on the web
and in telnet's `pose`, `say`, `emit` and `tt` alike (#5703). One word reaches the one person
who has it in their name (`@Bram` for Bram Holloway) and nobody when two people have it
(`name_search.someone_called`). Only people the writer
perceives, by names the writer may know, are matched (`name_search.people_here` and
`names_here`), so an unseen person's name answers as a name nobody has. A mask answers to its
own name and to the words the room list shows for it. A person present
wins over a command of the same name; in pose or emit, `@` with neither is held in the composer with a note, never posted
(`frontend/src/game/composerLine.ts`). A say or table talk is never held for a name, though
the server can refuse one addressed to somebody it cannot reach, and the text stays. Every
addressed line, a whisper and a mutter too, is recorded before anybody hears it
(`_record_and_broadcast`, `actions/definitions/communication.py`), so a refused one reaches
nobody. Staff have a Commands mode whose lines go as typed and
whose answers land in the staff console (`StaffConsole.tsx`), tagged `console` by
`server/conf/serversession.py` while `server/conf/inputfuncs.py:text` runs the
line, never in the player-facing column. Nothing about the selection is
persisted: conversations tied to a scene come back with the scene's history and
everything else lives in the session and starts empty at login. `gameSlice` resets
the selection (the room row excepted) whenever the session's scene id actually
changes, since a selection pointing at a previous scene's thread set is unsafe to
keep.

**Accents do not matter in a typed name (#6285).** "Elodie" finds Élodie, and she is still shown
with her accents. A name spelled exactly as typed wins, so an Elodie and an Élodie can both be
reached. `core/plain_names.py` owns the comparison: `plain` for names in hand, `rows_called` and
`called` for the exact spelling first, and the lookups `plain_iexact` and `plain_icontains` for a
filter or a `search_fields` entry. The three person services and every search for a person use it. The
web client compares with `frontend/src/lib/plainName.ts`.
On PostgreSQL both lookups call the function `arxii_plain_name`, and the persona, kinsperson and
object names are indexed by it (`world/scenes/sql/plain_names_forward.sql`).

### #2166 multi-character attention

Cross-character attention routing so a player running several PCs at once
doesn't have to poll every tab for background activity — all of it client-side
and per-PC scoped, no new server data or write path.

**Two-tier attention derivation:** `sessionAttention(session, personaId)`
(`frontend/src/game/attention.ts`) is a pure, selector-side function reusing
#2165's `getThreadKey`/`countUnread` grouping against
`threadLastSeen`/`sceneBaselineId` — the same threshold rule the conversation
rail's own unread counts already use, just re-run per background session instead
of per row. `direct` = unread on `whisper:*` threads plus `target:*` threads
that include that session's `personaId` (an @-target, duel challenge, or
consent request aimed at that persona specifically); `ambient` = any other
thread unread, or the legacy `session.unread` scalar. `GameTopBar`'s alt
avatars and `GameWindow`'s puppet tab bar both render the tier as a red
numeric badge (direct) or a muted dot (ambient) — the **active** character is
always excluded (its own attention already lives on the conversation rail's
rows), so nothing double-counts.

**Whisper toasts:** `handleInteractionPayload.ts` (`frontend/src/hooks/`)
fires one toast when a whisper lands on a session that isn't the active one
and wasn't authored by that session's own persona, deduped per
`character:interactionId` (a shared whisper delivered to two of the player's
own characters toasts once per character, not once total). Clicking the toast
switches the active session, opens the whisper's thread tab, and navigates to
`/game` — the same switch-through a player would do by hand.

**Right-character prompt dispatch:** duel challenges and scene action
(consent) requests addressed to a background character surface and act **as
that character**, not the currently-active one. `DuelChallengeNotifier`
(`frontend/src/combat/`) already polled account-wide; the fix was resolving
each challenge's `challenged` CharacterSheet id against the account's roster
and binding `useDispatchPlayerAction` to that character per-toast, so Accept/
Decline dispatch under the addressed character's id even while a different PC
is active. `ConsentAttentionNotifier` (`frontend/src/scenes/components/`) is
the same shape for scene action requests: it polls
`GET /api/action-requests/?status=pending&role=incoming` (see the `role`
filter under Action Requests below), resolves the request's `target_persona`
against the roster's `primary_persona_id`/`active_persona_id`, and toasts
"Consent request for `<Character>`: `<action>` from `<initiator>`" with no
accept/deny in the toast itself — clicking only switches to (or starts a
session for) the addressed character and navigates to `/game`, where the
existing per-scene `ConsentPrompt` owns the graded response.

**Speaking-as chip:** every composer (`CommandInput.tsx`, on both `/game` and
`/scenes/:id`) renders a standing avatar+name chip naming whichever character
is about to speak, even for single-character players — a permanent answer to
"who am I talking as right now" independent of the attention badges above.

**Per-PC scoping ("Never out alts", `docs/roadmap/design-tenets.md`):** all of
the above is derived client-side from data the account already legitimately
holds (its own sessions' cached interactions, its own roster's persona ids,
requests already scoped server-side to `get_account_personas`) — no new
account-wide field is added to any payload another player can see, and
nothing here merges or unions what two of an account's characters can
perceive.

---

## Scene rounds, Succor and Interpose

The round modes (`OPEN`, `POSE_ORDER`, `STRICT`), the declaration ledger, the quorum rules, the
downed-victim and abandonment rules and the empty-scene auto-close are described service by
service in [the scenes reference](../../src/world/scenes/REFERENCE.md). Three points sit beside
them:

- `scene succor <ally>` and `scene interpose <ally>` are the telnet faces of `SuccorSceneAction`
  (`scene_succor`) and `InterposeSceneAction` (`scene_interpose`), which the web dispatches too.
  Both name one ally; neither has an "anyone" form.
- Sudden harm outside a fight (`sudden_harm.arm_or_apply_sudden_harm`) is held for an Interpose
  only when it reaches `sudden_harm_interpose_threshold` and a bystander is there to help. With
  no declaration that round, the full harm lands, so an absent player is never worse off.
- `PendingSuddenHarm.source_sheet` keeps who caused the harm, so a delayed landing still names
  them.

## Reaction windows

A `ReactionWindow` is a set of choices attached to one interaction. Each present persona may
react once. `reaction_services` is the only writer.

- **Kinds** (`ReactionWindowKind`: entrance, kudos, spread assist, witness) register a
  `ReactionKindConfig` with `register_reaction_kind`, from the owning app's `AppConfig.ready()`,
  so scenes never imports the apps that use it. The config supplies the choices, `on_reaction`
  (runs inside the reaction's transaction; raising `ValidationError` rolls the reaction back),
  an optional `on_settle` (runs once when the scene closes), `public` and `lazy_open`.
- **Who may react:** the window is open and its scene active, the reactor is a scene participant
  who passes `can_view_interaction` on the line, is not its writer, and has not reacted yet.
- **Opening:** `react_to_interaction` opens a window on demand only for a `lazy_open` kind
  (kudos, for example). Other kinds are opened by the code that owns them.
- **Extra data for one kind** goes in a 1:1 sidecar model (`societies.SpreadAssistTarget`,
  `justice.WitnessReactionTarget`), not in new columns on `ReactionWindow`.
- **Hidden kinds** (`public=False`) show choices and counts in the feed but never who reacted.
  The witness kind is one. A player also finds its windows at `GET /api/reaction-windows/pending/` (`kind` defaults to `witness`). It
  answers for the caller's active persona, with the same eligibility as reacting, leaves out the
  persona's own deed and windows already answered or settled, and never lists who reacted, so a
  report stays anonymous. When a witness window opens, and what "report" does, is in
  [justice.md](justice.md).

## Places

A `Place` is a named spot inside a room, and a `PlacePresence` row says which persona is at it.

- Staff author places (the world builder). `PlaceViewSet` refuses creation, so a player can only
  join or leave.
- Joining a place leaves any other seat in the same room. Moving to another room by any way
  gives up the seat (`Character.settle_into_room`, `leave_places_elsewhere`, #5774). Logging
  out and changing face keep it (`carry_seat_to_face`).
- The web and telnet (`places`) both go through `JoinPlaceAction` and `LeavePlaceAction`.
- A table-talk line needs a real `PlacePresence` at the place the client names (see
  "Place-presence authorization for tabletalk" below).

## Speaker queue

A speaker queue keeps turns at a gathering such as court or a sermon. It gates nothing: anyone
may still pose, say or react. `speaker_queue_services` is the only writer.

- One active queue per room, with entries ordered by join. Position 1 is the current speaker. An
  entry holds the face the speaker joined with.
- **Who may do what:** anyone with a character opens, joins and leaves. Anyone may `skip` a
  person in the queue, which is the way past an absent speaker. The current speaker, the opener
  or a staff account may `advance`. Only the opener or a staff account may `close`. A scene GM has
  no extra authority here.
- The queue closes when its scene finishes. Leaving the room or disconnecting removes the entry
  for the face worn at that moment; an entry joined under another face stays.
- The telnet command is `queue open|close|join|leave|next|skip <name>`, and the web uses
  `SpeakerQueueViewSet` with `SpeakerQueueBar`. Both run the same actions. The web refuses a
  character who is not in the queue's room, and `advance` sends `speaker_entry_id`, the entry the
  page shows as speaking, so a second press for the same speaker is refused.

## Perception & altered reality (#2997)

"Who perceives what is real" is not one shared primitive — it is **three genuinely
different axes** with incompatible timing contracts (write-time snapshot vs read-time
live recompute) and incompatible return shapes (boolean exclude, tiered audience,
rewritten text, read-time query filter). Forcing one interface onto all three would
either violate an axis's own recorded ADR or produce an interface so abstract it
carries no behavior. Each axis has ONE canonical seam; a new perceive-the-real
mechanic (a haunting, a vision, a glamour) picks the axis that matches what it needs
and plugs into that seam — it does not mint a fourth axis or a parallel mechanism on
an existing one.

### Axis 1 — room-broadcast membership

"Does this observer receive a room broadcast at all." Boolean exclude, computed at
send time, never persisted (a room broadcast has no receiver-row ledger the way
`Interaction` does).

**Seam:** `register_broadcast_exclusion(resolver)` /
`resolve_broadcast_exclusions(location) -> set[ObjectDB]`
(`flows/service_functions/perception_registry.py`). A mechanism registers a
resolver — `resolver(location) -> Iterable[ObjectDB]`, the objects to exclude —
once, at import/`ready()` time; every room-broadcast call site unions every
registered resolver's excluded set instead of importing one mechanism by name.
The registry itself stays dependency-free (ADR-0010): it never imports a
specific mechanism.

**Every live room-broadcast call site routes through this seam**, not just
`message_location` — a second registered resolver has to apply everywhere a
room broadcast is hand-rolled, or the registry silently fails to close the gap
it exists for:

- `message_location` (`flows/service_functions/communication.py`) — the
  general broadcast path.
- The language-aware `say` action's per-recipient delivery loop
  (`actions/definitions/communication.py`) — hand-rolls per-listener room
  delivery instead of calling `message_location`, so it calls the registry
  directly.
- `_broadcast_waking` (`world/vitals/carry_services.py`) — the pick-up/set-down
  carry room emits.

**Current consumer:** `_dreamside_occupants` (`communication.py`, #2287) — occupants
whose perception has relocated dreamside (Unconscious or Sleeping) miss waking-room
chatter; the dead are NOT excluded (a ghost still watches and hears the waking room).
Whoever wrote a say, pose or emit always reads that line, even while unconscious:
`message_location` keeps the caller of an `echo_of` line, and the say loop keeps the speaker.
Self-registers at the bottom of `communication.py`, its long-standing home.

### Axis 2 — per-viewer content shape/tiering on a recorded event

"What does this observer's copy of a recorded event look like / how much do they get
to attribute." Two consumers, **deliberately opposite** persistence policy — this is
not an oversight to unify:

- **Snapshot at write time (ADR-0170).** Cast concealment
  (`world/magic/services/cast_observation.py`'s `resolve_cast_audience`) resolves a
  three-tier attribution ladder (full / vague / effect-only) once per observer at
  pose time and materializes it as `InteractionReceiver` rows under
  `InteractionVisibility.PERCEIVED_ONLY`. Recomputing at read time would let a
  bystander who *later* gains a detection capability retroactively "see" a cast their
  character genuinely missed — a leak ADR-0170 rejects by name.
- **Live recompute at read time (ADR-0214).** Language comprehension
  (`world/species/language_services.py`'s `render_speech`/`garble_text`), persona
  display resolution (`world/scenes/persona_display.py`'s `resolve_display_for_viewer`),
  disguise/fake-overlay form presentation (`world/forms/services/appearance.py`'s
  `resolve_appearance` and `presented_form`, backing `CharacterFormState.active_fake_overlay`,
  `DisguiseKind`/`ConcealmentLevel`), and body-marking visibility
  (`world/forms/services/markings.py`'s `visible_markings_for`, layered on the same
  presented-form resolution) all recompute on every render (telnet delivery, WS push,
  scene-log reads) instead of snapshotting. For language, the opposite failure mode
  holds: a character who learns a tongue after the fact SHOULD reread old logs in the
  clear, and the deterministic seed (`speech_seed`) keeps the recompute stable across
  delivery paths.

`flows/object_states/character_state.py`'s `CharacterState.return_appearance` is the
existing per-observer composition seam for the look/examine call site — it takes a
`looker`/observer and delegates to `resolve_display_for_viewer`,
`visible_worn_items_for`, and `visible_markings_for`, each of the above. It already IS
Axis 2's home at that call site; no further extraction is proposed on top of it.

**No extraction proposed for this axis.** Unifying write-time-materialize with
read-time-recompute behind one call shape would be the false consolidation both ADRs
already ruled out by picking opposite policies on purpose.

### Axis 3 — downstream read-time filtering of who-already-has-access

"Who among people with raw access actually sees it in their own feed/list." Mute
(`world/scenes/mute_services.py`'s `muted_persona_ids_for_viewer` — per-account,
one-way), `InteractionQuerySet.visible_to` (`world/scenes/managers.py` — staff /
anonymous / authenticated-participant / GM read-visibility tiers), and Block are
account/privacy-scoped, not character-perception-scoped — a muted persona's poses
still *happened*; the viewer just filters their own feed. A different domain from
Axes 1/2, each with its own canonical seam already. No extraction proposed.

Player-authored target intent is a separate write-time control (#3827):
`block_services.social_control_excluded_target_ids` reads the existing Block and IC Mute
rows before `create_interaction` writes a target bridge. It refuses with neutral copy and keeps
the draft; it does not suppress room-heard IC delivery or expose the moderation reason.

### The canonical perception CHECK (ratified, supersedes any per-mechanism roll)

Orthogonal to the three axes above: **when a mechanic needs to ask "does this
character notice something is off," there is exactly one check to roll.**
`resolve_perception_check(observer_sheet, *, level, word=DifficultyChoice.NORMAL, specialization=None, scene=None, ease=0, silent=False)`
(`world/checks/perception_services.py`) resolves the seeded, stat-only "Perception"
`CheckType` through `perform_check` — one AD&D-style roll, not a bespoke mechanism per
consumer. A caller names the level of the thing noticed (else the scene's) and a difficulty
word, which `gm_word_difficulty` turns into points (#5405).

**ADR-0033 boundary:** a passed perception check may reveal that something is
amiss — a tell, a wrongness — **never WHO is behind it.** Identification stays
clue-driven (PERSONA_LINK), never an automatic roll. The pierce *contest* in
`world/forms/services/identification.py` is a separate substrate; when it wires up
its own "something's off" half, it should call this seam rather than folding
identity resolution into it.

### Decision checklist for the next perceive-the-real mechanic

1. **Snapshot or live?** If a viewer's later capability change could retroactively
   alter what they perceived in the past, that's a snapshot-at-write leak — follow
   ADR-0170. If old logs should reflect what a viewer can perceive *now* (e.g. a
   later-learned skill), follow ADR-0214.
2. **Which axis?** Excluding an observer from a room broadcast entirely → Axis 1
   (register a resolver). Shaping/tiering a recorded event per viewer → Axis 2 (own
   service function, own seam, no shared interface). Filtering an already-visible
   event out of one viewer's own feed → Axis 3 (existing seams already cover this).
3. **Does it need a roll?** Any "does the character notice" moment calls
   `resolve_perception_check` — never mint a new check or a flat probability.

---

## Reliable Pose Delivery — Idempotent Submission & Safe Drafts (#3760)

The narrative-play delivery slate closes two gaps in `/game`'s composer: a retried
send (reconnect, double-click, a client that never saw the ack) could double-post,
and a stranded draft (tab closed, connection dropped mid-send) could silently vanish
or bleed into the wrong room/thread on reload. The design spans a backend
idempotency ledger and a frontend draft-safety contract; both are described here.

### `PoseSubmission` — the idempotency ledger

**Source:** `src/world/scenes/models.py`

```python
from world.scenes.models import PoseSubmission

# persona (FK, CASCADE) + client_request_id (UUIDField) -> interaction (FK, nullable,
# db_constraint=False -- Interaction is partitioned). UniqueConstraint
# "unique_submission_per_persona" on (persona, client_request_id); Index on created_at.
```

Written only on acceptance, inside the same transaction as the `Interaction` it
points to — see `idempotent_record_interaction` below. Rejections are never
recorded here; they are re-validated fresh on every attempt. `interaction` is
nullable because an ephemeral-scene acceptance never persists an `Interaction` in
the first place (see "Found + no stored Interaction" below) — the row still records
that the attempt was accepted. Pruned after 24h by `pose_submission_cleanup_task`
(see "Cleanup task" below); this table's steady-state size tracks recent
web-submission volume only, never total historical `Interaction` volume.

### `idempotent_record_interaction` — the wrapper

**Source:** `src/world/scenes/interaction_services.py`

```python
from world.scenes.interaction_services import (
    idempotent_record_interaction,
    IdempotentSubmissionResult,
)

result = idempotent_record_interaction(
    persona=persona,
    client_request_id=client_request_id,   # uuid.UUID, client-minted
    comparison_fields={
        "content": text,
        # A plain (non-callable) value compares via getattr(stored, field) == value.
        # A callable value is called with the stored Interaction and its truthy/falsy
        # return IS the match result -- needed when identity isn't a scalar attribute,
        # e.g. target_personas is M2M (via InteractionTargetPersona):
        "target": lambda stored: (
            {p.pk for p in stored.target_personas.all()} == {target_pk}
        ),
    },
    record_fn=record_interaction,   # optional; defaults to record_interaction
    **record_kwargs,                # forwarded verbatim to record_fn
) -> IdempotentSubmissionResult  # (interaction: Interaction | None, replayed: bool, conflict: bool)
```

Looks up an existing `PoseSubmission` for `(persona, client_request_id)` first:

- **Found, no stored `Interaction`** — an ephemeral-scene acceptance (`record_fn`
  returns `None` there; nothing was ever persisted to compare against). A clean
  replay (`replayed=True, conflict=False`), never a conflict — there is nothing to
  recompute either way.
- **Found, `comparison_fields` match the stored `Interaction`** (`_comparison_fields_match`)
  — returns that `Interaction`, `replayed=True`. Nothing is recomputed: no re-roll,
  no duplicate row, no second broadcast.
- **Found, any field differs** — a `payload_conflict` (`replayed=False, conflict=True`):
  the caller reused a request id for genuinely different content/target/place, a
  client bug rather than a legitimate retry. Callers surface this as a failure
  `ActionResult` ("This request id was already used for different text.").
- **Not found** — runs the real work via `record_fn` inside a transaction. A
  concurrent duplicate insert (two near-simultaneous retries) raises
  `IntegrityError`, caught by re-reading and returning the winner's row
  (`replayed=True`) rather than erroring — this is what makes the check
  race-safe.

**The `PoseSubmission` row is written from inside `record_fn`, before its first
delivery push, not after `record_fn` returns (#3783 fix).** `record_interaction`
and `record_whisper_interaction` accept an `on_before_push` callback and invoke it
immediately before their first real-time push on every branch (ephemeral and
persisted); `idempotent_record_interaction` passes a closure that writes the
ledger row. This makes the race decided by Postgres's unique-index insert
ordering: the losing retry's `IntegrityError` fires from inside `record_fn`,
before it ever reaches its own push call. Writing the ledger row only after
`record_fn` returned (the pre-#3783 shape) let both racing retries clear their
own push before either's ledger insert could block the other — the persisted row
stayed unique, but a visible duplicate pose could still reach the room in that
narrow window. Any `record_fn` substituted here must accept `on_before_push` and
invoke it the same way.

**Callers gate the broadcast on `not result.replayed`** — a retry must never
double-broadcast even though the DB side is already deduped. `PoseAction`, `SayAction`
(both `src/actions/definitions/communication.py`), `CompanionEmoteAction`
(`src/actions/definitions/companions.py`, #3782) and `InteractionViewSet.submit_pose`
(`interaction_views.py`) all follow this pattern when a `client_request_id`
kwarg is present; the plain non-idempotent path (`record_interaction` called
directly) still runs unchanged for callers that pass no `client_request_id`
(telnet, and any caller predating #3760/#3782).

**`record_fn` generalization (#3760, discovered during implementation — not in the
original design):** `record_fn` lets a caller substitute a differently-shaped
recorder for the default `record_interaction`. `WhisperAction` passes
`record_fn=record_whisper_interaction`: `record_whisper_interaction`'s
ephemeral-scene branch scopes the real-time push to `recipients=[character, target]`
instead of `record_interaction`'s room-wide broadcast — reusing `record_interaction`
for a whisper would leak the whisper's content to the whole ephemeral scene. This is
a real privacy-preserving generalization, not part of the plan's original
single-`record_interaction` design — any future caller whose delivery shape differs
from the default (another receiver-scoped mode, say) should pass its own `record_fn`
rather than special-casing inside `idempotent_record_interaction` itself.

### Writer-only submission lookup

**Source:** `src/world/scenes/play_views.py` (`PoseSubmissionDetailView`)

```
GET /api/play/submissions/{client_request_id}/
```

A plain `APIView` (**not** a ViewSet under `/api/scenes/...` — the plan's original
sketch — corrected mid-implementation to match this codebase's existing `/api/play/`
convention, see the `PlayConversationsView`/`PlayPosesView`/`PlayContextView`/
`PlaySearchView` siblings in the same file). Writer-only: scoped to the requesting
account's own personas via `get_account_personas` — the same account-scoping seam
`InteractionViewSet` uses. A non-owner's lookup 404s rather than 403ing: a resend
attempt is not proof of authorship, and a 403 would still confirm the row exists.
Returns `{"interaction_id": ..., "replayed": true}` on a hit — every row this
endpoint can return already represents an accepted, persisted submission, so a
found row is always a replay from the caller's perspective; 404 on a miss. This is
the reconciliation channel the frontend's `reconcileStoredDrafts` (see below) and
`CommandInput`'s "Check status"/"Resume & retry" affordances call.

### Cleanup task

**Source:** `src/world/scenes/tasks.py`

```python
from world.scenes.tasks import pose_submission_cleanup_task

# Prunes PoseSubmission rows with created_at older than 24h. Registered as
# "scenes.pose_submission_cleanup" via world.game_clock.task_registry.register_task
# (CronDefinition, hourly, FrequencyType.REAL, CronPhase.CLEANUP) in register_all_tasks().
```

`tasks.py` already existed for `block_finalize_task` (#1278); `pose_submission_cleanup_task`
was added alongside it rather than starting a new module. Both are registered
through `world.game_clock.task_registry`, the shared cron seam every periodic app
task in this codebase uses.

### Place-presence authorization for tabletalk

**Source:** `_resolve_pose_place`, `src/actions/definitions/communication.py`

Telnet's `CmdTabletalk` always resolves the caller's own current place server-side
and never accepts a place by id from the client. The web composer has no
command-layer resolution step, so `PoseAction`/`_resolve_pose_place` mirrors the
established `_resolve_room()` REST/WS-dispatch pattern: an already-resolved `Place`
instance passes through unchanged (telnet/legacy call shape), and a raw int pk (the
WS dispatch shape) is resolved here. Unlike `_resolve_room()`, this also requires
the actor's active persona to sit at the resolved place, in its room (`current_place_for`):
a plain pk lookup alone would let a client assert presence at an arbitrary table by
guessing its id, which the telnet path never allows. Not-found and not-present
collapse to the same message ("You are not at that place.") — no existence probe
that would let a client distinguish a wrong table id from a table it isn't seated at.

### Answering a line on the web (#5778)

While the composer shows "Replying to", every structured send carries `reply_to`: the scene
pose, say, whisper, table talk, a pose with no scene, an emit and a companion's pose
(`replyFields` in `frontend/src/scenes/replyFields.ts`). The banner goes when that send is
acknowledged. A refusal keeps the banner and the text. A line of a temporary scene was never
stored, so its answer goes out with no `reply_to`.

**The people who could read a line are the people an answer goes to.** Three places hold this:

- `getThreadKey` (`useThreading.ts`) puts a line's audience before the thread it is stored in.
  A whisper, a mutter's full words and a GM's private emit are keyed by their party, and table
  talk by its table, so a private conversation never turns into a thread that the composer poses to the room from.
- `replyComposerMode` (`threadToComposerMode.ts`) takes the composer's mode from the answered
  line, whichever conversation is selected. A line the game wrote (`action`, `outcome`) is
  answered to the room and to nobody by name. Picking another conversation drops the answer.
- `assign_interaction_thread` (`thread_services.py`) refuses an answer with another audience.
  Everybody who hears an answer to private words must have been able to read them, writer
  included. An answer at a table still goes through after somebody leaves, and is refused after
  somebody new sits down. A mutter to two people is answered with a whisper to its speaker. An
  answered line keeps its own holder in the child thread, so table talk about a pose to the room
  can be answered at the table. A mutter or a private emit that was answered before this rule
  sits in a thread of its scene. It stays there with its old public answers, and each new answer
  opens a child thread for its own party.

A whisper sent while the banner names a line the room heard goes out with no `reply_to`: it is
not part of the room's thread. A private line the Narrator wrote (`narrate_privately`) has nobody
to whisper back to, and the composer says so.

A private emit is pushed only to its writer and receivers (`_is_delivery_receiver_scoped`), and
only they may react to it (`_is_receiver_scoped`). A scene that keeps no record pushes a line
with receivers, or at a place, to the writer and those people alone (`_record_ephemeral_interaction`).

In whisper and table talk, a typed `say ...` or `pose ...` is part of the sentence; `/say` is
the command. A companion's pose goes to the room, so the composer refuses to send one there.
Table talk also reaches everybody in the room as a plain "At <place>, ..." line (ADR-0306);
that is so for an answer as for any other table talk. For the people at the place that line is
the echo of the row (`echo_to`), so no page shows table talk twice.

The words that leak from a mutter are drawn once (`mutter_fragment`), so the telnet line, the
live row and the log hold the same ones.

Private words are recorded before anyone hears them: a whisper or a mutter that is refused (a
block, an IC mute) reaches nobody, on telnet either. `idempotent_record_interaction(broadcast=...)`
tells the telnet listeners the line after the ledger row and before the row's own push, so
"This happened to you." always follows the line it is about.

On the scene page, Tabletalk follows `viewer_place_id` in the live room state while the
character stands in the scene's room, so a seat taken by a typed command or in another client
counts at once. Without a live connection there, the page reads the seat from the list of places
(`viewer_is_present`), which it asks for again after a change of seat on that page.

An emit that has a `client_request_id` is recorded before the room hears it
(`_record_pose_submission`, with `mode`), so a refused one is heard by nobody.

### Who may end a scene, and a pose after death, on the web (#5778)

`viewer_can_gm` is true for staff, the scene's GM and its owner, the people whom the `finish`
endpoint accepts. The scene page reads it from the scene, and the room panel from the scene in
the `room_state` and `scene` frames. Both End buttons ask only for it. `grant_scene_gm`, and
`start_scene` in a room whose scene already runs, send the room its state again, so a new GM's
panel changes at once.

`submit_pose` asks `PoseAction().check_availability(...)` before it records anything, so a dead
character gets the same answer as on telnet (`GhostWindowPrerequisite`). A retry of a pose that
already landed is still a replay.

`POST /api/scenes/` passes a sent `name` to `StartSceneAction`. The room panel sends none, so the
scene is called "Scene at <room>": a name made on the page would hold the character's own name,
also while a mask is worn.

### Unread of a temporary scene's lines (#5482)

A temporary line has a negative id built from its send time, so a newer line has the MORE
negative id. `frontend/src/scenes/arrivalOrder.ts` (`isNewerThan`, `newestId`) is the one place
that says which of two lines arrived later, and `countUnread`, `isUnreadChipInteraction`,
`sessionAttention`'s `sinceId` cut, `markThreadSeen` and the scene baseline all use it. A mark a
stored line left reads as older than any temporary line, so a temporary scene is never hidden by
the mark of the one before it. The rule that marks a thread read (one second after it is
selected) is unchanged.

### Retention of live lines (#5482)

A line a player has seen never loses its text, and the reader shows no notice about memory
(owner ruling 2026-12-10: "we should not be truncating text in scenes. Ever"). What may leave
the tab is only what the server can give back (`isRefetchable` in
`frontend/src/game/narrativeRetention.ts`: a row of a stored scene, with a positive id).

- **Stored scene rows** are bounded: Redux keeps the metadata of up to 2,000 live rows, and
  `narrativeBodyCache` the text of up to 500 of them (20 MiB), least recently read first. A row
  whose text was let go (`hasLostBody`) is left out of the live rows, and `useSceneInteractions`
  reads the scene's REST history again (once per set of such rows, `framesToReload`). The REST
  pages hold it, with its text, and older ones page in through "Load earlier history".
- **Temporary scene rows** (negative ids, no server log) and **quiet room rows** (no scene; the
  live reader has no paged history behind them) are never evicted: their bodies are pinned in the
  cache and their metadata stays in Redux, until the scene or room changes.

### Frontend draft-safety contract

**Source:** `frontend/src/game/useDraftStore.ts`, `frontend/src/hooks/useGameSocket.ts`,
`frontend/src/game/components/GameWindow.tsx` / `GamePage.tsx`

`useDraftStore(key: DraftKey)` persists one draft per `(accountId, personaId,
conversationKey)` to `sessionStorage` (`draftStorageKey`), surviving a reload or a
closed-then-reopened tab. Key points:

- **Mode preservation (#3760 Task 11 critical fix, closes a real privacy leak).**
  `Draft.mode` (`{command, targets}`) is captured at `beginSend()` time and persisted
  alongside `clientRequestId`. `beginSend(liveMode)`'s `contentUnchanged` check (same
  content as `lastSentContentRef`, same stored `clientRequestId`) decides which mode
  wins: an **unmodified retry** reuses the stored `mode` from the original attempt,
  ignoring whatever mode is live right now; a **genuine content edit** (via
  `setContent`, which always clears `clientRequestId`/`status`) is a new
  attempt free to capture `liveMode` fresh. `setContent` stores `writtenAs` as the
  mode: the whisper or table talk the text is being written in, else null.
  `CommandInput` shows and sends an unsent text in that stored mode whatever mode the
  page is in, until the player picks another one (`pickMode`). Table talk is stored
  with its table, so it is refused at another. Without this, a stranded whisper draft
  reloaded mid-send had nothing distinguishing it from a pose/say once the
  composer's live mode had moved on — Retry, "Resume & retry", or even a plain Send
  on an untouched `rejected`/`unknown` draft, would silently redispatch a private
  whisper as a public say/pose. Callers must treat `Draft.mode` as the single source
  of truth for "what mode this send actually goes out under" once a
  `pending`/`rejected`/`unknown` draft exists — never read a live mode prop
  separately at dispatch time.
- **A temporary scene's draft is memory-only (#5482).** `DraftKey.memoryOnly` (set by
  `CommandInput` while `SceneDetail.is_ephemeral` is true) keeps the draft in a module-local
  map: it survives a remount of the composer in the same tab and never reaches
  `sessionStorage`, so a reload loses it. A draft written before the scene turned out to be
  temporary is moved out of storage by `useDraftStore`'s effect.
- **Prose is acknowledged before it is cleared (#5482).** A pose outside a scene goes as the
  registry `pose` action with a `client_request_id` and clears on the matching
  `ACTION_RESULT`, like say, whisper and table talk. A whisper to a name the room does not
  hold, and table talk from no table, are refused with the text kept; neither is sent raw.
  Typed commands (`/look`, `page ...`) stay fire-and-forget.
- **Single source of truth for composer text (#3784).** `draft.content` IS the
  textarea's value in `CommandInput.tsx` — the composer holds no parallel local
  string and no `arx:play-draft:v1:<scope>` row. Everything that clears or restores
  text goes through the store (`setContent` / `acknowledge` / `discard`), so
  "don't clobber a newer, unsent edit" is one invariant (`acknowledge` no-ops once
  `setContent` has nulled the dispatched `clientRequestId`) rather than a guard
  repeated at each dispatch branch. `setContent` also takes an updater
  (`(previous) => string`) for callers appending to the current draft, such as the
  composer's `@target` append.
- **Settling scopes (#3784).** `useDraftStore(key, settling)` takes a
  `DraftScopeSettling`: a `conversation` identity that stays stable while that
  conversation's key settles, plus `provisional` for a key that cannot name it yet —
  `GameWindow`'s room-anchor scope carries a `room:unknown` placeholder during
  "Entering world", before the first `room_state` identifies the room. A key change
  carries the live draft across only when BOTH hold: the key left behind was
  provisional AND it named the same conversation. Every other change hydrates
  normally — walking through an exit, or a conversation tab becoming active, is a
  different audience and keeps its own draft, which is what keying on the room is
  *for*. The two conditions are a union type rather than two optional fields because
  carrying on `provisional` alone would move a room pose into a whisper composer when
  a tab opens mid-entry: text reaching the wrong people, not a lost draft. Where the
  carry does apply, the carried text wins over an older stored draft for that same
  conversation (it is what the player is looking at). Without any of this, a draft
  typed during entry was stranded under the placeholder while the composer
  re-hydrated an empty row; `e2e/game-entry.spec.ts` is the regression guard.
- **`reconcileStoredDrafts(lookup)`** (exported, non-hook) is the reconnect-time
  reconciliation entry point called from `useGameSocket.ts`'s socket `open` handler,
  outside React entirely (module scope, no live composer to resend through). It
  scans every `sessionStorage` draft left `pending`/`rejected`/`unknown` and
  resolves each against `lookup` — `fetchPoseSubmission`, the
  `GET /api/play/submissions/{client_request_id}/` client (`frontend/src/scenes/queries.ts`).
  A found record clears the stored draft (the send landed while nobody was
  watching); a miss or lookup failure leaves it for the composer's own
  ack/reject/stranded UI to resolve later.
- **Connection-generation discard (`useGameSocket.ts`).** A per-character monotonic
  `connectionGenerations` counter increments on every connect, including automatic
  reconnects; each connection's message handler and its `reconcileStoredDrafts(...).finally(...)`
  callback close over the generation they were created with and discard themselves
  (`if (generation !== connectionGenerations[character]) return;`) if a newer
  reconnect has already superseded them by the time they run — a belated frame or a
  belated "ready" flip from a stale connection can otherwise corrupt state from a
  connection that's already gone.
- **Room-identity draft scoping (#3760 Task 14 fix — closes the bug the issue was
  filed for).** `GameWindow`'s `draftScope` prop for the default room-anchor
  composer tab is `` `${draftScopePrefix}:${active}:${conversationTabs?.activeKey ?? `room:${roomId ?? 'unknown'}`}` ``,
  where `roomId` is `GamePage`'s `roomData?.id` — the character's actual physical
  room id, freshly derived on every `room_state` broadcast (the same value already
  threaded to `CeremonyRoomCard`/`StoryTray`/the places query) — **not** the
  constant string `'room'` the composer used before this fix. A player's room-anchor
  draft is now scoped to the room they are actually standing in, so walking through
  an exit into a different room no longer silently carries typed-but-unsent text
  into the new room's composer.

---

## Permissions

| Permission Class | Used For | Rule |
|-----------------|----------|------|
| `IsSceneOwnerOrStaff` | Scene edit | Owner participation or staff |
| `IsSceneGMOrOwnerOrStaff` | Scene finish + set-round-mode | GM or owner participation, or staff |
| `IsMessageSenderOrStaff` | Message edit/delete | Persona's account matches user AND scene is active |
| `CanCreatePersonaInScene` | Persona creation | User must own the participation referenced |
| `CanCreateMessageInScene` | Message creation | User must own the persona AND be a scene participant |
| `ReadOnlyOrSceneParticipant` | Scene retrieve | Delegates read check to `scene.is_viewable_by(request.user)` (the canonical predicate) |

---

## Admin

- `SceneAdmin` - List display with participant count; inline participations and the surroundings check modifiers (`SceneCheckModifierInline`, #4638: check type, flat value, level, size)
- `PersonaAdmin` - Search by name, scene name, account username
- `SceneMessageAdmin` - Inline supplemental data and reactions; filterable by context, mode, active status

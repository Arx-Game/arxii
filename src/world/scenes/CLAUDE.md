# Scenes System - Roleplay Session Recording & Identity


Reference detail for this folder (models, services, views, flows, history) is in `REFERENCE.md` beside this file; the system doc is `docs/systems/scenes.md`.
Captures and manages roleplay sessions with participant tracking, interaction recording, story integration,
the unified Persona identity system, and non-combat scene rounds.

## Finding another person (#5403, ADR-5403-C)

Every command or action that acts on another person uses one of three services. Never write a
lookup of your own: the `person-lookup` hook (`tools/lint_person_lookup.py`) rejects a name
filter on `Persona`, through a persona relation or on a character's real name anywhere else
(`# noqa: PERSON_LOOKUP - <reason>` suppresses, and the reason is required).

| Service | Use it for | Functions |
| --- | --- | --- |
| `name_search.py`: someone I can see | a typed name or clicked id of someone in front of me; answers with the face worn here | `caller.search` (through `narrow_to_worn_names`), `rows_named`, `matches_typed_name`, `people_here`, `names_here` (a line that opens with `@`), `face_reaches`, `worn_persona` |
| `known_faces.py`: a face I know | a name or persona id for exactly that face | records: `known_persona`, `faces_named`, `matches_face_name`, `rows_with_face_named`, `filter_by_face_name`; lists and letters: `listed_faces`, `listed_faces_named`, `is_listed_face`, `browsable_by`; typed or clicked contact: `contact_faces`, `contact_face`, `contact_faces_named`; a command that names somebody from anywhere: `person_named_anywhere` |
| `real_person.py`: who is behind a face | which character (in character), or which player (out of character only) | character: `character_behind`, `find_for_gm_tool`, `sheet_in_room_for_gm_tool`, `sheets_by_real_name`, `rows_by_real_name`, `sheet_by_any_name`; player: `objects_for_page`, `player_tenure_behind` |

- A face not worn now reaches nobody who can only see. A masked character's real name reaches
  them only for the character, staff, a GM acting as a GM and a viewer who has seen through.
- A face I know is never swapped for the face worn now and never reduced to the character. A
  record (an accusation, a keepsake, a dedication, an honour) may name any face.
- A temporary mask appears in no list or picker a player can browse, worn or not, because the
  list would show which masks are out in the world. A letter never addresses one. A new picker
  reads `listed_faces`, or `browsable_by` to keep the account's own faces. A list of what was
  recorded (an event's guest list, `events.services.invitations_shown_to`) shows an entry for
  one only to the people who run the record and the character named.
- Contact where the player types a face's whole name or clicks it (vault access, an invitation,
  a hire) also reaches any other face while it is worn, so a temporary mask taken off cannot be
  contacted. One scene's own persona list shows who spoke there, masks included.
- A request that may name somebody elsewhere answers a face not worn now exactly as it answers
  a person who is not here, under the face named. A command that takes a name from anywhere uses
  `person_named_anywhere`; an invitation takes `contact_face`; an action that needs presence
  adds `face_reaches` to its own absent-person refusal.
- Neither question of `real_person` causes a real name to be shown to a viewer who does not
  know it: word the reply with `get_display_name(viewer)`.

## Key Files

The per-file descriptions (models, services, views, serializers, history) are in `REFERENCE.md`. These
excerpts from them are the rules and traps that apply when editing the files named:

### `models.py`

- **`Block`** (#1278): one player blocking another, persona-scoped by default (`blocker_persona` ↔
  `blocked_persona`) with an `account_level` opt-in; keyed on `PlayerData` so it follows the person
  across re-rosters. Resolution + lifecycle in `block_services.py` (`coded_block_active`,
  `sheet_blocked_for_viewer`, `hidden_persona_ids_for_viewer`, `lift_block`, `finalize_expired_blocks`).
  Wired into the profile gate (404), social-action refusal, and feed visibility. A block or an IC
  mute closes a social action to the sender through `social_action_closed_to_sender`
  (`action_services.py`, #5412): the request service, `SocialConsentPrerequisite` and the persona
  menu all ask it, and the sender reads the same neutral line as for a consent setting; the staff
  flag a blocked request wrote is still written. Every other request one player makes and
  another answers (trade, treatment, anima ritual, ritual session, cast, invitation) asks
  `block_services.closed_request_targets` in its service (an invitation, kept under the face it
  names, asks `closed_request_faces`), before anything is paid or written,
  and a list of waiting ones leaves such a row out with `closed_waiting_ids` (#5846; the
  callers are in `docs/systems/consent.md`). A new request
  of this shape asks both.
  The cron-clear
  (`finalize_expired_blocks`, wired into `game_clock` via `scenes.block_finalize`) is done.
  Supersedes the removed `evennia_extensions.PlayerBlockList`. Remaining: the awareness/"Character Has
  You Blocked" surface (#2086). **Account-first default (#2996 Decision 1, ADR-0204):** `create_block`'s
  own default stays persona-narrow (`account_level=False`, unchanged for internal/test callers), but
  the player-facing entry points (`CmdBlock`/`CmdMute`, `BlockViewSet.create`/`MuteViewSet.create`)
  now pass/default `account_level=True` — `block`/`mute` and the web controls are account-first by
  default; the narrower persona-only shape stays reachable as an explicit advanced opt-out
  (`block/persona`, `mute/persona`, or `account_level: false` on the create serializers).
  `block_services.account_block_active`/`blocked_player_ids_for` (#2996) are the account-first query
  seam — a single-pair check and a batched-ids sibling for queryset `.exclude()` call sites — every
  OOC surface calls, never reimplementing the check: mail, journal reactions, event invites, kudos
  (Task 2, #2996), journal feed visibility, pages/tells, and friend adds (Task 3, #2996) are all
  wired. Pages/tells upgraded from flag-only to delivered-suppressed (the recipient never receives
  it; the sender's own surface, including the pre-existing `BlockContactFlag` staff signal, stays
  byte-identical) — the one IC-adjacent surface allowed to suppress delivery, since a page is
  genuinely OOC and carries no RP-leak risk (unlike say/pose/whisper, which stay flag-only, see
  ADR-0204). Journal feed visibility hides a blocked account's entries **both directions**
  (`journals.services.exclude_blocked_and_muted_authors`). Friend adds
  (`friend_services.add_friend`/`add_friend_all_characters`) reject a blocked pair with a shared
  neutral failure — the fan-out path loops through the gated single-add rather than duplicating the
  check. Player-authored scene target writes also use
  `social_control_excluded_target_ids` before `create_interaction` writes an
  `InteractionTargetPersona`; the refusal is neutral and preserves the draft, while
  system-authored outcomes remain outside this gate (#3827).

- **`InteractionReadReceipt`** (#3759): private, cross-device per-account read-state marker on a
  pose. Mirrors `InteractionReaction`'s partition-bridge shape (`interaction` FK with
  `db_constraint=False` + denormalized `timestamp`, since `Interaction`'s real DB PK is the
  composite `(id, timestamp)` of its monthly-partitioned table), plus `account` FK and
  `seen_at` (auto-now-add). Unique per `(interaction, timestamp, account)`. Never serialized to
  any viewer other than the reading account.
- **`InteractionTargetPersona`**: Explicit IC targets for a row. Written by the shared
  `write_target_personas` helper (`interaction_services.py`); drives the reader's
  involvement mark and `attention.ts`'s `direct` badge tier - NOT reader thread/group
  derivation (#3787, ADR-0293: targeting and grouping are separate concerns, or a
  multi-target fight would fragment into one reader group per victim). `create_interaction`
  validates a player's own tagging against `reachability.persona_can_receive` before
  writing; combat's own writers (`world.combat.interaction_services`) skip that check
  deliberately - a resolved action's targets are already governed by the encounter's own
  targeting rules, and Battle scenes have no location for presence to test against.
- **`Boon`** (#2540, `boon_models.py` + `boon_services.py`): the payload of a structured social ask. Its fields and kinds are in `REFERENCE.md`.

  **Slice 2 wired the full loop:** `create_action_request(boon=BoonAsk(...))`
  validates eligibility up front (`validate_boon_ask`, dial 1 — penniless-target money / unheld item /
  empty deed / vault-stub asks are rejected before any row exists) and persists the `Boon` row
  BEFORE NPC auto-resolve, so the defender sees the ask pre-consent. The `boon` **resolver**
  (`register_resolver`, imported by `world.scenes.apps.ready`) fires on both consent paths — NPC
  auto-accept and piloted accept — fulfilling on success (`fulfill_boon`; MONEY via
  `currency.transfer`, VAULT_ITEM via the org vault's audited `withdraw_item_from_vault` with the
  target as authority and the asker as recipient, HELD_ITEM via a lean sheet-level hand-over —
  unequip → object move/dematerialize → holder switch → `OwnershipEvent(TRANSFERRED)` with the
  scene's presented personas snapshotted, MATERIAL via the bucket spend/credit pair (see `REFERENCE.md`) —
  and DEED RP-only; every kind fulfills) and charging
  the per-Boon **stacking** affection cost (`BOON_AFFECTION_COST` PLACEHOLDER, boon-keyed
  `AffectionShift` — serial asks wear out welcome; the hit never decays). **Fulfillment must NOT
  ride `BoonAction.execute()`** (consent paths never call it — the Blackmail-mint asymmetry) nor a
  seeded `SHIFT_AFFECTION` effect (the consent path's `ResolutionContext` is sceneless).

  **Co-presence gate (2026-08-27 fix wave 3 ruling):** `pointer_known_items_for_target` returns
  `[]` (never an error — `sum_tiers`/`material_categories` stay unaffected) unless the asker's
  active persona and the target persona currently share an active scene
  (`_asker_and_target_share_an_active_scene`, reusing the canonical
  `interaction_services.get_active_scene` location→scene resolver — same room + a currently-active
  non-battle scene there). `pointer_items` must not become a remote discovery surface: holder
  identity is story knowledge (a `Clue`/`CodexEntry` can already target a persona directly); this
  endpoint's legitimate case is narrowing a vague pointer to a concrete item IN PERSON, not
  answering "what does Persona X hold" from anywhere in the game. Named-item ask VALIDATION
  (`character_has_item_pointer`, in `REFERENCE.md`) is unaffected — a boon ask itself already goes through the
  action-dispatch flow, which does **not** currently enforce that `target_persona` shares a scene
  with the asker (verified 2026-08-27 — a caller can still dispatch `create_action_request` at an
  out-of-scene persona; the FE candidate list narrows to `scene.participants` but nothing
  server-side blocks it — flagged, not fixed, per the ruling's scope).

### `interaction_services.py` -- outcome delivery (#3807)

- **An ephemeral scene writes no line** (#5373): `create_interaction` and
  `create_action_interaction_core` return an unstored row (`Interaction.unstored`, negative
  id) there, delivered like a stored one. A writer that points a foreign key at a returned row
  assigns `Interaction.stored` (`None` when unstored). See "An ephemeral scene writes no
  line" in `docs/systems/scenes.md`.
- **`deliver_outcome_interaction(interaction, *, location)`**: the shared delivery seam for a
  persisted, system-authored outcome row (a resolved social-check result, a treatment outcome,
  a cast outcome pose). Registers a `transaction.on_commit` callback that pushes the WebSocket
  payload via `push_interaction(interaction, location=location)` and sends the same
  `interaction.content` as plain text to the non-web sessions of exactly the objects the push
  reached (telnet parity). Every production `create_interaction` call must reach a delivery
  seam in the same or an enclosing function -- enforced by `tools/lint_undelivered_interaction.py`
  (the `undelivered-interaction` pre-commit hook) and the `outcome-delivery-reviewer` agent. See
  "Result delivery" in `docs/systems/scenes.md` and ADR-0297.

### `pending_actions.py` (#5381)

- **What an interaction shows of an action its target has not answered** (ADR-5381-M). A request
  stores the pose, say, whisper or table talk it was sent with
  (`SceneActionRequest.source_interaction`; `create_action_request(source_interaction=, aim=)`
  checks it is the initiator's own writing in the scene), and nothing is guessed on read.
  `pending_requests_by_interaction(rows)` finds, in one query for a feed page, the PENDING requests
  stored with each row, and `pending_actions_payload(requests, viewer, actor_name=)` builds the
  feed's `pending_actions` (`InteractionListSerializer.get_pending_actions`): the action's name, the
  target as the viewer knows them (`shown_names`) and the sentence, "<Actor> is trying to <attempt
  phrase>[ <aim>]." (`attempt_line`; the phrase is `ActionTemplate.attempt_phrase`, rendered by
  `actions/attempt_phrases.py`; the aim is `SceneActionRequest.aim`, checked by `clean_aim`). The
  line rides the row, so the row's readers are its readers: never add a visibility rule here.
  `own_attempt_line` is the telnet answer ("You try to calm Hobb down.") and
  `SceneActionRequestSerializer.attempt_line` the consent prompt's sentence.
  `notify_request_interaction_changed` is called by `create_action_request` and
  `respond_to_action_request` so readers read the row again. Never put anything else of the request
  in that payload: no difficulty, no check context. The result follows the same interaction:
  a request with no explicit `delivery` that was sent with a whisper, a mutter or table talk
  is routed to that interaction's receivers and the target
  (`action_services._route_like_source_interaction`), never to the room.

### `participation.py` (#3867, ADR-0300)

- **`has_entered(scene, character_sheet_id)` / `entered_sheet_ids(scene)`**: who is in a
  scene, read off its log (`ENTRANCE_MODES`: pose, say, emit). Never stored. Feeds
  `persona_can_receive`'s room-heard branch, `record_interaction`'s entrance marking and the
  `room_state` payload's `in_scene`/`viewer_entered`. `SceneParticipation` is the admin and
  read-membership question, not this one.

### `round_services.py`

- `resolve_scene_round(scene_round)`: Unconditional resolver — binds this round's Succor challenges
  (`ensure_succor_challenges_for_round`, #1744), runs declared CHALLENGE actions in
  initiative order, fires the end-round tick (which advances acute conditions — DoTs, bleed-out, plummet),
  resolves any pending out-of-combat sudden-harm Interpose beats (`resolve_pending_interpose_harm`,
  #1316), then either advances to the next round or **auto-ends**. **Succor and Interpose
  declarations are excluded from `_resolve_scene_declarations`'s generic challenge-resolution sweep
  and its end-of-sweep delete** (#1744 bugfix, extended to Interpose in #1316) — a pending Succor
  row has `challenge_instance=None` (identified instead by `succor_target`) and a pending Interpose
  declaration is identified by `interpose_target`, so feeding either into the CHALLENGE sweep would
  crash on `req.challenge_instance.location`, and deleting a Succor row early would erase
  `SceneActionDeclaration.succor_resolution`'s cache before `get_cover_for` (called from the END
  tick) can ever read it. A leftover Succor or Interpose row from a past round is harmless —
  `round_number` advances every round and both readers only match the current one, and
  `set_scene_round_mode`'s out-of-STRICT guard counts the current round's deferred declarations
  only for the same reason (#3657 tranche 5: counting every row on the round, a strict round
  that had seen one Succor or Interpose could never leave STRICT after a force-resolve). (a `start_reason==DANGER` round COMPLETES once
  `_danger_persists` is False — no ACTIVE participant still carries an acute danger condition).

### `views.py`

  - **Designed creation (#1127):** `create-established` / `create-mask` POST actions are the only
    creation surface (telnet `persona create|mask` mirrors them). Both call the validated services
    `scenes.services.create_persona` (ESTABLISHED; capped by
    `settings.MAX_ESTABLISHED_PERSONAS_PER_SHEET`, staff bypass) and `create_mask` (TEMPORARY
    anonymous mask, optionally applying a #1110 disguise overlay + switching the worn face). PRIMARY
    is never created here. Creation copies **no** descriptors from sibling faces — the
    descriptor-never-auto-attach privacy invariant (#1109) holds structurally.

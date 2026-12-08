# Scenes System - Roleplay Session Recording & Identity

Captures and manages roleplay sessions with participant tracking, interaction recording, story integration,
the unified Persona identity system, and non-combat scene rounds.

## Finding another person (#5403, ADR-5403-C)

Every command or action that acts on another person uses one of three services. Never write a
lookup of your own: the `person-lookup` hook (`tools/lint_person_lookup.py`) rejects a name
filter on `Persona`, through a persona relation or on a character's real name anywhere else
(`# noqa: PERSON_LOOKUP - <reason>` suppresses, and the reason is required).

| Service | Use it for | Functions |
| --- | --- | --- |
| `name_search.py`: someone I can see | a typed name or clicked id of someone in front of me; answers with the face worn here | `caller.search` (through `narrow_to_worn_names`), `rows_named`, `matches_typed_name`, `face_reaches`, `worn_persona` |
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

### `models.py`
- **`Scene`**: Primary scene entity with title, status, location, summary, privacy_mode
- **`SceneParticipation`**: Account participation tracking in scenes. `is_gm` is the single
  predicate every GM-combat surface gates on (`Scene.is_gm`, `_actor_may_gm_encounter`,
  `IsEncounterGMOrStaff`). Three writers: `_enroll_lead_gm_on_scene`
  (`world/stories/services/crossover.py`, #2113) for crossover Lead GMs;
  `scene_admin_services.enroll_present_table_gms` (#2113) — auto-flags a present account
  that owns an ACTIVE `GMTable` with an *other* present character holding an active
  `GMTableMembership` on it; called from `StartSceneAction.execute()` on both the
  new-scene and mid-scene-join paths; and `CreateBattleAction.execute()`
  (`actions/definitions/battles.py`, #2010) — grants the staging GM `is_gm` on the new
  Battle's backing Scene via the same `update_or_create` pattern, so the battle-scoped
  staging actions' `_actor_may_gm_battle` recognizes this GM as the battle's own, not
  merely staff. `GrantSceneGMAction` (`scene gm <name>`,
  `actions/definitions/scenes.py`) is the fallback explicit grant for cases
  auto-detection can't reach, gated on `actor_can_administer_scene` + target `GMProfile`.
  See "Scene Administration" in `docs/systems/scenes.md` for the full design.
- **`Persona`**: Unified identity model with PersonaType (PRIMARY/ESTABLISHED/TEMPORARY/ALTERNATE). FK to CharacterSheet
  (source of truth); partial unique constraint ensures one PRIMARY per sheet
- **`Persona.description`** (#4033): a mask's own prose, written by its player through
  `face_services.set_persona_description`; read only by `look` and the sheet via
  `persona_display.mask_description` (PRIMARY has none). **`FacePlaceholderConfig`** (#4889,
  singleton): the one picture a face with no portrait shows, `get_face_placeholder_config()`;
  `face_services.set_face_portrait` writes a face's portrait (a private copy under the opaque
  `faces/` folder, through the one upload limit) and `sync_persona_portrait` sets a persona's
  `thumbnail` and `thumbnail_url` together.
- **`PersonaDiscovery`**: Records that a character discovered two personas are the same person
- **`Block`** (#1278): one player blocking another, persona-scoped by default (`blocker_persona` ↔
  `blocked_persona`) with an `account_level` opt-in; keyed on `PlayerData` so it follows the person
  across re-rosters. Resolution + lifecycle in `block_services.py` (`coded_block_active`,
  `sheet_blocked_for_viewer`, `hidden_persona_ids_for_viewer`, `lift_block`, `finalize_expired_blocks`).
  Wired into the profile gate (404), social-action refusal, and feed visibility. A block or an IC
  mute closes a social action to the sender through `social_action_closed_to_sender`
  (`action_services.py`, #5412): the request service, `SocialConsentPrerequisite` and the persona
  menu all ask it, and the sender reads the same neutral line as for a consent setting; the staff
  flag a blocked request wrote is still written. The cron-clear
  (`finalize_expired_blocks`, wired into `game_clock` via `scenes.block_finalize`) is done.
  Supersedes the removed `evennia_extensions.PlayerBlockList`. Remaining: the awareness/"Character Has
  You Blocked" surface (#2086). **Account-first default (#2996 Decision 1, ADR-0204):** `create_block`'s
  own default stays persona-narrow (`account_level=False`, unchanged for internal/test callers), but
  the player-facing entry points (`CmdBlock`/`CmdMute`, `BlockViewSet.create`/`MuteViewSet.create`)
  now pass/default `account_level=True` — `+block`/`+mute` and the web controls are account-first by
  default; the narrower persona-only shape stays reachable as an explicit advanced opt-out
  (`+block/persona`, `+mute/persona`, or `account_level: false` on the create serializers).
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
- **`Mute`** (#1278, #2996): the lighter, **one-way** sibling of Block — a player filters a persona
  out of their own view (IC and/or OOC), reversible; IC target exclusion is enforced for
  player-authored target writes (#3827), and the muted party is never told why.
  `mute_services.py` (`muted_persona_ids_for_viewer`, `set_mute`, `unmute`); the IC side is wired into
  the scene feed (muted personas skipped). The OOC side reaches pages and the room `ooc` line
  (#4337): `ooc_muter_account_ids(persona=...)` answers, in one query, which accounts OOC-muted
  the face being worn, so a room broadcast leaves them out. An account-level mute does not
  follow the player to another face there: the room would see the muter left out and the
  silence would link the faces (ADR-0204). The OOC
  channel, the "actions still show without text"
  refinement, the opt-in reveal, and the "N hidden" feed divider are follow-ups (#2087).
  **Account-level (#2996):** `muted_player` — a nullable `PlayerData` FK, snapshotted at creation
  exactly like `Block.blocked_player` (never re-derived from `muted_persona` at query time; null for
  mutes created before #2996, no data migration) — plus `account_level` (bool). `set_mute` gained the
  `account_level` opt-in (escalate-only on update, mirroring `share_block_account_wide`'s one-way
  semantics — a plain IC/OOC scope toggle never downgrades an existing account-level mute). Now
  defaults `True` from `+mute`/`MuteViewSet.create` too, for symmetry with Block's Decision 1 default
  — persona-narrow stays reachable via `+mute/persona` or `account_level: false`.
  `mute_services.account_muted`/`muted_player_ids_for` are the account-first query seams (single-pair
  + batched), mirroring `account_block_active`/`blocked_player_ids_for` — one-way throughout: an
  account-level mute only ever narrows the *muter's* own reads (journal feed, mail, event invites,
  kudos, ...), never the muted party's.
- **`BlockContactFlag`** (#1278): the anti-derivation awareness layer. When a *blocked* player reaches the
  blocker via another identity (circumvention the coded block can't prevent without leaking the alt),
  `block_services.flag_blocked_contact_attempt` records it for staff (anchored on accounts + personas;
  zero signal to either player). Hooked into `action_services.create_action_request` and the direct
  communication actions (`WhisperAction`, directed `SayAction`/`PoseAction`, `CmdPage`). Staff triage
  via admin. Remaining: the player-facing generic "Character Has You Blocked" warning (#2086).
- **`Interaction`**: Atomic IC interaction record (pose, say, whisper, etc.) with privacy controls
- **`InteractionFavorite`**: Private bookmarks for cherished RP moments
- **`InteractionReaction`**: Emoji reactions on interactions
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
- **`InteractionThread`** (#3787): ANCHORED, not a membership bag. Its members are the
  interactions answering one another, and the anchor is derived as the first member
  (`thread_services.thread_anchor_ids`, `Min("id")`) rather than stored on the thread.
  The anchor is a member of its thread. A row's `thread` means the thread containing
  the answer, and an unanswered root pose keeps `thread_id` null. Answering a reply
  NESTS a thread: `parent` is the enclosing thread, while the top of the tree is
  derived by walking `parent`; readers group by that derived root. There is no
  one-thread-per-anchor constraint or `InteractionReply` bridge - a flat container
  plus an edge table was two mechanisms for one topology. See "Scene Interaction Threads"
  in `docs/systems/scene-interaction-threads.md` and ADR-0293.
- **`SceneSummaryRevision`**: Collaborative summary editing for ephemeral scenes
- **`SceneRound`**: Non-combat round/turn structure anchored to a room. Fields: `mode` (`SceneRoundMode`),
  `advance_quorum_pct`, `max_actions_per_round`, `per_target_repeat_lock`. `mode` and `start_reason` are
  fully orthogonal — the persistence layer never rewrites one from the other (#1466). Danger is no longer
  a round *type*: an acute peril ensures a STRICT `SceneRound(start_reason=DANGER)` via
  `ensure_round_for_acute_condition`, ticked at round resolution like any STRICT round. One active round
  per room (UniqueConstraint on non-COMPLETED status).
- **`SceneRoundDefaultsConfig`** (singleton pk=1): staff-tunable defaults for new scene rounds. Fields:
  `default_mode`, `advance_quorum_pct`, `max_actions_per_round`, `per_target_repeat_lock`,
  `anti_spam_seconds`, `abandonment_grace_rounds` (#1479: N action-driven beats an abandoned
  downed victim waits for rescue before their fate resolves; default 2),
  `sudden_harm_interpose_threshold` (#1316: minimum out-of-combat sudden-harm amount that
  justifies holding for a reactive Interpose beat instead of applying it immediately; default 10).
  Retrieved via `get_scene_round_defaults_config()` (get-or-create pattern).
- **`SceneActionDeclaration`**: Per-round ledger of participant actions. `is_immediate=True` for
  OPEN/POSE_ORDER resolved actions; `is_immediate=False` for deferred STRICT declarations. Carries
  `target_persona` FK and `is_pass` bool. No unique-per-round constraint — multiple actions per round
  are allowed (up to `max_actions_per_round`). `succor_target` FK (`SceneRoundParticipant`, #1744)
  names the ally this declaration shelters from a round-ticked hazard, paired with a cached
  `succor_resolution` float (this round's graded Succor outcome, read by `get_cover_for`).
  `is_rally` (#3771) marks the record of a Rally outside a fight: it counts against no action limit,
  and a second one that round is refused. Break Free inside a scene round is likewise once a turn.
  Both refusals read the action engine's cooldown message
  (`ActionDispatchError.ANTI_SPAM_COOLDOWN`).
  `interpose_target` FK (`SceneRoundParticipant`, #1316) names the ally this declaration guards
  against out-of-combat sudden harm — the scene-round sibling of `succor_target` — but has no
  paired resolution-cache field: `resolve_pending_interpose_harm` reads it directly at round
  resolution instead of caching an outcome onto the declaration row.
- **`SceneRoundParticipant`**: A character taking turns in a `SceneRound`.
- **`PendingSuddenHarm`** (#1316): a one-shot out-of-combat damage payload held pending a
  reactive Interpose beat. `target_sheet` (FK `CharacterSheet` — multiple unresolved rows may
  exist per target at once, e.g. a single Consequence with two DEAL_DAMAGE effects against the
  same target), `scene_round` FK (the bootstrapped DANGER round bound to resolve it), `amount`,
  `damage_type` (nullable FK `DamageType`), `source_description`. Created by
  `world.scenes.sudden_harm.arm_or_apply_sudden_harm` when a bystander is present and the harm
  clears `SceneRoundDefaultsConfig.sudden_harm_interpose_threshold`; resolved and deleted by
  `world.scenes.sudden_harm.resolve_pending_interpose_harm` at that round's resolution.

- **`Boon`** (#2540, `boon_models.py` + `boon_services.py`): the payload of a structured social ask
  ("ask a head/NPC for a thing, backed by a social roll"), attached 1:1 to a `SceneActionRequest`.
  Fields: `kind` (`BoonKind`: MONEY/HELD_ITEM/VAULT_ITEM/DEED/MATERIAL), `amount`, `item_instance`,
  `deed_text`, `fulfilled_at`, `material_category` (nullable FK → `items.MaterialCategory`, MATERIAL
  asks only).
  **Slice 2 wired the full loop:** `create_action_request(boon=BoonAsk(...))`
  validates eligibility up front (`validate_boon_ask`, dial 1 — penniless-target money / unheld item /
  empty deed / vault-stub asks are rejected before any row exists) and persists the `Boon` row
  BEFORE NPC auto-resolve, so the defender sees the ask pre-consent. The `boon` **resolver**
  (`register_resolver`, imported by `world.scenes.apps.ready`) fires on both consent paths — NPC
  auto-accept and piloted accept — fulfilling on success (`fulfill_boon`; MONEY via
  `currency.transfer`, VAULT_ITEM via the org vault's audited `withdraw_item_from_vault` with the
  target as authority and the asker as recipient, HELD_ITEM via a lean sheet-level hand-over —
  unequip → object move/dematerialize → holder switch → `OwnershipEvent(TRANSFERRED)` with the
  scene's presented personas snapshotted, MATERIAL via the bucket spend/credit pair (see below) —
  and DEED RP-only; every kind fulfills) and charging
  the per-Boon **stacking** affection cost (`BOON_AFFECTION_COST` PLACEHOLDER, boon-keyed
  `AffectionShift` — serial asks wear out welcome; the hit never decays). **Fulfillment must NOT
  ride `BoonAction.execute()`** (consent paths never call it — the Blackmail-mint asymmetry) nor a
  seeded `SHIFT_AFFECTION` effect (the consent path's `ResolutionContext` is sceneless).
  **Money asks are relative sum tiers** (#2540 ruling): `BoonSumTier` MINOR/FAIR/GREAT *to the
  target*, never raw coppers — `boon_sum_values` (tier → concrete coppers off the target's purse,
  the UI display seam; OOC reveal accepted) freezes the value onto `Boon.amount` at ask time, and
  a penniless target simply presents no money option. `npc_boon_tier_shift` is the mandatory
  dial-2 NPC band (for money the chosen tier IS the band)
  (`resolved_difficulty_word(extra_tier_modifier=…)`); a piloted defender's difficulty choice
  rules — never band-shifted. Seeds: `Boon` template (`world/seeds/social_actions.py`) + `boon`
  consent category under `antagonism` (`world/seeds/consent.py`).
  **Exact-pointer predicate:** `character_has_item_pointer(*, sheet, item)` —
  True when the sheet's roster entry holds prior knowledge naming `item` (or its template with
  no instance pinned): a discovered `Clue` with `target_kind=ITEM`, a KNOWN `CodexEntry`, or
  known `SecretKnowledge` — via the matching item-pointer FKs on `clues.Clue` / `codex.CodexEntry`
  / `secrets.Secret` (see `docs/systems/investigation_and_discovery.md`). Answers knowledge only
  (a destroyed item can still be "known"); callers needing liveness check separately.
  **Wired into `validate_boon_ask` (2026-08-27 exact-pointer ruling, #2540 slice 3):**
  `_validate_held_item_ask`/`_validate_vault_item_ask` additionally require
  `character_has_item_pointer(sheet=asker_sheet, item=item)`, with `asker_sheet` threaded in from
  `create_action_request`'s `initiator_persona.character_sheet` — a pointer-less ask on a valid,
  target-held item id still fails, with a neutral `BOON_NO_POINTER_TEXT` message that never
  reveals whether the item exists or is held (the API cannot be curled around the UI).
  `pointer_known_items_for_target(*, asker_sheet, target_persona)` is the boon-options display-seam
  counterpart — the asker's pointer-known items relevant to THIS target (held or in an accessible
  vault), computed from the asker's OWN pointers via a handful of batched queries, NEVER a browse
  of the target's actual holdings; surfaced as `boon-options`' `pointer_items` field
  (`[{item_instance_id, name, source: "held"|"vault"}]`), which requires an `initiator_persona`
  query param owned by the caller (pointer knowledge is private).
  **Co-presence gate (2026-08-27 fix wave 3 ruling):** `pointer_known_items_for_target` returns
  `[]` (never an error — `sum_tiers`/`material_categories` stay unaffected) unless the asker's
  active persona and the target persona currently share an active scene
  (`_asker_and_target_share_an_active_scene`, reusing the canonical
  `interaction_services.get_active_scene` location→scene resolver — same room + a currently-active
  non-battle scene there). `pointer_items` must not become a remote discovery surface: holder
  identity is story knowledge (a `Clue`/`CodexEntry` can already target a persona directly); this
  endpoint's legitimate case is narrowing a vague pointer to a concrete item IN PERSON, not
  answering "what does Persona X hold" from anywhere in the game. Named-item ask VALIDATION
  (`character_has_item_pointer`, above) is unaffected — a boon ask itself already goes through the
  action-dispatch flow, which does **not** currently enforce that `target_persona` shares a scene
  with the asker (verified 2026-08-27 — a caller can still dispatch `create_action_request` at an
  out-of-scene persona; the FE candidate list narrows to `scene.participants` but nothing
  server-side blocks it — flagged, not fixed, per the ruling's scope).
  **MATERIAL kind (slice 3, #2540):** `BoonAsk.material_category_id` + `sum_tier` (reuses money's
  MINOR/FAIR/GREAT labels — but NEVER a computed value, deliberate money asymmetry). The
  boon-options endpoint's `material_categories` is the STATIC public `MaterialCategory` list,
  `[{id, name}]`, **never filtered by the target's holdings** (a holdings-filtered picker would
  leak wealth OOC — the controller ruling accepts the honest-refusal boolean reveal at ask time
  instead, below). `_validate_material_ask` (dial 1) only checks the ask is well-formed (a real
  category + a real tier) — the target's bucket is deliberately NOT part of eligibility.
  **Honest unavailability:** `check_boon_availability`, called from `create_action_request`
  immediately after `validate_boon_ask`, raises `BoonUnavailable` (a distinct exception, NOT
  `ValidationError`) when a well-formed MATERIAL ask names a category the target's
  `material_value` bucket is empty of — for BOTH NPC and piloted targets, before any
  `SceneActionRequest` row exists (no roll, no consent burn, no affection drain; a piloted ask
  never reaches their queue). `SceneActionRequestViewSet.create` maps `BoonUnavailable` to a
  **200** `{"boon_refused": true, "detail": ...}` rather than a 400 — a deliberate non-error-UX
  choice over the payload-less-boon guard's 400 (that path has no visible client error surface
  today; a 200 keeps the diegetic refusal (`BOON_MATERIAL_REFUSAL_TEXT`, PLACEHOLDER copy) in the
  mutation's success flow). `_fulfill_material` computes the granted amount fresh AT FULFILLMENT
  (tier pct of the target's *current* bucket, min 1 when non-empty — never frozen at ask time
  like money's `amount`), then `spend_materials` (target) → `credit_materials` (asker)
  (`world.items.gems.buckets` — the module lives under `gems/` despite the generalization);
  `InsufficientMaterialStock` (a post-consent bucket drain between ask and grant) is wrapped as
  `ValidationError`, riding the same #1164 log-and-stamp unfulfillable path every other kind uses.
  **Explicit dispatch (recon trap fix):** `validate_boon_ask` and `fulfill_boon` both dispatch on
  `kind` through an explicit per-kind table (`_BOON_ASK_VALIDATORS` / `_BOON_FULFILLERS`) — a kind
  with no table entry raises `ValueError` loudly; the original if/elif chains had an implicit DEED
  fallthrough on an unrecognized kind.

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
- **`outcome_recipients(interaction, *, location)`** (#5373): the objects an Interaction reaches live,
  the audience `push_interaction` delivers to. `deliver_wheel` (`world/checks/theater.py`) sends a
  roll's wheel to this audience, so the wheel and the row it belongs to reach the same people. A
  scene action's rolled steps are recorded against the result row (`_record_template_consequence_outcomes`),
  and `InteractionListSerializer.get_check_lines` plus the live `interaction` frame carry them as
  `check_lines`. Previously a social result scheduled staged wheels for the roller and target only;
  now `_schedule_check_outcome_theater` delivers one two-level wheel per rolled step to that audience.
  Telnet sessions of the same audience are sent each recorded roll's line ahead of
  the row's narration (`tell_recorded_rolls_to_non_web`, `world/mechanics/reactions.py`, which
  reads each roll back from the row, so a scene action's line has the same label and face as the
  web's check line); the stored content is unchanged. It does the same for every roll recorded on
  a row (fight rolls, favor invocations). A scene action's result row names its target as a
  target persona and stores no receiver: a receiver row would make the feed treat it as directed
  and hide it from a bystander the live push reached.
- **`send_outcome_text_to_non_web(interaction, *, location)`**: the telnet-parity half of
  `deliver_outcome_interaction`, run immediately rather than on commit, for a caller that
  pushes the payload synchronously itself (combat's encounter OUTCOME line, which must land
  before the aftermath digest, #4091). Same recipients as the push; webclient sessions skipped.
- **`broadcast_scene_emit(..., scene_scoped_push=True)`** (the GM prompt release path, #4101):
  its live push into the scene's own room now also sends the text line
  `send_outcome_text_to_non_web` sends, to the same recipients (#3657 tranche 11). Before, the
  scene-scoped branch pushed only the structured web frame, so a prompt's authored room line
  released on close (`gm prompt dismiss`, or `send` with the room leg uncovered) reached the
  web feed and no telnet onlooker. The record-only branches (no location, scene not live) are
  unchanged, and so is the default non-scoped push every other caller uses.
- **`push_interaction(..., *, location=None)`**: gained an optional `location` kwarg (#3807).
  Omitted, it resolves from the writer persona's own character location, byte-identical to
  before. A caller passes it explicitly for a Narrator-authored row, since the Narrator's
  character is never physically placed anywhere.
- **`notify_interaction_changed(interaction)`** (#4508): on commit, sends the ids-only
  `interaction_changed` frame (`interaction_id`, `scene_id`) to the pose's audience, the same one
  `push_interaction` reaches (`_delivery_audience`). Call it from any service that changes what a
  viewer sees of a pose: endorse and retract, entry endorsement, dramatic-moment tag, reactions.
  The page refetches that row per viewer, so the frame never carries viewer-specific data.
- **`scene_entry_endorsements_for(scene)`** (#4508): the scene's entry endorsers by sheet, shared
  by the feed, the single-pose retrieve and the live `interaction` frame's `entry_endorsers`.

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

### `line_rendering.py` (#3858, ADR-0299)
- **`render_line(name, mode, content, *, language_name=None, place_name=None,
  actor_name=None)`**: the one
  formatter that puts the actor into a pose or say line, at display time, for the WebSocket
  payload (`InteractionPayload.line`), the REST row (`InteractionListSerializer.line`) and telnet
  (`PoseAction` with `{caller}`, whisper, mutter, the companion emote). Pure; `content` is
  never changed. Two lead-ins (#4128): a whisper whose content opens with `:` is the emote form
  and reads `Quietly, Name ...`; a line with a `place_name` (tabletalk, a pose at a place) opens
  `At <place>, `. Every caller that knows the place passes it (`_line_for` reads the payload's
  `place_name`, the serializer `get_place_name`, `PoseAction`'s telnet broadcast the resolved
  place). Tabletalk is a pose at a place on every path (`CmdTabletalk` and the web `tt` mode both
  dispatch `PoseAction`), so its say form is written as a pose (`tt says, "I fold."`); the
  formatter already renders `SAY` at a place for a future say-at-place path. Tests:
  `tests/test_line_rendering.py`.

### `participation.py` (#3867, ADR-0300)
- **`has_entered(scene, character_sheet_id)` / `entered_sheet_ids(scene)`**: who is in a
  scene, read off its log (`ENTRANCE_MODES`: pose, say, emit). Never stored. Feeds
  `persona_can_receive`'s room-heard branch, `record_interaction`'s entrance marking and the
  `room_state` payload's `in_scene`/`viewer_entered`. `SceneParticipation` is the admin and
  read-membership question, not this one.

### `constants.py`
- **`BoonKind`** (`TextChoices`, `action_constants.py`): what a Boon asks for (MONEY / HELD_ITEM /
  VAULT_ITEM / DEED / MATERIAL).
- **`SceneRoundMode`** (`TextChoices`): `OPEN` (immediate, unbounded), `POSE_ORDER` (immediate,
  quota-gated — quorum advances the round), `STRICT` (declare-then-batch-resolve).
  Social rounds default to `POSE_ORDER`; danger rounds are `STRICT` (#1466).

### `round_context.py`
- **`SceneRoundContext`**: `RoundContext` implementation backed by a `SceneRound`.
  - `is_declaration_open`: `True` only when `mode==STRICT` and status is DECLARING. Danger rounds are
    STRICT, so they gather declarations like any other STRICT round (no special-case). POSE_ORDER and
    OPEN rounds resolve immediately — declarations are never gathered.
  - `is_repeat_blocked(actor, action_ref, target_persona)`: OPEN → always False; STRICT → True when the
    declaration window is closed; POSE_ORDER → True when `actions_this_round >= max_actions_per_round`
    or `per_target_repeat_lock` and the target was already hit this round.
  - `record_immediate_action(actor, action_ref, target_persona)`: No-op for OPEN/STRICT; for POSE_ORDER
    writes a ledger row via `record_pose_order_action` and calls
    `advance_pose_order_round_if_quorum`.
  - `get_cover_for(target, damage_type) -> float` (#1744): the scene-round sibling of
    `CombatRoundContext.get_cover_for` — resolves (and caches on
    `SceneActionDeclaration.succor_resolution`) this round's Succor cover multiplier for
    `target`. Returns `1.0` (no cover) when `target` has no ACTIVE participant or no
    `SceneActionDeclaration.succor_target` names them this round. Mirrors the combat side's
    caching contract but has no fatigue-charge step (scene rounds have no combat fatigue seam).

### `succor_content.py` (scenes)
Scene-round Succor challenge-binding (#1744) — the scene-round equivalent of combat's
`_ensure_succor_challenges`, keyed off `SceneActionDeclaration.succor_target` instead of
`CombatRoundAction`. No prior scene-round "bind a reactive challenge" plumbing existed before this.
- `ensure_succor_challenges_for_round(scene_round)`: binds a Succor `ChallengeInstance` to each
  protected ally declared this round; called from `resolve_scene_round` right before
  `_resolve_scene_declarations`, so the challenge exists in time for `get_available_actions` to
  surface it when the declared Succor action itself resolves in initiative order. Logs
  `logger.warning` and no-ops when the Succor `ChallengeTemplate` isn't seeded (mirrors
  `world.combat.services._ensure_succor_challenges`'s equivalent branch).

### `sudden_harm.py` (#1316)
Out-of-combat sudden-harm arming — the non-combat sibling of combat's Interpose. Mirrors
`world.areas.positioning.plummet.begin_plummet`'s bystander-present/absent branch: alone (or below
the configured significance threshold), harm resolves immediately, byte-identical to the pre-#1316
behavior; with a bystander present, the harm is held (`PendingSuddenHarm`) and a DANGER round is
bootstrapped so they get a genuine declare-then-resolve window before it lands.
- `arm_or_apply_sudden_harm(target, amount, damage_type, *, source_description="")`: the branch
  entrypoint, called from `world.mechanics.effect_handlers._deal_damage`. Below
  `sudden_harm_interpose_threshold`, or with nobody present who could plausibly interpose
  (`_potential_interposer_present`), applies immediately via `apply_resolved_damage`. Otherwise
  binds an Interpose `ChallengeInstance` to the target (`_bind_interpose_challenge`) and
  bootstraps (or rides) a scene round via `ensure_round_for_acute_condition`, then creates the
  `PendingSuddenHarm` row. Degrades to immediate resolution — logging a warning — if the Interpose
  `ChallengeTemplate` isn't seeded or no room is available to hold a round in.
- `resolve_pending_interpose_harm(scene_round)`: called from `resolve_scene_round` right after the
  END tick. For each `PendingSuddenHarm` bound to the round's ACTIVE participants: looks up this
  round's `interpose_target` declaration naming the victim (if any), resolves it via the unchanged
  `world.combat.services.dispatch_interpose` (mutates a `DamagePreApplyPayload` in place per the
  graded outcome, mirroring combat's `_try_interpose`), applies the resulting amount via
  `apply_resolved_damage`, then deactivates the bound Interpose `ChallengeInstance` and deletes the
  pending row. No declaration this round -> full harm lands (the AFK-safe default, inherited for
  free from the existing quorum-gated round system).

### `round_services.py`
Key service functions for scene round lifecycle:
- `actions_this_round(scene_round, participant) -> int`: Declaration count for a participant this round.
- `distinct_actors_this_round(scene_round) -> int`: Number of distinct participants with declarations.
  Both skip a Rally record (`is_rally`, #3771): a Rally uses a social slot of its own, once a round
  for each helper, and `resolve_scene_round` keeps the record until the round advances.
- `record_pose_order_action(scene_round, participant, target_persona=None)`: Write an `is_immediate=True`
  ledger row for a POSE_ORDER action.
- `advance_pose_order_round_if_quorum(scene_round) -> SceneRound`: Advance `round_number` when distinct
  actors ≥ `ceil(advance_quorum_pct / 100 × active_participant_count)`. Round stays DECLARING.
- `start_scene_round`, `advance_scene_round`, `end_scene_round`: Lifecycle transitions
  (BETWEEN_ROUNDS → DECLARING → RESOLVING → BETWEEN_ROUNDS → COMPLETED).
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
  `_danger_persists` is False — no ACTIVE participant still carries an acute danger condition). **AFK
  own-peril skip (#1480):** a present `can_act` participant who did NOT declare this round (swept as an
  implicit pass by quorum completion) is excluded from the END-tick target set, so their OWN acute
  conditions do not advance from a round they didn't engage in (ADR-0004 — an AFK character is not harmed
  while away). Declared, absent, and present-`not can_act` (unconscious) participants tick as before.
  **Downed-victim narrowing (#1479):** a DOWNED victim (present, `not can_act`, carrying an active
  acute-peril condition — Bleeding Out / Plummeting) advances on the END tick ONLY when a hostile party
  drove the round (`world.vitals.peril_resolution.hostile_drove_round` — the peril's `source_character`
  is a participant who declared this round). Otherwise the peril HOLDS (excluded from the tick) and the
  victim's acute-peril `ConditionInstance.abandoned_since_round` is stamped (once) when a potential
  rescuer is present (`potential_rescuer_present`); a later hostile-driven round clears the marker.
  `_resolve_downed_victim_peril` snapshots these decisions BEFORE `_resolve_scene_declarations` deletes
  the declaration rows. A consequence: a danger round with an abandoned downed victim resolves (advances)
  but does NOT auto-complete while the held peril persists.
  **Abandonment resolution (#1479 Task 8):** after the END tick, `_resolve_abandonment_grace` resolves
  any held (abandoned, non-advancing) downed victim who has waited out the grace window
  (`round_number - abandoned_since_round >= SceneRoundDefaultsConfig.abandonment_grace_rounds`) via the
  source-appropriate abandonment pool (`world.vitals.services.resolve_abandonment` →
  `select_abandonment_pool` → the shared death-gated `_resolve_peril_via_pool` core). Done before the
  auto-end check so a resolved peril lets the danger round complete instead of freezing in limbo.
- `resolve_solo_abandoned_victims(room, *, departing=None)`: **solo-case (#1479 Task 8)** — when a
  departure (wired into `typeclasses.rooms.Room.at_object_leave`) removes the LAST potential rescuer
  from a room, any still-downed victim there has their fate resolved IMMEDIATELY via the same
  `resolve_abandonment` path. `at_object_leave` fires before the mover leaves `room.contents`, so
  `departing` is excluded from the rescuer check (`potential_rescuer_present(..., exclude_character_id=)`).
  A single cheap room-bound query short-circuits ordinary rooms. Rescue (the bleed-out cleared via
  `remove_condition`/`perform_treatment`) before either trigger leaves no acute-peril instance, so
  `resolve_abandonment` no-ops — rescue beats the check.
- `maybe_finish_empty_scene(room, *, leaving=None)` (#1361): the scene-lifecycle
  sibling of `resolve_solo_abandoned_victims` — finishes the room's active
  `Scene` (via `finish_scene_full`) once no PC other than `leaving` remains in
  `room.contents`. Wired into `Room.at_object_leave` (movement) and
  `Character.at_post_unpuppet` (disconnect, after Evennia's own base-class
  relocation — see typeclasses/characters.py — has already removed the
  character from the room). **Skips** any scene with a live (`completed_at`/
  `concluded_at` is null) `CombatEncounter` or `Battle` attached — that
  scene's lifecycle belongs to the encounter/battle outcome, not room
  emptiness, and such scenes lack the account/participant data
  `finish_scene_full`'s broadcast step needs (a real CI-caught crash, not a
  theoretical concern). Follow-up: #1899 (combat/mission disconnect policy).
- `ensure_round_for_acute_condition(character_sheet) -> SceneRound | None`: ensures an active scene round
  for the character's room (enrolling everyone present). When none is active, creates a STRICT
  `SceneRound(start_reason=DANGER)`; when one already exists (any mode), the peril rides it. Caller
  guarantees the character is not in active combat. (Renamed from `auto_start_or_extend_danger_round`.)
- `maybe_resolve_scene_round(scene_round)`: Resolves only when quorum-gated completion is met.
- `declare_succor_scene(participant, ally) -> SceneActionDeclaration` (#1744): the scene-round
  sibling of `world.combat.services.declare_succor` — always names a specific ally (no "any
  ally" path, same rationale). Writable during an open STRICT declaration window; upserts the
  round's deferred `SceneActionDeclaration` for `participant`, setting `succor_target=ally` and
  resetting `succor_resolution` to `None`.
- `declare_interpose_scene(participant, ally) -> SceneActionDeclaration` (#1316): the scene-round
  sibling of `world.combat.services.declare_interpose` — named-ally only (mirrors
  `declare_succor_scene`'s #1744 narrowing; no fatigue charge, scene rounds have no combat fatigue
  seam). Writable during an open STRICT declaration window; upserts the round's deferred
  `SceneActionDeclaration` for `participant`, setting `interpose_target=ally`.
- `scene_round_is_complete(scene_round) -> bool`: True when enough present ACTIVE participants who *can
  act* have a deferred (`is_immediate=False`) declaration for the current round — the threshold is
  `ceil(advance_quorum_pct / 100 × present_active_count)` (the same field POSE_ORDER uses; at 100 it
  reduces to unanimity, so a GM/staff can still require everyone). Absent and present-but-`not can_act`
  participants are implicit passes (never block); an undeclared present `can_act` participant counts
  toward the denominator but not the declared count, so a quorum below 100 lets the round resolve without
  them — ending the single-AFK-participant deadlock (#1480) without a wall clock. The AFK participant's
  own peril is skipped separately at resolution (see `resolve_scene_round`).

### `views.py`
- **`SceneViewSet`**: Scene CRUD operations and filtering
- **`PersonaViewSet`**: Persona management (read + actions; **not** a `ModelViewSet` — the raw
  create was removed, #1127). `set_active` dispatches `SetActivePersonaAction`
  (key `"set_active_persona"`, `actions/definitions/personas.py`) via `dispatch_player_action`
  — the same seam the telnet `CmdPersona` uses. `set_active_persona` (service) remains the
  sole mutator of `CharacterSheet.active_persona`; the action wraps it.
  - **Designed creation (#1127):** `create-established` / `create-mask` POST actions are the only
    creation surface (telnet `persona create|mask` mirrors them). Both call the validated services
    `scenes.services.create_persona` (ESTABLISHED; capped by
    `settings.MAX_ESTABLISHED_PERSONAS_PER_SHEET`, staff bypass) and `create_mask` (TEMPORARY
    anonymous mask, optionally applying a #1110 disguise overlay + switching the worn face). PRIMARY
    is never created here. Creation copies **no** descriptors from sibling faces — the
    descriptor-never-auto-attach privacy invariant (#1109) holds structurally.
  - **Guise-Sheet authoring (#1682):** `set-profile` POST action — the web face of
    `scenes.services.set_persona_profile` (sole mutator; PRIMARY rejected; since #4229
    every changed field writes through `update_profile_text`, so a guise's bio is
    versioned like the true profile). Ownership-gated
    like `set_active` (own-sheet personas only, uniform rejection); absent fields stay
    untouched, blank fields clear. `PersonaSerializer` exposes read-only `guise_concept` /
    `guise_quote` / `guise_personality` / `guise_background` so the switcher's
    `GuiseSheetDialog` (`frontend/src/game/components/`) prefills. Telnet parity:
    `persona profile <name> …` (#1270).
- **`SceneSummaryRevisionViewSet`**: Summary revision management

### `friend_views.py` (#1727; rivalry declaration #2170 folded into #3957)
- **`FriendshipViewSet`**: the web face of the OOC friends list (`friend_services.py`) —
  list/add/remove. `list` returns the player's friendships (made by any of their characters).
  `create` takes **`viewer`/`friend` as `RosterEntry` pks** (web clients speak character ids, not
  tenure ids) plus `all_characters`; the view resolves each to its `current_tenure` server-side and
  calls `add_friend` / `add_friend_all_characters`. Tenure-scoped + alt-private, mirroring the
  Block/Mute control API. Telnet parity is `CmdFriend`/`CmdUnfriend`/`CmdFriends`. React surface:
  `frontend/src/friends/` (`FriendsTab` self-only tab + `FriendButton` on other sheets).
  **Account-block gate (#2996):** both `add_friend` and `add_friend_all_characters` reject with a
  shared neutral `ValidationError` ("not available to add as a friend right now") when an
  account-level `Block` sits between the two players (`block_services.account_block_active`,
  either direction) — checked before any `Friendship` row is written. The fan-out path
  (`add_friend_all_characters`) loops through `add_friend` per tenure rather than duplicating the
  check; since the block test is player-level, not tenure-level, it resolves identically for
  every one of the player's tenures.
- **`scenes.Rivalry` / `RivalryViewSet` are GONE (#3957)** — the double-opt-in rival
  declaration (`/api/scenes/rivals/`, telnet `CmdRival`/`CmdUnrival`/`CmdRivals`) folded into
  the relationships app's labels: the consent `RIVALS` mode and the journals Retort gate both
  now read `world.relationships.services.mutual_hostile` (each side must hold an active, known
  hostile-valence `RelationshipLabel` toward the other) instead of a dedicated declaration.
  **[ABSENT, frontend follow-up owed]** `RivalButton` (`frontend/src/friends/components/`) still
  calls the removed endpoint — it 404s until a later task points it at (or replaces it with) the
  relationships-app label UI.

### `interaction_views.py`
- **`InteractionViewSet`**: Interaction read + delete + mark_private
- **`InteractionFavoriteViewSet`**: Toggle favorites — routes through
  `world.scenes.reaction_toggle_services.toggle_interaction_favorite` (the sole mutator), the same
  seam telnet `CmdReact` reaches via `ToggleFavoriteAction` (#1341).
- **`InteractionReactionViewSet`**: Toggle reactions — routes through
  `world.scenes.reaction_toggle_services.toggle_interaction_reaction` (the sole mutator), the same
  seam telnet `CmdReact` reaches via `ToggleReactionAction` (#1341).

### `reaction_views.py` (#904)
- **`ReactionWindowViewSet`**: action-only viewset over `ReactionWindow`/`WindowReaction`
  (`reaction_models.py`). `react` (detail POST) records a reaction on an existing window via
  `react_to_window`; `react-to-interaction` (custom list POST, #911) lazily opens a
  `lazy_open` window kind (e.g. `kudos`) on an `Interaction` that has none yet via
  `react_to_interaction`, then records the reaction in one call. Reads ride the interaction
  feed — windows serialize inline on their event; all eligibility lives in the two services.
  Frontend caller (#2031): `ReactionStrip`'s first-kudos chip
  (`frontend/src/scenes/components/ReactionStrip.tsx`) calls `POST
  /api/reaction-windows/react-to-interaction/` with `kind: "kudos"` when the pose has no
  kudos-kind window yet (including the previously-null empty-windows case); once a kudos
  window exists the normal per-window row takes over and the chip disappears.

### `serializers.py`
- Scene and persona serialization for API responses
- Participant data serialization

### `filters.py`
- Scene filtering by status (Active/Completed/Upcoming)
- Persona filtering by scene, character, type
- Search by participants, location

### `permissions.py`
- Participation-based access control
- Privacy controls for disguised participation

## Key Classes

- **`Scene`**: Contains participants and interactions
- **`SceneParticipation`**: Tracks account involvement in scenes
- **`Persona`**: Unified identity with `persona_type` field (PRIMARY/ESTABLISHED/TEMPORARY/ALTERNATE). Has
  `character_sheet` FK to CharacterSheet (the source-of-truth anchor). `is_established_or_primary`
  property for permission checks. Hosts `display_ic` / `display_with_history` / `display_to_staff` helpers
- **`PersonaDiscovery`**: Stores raw discovery pairs; service functions handle resolution logic
- **`Interaction`**: Universal building block of RP recording with privacy tiers

## Three-Mode Round Framework (#1351)

Scene rounds support three action-gating modes (orthogonal to `start_reason`):

| Mode | Behavior |
|------|----------|
| `OPEN` | Every action resolves immediately, no quota. |
| `POSE_ORDER` | Actions resolve immediately; after `ceil(quorum_pct × active_count)` distinct actors |
| | have acted, `round_number` advances. Default for social rounds. |
| `STRICT` | Actions are declared into a ledger while `is_declaration_open`; the full round |
| | resolves batch when quorum-gated completion is met (`ceil(advance_quorum_pct/100 × present_active)`,
| | #1480 — not unanimity) or a GM force-resolves. An undeclared present `can_act` participant's own |
| | peril is skipped on the END tick (ADR-0004). Danger |
| | rounds (#1466) are STRICT: the peril ticks at resolution; the round auto-ends when it clears. |

`SceneRoundDefaultsConfig` (singleton pk=1, accessed via `get_scene_round_defaults_config()`) lets
staff tune `default_mode`, `advance_quorum_pct`, `max_actions_per_round`, `per_target_repeat_lock`,
and `anti_spam_seconds` without a code deploy.

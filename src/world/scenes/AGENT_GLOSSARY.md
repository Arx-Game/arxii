# Scenes glossary

**Scene**:
Root term — the primary roleplay-session entity (participants, personas, recorded interactions, privacy mode). Defined in the wider character/identity domain; not redefined here.

**Persona**:
Root term — the identity a participant wears within a scene (PRIMARY/ESTABLISHED/TEMPORARY), anchored by FK to the source-of-truth CharacterSheet. Not redefined here.

**Unseen presence (scene badge)**:
The scene's "an unseen observer is present" badge (`has_unseen_observer` on the room-state scene payload) and the scene page's `has_unseen_presence` flag. Both are derived from the scene's room through `world.conditions.services.has_unseen_presence` (#5534, ADR-5534), so they follow whoever is hidden there now. Both are per viewer: a hider is not shown his own badge, nor is anyone he has let see him. Never stored per scene; never says *who*, only *that* someone is there.
_Avoid_: lurker, hidden watcher, silent observer (this system explicitly guarantees no silent/undisclosed observation)

**Viewer** (of the reveal rule; #1109, #4413, ADR-4413-A):
The one character doing the looking, as a `CharacterSheet`: the puppet or actor's own sheet on telnet, the character the browser tab plays (`ActingPersonaMixin.acting_persona`) on the web. Its own faces render real, its own `PersonaDiscovery` rows and its own `disguise_sight` reveal a mask; the account's other characters' faces, discoveries and sight are not its own. Staff are universal discoverers. _Avoid_: viewer account, "any of your characters", owned sheets (the account-wide shape #4413 retired).

**Placeholder portrait** (`FacePlaceholderConfig`, #4889):
The one picture every face with no portrait shows, whoever wears it, so it says nothing about the wearer: staff's chosen staff-authored `Media` while it exists, else a built-in grey silhouette. A mask or alternate self with no portrait of its own shows it, never the character's real face and never a letter.
_Avoid_: default avatar, fallback face, silhouette (item templates use "silhouette" for garment shape).

**Mask description** (`Persona.description`, #4033):
A mask's own prose, written by its player, shown instead of the character's real description to a viewer who has not seen through the face (`persona_display.mask_description`). Not a Guise Sheet field, keeps no history, and the PRIMARY face has none.
_Avoid_: persona desc, fake description, cover description.

**Face portrait**:
The picture a mask or alternate self shows: a private copy of one of the player's pictures, or a new upload, stored under the opaque `faces/` folder so its web address carries no player or character number, and counted against the player's storage.
_Avoid_: mask avatar, persona thumbnail (that is the field, not the thing).

**Guise Sheet**:
The fabricated bio a non-primary (cover/established) persona presents as its own — its `Persona.profile` (a `character_sheets.Profile`: concept/quote/personality/background), so the *absence* of a bio doesn't out the cover as fake. Distinct from the sheet's `true_profile` (the real face's bio, presented by PRIMARY). Authored via `set_persona_profile`; lineage stays display-only (mechanical reads pin to `true_profile`).
_Avoid_: fake sheet, alt bio, cover profile (the model is `Profile`; the surface is the Guise Sheet).

**Officially dead** (#4396, gated by a card since #4856):
A character the world believes dead from creation: the PRIMARY persona carries `believed_deceased` (so does the kin node), and an ESTABLISHED face with its own Guise Sheet is the active persona from the first day. The face is a named alt (its link to the true face is discovered, never seen through). Written once by `character_creation.services._write_officially_dead` from `draft_data.officially_dead`, only for a draft holding a card with a worn **persona grant** (Presumed Dead).
_Avoid_: dead start, faked death (the world's belief, not an event), undercover.

**Persona grant** (`DistinctionPersonaGrant`, #4856, slice 6 of #4813):
A card that prices a second face at character creation (the maintainer's ruling of 2026-11-01: Presumed Dead and Shady Alter Ego are the cost of starting with another persona). `worn` on: the face is worn and the true one believed dead, the Officially dead door. `worn` off: a second ESTABLISHED face the character is not wearing (`draft_data.alter_ego`, `_write_alter_ego`). Not exclusive: both cards make three faces.
_Avoid_: alt grant, disguise card (a disguise is a TEMPORARY mask), secret identity (that is what the hidden link between faces is, not the grant).

**Gemit**:
Root term — a staff/GM broadcast pushed to a public-reaction surface. Not redefined here.

**SceneRound**:
A non-combat round/turn structure anchored to a room, carrying a gating mode (OPEN, POSE_ORDER, STRICT) plus per-round knobs (quorum, action cap, repeat-target lock). At most one active round exists per room. Combat is one specialization of this round seam; rounds advance on declared action, never on wall-clock time. Each combat round start burns one tick of the running beat's Scene clock (below) - a round is time pressure only when a clock is running.
_Avoid_: turn, tick, combat round (for the general case)

**Scene clock** (#3567, ADR-0264): an authored countdown on the beat a scene is running.
`Beat.clock_size` ticks; a `SceneClock` row per run, keyed by beat, filled by combat round
starts and the GM's `advance_clock` gesture (`story clock [n]` on telnet), visible to every
viewer as pips on the scene header. Full means the beat completes EXPIRED after commit.
_Avoid_: "countdown timer", "deadline" (the wall-clock `Beat.deadline` is a different thing),
"world clock" (the calendar in `world.game_clock`).

**Pose**:
A single IC contribution recorded within a scene - the atomic unit of RP (pose, say, whisper, emit), modelled by `Interaction`. It carries its own privacy tier and target personas that drive the involvement mark and the `direct` attention tier - NOT reader thread/group derivation, which mechanical rows key by scene instead (#3787, ADR-0293: targeting and grouping are separate concerns).
_Avoid_: message, post, line, Interaction (at player surfaces)

**Reachability** (#3787, ADR-0293):
Whether a persona can receive content of a given audience shape right now - a live spatial-presence question (`world.scenes.reachability.persona_can_receive`), distinct from `InteractionQuerySet.visible_to`'s read-access/privacy-tier question over already-recorded history. Governs two player-facing refusals sharing one rule: tagging an unreachable persona (`UnreachableError`) and replying from a venue that cannot reach its target (`InteractionThreadError`). Both refuse rather than widen the audience, and both preserve the writer's draft. Deliberately does not govern system-authored rows (a resolved combat action's targets), which record what happened rather than address someone.
_Avoid_: presence check, addressability (the model's own name is `persona_can_receive`)

**Involvement mark** (#3787):
The per-viewer "this happened to you" signal on a row naming the viewer's own persona in `target_persona_ids` - derived at read time from `InteractionTargetPersona` rows, never a stored flag. One neutral phrasing across all row kinds (pose, say, combat ACTION/OUTCOME, NPC action); web renders it as a reader chip, telnet gets the equivalent plain-text line scoped away from any session that already gets the structured payload.
_Avoid_: notification, ping, tag (the mark invites an answer; it never queues one)

**Spoken language** (#2993, ADR-0214):
`Interaction.language` (nullable FK to `species.Language`) records which tongue a say/whisper/mutter pose was spoken in — null means untagged/universal (poses, emits, pre-#2993 rows). It never changes what got written; it changes how each reader sees it — read-time comprehension (garbled per the reader's fluency, `species.language_services.render_speech`) is recomputed live on every serializer read, not snapshotted, so learning the language later un-garbles old logs. `CharacterSheet.current_language` is the separate sticky default a bare `say` speaks in; a `(tongue) text` prefix on `say` overrides it for one line only. See `species` AGENT_GLOSSARY's Language/Fluency/Garble entries for the trait-backed mechanics.
_Avoid_: persisting the garbled text on the Interaction (comprehension is always derived, never stored).

**Line** (#3858, ADR-0299):
The whole sentence a viewer reads for an Interaction, with the actor in it: `Apostate is testing`, `Apostate says, "Test"`. Rendered at display time by `world/scenes/line_rendering.render_line` from the name that viewer sees on the card, the mode and the content that viewer reads; carried as `line` on the WebSocket payload and `InteractionListSerializer`, and spoken the same way on telnet. Never stored; `content` stays what was typed. (The `_Avoid_` "line" under Interaction is about calling the row itself a line; this is the sentence rendered from it.)
_Avoid_: persisting the rendered line, rendering it on the client from `persona.name` + `mode`, a second formatter per protocol.

**Threshold** (#3867, ADR-0300):
A character present in a room with a live scene who has no room-heard line of their own in it yet. Listed in the Here panel with a mark (`in_scene: false` on their `room_state` entry), able to see everything, not addressable room-heard (`persona_can_receive`), reachable by whisper. Read off the log by `participation.has_entered`; never stored.
_Avoid_: lurker, observer (that is #3288's concealed presence), non-participant (they may hold a `SceneParticipation` row for admin reasons).

**Entrance** (#904, #2183, #3867):
A character's first room-heard line in a scene: the server marks it `pose_kind=ENTRY`, opens the ENTRANCE reaction window on it, and records any later one as a standard pose. The composer shows it as a state before the first pose, never a control.
_Avoid_: entry toggle, "make an entrance" as a button, a second entrance.

**Perceived Only** (#2710, ADR-0170):
An `InteractionVisibility` tier restricting an interaction to its writer and the personas recorded as `InteractionReceiver` rows — the characters who actually perceived the event — while still admitting staff and the scene's GM, so a scene stays runnable. The GM exception is a scene-log read guarantee (`InteractionQuerySet.visible_to`'s `gm_visible` branch), shared by the REST list, search, context and detail; the reaction-witness gate (`can_view_interaction`) still admits only staff. Introduced for concealed casts (magic AGENT_GLOSSARY: "Cast Audience"), but the tier itself is a general scenes primitive, not magic-specific. Distinct from `VERY_PRIVATE`, which admits no exception, staff included — the two are not interchangeable.
_Avoid_: private (ambiguous with `VERY_PRIVATE`), hidden pose.

**Effort Level**:
The initiator's declared exertion on a social action (`EffortLevel`: very low / low / medium / high / extreme), forwarded at dispatch. It is a check-roll modifier and charges the initiator social fatigue — orthogonal to a technique's power levers. Accumulated social fatigue feeds back as a penalty on subsequent social check rolls (#2241): a character who has flirted several times in a scene sees their composure fatigue rise, penalizing later rolls.
_Avoid_: intensity, difficulty (effort is the initiator's input, not the target's)

**Difficulty Choice**:
The stored difficulty word (`DifficultyChoice`: trivial / easy / normal / hard / daunting / harrowing). On a social action the defender, never the initiator, picks it at consent time, and it sets how hard the action is to land. Frontend labels map to words ("It works" → easy, "Hard but possible" → hard, "No way" → daunting). A word is always read at a level (see the checks glossary, Difficulty word).
_Avoid_: difficulty rating, target number (for the player-facing choice)

**Scene level** (#5405):
The level a scene's checks with no target are pitched at: the level a GM set on the scene (`Scene.level`), else the running story beat's target level, else 1 (`scene_level`). It has nothing to do with how strong the resonance in a room is, and it never changes an opponent's own level.
_Avoid_: story level (the label before #5405), party level, average level, room level

**Highlight reel**:
A read-only curated digest of a scene: one fully-sealed featured moment (highest-ranked GM-tagged pose, else most-ranked pose) plus a ranked index of remaining nominated-or-reacted poses, capped at ten. Ranked by all-time `progression.Nomination` count first (the popularity axis, persists past weekly XP settlement; never shown, a nomination is invisible, #3738), `InteractionReaction` count as tie-break, recency last (#2161 — previously reaction-count-only). Filtered through interaction read-visibility so it can never surface a pose the viewer cannot see. Each pose carries a `NominateButton` (see `progression/AGENT_GLOSSARY.md`'s Nomination entry) so applause and reel ranking are driven by the same click.
_Avoid_: feed, recap, summary, spotlight

**Co-owner**:
A character marked `is_owner=True` on their `SceneParticipation` because they were present in the room at scene creation, granting scene-administration rights (finish, change round mode). Latecomers who join mid-scene are non-owner participants and never inherit admin rights by entering.
_Avoid_: host, GM (GMs administer via story-runner status, not co-ownership), moderator

**Sudden Harm (out-of-combat Interpose)**:
The non-combat sibling of combat's Interpose maneuver (#1316) — a bystander readies a
capability-gated block against out-of-combat harm (a trap, a failed-check consequence) by
declaring `interpose_target` during a bootstrapped DANGER round instead of a `CombatRoundAction`.
Below the room's `sudden_harm_interpose_threshold`, or with no bystander present, harm still
applies immediately — this only exists for the significant, witnessed case. Named-ally only (no
"any ally" path), mirroring Succor's #1744 narrowing. See `world/combat/AGENT_GLOSSARY.md`'s
Interpose entry for the shared mechanism.
_Avoid_: reactive block, ambush guard, trap interpose (the model name is `PendingSuddenHarm`)

**ReactionEmoji** (reaction-emoji catalog, #1699):
The staff-editable catalog of emoji the scene footer offers on poses, each carrying a relationship valence (+1 / 0 / −1). Valence-0 entries are cosmetic — the pre-#1699 behavior, exactly. Nonzero-valence entries additionally fire an ambient relationship Bump (see `world/relationships/AGENT_GLOSSARY.md`) at the pose's author. Whether emoji survive playtesting is a data edit here (deactivate the row), never a deploy.
_Avoid_: emoji whitelist, emote catalog, sticker set.

**Pre-scene capture** (#3069 sub-item 4):
Folding a room's prior unattached (`scene=None`) poses into a scene at the moment it starts (`capture_prescene_interactions`), so lead-in RP that happened before anyone remembered to hit "Start Scene" isn't lost from the persisted log. A present pose's author attaches immediately; an absent author's poses stay unattached pending a `PrecaptureConsentRequest`.
_Avoid_: retroactive attach, backfill (this is a one-time scene-start sweep, not a data migration or periodic job)

**Precapture consent** (#3069 sub-item 4):
The explicit opt-in a non-member author must give before their prior poses join a scene they weren't part of at start — one `PrecaptureConsentRequest` per (scene, account), reusing `SceneActionRequest`'s `ActionRequestStatus` vocabulary. Rides the generic telnet offer registry (`accept precapture` / `decline precapture`) and a dedicated web inbox; never exposes the candidate poses to anyone but the requester.
_Avoid_: retroactive consent, backfill approval

**Precapture truncation**:
The scene starter's (or staff's) "start scene from here" cutoff control — detaches (`scene=None`, never deletes) every pre-scene-captured pose before a chosen one. Distinguishes captured poses from live ones purely by `timestamp < scene.date_started`; no separate flag exists, and a live in-scene pose can never be truncated.
_Avoid_: trim, prune, delete (truncation only detaches; the interaction row survives)

**Perception Axis** (#2997):
One of three genuinely different answers to "who perceives what is real" — see
`docs/systems/scenes.md`'s "Perception & altered reality" section for the full
taxonomy. Room-broadcast membership exclusion (Axis 1 — `_dreamside_occupants` is
this app's only current consumer, registered from `flows/service_functions
/communication.py`) is deliberately kept separate from per-viewer content
shape/tiering on a recorded event (Axis 2 — cast concealment's ADR-0170 snapshot,
language/persona-display's ADR-0214 live recompute) and downstream read-time feed
filtering (Axis 3 — this app's own Mute/`InteractionQuerySet.visible_to`/Block).
Root cross-app entry: root `AGENT_GLOSSARY_MAP.md`'s "Perception" section.
_Avoid_: perception layer, visibility mode.

**Boon** (#2540):
A structured social ask — "ask a target for a thing, backed by a social roll" — riding `SceneActionRequest` 1:1 as its payload (`kind`, `amount`, `item_instance`, `deed_text`, `material_category`). Four ask flavors share one payload and one resolver: `boon`/`boon_con`/`boon_charm`/`boon_menace` (plain, Con, Seduction, Intimidation checks respectively). A granted Boon fulfills via kind-specific mechanics (money transfer, item hand-over, vault withdraw, material bucket credit, or RP-only for a deed) and permanently costs the target's affection for the asker, stacking per granted ask. See Item Pointer, Material Boon, Standing-Gap Shift below.
_Avoid_: favor, request (Boon names the specific structured-ask model; a plain conversational request is not a Boon unless it rides this payload)

**Item Pointer** (#2540 slice 3):
Prior in-fiction knowledge that a specific item (or its template) exists — a discovered `Clue` with `target_kind=ITEM`, a known `CodexEntry`, or known `SecretKnowledge`, tested via `character_has_item_pointer`. A held-item or vault-item Boon ask requires the asker to hold a pointer to the named item; the check is exact (the item itself or its unpinned template), never a browse of anyone's actual holdings — the asker's ask window is bounded by what they know, not what exists.
_Avoid_: inventory visibility, item awareness, knowledge flag (the term names the FK-backed knowledge link specifically, not a generic "has seen it" state)

**Material Boon** (#2540 slice 3):
A `Boon` of `kind=MATERIAL`: an ask for a crafting-equivalence class of bulk material (a `MaterialCategory`) at a relative sum tier (MINOR/FAIR/GREAT, reusing money's vocabulary), rather than a named item or coin. The category list offered is the full public catalog, never filtered by the target's actual stock (a filtered list would leak wealth OOC) — a well-formed ask against an empty bucket is instead honestly refused at submit time (`BoonUnavailable`, a 200 `{boon_refused: true}`, not an error), with no roll, no consent burn, no affection drain. The granted amount is computed fresh at fulfillment (a tier percentage of the target's bucket at that moment), never frozen at ask time like money's amount. See ADR-0235.
_Avoid_: material request, bulk gift (Material Boon specifically names this kind's honest-refusal ask/fulfill shape)

**Standing-Gap Shift** (Audacity Shift, #2540 slice 3):
The additional NPC-only difficulty tier(s) a Boon ask picks up when the asker's standing sits well below the target's (`npc_boon_tier_shift`'s rank-gap term, banded via `RANK_GAP_TIER_BANDS`) — asking a much higher-standing NPC for a boon is harder than asking a peer or someone beneath you; punching down never adds a tier. Applies to dial 2's NPC band only — a piloted (player-controlled) target's own chosen difficulty is never band-shifted by the asker's standing.
_Avoid_: standing penalty, rank check (the shift only ever adds difficulty tiers on NPC-target boon asks; it is not a general standing gate)

**PoseSubmission** (idempotency ledger, #3760):
The (persona, `client_request_id`) ledger row `idempotent_record_interaction` reads and writes before recording a pose/say/whisper — a retry that reuses the id replays the stored result instead of creating a duplicate; a reused id against genuinely different content/target/scene/place is a `payload_conflict`, not a silent replay. `interaction` is nullable: an ephemeral-scene acceptance never persists an `Interaction`, so the ledger row alone is what makes that case idempotent too.
_Avoid_: submission log, dedup table (the term names the specific ledger model, not a general write-log concept)

**client_request_id** (#3760):
The client-minted UUID that correlates one composer dispatch to its server-side outcome — threaded through `executeAction`'s structured WS ack, REST `submit_pose`, and the `PoseSubmission` ledger row it keys. The same id reused unedited (a retry, "Resume & retry", a reconnect-mid-send resolution) is a replay by construction; a fresh id is minted only when the draft's content actually changes (`useDraftStore.beginSend`).
_Avoid_: request id, idempotency key (client_request_id is the specific field/concept name throughout this ledger; do not shorten in code or docs)

**Connection generation** (#3760):
A monotonic counter `useGameSocket` stamps onto each WebSocket connection it opens, so a stale connection's message handler — still running after a reconnect replaces it — can tell it belongs to a superseded generation and no-op instead of processing a frame meant for the new connection. Distinct from `PoseSubmission`/`client_request_id` (which dedupe a *dispatch*, not a *connection*); the two mechanisms compose: a reconnect flips generation, then the stored-draft reconciliation pass resolves whatever the old generation left pending.
_Avoid_: session generation, socket epoch (generation is the term this codebase's reconnect logic already uses)

**Cast list** (#4418):
The derived list of a scene's Story NPCs and crowds with who plays each (`cast_list_services.scene_cast_list`,
`GET /api/scenes/<id>/cast-list/`). No table of its own. Readable by the scene's GM, a co-owner and staff.
"Cast" alone means a technique cast (`cast_services`), so this one always carries "list".
_Avoid_: cast (alone), cast panel as the data (the panel is the GM's UI over the list), NPC list.

**Crowd voice** (#4418):
A Story NPC minted for a crowd of combat opponents, referenced by `CombatOpponent.voice_persona`, so the
crowd poses under one name and portrait and can be lent like any Story NPC. It carries no combat identity
(unlike `CombatOpponent.persona`), counts against no GM's Story NPC cap, and goes back to being an ordinary
Story NPC when its fight is over.
_Avoid_: crowd persona, mook voice, crowd NPC.

**Resist card** (#4418):
What the target of an NPC's contested social action sees: roll to resist, or, in a category flagged
`refusable_from_npcs`, also refuse. Driven by the request's `resist_only` and the template's `resist_check_type`.
A card with only Roll and Believe is resist-only. _Avoid_: consent prompt (the ask-and-deny flow between two PCs), save.

**Flipped roll** (#4418):
When a Story NPC uses a contested social template on a PC, the PC rolls the template's `resist_check_type`
against a difficulty from the NPC's own rating in the action; the NPC never rolls. The PC's outcome is mirrored
only to pick consequences. _Avoid_: NPC roll, reverse roll, opposed roll (that is the combat defender term).

**Someone I can see** (#5403, ADR-5403-C):
A person named or clicked by someone in front of them (`name_search`). The answer is the face worn here.
_Avoid_: target resolution, name resolution (neither says which face answers).

**A face I know** (#5403, ADR-5403-C):
One persona named by name or id (`known_faces`), answered as exactly that persona, worn or not. A **listed face** (primary or established) is the only kind a list, a picker or a letter reaches. A **contact face** can be invited, hired or given access by its whole name: a listed face, or any face while it is worn.
_Avoid_: addressable persona (missives only, and the same set as listed faces), the current face of a name.

**Real Person Service** (#5403, ADR-5403-C):
Who is behind a face (`real_person`): which character, in character, or which player, out of character only.
_Avoid_: unmasking (that is what a viewer learns, `PersonaDiscovery`), GM tool lookup flag.

# OOC Social & Community

**Status:** in-progress
**Depends on:** Scenes, Relationships

## Overview
The out-of-character social infrastructure that keeps the game community healthy and fun. MUSHes are made of creatives with big personalities — clashes are common. Systems here reward positive behavior, make it easy to find friends and RP, and provide escape valves when things get tense.

## Key Design Points
- **Kudos system:** Rewards for positive OOC behavior — helping players, mentoring, recruiting, being a good community member. Players recognize each other for making the game better
- **Friend tracking:** Easy tracking of who among other players are friends, with quick access to find them on grid
- **Visibility controls:** Players can hide OOC visibility so they aren't swarmed when logging in. Prevents the overwhelming "everyone wants my attention" feeling that drives people to log off
- **Easy opt-in/opt-out:** All social connections are easy to establish and easy to dissolve. No pressure mechanics
- **Consent groups:** OOC visibility groups for player-controlled content sharing — decide who can see what about your character and activity
- **Finding RP:** Making it trivially easy to find active scenes, available players, and slip into RP. The game should feel alive and accessible the moment you log in
- **Anti-pressure design:** Nothing should make a player feel obligated. If someone's having a bad day, they should be able to engage at whatever level feels comfortable
- **Nominations/recognition:** Players nominate someone for good RP off a pose or journal they read; best pose in a scene and the most nominated journal are settled weekly — positive reinforcement without a budget to spend or lose (#3738)
- **New player onboarding:** Reducing the barrier for people unfamiliar with MUSH conventions. Modern web UX, helpful prompts, mentorship rewards

## What Exists
- **Models:** ConsentGroup, ConsentGroupMember, VisibilityMixin (abstract for content visibility) in consent app. Kudos models in progression app
- **APIs:** Kudos viewsets exist
- **Frontend:** Progression XP/Kudos page
- **Tests:** Kudos tests, visibility tests

## Built — Social Consent (#1141)
Per-category social consent settings UI and enforcement, merged [branch: feature-1141-social-consent-settings-ui-player-config].

- **Models (world/consent):** `SocialConsentCategory` (NaturalKey slug, staff-authored),
  `SocialConsentPreference` (OneToOne per tenure, master allow/deny switch),
  `SocialConsentCategoryRule` (per-category EVERYONE/ALLOWLIST mode),
  `SocialConsentWhitelist` (owner/allowed/category triples).
- **ActionTemplate.consent_category:** nullable FK tagging social templates with their category.
- **Enforcement:** the single-tenure decision is `consent_blocks_targeting` in
  `world/consent/services.py`. It first built a target-list sweep for the action panel that no
  serializer ever sent; #5412 removed it and wired the decision into the request service, the
  action's prerequisite and the persona menu (see "Built - Consent Settings Bind Social Actions
  (#5412)" below).
- **API:** `/api/consent/` — categories (read-only), preferences, category-rules, whitelist.
  `IsTenureOwner` permission scopes all writes to the requesting player's tenures.
- **Frontend:** `frontend/src/consent/` — Privacy tab at `/profile/privacy` with global toggle,
  per-category mode selectors, and per-category whitelist management.
- **Default categories + seed:** Romantic, Hostile, Manipulative, General seeded via
  `world/seeds/consent.py` (`arx seed dev` cluster `"consent"`). ActionTemplate tagging:
  Flirt, Seduce→Romantic (Seduce joined in #5412); Intimidate→Hostile; Deceive,
  Persuade→Manipulative; Perform, Entrance, Calm (it was Restore to Sense)→General. The tree and each
  group's seeded default are listed in `docs/systems/consent.md`.
- **Admin:** `SocialConsentCategoryAdmin`, `SocialConsentPreferenceAdmin` (with category-rule
  inline), `SocialConsentWhitelistAdmin` (raw_id_fields for tenures + category).

## Built - Consent Settings Bind Social Actions (#5412)
Previously a player's consent settings stopped nothing for a registered social action: the
request service read no setting, Seduce sat in no group, a blacklist row bound only under one
mode, and the groups under All Antagonism ignored their own defaults. A blacklisted sender who
typed `intimidate Ysmay` still opened a request. Now:

- **One decision, three callers.** `social_action_closed_to_sender`
  (`world/scenes/action_services.py`) is asked by `create_action_request` (every target, before
  any row exists), by `SocialConsentPrerequisite` (so `Action.run()` agrees) and by the persona
  menu. The sender reads `<target> is not receptive.` whatever closed the action (a group mode,
  a blacklist row, the master switch, a block or an IC mute); the target is told nothing. On the
  web the closed action is absent from the sender's menu for that character (ADR-5412-A).
- **A blacklist row refuses in every mode.** The Privacy page shows the blacklist manager under
  every mode.
- **A group's own default applies** when the player set no rule on its chain (ADR-5412-B). The
  social groups seed open to everyone except the player's blacklist; theft, receiving stolen
  goods, espionage, embezzlement and secret investigation stay friends and whitelist. Framing
  and declared disfavor read the All Antagonism group, so they stay friends-only.
- **A hidden identity makes the sender a stranger**, so the lists cannot be probed. A mask the
  other character has not seen through and a named alter ego both hide an identity, on either
  side. The decision reads the face each character is wearing, never the persona id a client
  names. A Story NPC's action is still not refused in a group players cannot refuse from NPCs
  (ADR-4418).
- **Seduce joins Romantic**, and a contested social template with no group is refused against a
  player character.
- **Not built:** the action panel still lists every social action and shows a closed pick as an
  error toast (the panel is being rebuilt on #5381). The persona menu drops the four Boon asks
  because it cannot send one; their design is issue #5430. Production rows (Seduce's group and
  the six group defaults) are set by hand in the admin; the seed never edits an existing row.

## Built — Player Content Boundaries (#1771)
A private registry for hard content limits and treasured-subject flags, backing the
stakes-contract engine's `check_stake_boundaries` seam (#1770 PR4's allow-all stub).

- **Models (world/boundaries):** `ContentTheme` (NaturalKey slug, staff-authored —
  the small starter set: child endangerment, suicide/self-harm, sexual violence,
  torture), `PlayerBoundary` (owner `PlayerData`; `kind` HARD_LINE/ADVISORY; a hard
  line is structurally forced private and blocks any stakes contract whose
  `StakeTemplate.content_themes` intersects it), `TreasuredSubject` (owner
  `RosterTenure`; a specific entity — NPC, item, location, faction, custom — flagged
  as devastating-if-lost; matched by identity, not theme, and requires an explicit
  `TreasuredSignoff` rather than blocking outright).
- **Enforcement + resolution (world/stories):** `check_stake_boundaries` is now a
  real registry (was allow-all); `StakeTemplate.content_themes` M2M;
  `TreasuredSignoff` (soft-withdrawable pre-scene consent); a withdrawn sign-off
  routes only its stake to `WITHDRAWAL` at completion, siblings unaffected.
- **Sharing + scene aggregate:** both models reuse `world.consent.VisibilityMixin`
  (a hard line is always PRIVATE regardless); `scene_lines_and_veils` gives a scene
  an anonymized, owner-stripped union of shared advisories + treasured subjects
  (hard lines structurally excluded — the query never selects them).
- **GM availability:** `stake_availability` gives a GM counts-only tally
  (`available`/`blocked`/`needs_signoff`) — never a reason, player, or stake id.
- **API:** `/api/boundaries/` (content-themes, player-boundaries,
  treasured-subjects, scene lines-and-veils) + `/api/treasured-signoffs/` +
  `/api/beats/{id}/stake-availability/` (mounted on the stories router per
  ADR-0010's dependency direction).
- **Frontend:** `frontend/src/boundaries/` — a "Boundaries" tab on the Profile page
  (account-wide boundary authoring, per-tenure treasured-subject flagging, pre-scene
  sign-off), plus a `SceneLinesAndVeilsCard` on the scene detail page.
- **Privacy (ADR-0033/ADR-0086):** a hard line's reason is never surfaced to any GM
  or player, structurally (owner-scoped querysets with no staff carve-out,
  hard-line-excluded queries, counts-only GM reads) — not by convention.
- **Details:** `docs/systems/boundaries.md`, ADR-0086.

## Built — Telnet Onboarding Front Door (#2122)

Chargen/roster stay web-first by design, but the telnet front door itself was a dead end
with no signpost, and telnet-only accounts had no way to satisfy the web app's verified-email
gate. Three small, additive polish items (part of the #2112 launch-content-bootstrap slate):

- **Web pointers.** `settings.FRONTEND_URL` (promoted from five inline `env("FRONTEND_URL",
  ...)` calls in `settings.py`) now appears on the connection screen
  (`server/conf/connection_screens.py`) and the characterless post-login message
  (`typeclasses/accounts.py::at_post_login`), so a telnet-only player always has a path to the
  web roster/application/chargen flow.
- **`roster status`.** Own-pending-application status only (`CmdRoster`,
  `commands/account/account_info.py`) — roster browsing stays web-only, per the existing
  by-design boundary; this needed no listing/browsing UI, just a status line.
- **`account email <address>`.** A subverb on `CmdAccount` that sets/updates the account's
  primary allauth `EmailAddress` and sends the confirmation email — the telnet path to satisfy
  `can_apply_for_characters()`'s verified-email gate for `create <user> <pass>`-registered
  accounts (which collect no email otherwise). `can_apply_for_characters()` itself is
  unchanged.
- **XP balance.** `progression unlocks` now shows the caller's XP balance + last-5
  `XPTransaction` rows (previously it only leaked into failed-purchase error text).

Details: `docs/systems/roster.md`'s "Telnet Surface (#2122)" section, `docs/systems
/progression.md`'s Telnet Commands section, `commands/CLAUDE.md`.

## Built — Account-First Block/Mute (#1278, #2996)

The OOC safety floor: `world.scenes.Block`/`Mute`, extended from persona-scoped to
**account-first by default** (#2996) — `+block`/`+mute` and the web control now block/mute
every character the target's player currently plays unless the caller opts into the narrower
advanced persona-only shape (`+block/persona`, `+mute/persona`, or `account_level: false` on
the create serializers). One query seam per primitive — `block_services.account_block_active`
/ `blocked_player_ids_for` and `mute_services.account_muted` / `muted_player_ids_for` — is the
only thing every OOC delivery surface calls; no per-surface reimplementation. A push fan-out
that must honour persona-scoped blocks too (player channels, #3299) uses
`block_services.account_ids_hiding_persona`, the one-query inverse of
`hidden_persona_ids_for_viewer`.

**Per-surface policy** (write-then-filter by default — the actor's own write path is
byte-identical, suppression is query-time exclusion on the other party's read; IC channels stay
flag-only by design, to avoid an RP leak. Two seams reject before the write instead, each for a
different reason a write-then-hide shape couldn't safely cover: journal reactions, since a
rejection there can't leak but a created-then-hidden response row could still be inferred from
render-vs-list discrepancies; friend adds, since creating the `Friendship` row would itself be
the harm — see ADR-0204):

| Surface | Block | Mute |
|---|---|---|
| IC channels (say/pose/whisper) | flag-only (staff signal, unchanged) | cosmetic hide (unchanged) |
| Pages/tells | delivered-suppressed (upgraded from flag-only, #2996) | silent drop (#2087) |
| Player mail | excluded from recipient's inbox | auto-filed (read + archived) at create |
| Journal reactions | rejected, neutral shared failure | excluded from author's own read |
| Journal feed | hidden **both directions** | hidden from **muter's own feed only** |
| Event invites | excluded from invitee's list | excluded from muter's own list |
| Kudos/reaction windows | excluded from target's read | excluded from muter's own read |
| Friend adds | both `add_friend`/`add_friend_all_characters` reject, neutral failure | no change |
| Social action requests (#5412) | refused with the one consent line (`<target> is not receptive.`), the staff flag still written; the action is absent from the persona menu | an IC mute refuses the same way |

See `world/scenes/CLAUDE.md`'s Block/Mute entries, `docs/systems/INDEX.md`, and ADR-0204.

## Built — Web Registration → Application Funnel (#2162)

The registration→application→first-login funnel was the least-polished surface in the
product per the 2026-07-10 webclient RP UX audit (§8) — placeholder homepage copy, dead
`/how-to-start` links, generic post-submit registration errors, an over-restrictive
`RosterApplication` uniqueness constraint that blocked re-applying after denial, no
approval-email on the CG path, no "My Applications" view, and zero-character accounts
landing in full game chrome with an empty switcher. Closed end-to-end:

- **Homepage + copy.** Branded homepage hero replaces Evennia boilerplate; `NewPlayerSection`
  carries real new-player copy; a built `/how-to-start` route replaces the two dead links;
  stale `/lore*` links now point at `/codex`. **Superseded by the Gatefold landing page
  (#3305), see "Built - Gatefold Landing Page" below.**
- **Registration.** `RegisterPage` surfaces real field-level validation errors (not generic
  post-submit text) plus inline password hints, via a `<Toaster />` (`@/components/ui/sonner`)
  now mounted once at the `App.tsx` root instead of per-page.
- **Roster re-application (#2162).** `RosterApplication`'s `unique_together` (status-blind —
  blocked re-applying after denial/withdrawal, contrary to the audit's original "allows
  duplicate submissions" read) is now a PENDING-only conditional `UniqueConstraint`; the
  create serializer catches the residual two-tab race as `DUPLICATE_PENDING_APPLICATION`.
  `PendingApplicationSerializer` gained `character_id` so the frontend can cross-reference
  pending applications against `available_characters`.
- **CG email parity.** `world.character_creation.email_service.CGEmailService` (extends a new
  `world.roster.email_service.EmailServiceBase`, shared with `RosterEmailService`) sends
  submission/approved/revisions-requested/denied notifications — CG applicants now get the
  same email coverage roster applicants always had.
- **CG seeded copy.** `CG_EXPLANATION_COPY` (28 keys) seeds every CG stage heading/intro/desc
  row via the `character_creation` cluster seeder, so a fresh deploy never ships blank stage
  copy.
- **Visible pending state + "My Applications."** Roster's `ApplicationSlot` shows a success
  toast and a visible pending badge instead of silently clearing the form; the home-page
  `WelcomePanel` (`frontend/src/components/WelcomePanel.tsx`) lists pending applications and
  links to an in-progress CG draft.
- **First-login moment.** `WelcomePanel` greets a first-login account (enter-the-game CTA /
  pending applications / draft-in-progress link / roster+create choice); `GameTopBar` shows a
  "No characters yet" message with roster/create links instead of a bare empty switcher when
  `characters.length === 0`. The orphaned all-TODO `roster/pages/CharacterCreatePage.tsx`
  (unrouted dead code) was deleted.

Details: `docs/systems/character_creation.md`'s "Email Notifications (#2162)" section,
`docs/systems/INDEX.md`'s Roster/Character Creation entries,
`docs/audits/2026-07-10-webclient-rp-ux-audit.md` §8 (annotated with `[FIXED #2162]` markers).

## Built - Player-Postable Bulletin Boards (#3286)

The Arx I bbpost/bbread loop had no equivalent: the shipped Notice Board room
feature only carried a derived, read-only tidings feed, and org pages had no
IC-authored correspondence surface. Closed end-to-end:

- **Models (world/boards):** `Board` (anchored to a room XOR an organization,
  DB check constraint - no JSON), `BoardPost` (author is a `scenes.Persona`,
  IC authorship - a masked persona posts under its false identity; soft-delete
  only). Two new `OrganizationRank` booleans, `can_post_to_board` /
  `can_moderate_board`.
- **Services:** permission logic (LOCATION = presence in the room to post or
  remove-own; ORG = rank booleans; staff always) raises a typed `BoardError`;
  read-side block/mute exclusion mirrors the journals feed.
- **Actions + telnet + API:** `PostToBoardAction` / `EditBoardPostAction` /
  `RemoveBoardPostAction` (ADR-0001); telnet `CmdBoard` (`board`,
  `board read <n>`, `board post <title>=<body>`, `board remove <n>`); read-only
  `BoardViewSet` / `BoardPostViewSet`, ORG reads gated on active membership.
- **Web:** OrgPage's Board section, and a board block in the room panel when
  the room carries a Notice Board - both share one `BoardPanel` component.
- **Examine integration:** the room's Notice Board hint line now renders the
  board's actual current postings, not just a flavor hint.

Details: `docs/systems/boards.md`, ADR-0230 (IC-persona authorship).

## Built - IC Missives (#3289)

The Arx I messenger loop: write an in-character letter to another persona, wait for it to
travel, read it, answer it, and take or refuse the coin and items that came with it. Built
end-to-end in `world/messengers`:

- **Models:** `TransmissionMethod` (staff-tuned ways a letter travels: IC delay, can it carry
  items and coin, universal or gated by a capability), `Missive` (persona to persona,
  `available_at`, `undeliverable`, `in_reply_to`), `MissiveAttachment` (one item or one sum
  of coin, held until accepted or refused). The seeded universal "Messenger" method rides
  the Big Button (`messengers` cluster).
- **Delivery:** availability is lazy; a `missives.deliver` cron (every 5 real minutes)
  pushes arrival notices; a block placed in transit is re-checked at read time too.
- **Privacy:** addressed by persona; masks stay masks (a reply goes out under the face
  written to); the owner join is never serialized; a block is write-then-suppress
  (ADR-3289-A); no admin for letters.
- **Actions + telnet + API + web:** `send_missive` / `reply_missive` / `read_missive` /
  `accept_missive` / `refuse_missive` (ADR-0001); telnet `missive`; read-only
  `/api/missives/`; `missive_arrived` push; `frontend/src/missives/` sheet, list and compose
  dialog.
- **Overridable defaults, not yet ruled on:** any primary or established persona is
  addressable by exact name with no discovery gate; attachments on a blocked letter stay
  held, never returned; the seeded Messenger delay is a 30 IC-minute placeholder.
- **Not built:** magical transmission methods (the `required_capability` hook exists, no
  rows), letters to groups or organizations, read receipts (a sender never learns a letter
  was read).

Details: `docs/systems/missives.md`, ADR-3289-A, ADR-0226 (why this is not `PlayerMail`).

## Built - Gatefold Landing Page (#3305)

Replaces the #2162-era branded-hero homepage with a scroll-through folio
(`frontend/src/home/`, `GatefoldPage`): a night cover carrying a monthly
scene-count line, Chapter I realms (public starting areas + expandable
Beginnings), Chapter II codex drop-cap with featured entries, Chapter III a
scene excerpt, a registration-aware Door, and a motto imprint. The old
`evennia_replacements` homepage components, `/api/status/`, and `SceneListCard`
were deleted rather than kept alongside the new page; see ADR-0227.

- **Door funnel preserved, `NewPlayerSection` retired.** The Door slot renders
  `WelcomePanel` for an authenticated visitor (unchanged component, unchanged
  first-login/pending-application/draft-link behavior from #2162) and a
  register/login call-to-action otherwise. `NewPlayerSection`'s copy was folded
  into the Door's anonymous-visitor copy and the existing `/how-to-start` route;
  no new copy surface was added.
- **Realms and Beginnings pitch content reads publicly.** Chapter I calls the
  existing `world/character_creation` `StartingAreaViewSet`/`BeginningsViewSet`
  (now `AllowAny` reads, queryset-gated; see `docs/systems/realms.md`) instead of
  a new endpoint.
- **Theming.** The landing page forces the `arx` realm palette (paper/ink tuned)
  via the theme provider's `setForcedRealm`, restoring the visitor's stored
  theme choice on navigating away.

Details: ADR-0227, `docs/systems/realms.md`.

## Built - Player Channels (#3299)

Persistent named OOC channels replace the Evennia channels the game had
inherited by accident (the stock `@channel` command, an unconfigured Public
channel, and the #1884 `house_<pk>` channels):

- **One PUBLIC channel and one ORG channel per non-covert organization**
  (`world.channels`), provisioned by explicit calls where orgs are made. Covert
  and covenant-backed orgs get none. A house's ORG channel keeps the vassal
  cascade: members of a non-covert vassal house reach the liege's channel.
- **Speaker = a roster tenure chosen per channel**, shown as the character
  name or "2nd player of Y", frozen on each message; account names are never
  shown, so alts are never outed.
- **Per-channel controls:** join/leave, speak as, mute (no push, no badge),
  collapse, notification level (every message / unread count / nothing),
  order. Blocked authors show as an "N hidden" divider; account-muted authors
  are dropped.
- **Staff moderation:** delete a message (gone from every open screen) and
  ban an author from a channel; staff can read every non-covert channel.
- **Surfaces:** channel lines in the play page's main column under the OOC
  chip (a `channel` feed kind), a Channels group in the conversation rail to
  post from, the `/channels` page with every control, telnet `channel`, and an
  opt-in "Channels in sidebar" display setting for the old side lane (owner
  ruling 2026-11-12, PR #5095). History keeps the newest 500
  messages per channel (placeholder cap, pruned hourly).
- **Old Evennia data discarded:** migration 0394 deleted the Evennia Public
  and house channels and their nicks; players join again.

Deferred: covert-org channels, covenant channels, player-made channels,
reactions, paging to older history. Details: `docs/systems/channels.md`,
ADR-3299.

## What's Needed for MVP
- ~~Friend list system~~ — SHIPPED (#1727): `FriendsTab`/`FriendButton` over
  `world/scenes/friend_views.py`
- Player finder — who's online, who's in scenes, who's looking for RP
- Visibility control UI — managing who can see you, your status, your activity
- Consent group management UI — creating, joining, managing content visibility groups
- Kudos expansion — more categories of positive behavior to reward
- Nominations — ✅ **shipped (#3738)**: pose-of-the-scene (best in scene), most nominated
  journal, and per-person nominations, invisible to the nominee, settled weekly on one stepped
  curve. Replaced the budgeted `WeeklyVote` of #2161; the three applause axes
  (kudos/reactions/nominations) stay separate (ADR-0115, amended by ADR-0286)
- New player onboarding flow — ✅ **chain shipped (#1035, ADR-0112)**: a seeded seven-mission
  tutorial chain (`docs/roadmap/missions.md`'s "Tutorial arc / External-Act Beats" entry) walks
  a fresh character through the level-1 loops (room-trigger/examine grants, a crafted-power
  beat, a Notice Board pickup, a covenant vow, a Legend-Risk Floor finale) on both web and
  telnet, over the ordinary mission engine — no dedicated tutorial UI or engine. #2170 added
  the "Terms of Engagement" side-step (tutor-offered, gated on T1): a consent-tree primer so
  the antagonism Friends+whitelist default is a chosen starting point. Still open:
  the chain's prose is placeholder-quality in-world copy (content polish, explicitly deferred
  inside #1035's scope), no dedicated web-side "you're new here" surfacing beyond the standard
  `JournalPage`/`BeatCard`. The web registration→application funnel polish — ✅ **shipped
  (#2162)**, see "Built — Web Registration → Application Funnel" above.
- Anti-harassment tools — blocking, muting — SHIPPED (#1278, #2996; see "Built —
  Account-First Block/Mute" below); reporting remains open (Phase 5b, `staff-inbox.md`)
- Scene discovery — finding active public scenes to join. ~~The discovery→presence
  bridge~~ — SHIPPED (#2163): `where` rows and the scene browser (`ScenesListPage`)
  both grew "Go there" buttons dispatching the `travel_to` REGISTRY action
  (`TravelAction`/`StopTravelAction`, `actions/definitions/movement.py`), which
  auto-walks a public-rooms-only route computed by `find_route()`
  (`world/areas/positioning/travel.py`, frontier-batched BFS); telnet parity via
  `CmdTravel` (`travel <name>` / `travel stop`). ~~Cross-Area routing~~ — SHIPPED
  (#2223, ADR-0120): `find_route()` now crosses Area boundaries freely via the room
  exit graph (hop cap and public-listing gate unchanged); `Area` also gained nullable
  `grid_x`/`grid_y` parent-local rendering coordinates + `area_grid_path()`, rendering
  hints only, never consulted by routing. See `docs/systems/areas.md`'s "Presence &
  Travel" and "Coordinates" sections. **Portal travel — SHIPPED (#2222, ADR-0121):**
  `TravelAction.execute()` now tries an instant-relocation branch FIRST, before the
  walking pathfinder — a character who knows a portal-travel `Technique`
  (`travel_anchor_kind` set) and stands in a room with a matching active `PortalAnchor`
  can travel directly to any other room whose matching anchor is open-or-standing,
  skipping hop pacing entirely; falls through to the unchanged walking path when
  ineligible. Anchors are staff/player-installed per room (owner/tenant standing + a
  flat copper cost, `PORTAL_ANCHOR_INSTALL_COST`) via `portal_anchor_install`/
  `portal_anchor_dissolve` (telnet `portal/install`/`portal/dissolve`); discovery via
  `GET /api/locations/portal-destinations/` and the room-panel `PortalsBlock`. Seeded
  starter content: anchors in two seeded public rooms on the content-authored "Mirror"
  anchor kind. The "Mirrorwalking"/"Mirrorwalk" placeholder was obliterated in #2967, so
  **no authored technique sets `travel_anchor_kind` and nobody can portal yet** — the
  feature is waiting on a lore-repo minor gift. See `docs/systems/magic.md`'s
  "Portal travel" section. Still open: no dedicated search/filter UI for browsing
  scenes beyond the plain list.
- Social feed — what's happening in the game right now (new achievements, notable events, active scenes)

See `docs/audits/2026-07-10-webclient-rp-ux-audit.md` (epic #2155) for the full
webclient RP UX audit backing these issue references.

## Notes

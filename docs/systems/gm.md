# GM

Player GMs: who is one, the trust ladder that limits what a GM may author, the tables they run,
and the tools they use to run a scene. The stories a GM runs are described in
[stories.md](stories.md). Staff are above the ladder and pass every GM check unless a section
says otherwise.

**Code:** `src/world/gm/` (models, services, REST views), `src/actions/definitions/gm_*.py`
(GM actions), `src/commands/gm_ops.py` (the `gm` command).

The ruling that shapes every tool here is ADR-0110: a GM picks and adapts authored catalog
content. A GM never invents a check, types a difficulty number, or binds a consequence pool.

## Trust ladder

`GMProfile.level` (`GMLevel`: Starting, Junior, GM, Experienced, Senior) is the one record of GM
trust (ADR-0097). `GM_LEVEL_ORDER` and `gm_level_index` order it.

- `world.gm.services.promote_gm` changes `GMProfile.level`, up or down, and writes a
  `GMLevelChange` audit row. An edit in the Django admin writes no audit row. There is no
  automatic promotion.
- `gm_evidence_summary` collects the track record staff read before changing a level: stories
  running, beats completed by risk, feedback by trust category, and the level changes so far.
- Staff change and review levels through `POST /api/gm/profiles/{id}/promote/`,
  `GET /api/gm/profiles/{id}/evidence/` (both staff only), or telnet `gm trust`
  (`show`, `evidence`, `promote <account>=<level> reason=<why>`). A GM may read their own trust;
  naming another account is staff only.

### Level caps

`GMLevelCap` holds one staff-tunable row per level. `cap_for_profile` is the single lookup.

- A GM with no `GMProfile`, or a level with no cap row, gets the narrowest reading: no beat
  risk, the Personal story scope, check level 1, and no custom stakes or item rewards.
- Every level may write custom stakes (#6146); staff can turn that off for a level in admin.
- Every door that sets a capped value asks the shared function, so web and telnet cannot drift:
  `danger_problem` (declared danger and encounter risk), `impact_tier_problem` (how wide a story
  may be), and `check_level_refusal` (a scene's level, a beat's target level, a typed opponent
  level, a mission's lowest level, a listener post's level).
- The beat and stake serializers in `world.stories` read the same row for beat risk, custom
  stakes, global scope and ITEM reward lines (`allow_item_rewards`, because minting an item
  changes world state).
- `combat.StakesLevelRequirement.minimum_gm_level` compares against the GM's level directly. No
  profile counts as Starting there.
- `seed_default_gm_level_caps` uses `get_or_create`. Changing a default in code does not change a
  row that already exists.

Actions gate on `MinimumGMLevelPrerequisite` (`actions/prerequisites.py`): staff pass, and an
account with no `GMProfile` always fails. The DRF counterpart is `HasGMTrust` (Junior or higher,
staff pass). `IsGMOrStaff` passes staff and any account with a profile. `IsGM` needs a profile even
from staff, because its views read the caller's own `gm_profile`.

## GM applications and GM characters

- A player applies with `GMApplication` (one pending application per account) at
  `/api/gm/applications/`. Staff review it there. Approval creates the `GMProfile`.
- Any signed-in account can list GM profiles at `/api/gm/profiles/`. Players use the list to pick a
  GM when they offer a story.
- A GM or staff account mints one out-of-character GM or Staff character from the Hall's GM slot
  (`POST /api/gm/profiles/character/`, `mint_gm_character`). A staff account gets a
  `StaffCharacter`, a GM gets a `GMCharacter`, and anyone else is refused. Both typeclasses
  always show a `(GM)` tag after the name, to every viewer. See [roster.md](roster.md).
- `GET`/`PATCH /api/gm/profiles/mine/` is the GM's own profile. `contact_times` and `ooc_info`
  are writable only here; `level` is read-only. An account with no profile gets 404. The payload
  also carries `max_beat_risk` and `allow_custom_stakes` from the same cap the API enforces, so
  the beat form offers only what the server will accept.

## Guides

A Guide is a helper staff name in the admin (`GuideProfile`). A Guide may borrow Story NPCs and
play them, gets no GM panel or GM powers, and is not a rung on the ladder. GMs see a Guide only
by `display_name`, never by an account or character name (`GET /api/gm/guides/`, GMs and staff).
Lending and playing NPCs are described in [roster.md](roster.md) and
[npc-lifecycle.md](npc-lifecycle.md).

## Tables

A `GMTable` is a GM's working group. A `GMTableMembership` seats a `Persona`, never a temporary
one, and leaving sets `left_at` without deleting the row. The table belongs to the account, so
every character that account plays counts as a member's character (`played_sheet_ids`).

- Telnet `gm table` manages tables too.
- `join_table` is idempotent and clears the player's looking-for-table flag.
- `leave_table` also detaches that character's own stories from the table. Group stories stay.
- A GM opens a table of their own, and the table's GM or staff change it (`CanWriteGMTable`).
  Delete, archive and ownership transfer are staff only. Staff see every table, a GM their own,
  and a player the tables where one of their characters is seated (`viewer_memberships` lists
  those seats).
- GMs and staff seat a member. The table's GM, staff and the character's own player end a seat
  (`CanWriteGMTableMembership`). A seat is never edited.
- Trap: archiving a table leaves pending roster applications for its characters pending but
  absent from the GM's queue.
- Trap: nothing calls `soft_leave_memberships_for_retired_persona` yet. It is meant for persona
  retirement.
- A GM gives a story back with `surrender_character_story` (`story surrender`; see
  [stories.md](stories.md)).
- Only resolving an episode and surrendering a story stamp `GMProfile.last_active_at`
  (`touch_gm_activity`). `idle_tables` lists active tables whose GM's stamp is empty or older
  than `IDLE_TABLE_THRESHOLD_DAYS` (14). Staff see them on the staff workload view, `gm idle`,
  and a weekly summary.
- Staff, or the GM who runs a table, read a seated character's hooks and the truths under them
  (`/api/gm/tables/<table>/players/<sheet>/hooks/`, see [secrets.md](secrets.md)). Table members
  cannot, and a GM never reads those of a character they play.
- `account_is_table_gm_for_sheet` answers "is this account the table GM of this character". Sheet
  request review and prepared text both use it.

### Recruitment

- A GM's application queue holds pending roster applications for characters in stories at their
  tables (`/api/gm/queue/`, approve or deny).
- `GMRosterInvite` is a single-use code for one roster character. A private invite that names an
  email address can be claimed only from an account with that address. Any other invite can be
  claimed by whoever holds the code. An invite lasts 30 days unless set otherwise. Claiming it
  (`POST /api/gm/invites/claim/`) creates a roster application, or adds a note to the one that
  player already has pending for that character.
- In the web client these are the table page's Recruitment tab and `/invites/claim`. A GM can
  also finish a character for their table from character creation (see
  [character_creation.md](character_creation.md)).

### Table update requests

A player proposes a concrete sheet change (a profile text rewrite, or adding, ranking up or
removing a distinction) with a reason, and a GM only says yes or no (ADR-0155). The request is
routed through a table membership, so a player with no table cannot make one.

- Any GM at whose table that persona actively sits may review it, not only the table it was
  sent through. Staff may too, but need a `GMProfile` to sign off (`gm_may_review_for_persona`, `table_update_review_pool_q`). A GM never
  reviews a request for a character they play (`is_own_character_request`, #5034).
- Approved profile text applies at once, at no cost.
- An approved distinction change creates and approves a `SheetUpdateRequest`
  ([distinctions.md](distinctions.md)), which debits XP. With too little XP the sign-off fails
  and the request stays pending.
- Rejection notifies the player with the GM's notes. The player may withdraw a pending request.
- API: `/api/gm/table-update-requests/` (`signoff`, `withdraw`).

## Dashboard and what is waiting

- `GET /api/gm/dashboard/` (`/gm/dashboard`, GMs only) composes the story GM queue, the GM's
  tables, pending story offers, the GM's own evidence summary, pending applications and open
  invites. The page and telnet `gm dashboard` both show open group requests. Telnet claims one
  with `gm claim <id>`.
- `GET /api/gm/attention/` (`gm_attention`) counts everything waiting on the GM. One payload
  feeds both the header's GMing badge and the dashboard's "Needs attention" strip (ADR-4188).

## GM Story Reward

A GM earns XP for running stories for other players. Every award goes through
`award_gm_story_reward`, which never raises: a failure is logged and the action that triggered it
still completes.

- Four events pay, all tied to reviewable story records: a GM-marked beat (the GM who marked it,
  Lead or Assistant), a resolved episode, a completed story, and a positive feedback rating on GM
  performance from a player who was served. Machine-graded combat and mission outcomes never pay.
- The award is the per-player value times players served, capped per event, then cut to what is
  left of the GM's weekly cap (`GMWeeklyRewardTracker`, one game week). A feedback award uses the
  rounded average rating in place of players served, and a rating that rounds to 0 or less pays
  nothing.
- Players served (`players_served_for_owner`): 1 for a character story, and 0 if the character is
  the GM's own; for a group story, the characters seated at the table that the story is about (a
  covenant story counts only its members and participants), without the GM's own, up to
  `MAX_GROUP_PLAYERS_SERVED`; 0 for a global story.
- The XP values and the weekly cap are columns on the `GMRewardConfig` singleton, edited in the
  admin. `MAX_GROUP_PLAYERS_SERVED` (8) is a constant in `world.stories.services.gm_rewards`.
- The XP goes to the account and is not attributed to a character.

## Adjudication Toolkit

The tools a GM uses inside a running scene. `IsSceneGMPrerequisite` means staff, or the GM of the
active scene where the actor stands.

| Action (key) | Gate | Notes |
|---|---|---|
| `gm_invoke_check`, `gm_find_checks` | Senior | An authored check at a difficulty band, with at most one band of edge or setback and a reason. See [checks.md](checks.md). |
| `gm_award_progression` | scene GM and Junior | XP, development points, a Golden Hare, a stat point, or a technique. |
| `gm_apply_condition`, `gm_remove_condition`, `gm_list_conditions` | scene GM and Junior | Authored conditions only. |
| `summon_player` | scene GM and Junior | An invitation the player accepts or declines. |
| `gm_trigger_dramatic_beat` | Senior, scene GM | Mid-combat surge about one participant, once a fight. |
| `set_situation`, `place_challenge`, `grant_item` | Junior | These mint live rows or items. |
| Stage positions, `pemit` | Starting | Cosmetic or reversible. |

Stage positions, situations and item grants are deliberately not limited to a running scene: a GM
stages a room before players arrive.

GM trap tools (`list_room_traps`, `arm_trap`, `gm_disarm_trap`; telnet `gm trap`) need Junior.
Staff and the active scene's GM may act on every trap in the room; anyone else only on traps they
placed (ADR-0197).

### Awards

- A Golden Hare needs an organization and a description of the deed. The description becomes the
  token's provenance note, cut to 200 characters. The GM's own standing in that organization is
  not checked.
- A stat or technique award is written to the acquisition ledger as a GM grant, so it can be told
  apart from earned advancement. A stat award is one stat point. A technique award costs no AP.

### Conditions

- Removal refuses when the target does not carry the named condition, and it requires a reason.
  The reason is echoed in the result and not stored.
- `gm_list_conditions` exists because no other read path shows a GM the hidden conditions they
  applied themselves.

### Mid-combat levers

- **Edge and Setback** are two ordinary `ConditionTemplate` rows (`gm_edge_content.py`) that last
  one round and shift Combat category checks by 10. The panel's Quick Edge and Quick Setback
  buttons apply them through `gm_apply_condition`. The modifier rows are skipped where no Combat
  check category is authored.
- **Dramatic beat** (`gm dramatic <character> reason=<text>`) is a stopgap for a moment the
  automatic surge detectors miss. It needs a reason, uses the escalation curve's spike amount
  (2 without a curve), and works once per character per encounter.
- There is no GM override that declares a situation true. A GM changes the real state
  (positions, encounter settings) instead (ADR-0240).

### GM summon

A GM may move a player mid-session, only with consent and only into a scene the GM runs.
`summon_player` moves nobody. It writes a `GMSummonOffer` with the GM's room and scene, and a
second summon of the same character replaces the first. The row existing is what "pending" means:
`resolve_gm_summon_offer` moves the character on accept and deletes the row either way. The
prompt names the GM's character (a snapshot, never the account) and the scene title, not who is
in the room.

The target need not be in the GM's room. They answer with `accept summon` / `decline summon`, or
with the web toast (`SummonPromptNotifier`, polling `/api/gm/summon-offers/`). The panel's Summon
tab only offers scene participants; telnet `gm summon <character>` reaches anyone.

### Web panel

`GMAdjudicationPanel` is on the scene page when `scene.viewer_can_gm`. The combat rail mounts its
Condition, Dramatic Beat and Traps tabs while an encounter runs. It dispatches the registry
actions directly, and shows only the tabs whose action the server lists as accepted for the
character, so the server's prerequisites stay the only tier check. It sends a target as the character's pk, except the Grant Item tab, which sends
the display name because `grant_item` finds its target by name. See [scenes.md](scenes.md) for the
dispatch details.

## Scenario catalog and discovery

A GM asks for "a chase" and gets authored content that fits (ADR-0110).

- `SituationKind` tags a kind of scene. `CheckTypeSituationFit` names checks that fit it,
  `SituationDifficultyGuide` recommends a band per risk, and `ConsequencePoolGuide` is advice
  text only: no code reads it to choose a pool. `gm` points at `mechanics`, never the reverse, so
  a browse matches kinds and templates separately by the same term.
- A kind above the caller's level (`minimum_gm_level`) is filtered out on the server, even on an
  exact name match. Staff see all.
- `find_situations` is the one search. It backs telnet `stage situation find <term>` and
  `GET /api/gm/discovery/?q=&risk=` (GMs and staff). An empty query lists kinds only. Templates
  and challenges are searched only with a query, up to 15 each.
- A GM proposes catalog growth with `gm suggest <kind>=<text>`. Which kinds of proposal a GM may
  send depends on level (`PROPOSAL_KIND_MIN_LEVEL`). It lands in the staff inbox. Accepting a
  suggestion creates nothing: staff author the rows themselves. Staff triage suggestions at
  `/api/gm/catalog-suggestions/`, which has no create route.
- The starter taxonomy is content-repo content. The seeder invents rows only when sample content
  is on (ADR-0168).

Quick placement of one authored challenge is described in [checks.md](checks.md).

## Story areas & story rooms

A GM's own build space on the shared grid, and temporary rooms for one beat.

- `StoryArea` marks a `GridOrigin.STORY` area as a GM's. The row survives if staff promote the
  area to authored, but only STORY areas count toward the GM's cap (`max_story_areas`,
  `max_story_rooms_per_area`).
- Story rooms are never publicly listed, whatever their `is_public` flag says, and STORY areas
  are left out of the player-facing area and room APIs. Every instanced room is forced private.
- Access is a grant the player uses, not a summon (ADR-0141). `StoryRoomGrant` lets one
  character join one room. It gates joining only; moving between rooms uses ordinary exits.
  Joining records where the character came from, and leaving returns them there, or home.
- Revoking a grant returns the character first. If the return move is blocked, the grant stays.
- A temporary scene room is an `InstancedRoom` with `gm_owner` set. Closing it returns everyone
  who joined. `close_scene_room` deliberately runs outside one transaction, because a move has
  effects a rollback cannot undo. A blocked return leaves it open to retry.
- GM actions are in the `story_builder` category (Starting level). `join_story_room` and
  `leave_story_room` need no GM standing: the grant is the authorization.
- Surfaces: `/gm/story-builder` and the read-only `/api/gm/story-areas/` (changes go through
  actions); players use `/story-rooms` and `/api/gm/my-story-grants/`. Telnet `storyroom` has
  `open`, `close`, `join` and `leave`; building is web only. A web join or leave must be
  dispatched as the character the grant names.

## Story NPCs

A Junior or higher GM mints Story NPCs, limited by `max_story_npcs`, and plays them at once. See
[npc-lifecycle.md](npc-lifecycle.md) for minting and statline presets and
[roster.md](roster.md) for owners, loans and the NPC roster.

## GM prompt queue

Big mechanical events (surges, Crossings, miracles, deaths, resolved stakes) queue a `GMPrompt`
so the GM can narrate them. See "GM narration of mechanical events" in [scenes.md](scenes.md).

## Pool opacity

What a scene's GM may see of a player's pools differs on purpose.

- **Anima:** staff and the character's own player only. A GM narrates from public wound text and
  what a character shows, not raw numbers. `CharacterAnimaViewSet` has no GM exception. Do not
  add one without a new ruling.
- **Vitals:** staff, the player, or the GM of an active non-battle scene at the character's
  location, at Junior or higher, while the character is in the room
  (`CharacterVitalsView`). This matches what combat already shows the GM, and it feeds the GM
  story rail.

## See also

- [ADR-0097](../adr/0097-gm-trust-is-gmprofile-level.md),
  [ADR-0110](../adr/0110-gm-content-is-catalog-and-adaptation-never-invention.md),
  [ADR-0141](../adr/0141-story-room-access-is-player-side-join.md)
- [GM roadmap](../roadmap/gm-system.md)

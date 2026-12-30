# NPC Lifecycle — the tier ladder on the sheet-spine

**Apps:** `src/world/npc_services/` (+ `assets`, `tasking`, `roster` seams) ·
**Spec:** issue #2827 · **Since:** 2026-07 · **ADRs:** 0176 (spine), 0070
(ontology classes, unchanged), 0058 (disposition seam, formalized)

One identity climbs (and descends) a ladder of tiers. **The sheet is the
person; personas are faces on the person — identically for PCs and NPCs**
(ADR-0176). Tiers are layers added to and retired from that spine; nothing
is ever hard-deleted, because persona-anchored history (secrets, rapport,
regard, relationships) IS the record.

## The ladder

| Tier | Representation | Entry | Exit |
|---|---|---|---|
| 0 Ambient | room stats only (TRAFFIC bands, staffing profiles) | authored once | — |
| 1 Instantiated | Functionary placement + persona link + sheet + NPC-roster shelf | engagement (auto) or staff | soft-retire placement |
| 2 Attached | + NPCAsset claims, personality, aptitudes | cultivation/coercion/charm/flip | dismiss/lose asset |
| 3 Standing | + body object placed in room | staff (candidates queue) | `demote_to_instantiated` |
| 4 Story | + piloted play (ADR-0071 protection) | staff/GM | staff |
| 5 Rostered | shelf entry moved to AVAILABLE roster | staff (`graduate_to_roster`) | normal roster lifecycle |

## Phase 1 — venue auto-staffing (`staffing.py`)

`StaffingProfile` (1:1 with `buildings.BuildingKind`) + `StaffingProfileLine`
(role slots). `complete_building_activation` applies the profile to the
building's entry room (the Town Crier feature-placement pattern,
generalized); the weekly `staffing.weekly_refill` cron re-ensures slots — a
vacated slot resets to a fresh faceless hire (active, no name, no persona).
Staff curation happens at the *profile* level: prune the line, or the sweep
re-staffs it. One active placement per (role, room) — a line is a slot, not
a headcount. Staff CRUD: `/api/npc-services/staffing-profiles|staffing-lines/`.

## Phase 2 — instantiate-on-engagement (`instantiation.py`)

`Functionary.persona` (nullable FK) is the materialization link.
`materialize_functionary` mints Character + CharacterSheet + PRIMARY persona
(`create_character_with_sheet` — the same call promotion uses), a generated
name, a shelf entry on the never-claimable NPC roster (`RosterType.NPC`),
and rolls personality quirks. The hook lives in `npc_start`
(`StartNPCInteractionAction`) — the seam telnet `hire` and the web
interaction viewset converge on — so engaging a faceless co-located
placement makes it real automatically, and rapport flows into durable
`NPCStanding` from the first conversation (ADR-0058's seam, formalized).

**Offers are role-anchored, not tier-gated**: any placed Functionary of an
`NPCRole` surfaces that role's `NPCServiceOffer` rows through the interaction
loop the moment the placement exists — including `OfferKind.CLUE_REVEAL`
(#3428, see `docs/systems/investigation_and_discovery.md`), which grants a
pre-authored clue's target on resolve. A role reveals what staff attached to
the *role*; which Functionary happens to be standing there doesn't change
what it knows.

**Name cultures**: `NameCulture` + weighted `NameCultureEntry` pools
(GIVEN/SURNAME), resolved by nearest area ancestor (`AreaClosure` walk) with
a global default fallback; `generate_person_name(culture, family=...)` uses
`Family.name` as the surname for on-demand faceless nobility. Unseeded
shards fall back to a PLACEHOLDER given name — instantiation never blocks
on content.

## Phase 3 — dual-mode recruitment (`assets`)

Promotion is **in-place by default**: `_promote_functionary` materializes
the placement's identity (reusing an existing persona — never a duplicate
mint) and creates the `NPCAsset` claim; the NPC keeps working the venue,
which keeps the listener flip/counterplay ecology alive. **Extraction**
("quit and come with me") is the separate `extract_asset` service +
`/api/assets/{id}/extract/`: retires every active placement carrying the
persona; the venue slot refills on the weekly sweep; the identity is
untouched. (Reverses the pre-#2827 promotion-consumes-the-functionary
behavior; the dedup guard re-keys on NPCAsset rows.)

## Phase 4 — personality + aptitudes

`PersonalityTrait` (authored vocabulary; optional `eased_check` +
magnitude) and per-persona `NpcPreference` likes/dislikes, rolled at
materialization. `preference_modifier(npc_persona, check_type)` eases or
hardens rolls *against* the NPC by tenths of a rank at the NPC's own level (#6099) — consumed by cultivation offers and
counterplay suppress/flip. `tasking.NpcTaskAptitude` bands (lazily minted,
staff-editable) feed dispatch resolution and listener tradecraft rolls at
`APTITUDE_STEP` tenths of a rank per band, at the agent's own level.

## Phase 5 — ladder lifecycle (`lifecycle.py`)

`promote_to_standing` (body into room, background slot retires),
`demote_to_instantiated` (body unplaced, named placement returns),
`standing_candidates` (earned prominence = active asset claims; a staff
review queue, never automatic), `graduate_to_roster` (shelf entry →
AVAILABLE roster, `previous_roster` stamped, history rides along —
`available_characters()` immediately sees it). Staff surfaces:
`/api/npc-services/lifecycle/…`.

## GM story-NPC on-ramp (#3426) — parallel to the ladder, not a rung on it

A GM prepping a session's cast doesn't climb the ladder above — that's for
*ambient* NPCs discovered through play (Functionary engagement, promotion,
extraction). A **Story NPC** is authored directly by a trust-tiered GM and
is playable immediately, with no Functionary placement in the chain:

- **Lightweight mint** — `mint_story_npc` (`world/roster/services/staff_characters.py`)
  gates on `GMProfile` at JUNIOR+ (staff bypass) and
  `GMLevelCap.max_story_npcs` (per-GM-level cap, most-restrictive/refuse when
  no cap row exists), then delegates to `_mint_character_working_set` for the working set:
  Character + `CharacterSheet` + PRIMARY `Persona` + a `RosterEntry` on the
  NPC shelf (`RosterType.NPC`) + an active `RosterTenure` binding it to the
  GM's own account. `description`, when given, writes
  `CharacterSheet.additional_desc` via `set_physical_description`. Telnet:
  `gm npc name=<name> [description=<text>]` (`CmdGMDashboard`, `commands/gm_ops.py`);
  Action: `mint_story_npc` (`actions/definitions/gm_npcs.py`).
- **Heavyweight claim** — `finalize_gm_character(draft, claim_as_npc=True)`
  (`world/character_creation/services.py`) is the full-CG sibling: a GM runs
  a character through CG as normal, then claims the finished sheet as their
  own NPC at finalize time instead of landing it tenure-less on Available.
  Same JUNIOR+/cap authorization (`check_story_npc_cap`, shared with
  `mint_story_npc`). Web: `CharacterDraftViewSet.finalize_gm`'s
  `claim_as_npc` body flag + `FinalizeForTableDialog`'s "This is my NPC, not
  an appable character" checkbox.
- Either way, the tenure is what makes it playable: the persona picker
  (`get_account_personas`) and telnet `@ic` key on `RosterTenure`, not on
  any ladder tier — a Story NPC is immediately speakable/emotable/actable in
  a scene, the same as a PC.
- The NPC shelf is never publicly listed (`RosterEntryViewSet` excludes
  `RosterType.NPC` entries from the general/anonymous queryset — staff and
  the tenure holder still see them) — an unrevealed story's cast doesn't
  leak through roster browsing.
- **Exit is staff-only today** (deliberate deferral): there is no
  self-service release/retire action to free a cap slot — staff ends the
  `RosterTenure` in Django admin. A self-service release is a stated
  follow-up, not an oversight.

## Story-NPC statline presets (#3427)

A minted Story NPC used to have a blank sheet — a GM's only path to a real,
rollable statline was to hand-invent trait/skill values. Presets close that
gap with a **curated archetype catalog**: staff author the presets in admin;
GMs select at mint time, never invent values (ADR-0176 stays intact — the
applied values land as the same real `CharacterTraitValue` rows a PC's sheet
carries, a skill's rating included).

- **Models** (`world.roster.models.npc_presets`): `NPCStatlinePreset`
  (`name` unique, `description`, `NaturalKeyMixin + CreditedContent +
  SharedMemoryModel`, registered in `CONTENT_MODELS`) with child rows
  `NPCPresetTraitLine` (`trait` FK PROTECT to a STAT `Trait`, `value`
  10-100 in stored units; was `display_value` 1-10 before #5091) and `NPCPresetSkillLine` (`skill` FK PROTECT, `value` true 1-100),
  each unique per (preset, trait)/(preset, skill). Admin: one preset page
  with two `TabularInline`s. The child-line models are not themselves in
  `CONTENT_MODELS` (mirrors `traits.TraitRankDescription`'s asymmetry) — they
  ride along with their preset's export/import via the FK, and the starter
  catalog's own lines are seeded unconditionally once their preset exists.
- **Service** `apply_npc_preset(sheet, preset)`
  (`world.roster.services.staff_characters`, beside `mint_story_npc`) mirrors
  CG finalize's write shape exactly — `_create_stat_values`/
  `_create_skill_values` in `world.character_creation.services` — rather
  than calling those private draft-dict helpers: trait lines write a
  `CharacterTraitValue` at the line's `value`, as stored (#5091); skill
  lines write the skill's `CharacterTraitValue` (a skill's one
  rating store, #5010) and align its `DevelopmentPoints` ledger; every written value gets a `CharacterTraitChange` provenance stamp
  (`old_value=0`, `source=TraitChangeSource.NPC_PRESET`). Refuses a sheet
  that already carries any NPC_PRESET-sourced stamp — no re-apply path in
  v1 (a second application path invites drift); staff adjust an existing
  NPC's values via admin instead.
- **Wiring:** `mint_story_npc` gains a keyword-only `preset:
  NPCStatlinePreset | None = None`; `MintStoryNPCAction` gains an optional
  `preset` kwarg, resolved by natural key inside the Action (an unknown name
  refuses the whole mint — no partial mint with a silently-dropped preset).
  Telnet: `gm npc name=<name> [description=<text>] [preset=<name>]`
  (`CmdGMDashboard`, `commands/gm_ops.py`); the three clauses are read in any order.
- **API:** `NPCStatlinePresetViewSet` (`/api/roster/npc-presets/`,
  read-only, `IsGMOrStaff`, `SearchFilter` on `name`, standard pagination)
  feeds a preset `Select` in the #3426 mint dialog (`GMDashboardPage`).
- **Seed:** 3-4 starter presets (Guard, Courtier, Innkeeper, Investigator)
  via `authored_or_sample` (ADR-0168) in the roster seed cluster
  (`world.roster.seeds.ensure_starter_npc_presets`, called from
  `world.seeds.clusters._seed_roster`) — modest values, staff rewrite
  freely. A line whose named Trait/Skill isn't itself authored yet is
  skipped, not invented.
- **Cross-GM preset library** (a shared/reusable preset catalog visible
  across every GM) was considered at spec review and closed as premature —
  the #3426 "NPCs" list already covers self-reuse and #2001's custody
  system already protects story assets; revisit if multiple GMs start
  running recurring casts that would benefit from sharing presets.

## Regard feeds beats (#3570)

`Beat.predicate_type=NPC_REGARD_AT_LEAST` gates a beat on a named NPC's regard
for the character: `Beat.required_npc_sheet` (the NPC) plus `required_standing`
(-1000..1000, the same field `FACTION_STANDING_AT_LEAST` uses). The evaluator
(`_evaluate_npc_regard_at_least`, `world.stories.services.beats`) reads
`NpcRegard` from the NPC's primary persona toward the character's primary
persona (`target_type=PERSONA`, `ended_at` null) - a missing row counts as 0,
never a `FAILURE`. It never reads `NPCStanding.affection` (the functionary
disposition track `adjust_npc_affection` writes) or the relationships
affection track - `NpcRegard` is a separate memory (see the opening
paragraph's "regard" mention above, ADR-0085).

`record_npc_regard_event` (`world.npc_services.regard`) - the single write
seam for every buildup path (combat auto-hooks, the `SHIFT_NPC_REGARD` pool
effect, a stake's `npc_regard_delta`, GM manual adjustment, distinction
seeding) - calls `on_character_state_changed(target.character_sheet)` inside
its own transaction, right after the relationships-track mirror call. A
regard-gated beat can flip in the same request that moved the regard, instead
of waiting for the character's next login (`catch_up_character_stories`
remains the offline safety net). `bump_society_reputation`/
`bump_organization_reputation` (`world.societies.renown`) gained the same call
so a `FACTION_STANDING_AT_LEAST` beat flips just as promptly.

## Send away (#4091, ADR-4091)

Sending a won-over NPC away (`send_away`, telnet `sway dismiss`) is not a ladder transition. A named
NPC's `location` is simply cleared (never deleted): most NPCs have no home to return to, so a GM
places it again when the story calls for it. Its persona, `CharacterSheet`, and `ObjectDB` row,
and whatever tier it had reached on the ladder above, all survive untouched; only the allegiance
condition that made it friendly is lifted. An ephemeral nameless NPC (never on the ladder at all,
since it carries no `CharacterSheet`) is deleted instead, through the same identity-map-safe guard
the lapse sweep uses.

## Playing major NPCs (#4418, ADR-4418)

The mint above now makes an NPC a GM *owns* and can lend, not just one the GM holds:

- `mint_story_npc` stamps `CreationProvenance.GM_TABLE` and `created_by_account`, creates a
  `StoryNPCSettings` row, and gives the character a `can_play()` puppet lock
  (`ensure_playable_lock`). `as_template=True` mints it with no tenure and no cap count
  (a copy source, never lent); the `mint_story_npc` action takes `as_template`.
- NPC-ness follows the character: `is_story_npc` (NPC shelf, minus GM and Staff OOC
  typeclasses). A held or lent NPC gets no consent prompts and no PvP protection, and a PC
  can kill it (`is_pvp_protected_victim`, `death_is_permitted`; see `vitals/CLAUDE.md`).
  One exception (#5439, ADR-5439): an NPC whose current player is a staff account gets the
  consent prompt and the consent settings (`answers_for_itself`). A PC can still kill it.
- A GM or Guide plays it as a tab; a Guide borrows it by loan (`NPCLoan`), and
  `Character.active_account` is the borrower during a loan. Lending, the NPC roster and the
  cast list are in `docs/systems/roster.md` and `docs/systems/scenes.md`.
- The owner authors what the NPC feels and what works on it through `PUT
  /api/roster/npcs/{id}/regard/` and `/preferences/`:
  `world.npc_services.regard.author_npc_regard` sets the persona, organization or society
  regard (clamped to `REGARD_MIN`/`REGARD_MAX`); a persona target is a direct write plus one
  `GM_MANUAL_ADJUSTMENT` event and never moves the PC's relationship gauges (the PC
  experienced nothing). `personality.set_npc_preferences` replaces the persona's
  `NpcPreference` rows. `GET /api/npc-services/personality-traits/` lists active
  `PersonalityTrait`s for the picker (GM, Guide or staff).
- `copy_npc_section` copies sheet identity, prose, powers (traits, skills, path, gifts and
  techniques), regard and preferences between NPCs.

## Deliberately not here

Tier-0 *consumers* (mob formation, stealth publicness, venue economics) are
future specs against the existing ambient stat cascade. Combat opposition
stays sheet-less per ADR-0038 — the ladder is about social NPCs.

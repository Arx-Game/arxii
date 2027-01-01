# Character Creation System

Multi-stage character creation flow with draft persistence, CG point budgets, catalog gift/technique magic selection, and staff review workflow.

**Source:** `src/world/character_creation/`
**API Base:** `/api/character-creation/`

---

## Enums (constants.py)

```python
from world.character_creation.constants import (
    Stage,                    # ORIGIN(1) through REVIEW(11)
    StartingAreaAccessLevel,  # ALL, STAFF_ONLY
    ApplicationStatus,        # SUBMITTED, IN_REVIEW, REVISIONS_REQUESTED, APPROVED, DENIED, WITHDRAWN
    CommentType,              # MESSAGE, STATUS_CHANGE
    SCHOOLING_MAX_RANK_BY_STATE,  # {LIVING_MASTERS: 2, TEACHERS_GONE: 1}: the highest
                              #   schooling stance each tradition state opens; SELF_TAUGHT
                              #   is absent, so it opens none (#4457)
    schooling_max_rank,       # (state) -> int | None: the lookup above
    MAGIC_SKILL_POINTS_REFUSAL,  # the skills-stage message prefix for CG points in a
                              #   Magic skill or one of its specializations (#4457)
)
```

## Types (types.py)

```python
from world.character_creation.types import (
    StatAdjustment,      # TypedDict: stat, old_value, new_value, reason
    ResonanceSource,     # Dataclass: distinction_name, value
    ProjectedResonance,  # Dataclass: resonance_id, resonance_name, total, sources
)
```

---

## Models

### Lookup Tables (SharedMemoryModel - cached)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CGPointBudget` | Global CG point budget config | `name`, `starting_points`, `is_active`, `xp_conversion_rate` |
| `StartingArea` | Selectable origin locations | `name`, `realm` (FK), `description`, `crest_art` (FK `evennia_extensions.Media`, blank shows a gradient placeholder), `default_starting_room`, `is_active`, `sort_order`, `access_level` (ALL or STAFF_ONLY) |
| `Beginnings` | Worldbuilding paths per area; since #4395 a frame, a station and a strike-list | `name`, `starting_area` (FK), `description`, `frame` (the prose every character who starts here shares, shown over the row on mouseover at the pick, or in the opened entry on a touch screen; carried from the route's `frame_narrative` by migration 0244), `station` (one line of standing), `title`/`title_male`/`title_female` (the word before the name, derived on read by `houses.services.name_prefix`, never stored on the character), `starting_items` (M2M to `ItemTemplate`, minted once at finalize by `apply_starting_items`), `strikes_childhood`/`strikes_youth`/`strikes_adulthood` (a struck stage is absent from the life grids, `struck_stages()`), `struck_stages_text` (#4830: what the life page shows in place of the stage rows when every stage is struck; the Sleeper's), `allowed_species` (M2M), `starting_languages` (M2M), `societies` (M2M), `traditions` (M2M via `BeginningTradition`), `cg_point_cost`, `social_rank`, `beat_mode`, `art` (FK `evennia_extensions.Media`), `starting_room_override`, `prelude_mission` (FK `missions.MissionTemplate`, #2470) |
| `OriginTemplate` | The beginning's family route (#3617; since #4395 assigned with the beginning, `services.route_for_beginning`/`assign_route`, never a player pick: "Upbringing" is retired as a player term) | `beginning` (FK), `name`, `frame_narrative`, `is_active`, `sort_order`, `cg_point_cost`, `allows_claim_family`, `allows_name_family`, `allows_no_family`, `parentage` (`Parentage`: known/unknown/adoptive, #4024; `clean()` ties it to the family flags: unknown offers only no family, adoptive needs claim or name and no no-family path; finalize writes no parents for unknown, and for adoptive turns the PC's BORN membership into ADOPTED and every parent edge into ADOPTIVE, so the #3261 name display wears the taken-in particle), `parentage_note` (prose the player reads about their parents; blank shows nothing), `claimable_kinds` (M2M `FamilyKind`; empty = every kind), `max_claim_tier` (`TitleTier`, blank = any: the highest seat a definer raised here may define, #3983; editable in the Upbringing Builder's Family paths since #4202), `family_templates` (M2M `HouseTemplate`; the name path's offered templates, #3648), `closed_distinctions` (M2M `Distinction`; this route never offers these, in any chapter, #3675; a closed one is absent for the player and named nowhere, #4979) |
| `OriginTemplateSlot` | An authored prompt within an Upbringing (#2478, #3617, #3660) | `template` (FK), `name`, `prompt`, `example`, `sort_order`, `is_required`, `applies_to` (`FamilyPath`: claimed/named/none/any), `allows_text`, `kind` (`QuestionKind`: text/pick/group/person), `connection_kind` (`ConnectionKind`, GROUP tag), `life_stage` (`LifeStage`, GROUP tag), `anchor_source` (`AnchorSource`: pool/listed/same_as/served_house/own_family), `anchor_org_type` (FK `OrganizationType`, POOL), `anchor_society` (FK `Society`, POOL), `anchor_orgs` (M2M `Organization`, LISTED), `exclude_covert`, `same_anchor_as` (FK self; SAME_AS's source question, or a PERSON's group), `follow_up_to` (FK self), `shown_for_choices` (M2M `OriginTemplateSlotChoice`; empty = any answer) |
| `OriginTemplateSlotChoice` | One authored pick-list answer, with its price (#3617, #3660) and, optionally, how a new family starts (`family_standing`, #4060) | `slot` (FK), `name`, `description`, `cg_point_cost`, `cost_per_influence`, `reputation_seed` (int, -1000 to 1000; GROUP only), `is_active`, `sort_order`. A choice bundles a Distinction via a `DistinctionOffer` row pointed at it (#3675), not a field of its own -- see `DistinctionOffer` below. |

**Content vs seeds:** the real, authored `Beginnings` rows (e.g. the Arx trio —
Caretaker/Sleeper/Misbegotten) are **lore-repo content fixtures**
(`fixtures/character_creation/beginnings.json` + `beginningtradition.json`,
prose + rulings in the lore repo's `beginnings/arx.md`), loaded by
`load_world_content` (natural-key upserts — the fixture also retires the
seeded placeholders via `is_active: false` rows) and exported back by
`content_export` (`Beginnings`/`CGExplanation` are in `CONTENT_MODELS`). The
rows seeded below are generic bootstrap placeholders only; real content never
expands seed data in this public repo (TehomCD ruling, 2026-07-17).

### Template/Configuration Tables

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `BeginningTradition` | Maps traditions to beginnings, with which slate line each reads (#3675); `CreditedContent` because `own_wording` is player-facing prose | `beginning`, `tradition`, `state`, `own_wording`, `sort_order`, `written_by`, `written_on`, `reviewed_by`, `reviewed_on` |
| `TraditionStateLine` | The standard line for one `TraditionState` and the drawback it carries (#3675) | `state`, `entry_line`, `carries` |
| `SchoolingLine` | One stance under a tradition whose state opens stances (LIVING_MASTERS ranks 0-2, TEACHERS_GONE ranks 0-1, #4457) and what it grants (#3675); the Magic-skill training points it gives are its `grants` distinction's `magic_training_points` effect at its rank (#4659; the `magic_skill_floor` column was dropped) | `rank`, `name`, `player_line`, `grants` |
| `DistinctionOffer` | Where a distinction is shown in CG, what opens it there, how it arrives, and which Beginnings pin it into the first look (#3675, #3709) | `distinction`, `chapter` (`OfferChapter`, now with `enemy`, `backgrounds`, `final_touches` (#4846) and `personality` (#5381, which takes no opener and replaced `actors_sheet` and `identity`)), `arrives_as`, exactly one opener of the chapter's kind: `glimpse_tag`/`origin_choice`/`schooling_line`/`enemy_reason`/`enemy_degree` (ruined or destroy)/`appearance_section`/`beat` (#4124)/`unlocked_by` (#4846, Final Touches: the card a draft must hold for the line to show; never the line's own distinction); `first_look` (M2M `Beginnings` through `OfferFirstLook`); `name` (the stage's own name for the card; blank means the card's name, and a blank is stored blank, so a renamed card shows its new name at once, #5650) and `shown_name`, which every reader of a line's name calls; `opener_key`, `chapter_opener_fields`, `set_openers` |
| `EnemyReason` | Why an enemy wants the character to fail, as staff wrote it once for every enemy (#3709); the enemy chapter's opener | `name`, `player_line`, `fits` (`EnemyReasonFits`: person/group/either), `sort_order`, `is_active`, credit |
| `AppearanceSection` | A heading Appearance groups its offers under (#3709); one of the Appearance chapter's two openers | `name`, `player_line`, `sort_order`, credit |
| `OfferFirstLook` | One Beginning pinning one offer line into the few shown at rest (#3709); `preselected` (#4865) makes the pin part of the beginning's suggested life | `offer`, `beginning` (unique together), `preselected` |

### Draft State (models.Model - per-player)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `CharacterDraft` | In-progress creation state | `account`, `current_stage`, `selected_area`, `selected_beginnings`, `selected_species`, `selected_gender`, `age`, `selected_origin_template` (FK `OriginTemplate`, the chosen Upbringing, #3617), `family_path` (`FamilyPath`: claimed/named/none, #3617), `family`, `selected_path`, `selected_tradition`, `height_band`, `height_inches`, `build`, `draft_data` (JSON) |
| `CharacterOriginSlot` | A character's authored answer to an Upbringing prompt, or a beat taken (instance data, not content) | `sheet` (FK), `slot` (FK `OriginTemplateSlot`, nullable), `beat` (FK `LifeBeat`, nullable, #4124) + `unknown` (a row is exactly one of slot or beat; the third shape, a paragraph for a whole life stage, was removed by #5178), `value`, `choice` (FK `OriginTemplateSlotChoice`, nullable; the picked answer on a pick-list prompt, null for a pure write-in, #3617), `organization` (FK `Organization`, nullable; a GROUP question's resolved anchor, or the group a PERSON's named figure belongs to, #3660), `figure_name` (the named person, #3660) |

**Note:** Magic selections during CG (gift, techniques, gift resonance, the magic training allocation, aura distribution) are stored in `draft_data` JSON, not in separate Draft* models. Creation asks for no Anima Check since #5394: the keys `anima_check_stat_id`, `anima_check_skill_id` and `anima_ritual_name` are no longer read or written, and a draft that still holds them is unaffected. The old DraftGift, DraftTechnique, DraftMotif, DraftMotifResonance, DraftMotifResonanceAssociation, DraftAnimaRitual, TraditionTemplate, TraditionTemplateTechnique, and TraditionTemplateFacet models have been removed.

### Application/Review

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `DraftApplication` | Review lifecycle for a draft | `draft` (OneToOne), `status`, `submitted_at`, `reviewer`, `reviewed_at`, `submission_notes`, `expires_at` |
| `DraftApplicationComment` | Comment or status change event | `application`, `author`, `text`, `comment_type`, `created_at` |

---

## CG Stages

| # | Stage | Completion Criteria |
|---|-------|-------------------|
| 1 | Origin | `selected_area` is set |
| 2 | Heritage | Beginnings, species, gender selected; family/tarot complete; CG points >= 0; species allowed by beginnings |
| 3 | Lineage | The beginning's route exists (assigned with the beginning, #4395; none authored names the staff gap); family path resolved (claim: playable family of an offered kind in the area's realm; or a house the draft defines, while staff have not refused it, #5773; name: unique name; none: tarot card; with claim and name both offered and nothing chosen, the path resolves to name, #4024); every required shown prompt on that path answered (`get_lineage_errors`, #3617; a general write-in never shows, #4395). The life grids (#4124, #4395) and the kin rows are never required: a stage with nothing picked is a quiet one |
| 5 | Path | Path selected (`get_path_errors`). Each Path card names the stats and the skill the Path's magic check rolls (`PathSerializer.stats`, `skill`, #5394). The stat has no minimum, so nothing about it can fail the stage |
| 6 | Gift | Tradition (one the beginning offers, #5773), gift, >=1 technique(s) and gift resonance all selected and valid, a combat style chosen when the Tradition teaches one, and the magic training pool spent (`compute_magic_errors`, a return-first gate); renders the `GiftStage` funnel component (#2426 Task 10). The stage asks for no stat, skill or ritual name: the Anima Check step was removed in #5394 |
| 7 | Attributes & Skills | All 12 primary stats present, each 10-50 in steps of 10 (`STAT_MIN_VALUE`/`STAT_MAX_VALUE`/`STAT_ALLOCATION_STEP`, checked by `validators.stat_value_error`, #5091), points remaining = 0; skill point allocation validated against budget (moved in from Path, #2426 Task 9). No points in a Magic skill or one of its specializations (#4457). Draft allocations are in stored units and finalization writes stats as allocated (`sheet_writers.set_stat_values`, ADR-5091), and bridges each CG skill into a matching `CharacterTraitValue` row so checks and DP progression read them (#2894) |
| 8 | Appearance | Age (from `career_minimum_age` to `draft_max_age`, below; an age a later choice put out of range is reported with the range and never changed, #5773), height band, height inches, build all set. A change of gender keeps the height, and the draft's `height_band` is the offered band that holds it (`CharacterDraft.current_height_band`). The bands offered are the selectable ones plus as many taller bands as the held cards give on `max_height_band_bonus` (`CharacterDraft.height_band_bonus`, `offered_height_bands`, the draft API's `height_bands`, #5315); a save of any other band is refused, and a band a dropped card had opened reads "<band> is not open to you; pick another height" |
| 9 | Identity | `first_name` in draft_data. The stage offers no cards: the personality cards are picked on Final Touches (#5381) |
| 10 | Final Touches | Complete when CG points are in balance (`get_purse_errors`); the personality cards (one grid, #5381), likes and struggles, goals, the enemy (asked only of a draft holding a card that starts with one, #5255), the Officially dead door (#4396), the card-unlocked chapter (#4846) and Introductions are all optional (#3621), and the Distinctions stage is retired -- #3675, distinctions are offered per CG chapter now, see `world.character_creation.offers` |
| 11 | Review | Never "complete" -- final submission step |

---

### On a phone, and on a bad connection

- **The stage list is folded on a narrow window** (up to 58rem, where `cg.css` puts it above
  the stage), and folds again when a stage is chosen. Beside the stage it is always open
  (`folio/ContentsRail.tsx`).
- **A swatch previews its name for a mouse and for the keyboard, never for a touch**
  (`folio/SwatchRow.tsx`). The name prints above the row, so a preview at the start of a tap
  moves the row and the click lands beside the swatch.
- **A draft save that fails says so in a toast**, in the server's own words when it gave any
  (`useUpdateDraft`). The page goes back to what it showed before and reads the draft again.
- **A read that fails is not an answer.** When the page cannot read the draft, or whether the
  player may create a character, it shows the error page with Try again, and never the Begin
  door or the refusal (`CharacterCreationPage.tsx`).
- **A submit reads the application again even when it fails**, because the answer can be lost
  after the server took the character in (`useSubmitDraft`).

## Where a new character starts

A draft has no expiry: it can be submitted and approved however long it has waited.

- **Room and home.** `finalize_character` puts the character in `draft.get_starting_room()` and
  makes it `home`. Where the Beginning has an apartment building, `grant_for_beginnings` gives
  a bedroom there, which becomes `home` instead (see [apartments.md](apartments.md), #5819).
  Nobody is made a tenant of the starting room.
- **First mission (#2470).** A Beginning's `prelude_mission` is granted through
  `world.missions.services.run.staff_assign_mission`.
- **First steps placeholders (#5747, ADR-5747).** Migration 0227 adds two missions whose every
  text is marked `[PLACEHOLDER]`. The first (home, using the room, the Academy) became the
  `prelude_mission` of each Beginning that had none. The second, learning an anima ritual, is
  offered by the ritual teacher to a character who finished the first. The migration also adds a
  home room that everybody shares and an Academy room, joined to the starting room. The
  Required content row `first-steps-placeholders` lists what still holds the mark.
- **Starting in Salvation (ADR-5747).** Migration 0233 gives each Beginning of the starting area
  "Salvation", except "The Blessed", a `starting_room_override` and a `prelude_mission` of its
  own: three rooms with one step each, and a way from the third into the placeholder Academy
  with no way back. Each step can also be taken at the Academy.
- **Leaving a starting city.** On the first arrival outside the city around a
  `starting_room_override`, `world.locations.services.leave_starting_city` moves `home` to the
  fallback starting room (see its docstring).

## Key Methods

### CGPointBudget

```python
from world.character_creation.models import CGPointBudget

CGPointBudget.get_active_budget()          # Returns int (default 100)
CGPointBudget.get_active_conversion_rate() # Returns int (default 2 XP per CG point)
```

### CharacterDraft

```python
from world.character_creation.models import CharacterDraft

draft.get_starting_room()               # Beginnings override -> area default -> canonical
                                         # fallback room (logged loudly) -> None (#2121);
                                         # the fallback is services.
                                         # resolve_fallback_starting_room(), which finds
                                         # the seeded room by RoomProfile.fixture_key
                                         # ("arx/fallback-starting-room"), never by name:
                                         # staff renamed it "City Center" on production
                                         # and a by-name lookup missed it (#3818). Seeded
                                         # by world.seeds.character_creation.
                                         # ensure_canonical_fallback_room, which reuses
                                         # the renamed room through the same resolver.
                                         # Character.at_pre_puppet also lands a character
                                         # with no location and no home there.
draft.get_stage_completion()            # Dict[int, bool] for all stages
draft.visited_stages()                  # the stages the draft has been opened on (#5199),
                                         # from DraftStageVisit rows plus the current stage;
                                         # the stage list shows a to-do for these only
draft.record_stage_visit(stage)         # written when current_stage changes (serializer)
draft.surname()                         # claimed family's name, the new family's, or the
                                         # drawn tarot card's on a route with no family
draft.can_submit()                      # True if all stages (except Review) complete
draft.calculate_cg_points_remaining()   # starting_budget - total_spent
draft.calculate_stat_budget()           # STAT_CREATION_BUDGET (350, #5223) + the species'
                                         # net stat bonuses + draft.free_stat_points. A card's
                                         # effect on a statistic or a skill adds nothing here
                                         # (#5317): it is a modifier on the sheet. The default
                                         # spread (twelve at STAT_DEFAULT_VALUE, 240) leaves 110
                                         # to place; the stage is complete only at 0 remaining
draft.free_stat_points                  # property (#5317): the points the held cards buy on
                                         # the `attribute_free_points` target (`stat` category,
                                         # tied to no trait), rounded toward zero to a whole
                                         # stat point. The only way a card moves the budget
draft.calculate_points_remaining()      # that budget less the stats placed (less the default
                                         # spread while none are saved)
draft.calculate_cg_points_breakdown()   # itemized [{category, item, cost}, ...]:
                                         # "heritage" (Beginnings.cg_point_cost),
                                         # "upbringing" (OriginTemplate.cg_point_cost +
                                         # choices priced by Family.influence, #3617),
                                         # "distinction" (per draft_data distinction),
                                         # "species" (SpeciesGiftGrant.cg_point_cost summed
                                         # across the selected species + ancestors -
                                         # see docs/systems/species.md)
                                         # "magic" (#4099: one line per creation
                                         # personalization pick, at the option's own
                                         # creation_point_cost; see
                                         # docs/systems/magic.md's "Technique
                                         # personalization" section)
draft.calculate_final_stats()           # Dict[str, int]: the statistics as placed, nothing
                                         # added on top
draft.get_expected_gift_count()         # Base 1 + bonus from distinctions
draft.magic_training_pool               # MagicTrainingPool (property, #4659): base, gift_bonus,
                                         # affinity_bonus, total, required_spend, fit, sources.
                                         # Live on every call, never memoised
```

### DraftApplication

```python
from world.character_creation.models import DraftApplication

application.is_locked     # True when submitted or in_review; permissions.DraftNotUnderReview
                          # then refuses every draft edit but a turn of the page (#5034)
application.is_terminal   # True when approved, denied, or withdrawn
application.is_editable   # True when revisions_requested
```

---

## Service Functions

**One writer per row family (#4221, `world.character_creation.sheet_writers`).** The rows CG
writes are public services that take the sheet and explicit values, so finalize and staff
edit mode share them: `set_stat_values`, `set_skill_values` (caps kept unless
`enforce_caps=False`, CG's choice), `set_true_form_values`, `set_trait_descriptors`,
`set_beginnings` (one `character_creation` ProfileBeginnings), `set_worship_declaration`,
`set_pronouns_from_gender`, `initialize_full_vitals`, `set_enemy` (the row only; CG's
reputation and heat stay in `_create_enemy`), the codex grants (`grant_codex_entries`,
`grant_path_codex`, `grant_beginnings_codex`, `grant_distinction_codex`, `grant_species_codex`),
`grant_beginnings_rituals`, `establish_chosen_patronage`, and the bundles a choice carries
(`species_consequences`, `beginnings_consequences`, `path_consequences`). CG's private helpers
delegate to them. A staff write raises `SheetWriteError` (with `user_message`) on a rule.

**Magic (#4224, `world.character_creation.magic_writer`).** `provision_magic(sheet, picks, *,
hooks, require_roster_entry)` gives a sheet its magic in finalize's order from a `MagicPicks`
of rows: gift and technique links, species gifts, languages, tradition and Academy
obligation, tradition codex, aura and Glimpse, aura recompute and affinity nudge, anima
and fatigue pools, resonance codex (#5123: the aura row, then the settled
shares and the seeded starting resonance, `_seed_resonances`). It makes no anima ritual
(#5394): no `Ritual`, `RitualCheckConfig` or ritual knowledge row is written, and the
character creates her ritual after creation, from the sheet's Magic tab (#5210). `MagicPicks` carries no `anima_stat`,
`anima_skill` or `ritual_name` any more. `finalize_magic_data` builds the picks
from the draft and passes its draft-only steps as `MagicHooks`; staff edit mode calls
`validate_staff_magic` (the stage's structural rules, without costs) first, and Grant magic
asks staff for no stat or skill, because the character's magic check rolls her Path's.
`technique_pick_limit(sheet)` reads the starting-technique bonus from held distinctions.

**Kinship, estate and reputation (#4226, `world.character_creation.estate_writer`).**
`bind_kinship_node(sheet, *, node=None, family=None)` claims an appable position or
self-serves one (a sheet already in the tree may not claim a second), then syncs the
particled-name aliases; `grant_residence(sheet, room_profile, *, notes)` makes the PRIMARY
persona a tenant (no second open row); `grant_property(sheet, profile)` grants a property
house once per profile; `bind_house_claim(sheet, claim)` materializes an approved claim in
its own savepoint and puts the identity-mapped `sheet.family` back on a refusal;
`bind_vacancy(sheet, vacancy, *, created_by)` takes an opening (kin position, then
membership); `set_organization_reputation(sheet, organization, value)` sets an opinion
within the clamp through `bump_organization_reputation`. Refusals are `SheetWriteError`.
Finalize's apartment grant (`world.apartments.services.grant_for_beginnings`, #5819, see
[apartments.md](apartments.md)), `_grant_property_house_if_eligible`,
`_found_defined_house` stops the finalize when the house is refused (#5773), and `_bind_vacancy` keeps its best-effort logging; the
draft-bound kin claim (pools, adoption, invented parents) and the questionnaire reputation
seed stay in finalize.

```python
from world.character_creation.services import (
    finalize_character,           # Create Character from completed draft (atomic); stamps
                                  #   RosterEntry provenance (STAFF if add_to_roster else
                                  #   PLAYER) + created_by_account (#1506)
    finalize_gm_character,        # GM path: full character + Available RosterEntry (GM_TABLE
                                  #   provenance + created_for_table) + Story/StoryParticipation
    get_accessible_starting_areas,# Filter areas by account access
    can_create_character,         # Check eligibility (email verification, limits)
    submit_draft_for_review,      # Create DraftApplication in SUBMITTED
    unsubmit_draft,               # Return to REVISIONS_REQUESTED
    resubmit_draft,               # Re-submit after revisions
    withdraw_draft,               # Withdraw; stamps expires_at, on which nothing is deleted
    claim_application,            # Staff: claim for IN_REVIEW
    approve_application,          # Staff: approve and finalize (atomic). Refuses, naming the row,
                                  #   a Beginning that leads to no room, and a first mission or
                                  #   Academy orientation mission with no entry node or one
                                  #   that pays into a project
                                  #   (_require_playable_start). The character
                                  #   waits off the grid until it is first played
                                  #   (_wait_off_the_grid): prelogout_location holds the room
    request_revisions,            # Staff: send back with feedback
    deny_application,             # Staff: deny; stamps expires_at, on which nothing is deleted
    add_application_comment,      # Add message to thread
    finalize_magic_data,          # Link the draft's chosen catalog Gift/Techniques to the character
    age_bounds,                   # AgeBounds(minimum, maximum, heritage_first_year) for a
                                  #   (species, beginnings, ic_now); the one place the CG age rule lives
    drop_unfitting_family_answers, # Drops the family picks the draft's path and template do not ask for
                                  #   (#5773); returns the fields to save. See the Lineage step
    first_journal_offered,        # Whether a draft is offered the First Journal (an Arx start, #3621)
)
from world.character_creation.enemies import (
    enemy_price,                  # CG points awarded: (kind, reach or power tier, degree) (#3621)
    enemy_offers,                 # The persons and groups a draft may name (Lineage answers + Beginning offers)
    resolve_enemy,                # The draft's pick, priced and placed (or pending staff placement);
                                  #   None while no held card asks for an enemy (#5255)
    enemy_is_open,                # Whether a held card starts the character with an enemy (#5255)
    enemy_answer,                 # The saved enemy while such a card is held, else {} (#5255)
    price_tables,                 # Both scales, for the leaf's ledger lines
)
```

### Distinction offers (`offers.py`, #3675)

The only reader of `DistinctionOffer` rows. Every chapter's picker (`ChapterOffers`,
`GlimpseAxes`, the schooling stances, the Upbringing answer block, the beats block)
goes through this module, never the model directly. `BACKGROUNDS` (#4124) is the
chapter a beat's answers live in; `beat_pool` / `beats_for` / `taken_beat_ids` /
`one_of_beat_conflicts` are its beat-side readers. `FINAL_TOUCHES` (#4846) is the chapter
a held card unlocks lines in; `held_distinction_ids` / `final_touches_prompts` are its
readers (see "The Final Touches chapter" below). `PERSONALITY` (#5381, owner rulings 4
and 5; stored value `personality`) is the chapter of the one grid of personality cards on
Final Touches. It replaced two chapters: `actors_sheet`, whose lines hung off one of the
three Actor's Sheet questions through `DistinctionOffer.prompt` (`ActorSheetPrompt`,
#3709), and `identity`, the Identity stage's Personality block (#5255). Both are gone,
with the column and the enum; the offers endpoint answers 400 to either old value. A line
still stored under either (staff may have authored one before the deploy) is moved to
`personality` by migration 0139 where its card has no personality line, and is otherwise
skipped by the readers (`offer_chapter_or_none`, logged once), never raised on. The
chapter is its own opener, as Identity's was: a line there sets no opener field
(`DistinctionOffer.chapter_opener_fields` is empty and `clean()` refuses any), every
active line shows to every draft, and its `opener_label` is the chapter's own name.
Because every line is open to everyone, a line there is always a choice (`clean()`
refuses bundled and carried), and a card has at most one (the partial unique constraint
`distinctionoffer_one_personality_line`; with no opener a second line would be the same
line, drawn twice and sharing one natural key).

The grid lists its cards under three headings, advantages, neutral cards and
disadvantages (owner ruling 2026-12-05). The page tells the three apart by the sign of
`VisibleOffer.cost_per_rank` (a price, zero, points back), which every offer already
carried; no field was added. `offers_for` returns the chapter in that order
(`personality_group_order`), then by staff's `sort_order`, so the page's `groupBy` meets
the groups in the order it heads them. A personality line's `group` is not read.

Staff place cards there three ways: a row on the Distinction Builder, the paste table's
`personality` token for a new card (it takes no heading: a value after it is refused),
and, for cards that already exist, the Distinction list's "Offer in the personality grid"
action (`web.admin.authoring.offers.offer_in_personality_grid`, built for Identity by
#5255 and repointed; superusers only like the Builder and the paste: one line per
selected card; a card already placed, one whose line is switched off and one that is not
active are left as they are and named; the lines are credited to the operator, who is
linked to a contributor on the spot when they have none; one admin log entry per card).
No migration places them: an offer line is authored content. The Required content row
`character_creation.personality_cards` flags a grid with no active line a player can
choose.

```python
from world.character_creation.offers import (
    offers_for,               # (draft, chapter) -> list[VisibleOffer]: this chapter's
                               #   priced CHOICE offers the draft can currently see,
                               #   each with its lock state (mutual exclusion already
                               #   evaluated against the draft's current picks), its
                               #   opener_key (the block it belongs in), first_look
                               #   (the draft's Beginning pinned it), held (the draft
                               #   has the distinction from another line) and
                               #   effect_line ("+Deception; -Willpower"); pinned
                               #   first, then sort_order, Appearance by section (#3709)
    degree_marks,              # () -> dict[degree, [names]]: the enemy chapter's
                               #   bundled lines opened by each marking degree (#3709)

    reconcile_offer_picks,     # (draft) -> list[str]: applies carried/bundled offers,
                               #   drops picks whose offer vanished, reprices every
                               #   survivor; returns the names changed; saves draft_data
                               #   when anything changed
    visible_offers,            # (draft) -> dict[offer_id, DistinctionOffer]: every
                               #   active offer whose opener the draft satisfies, minus
                               #   closed and species-innate ids -- the gate every add/
                               #   swap/sync validates offer_id against
    opener_label,               # (offer, *, draft=None) -> str: the opener's display/
                               #   source-string name (a GROUP-question anchor's org
                               #   name appended when draft is given)
    tradition_is_self_taught,  # (tradition) -> bool: whether tradition is SELF_TAUGHT
                               #   on any Beginning's slate -- the sanctioned way to ask
                               #   "is this the tradition-agnostic default", never a
                               #   name match
    slate_state,               # (beginning, tradition) -> TraditionState | None
    schooling_training_points, # (lines) -> {rank: int}: the magic_training_points each
                               #   stance's granted distinction gives at its rank; 0 for
                               #   rank 0 or a line that grants nothing (#4659)
    self_taught_drawback,      # () -> Distinction | None: the drawback the SELF_TAUGHT
                               #   TraditionStateLine carries, if any
    entry_price,                # (entry, distinction) -> int: 0 if any source arrived
                               #   bundled/carried, else distinction.calculate_total_cost
    drop_unoffered_striking_features,  # (draft): delete the rows on traits the draft's
                               #   species does not offer; run after every draft save
)
```

**Striking features (#5283, ADR-5283).** A feature that is Alluring, Menacing or Majestic
is a row of `DraftStrikingFeature`: the draft, one feature (`trait`, a `forms.FormTrait`,
or `marking`, a `DraftMarking`; a check constraint holds it to exactly one) and a `quality`
(`forms.constants.StrikingQuality`). A feature holds each quality once (two partial unique
constraints). The rows are written through `DraftStrikingFeatureViewSet`
(`/api/character-creation/draft-striking-features/`, the requester's own draft only, no
pagination): the serializer refuses a marking of another draft, a trait the species does
not offer or that has no option chosen, a quality whose modifier target is missing, and a
feature and quality the draft already holds. A change of feature or quality is one PATCH.
The description is not on the row: a trait's is `draft_data["form_trait_descriptors"]` and
a marking's is `DraftMarking.description`, each kept once for the feature. A marking's rows
go with the marking by CASCADE, and a change of species deletes the rows on traits the new
species does not offer.

The first `STRIKING_FEATURES_FREE` (1) rows cost nothing and each one after costs
`STRIKING_FEATURE_COST` (1) CG point (owner ruling 2026-11-22): `striking_feature_cost()`
counts the rows, and `calculate_cg_points_breakdown` carries one line, "Striking features",
absent at zero. The draft API carries `striking_features` (the rows) and
`striking_qualities` (the qualities this database can offer). A trait holding a row may take
any option the trait carries (each reader takes the traits from
`CharacterDraft.striking_feature_rows()`), and the Appearance validator names a row
left on a trait whose option was cleared. At finalize `_create_striking_features` turns each
row into its modifier through `forms.services.striking.add_striking_feature`, a draft
marking mapped to the `FormMarking` it became; see [forms.md](forms.md), "Striking
features". `finalize_gm_character` makes neither a true form nor markings, so it writes a
row on a trait and skips a row on a marking with a warning. The waiting sheet shows the same block and the same bonuses
(`sheet_preview._appearance`, `_striking_flats`). No distinction stands for a quality: the
per-feature picks of #3739 and the ten free points of #5241 are removed.

**Colors with a shade, a pattern or an Uncanny color (#5611, ADR-5611).** A color
feature's pick is still the option id in `draft_data["form_traits"]`, and pressing a
swatch is still enough. The Customize panel adds a `DraftColoring` row for the feature:
the exact shade of the pick (`color_hex`, `shade`), the player's `description` of a color
the species does not normally have, a `pattern` and the second color's own four columns.
One row per draft and feature (`draftcoloring_one_per_feature`); `option` repeats the
pick, so a pick that has since moved is told apart from one that has not. A check
constraint keeps the second color's columns empty on a row with no pattern.

The page does no color work. Each change in the panel POSTs the feature's whole coloring
to `DraftColoringViewSet` (`/api/character-creation/draft-colorings/`, the requester's
own draft, no pagination): `{trait, base: {option, shade} | {color_hex}, pattern,
second, description}`. `coloring.set_draft_coloring` names each color through
`forms.services.coloring` against the colors the draft is allowed
(`coloring.legal_color_ids`, the species list plus the parents', #5605), moves the pick
to the option the color was named for, and answers with the row as the page draws it
(`ShownColor`: the option, its name and shade, the exact color, whether it is Uncanny and
came off the wheel, the five shades to offer, and the feature's words). A color the
character may not have is a 400 with `{"color": ["Your character cannot have that
color."]}` and changes nothing. A description is kept only for an Uncanny color and is
cleared when the color moves to another band; it is stored as one line, with no line
break and no `|`. A pick that moves resets the shade and keeps the pattern and the second
color, unless it moves to the composite option, which is no single color: the pattern is
then cleared. Both colors of a pattern must be single colors, so a pattern asked for on
a base of "Multihued" is refused; the page starts such a feature from the first listed
color. The pick and the row are written in one transaction that locks the draft, so two
saves of one draft take their turn.

`GET /api/character-creation/form-options/<species_id>/` tells the page what to draw:
each color option carries its five `shades` (each with the `label` of its button) and
`uncanny`, and each trait carries `eye`, `describe_hint`, `describe_max_length`,
`plain_pattern` and the `patterns` this draft may use, each with the
place its base and second color take. The draft API carries `colorings`.

`coloring.reconcile_colorings(draft)` runs on every draft save beside the cleanup of
colors the draft is no longer allowed: it clears a shade worked out for another pick, a
second color or pattern the draft may no longer have, and a row whose feature has no
pick. The Appearance validator (`coloring.coloring_errors`) says when the draft
holds a second color or pattern it may not have (one line, `SECOND_COLOR_GONE_LINE`, which
names no feature), and asks for the feature again ("Pick hair color:")
when the pick is the Uncanny option with no exact color: that option stands for no color,
so the page draws no swatch for it and reaches it only through the color wheel. At finalize `coloring.trait_colorings(draft)` turns the rows into
`forms.types.TraitColoring` and `sheet_writers.set_true_form_values` writes them as the
character's natural coloring; see [forms.md](forms.md), "Natural coloring". The waiting
sheet reads the same words and colors (`coloring.coloring_look`).

**Which stances a state opens (#4457, ADR-4457-A).** The Tradition Step
offers are the schooling stances. `_opener_satisfied` opens an offer when its `schooling_line.rank`
is at most `schooling_max_rank(slate_state)`: a LIVING_MASTERS Tradition opens ranks 0 to 2, a
TEACHERS_GONE one ranks 0 and 1 (its teachers were lost before anyone could finish), a SELF_TAUGHT
one none; an offer saved without its schooling line is never open. `TraditionSerializer.get_schooling`
cuts the stance rows to the same ranks, and `reconcile_offer_picks` drops a pick the state no longer
opens. Each stance row carries `training_points` and `grants_distinction_name`.

**Magical training pool (slice 2 of #4659, ADR-4659-B).** The old per-stance Magic skill floor is
gone: `0299_remove_schoolingline_magic_skill_floor` dropped the column and its check constraint
with no carry, because production held no schooling lines (dump arxii-20261025T033001Z, 0 rows):
disposition "empty in production" (ADR-0237). A stance's points come from its granted
distinction's `magic_training_points` effect.
`CharacterDraft.magic_training_pool` sums the draft's distinction effects on that target (`base`),
then adds the Tradition's flat fit bonuses from `TraditionTeachingConfig` (`gift_fit_training_bonus`
when the Tradition favors the picked Gift, `affinity_fit_training_bonus` when it favors the picked
Gift resonance's affinity), only when `base > 0`, and rounds the total down to a multiple of
`SkillPointBudget.points_per_tier`. Fit comes from `world.magic.services.teaching_fit.teaching_fit`,
given the picked resonance's `affinity` (the `Resonance.affinity` foreign key; the fit compares
`Affinity` rows, never names). A Magic skill value costs its own value in points,
the ordinary 10 per step. `required_spend` is `min(total, training_capacity(draft, max_skill_value))`:
the room the Magic skills `magic_training.training_skills(draft)` returns can still take, which is
`max_skill_value` for each and 10 less for the Path's skill (#5394, below). A Tradition that
teaches fewer affinity skills offers a shorter list and a lower required spend, and a draft can always be
finished (#5326).

**The Path's stats and skill, and the skill's start at 10 (#5394, ADR-5394).** A character's magic
check rolls her Path's stats and the Path's magic skill, so creation shows them and asks for
nothing:

- *The Path card.* `PathSerializer` (the CG one, `world/character_creation/serializers.py`) returns
  `stats` (a list of `{id, name}` from `Path.cached_stats`, in name order, empty until staff set the
  stat) and `skill` (`{id, name}` or null, from `path_magic_skill(path)`: the active skill of the
  Path's casting style). The owner ruled "The Path's stat should show on the Path card, with no
  minimum", so no number stands beside either and no stat value fails the stage. `PathViewSet`
  joins `style__skill`.
- *The start at 10.* "The Path skill starts at 10, they can raise it higher if they wish."
  `PATH_SKILL_START = 10` (`constants.py`). `draft_data["magic_skills"]` still holds only the pool
  points spent. `magic_training.magic_skill_ratings(draft)` is the one place the start and the spend
  are added: finalize writes it and the waiting sheet shows it. A draft with an empty pool finishes
  creation with the Path's skill at exactly 10.
- *The cap.* `_magic_skill_allocation_errors` refuses more points on the Path's skill than
  `max_skill_value - 10`: "<skill> starts at 10 and goes up to <max>: spend at most <room> on it".
- *A change of Path.* The draft PATCH runs `reconcile_magic_training` when `selected_path` changes,
  which trims points on the new Path's skill to what it can still take.
- *The payload.* Each row of `magic_training.skills` carries `base` (10 for the Path's skill, 0 for
  the rest) beside `value` (points spent). The rating a player reads is `base + value`.
- *No Anima Check.* `_anima_check_error`, the `AnimaCheckStep` component and the seeded copy rows
  `anima_check_heading` and `anima_check_intro` are removed. Production rows for that copy are left
  in place; nothing reads them.

**Which affinity skills a Tradition offers (#5326, ADR-5326).** Every Tradition teaches Reflection (the Primal
affinity's skill); Heroism and Villainy are offered only when staff ticked them on `Tradition.taught_skills`; a
draft with no Tradition picked is offered none of the three. The Tradition's state is never read, so a
self-taught draft is offered the same list (with a pool of zero, because a self-taught state opens no stance).
`TraditionSerializer.taught_skill_names` carries the names for the Tradition entry's one line ("Teaches
Reflection and Heroism"). The rule module is `world/magic/services/tradition_teaching.py`; see
[magic.md](magic.md), "Which Traditions teach which skills".

**Combat style (#4921, slice 5 of #4844).** A Tradition teaches the styles whose
`CombatStyle.taught_by` holds it. The Gift stage has a fighting style step after the Resonance,
listed by `GET /api/character-creation/combat-styles/?draft_id=` (`CGCombatStyleOptionViewSet`,
`CGCombatStyleOptionSerializer`: `defense_style_display`, `armor_share_tenths`, `hit_stat_name`,
`weapon_kinds`, `armor_kinds` as `GearArchetype` labels; never the style's vows, since creation
never mentions covenant vows). The pick is `CharacterDraft.selected_combat_style` (SET_NULL FK),
written as `selected_combat_style_id` on the draft PATCH, which refuses a style the draft's
Tradition does not teach. `compute_magic_errors` says "Choose a combat style" after the
resonance check when the Tradition teaches one, and skips it when it teaches none.
`world/character_creation/magic_training.py` holds the rules: `taught_styles(draft)`,
`training_skills(draft)` (the active Magic skills less every style's skill but the chosen
style's, and less every affinity skill the draft's own Tradition does not teach (#5326): the
training list, the allocation check and `required_spend` read it, while the
skills-stage no-points rule keeps `magic_category_skills()`), and
`reconcile_magic_training(draft)` (renamed from `reconcile_combat_style`), run by `select-tradition` and by the draft PATCH when the
Tradition, style or Path changes: it clears a style the Tradition does not teach, drops
`magic_skills` points on any skill the draft is no longer offered (another style's skill, or an affinity
skill the new Tradition does not teach), and trims points on the Path's skill to what it can take above
its start of 10 (#5394). Finalize (`_finalize_combat_style`, after
`provision_magic`) writes `CharacterSheet.combat_style`; the style skill's value rides
`magic_skills` through `_create_skill_values` into both skill stores. Switching style after
creation is not built (#4844 non-goal).

The player spends the pool on the Gift stage's own training step, after the Gift pick (its Gift
bonus depends on the pick). The allocation lives in `draft_data["magic_skills"]` (skill id to value).
`compute_magic_errors` ends with `_magic_skill_allocation_errors`: only active Magic skills, values
in steps of `points_per_tier` up to `max_skill_value`, never more than `total`, never less than
`required_spend`. A changed Gift, Tradition, stance or resonance changes the pool, so a stale
allocation fails the stage and the draft cannot submit; the funnel step reopens while
`allocated != required_spend`. The draft serializer returns the breakdown as `magic_training`
(`base_sources` with rank, `gift_bonus`, `affinity_bonus`, `favored_gift_name`,
`favored_affinity_name`, `total`, `required_spend`, `allocated`, `skills`). Tradition rows carry
`favored_gift_names` and `favored_affinity_names`; Gift options carry `favored` (any Tradition may
teach any Major Gift, ADR-4659-A).

Finalize: `_create_skill_values` writes `magic_skill_ratings(draft)` (CHARACTER_CREATION
provenance), replacing the floor write: each allocated Magic skill at the points spent on it, and
the Path's skill at 10 plus the points spent, which is written even with an empty pool (#5394).
No other unallocated Magic skill is written. `_skill_allocation` in `sheet_preview.py` reads the
same function, so the waiting sheet shows the ratings finalize will write. `magic_writer._glimpse` makes the `CharacterAura` row only; the shares come from the picked
resonances (#5123, "Starting aura" in magic.md): `_seed_resonances` settles the weights, applies the Glimpse
nudge and seeds each pick's lifetime. The skills stage
refuses points in a Magic skill or one of its specializations (`CharacterDraft._check_no_magic_points`,
from `validate_path_skills`), so the training pool is the only creation source of Magic skills. Full
account: [magic.md](magic.md), "Tradition training and Academy skill courses".

**The Glimpse's cards (#5292, ADR-5292):** every line of the Glimpse chapter arrives
bundled (`DistinctionOffer.save` sets it), so an answer's card is held free while the
answer is in the draft and `offers_for(draft, GLIMPSE)` lists nothing to pick. A line is
opened by an answer (`glimpse_tag`) or by a memory state (`glimpse_memory`: blacked out
or no memory, the card that marks the mystery). `world/character_creation/glimpse.py`
says which of a draft's answers count: `draft_glimpse_memory(draft)` (`draft_data
["glimpse_memory"]`, overridden by a beginning ticked `no_glimpse_memory`),
`asked_glimpse_tags(draft)` (asked in that state, one for each part) and
`draft_glimpse_story(draft)`. `_opener_satisfied` reads only those, so answers kept in the
draft from before a change of mind open nothing and are not written at finalize.
`glimpse_cards(draft)` lists the cards the Glimpse gave the draft, served as
`glimpse_cards` on `GET drafts/<id>/offers/?chapter=glimpse` for the Gift stage's panel;
the answer catalogue (`glimpse-tags/`) carries each card's `effect_line`.
`validate_draft_data` refuses a second answer in one part and an unknown memory state.
`DistinctionOffer.clean` refuses a line under an answer of a part that gives no card, a
second active line under one answer, a card under answers of two parts, a card that marks
a memory state under an answer, and a Glimpse card on any other stage.

**Reconcile-on-patch:** `CharacterDraftViewSet.perform_update` calls
`reconcile_offer_picks(draft)` after every draft save, and `select-tradition` calls it
after clearing/setting the tradition -- so a Glimpse tag pick, a Lineage answer, or a
tradition switch immediately applies whatever it opens or closes, without a separate
"recalculate" step. `world.distinctions.views`' add/swap/sync actions on
`DraftDistinctionViewSet` call it too, after writing the player's own CHOICE pick.

**Finalize entry preparation:** both `finalize_character` and `finalize_gm_character`
call `_prepare_draft_entries(draft)` once at their start (`services.py`), which runs
`reconcile_offer_picks` (a draft built directly -- a staff add, a GM draft, a test
fixture -- never PATCHed through the view, so its distinctions list could otherwise
miss what its final answers opened). The enemy's degree mark arrives the same way
(#3709): it is a bundled `DistinctionOffer` on the enemy chapter opened by the picked
degree, so the reconcile applies it like any other bundle and no second fold exists. A
legacy entry with no `offer_ids` key (a pre-#3675 pick) is left untouched by either
finalize path.

**Offers endpoint:**

- `GET /api/character-creation/drafts/{id}/offers/?chapter=<OfferChapter>` - one
  chapter's `{"offers": [...], "closed": [...]}` (`OffersResponseSerializer`).
  `offers` is `VisibleOfferSerializer` (`offer_id`, `distinction_id`, `name`,
  `distinction_name`, `distinction_description` (#5099), `player_line`, `chapter`, `arrives_as`, `opener_label`, `cost_per_rank`, `max_rank`,
  `is_locked`, `lock_reason`, `opener_key`, `first_look`, `held`, `effect_line`, #3709);
  A distinction the route closes is absent from `offers` and named nowhere in the payload
  (#4979, ADR-4979: the player chose the beginning, so there is nothing to swap and nothing
  to explain; a card another pick blocks stays, disabled, with `lock_reason` "Unavailable
  because mutually exclusive with <name>"). An unknown `chapter` value 400s. The leaf
  (`ChapterOffers`) groups by `opener_key` (one block per prompt, reason or section),
  shows the pinned lines at rest (or the first three when none is pinned), folds the
  rest under "See N more" once a block has five or more, prints a held line as held,
  and reads "Awards N" (green) or a cost (realm ink) with the `+X; -Y` line under the
  player line (#3709).

## The Actor's Sheet (#3621, ADR-0279)

Chapter 10 (Final Touches) replaced the free-text personality field. Everything on the leaf
is optional for an original character and nothing blocks finalize; a roster character
arrives with all of it written by staff through the same leaf on the GM path. Empty items
do not render on a viewed sheet.

**The Background (#5178, ADR-5178).** One box under the heading "Background", after the
enemy and before the faces' doors: the only free text about the character's history in
creation. Copy keys `finaltouches_background_heading` and
`finaltouches_background_placeholder` (the italic placeholder is the box's only
explanation; in-code fallbacks stand until staff author the rows). Saved with the stage as
`draft_data.background`, at most `BACKGROUND_MAX_LENGTH` (4000) characters; quoted on the
Review stage under "Background"; written at finalize as `Profile.background` word for
word. A second face (the Officially dead door, A second face) writes its own in its door,
"The story the world knows", to that face's own `Profile`.

**The three questions are gone (#5381, owner ruling 4, ADR-5381-H).** "What would you never do?",
"What would you protect at all costs?" and "What are you deathly afraid of?" were removed
everywhere on the server: `Profile.never_do` / `protect` / `fear` (migration 0126; no
profile held an answer), their `ProfileTextField` members, the draft keys and their
validation, the finalize write, the three keys of the sheet's `actor_sheet` block (which
keeps the enemy and the Introductions) and of the waiting sheet, the telnet `sheet`
lines, and the same three fields of a cover persona's guise sheet
(`set_persona_profile` takes concept, quote and background). The owner may bring them
back later. In their place Final Touches offers the personality cards in one grid (see
"Distinction offers" above), under the copy key `finaltouches_personality_heading`. The
grid's three group headings are `finaltouches_personality_advantages`, `_neutral` and
`_disadvantages`, the line under it that says what the two price colours mean is
`finaltouches_personality_legend_advantage` and `_legend_disadvantage`, and the two quirk
sections are headed by `finaltouches_likes_heading` and `finaltouches_struggles_heading`.
All seven are seeded in `CG_EXPLANATION_COPY` (`world/seeds/character_creation.py`) with
the words the page falls back to. The three group headings and the two legend sentences
carry the seed's `PLACEHOLDER: Apostate rewrite` mark.

**Goals.** `draft_data.goals` rows are `{title, description, points}` and the four
visibility keys (#5381); finalize numbers them from 1 in list order
(`CharacterGoal.ordinal`). A draft's goals are one list with one "Add goal" button: short
term and long term were removed on the owner's ruling of 2026-12-06, and a `horizon` key
an older draft still holds is dropped the next time the draft is saved. Every goal a draft holds becomes an
active goal, so each holds at least 1 point and the set passes `validate_goal_points`.
Goal domains are gone (see [goals.md](goals.md)).

**Likes and struggles (#5381).** `draft_data.quirks` rows are `{kind, name, description}`
(`kind` is `like` or `struggle`) and the four visibility keys (`visibility`, `is_shareable`,
`public_reach`, `secret_level`). The draft's save runs the checks play runs
(`_validate_quirks`, `clean_visibility_choice`); a draft may hold any number. Finalize
writes them in `_write_entry_visibility`, called from `_write_actor_sheet` once the
character stands in its start room: it creates the `Quirk` rows and sets each public goal's
visibility, and a rumor's `Secret` is authored there, a level 1 rumor with its gossip row
at the start room's area, as a Whispers line is. `draft_quirk_rows` and `draft_goal_rows`
are the read halves the waiting sheet shares (see [quirks.md](quirks.md)).

**The enemy a card starts the character with (#3621; asked only of a card since #5255,
ADR-5255).** The section shows only to a draft holding a card whose
`Distinction.final_touches_prompt` is `FinalTouchesPrompt.ENEMY`, set by staff on the
Distinction Builder; the leaf heads it with that card's name and reads the gate from the
draft's `final_touches_prompts`. On the server `enemies.enemy_is_open(draft)` is the gate
and `enemies.enemy_answer(draft)` the one read of `draft_data.enemy`: with no such card
held it returns nothing, so the saved enemy is not priced, opens no reason or degree offer
(`offers._context`) and is not written at finalize. `reconcile_offer_picks` repeats its
pass while the held cards keep changing (`_RECONCILE_ROUNDS`), so a pass that drops the
enemy card (its Glimpse tag unpicked) also drops the mark the enemy's degree bundled. The saved answer itself is kept and
counts again when a card asks for it. `draft_data.enemy` is `{kind, organization_id, name, power_tier,
degree, why, public_line}`. `enemy_offers(draft)` assembles what may be picked: every
visible answered GROUP question's organization and every PERSON question's figure from the
Lineage (`source: lineage`), plus the Beginning's `BeginningEnemyOffer` rows (`source:
beginning`; a group takes its reach from `OrganizationType.reach` unless the offer's
`reach_override` says it cannot reach where the character plays; a person row fixes a
power tier). `resolve_enemy(draft)` prices the pick with `enemy_price` (`ENEMY_PRICE_GROUP`
by reach, `ENEMY_PRICE_PERSON` by `EnemyPowerTier`, both by `EnemyDegree`); a pick with no
real group and no rated person is `pending` at `ENEMY_PRICE_PENDING` until staff link it in
`CharacterEnemyAdmin`, whose `save_model` recomputes the price. The purse breakdown carries
one `enemy` line with a negative cost ("Awards N CG points"). The draft API exposes
`enemy_offers` (a Lineage offer's gloss is the picked answer's name, or the person question's prompt),
`enemy_price_tables`, `enemy_degree_grants` (degree -> the Distinction(s) the degree's bundled
offer lines carry, `offers.degree_marks`, so the leaf's row says "bundles Marked"),
`enemy_reasons` (the authored `EnemyReason` list, #3709; the leaf filters it by the enemy's
kind and writes the pick as `draft_data.enemy.reason_id`, validated by `resolve_enemy` against an
active row whose `fits` matches; a Beginning's offer arrives with its `reason_id` set) and
`introductions_offered`.

Finalize (`_create_enemy`) writes `CharacterEnemy` (owner, staff and assigned-GM reading;
everyone else sees `public_line`), seeds the group's opinion through
`bump_organization_reputation` (`ENEMY_REPUTATION_SEED` by degree), carries the picked
`reason` (#3709), leaves the degree's mark to the reconcile (it is a bundled offer line on
`OfferChapter.ENEMY` opened by `enemy_degree`, never a name in code), and, for a society- or
realm-reach group whose
`Organization.society` enforces the start room's area (`enforcing_society_for`), accrues
`PersonaHeat` there (`ENEMY_HEAT_SEED` from ruined upward, pinned `ENEMY_HEAT_PIN_DAYS` at
destroy).

**Officially dead (#4396; gated by a card since #4856).** `draft_data.officially_dead` is null or `{face_name, concept,
quote, background}` (`OFFICIALLY_DEAD_KEY`, every value text,
validated by `_validate_face`, the same check `alter_ego` gets); the heading and frame are CG copy keys
`officially_dead_heading` / `officially_dead_intro`. A blank face name takes nothing. The
door opens only to a draft holding a card with a worn `scenes.DistinctionPersonaGrant`
(Presumed Dead, 5 points: the maintainer's ruling of 2026-11-01 made the card the door's
price), which raises the `officially_dead` ask in `final_touches_prompts`; a face saved by a
draft with no such card is ignored at finalize.
Finalize (`_write_officially_dead`, after the kinship bind on the player path, after the
Actor's Sheet on the GM path, only while the ask is open) mints the face as an ESTABLISHED persona through
`create_persona`, writes its guise through `set_persona_profile`, wears it through
`set_active_persona`, and marks the PRIMARY persona and the bound kin node
`believed_deceased` (`record_public_belief`). **A second face (#4856).** A hidden persona
grant (Shady Alter Ego, 5) raises `alter_ego`; `draft_data.alter_ego` has the door's shape
and `_write_alter_ego` mints the face the same way but never wears it and marks nothing
dead. The cards are not exclusive (decision 7): both held, three faces. See
[appearance_and_identity.md](appearance_and_identity.md) §"Layer 1".

**The Introductions.** `draft_data.introductions` is `{first_journal: [a1, a2, a3],
application: [a1, a2, a3], whispers: "one rumor per line"}`. Frames and questions are
world-level CG copy (`introductions_intro`, `first_journal_*`, `application_*`,
`whispers_*`; defaults in `constants.py`). The First Journal is offered only when the
draft's starting area's realm is `ARX_REALM_NAME` (`first_journal_offered`); anyone else
writes one at the Great Archive in play, a later verb. Finalize (`_write_introductions`)
assembles answered question-and-answer pairs and writes each as a public `JournalEntry`
of its `JournalKind` ("<first name>'s First Journal", `APPLICATION_TITLE`, `WHISPERS_TITLE`),
journal XP as for any entry when the character has an account; each Whispers line also
becomes a Level-1 `PLAYER_FLAVOR` Secret about the character with a `SecretGossip` row at
`WHISPERS_SEED_HEAT` at the start room's own area, climbed from there like any rumor (#4085), so
it is overhearable at a hub from day one (#1572). The sheet API's `actor_sheet` section
carries the answers, the enemy's public line (full row when privileged) and the
Introductions by kind.

**The Final Touches chapter (#4846, slice 5 of #4813).** The chapter rule of 2026-10-29:
optional prompts a card unlocks, each answerable or skippable, and the chapter does not
show to a character with nothing to tie up. Two kinds of content hang off a held card. A
**line** is a `DistinctionOffer` in `OfferChapter.FINAL_TOUCHES` whose one opener is
`unlocked_by` (an FK to the card); `_opener_satisfied` shows it while the card's id is in
`held_distinction_ids(draft)` (the draft's `distinctions` entries), `opener_key` is
`unlocked:<card id>`, `opener_label` the card's name, and `reconcile_offer_picks` drops the
pick when the card goes. `clean()` refuses a line unlocked by its own distinction. Staff
author it on the Distinction Builder or the paste's `unlocked:<card>` token. A **prompt** is
`Distinction.final_touches_prompt` (`FinalTouchesPrompt`; `crime` today), and
`final_touches_prompts(draft)` lists the prompts of the held cards once each in enum order;
`CharacterDraftSerializer.final_touches_prompts` carries it beside `crime_kinds` (the
justice list). Jailbird's crime: `draft_data.crime` is null or `{kind_id, line}`
(`CRIME_KEY`; the kind must exist, the line at most `CRIME_LINE_MAX_LENGTH` (500)
characters; `_validate_crime` is not gated on the card being held, so unpicking and
re-picking Jailbird keeps the text). Finalize (`_write_final_touches_doors`, both paths)
writes one staff-only `justice.CharacterCrimeNote` (sheet, kind, the stripped line) only
while a held card still asks the question; no `PersonaHeat`, no `DeedCrimeTag`, no Legend
row come of it (decision 6 of #4813), and no serializer carries the note. The
leaf (#4848, the frontend half of the slice) mounts the chapter under the goals and
before the enemy in `FinalTouchesStage` (the personality grid leads straight into likes,
struggles and goals, #5381 ruling 6): `ChapterOffers chapter="final_touches"` for the
lines and, per prompt in `final_touches_prompts`, its block (`crime`: a select over
`crime_kinds` and a `CRIME_LINE_MAX_LENGTH` line, saved as `draft_data.crime` in the stage's one
PATCH on leave, `null` when no kind is picked); the section is absent when nothing is unlocked.
Copy keys `finaltouches_cards_heading` / `_intro`, `finaltouches_crime_prompt` / `_line_label` /
`_help` / `_blank` (seeded, PLACEHOLDER for the maintainer's voice from the authoring plan's
Final Touches copy table).

**The grants reconciled at finalize (#4852, slice 6 of #4813).** Three sidecars in the
`DistinctionStartingGrant` shape (ADR-0010: the consumer holds the one-to-one pointing at
`Distinction`), each paid once by finalize and never by a reconcile, and each raising its
own ask at Final Touches without a staff-set prompt: `held_cards(draft)` joins them in one
query, `final_touches_cards(draft)` lists every ask as `FinalTouchesCard(distinction_id,
name, prompt, detail)` in enum order then card name (`final_touches_prompts` is the same
list's prompts once each; `CharacterDraftSerializer.final_touches_cards` carries it).
*Starting prestige*: `societies.DistinctionPrestigeGrant` (`amount`, non-zero, negative
valid by decision 3) asks `prestige_story`; `draft_data.prestige_stories` is
`{"<card id>": text}` (each at most `PRESTIGE_STORY_MAX_LENGTH`, 500, validated like the
crime, not gated on the card); `_create_distinction_modifiers_bulk` pays it through
`renown.apply_starting_prestige` (the `award_deed_prestige` seam: no Legend row, decision
6) and `_write_prestige_stories` makes the story the pick's `CharacterDistinction.notes`
when those are blank. *The membership a card opens*: `societies.DistinctionOrganizationGrant`
(`organization` nullable, `rank` nullable and that organization's) asks `organization`
only when no organization is fixed; `organization_choices(draft)` is the realm's
organizations (`society__realm` = the selected area's realm) with
`Organization.admits_player_characters`, covenants excluded, carried as
`organization_choices` only while the ask is open; `draft_data.organizations` is
`{"<card id>": organization id}`, each one of the choices; `_join_card_organizations` seats
the fixed or chosen organization through `join_organization` at the grant's rank or the
entry rank, after `_bind_vacancy`, and logs and skips an `OrganizationMembershipError` (a
vacancy already seated the same organization, a blocked pair) rather than failing the
finalize. *Capable Mentor*: `classes.DistinctionPathAspectGrant` (`value`, non-zero) shows
`path_aspect` with `detail` the name of `strongest_path_aspect(draft.selected_path)` (the
heaviest `PathAspect`, ties by aspect name); `_grant_path_aspect_bonuses` writes one
`CharacterModifier` on that Aspect's target (`ensure_aspect_target`, #4827) sourced to a
`ModifierSource(character_distinction=pick)` with no effect template, so `source_display`
reads "Distinction: Capable Mentor" and losing the card cascades it. Rolls count that row
because the card carries the grant (`ModifierSource.is_path_aspect_grant`, #5316): the same
shape without a grant on the card is an orphaned card row and counts for nothing (#909). The
Bonuses band and the waiting sheet (`sheet_preview._path_aspect_flats`) name it like a card,
and a secret card's line reaches only the owner and staff. All three run from
`_write_final_touches_doors` on both finalize paths. The paste's `+150 prestige` /
`-300 prestige` effect token makes the prestige sidecar; the other two are authored in the
plain admin. The card's `effects_summary` prices each in words ("Starts with -300
prestige", "Opens a membership in ...", "+5 to your Path's stronger Aspect"). The parent's
"starting prestige event" is not built: no prestige ledger exists and the pick's notes
already hold what the player says about a card. On the leaf (#4854, the frontend half)
each entry of `final_touches_cards` gets a block under the card's name in the chapter
section: the story as a 500-character input (`draft_data.prestige_stories`, a blank one
dropped on save), the organization as a select over `organization_choices` with "None"
first (`draft_data.organizations`, null for None), the mentor line with the Aspect from
`detail` or a generic phrase before a Path is picked; all saved in the stage's one PATCH
on leave. Copy keys `finaltouches_prestige_prompt` / `_help`,
`finaltouches_organization_prompt` / `_help` / `_none`, `finaltouches_aspect_prompt` /
`_help` / `_unknown` (seeded, PLACEHOLDER for the maintainer's voice).

*The organization tie (#4856)*: `societies.DistinctionOrganizationTie` (`org_type` nullable:
The Catspaw's gang, Cloistered's temple) raises `tie`; the ask's `choices` are
`organization_choices(draft, org_type=...)`, the realm's admitting organizations of that
kind, and `detail` the type's name. `draft_data.ties` is `{"<card id>": {"organization_id",
"kind"}}` (`TIES_KEY`; the organization one of that card's choices, the kind a `TieKind`:
`membership` or `renown`; null takes none), checked by `_validate_ties` against the live
asks. `_write_card_ties` seats `membership` through `join_organization` at the entry rank
(an `OrganizationMembershipError` logged and skipped) and writes `renown` through
`bump_organization_reputation` at `societies.types.FAVORED_FLOOR` (the Favored tier's
floor, `TIER_UNKNOWN_MAX + 1`; ruled 2026-11-01) with the `character_creation` cause,
unscaled. "A tie" beyond those two has no ruled row and is not built. Every ask's
`choices` list also fills for the `organization` ask, so the leaf has one shape to read.
On the leaf (#4861, the frontend half) the Officially dead door renders only while the
prompts include `officially_dead`; a second `IntroductionBlock`, "A second face", renders
for `alter_ego` with the same face form (`FaceForm`) and saves `draft_data.alter_ego`, null
when skipped; a `tie` ask gets a block in the chapter section, a select over the ask's
`choices` with "None" first and, once one is picked, a `ChoiceRow` over the two kinds, saved
as `draft_data.ties`. Copy keys `alter_ego_heading` / `_intro`, `finaltouches_tie_prompt` /
`_help` / `_none` / `_membership` / `_renown` (seeded, PLACEHOLDER).

**CG age rule (#3663, one place: `age_bounds`).** The ceiling is `AGE_MAX` (65),
tightened to `AGE_MAX_ETERNAL_YOUTH` (29) for an `eternal_youth` species (#2756) and,
when the chosen Beginnings' `Heritage.first_appeared_ic` is set, to the whole IC years
elapsed since that date per `get_ic_now()` (floor `AGE_MIN`, 18). The first Misbegotten
were born in 980 AS, so a Misbegotten is at most 20 at a 1000 AS launch and one year
older per IC year; an environment with no `GameClock` row applies no heritage ceiling.
`CharacterDraftSerializer.validate_age` reads the rule (species/Beginnings from the same
request when it changes them, else the instance) and names the cap that bound; the draft
payload carries read-only `age_min`/`age_max`, and `BeginningsSerializer` nests read-only
`heritage: {name, first_appeared_ic_year}` (`HeritageAnchorSerializer`). The Appearance
stage clamps to the payload and, when the year is present, adds the sentence "The first
Misbegotten were born in 980 AS." after the range; nothing else is said at the cap. Existing
characters keep their recorded age; only the CG ceiling moves.

**A changed answer leaves nothing behind that no longer fits (#5773).** After every draft
save the serializer's `update` runs `drop_unfitting_family_answers`, and when the starting
realm, the beginning or the species changed it runs `magic_training.drop_unoffered_tradition`:
a Tradition the beginning does not offer goes, with its combat style, its skills' points and
the card it carried. Nothing in the code ties a Tradition to a species, so a change of
species alone drops none. The validators check the same things, so a draft saved before the
rule existed is reported on its own stage and cannot be submitted or approved: "This
tradition is not available for the selected beginning." on Magic, "Age must be between 18 and
20 years" on Appearance.

**A submitted draft is read-only (#5773).** `CharacterDraft.is_under_review` is true while
its application is submitted or in review. Every endpoint that writes the draft, its rows or
its distinctions then answers 403 (`permissions.DraftNotUnderReview`), `finalize-gm`
included. A PATCH of `current_stage` alone passes, so the player still reads the stages, and
that save changes nothing else. The page draws each stage inside a disabled `fieldset` under
one line that says why. Un-submit, withdraw, restart and comments stay open, and the admin is
not affected.

**Finalize records where play began (#3775, ADR-0303).** Alongside `_set_heritage`
and `_set_origin_realm`, `_set_beginnings` writes a `ProfileBeginnings` row
(`source=ProfileBeginningsSource.CHARACTER_CREATION`) linking the sheet's
`true_profile` to `draft.selected_beginnings`, idempotent via `get_or_create` so a
re-run finds the existing row. The draft is deleted at the end of finalize, so this row
becomes the only record of the character's origin afterward; a later recovered memory
or past life adds a further `ProfileBeginnings` row through the Profile admin rather
than replacing this one.

**`can_create_character` eligibility gates (#3046, #3726):** staff bypass both
checks. (1) Email verification is real: it reuses
`PlayerData.can_apply_for_characters()` (allauth `EmailAddress`, primary +
verified), the same check that drives the frontend's `can_create_characters`
field, rejecting with "Verify your email address to create a character." (2)
The character cap is the slot ledger (#3996, `world.roster.services.slots`):
`settings.CHARACTER_SLOTS_BASELINE` (default 4) plus `PlayerData.extra_character_slots`,
counted over held characters, the open draft and pending roster applications; the
refusal names what to freeze, give up or finish. The trust floor that used to sit
between them is gone — nothing ever set `account.trust`. A player-made character
finalizes with `activity_requirement=NONE` and PLAYER provenance (an original
character).

**`access_level` is the whole gate on a starting area (#3726).**
`get_accessible_starting_areas` filters the queryset: active rows, minus
`STAFF_ONLY` ones for a non-staff reader. There is no per-row predicate and no
`is_accessible` flag on the serializer — an area a reader is served is one they
may pick. `Beginnings` and `OriginTemplate` are gated by `is_active` alone.

`finalize_magic_data` also creates the CG-finalize Golden Hare Academy obligation
row (#2428 Task 3, `_finalize_academy_entrance_obligation`): resolves the
"Shroudwatch Academy" `Organization` by name (seeded by
`world.seeds.character_creation.ensure_shroudwatch_academy`) and creates an
`OWED` `OrganizationObligation` when `draft.selected_tradition.name == "Unbound"`,
else a `SETTLED_BY_SPONSOR` row (`settled_at` stamped, `settled_by_token` left
`NULL` — the sponsor's Hare is lore-recorded, not minted at CG time). Defensive
logged skip if the Academy isn't seeded. See `docs/systems/societies.md`'s
Obligations section for the model/service detail.

`finalize_character`'s `_apply_character_mechanics` also stamps a level-1 primary
`CharacterClassLevel` on every finalized character (#3038,
`_stamp_default_class_level`, called right after `_create_path_history`), via
`world.classes.services.set_primary_class_level(character,
ensure_default_character_class(), 1)`. Before this, no production path ever wrote
a `CharacterClassLevel` for a player character, so `advance_class_level_via_session`
(the Ritual of the Durance) raised `AdvancementRequirementsNotMet` unconditionally
and the class term of `derive_base_max_health` was always 0.
`ensure_default_character_class` (`world/classes/services.py`) get-or-creates the
same single shared placeholder `CharacterClass` (`DEFAULT_CHARACTER_CLASS_NAME`,
"Adventurer") the #2121 seeded Durance officiants and the level-2
`ClassLevelUnlock` gate already anchor on — no class-selection UI exists yet, and
advancement only ever reads `current_level`/Path lineage, never a specific
`CharacterClass` name. The #2121 `select_initial_path` recovery seam
(`world.progression.services.advancement`, for CG-bypassing characters) stamps the
same level-1 class level when one is missing, without clobbering an existing one.

---

## The waiting sheet (#5206)

A player whose character is submitted, in review, or sent back for revisions can read the
character's sheet before staff approve it. The owner ruled on 2026-11-25 that the sheet is
built from the draft and that nothing is created before approval; creating the character at
submission, or when the draft starts, was turned down because every un-submit and revision
would have had to undo about ten changes made outside the character.

**The builder.** `world/character_creation/sheet_preview.py`'s `build_waiting_sheet(draft)`
returns the keys `CharacterSheetSerializer` returns, in the same typed sections
(`world.character_sheets.types`), as the character's owner reads their own sheet. It only
reads: it never saves the draft, creates a row, calls `reconcile_offer_picks` or calls a
writer. The keys fall in three groups. The keys filled from the draft
(`WAITING_FILLED_KEYS`) are what approval writes for a new character. The keys that are always
empty for a new character are `covenants`, `looks`, `worn`, `mentors`, `ties`,
`ties_ap_this_week` and `profile_picture`. `staff_edit` is never built, `can_edit` is false,
`id` is None, and `theming` and `plate_ink` take a new character's defaults. The waiting page
also reads keys of its own (`WaitingSheetPayload` in `types.py`): `awaiting` (the
application's state) and the Estate, Growth and Knowledge tabs' contents, `purse`, `carried`,
`xp_ledger`, `languages` and `secrets`, each shaped like the endpoint the in-game tab reads. A
row approval will create has no id yet, so the builder numbers such rows below zero. A piece
the draft does not hold yet, such as a removed card during revisions, leaves its part empty
and never raises. `draft_data["crime"]` is never read, because the crime note it becomes is
staff-only. The name is composed with `compose_fullname`, the same function the in-game
identity uses, so the family's name is said once.

**The read halves finalize now shares.** Where finalize computes a value with a function that
writes, the read half was split out beside the writer and finalize and the builder both call
it: `whisper_lines`, `planned_introductions`, `starting_locked_xp` and
`origin_story_state_for` in this app; `magic_writer.creation_affinity_base` and
`creation_seed_amounts`; and outside the app `starting_grant_for` (currency),
`item_grants_for` (items), `starting_languages` and `species_gift_grants` (species),
`creation_technique_forms` and `creation_next_signature` (magic technique forms),
`glimpse_nudged_shares` (the Glimpse's nudge on the settled self), `rounded_aura_shares`
(aura), `magic_skill_ratings` (the Magic skill ratings, with the Path's skill at 10 plus the
spend, #5394) and `magic_check_section` (`world.character_sheets.serializers`: the Path's stats
and skill as the sheet's `magic.magic_check`). `strongest_path_aspect` was already a pure
read. The waiting sheet's `magic.anima_ritual` is always null since #5394, because approval
makes no ritual; the old `_anima_ritual` preview builder is removed. The Bonuses band on the waiting sheet comes from `world.mechanics.bonuses.bonus_groups`,
fed with the draft's cards and the home's comfort and valued at the level approval gives a new
character; see `docs/systems/mechanics.md`.

**The endpoint.** `GET /api/character-creation/drafts/{id}/sheet/` (`WaitingSheetSerializer`,
the `sheet` action on `CharacterDraftViewSet`) serves the waiting sheet to the draft's own
account and to staff, and only while `waiting_sheet_application(draft)` finds an application
in one of `sheet_preview.WAITING_STATUSES` (submitted, in review, revisions requested). Anyone
else, a draft never submitted, a withdrawn draft and an approved one all get 404, so the
endpoint does not disclose that a draft exists.

**Staff edit it while they review (#6198).** While the application is in review (claimed),
the sheet carries `staff_edit` for staff: the draft's stored values under the finished sheet's
edit keys (`staff_edit.draft_staff_edit_fields`), so the page shows the same **Edit** switch as
a finished sheet (`StaffEditProvider` with a `draft`). The fields a draft holds are edited in
place: name (`draft_data.first_name`), concept, quote, description and background (their
`draft_data` keys), height, build and gender (`height_inches`, `build`, `selected_gender`). A
save calls `PATCH /api/character-creation/drafts/{id}/staff-edit/`
(`DraftStaffEditSerializer`), which accepts only those keys and writes through
`CharacterDraftSerializer(partial=True)` (`staff_edit.staff_edit_draft`), so a staff edit passes
the rules a player's save passes. The Staff edit band shows only the rows a draft holds (build
and height), and its build picker offers only the builds a draft accepts (no `?all=true`). Nothing is logged: the player sees the changed sheet when the
application comes back. `can_staff_edit_draft` is the gate; anyone else, and a draft not in
review, gets 404. The row editors and the spellbook's staff controls stay off on a waiting
sheet (`useStaffCharacterEditing`), since they write to a character that does not exist yet.

**The guard against drift.** The cost of building from the draft is upkeep: when finalize
starts writing something a new character's sheet shows, `sheet_preview.py` must mirror it.
`tests/test_waiting_sheet_parity.py` builds a full draft, takes the waiting sheet, approves
the draft through `approve_application`, takes the owner's in-game sheet, and compares the two
key by key. It fails when an in-game key is in neither the filled group nor the empty group,
so a new section cannot be forgotten. The journeys in
`src/integration_tests/test_waiting_sheet_journeys.py` cover the player from submission
through revisions, another account, staff, and the 404 states.

**The page.** `frontend/src/character-creation/WaitingSheetPage.tsx` serves
`/characters/create/sheet`. It draws the in-game plate with an "Awaiting approval" mark and
the in-game panels, handed the payload instead of a character id. The section row offers only
what a new character fills: Ties and Knowledge appear only when the payload has something for
them, and Gallery never appears. A player's page finds their own draft, since an account holds
at most one; staff open any draft with `?draft=<id>`. A 404 reads "Not found." Every draft
save, card sync and application change refreshes the page's query.

**The Review stage's night plate.** The status lines are short and name the character by
first name, by the owner's ruling of 2026-11-25 ("the brevity is stylistic"): "<name>
submitted and awaiting review.", "<name> in review.", "<name> sent back for revisions." (or
"<name> open for editing.", when no staff member has read it),
"<name> approved.", "<name> denied." and "<name> withdrawn.", the last two keeping the
draft's expiry date. The submitted line no longer reads the `review_banner_submitted` copy
key, because a staff-authored sentence cannot carry the character's name. The submitted plate
links "Review Sheet" (the waiting sheet) and then "View Application" (the thread), and the
revisions view puts "Review Sheet" beside Resubmit.

Once an application exists, the Review stage (which is what `/characters/create/application`
shows) lists its thread: the submission notes, every comment and every status change
(`ApplicationThread`, read-only for the player, who answers in "Notes for staff" when
resubmitting). On a character that was sent back, the staff message that came with the request
and any that staff added later (`sentBackNotes`) stand above every stage instead, and the list
leaves them out. The list is `DraftApplication.cached_comments`, cleared on a comment's save or
delete through `DraftApplicationComment.related_cache_fields`.

**Review shows the whole character (#5203).** Before submitting, the Review stage reads the
same payload at any point in creation through `GET /api/character-creation/drafts/{id}/review/`
(the `review` action on `CharacterDraftViewSet`, `WaitingSheetSerializer`, the draft's own
account only, 404 for anyone else). The page groups the answers by the stage that asks them
(`frontend/src/character-creation/reviewGroups.ts`): Origin, Heritage, Lineage (the surname,
the tarot card on a route with no family, and each beat of the life with its answers), Path,
Gift (tradition, gift, techniques, resonances, fighting style, magic skills, the Glimpse's
answers, the motif and the Glimpse story), Attributes & Skills (every statistic, every skill
above 0 and its specializations), Appearance (age, birthday, height, build, every feature,
the markings, the striking features and the description), Identity and Final Touches (the
enemy, the background, the likes, struggles and goals). Each group's heading and each value
opens its stage. A held card shows "Rank N" only when the card can take more than one rank
(`max_rank` on the draft's card entries, read from the card), and its arrival word only when
it came bundled or carried, never for a card the player picked. Above Submit, and above
Resubmit, one list names what is left unspent that the player could still use: CG points
(with the XP they become), career points, skill points, technique picks and goal points, each
opening the stage that spends it. A pool a stage must spend in full is not listed, since it
already stops Submit, and a blank optional answer is never listed (owner ruling 2026-12-09:
"None of these"). The submit question names the same things.

**Restarting a submitted character (#5203).** `DELETE /api/character-creation/drafts/{id}/`
runs `services.restart_draft`: a submitted, in-review or sent-back application is withdrawn
(`withdraw_draft`, which sets its expiry) before the draft is deleted. Before #5203 the
delete left the application in the staff queue, still Submitted, with no draft behind it.
The restart dialog says it withdraws the application when there is one.

**The path suggestion lines.** The Path stage's "Paths set starting skill suggestions" note
and the Skills section's opening (`path_skills_desc`) print only when the chosen path has
`PathSkillSuggestion` rows. Production holds none yet, so the lines stay hidden until staff
write suggestions, and then return by themselves.

---

## Email Notifications (#2162)

`world.character_creation.email_service.CGEmailService` sends plain-text notifications at every
review-state transition, called (best-effort, exceptions logged not raised) from the corresponding
service function:

- `handle_submission` — confirmation to the applicant + notification to staff; called from
  `submit_draft_for_review`
- `send_application_approved` — called from `approve_application`; carries the reviewer's
  comment if there is one, because approval deletes the draft and the player reaches the
  thread only through the draft (#5687)
- `send_revisions_requested` — called from `request_revisions`; carries the reviewer's comment
  (#5687)
- `send_application_denied` — called from `deny_application`; names the application page, which
  still lists the reviewer's comment because a denial keeps the draft

`CGEmailService` extends `world.roster.email_service.EmailServiceBase` (not `RosterEmailService`
itself) — `EmailServiceBase` was split out of `RosterEmailService` in the same change so sibling
domain services can reuse `_send_email`/`_get_staff_emails` without subclassing a service whose
`send_application_approved`/`send_application_denied` take a roster-specific `tenure` arg CG
applications don't have (subclassing would have meant a narrower override, an LSP violation caught
by `ty`'s `invalid-method-override`). The applicant's email comes from `DraftApplication.player_account`
(survives draft deletion); `_character_name` falls back to the draft's staged first name before
`character_name` is populated at approval.

---

## API Endpoints

**Not Yet Implemented (#5197).** The three option lists each carry a derived, read-only
`not_yet_implemented`: `GET /api/character-creation/paths/` (true when no Tradition offers a
new character a gift on the Path; `?beginning_id=` tests that Beginning's Traditions, and
never narrows the list), `GET /api/character-creation/traditions/` (true when the Tradition
offers no gift on the Path named by `?path_id=`, or on any Path when none is named), and
`GET /api/character-creation/beginnings/` (true when the Beginnings has no active
`OriginTemplate` or allows no species). A marked row is still served and still selectable. The first two read
`cg_catalog.cg_gift_offerings()` once per list; see `docs/systems/magic.md`.

### Lookup Data
- `GET /api/character-creation/starting-areas/` - Starting areas filtered by access level; `species` lists what each area's active Beginnings allow, a subspecies as its parent, with the names of the Beginnings that allow it
- `GET /api/character-creation/beginnings/` - active Beginnings, filtered by `starting_area`
- `GET /api/character-creation/species/` - Species with parent hierarchy
- `GET /api/character-creation/families/` - Playable families, filterable by `area_id`
  and `kind=` (one or more `FamilyKind` ids, #3617)
- `GET /api/character-creation/origin-templates/?beginning=X` - active Upbringings for a
  beginning; each row carries its `slots` and `claimable_kind_ids`. The questions come from
  `OriginTemplate.questions`, a `PrunedCachedProperty` (ADR-0298) returning a plain
  `list[OriginTemplateSlot]` - every consumer (this serializer, the questionnaire resolver,
  the draft validators, the finalize service, the Builder rail) reads `template.questions`
  directly, no wrapper. `CGOriginTemplateViewSet.get_queryset()` batches the whole page in one
  query via `Prefetch("slots", ..., to_attr="questions")` - sanctioned onto a genuine
  `cached_property` with explicit write-side invalidation wired
  (`OriginTemplateSlot.related_cache_fields = ["template"]`, clearing the property's cache on
  every slot save/delete), unlike the former `UpbringingQuestionsHandler` wrapper
  this replaced (#3816 Task 10). `claimable_kind_ids` is batched separately, with one flat
  query grouped in Python and passed through serializer context, rather than a per-instance
  `.claimable_kinds.all()` (ADR-0263, ADR-0279; #3617, #3673). Each
  slot (`OriginTemplateSlotSerializer`) carries `kind`, `connection_kind`, `life_stage`,
  `anchor_source`, `same_anchor_as`, `follow_up_to`, `shown_for_choice_ids`, and `groups` (the
  offered `Organization`s for a POOL/LISTED slot, batched across the whole template; empty for
  SAME_AS/SERVED_HOUSE/OWN_FAMILY, which the frontend resolves from the draft instead, #3660
  ruling D). Each choice (`OriginTemplateSlotChoiceSerializer`) carries `offers` (list of
  `DistinctionOffer` rows this answer opens, #3675, built per-request in
  `CGOriginTemplateViewSet.list()`; the draft's own `selected_origin_template`, which the
  Lineage page draws an answer's cards from, reads them in
  `CGOriginTemplateSerializer.get_slots`, both through `offers.offers_by_choice`; the draft's
  copy leaves out a card the route closes or the species already has, as `visible_offers` does);
  `reputation_seed` stays server-side, never serialized to
  the player (#3660 ruling E)
- `GET /api/character-creation/genders/` - Gender options
- `GET /api/character-creation/pronouns/` - Pronoun sets
- `GET /api/character-creation/cg-budgets/` - Active CG point budget
- `GET /api/character-creation/paths/` - Active Prospect-stage paths
- `GET /api/character-creation/traditions/?beginning_id=X` - Traditions for a beginning; each carries `schooling` rows cut to the stances its state opens, each with `training_points` and `grants_distinction_name` (#4659), plus `favored_gift_names` and `favored_affinity_names` on the Tradition
- `GET /api/character-creation/tarot-cards/` - Tarot cards for naming ritual
- `GET /api/character-creation/form-options/{species_id}/` - Form traits for a species; each
  option carries `color_hex`, the colour the page draws for a colour option (#5241)
- `GET /api/character-creation/can-create/` - Eligibility check
- `codex_entry_ids` (beginnings, traditions, paths) and `codex_entry_id` (species, gifts,
  technique options, naming ritual, and the resonances of `/api/magic/`), here and nested in a draft, hold only entries the
  reader may open through `/api/codex/` (#5689; the rule is in `codex.md`, Visibility Rules)
- `GET /api/character-creation/beginnings/{id}/perspectives/` - That beginning's
  `is_perspective=True` codex grants, ungated by codex knowledge (CG shop window,
  ADR-0224, #3281)
- `GET /api/character-creation/traditions/{id}/perspectives/` - Same shop-window read
  for a tradition's perspective grants (ADR-0224, #3281)

### Draft Management
- `GET/POST /api/character-creation/drafts/` - List/create drafts
- `GET/PATCH/DELETE /api/character-creation/drafts/{id}/` - Read/update/delete draft. The draft
  payload's `bundled_distinctions` (read-only) lists the Distinctions the visible, picked
  Upbringing answers grant (`CharacterDraft.bundled_distinctions()`, #3660); `draft_data` also
  carries `origin_anchors` (str slot id -> `Organization` id or null, a GROUP question's pick)
  and `origin_figures` (str slot id -> a person's name, at most 120 chars, a PERSON question's
  answer), validated the same shape as the existing `origin_choices`/`origin_slots`
- `GET /api/character-creation/drafts/{id}/cg-points/` - CG points breakdown
- `POST /api/character-creation/drafts/{id}/select-tradition/` - Select/clear tradition
- `POST /api/character-creation/drafts/{id}/add-to-roster/` - Staff: finalize directly to roster (STAFF provenance)
- `POST /api/character-creation/drafts/{id}/finalize-gm/` - Player-GM: finalize onto the Available roster for a table they own (GM_TABLE provenance; body `target_table`, `story_title`, optional `story_description`) (#1506). Gated by
  `require_draft_complete` (#3268), the same completeness check `finalize_character`
  applies at submit, now factored out so `add-to-roster` and `finalize-gm` share it
  instead of each re-deriving stage completion. A 400 with `{"detail": "Cannot finalize:
  incomplete stages: <label>, ..."}` means the draft isn't ready; a
  `GiftResonanceUnresolvable` from `finalize_gm_character` is caught the same way
  `add-to-roster` catches it (logged, `{"detail": "Character creation failed."}`, 400)
  rather than surfacing a 500.

### Magic (Gift/Technique Selection, #2426)
- `GET /api/character-creation/gifts/?draft_id=X` - List gifts pickable for the draft's chosen tradition + path
- `GET /api/character-creation/technique-options/?draft_id=X&gift_id=Y` - List technique options for the chosen gift: the draft's Path's list for it, less the techniques other traditions keep (`is_tradition_technique` marks the ones the draft's tradition keeps, #4555)
- `GET /api/character-creation/drafts/{id}/personalization-options/` - For each chosen
  technique, the perks/forms/prices offered in creation at the draft's gift resonance
  (#4099, `creation_personalization_options`; see `docs/systems/magic.md`'s "Technique
  personalization" section)
- Magic selections (`selected_gift_id`, `selected_technique_ids`, `gift_resonance_weights` (a list of
  `{resonance_id, weight}`: the weights spread `DriftConfig.creation_points` across the picked
  resonances, #5123; since #5231 exactly one Primal pick, the feeling that gives the character
  strength, and at most one Celestial or Abyssal pick, what she does to others, each with at least
  one point, checked by `resonance_weights_error` with "Pick the feeling that gives you strength.",
  "Pick one feeling." and "Pick one resonance for what you do to others, or none."; a draft saved
  under the old rule reads the Gift stage incomplete. A side pressed with no resonance picked for
  it is not in the list: `GiftStage` says "Pick a resonance for ..." under that side, reads the
  step unfinished and keeps the player on the stage until a card or "Neither" is picked, #5746;
  a reload still reads the saved list),
  `magic_skills` (skill id to the training points spent),
  `glimpse_story`) are stored in `draft_data` JSON via draft PATCH — see `GiftStage` (frontend)
  and `compute_magic_errors` (validation). The three Anima Check keys (`anima_check_stat_id`,
  `anima_check_skill_id`, `anima_ritual_name`) were retired in #5394
- `GET /api/character-creation/paths/` rows carry `stats` and `skill` (#5394): the stats and the
  magic skill a character on that Path rolls for a magic check, shown on the Path card
- `draft_data["technique_personalizations"]` (#4099): a dict keyed by technique id (as a
  string), one entry per technique the player chose to personalize:
  `{"<technique_id>": {"custom_name": str, "custom_description": str,
  "perk_id": int | None, "early_form_id": int | None, "price_id": int | None}}`.
  An entry for a technique not in `selected_technique_ids` is ignored by costs, validation
  and finalize, and the frontend prunes it on deselect. Parsed by
  `parse_personalization_picks`; validated by `personalization_pick_errors`
  (`compute_magic_errors`); priced by `priced_personalization_lines`; applied at finalize by
  `apply_creation_personalizations`. A `perk_id` names a `ThreadPerk` with a
  `creation_point_cost`; finalize weaves the technique thread at the perk's level and writes
  the holding at `points_spent=0` through `grant_creation_perk` (#4458; the key was
  `signature_bonus_id`, and an in-progress draft that still holds the old key loses that pick).
- The motif and its facets are not part of creation (#5204, owner rulings 2026-11-18 and
  2026-12-12). The draft keys `motif_description` and `selected_gift_facet_ids` are gone,
  with `GIFT_FACETS_KEY`, `_validate_gift_facets`, `GiftFacetsField` and
  `tie_creation_facets`. Finalize still seeds the new character's Motif with the lead
  resonance (`seed_motif_from_gift_resonance`) and ties no facets, and
  `creation_personalization_options` offers no perk that has a `required_facet`. A player
  writes the motif and ties facets on the sheet's Magic tab. Nothing leads a new character
  there yet (#5210 left the motif out by ruling).

### Application Workflow (Player)
- `POST /api/character-creation/drafts/{id}/submit/` - Submit for review
- `POST /api/character-creation/drafts/{id}/unsubmit/` - Un-submit to resume editing
- `POST /api/character-creation/drafts/{id}/resubmit/` - Resubmit after revisions
- `POST /api/character-creation/drafts/{id}/withdraw/` - Withdraw application
- `GET /api/character-creation/drafts/{id}/application/` - Get application with thread
- `GET /api/character-creation/drafts/{id}/sheet/` - The waiting sheet (#5206): the draft laid
  out as the in-game sheet, for the draft's account and staff while the application is
  submitted, in review or sent back; 404 otherwise. See "The waiting sheet" above
- `PATCH /api/character-creation/drafts/{id}/staff-edit/` - Staff change the draft from its
  waiting sheet while the application is in review (#6198); see "The waiting sheet" above
- `GET /api/character-creation/drafts/{id}/review/` - The same payload for the Review stage
  at any point in creation, for the draft's own account (#5203)
- `DELETE /api/character-creation/drafts/{id}/` - Restart: withdraws a live application, then
  deletes the draft (`restart_draft`, #5203)
- `POST /api/character-creation/drafts/{id}/application/comments/` - Add comment

### Staff Review
- `GET /api/character-creation/applications/` - List all applications (filterable by status)
- `GET /api/character-creation/applications/{id}/` - Application detail with thread and
  `draft_summary`, which names the Path, tradition, gift, techniques, stats, skills and cards as
  `build_waiting_sheet` builds them (#5746)
- `POST /api/character-creation/applications/{id}/claim/` - Claim for review
- `POST /api/character-creation/applications/{id}/approve/` - Approve; 400 with the reason in
  `detail`, which the staff page prints, while a stage is unfinished or the house the draft
  defines is still pending (#5773)
- `POST /api/character-creation/applications/{id}/request-revisions/` - Request revisions
- `POST /api/character-creation/applications/{id}/deny/` - Deny
- `POST /api/character-creation/applications/{id}/comments/` - Staff comment
- `GET /api/character-creation/applications/pending-count/` - Pending count

### Staff-Only
- `POST /api/character-creation/drafts/{id}/add-to-roster/` - Bypass review, add to roster

---

## Admin

Registered admin classes: `StartingAreaAdmin`, `BeginningsAdmin` (with `BeginningTraditionInline` and `BeginningEnemyOfferInline`, #3621), `OriginTemplateAdmin` (with `OriginTemplateSlotInline`), `OriginTemplateSlotAdmin` (with `OriginTemplateSlotChoiceInline`), `CharacterOriginSlotAdmin`, `CharacterDraftAdmin` (stage tracking and JSON draft data), `DraftApplicationAdmin` (review status with `DraftApplicationCommentInline`). CGPointBudget is not registered in admin.
`CharacterOriginSlotAdmin`'s `list_display` also carries `organization` and `figure_name`
(#3660), and `list_filter` adds `slot__kind`/`organization`.

**Upbringing Builder (#3660):** an "Open in Upbringing Builder" object tool on
`OriginTemplateAdmin`'s change form (Character Creation > Upbringings > a row) opens the whole
route on one page; see `src/web/admin/CLAUDE.md`'s "Upbringing Builder" section for the
files, URLs, gate, and credit rule.

**Distinction offer builders (#3675, #3709):** four admin surfaces author `DistinctionOffer` rows
(the Builder's row shows the prompt, reason, degree or section widget its chapter wants and a
"First look for" column of Beginnings), two plain change lists hold the openers themselves
(`EnemyReason`, `AppearanceSection`), and the Builder's "Add from a table"
(`web/admin/distinction_builder/paste.py`) lands scores of new distinctions at once, additions
only (a row whose slug exists is skipped, never updated; nothing deleted; every referenced row must
already exist; preview, then one transaction behind a digest-guarded confirm; superuser only;
a `beat:<stage>/<beat name>` token places the card as an answer on an existing Life beat, #4655):
one click from the Authoring Workbench's Builders panel and from the row each edits: the
Distinction Builder (a distinction's own fields, effects, exclusions, and every offer naming
it), the tradition slate page (the shared `TraditionStateLine`/`SchoolingLine` standard lines
and one Beginning's `BeginningTradition` slate), the Upbringing Builder's per-answer offers and
route-level `closed_distinctions` module, and a `GlimpseTag` change-form inline.
See `src/web/admin/CLAUDE.md`'s "Distinction Builder", "Tradition Slate", and "Glimpse Tag Admin
Offers" sections.

## Lineage step (#3617, #3648, #4395)

Each beginning carries one family route (`OriginTemplate`) with its CG cost and choice
of family paths (claim a staff-authored family, name a new one, or none), typed prompts
(`OriginTemplateSlot`) and costed pick-list choices (`OriginTemplateSlotChoice`)
authored underneath it. **The route comes with the beginning (#4395, ADR-4395-A):** the
Upbringing pick retired; `services.route_for_beginning` is the beginning's one active
route and `assign_route` points the draft at it when the beginning changes, or on
any save of a draft that has no route yet (the serializer's `update`), clearing what hung on the old one. Production had one route per
beginning, so no choice was lost; a beginning with none authored makes the Lineage step
report "The family paths for this beginning are not set up yet". A **general write-in**
(`applies_to` ANY, a free-text question with nothing to pick: `questionnaire
.is_general_write_in`) never shows and leaves the route payload, because creation asks no
free-form lore question; path-scoped prompts and pick-lists on every path stay. See the authoring recipes in
[family-authoring-recipes.md](family-authoring-recipes.md), ADR-0268 (family standing
uses existing organisation mechanisms), ADR-0269 (Upbringings price standing as
family influence x position), and ADR-0273 (family entry is a Vacancy).

**The family's answers follow its path (#5773).** `drop_unfitting_family_answers` is the one
rule: `set_family_path`, `clear_family_selection` and every draft save run it. It reads what
the draft holds now, so a draft that held old answers is put right by its next save, the turn
to Lineage included. A new Family Template drops the picks, the patron god, the served house
and the crew's corner that the new one does not ask for; a path other than the player's own
family drops all of these and the second parent's species; a path that draws no tarot card
drops the card. The answer to a question two templates share stays. What the player typed is
never dropped: the family's name (`new_family_name`) and the parents' names, genders and fates
wait on the draft through a change of path, template or beginning. The surname and
`_bind_invented_parents` read them only on the path that asks for them.

**Page order (#4124, #4395):** the family block (path picker when the route allows more
than one path, then the path body: the house and the parents come first), the
pick-lists asked on every path, the path's prompts, then the life grids (`LifeGrids`),
then the record.

**Kin rows retired (#5102, ADR-5102-A).** Creation once seated a twin, spouses, children
and a betrothed beside the parents (`draft_data["kin_rows"]`, #4395/#4870); the owner ruled
that a player's own family is built after creation (#5103), so the section, its validator
and finalize's seating are gone. A draft still carrying the key finalizes with the parents
alone. The kinship primitives it used (`create_person`, `record_union`, `separate_union`,
`betrothal_union_kind`) stay. **The named parents' fates (#4870):** `draft_data.line_parent_fate` and
`other_parent_fate` (`ParentFate` alive / dead / missing, blank is alive;
`_validate_parent_fates`); `_bind_invented_parents` creates a dead parent `is_deceased`
and marks a missing one `is_missing`. A claimed family's staff-authored parents are not
touched. On the leaf, a fate select sits under each named parent's gender and the kin
rows carry a fate row for every kind.

### Backgrounds: the beats of a life (#4124)

A character's background is written as **beats** across the stages of a life
(`LifeStage`: childhood, youth, before the Glimpse, at the Glimpse, since), from one
shared library (`LifeBeat`, a content model). Each beat lists Beginnings
(`LifeBeatExclusion` rows) and its `offered_to` (`BeatAudience`, #4978) says what the
list means: every Beginning except the listed ones meets the beat (the default), or only
the listed ones do, so a one-beginning beat such as the Misbegotten's "How the Tree's
children are raised" carries one row and a Beginning added later never meets it until
listed. A Beginning also misses a beat when it **strikes the stage out** (#4395:
`strikes_childhood`/`strikes_youth`/`strikes_adulthood`; the Sleeper strikes all three
and meets the Glimpse row and "what you carry" alone; a struck stage is absent, not
greyed). The Lineage leaf shows each stage as **grids** (`LifeGrids`, reading A of the
#4395 demo): a beat is a grid of its answers picked straight from the cards, each card
the offer's own label and, when that is the author's own words, the distinction under it
(`VisibleOffer.distinction_name`), at its price. Under the name a card reads the
distinction's own description (`VisibleOffer.distinction_description`, #5099), never the
offer's `player_line`: the backgrounds rows' lines only repeat the card's name. A beat is a prompt over priced distinction offers:
its answers are `DistinctionOffer` rows in `OfferChapter.BACKGROUNDS`, opened by the
beat (`DistinctionOffer.beat`, `opener_key` `beat:<id>`), every one
`OfferArrival.CHOICE` at the distinction's own price. **A beat grants nothing free**, so
an Upbringing carries no mechanical power to balance (the ADR `adr-4124`). A beat's
`selection` is one-of (the page draws the answers across; the distinctions sync refuses
a second pick on it, `offers.one_of_beat_conflicts`) or any-that-apply (drawn down).
"Neither" is a taken beat with no pick.

The draft's state lives at `draft_data["beats"]`: `{"<beat_id>": {"taken", "unknown",
"line"}}`, the whole map replaced on each PATCH (`_validate_beats`);
`GET drafts/<id>/beats/` returns the pool as the draft meets it (`offers.beats_for`,
`BeatPoolEntry`: taken, unknown, the line, the answers' offer ids, `kept`, and since
#4395 `allowance`). A beat's answers are open while it is in the pool and not unknown
(`open_beat_ids`, `_opener_satisfied`); a pick under it, a line, or the unknown mark is
what takes it (the grids never ask the player to add a beat first), and marking it
unknown drops its picks through `reconcile_offer_picks`. **The suggested life (#4865,
slice 7 of #4813; ruled 2026-10-19, net zero 2026-10-25):** a beginning's starred
first-look pins (`OfferFirstLook.preselected`, authored on the Beginning admin's
"Suggested life" inline, the pin's own admin, or the paste's leading star, `*Reavers`) are
the cards a newcomer starts with. `offers.load_default_life(draft)` takes the draft's
visible Backgrounds offers whose pin for its beginning is starred, in the grid's order
(`offers_for`, so the route's closed list and the strikes apply), one per one-of beat, as
one on an age-scaled beat (a career point, whatever age is set later, #5202), a card excluded
by one already taken left out; the draft's Backgrounds picks are replaced by those entries
(`build_distinction_entry` with the offer, the sync's shape), every other chapter's pick
kept, `reconcile_offer_picks` run, and `draft_data.life_loaded_for` stamped with the
beginning's id. `POST drafts/<id>/load-default-life/` runs it once per beginning (the stamp
guards a life the player edited or cleared; a changed beginning loads again);
`POST drafts/<id>/clear-life/` (the "Restart: Clear All Choices" door at the foot of the
Lineage stage, which asks first, #5146; "Start blank" before that) drops the Backgrounds picks and
`draft_data.beats`, keeps the stamp and the other chapters' picks. The Distinction Builder's
pin save is a diff (a kept pin keeps its flag; it used to `set()` the through rows). On the
leaf (#4867) `LifeGrids` calls the load once the beats have loaded for a beginning the stamp
does not name (`useLoadDefaultLife`; a ref stops a second call per mount) and a "Start
blank" button in its footer calls `useClearLife`; both replace the draft cache and refetch
the distinctions, beats, Backgrounds offers and CG points. **Allowance (#4395, career points since #4829, re-ruled #5202):**
`beat_allowance` is one answer on a one-of beat, any number on any-that-apply, and on a
beat whose `picks_scale_with_age` is on `age_pick_allowance(age)` career points: one at or
under `AGE_PICKS_FROM_AGE` (19), one more per `AGE_PICKS_YEARS_PER_PICK` (5) full years
lived past it, none past `AGE_PICKS_CAP_AGE` (59), so nineteen is one point, fifty seven,
fifty-nine and older nine. The age the beat reads is the oldest the draft may reach
(`offers.draft_max_age`, `age_bounds(...).maximum`: nine points, three for an
eternal-youth species), not the age typed on Appearance: careers come first and set the
age. A point buys a card on the beat or a rank on one, so the beat
counts ranks: `beat_pick_conflicts(offers, age=, ranks=)` sums the ranks the payload asks
for on such a beat (a one-of beat still counts cards) and returns `BeatConflict(name,
allowance, points)`; the sync's refusal reads "At most 9 career points on Past Careers".
`BeatPoolEntry.allowance_is_points` tells the leaf which it is. **The minimum age
(#5202):** `offers.career_minimum_age(draft)` is `AGE_MIN` for one point or none and
`youngest_age_for_points(spent)` for more (two make 24, seven make 49), the points being
the ranks held on career beats (`career_points_spent`, over `age_scaled_points_spent`).
`CharacterDraftSerializer.age_min` is the larger of that and the general floor, and
`validate_age` refuses an age under it, naming the careers and the youngest age that fits:
"Sailor at rank 4 and Soldier at rank 3 need 7 career points; the youngest age with 7 is
49. Unpick a career or a rank first." The distinctions sync calls
`raise_age_to_career_minimum(draft)` after it saves, so an age already set rises with the
careers. `career_points_unspent` on the draft is the points the chosen age holds less
those spent (zero with no age or no career beat offered); Review and its submit dialog
name them. On Appearance the age starts at `age_min` and clamps up to it. On the Lineage
leaf the "Life So Far" column prints "Minimum age N" under the stage that holds a
career-point beat. A ranked card in a career-point grid shows its ranks as pips in its top
right (`ChapterOffers` `pointsPicks`; a pip sets the rank, the pips past the points left
are dimmed; each pip is a 1.5rem press target around its dot). A press on a card with no
rank takes rank one, and on a block whose points are all spent it moves a point in one save
from the lowest-ranked pick (the first in the grid's order on a tie; a rank-one pick is
removed), so no card is greyed while a swap is possible. The section prints no pick line of its own: the beat's authored prompt says the
allowance, and a second line said it twice (#5331; the copy key `beats_pick_points` is not
read). Finalize writes the entry's
rank (`_create_distinctions`), so a rank-four career lands as rank four. Journeys:
`integration_tests/test_career_points_journeys.py`. `Beginnings.beat_mode`
has one value, `POOL`, since #4830: the one-kept mode (the Sleeper's one unexcluded beat
as the whole stage) is retired, because the Sleeper strikes every stage and shows its
`struck_stages_text` instead. **The Background (#5178, ADR-5178):** the character's
Background is one free text, `draft_data["background"]` (`BACKGROUND_KEY`), of at most
`BACKGROUND_MAX_LENGTH` (4000) characters, written in the one Background box on Final
Touches and saved with that stage. At finalize `_set_descriptive_text` writes it to
`Profile.background` word for word (stripped); a player who wrote nothing has an empty
Background. Nothing the game composes is added to it. It replaced Recent History (#4830,
`draft_data["recent_history"]`) and the paragraph each life stage ended on (#4872,
`draft_data["stage_descriptions"]`): the draft serializer refuses both keys by name
(`RETIRED_BACKGROUND_KEYS`) and drops them from a saved draft on its next save. Journeys:
`integration_tests/test_struck_life_journeys.py`,
`integration_tests/test_life_page_journeys.py`. **On the leaf:** `LifeGrids` holds no free
text about the life. When the pool is empty and the draft's beginning strikes all three
stages, the beginning's `struck_stages_text` stands where the stage rows would be (a
`.absent` paragraph; copy key `life_struck_fallback` stands in until the text is authored),
with no pick lines and no footer; an empty pool on a beginning that keeps its stages
renders nothing. Apart from an age-scaled beat's allowance,
nothing counts beats by age: the purse is the only governor.

At finalize (`_finalize_beats`) each taken beat becomes a `CharacterOriginSlot` row with
`beat` set (`slot` null; exactly one of the two), its `unknown` state and its line; the
answers are ordinary `CharacterDistinction` rows whose source is the beat. The told
background (`Profile.background`) is the player's own text from Final Touches (#5178); the
prose composed from the Upbringing answers and the beats by stage
(`assemble_origin_prose`) is read only by the Durance testament. The beats themselves are
the owner's and staff's (the sheet's private block, `character_sheets.md`). A `Secret`
may name an unknown beat (`Secret.resolves_beat`); when the subject learns it the beat
is no longer unknown. Age is experience through beats, not banked stat points:
`CharacterSheet.maturation_floor` is the creation age and milestones at or below it never
bank (`progression/services/maturation.py`); an eternal-youth species prices its long
life through `Species.cg_point_cost` on the purse's species line.

**The life page, backend (#4872, slice 9 of #4813).** What the accordion needs under it
(demo https://claude.ai/artifact/D7gFL3Cm8wL52jK94SAj28; the leaf is the next slice).
*Grouped answers:* `DistinctionOffer.group` is the heading a beat's answer sits under
("Treatment"), serialized as `VisibleOffer.group`; the paste's beat token takes it as a third
segment, `beat:<stage>/<beat name>/<group>`. *The life by stage:* `assemble_origin_prose`
prints each stage's known beats under the stage's name; a stage every one of whose beat
rows is unknown reads "<Stage>: unknown" (the leaf marks Unknown per stage by setting
every beat in it). The paragraph a stage once ended on (`draft_data.stage_descriptions`,
a `CharacterOriginSlot` row with `life_stage` set) was removed by #5178; migrations 0450
and 0451 delete those rows and drop the column. *A secret with a cover:* the beat's
state at `draft_data.beats[<beat_id>]` also carries `secret_offer_ids` (the picks on the
beat marked secret), `cover_offer_id` (the same row's answer shown in the secret's place;
null means Unremarkable, the row's no-cost card) and `figures` (offer id to the figure's
name, `FIGURE_NAME_MAX_LENGTH` 60), all shape-checked by `_validate_beat_marks` and read by
`offers.beat_marks`. At finalize a pick whose offer is marked secret is minted a Secret
(`_mint_distinction_secrets`, the `secret_by_default` path); the cover becomes a
`CharacterDistinction` with `is_cover` on (`_write_cover_stories`: rank 1, no modifiers, no
price, no sidecar grant), written only when the beat has a secret pick the draft holds, the
cover is one of the beat's own answers, is not itself picked and the card is not already
held. A stranger's sheet lists the cover like any held card and not the secret; the owner
and staff see `DistinctionEntry.is_cover`. *A figure's name:* `Distinction.asks_figure_name`
(paste effect token `figure`; `VisibleOffer.asks_figure_name`) marks a person card; the name
in `figures` lands in the pick's `notes` (`_name_figures`) and, for a card that grants an NPC
asset, names the asset through the `asset_names` seam lineage person questions use.
*Magnitudes and terms:* `VisibleOffer.effects` lists each effect as `{target, label, value,
immune}` (`offers.effect_terms`; `effect_line` is unchanged for the list layouts) and the
offers response carries `terms`, one `{name, label, definition}` per modifier target the
effects name (`offers.terms_for`): `Trait.description` for a target bound to a trait,
`Aspect.description` for one bound to an aspect, else `ModifierTarget.description`, read in one
query. *The first name first:* `get_origin_errors` asks for `draft_data.first_name` and
`get_identity_errors` no longer does (ruled 2026-10-19). Journeys:
`integration_tests/test_life_page_journeys.py`.

**The life page, leaf (#4874, slice 9 of #4813; demo-fidelity reviewed against the
accordion demo).** `LifeGrids` is the life in folds: one `.stage-acc` per stage the
beginning offers, and inside it one `.sec` per beat. Every stage and every section is open
on arrival and each fold opens and closes by itself (#5160, owner ruling 2026-11-16:
"everything should start as expanded"; the demo's one-open-at-a-time accordion is gone).
A folded stage reads its heading and "N of M" (copy `life_stage_progress`) or Unknown; a
folded section reads its answers with their signed points or the beat's prompt in plain
text with `{name}` read from `draft_data.first_name`; an open section with nothing picked
prints the prompt in its body only. A section has no Next of its own (#5201, owner ruling
2026-11-18): the fold arrow at its heading closes it, and the page's Next is the only
Next. Fold state is local: the sets of folded stages and folded
beats, both empty on arrival, never saved. Every section's grid
ends on an **Amnesiac** card (#5102, ADR-5102-B; `ChapterOffers`' `trailing` slot): no
cost and not a distinction, named by copy `life_amnesiac_name` and read by
`life_amnesiac_text` (default: the line Dan wrote for the stage-wide Unknown mark it
replaced). Picking it sets that beat's `unknown`, which drops its picks and closes its
other cards; picking it again clears it. A stage every one of whose beats is unknown reads
Unknown and still lists its sections. A one-of row says no "pick one". Each section's grid is `ChapterOffers`
(`layout="grid"`) with the leaf's new props: `groupBy` (`.group-h` headings "Group
(count)", the ungrouped last), `pricing="signed"` (a bare `−N` or `+N` in the card's
bottom-left corner, nothing on a free card), `terms` (the mechanics line built from
`offer.effects`, each term a `.term` whose click opens one `.popover` through a portal with
its definition from the response's `terms`), `interceptPick` and `coverOfferId` (the cover
flow), `secretOfferIds` with `wordSecret`/`wordCover` (the labels on the cards). Under the
grid one `entry-mark secret-mark` per pick ("Secret: {card}", `secret_offer_ids`); on a
one-of row a secret pick opens the Cover story box (`.cover-box`, copy `life_cover_label`,
`life_cover_help`, the demo's words) and the row's no-cost card stands as the cover, drawn
dashed, until the next click on another card sets it (`cover_offer_id`); clicking the real
pick again drops the secret and the cover; on an any row the cover is a select with "Nothing
shown" first. A picked card with `asks_figure_name` shows a name input (copy
`life_figure_label`, `FIGURE_NAME_MAX_LENGTH`) saved into the beat's `figures`. A stage
ends on its last section: the Background Notes box (#5160) was removed by #5178, and the
copy keys `life_stage_notes_label`, `life_stage_notes_placeholder` and
`life_stage_description_label` are not read.
The per-beat line input is gone from the leaf (the model field stays for the sheet). The
life block is `.leafwrap`: the life as a size container (the grids two across, three at
46rem, four at 64rem, five at 82rem, six at 100rem by container query; prose at 68ch).
Lineage's right-hand panel is the one every stage shows (#5148, owner ruling 2026-11-16:
"It should appear identical to the other stages, and then just have the choices under
it"): `LineageStage` passes `ChapterLeaf` the same `RecordRail` as Heritage (Origin,
Beginnings, Species, Gender, "CG points: N of M spent", the stage line), and `LifeGrids`
renders the life's choices (`section.ledger`, headed with the life's own heading) into the
slot `ChapterLeaf` keeps at the foot of that panel for a `railSlot` leaf, through
`useChapterRail()`. The list is every pick under its life stage with a signed price,
"(secret)" and "(rank N)", or "Nothing chosen yet."; it prints no totals (the ledger box
with Starting and Remaining lines is gone). The points line and the list both read
`useShownPicks`, so they move with a card click before the save answers (#5141). From
74rem of window the panel stands at the right edge of the spread beside the whole stage
and follows the scroll at any window height; under 74rem it stands under the stage, as on
every other stage.
A trait on a card's mechanics line shows its definition while the pointer or the keyboard
focus is on it, and a click or tap pins it open (#5148); a trait whose description is
blank prints as plain text with no underline. The definition box is rendered through a
portal to `<body>`, so its rules in `cg.css` are written `.interview.popover` (both classes
on the one element): as `.interview .popover` none of them applied, and from #4874 to
#5148 the box was a blank page-high sheet in the wrong place.
"View in Codex" in the codex overlay (`codex/components/CodexModal.tsx`, opened only from
character creation) opens the entry in a new tab and leaves the overlay open (#5148).
The life ends on its last stage (#5201): the count line and the paragraph of the picks
that stood under it are removed, and so is the `LineageRecord` box under the life; the
selections panel lists the picks and the points. On a route with no family the tarot deck
is folded behind "Choose a card" (`TarotNamingRitual`), so only the surname, the draw and
the orientation switch stand above the life. The "CG points" row of the selections panel
carries a hover saying what becomes of unspent points, on the nine stages that show the
panel (Review has none and says it in its own sentence), at the active budget's rate or 2
when no budget row exists (`folio/pointsHint.ts`). The first name is asked on the
Origin leaf (`OriginStage`, a `Field` saved on blur, listed first in the rail; copy
`origin_first_name_label`/`origin_first_name_hint`) and `IdentityStage` shows the name as a
line (`identity_name_missing` when none). Copy keys carry in-code fallbacks; the demo's
own words are Dan's. Component tests: `LifeGrids.test.tsx`, `OriginStage.test.tsx`,
`IdentityStage.test.tsx`.

**Name path:** pick a Family Template (`draft.resolve_family_template()`; the sole
offered template, else `draft_data.family_template_id`), name the family (checked
against `HouseTemplate.name_pattern`, a full-match regex; a malformed pattern is a
staff authoring bug and surfaces as a soft "tell staff" error, never an uncaught
`re.error`), answer the template's charter questions (`draft_data.family_facet_picks`,
fenced by `houses.creator._validate_facet_picks`), and optionally declare a served
house from `family_template.served_house_choices`.

**Claim path:** an established family is joined only through a seat staff opened
(#5130, ADR-5130): a named open seat (an appable `Kinsperson`), one of a counted pool of
openings (`KinSlotPool`), or the kin Vacancy that supplies either. Claiming a staff family
with an open kin Vacancy requires taking one (`_get_vacancy_errors`); otherwise the draft
needs `claimed_kin_slot` or `claimed_kin_pool` of that family (`_get_seat_errors`: "Choose
your place in the family", or "That place belongs to a family you are not joining" for
another family's seat), and a changed family drops the old one's seat. There is no card
for joining without a seat. A family with no open seat and no opening is not offered:
`FamilySerializer.has_open_seat` (batched for the list by
`roster.services.kinship.open_seat_family_ids`) and `FamilyPathSection` lists only
families that have one, plus the family the draft already holds so its error has
something to stand beside. A house is offered on the Pick a Family screen below, and
`FamilySerializer.available_characters` says how many characters it can still seat. The seat cards (`KinSlotPicker`, headed like the Vacancy
picker with copy `vacancy_heading`) read `GET /api/roster/families/<id>/slots/`, whose
seats each carry `head_relation`, what the seat is to whoever holds the house's top title
(`houses.services.head_of_family`, `kinship.relations_to`, public record only), beside
the response's `head_name`: a card reads "Head of house" or "Child of <head>" and so on;
where the two are kin and the walk has no closer word than that (a shared ancestor on the
public record past cousin, or both born to the family's name with no parents on record)
it reads "Kin of <head>" (`KIN_AT_A_REMOVE`, `kinship._kin_at_a_remove`); every seat is
labelled from one read of the house's kin (`kinship.load_kin_record`), never one walk a seat,
then the seat's description when staff wrote one. "(name set)" is gone; a named seat whose
name the player may change shows it with an asterisk. No parents are asked for on the
claim path, and `_bind_invented_parents` skips it: a seat's parents are the ones staff
wrote, and a player who wants their own picks "A new family". Whether a picked seat is
still open, and not held by another live application, is the Lineage stage's question while
the application is written (`holds.lost_pick_errors`, see "Picks are held for their
application" below), and finalize keeps its own check as the last guard. The Service panel (a retainer
Vacancy) is available on any resolved path except when a kin Vacancy is already chosen.
A click on a seat or a Vacancy shows at once: `useUpdateDraft`'s optimistic merge carries
the `<field>_id` a PATCH writes across to the `<field>` the draft reads.

**Pick a Family (#6163).** On the claim path the houses are one screen,
`components/lineage/HousesOverview.tsx`, mounted by `almanach/definer/DefinerAlmanach.tsx` as
the house builder's first step whenever the Upbringing's family template has no
`claimable_kind_ids` at all or at least one house family exists, and the draft has no `family`.
It replaced the "Houses" card grid and the builder's own land picker (`SeatPicker`, removed).
The screen draws the player's realm from its top land down, read from the ladder the builder
already loads (`GET /api/almanach/realms/<id>/ladder/?for=founder`): a realm with one top land
draws it on top and its vassals in columns, and a click on a card opens the lands under it. A
card names its land and its house, then "Characters: N available" when the house can seat a
character (`FamilySerializer.available_characters`, joined to the card by the ladder row's
`family_id`) and "Vassal Houses: N available" for the lands under it the player may take. A land
with no house reads "Available" when the player may take it (`canClaim` in
`almanach/definer/steps.ts`: an unclaimed, claimable land that is the top of its own chain,
within the Upbringing's `max_claim_tier`, with a house template that fits) and "No house yet"
when not. A
land's unnamed baronies with no house are one card. A house that has a character and no land on
the ladder is a plain row under the cards. A name is a link when it has text: resting on it
shows the short line, a click shows the long text in a box under the cards, with a link to the
house's page (`/families/<id>`) for a house. The short line is the land's `land_line` or the
family's `description`, and the long text is `land_text` or the family's `house_description`. A
text that is empty or starts with "PLACEHOLDER" is treated as absent (`core.text.authored_text_or_blank`
on the server, and the page does the same for the family's `description`), so its name is plain.
The picked card's lands up to the top are listed in the panel under the cards, with one button.
"Join House X" saves `family_id` and the page shows the house's family tree
(`kinship/components/KinTreeGraph`, from `GET /api/roster/families/<id>/tree/`) above the place
cards, with a "Pick a Family" button that clears `family` and returns (#6142). "Customize" saves
`family_id: null` and `claimed_title_id` (the hold, #6162) and opens the builder at naming the
house; for the barony card it takes the first unnamed barony the player may take. Both open the
view they lead to at its top. Families that are not houses keep their list, which is hidden
while a house is joined. The paragraph above the cards is the `family_overview_intro` copy row
and is drawn only when staff have written it; the Required content page flags it while it is
missing (`pick-a-family-paragraph`). A player who has already filed a
house sees that house's name on the way back to it (#5773). `HouseDefiningPanel` (the pre-Plan-B, title-only version)
is retired; the rest of the definer journey (write the
house's charter/kin/lands/estate, submit) is documented in
[houses.md](houses.md)'s "Definer mode" section. The Upbringing's own
`max_claim_tier` (`OriginTemplate`, `houses.creator.permitted_tier_rank`) caps how
high a seat this Upbringing may reach — see that doc and the societies glossary's
Claim Tier entry.

**Vacancies:** `GET /api/character-creation/vacancies/?draft=<id>[&organization=<id>]`
returns the open, reachable, per-draft-priced `Vacancy` rows (bare list) via
`vacancy_services.reachable_vacancies`, which also leaves out an opening another live
application holds (#6162). Validation re-checks an already-selected Vacancy with
`require_open=False`, so the reachability test does not drop a Vacancy that closed, and
`holds.lost_pick_errors` reports that Vacancy's loss with "That opening has been filled."
(or the seat line, when the slot or pool behind it is gone). At approval `take_vacancy`
is the last guard: a Vacancy filled after the stage read it degrades through
`VacancyExhaustedError`.
Pricing adds `vacancy.cost_for(<the Vacancy's family's influence>)` (ADR-0269
extended to a second consumer).

**Finalize order:** `_materialize_named_family` (name path) before the character is
named, then `_bind_vacancy` (takes the Vacancy, claims/mints its kin link, joins the
org) before `_bind_kinship_node`, so a kin Vacancy's node exists when the self-serve
kinship fallback looks. `finalize_gm_character` mirrors both calls for GM drafts.

**A creation or approval that fails leaves nothing behind.** A rollback restores the tables,
not the copies in memory or a room's contents. The new character and each new door are taken
out with `forget_objects` (`world.apartments.services`). The rows that were there before are
put back by `claimed_rows.keep_claimed_rows`: the draft, the opening, the chosen place or
pool of places with its parents, the crew corner, and the titles, areas and domains of a house
of the player's own. A new write to such a row is added there. A game master's character is
made in no room, so there only the rows matter.

### Picks are held for their application (#6162, ADR-6162)

A **pick** is one of four columns on `CharacterDraft`: `claimed_kin_slot` (a named slot),
`claimed_kin_pool` (a place in a `KinSlotPool`), `selected_vacancy` (a counted house opening)
and `claimed_title` (the land picked in the house builder, recorded at the pick; filing the
house in `submit_house_claim` writes it again in the same transaction). Another player is not
offered a pick a live application holds. There is no "Reserved" marker: the pick is absent
and counts read lower, and nothing names who holds it. `world/character_creation/holds.py`
is the one place the rule lives.

**When a hold is live** (`holds.live_drafts()`): the application is not approved, denied or
withdrawn (no `DraftApplication` at all counts as not ended), and one of these is true. Its
account is staff, so a staff hold never ends by time. Staff have it (status submitted or in
review), so the week does not run. Its `last_active_on` is within `HOLD_IDLE_DAYS` (7) days.
The week keeps running while revisions are requested, because the next step is the player's.
A denied or withdrawn application frees its pick, a land included: the second-filing test in
`creator._validate_claim` asks the hold set, so a `HouseClaim` of an ended application no
longer blocks its land.

**What is held.** A named slot is held outright. A pool is held one place per application,
so it closes to others once the live applications that picked it reach `count_remaining`;
a counted `Vacancy` works the same, and a Vacancy with no count (a standing opening) is never
held. A pick made through a Vacancy also holds the slot (`vacancy.kin_node`) or pool place
(`vacancy.kin_pool`) behind it. A land holds the title and everything `claim_grants` gives it,
except a barony another live application picked directly, which stays with that application
(`claim_grants(title, withheld=...)`, see [houses.md](houses.md)). A land counts only while
its house is in use, which is while the draft has no family joined
(`CharacterDraft.house_claim_in_use` has the same rule). A player who files a house and then
joins a family stops holding the land, and holds it again on leaving the family if nobody
took it. `reject_house_claim` clears the draft's `claimed_title`, so a house staff refused
frees its land while the application stays live.

**Who is refused, and with which line.** The draft serializer's `_refuse_held_picks`, run from
`validate`, refuses a pick being changed to a new value that another live application holds
or that is plainly gone (a slot closed or already sheeted, a pool with no place left, a
Vacancy not open, a land with a house or no longer in `claimable_titles`). An unchanged pick
is not asked again. `claimed_title_id` also passes through `validate_claim_fits_draft` with
no template, so realm and rank are asked at the pick and the kind of family waits for the
filing. The lines are the ones the game already used, kept as constants beside their first
use: `POSITION_CLAIMED_MESSAGE` ("That position was already claimed.", for a slot or a
pool, `kinship.py`), `OPENING_FILLED_MESSAGE` ("That opening has been filled.",
`vacancy_services.py`) and `HOUSE_BEING_DEFINED_MESSAGE` ("Another application is defining
that house.", `creator.py`). Setting a `family` clears `claimed_title` unless the draft has a
filed `HouseClaim`. Leaving the Upbringing or the family path does the same
(`services.let_go_of_unfiled_land`, called by `clear_family_selection` and `set_family_path`):
a route with no house builder has no control to drop the land from. The house builder opens
at the lands when the browser's copy of the house names a land that is not the draft's
`claimed_title`, so the page never shows a land the server does not hold.

**A lost pick.** When two live applications share a pick, the older (`created_at`, then
`pk`) keeps it and the other has lost it. Two ways reach this: a player returns after a week
and another player took the pick, or two applications held it on the day the columns were
added. Approval marks the application approved before it finalizes the character, so
`held_by_others` still counts a draft whose application is approved as the keeper of what
it held, and staff can approve the older of two. The `filed_houses_hold_their_land` migration copies the land of every
pending or approved `HouseClaim` filed before the columns existed onto its draft. "Lost" is computed on every read and never stored, and the pick column is never
cleared by the system. `get_lineage_errors` appends `holds.lost_pick_errors(draft)`, so a lost
pick shows as a Lineage stage error and blocks submit and resubmit like any other.
`record_activity` writes nothing while the draft has a lost pick, so a returning draft stays
not live, and keeps reading the loss, until its player picks something else.

**Where activity is recorded.** `CharacterDraftViewSet.initial()` calls `record_activity` for
the requesting account's draft on every request, and `perform_update` calls it once more after
a save, since that save may be the new pick. Staff reach applications through
`DraftApplicationViewSet`, which records nothing, so a staff save never keeps a player's
hold alive. `updated_at` cannot serve, because several saves skip it and a staff save refreshes it.

**Reads that decide "open".** Each takes `held: HeldPicks | None = None`, and `None` keeps the
no-viewer behavior (admin content checks, finalize): `kinship.open_slots_for`,
`kinship.open_seat_family_ids`, `FamilyFilterSet.filter_has_open_kin_slots` (which calls
`open_seat_family_ids`), `KinSlotPoolSerializer.count_remaining` (read through serializer
context `held`), `vacancy_services.reachable_vacancies`, `creator.claimable_titles` and the
definer cut of `almanach_reads.ladder_for_realm`. The Almanach's staff-only house, family and
person pages are unchanged and still show every appable seat.

**`holds.py` and `HeldPicks`.**

- `HOLD_IDLE_DAYS = 7`.
- `live_drafts() -> QuerySet[CharacterDraft]`: the live rule above, as one queryset.
- `held_by_others(draft: CharacterDraft | None) -> HeldPicks`: the picks of live applications
  other than `draft`, with the older-keeps-it rule applied. `None` is a viewer with no
  application, and every live pick is held. One query reads the live applications' pick
  columns, and `claim_grants` runs once per directly held land.
- `unavailable_picks(held, *, claimed_kin_slot=None, claimed_kin_pool=None,
  selected_vacancy=None, claimed_title=None) -> dict[str, str]`: the line for each given pick
  that is held or plainly gone, keyed by column name. The serializer and the Lineage stage both
  read it.
- `lost_pick_errors(draft: CharacterDraft) -> list[str]`: the distinct lines for the draft's lost picks.
- `record_activity(draft: CharacterDraft) -> None`: sets `last_active_on` to today and saves it,
  at most once a day, and not while a pick is lost.
- `draft_for_account(account) -> CharacterDraft | None`: the viewer's one application, for reads
  that only have a request.
- `held_against(account) -> HeldPicks`: `held_by_others` for that account's application, the one
  call a view makes.
- `HeldPicks` (`types.py`, frozen): `slot_ids`, `pool_counts`, `pool_behind`, `vacancy_counts`,
  `vacancy_behind`, `title_ids` (every held land, grants included) and `direct_title_ids`
  (lands picked themselves). `pool_room(pool) -> int` is the places left in a pool and
  `vacancy_open(vacancy) -> bool` says whether an opening has a place left. The `*_behind`
  counts are younger applications beside the viewer's own place, which they take only while it
  is still there.

### Question kinds and connections (#3660)

An Upbringing prompt (`OriginTemplateSlot`) is one of four `QuestionKind`s: **Write an
answer** (`text`, a write-in), **Pick one answer** (`pick`, a priced pick-list, both
already on the app before #3660), **Pick a group** (`group`, ties the answer to a real
`societies.Organization`), and **Name a person** (`person`, a free-text figure,
optionally scoped inside a group question). All four kinds, and every rule below, are
evaluated in exactly one place: `world/character_creation/questionnaire.py`, read by
`models.py` (`visible_origin_slot_ids`, `calculate_upbringing_cost`,
`bundled_distinctions`), `validators.py` (`get_lineage_errors`), `serializers.py`
(the read API), and `services.py` (finalize), so the four never drift apart (#3660
controller ruling A).

**Group sources (`AnchorSource`, on a `group` question):** "Every group of a type in a
realm" (`pool`, filtered by `anchor_org_type`/`anchor_society`, `exclude_covert`),
"Groups I name" (`listed`, `anchor_orgs`), "The same group as an earlier question"
(`same_as`, `same_anchor_as`; still needs its own `origin_anchors` entry, since the
frontend auto-fills it, as a SAME_AS question only ever offers the one group), "The
house the character's family served" (`served_house`) and "The character's own
family" (`own_family`): the last two need no `origin_anchors` entry at all, since
`questionnaire.anchor_for` derives the group fresh from the draft every time. The
frontend has no way to derive either on its own (no house-org id for a claimed
family, no served-house lookup without the offering Family Template), so
`CharacterDraftSerializer.derived_anchors` (backed by `questionnaire.derived_anchors`)
hands back what each such question resolved to, keyed by slot id, or `null` when it
has nothing to resolve to yet (a claimable family with no house org, or no served
house picked): the answered-ness check on both sides then agrees (#3660 fix round 2,
controller ruling L).

**Show-when rules (`is_shown`):** a prompt shows when its `applies_to` matches the
resolved family path (or is `any`), AND (it has no `follow_up_to`, OR its `follow_up_to`
target is itself shown and answered AND, when the prompt's `shown_for_choices` is
non-empty, the target's picked answer is one of them). A hidden prompt's stored answer
is ignored everywhere (pricing, validation, finalize persistence): the same rule the
family-path switch has followed since #3617.

**Answers with a grant and a seed:** any pick-list or group answer may open a Lineage
`DistinctionOffer` (#3675; bundled at no extra cost, never adding to the choice's own
`cost_for` -- authored as its own row, not a field on the choice) and, on a `group`
question only, an `OriginTemplateSlotChoice` may set `reputation_seed` (-1000 to 1000;
seeds `OrganizationReputation` toward the resolved anchor via
`societies.renown.bump_organization_reputation` at finalize).

**Family standing (#4060 slice 4).** Any answer may set `family_standing` (0-100, 50
neutral; blank says nothing): how the family the player *names* starts out. Finalize
reads the first visible picked answer that carries one (`questionnaire.picked_family_standing`)
and hands it to `build_family_org` as `standing`, with the **home domain**
(`services._home_domain`: the first owned Domain up the starting room's area chain, else the
realm's capital city's Domain): the Family Template's `holdings` are materialized there
unsited, owned by the new family's organization (`DomainHolding.owner_org`, so the Lord
Mayor levies them like anyone else) at that standing. A noble claim's seat prosperity is set
the same way from `claim.draft` (`creator.materialize_house_claim`). Established families
show `standing` on the CG family list (`FamilySerializer`, batched by
`standings_for_families`: the family's domains' mean prosperity, else its businesses' mean
standing, else null), rendered as a bare bar on the family card. Authored in the Upbringing
builder's answers table ("New family starts at").

**A crew (#4061 slice 3).** A Family Template with `founds_a_crew` names a crew that claims
an authored `CrewSlot`, a corner under a gang: the template payload lists the open slots in
its realm (`crew_slots`), the Lineage page offers them as "Corner" (`crew_slot_heading`
copy key), the draft stores `crew_slot_id`, `_get_named_path_errors` requires one, and
finalize's `build_family_org(crew_slot=)` claims it (Turf on the rooms, fealty to the slot's
gang; the template's liege and served house do not apply). See societies.md.

**Plain word to code word (the Upbringing Builder's labels):**

| Builder label | Code name |
|---|---|
| Question | `prompt` |
| Kind of question | `kind` |
| Pick a group | `QuestionKind.GROUP` |
| Which groups can be picked | `anchor_source` |
| Groups | `anchor_orgs` |
| What the tie was | `connection_kind` |
| When | `life_stage` |
| Same group as / belongs to | `same_anchor_as` |
| Shown after | `follow_up_to` |
| Only for these answers | `shown_for_choices` |
| Name a person | `QuestionKind.PERSON` / `figure_name` |
| Group's opinion | `reputation_seed` |

**Finalize order (`_finalize_origin_slots`, `_create_distinctions`,
`_seed_connection_reputation`):** every visible answered prompt is upserted via
`set_origin_slot` (the rows `assemble_origin_prose` reads; `Profile.background` is the
player's own text since #5178). Bundled Distinctions no longer
have their own finalize hook (#3675); `reconcile_offer_picks` already folds every
visible answer's bundled `DistinctionOffer` into `draft.draft_data["distinctions"]`
at cost 0 whenever a Lineage answer changes, so `_create_distinctions`'s ordinary
bulk-create/`_create_distinction_modifiers_bulk`/Secret-relocation path covers both a
hand-picked Distinction and a bundled one. `_connection_asset_names` (`services.py`)
is the one piece still specific to connections: for each bundled entry whose offer's
`origin_choice.slot` is a group question with a `person` question anchored to it, it
resolves the named figure and passes `{distinction_id: name}` into
`_create_distinction_modifiers_bulk`'s `asset_names`, which
`world.assets.services.reconcile_distinction_asset_grants` uses to name the granted
Distinction's spawned `NPCAsset` instead of the staff-authored placeholder. Then each
picked group answer's non-zero `reputation_seed` bumps that anchor's
`OrganizationReputation`. `world.character_creation.questionnaire.bundled_distinctions`
is a separate live-computed read over the same `DistinctionOffer` rows (not
`draft.draft_data`); `validators.get_distinctions_errors` diffs it against
`draft.draft_data["distinctions"]`'s picked ids to block a player from also
hand-picking an already-bundled Distinction. `character_sheets.types.OriginSlotEntry`
is the sheet read's shape for one answered slot (`kind`, `connection_kind`,
`life_stage`, `organization_id`/`organization_name`, `figure_name`: blanked for a
non-owner, non-staff viewer).

See ADR-0277 for why this landed as an authored questionnaire rather than a
generalised single-anchor/single-mentor model, and Recipes 13-15 in
[family-authoring-recipes.md](family-authoring-recipes.md) for the authoring walkthrough.

## Seeded content + Game Setup hub

The `"character_creation"` cluster (`seed_character_creation_dev()`) seeds the CG *config* a fresh DB needs to run `finalize_character` — never authored content:

```python
from world.seeds.character_creation import seed_character_creation_dev
# also runs as part of seed_dev_database() (the "Load sane defaults" Big Button)
seed_character_creation_dev()  # idempotent: get_or_create, never overwrites edits
```

**`Species`, `Gender`, `HeightBand`/`Build`, `FormTrait`/`FormTraitOption`/`SpeciesFormTrait`, `Distinction`/`DistinctionCategory`/`DistinctionEffect`, and `CGExplanation` are all `CONTENT_MODELS`, content-repo-owned (#2698, ADR-0168).** Each is looked up via `world.seeds.sample_content.authored_or_sample()` and invented only when `SEED_SAMPLE_CONTENT` (`ARXII_SEED_SAMPLE_CONTENT`, default off) is on: a maintainer clone with a real content repo gets nothing from this seeder for these models; a contentless third-party clone gets a sample "Human"/"Khati" `Species`, the three `Gender` rows (Male, Female, Non-Binary; no "Unspecified" since #4022), an `average` `HeightBand` and `Build` (looked up by that name first, so an authored Average is never doubled), the appearance `FormTrait`/`FormTraitOption`/`SpeciesFormTrait` set, and the seeded `Distinction`s below. `_seed_cg_explanations()` (#2162) is the same shape: most keys in `CG_EXPLANATION_COPY` already have an authored counterpart, but the five `*_lore_intro`/`path_lore_durance` keys don't yet; those five are skipped (logged) until authored, or invented under `SEED_SAMPLE_CONTENT`. Unlike the pre-#2698 `update_or_create` shape, a staff edit to an already-seeded `CGExplanation` row now survives a re-run, same as every other content row.

`Realm`/`StartingArea`/`Beginnings`/`TarotCard`/`Path` are *not* `CONTENT_MODELS`, but are still open-ended world content rather than config — `_seed_sample_cg_world()` and the tail of `seed_character_creation_dev()` gate them behind `SEED_SAMPLE_CONTENT` too (an earlier #2698 slice), for the same reason: seeding a "Commoner"/"Noble"/"Arx City" here is indistinguishable from authored content once `export_to_content_repo` runs. What always seeds unconditionally regardless of the flag: the 12 stat `Trait` rows (content-repo-owned too, `authored_or_sample`'d), and every `Roster` shelf (`world.roster.seeds.ensure_rosters()`, #2728) — genuine config with no content-repo equivalent.

`seed_beginning_traditions()` (#2426 whole-branch-review fix) links every seeded `Beginnings` row to the "Unbound" `Tradition` (real lore-repo content, loaded via `core_management.content_fixtures.load_world_content()` before any `CLUSTER_SEEDERS` entry runs, #2474 Decision 5), via a `BeginningTradition` row whose `state=TraditionState.SELF_TAUGHT` (#3675; was a `required_distinction` FK onto the "Unbound" drawback `Distinction` pre-#3675, now the SELF_TAUGHT slate line's own `TraditionStateLine.carries` carries that drawback into the draft, seeded by `ensure_unbound_drawback_distinction()`, itself gated behind `SEED_SAMPLE_CONTENT` since #2698); without it, `TraditionViewSet` and `select_tradition` have nothing to offer and CG's Tradition step is uncompletable on a fresh DB, even the tradition-agnostic Unbound path. `ensure_shroudwatch_academy()` (#2428 Task 3) then seeds the "Shroudwatch Academy" `Organization` (`tradition=None`, deliberate NULL, #2426 ruling; `org_type` "guild"; description/rank titles PLACEHOLDER and content-overridable) that `finalize_magic_data`'s Golden Hare hook resolves by name. `ensure_orphaned_tradition_distinction()` and `seed_metallic_order_tradition()` (#2428 Task 5) then seed the "Orphaned Tradition" drawback `Distinction` (slug `orphaned-tradition`, cost −2, no `DistinctionEffect`; its teeth are trainerlessness, #2440) and the "Metallic Order" example orphaned tradition (no `TraditionGiftGrant` rows, since any tradition may teach any Major Gift, #4659; `BeginningTradition` rows for Arx-realm Beginnings only, each with `state=TraditionState.TEACHERS_GONE` (#3675; was `required_distinction=orphaned-tradition` pre-#3675), the story-mutable shape staff edit when a recovery quest restores its teachers). Registered last in `CLUSTER_SEEDERS`, after `magic` (which seeds the non-content magic tuning/ritual/thread substrate `finalize_character` depends on) and after the content-repo load itself provides the catalog `Gift`/`Technique`/`Resonance` rows and the Unbound `Tradition` row (#2474; see `docs/systems/magic.md`'s "CG Starter Gift/Technique Catalog" section). Verified by `test_playable_slice.py::TestSeededCharacterCreation` (finalize + the real Tradition-step gates run on a seeded-only DB), `test_character_creation_magic_seed.py` (`seed_beginning_traditions` idempotency + defensive skip, `EnsureOrphanedTraditionDistinctionTests`, `SeedMetallicOrderTraditionTests`), `test_traditions.py::OrphanedTraditionSelectionTests` (the drawback gate through the real select-tradition endpoint), `test_idempotency.py::test_edited_cg_row_survives_reseed`, and `test_clusters.py::test_cg_explanations_seeded_and_nonempty`.

The admin **Game Setup** hub (`admin_game_setup` view, `_game_setup/` URL) is a superuser-only landing page for clone hosts: the clone→seed→tweak→export flow, a per-cluster content inventory (via `seeded_models_by_cluster()`) with live row counts, and links to the Big Button, Export/Import, and the World authoring apps. See `src/web/admin/CLAUDE.md`.

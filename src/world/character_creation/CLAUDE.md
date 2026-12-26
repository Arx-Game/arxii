# Character Creation App

This app handles the staged character creation flow for Arx II.

## Overview

Character creation is a multi-stage process that guides players through creating a playable character. The flow is:

1. **Origin** - Select starting area (city), which gates heritage options
2. **Heritage** - Special heritage (Sleeper/Misbegotten) or normal → Species → Gender/Pronouns → Age
3. **Lineage** - The beginning's route (`OriginTemplate`, assigned with the beginning
   since #4395; the Upbringing pick retired) gives the family path: claim a staff-authored family (entering through a kin Vacancy when
   one is offered), name a new one from a Family Template, or none (tarot surname
   ritual); typed prompts with costed pick-list choices priced by the claimed
   family's influence, plus a Service panel offering any reachable retainer Vacancy
   on any path (#3617, #3648; see `docs/systems/character_creation.md`'s Lineage
   step section and ADR-0273). An established family is joined only through a seat
   staff opened (#5130, ADR-5130: `_get_seat_errors`; no free entry, no invented parents
   on the claim path). Plus kin-slot claim/mint/defer and invented parents
   (#2815: names/genders in draft_data, `second_parent_species` for a
   cross-species parent, unlocks that line's colors in Appearance; finalize
   creates the nodes and pins back-inference). No spouse, child or twin is built here
   (ADR-5102-A: a player's own family comes after creation). Then the life as grids by
   stage (#4124 beats, #4395 grids: a beginning strikes stages out, an age-scaled beat
   allows career points, one at 19 and one more every five years to 59, of the oldest age
   the draft may reach, spent by rank (#4829: pips on the card; #5202: the points held set
   the draft's minimum age, which `age_min` and the age validation read and the sync raises
   a set age to), a general
   write-in prompt never shows; #4865: the beginning's suggested life, its starred
   first-look pins (`OfferFirstLook.preselected`), loads as picks through
   `offers.load_default_life` behind the draft's `load-default-life` action, once per
   beginning (`draft_data.life_loaded_for`), and `clear-life` is Start blank)
4. **Distinctions** - Advantages and disadvantages
5. **Path** - Class/path selection. Each Path card names the stats and the skill the Path's
   magic check rolls (`PathSerializer.stats`, `skill`, #5394); the stat has no minimum
6. **Gift** - Tradition, Gift + Technique catalog picks, gift resonance, then a fighting
   style and the magical training allocation when they apply (renders the `GiftStage`
   funnel component; #2426 Task 10). There is no Anima Check: the stage asks for no stat,
   skill or ritual name (#5394, ADR-5394)
7. **Attributes & Skills** - Primary stat allocation plus skill point allocation (moved in
   from Path, #2426 Task 9). The statistics
   budget is `STAT_CREATION_BUDGET`, 350, plus the species' net bonuses and the points a
   card buys (#5223, owner ruling 2026-11-20: "let's make the budget 350, so 110 starts
   unspent"): the default spread of twelve at 20 uses 240, every point has to be placed,
   and a stat stays within 10 to 50 in steps of 10. A card moves the budget only through
   an effect on the `attribute_free_points` target (`CharacterDraft.free_stat_points`), in
   whole stat points rounded toward zero (#5369: +15 adds 10, -7 takes nothing). A card's
   effect on a statistic or a skill never moves it (#5317): approval writes that effect as
   a modifier on the sheet, and until #5317 it was added to the budget too, so it counted
   twice. The draft's `stat_bonuses` are the species' alone. The Required content
   dashboard lists every active card effect on a statistic or a skill
   (`cards-on-a-statistic-or-skill`): the owner wants those on an aspect or a check type.
   Until #5223 the budget was the default spread itself, with nothing to place
8. **Appearance** - Age, birthday, height, build, form traits (hair/eye color, etc.); its
   offered distinctions in authored sections (`AppearanceSection`, #3709); and the
   striking features (#5283, ADR-5283): a row of `DraftStrikingFeature` puts Alluring,
   Menacing or Majestic on a trait that has a value or on a draft marking, through
   `/api/character-creation/draft-striking-features/`. The first row is free and each one
   after costs 1 CG point (`STRIKING_FEATURES_FREE`, `STRIKING_FEATURE_COST`,
   `CharacterDraft.striking_feature_cost`, one breakdown line). A trait holding a row
   keeps its description (each reader takes the traits from
   `CharacterDraft.striking_feature_rows()`). It opens no colors: a draft's colors come
   from the species and the parents (#5605, `heredity.allowed_trait_options`), and a pick
   the draft no longer allows is cleared after each save (`offers.drop_unavailable_form_picks`). The draft API reports `striking_features` and
   `striking_qualities`. Finalize turns each row into a modifier on allure, menace or
   majesty (`_create_striking_features`). A colour option carries
   `forms.FormTraitOption.color_hex` for the page's swatches
9. **Identity** - Name (shown; asked on Origin), concept, quote, worship. The
   Personality cards it held (#5255) moved to Final Touches (#5381)
10. **Final Touches** - The Background (#5178, ADR-5178: one free text,
    `draft_data.background`, written to `Profile.background` word for word at finalize;
    it replaced the per-stage notes and Recent History, whose keys the draft serializer
    refuses) and the Actor's Sheet (#3621): the personality cards in one grid (#5381:
    `OfferChapter.PERSONALITY` lines, a chapter that takes no opener, so every active
    line shows, a line is always a choice and a card has one; listed as advantages, then
    neutral cards, then disadvantages by the sign of the price; staff place cards there
    on the Distinction Builder, or many at once with the Distinction list's "Offer in the
    personality grid" action; the three questions the stage asked are removed), numbered
    goals, the likes and struggles
    (#5381: `draft_data.quirks`, and four visibility keys on each goal and quirk; finalize
    writes them in `_write_entry_visibility` once the character stands in its start room, and
    a rumor becomes a Secret there; see `docs/systems/quirks.md`), one priced enemy whose
    why is picked from the authored `EnemyReason` list before the own words and whose
    reason and degree open offers, asked only of a draft holding a card that starts the
    character with an enemy (#5255, ADR-5255: `FinalTouchesPrompt.ENEMY` on the card;
    `enemies.enemy_answer` is the one read of `draft_data.enemy` and is empty without
    such a card, so the enemy is then not priced, opens no offer and is not written;
    `reconcile_offer_picks` repeats its pass while the held cards keep changing, so the
    degree's mark leaves in the pass that drops the card),
    the Officially dead door (#4396, opened by a held
    Presumed Dead since #4856), the card-unlocked
    chapter (#4846: `OfferChapter.FINAL_TOUCHES` lines opened by `unlocked_by`, and the
    prompt a held card asks, `Distinction.final_touches_prompt`; Jailbird's crime in
    `draft_data.crime` becomes a staff-only `justice.CharacterCrimeNote` at finalize, no
    heat, no deed; #4852: the asks the grant sidecars raise on their own, listed by
    `offers.final_touches_cards`: a prestige grant's story in `draft_data.prestige_stories`
    (the pick's notes at finalize), an organization grant's pick in
    `draft_data.organizations` from `offers.organization_choices` (seated through
    `join_organization`), a path aspect grant's line naming the Path's stronger Aspect (a
    `CharacterModifier` at finalize); #4856: a worn persona grant gates the Officially dead
    door (`officially_dead`), a hidden one asks for a second unworn face
    (`draft_data.alter_ego`, `_write_alter_ego`), an organization tie asks `tie` with the
    ask's `choices` and a `TieKind` in `draft_data.ties`, seated or bumped to
    `FAVORED_FLOOR` by `_write_card_ties`), The Introductions; all optional (see
    `docs/systems/character_creation.md`'s "The Actor's Sheet", "The Final Touches
    chapter" and "The grants reconciled at finalize", ADR-0279, ADR-0282)
11. **Review** - Final review and submission

## Key Models

### StartingArea
- Selectable origin locations with crest images
- Gates which heritage options, species, and families are available
- Maps to an Evennia room for character starting location
- Access control (`access_level`): all players, or staff-only. Applied as a queryset
  filter in `get_accessible_starting_areas`; there is no per-row accessibility flag
  on the serializer, so an area a reader is served is one they may pick (ADR-0292)

### Beginnings
- Worldbuilding paths for each starting area (Arx: Caretaker, Sleeper, Misbegotten -
  canonical prose and gates in the lore repo's `beginnings/arx.md`)
- Controls which species are available (allows_all_species or specific species_options)
- Family paths are gated on the beginning's route, `OriginTemplate` (#3617); Beginnings
  itself carries no family-known flag
- Carries a `frame` (the prose every character who starts here shares, read at the pick),
  a `station`, and three strikes (`strikes_childhood`/`strikes_youth`/`strikes_adulthood`:
  a struck stage is absent from the life grids, `struck_stages()`) (#4395)
- Can override starting room (e.g., Sleeper Wake Room)
- Has a CG point cost; `is_active` is its only gate

### OriginTemplate / OriginTemplateSlot / OriginTemplateSlotChoice (#2478, #3617, #3648, #3660)
Full model shape, family-path resolution, pricing, and the authoring recipes live in
`docs/systems/character_creation.md`'s Lineage step section and
`docs/systems/family-authoring-recipes.md`. In brief: `OriginTemplate` ("Upbringing" to
staff; since #4395 the beginning's one route, assigned with the beginning by
`services.route_for_beginning`/`assign_route`, never a player pick) is the authored
content row carrying a CG point cost and which family paths it allows (claim/name/none);
a general write-in question (`questionnaire.is_general_write_in`) never shows;
`OriginTemplateSlot` is an authored prompt scoped to a path (`applies_to`), and
`OriginTemplateSlotChoice` is a priced pick-list answer (`cost_for(influence)`).
`OriginTemplate.family_templates` (M2M `HouseTemplate`, related_name `upbringings`,
#3648) names which Family Template(s) the name path offers; `named_family_kind` is
retired; `draft.resolve_family_template()` resolves the sole offered template or the
player's `draft_data.family_template_id` pick. Entry into a staff family is a
`societies.Vacancy` (`CharacterDraft.selected_vacancy`, `served_house`); see ADR-0273
and the Lineage step section for the family-block page order, pricing, and finalize
order (`_materialize_named_family` -> `_bind_vacancy` -> `_bind_kinship_node`).
`CharacterOriginSlot` is instance data (FK->`CharacterSheet`, FK->`OriginTemplateSlot`,
nullable FK->`OriginTemplateSlotChoice`); `assemble_origin_prose()` composes its answers
into prose (pure concatenation, no LLM) for the Durance testament. Since #5178 that prose
is not written into `Profile.background`, which is the player's own Background text.
Not required at CG submit (mirrors #2427 Glimpse); finish-later via
`OriginStoryEditorDialog` (`set-origin-slot`/`clear-origin-slot` sheet API actions -
`choice_id` there is staff-only, since a costed pick is set at character creation).
`CharacterSheet.origin_story_state` caches NOT_STARTED/SLOTS_ONLY/COMPLETE.

**Formative connections (#3660).** `OriginTemplateSlot.kind` (`QuestionKind`) adds two
kinds to the original TEXT/PICK shapes: GROUP (`anchor_source` resolves which real
`societies.Organization`s the answer may name: a pool, a named list, the same group an
earlier GROUP question resolved to, the served house, or the character's own family)
and PERSON (a free-text figure, optionally scoped to a GROUP question via
`same_anchor_as`). `questionnaire.py` is the one seam every caller evaluates the
questionnaire through - which questions show (`visible_slot_ids`/`is_shown`), which
groups a question offers (`resolve_groups`), which organization an answer is about
(`anchor_for`), what influence prices it (`question_influences`), which
Distinctions the picked answers bundle (`bundled_distinctions`), and - for the two
GROUP sources with no stored answer to read, OWN_FAMILY/SERVED_HOUSE - what each
resolved to right now, or `None` when it has nothing to resolve to yet
(`derived_anchors`, exposed on `CharacterDraftSerializer` since the frontend cannot
derive either on its own; #3660 fix round 2, controller ruling L). `models.py`,
`validators.py`, `serializers.py`, and `services.py` all read through it rather than
re-deriving any of these rules, so they cannot drift apart. Bundled connection grants
have no dedicated finalize hook as of #3675: `reconcile_offer_picks`
(`world.character_creation.offers`) already folds a picked answer's bundled
`DistinctionOffer` into `draft.draft_data["distinctions"]` at cost 0, so the ordinary
picked-Distinction path (`_create_distinctions`) creates it. `_connection_asset_names`
(`services.py`) is the piece still specific to connections: names the granted
`NPCAsset` after a PERSON question's figure when one is anchored to the granting group,
feeding `_create_distinction_modifiers_bulk`'s `asset_names`. `_seed_connection_reputation`
(each picked GROUP answer's non-zero `reputation_seed` bumps the resolved anchor's
`OrganizationReputation`) is unchanged.
`set_origin_slot(sheet, slot, value, choice, *, organization=_KEEP, figure_name=_KEEP)`
defaults `organization`/`figure_name` to a `_KEEP` sentinel, not `None`/`""`: a caller
that only edits `value` (the post-CG write-in editor) leaves an existing tie/figure
alone rather than silently clearing it; finalize always passes both explicitly. Staff
author a whole route (Upbringing, questions, answers) on one page, the Upbringing
Builder - see `src/web/admin/CLAUDE.md`'s "Upbringing Builder" section.

### CGExplanation
- Key-value table: each row has `key`, `text`, and `help_text` fields
- Keys match frontend references (e.g. `origin_heading`, `heritage_intro`)
- All frontend CG copy reads from this model via `useCGExplanations()` hook
- API returns a flat dict: `{key: text, ...}` — frontend type is `Record<string, string>`
- Staff can add new keys directly in admin without migrations
- Seeded via `CG_EXPLANATION_COPY` + `_seed_cg_explanations()` in
  `world/seeds/character_creation.py` (#2162), called from
  `seed_character_creation_dev()` as part of the `character_creation` cluster on
  the Big Button. `CGExplanation` is content-repo-owned (`CONTENT_MODELS`, #2698):
  each key is looked up via `world.seeds.sample_content.authored_or_sample()` and
  invented only under `SEED_SAMPLE_CONTENT` (default off) — most keys already have
  an authored counterpart in the content repo; the `*_lore_intro`/
  `path_lore_durance` keys currently don't and are skipped (logged) until the
  content repo authors them. A staff edit to an already-seeded row survives a
  re-run (get_or_create, not update_or_create — a resync would silently revert a
  staff/content edit on every Big Button press).

- **Staff saves and earlier versions (#5346).** A heading or paragraph is saved by staff on
  the admin page or in place on the stage itself (the Edit switch; `PUT
  /api/character-creation/copy/{key}/`, staff only, no delete). Both run
  `cg_copy.before_text_change`: the text being replaced is kept as a `CGExplanationVersion`,
  and a reworded `*_heading` row renames the help entry that answered to its old words
  (`world.help.services.follow_heading_rename`), refusing a rename onto another entry's
  words. A paragraph row whose text is empty draws nothing on the page. See
  `docs/systems/help.md`.

### CharacterDraft
- Stores in-progress character creation state
- Tracks current stage and all selections
- Expires after 2 months of account inactivity (staff exempt)
- JSON blob for complex staged data (stats, skills, traits)

## Service Functions

### `finalize_character(draft, add_to_roster=False)`
Creates a Character from a completed draft:
- Resolves starting room (Beginnings override → area default → None)
- Creates Character object via Evennia's create_object
- Creates RosterEntry for roster management
- Handles staff "Add to Roster" vs player submission

### Magic finalization — `finalize_magic_data` (catalog gift/technique contract, #2426)
The magic stage's CG picks are **catalog rows the player selects**, not templates
finalize builds new rows from — `_finalize_gift_and_techniques` only *links* the
chosen `Gift`/`Technique`s to the character; it never creates a `Gift` or `Technique`
row. See `world/magic/services/cg_catalog.py` for the picker endpoints
(`get_gift_options`/`get_technique_options`) and `validators.py:compute_magic_errors`
for the five-branch validation gate this data must satisfy before submission.

- `draft.draft_data["selected_gift_id"]` names the chosen catalog `Gift`.
  `world.magic.specialization.services.grant_gift_to_character(sheet, gift,
  resonances=...)` mints the `CharacterGift` link and provisions the latent level-0
  GIFT thread (#1578, ADR-0055) in one call — the same primitive `grant_path_magic`
  uses for path-crossing grants. No-op (early return, nothing created) when the
  draft has no `selected_gift_id` — only legacy/test-only draft_data reaches this,
  since `compute_magic_errors` requires the key on any draft that reaches submission.
- **One feeling and at most one other (#5231, replacing the #5123 weighted collection).** The picks are read from
  `draft.draft_data["gift_resonance_weights"]` (`GIFT_RESONANCE_WEIGHTS_KEY`), a list of
  `{resonance_id, weight}` parsed in one place, `resonance_weights.py` (heaviest first, a tie
  keeping the order given). `compute_magic_errors` requires distinct, existing resonances,
  each weighted at least 1, summing to `DriftConfig.creation_points` (a stale pick, or a
  draft with no picks, reads "Pick the feeling that gives you strength."), exactly one of
  them Primal (the feeling that gives the character strength) and at most one other, which
  must be Celestial or Abyssal (what she does to others), through `_affinity_picks_error` in
  `validators.py`. The three refusals are "Pick the feeling that gives you strength." (no
  Primal pick), "Pick one feeling." (more than one
  Primal pick) and "Pick one resonance for what you do to others, or none." (a second pick that is
  not Celestial or Abyssal, or a third pick). The draft serializer applies the same check
  while a draft is saved, minus the full spread and minus the Primal requirement (a second pick
  may be made first); the stage itself still asks for both before it reads complete, and a draft
  saved under the old rule reads incomplete with the reason above. The Gift stage's player text
  is fifteen `gift_strength_*` keys in `CG_EXPLANATION_COPY` (`world/seeds/character_creation.py`),
  staff-editable, with the plain wording as the fallback; the aura's name line is built in the
  frontend from affinity names and is not a key. `provision_magic` writes them in order: the Gift
  thread (and species gift threads) are provisioned with a `ThreadResonance` row per pick at
  amount 0, the heaviest leading, on first provision (an existing thread ignores the list);
  the settled shares start as the weights, the Glimpse nudge moves them (the one place it is
  written), and each pick is then seeded by `seed_creation_resonance` from the NUDGED settled
  shares (an affinity's settled share of the total, split across its picks by weight; with no
  nudge exactly weight x `creation_seed_per_point`; no balance, a `CHARACTER_CREATION`
  ledger row). `recompute_aura` then derives the starting aura, equal to the settled self, so
  a fresh character reads zero unsettled steps (two same-affinity Glimpse tags included) and
  a later gain extends the aura. The heaviest pick is the one resonance creation
  needs where it can use only one (the Motif seed, the
  teaching fit; no longer an anima ritual, which creation does not make, #5394); every pick's codex entry is granted. Staff's Grant magic puts all the points
  on its single pick. `starting_aura_shares` and its 80/20 split are gone.
- With no preferred resonances, as of #2971, thread provisioning is no longer skipped:
  `grant_gift_to_character` always runs it through the shared grant-time resolver
  (`_resolve_grant_resonance`: an existing thread already on this gift → the
  gift's `resonances` list as a default, never a limit → the character's own main-resonance fallbacks) and
  ALWAYS provisions the latent GIFT thread. If nothing resolves at all (a fresh CG
  character with no claimed resonance, no thread, and no anima ritual — the common
  case here, since creation makes no anima ritual at all, #5394), it raises
  `GiftResonanceUnresolvable` and `finalize_magic_data` fails loudly rather than
  minting a character holding a gift with no thread to cast from.
- **Creation makes no anima ritual and asks for no Anima Check (#5394, ADR-5394).** The
  owner ruled "the anima check that is in CG is dated and is no longer used". The magic
  writer's `_anima(sheet)` step makes the `CharacterAnima` row and the fatigue pool and
  calls `recompute_max_anima`, fills a new pool to its maximum (#5664), and does nothing else: no `Ritual`, `RitualCheckConfig` or ritual
  knowledge row. `MagicPicks` has no `anima_stat`, `anima_skill` or `ritual_name`, and
  `compute_magic_errors` has no Anima Check branch. The draft keys `anima_check_stat_id`,
  `anima_check_skill_id` and `anima_ritual_name` are retired: do not read or write them.
  The character defines her ritual after creation (#5210, not built), so
  `world.magic.services.gain.anima_ritual_resonance(sheet)` returns `None` for a freshly
  finalized character and the grant-time resolver's earlier rungs carry every creation
  grant. `MagicPicks.primal_resonance` and `outward_resonance` still exist and nothing
  writes them to a ritual. Staff Grant magic follows the same rules.
- **The Path's stats and skill, and the skill's start at 10 (#5394).** A character's magic
  check rolls her Path's stats (`Path.stats`) and the Path's magic skill
  (`world.magic.services.magic_skills.path_magic_skill`: the active skill of the Path's
  casting style). The CG `PathSerializer` returns both for the Path card (`stats`, `skill`),
  with no minimum. `PATH_SKILL_START = 10` (`constants.py`) is where a new character's
  rating in that skill starts. `draft_data["magic_skills"]` holds only the pool points
  spent, and `magic_training.py` holds the rest: `path_skill(draft)`,
  `skill_start(start, skill_id)` (the Path's skill and a skill id; the training payload's
  `base` reads it), `training_capacity(draft, maximum)` (what `required_spend` reads) and
  `magic_skill_ratings(draft)`, the ONE place the start and the spend are added.
  `skill_headroom(maximum, start, step=1)` (`constants.py`) is the one place that works out
  how many points a skill can take above its start: `training_capacity`, the validator and
  `reconcile_magic_training` all call it.
  Finalize (`_create_skill_values`) and the waiting sheet (`sheet_preview._skill_allocation`)
  both read `magic_skill_ratings`; never add the 10 anywhere else. The validator caps the
  spend on the Path's skill at `max_skill_value - 10`, the training payload's rows carry
  `base` beside `value`, and a change of `selected_path` runs `reconcile_magic_training`.
- `draft.draft_data["selected_technique_ids"]` names the chosen catalog
  `Technique`s (drawn from the Path's list for the gift, less the techniques other traditions
  keep for their own members, #4555); each
  gets a `CharacterTechnique.objects.get_or_create` link (`origin=CHARACTER_CREATION`,
  #3055 — same for the gift link's `grant_gift_to_character(..., origin=...)` call).
  `announce_access_change` fires once with every linked technique as `gained`.
- **Magical training pool (slice 2 of #4659, ADR-4659-B).** `CharacterDraft.magic_training_pool`
  (a `MagicTrainingPool`, live on every call) is the base from distinction effects on the
  `magic_training_points` target plus the Tradition's flat fit bonuses
  (`world.magic.services.teaching_fit.teaching_fit`), the bonuses only when the base is above 0,
  rounded down to a skill step. The player spends it on `draft_data["magic_skills"]`;
  `_magic_skill_allocation_errors` (in `compute_magic_errors`) requires exactly `required_spend`;
  `_create_skill_values` writes `magic_skill_ratings(draft)` (the allocation, with the Path's
  skill at 10 plus its spend, #5394); `_glimpse` makes the aura row, and the
  shares come from the seeded picks (#5123). `SchoolingLine.magic_skill_floor`
  is gone (migration 0299, no carry: production held no schooling lines, ADR-0237 "empty in
  production"). Any
  Tradition may teach any Major Gift: `get_gift_options` does not read `TraditionGiftGrant`.
- **Technique personalization (#4099, ADR-4099).** `_finalize_technique_personalizations`
  runs as step 1d, right after `provision_starting_languages` (1c) and before
  `CharacterTradition` creation (step 2): first `seed_motif_from_gift_resonance`
  (`world.magic.services.technique_personalization`) seeds a `Motif`/`MotifResonance`
  for the brand-new character, then `apply_creation_personalizations`
  (`world.magic.services.creation_personalization`) writes each pick's custom
  name/description/price/early_form onto the matching `CharacterTechnique` hold and, for
  a perk pick (`perk_id`, a `ThreadPerk` with a `creation_point_cost`), calls
  `weave_creation_technique_thread` to start the TECHNIQUE thread and writes a
  `ThreadPerkHolding` on it with `points_spent` 0 (creation points paid for it), then
  `sync_thread_perks` (#4458). Reads `draft.draft_data["technique_personalizations"]`
  (`TECHNIQUE_PERSONALIZATIONS_KEY`), parsed by `parse_personalization_picks` and
  pre-validated by `compute_magic_errors`/`_validate_technique_personalizations`. A pick
  for a since-deselected technique is silently ignored, never written. Whole call stays
  inside `finalize_magic_data`'s existing `@transaction.atomic` wrap. Creation ties no
  facets to the seeded Motif and reads no motif text (#5204): a player writes the motif
  and ties facets on the sheet after creation, so a perk that needs a facet is never
  offered in creation. The draft keys `selected_gift_facet_ids` and `motif_description`
  are gone.
- **Trait/skill baseline stamp (#3055):** `_create_stat_values`/`_create_skill_values`/
  `_apply_post_cg_bonuses` (`services.py`) each also write a `traits.CharacterTraitChange`
  row (`source=CHARACTER_CREATION`, `old_value=0` for the brand-new stat/skill rows) —
  the acquisition-provenance record for the values CG stamps in place. See
  `docs/systems/INDEX.md`'s Traits entry.
- **Outcome-flavor consequence-pool selection is dropped entirely** (spec
  correction on #2426) — every catalog technique already carries its own authored
  `action_template`; finalize no longer reads a `selected_consequence_pool_id` key
  or calls `resolve_cast_action_template`. That resolver and
  `InvalidConsequencePoolChoice` remain live for the technique-authoring workbench
  (`world.magic.services.technique_builder`) — only the CG-finalize call site was
  removed.
- CharacterTradition creation is unconditional — `compute_magic_errors` requires
  `selected_tradition` on any draft that reaches submission, so the old
  `if draft.selected_tradition:` guard was dropped.
- **Golden Hare Academy entrance obligation (#2428 Task 3)** —
  `_finalize_academy_entrance_obligation` resolves the "Shroudwatch Academy"
  `Organization` by name (seeded by `world.seeds.character_creation.
  ensure_shroudwatch_academy`) and creates a `societies.OrganizationObligation`:
  `OWED` when `world.character_creation.offers.tradition_is_self_taught(draft
  .selected_tradition)` (#3675, reads `BeginningTradition.state ==
  TraditionState.SELF_TAUGHT`; was a `draft.selected_tradition.name == "Unbound"`
  name match pre-#3675), else `SETTLED_BY_SPONSOR` (`settled_at` stamped,
  `settled_by_token` left `NULL`, the sponsor's Hare is lore-recorded, not minted
  at CG time). Defensive logged skip if the Academy isn't seeded (mirrors
  `seed_beginning_traditions`'s Unbound-tradition skip); `get_or_create`-idempotent.

### The waiting sheet (#5206)
`sheet_preview.build_waiting_sheet(draft)` lays a submitted draft out as the in-game sheet
(`CharacterSheetSerializer`) will read it for its owner, reading only, plus the waiting page's
keys (`awaiting`, `purse`, `carried`, `xp_ledger`, `languages`, `secrets`; `WaitingSheetPayload`
in `types.py`). `GET /api/character-creation/drafts/{id}/sheet/` (`WaitingSheetSerializer`) serves
it to the draft's account and staff while the application is submitted, in review or sent back
(`sheet_preview.WAITING_STATUSES`); anyone else gets 404. Finalize's writers have read halves both
call (`whisper_lines`, `planned_introductions`, `starting_locked_xp`, `origin_story_state_for`,
`magic_writer.creation_affinity_base` / `creation_seed_amounts`, and outside the app
`starting_grant_for`, `item_grants_for`, `starting_languages`, `species_gift_grants`,
`creation_technique_forms`, `creation_next_perk`, `glimpse_nudged_shares`,
`glimpse_left_to_write`, `rounded_aura_shares`). The Glimpse a waiting sheet shows is the one
finalize writes (#5292): `asked_glimpse_tags`, `draft_glimpse_story` and
`draft_glimpse_memory` from `glimpse.py`, with a Glimpse left for later stored as remembered. When finalize starts writing something a new character's sheet shows,
mirror it in `sheet_preview.py`: `tests/test_waiting_sheet_parity.py` approves a full draft and
compares the two payloads key by key, and fails on an in-game key it has not classified.
`GET /api/character-creation/drafts/{id}/review/` (#5203) serves the same payload to the draft's
own account at any point in creation, for the Review stage. A restart (`DELETE` on the draft)
goes through `services.restart_draft`, which withdraws a live application before deleting.

### Not Yet Implemented marks (#5197)
A Path, a Tradition or a Beginnings whose content is not written yet is never hidden and
never blocked (owner ruling 2026-11-18: the gap is an alert to finish the content). Its
list row carries a derived, read-only `not_yet_implemented`:
- `PathSerializer`: no Tradition offers a new character a gift on the Path. `?beginning_id=`
  on `/paths/` tests that Beginning's Traditions; with none, every active Tradition.
- `TraditionSerializer`: the Tradition offers no gift on the Path named by `?path_id=` on
  `/traditions/`; with none, on any Path.
- `BeginningsSerializer`: the Beginnings has no active `OriginTemplate`, or allows no species.
The first two read `world.magic.services.cg_catalog.cg_gift_offerings()`, the whole-catalog
form of `get_gift_options`; the view puts the ids in the serializer context, one read per
list. Neither query param narrows a list. Nothing stores the mark, so it goes when the
content exists. The Required content dashboard lists the same gaps
(`cg-gift-pools-takeable`, `beginnings-have-a-route`,
`character_creation.beginnings_allow_species`).

### `get_accessible_starting_areas(account)`
Returns StartingArea queryset filtered by account access level.

### `can_create_character(account)`
Checks if account can create characters (email verified, under the character limit).

## Gender & Pronouns

- Gender stored as CharField with choices: male, female, nonbinary, other
- Pronouns are separate editable fields (subject, object, possessive)
- Default pronouns auto-populated on gender selection
- Players can customize pronouns freely; abuse handled via moderation

## Important Notes

- Starting rooms always resolve to a real room (#2121): a `Beginnings`/`StartingArea`
  override, or `CharacterDraft.get_starting_room()`'s canonical-fallback-room branch
  (logged loudly) — never a silent `location=None` spawn
- Commoner families are created only at final submission to avoid orphaned records
- Staff bypass all access restrictions and limits
- Navigation between stages is free; incomplete stages are highlighted but not blocked
- Submit is blocked until all required stages are complete
- **What the stage list is told (#5199, owner rulings 2026-11-18).** A stage's to-do shows
  only once the draft has been opened on that stage, so the draft keeps which stages those
  are: `DraftStageVisit` (one row per draft and stage, written by
  `CharacterDraft.record_stage_visit` when `CharacterDraftSerializer.update` changes
  `current_stage`, for the stage left and the stage opened) and read as `visited_stages`,
  which always includes the current stage. A row and not a `draft_data` key, because the
  client merges `draft_data` on every save and must not write this. `optional_stages` is
  `constants.OPTIONAL_STAGES` (Identity, Final Touches): the stages whose validators ask
  nothing, which the list reads as "optional" in place of "complete". A requirement added
  to either validator has to take the stage out of that tuple (`test_stage_list.py` holds
  it). A stage's validator returns only what that stage asks: Heritage no longer repeats
  Lineage's errors (left from #313, when the family was chosen on Heritage). `surname` is
  `CharacterDraft.surname()`: the claimed family's name, the new family's, or the drawn
  tarot card's on a route with no family.
- **Stage completion is computed per call, never cached on the draft.**
  `get_stage_validation_errors()` / `get_stage_completion()` back both the stepper
  badges (`stage_completion`/`stage_errors` on `CharacterDraftSerializer`) and the
  `can_submit()` gate. `CharacterDraft` is a `SharedMemoryModel`, so a memo on the
  instance is process-wide, not per-request: it froze the first request's verdict
  and every later response replayed it, which read to the player as finished stages
  still flagged incomplete and a complete draft refused at submit. Each response
  makes one validator pass and reads it both ways (#5130:
  `CharacterDraftSerializer.to_representation` fills `stage_completion` from the
  `stage_errors` it just computed, through `CharacterDraft.stage_completion_from`).
  The pass was 120 of the 171 queries a complete draft's response made when each
  field ran its own, so it is still the first place to look if a draft save is slow:
  make the validators cheaper rather than caching their result on the draft.

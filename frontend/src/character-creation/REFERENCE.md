# Character Creation Frontend - Reference

Reference detail moved verbatim from `CLAUDE.md` in this folder (#5486): the file tree with what
each component draws, the ChapterOffers props, the stage behaviour notes, the key features and
the API endpoints used. Rules and traps stay in `CLAUDE.md`; a few of their sentences are
repeated here in place. The system doc is `docs/systems/character_creation.md`.

# Character Creation Frontend

## Structure

```
character-creation/
├── index.ts                 # Public exports
├── types.ts                 # TypeScript type definitions
├── constants.ts             # MAGIC_SKILL_CATEGORY: Magic skills are spent from the Gift
│                              #   stage's magical training (read-only group in SkillsSection,
│                              #   #4457, #4659), never bought with skill points
│                              #   `NOT_YET_IMPLEMENTED`: the tag on a path, tradition or
│                              #   beginning whose row says `not_yet_implemented` (#5197).
│                              #   The choice stays listed and selectable; the server derives
│                              #   the flag, so no frontend change removes the tag. PathStage
│                              #   asks `/paths/?beginning_id=`, TraditionPicker
│                              #   `/traditions/?beginning_id=&path_id=`
├── api.ts                   # API fetch functions using apiFetch
├── queries.ts               # React Query hooks
├── cg.css                   # Scoped under `.interview`; realm is an ink, paper
│                              #   pinned to Arx (#3540)
├── CharacterCreationPage.tsx # Main page component. While the application is submitted or
│                              #   in review (#5773) it draws the stage inside a disabled
│                              #   `fieldset` under one line that says why, saves nothing on
│                              #   a blur or a turn of the page, and draws the doors itself,
│                              #   outside the fieldset
├── WaitingSheetPage.tsx     # The waiting sheet (#5206), `/characters/create/sheet`: a
│                              #   submitted draft's sheet in the in-game plate, section row
│                              #   and panels, read from `useWaitingSheet` (`GET
│                              #   .../drafts/{id}/sheet/`, typed by hand as
│                              #   `WaitingSheetPayload` in `types.ts`). A player's page finds
│                              #   their own draft; staff pass `?draft=<id>`; a 404 reads "Not
│                              #   found." The plate carries the "Awaiting approval" mark
│                              #   (`Plate`'s `mark`, `.refsheet-waiting` in `sheet.css`) and no
│                              #   titles, looks or actions; no StaffEditProvider. Sections:
│                              #   Sheet, Physical, Ties (only with memberships or reputations,
│                              #   the standing block alone), Distinctions, Magic, Knowledge
│                              #   (only with secrets, the list alone), Estate (purse, carried,
│                              #   home, domains, keyring), Growth (XP ledger, languages, the
│                              #   origin story read-only); never Gallery. Every panel is handed
│                              #   the payload (sheet id 0, so no panel queries). The Sheet
│                              #   section's private sheet lists the draft's likes, struggles
│                              #   and goals with who can see each, read-only (#5381:
│                              #   `ReadOnlyEntries`; no character exists to write to). The sheet's
│                              #   key is refreshed by every draft save, distinction sync, life
│                              #   load or clear, tradition pick and application change
├── folio/                   # Folio chassis primitives (#3540), realm-agnostic
│   ├── index.ts             # Barrel re-export
│   ├── ContentsRail.tsx     # Chapter table of contents; replaces StageStepper. What a row
│   │                        #   says (#5199, owner rulings 2026-11-18): a stage the draft has
│   │                        #   not been opened on is its name alone; an opened stage shows
│   │                        #   the first thing it still asks; a finished stage is marked
│   │                        #   complete; a stage that asks nothing reads "optional" and is
│   │                        #   never marked complete. Which stages are opened and which are
│   │                        #   optional come from the server (`visited_stages`,
│   │                        #   `optional_stages` on the draft); the stage the draft stands
│   │                        #   on always counts as opened
│   ├── PageTurn.tsx         # Back/next doors between chapters, the same button (owner
│   │                        #   ruling 2026-11-16, #5146: Back is not an italic link);
│   │                        #   `between` is a stage's own door drawn between the two
│   ├── NightPlate.tsx       # Full-bleed night moment (arrival, submission)
│   ├── ChapterLeaf.tsx      # Wraps a stage's old internals in the leaf frame; `aside` is
│   │                        #   the right-hand panel; `railSlot` lets the leaf take the
│   │                        #   whole room and keeps a slot at the foot of that panel;
│   │                        #   `grids` takes the room with no slot (#5630)
│   │                        #   Help (#5346): the `<h1>` is a `HelpWord` (`titleKey`, `introKey`
│   │                        #   name its `CGExplanation` rows), the panel opens at the top of the
│   │                        #   side panel (`HelpPanelSlot`), and staff get `HelpEditSwitch`
│   ├── readOnlyStage.ts     # `useReadOnlyStage()`: staff are reviewing the character, so
│   │                        #   the saves a stage makes when it opens stay out (#5773)
│   ├── chapterRail.ts       # `useChapterRail()`: the slot at the foot of the right-hand
│   │                        #   panel that a stage's own list portals into (#5148)
│   ├── RecordRail.tsx       # Marginalia: the "Selections" rows + a Note aside. The rows
│   │                        #   come from `../cgRecord.ts` (#5199): `cgRecord(draft)` gives
│   │                        #   `head` (Name, Origin, Beginning, Species, Gender, Family or
│   │                        #   Surname, Path, Tradition) and `points`, and a stage writes
│   │                        #   `[...record.head, ...its own rows, record.points]`. No stage
│   │                        #   writes the shared rows itself. The surname is the server's
│   │                        #   (`draft.surname`); on a route with no family the row is
│   │                        #   "Surname" and holds the drawn card's. The points row
│   │                        #   is marked `points` and takes the page's hover text
│   │                        #   on what becomes of unspent points (#5201,
│   │                        #   `pointsHint.ts`: `PointsHint` is provided once by
│   │                        #   CharacterCreationPage from the active budget's rate)
│   ├── Entry.tsx            # EntryList/Entry/EntryDoors: choosable record entries (`tag`
│   │                        #   is optional and marks the exception only, #5207: no
│   │                        #   "Available" on every row; an
│   │                        #   optional `tags` list prints extra `.tag`s beside `tag`). Since
│   │                        #   #4022 the name row carries a square Select mark (Selected
│   │                        #   once chosen, a second press clears; never toggles the
│   │                        #   disclosure) and a chosen row is tinted in the realm accent;
│   │                        #   `preview` prose shows over the row on mouseover (a
│   │                        #   beginning's frame), and a click on the opened text
│   │                        #   closes a choosable entry;
│   │                        #   the foot keeps one door, Select before and Clear after
│   ├── InstrumentFrame.tsx  # InstrumentGroup/StatRow: labeled stat instruments
│   ├── ChoiceRow.tsx        # Segmented choice: a few named options, one pressed (#3630)
│   ├── SwatchRow.tsx        # A color choice (#5241): one round swatch per option in the
│   │                        #   option's own color (`--swatch`, checked as #rrggbb before
│   │                        #   it goes into a style), named on hover and to a screen
│   │                        #   reader; an option with no color is striped (`no-hue`), one
│   │                        #   outside the ordinary list dashed (`beyond`); `onPreview`
│   │                        #   hands the caller the name under the pointer or the focus
│   ├── Field.tsx            # Inscription label over a serif control on a hairline (#3630);
│   │                        #   `className` is a width class for a field in a `.field-row`
│   │                        #   (short fields side by side, #5241), e.g. `narrow`
│   │                        #   The label's words are a `HelpWord` (#5346): linked when a help
│   │                        #   entry has that name, otherwise exactly the plain label
│   ├── Paragraphs.tsx       # Blank-line-separated prose split into <p> tags (#3630)
│   ├── CodexWord.tsx        # In-world term linked via CodexTerm when a codex entry exists
│   ├── CodexLine.tsx        # "Codex: {name}" ledger line in an entry body (solid link; an
│   │                        #   optional `note` such as a cost reads after it); nothing without either
│   └── ConfirmDialog.tsx    # Native <dialog> confirm for record-clearing choices
└── components/
    ├── index.ts             # Component exports
    ├── OriginStage.tsx      # Stage 1: Area selection; since #4874 the first name is asked
    │                        #   here too (a Field above the realms, boxed while empty, saved
    │                        #   on blur by itself, listed first in the rail), so the life
    │                        #   reads the name; the letters-only rule shows only under a
    │                        #   refused name, and a refused name is not saved
    ├── HeritageStage.tsx    # Stage 2: beginnings (station on the closed row, cost on the
    │                        #   codex line), species, gender
    ├── LineageStage.tsx     # Stage 3: the beginning's route (#3617; the Upbringing pick
    │                        #   retired in #4395, the route comes with the beginning),
    │                        #   family selection, the life grids (no spouse, child or
    │                        #   twin: those come after creation, ADR-5102-A); keeps
    │                        #   InventedParentsCard, FamilyNamePreview, KinSlotPicker,
    │                        #   TarotNamingRitual, TarotCardItem (exported
    │                        #   for lineage/). TarotNamingRitual keeps its 78 cards
    │                        #   folded behind "Choose a card" (#5201): the surname, the
    │                        #   draw and the orientation switch are all that show until
    │                        #   that door is opened. The stage ends on the life; the
    │                        #   LineageRecord box is removed (#5201). KinSlotPicker (#5130) is the open seats
    │                        #   of the claimed family and the only way into it: no free
    │                        #   card; a seat reads its relation to the head of the house
    │                        #   (`head_relation` + the response's `head_name`), then its
    │                        #   description; a changeable name carries an asterisk, a
    │                        #   fixed one nothing; a second press clears the pick.
    │                        #   HouseDefiningPanel retired (#3983 Plan B
    │                        #   Task 6) — claim-path house defining is
    │                        #   `almanach/definer/DefinerAlmanach.tsx`, mounted from
    │                        #   `FamilyPathSection.tsx`.
    ├── PathStage.tsx        # Stage 5: Path selection. The "Paths" note shows only when
    │                        #   the chosen path has skill suggestions (#5206, call 14),
    │                        #   and names the stage skills are allocated on by
    │                        #   `STAGE_LABELS`, never "the stage that follows" (#5331:
    │                        #   the magic stage follows Path). A Path's card names what
    │                        #   its magic check rolls (#5394): the Path's `stats` and
    │                        #   `skill` as "Statistic" and "Skill" lines in the entry's
    │                        #   `profile` slot, read while the entry is closed, beside
    │                        #   the aspects in its tag. No number stands beside either
    │                        #   (the stat has no minimum); a Path whose stat staff have
    │                        #   not set shows the skill alone, and one with neither
    │                        #   draws no lines
    ├── SkillsSection.tsx    # Skill point allocation, mounted inside AttributesStage. The
    │                        #   `path_skills_desc` paragraph shows only when the path has
    │                        #   skill suggestions (#5206). The read-only Magic group
    │                        #   lists each skill's rating, `base + value` from
    │                        #   `draft.magic_training.skills`, once any is above 0: the
    │                        #   Path's skill starts at 10 (#5394), so it is listed with
    │                        #   no training spent. The "From Tradition training"
    │                        #   gloss shows only once training is spent
    ├── AttributesStage.tsx  # Stage 7: Attributes & Skills (mounts SkillsSection). A draft
    │                        #   with no saved statistics has the spread on screen saved when
    │                        #   the stage opens, once (#5198), so the even spread needs no click.
    │                        #   Labels as the owner ruled (#5223): the Statistics frame reads
    │                        #   "Min 10, Max 50", the four categories carry no gloss, a
    │                        #   statistic's name shows what it governs on hover (`whyTitle`)
    │                        #   and, pressed, in the side panel, never under its row; the
    │                        #   Skills frame reads "Specialization at N in parent skill." and
    │                        #   a bare spent/total, and the side panel has a "Skills" row
    │                        #   under "Statistics" (SkillsSection reports through
    │                        #   `onPointsChange`). The side panel's row is "Beginning", singular
    ├── GiftStage.tsx        # Stage 6 (Gift): vertical funnel — Tradition → Gift →
    │                        #   Techniques → Gift Resonance
    │                        #   (a feeling, a side and a balance, #5231: `StrengthStep`
    │                        #   asks which Primal feeling gives strength, whether helping
    │                        #   or hurting others does too and which resonance on that
    │                        #   side, then the split of the server's
    │                        #   `resonance_creation_points` with the aura drawn beside it;
    │                        #   saves `draft_data.gift_resonance_weights` as one whole list
    │                        #   obeying the server's rule; each question is drawn once the
    │                        #   one before it is answered, the slider only with two picks
    │                        #   to balance, and a stored list that breaks the rule
    │                        #   shows nothing chosen so the player picks again;
    │                        #   `resonanceWeights.ts` holds the pure helpers)
    │                        #   → [fighting style, #4921] → [magical training, #4659],
    │                        #   then the guided Glimpse flow (#2426 Task 10; Glimpse
    │                        #   redesign #2427). No Motif box and no facets control
    │                        #   (#5204): both are defined after creation.
    │                        #   The Resonance is the fourth step and the last one every
    │                        #   draft has. There is no Anima Check step (#5394): the
    │                        #   stage asks for no stat, skill or ritual name, because
    │                        #   the magic check rolls the Path's stat and skill and the
    │                        #   anima ritual is defined after creation (#5210)
    ├── AppearanceStage.tsx  # Stage 8: Appearance, in compact controls (#5241, owner
    │                        #   rulings 2026-11-21). A pick sends its own `draft_data` key
    │                        #   and no other (#5773). Age and the birthday share a line: the
    │                        #   birthday is two numbers, month then day, saved once both are
    │                        #   typed and read back as "Day 14 of <the game's month name>".
    │                        #   Height band and build are dropdowns on one line with the
    │                        #   inches; the chosen band's own authored `cg_hint` column
    │                        #   (forms.HeightBand, #3675 fix round 1) reads under it, never
    │                        #   a name match against a literal band name. A player's band
    │                        #   list is `draft.height_bands`, the server's offer, which a
    │                        #   taller height band card widens (#5315); staff read the
    │                        #   same offer. No control on the
    │                        #   stage is a row of a button per option. Then this chapter's
    │                        #   own offered distinctions (ChapterOffers chapter="appearance",
    │                        #   #3675 Task 15), one block per authored section. Then the
    │                        #   features, one to a line (`.feature-grid`), each an
    │                        #   `appearance/TraitBlock`, in the traits' `sort_order`
    │                        #   then name (the form-options view sorts them). Then the
    │                        #   markings, then `appearance/StrikingFeatures` (#5283), both
    │                        #   under a smaller `h3.sub-h` heading as parts of Physical
    │                        #   features, and the physical description last, since it
    │                        #   sums up the rest (owner rulings 2026-12-07). The side
    │                        #   panel lists every feature after Build ("not yet chosen"
    │                        #   when empty; a customized color as its whole coloring,
    │                        #   #5611), then Markings (names, or "None"), then a
    │                        #   "Striking features" row that names each row ("Alluring
    │                        #   eye color") or reads "None"
    ├── appearance/
    │   ├── TraitBlock.tsx   # One feature on one line: its name in a fixed left column
    │   │                    #   (above the picker on a phone), then a `SwatchRow` for a
    │   │                    #   color (`trait_type` "color"; the chosen color's name
    │   │                    #   under the trait's name) or a dropdown for anything
    │   │                    #   else. Options outside the ordinary
    │   │                    #   list (offered while the trait holds a striking feature)
    │   │                    #   are a dashed swatch or a "Striking" group. A chosen
    │   │                    #   color has a "Customize" link (#5611) that opens
    │   │                    #   `ColorCustomize`; the words under the name are then the
    │   │                    #   draft's coloring row (`draft.colorings`), a customized
    │   │                    #   feature draws its mix (`@/components/ColoringSwatch`),
    │   │                    #   and an uncanny color carries a dashed "Uncanny" tag
    │   ├── ColorCustomize.tsx # The Customize panel of a color (#5611): five shades and
    │   │                    #   the color wheel, a description box for an uncanny
    │   │                    #   color, the Pattern dropdown and the second color's own
    │   │                    #   swatches, shades and wheel. It does no color work: each
    │   │                    #   control sends the feature's whole coloring through
    │   │                    #   `useColoringSave` (`../../useColoringSave.ts`, one save
    │   │                    #   at a time, the newest waiting change wins; it waits for
    │   │                    #   a save of the pick, and the stage's pick save waits for
    │   │                    #   it) to
    │   │                    #   `draft-colorings/`, and draws the names the server
    │   │                    #   answers. `../../coloring.ts` holds what a save is built
    │   │                    #   from
    │   └── StrikingFeatures.tsx # The Striking features block (#5283); see its section below
    ├── MarkingsEditor.tsx   # Markings (#2985): the form is closed until "Add marking"
    │                        #   opens it, and its ✕ closes it unsaved; "Save marking" adds
    │                        #   the marking (owner ruling 2026-12-07). It asks name, kind
    │                        #   and region on one line, kind and region as dropdowns
    │                        #   (#5241). Removing a
    │                        #   marking also refetches the draft and its CG points: the
    │                        #   server removes the marking's striking features in the
    │                        #   same request, and their point with them
    ├── IdentityStage.tsx    # Stage 9: Identity (concept, quote, worship); the name is a
    │                        #   read-only line since #4874, asked on Origin. The Background
    │                        #   is Final Touches' (#5178); this stage neither reads nor
    │                        #   saves it. The stage offers no cards: the personality
    │                        #   cards it listed between the quote and worship (#5255) are
    │                        #   picked on Final Touches (#5381), and the server answers
    │                        #   `?chapter=identity` with a 400
    ├── FinalTouchesStage.tsx # Stage 10: Final Touches (#3621, #5381). In page order: the
    │                        #   personality grid, Likes, Struggles, Goals, what the held
    │                        #   cards ask, the priced enemy, the Background, the faces'
    │                        #   doors and The Introductions. The three questions the page
    │                        #   once opened with are removed everywhere (#5381 ruling 4).
    │                        #   The personality grid: an h2 (copy
    │                        #   `finaltouches_personality_heading`) over `ChapterOffers
    │                        #   chapter="personality"` as the Lineage stage's cards
    │                        #   (`layout="grid"`, three across, nothing folded), grouped by
    │                        #   the sign of `cost_per_rank` under three headings in the
    │                        #   order the server sends the cards: advantages (a price above
    │                        #   0), neutral cards (0), disadvantages (below 0). The
    │                        #   headings are copy `finaltouches_personality_advantages` /
    │                        #   `_neutral` / `_disadvantages`, printed with no count.
    │                        #   `pricing="toned"` prints a bare number, green for an
    │                        #   advantage and red for a disadvantage (owner ruling
    │                        #   2026-12-05); the legend line under the grid is copy
    │                        #   `finaltouches_personality_legend_advantage` /
    │                        #   `_disadvantage`, each sentence's first word in its tone.
    │                        #   The section is absent when staff have placed no card. No
    │                        #   card wears a "Not Yet Implemented" mark. The side panel's
    │                        #   points line reads `useShownPicks`, so it moves with a click.
    │                        #   Likes and Struggles (copy `finaltouches_likes_heading` /
    │                        #   `finaltouches_struggles_heading`, each a `HelpWord`) are
    │                        #   `finaltouches/PersonalEntries`' `QuirkSection`, saved as
    │                        #   draft_data.quirks in the stage's one PATCH. A row's name
    │                        #   ("Struggle 1"), its add button and a heading before the
    │                        #   copy loads read `@/quirks/labels` (`ENTRY_LABELS`). A card never
    │                        #   writes an entry for the player.
    │                        #   A goal (#5381) is a title, a long description, its points
    │                        #   and who can see it (the same controls as a like's);
    │                        #   there is no domain. The Goals heading reads the
    │                        #   points used out of the total ("10 / 30 goal points"). The
    │                        #   total and the most one goal may hold are the server's
    │                        #   (`draft.goal_points.total` / `.limit`), never a number in
    │                        #   this file. A new goal starts on 1 point, a points box
    │                        #   takes at most the limit, and a row with no title and no
    │                        #   description is not saved. When the server refuses the
    │                        #   stage's save, its sentence shows under the goals
    │                        #   (`updateDraft` throws an `ApiError`; a refused
    │                        #   `draft_data` is `fieldErrors.draft_data`).
    │                        #   The enemy section, its side-panel row and its note render
    │                        #   only when a held card asks `enemy` (#5255:
    │                        #   draft.final_touches_cards), headed by that card's name;
    │                        #   "Who wants you to fail" is printed nowhere and the copy key
    │                        #   `finaltouches_enemy_heading` is not read. An enemy card by
    │                        #   itself does not open the card-unlocked section.
    │                        #   After the enemy and before the faces' doors, the Background
    │                        #   (#5178, owner ruling 2026-11-17: one box for the character's
    │                        #   history, no text per life stage): an h2 "Background" and a
    │                        #   `textarea.background-text` named by it, 4000 characters,
    │                        #   an italic placeholder as its only explanation (copy
    │                        #   `finaltouches_background_heading` /
    │                        #   `finaltouches_background_placeholder`), saved in the
    │                        #   stage's one PATCH as draft_data.background and quoted on
    │                        #   Review. A second face writes its own in its door.
    │                        #   Under the goals and before the enemy, the
    │                        #   card-unlocked chapter (#4846, slice 5 of #4813): the lines
    │                        #   a held card unlocks (ChapterOffers chapter="final_touches")
    │                        #   and the prompt a held card asks (draft.final_touches_prompts;
    │                        #   `crime` is Jailbird's: a select over draft.crime_kinds and a
    │                        #   500-character line, saved as draft_data.crime in the stage's
    │                        #   one PATCH, null when no kind is picked). The asks the grant
    │                        #   sidecars raise (#4852, slice 6 of #4813: draft.final_touches_cards)
    │                        #   each get a block under the card's name: a prestige card's story
    │                        #   (500 characters, draft_data.prestige_stories keyed by card id,
    │                        #   a blank one dropped), the organization a card seats you in (a
    │                        #   select over draft.organization_choices with "None" first,
    │                        #   draft_data.organizations, null for None), Capable Mentor's line
    │                        #   naming the Path's stronger Aspect from the ask's detail (nothing
    │                        #   to answer), and a card's organization tie (#4856: a select over
    │                        #   the ask's choices with "None" first, then the kind as a
    │                        #   ChoiceRow, membership or renown; draft_data.ties keyed by card
    │                        #   id, null for None). The section is absent when no held card
    │                        #   unlocks or asks anything. The Officially dead door (#4396)
    │                        #   renders only when the prompts include officially_dead (#4856:
    │                        #   Presumed Dead's card), and a second door of the same shape,
    │                        #   "A second face", when they include alter_ego (saved as
    │                        #   draft_data.alter_ego, null when skipped); both share FaceForm.
    │                        #   A face is a name, a concept, a quote and a background; the
    │                        #   server refuses any other key, so a face read from an older
    │                        #   draft keeps only those four (`faceFromDraft`)
    ├── finaltouches/        # The entries a player writes on Final Touches (#5381)
    │   ├── PersonalEntries.tsx  # `QuirkSection`: the likes, or the struggles. Each entry
    │   │                        #   is written in place (a name and a description, named
    │   │                        #   by their placeholders, in a group named "Like 1") with
    │   │                        #   a Remove door, and "Add like" / "Add struggle" adds an
    │   │                        #   empty one; a row with no name and no description is
    │   │                        #   not saved. `EntryVisibilityControls`, also on a goal's
    │   │                        #   row: Private or Public as one joined `ChoiceRow`; a
    │   │                        #   private entry has the "Shareable" tick (`entry-mark`),
    │   │                        #   a public one a select of the four secret levels
    │   │                        #   ("Rumor: Uncommon Knowledge" first, the names from
    │   │                        #   `SECRET_LEVELS` in `@/secrets/types`) then "Well known".
    │   │                        #   A newly public entry is a rumor of Uncommon Knowledge
    │   └── entryVisibility.ts   # `PRIVATE_ENTRY` and `visibilityFromDraft`: an entry's
    │                            #   four visibility keys in the one shape the server
    │                            #   stores (`VisibilityChoice.as_draft_keys`), so the
    │                            #   stage's change check compares like with like
    ├── ReviewStage.tsx      # Stage 11: Review and submit. The whole character grouped
    ├── StepFeedback.tsx     # The Feedback button at the foot of every step and its box (#6180)
    │                        #   by stage (#5203, `reviewGroups.ts`, from `useReviewSheet`:
    │                        #   `GET .../drafts/{id}/review/`, the waiting sheet's payload
    │                        #   at any point in creation, keyed under the waiting sheet's
    │                        #   key so the same saves refresh it). Each group is a
    │                        #   `section.review-group` named by its stage; its heading and
    │                        #   each value open that stage. The kicker and the Lineage
    │                        #   group print the surname (and the tarot card on a route
    │                        #   with no family), never "Unknown". A held card shows "Rank
    │                        #   N" only when its `max_rank` is above 1, and an arrival word
    │                        #   only for bundled or carried. One list above Submit (and
    │                        #   Resubmit), `unspentItems`, names unused CG, career, skill
    │                        #   and goal points and technique picks, each a door to its
    │                        #   stage; never a blank optional answer (owner ruling
    │                        #   2026-12-09). Each row of the record opens
    │                        #   the stage that asks for its value: Age and Birthday open
    │                        #   Appearance (#5331; they opened Heritage, which asks
    │                        #   neither). There is no row for the route
    │                        #   (`selected_origin_template`): it comes with the beginning
    │                        #   since #4395 and its name is staff's, not a player's pick.
    │                        #   Status lines are short and
    │                        #   carry the first name (#5206, owner ruling 2026-11-25):
    │                        #   "<name> submitted and awaiting review.", "<name> in
    │                        #   review.", "<name> sent back for revisions.", "<name>
    │                        #   approved.", "<name> denied." / "<name> withdrawn.", with
    │                        #   no date (#5773: nothing is deleted on one). Submit and
    │                        #   Resubmit are one `SubmitDoor`, closed with the first
    │                        #   unfinished stage named beside it. A refused request
    │                        #   prints the server's reason. The submitted plate's
    │                        #   links are "Review Sheet" (the waiting sheet) then "View
    │                        #   Application"; revisions put "Review Sheet" beside Resubmit.
    │                        #   The `review_banner_submitted` copy key is no longer read.
    │                        #   In the Final Touches group it lists the draft's likes,
    │                        #   struggles and goals read-only (#5381): each entry's name,
    │                        #   who can see it (`visibilityWord`, the visibility control's
    │                        #   own words) and a goal's points, in the `stances` rows the
    │                        #   cards use, headed by `ENTRY_LABELS`. A row with no name is
    │                        #   not listed, and with no entry nothing is drawn
    ├── FinalizeForTableDialog.tsx # Player-GM direct-to-roster flow from ReviewStage (#3268)
    ├── RestartDialog.tsx    # The question before "Restart character creation" (#5203): it
    │                        #   asks for the application only while open, says a live one
    │                        #   is withdrawn, and keeps Restart disabled until it knows
    ├── TraditionPicker.tsx  # Traditions as entries — mounted inside gift/TraditionStep; each
    │                        #   entry names the affinity skills it teaches ("Teaches Reflection
    │                        #   and Heroism", from `taught_skill_names`, #5326)
    ├── PerspectivesPanel.tsx # "On {subject}" shop-window opinions; renders as margin
    │                        #   notes in HeritageStage and inside the chosen tradition's
    │                        #   entry in TraditionPicker (#3281, #3630)
    ├── gift/                # GiftStage funnel steps (#2426 Task 10)
    │   ├── TraditionStep.tsx    # Wraps TraditionPicker
    │   ├── StrengthStep.tsx     # The Resonance step body (#5231): the feeling cards, the
    │   │                        #   three answers about others, the second cards, and the
    │   │                        #   balance slider beside the night plate holding
    │   │                        #   `AuraSwirl` (`@/magic/components`); words from the
    │   │                        #   `gift_strength_*` CG explanation keys; each affinity's
    │   │                        #   staff-written description (`affinities` prop, from
    │   │                        #   `useAffinities`) sits above the question for its
    │   │                        #   cards, nothing while it is blank (#5293)
    │   ├── GiftSelector.tsx     # Gifts as entries (GET .../gifts/?draft_id=); a Gift the
    │   │                        #   Tradition favors is tagged "+10 training" (#4659); a
    │   │                        #   list of one arrives open (#5204)
    │   ├── MagicTrainingBlock.tsx # Body of GiftStage's own "Training from <Tradition>"
    │   │                        #   funnel step (#4659), after the Resonance step, gated on
    │   │                        #   a Gift and a resonance (its bonuses read both), open
    │   │                        #   until the pool is spent exactly: the breakdown
    │   │                        #   ("<distinction>, rank N" sources, the rank only when
    │   │                        #   `show_rank`; "Fits:" bonuses,
    │   │                        #   total), a "Spend all of it" ledger flagged when under or
    │   │                        #   over, and a StatRow per Magic skill writing
    │   │                        #   draft_data.magic_skills. A row reads the skill's rating,
    │   │                        #   `base + value` (#5394): `value` is the points spent and
    │   │                        #   `base` where the skill starts, 10 for the Path's skill
    │   │                        #   and 0 for the rest. The Path's skill reads 10 before any
    │   │                        #   spend, cannot go under it, and takes `max - base`
    │   │                        #   points; only the points spent are saved. The step is
    │   │                        #   absent with no training and nothing allocated
    │   │                        #   (`magicTraining.ts`)
    │   ├── StyleStep.tsx        # The fighting style step (#4921), after the Resonance and
    │   │                        #   only for a Tradition that teaches a style (GET
    │   │                        #   .../combat-styles/?draft_id=): each style's defense style,
    │   │                        #   description and an Attacks/Defends profile read in the
    │   │                        #   closed entry (Entry's `profile` slot; the lines in
    │   │                        #   `styleLines.ts`), never its vows; saves
    │   │                        #   selected_combat_style_id. The training step waits on it
    │   ├── TechniqueSelector.tsx # Technique catalog, grouped by category, budget-capped;
    │   │                        #   no counter and no "Pool" tag, "Choose up to N
    │   │                        #   techniques" only when N is more than one, and a list
    │   │                        #   of one arrives open (#5204)
    │   ├── GlimpseSection.tsx   # CG state binder for the Glimpse (#2427, #5292): draft
    │   │                        #   reads, updateDraft writes (draft_data.glimpse_tag_ids,
    │   │                        #   draft_data.glimpse_memory), the copy query. Under
    │   │                        #   GiftStage's heading it prints the owner's paragraph
    │   │                        #   (copy `glimpse_intro`) and the three ways in (copy
    │   │                        #   `glimpse_way_now` / `_none` / `_later`), one always
    │   │                        #   chosen; "Skip for now" is gone. The way plus the
    │   │                        #   blackout tick are `glimpse_memory` (remembered,
    │   │                        #   blacked_out, no_memory, later). With no memory or
    │   │                        #   later no part is drawn and one line says what the
    │   │                        #   choice means; a beginning with `no_glimpse_memory`
    │   │                        #   shows no ways. Answers and the story stay in the
    │   │                        #   draft when not asked. Prose stays on GiftStage's
    │   │                        #   register('glimpse_story'). Renders `GlimpseAxes`,
    │   │                        #   not the shared `GlimpseFlow` (the sheet's editor's)
    │   ├── glimpseParts.ts      # AXIS_DISPLAY_NAME and draftGlimpseMemory(draft): what
    │   │                        #   the two components and the stage's side panel share
    │   └── GlimpseAxes.tsx      # CG-only folio-grammar layout for the Glimpse (#3675 fix
    │                            #   round 1, #5191, #5292): one `fieldset.field.part` per
    │                            #   part, all visible at once. A part is headed by its
    │                            #   name as a ruled heading in the larger style (copy
    │                            #   `glimpse_axis_<axis>_chip`); under it the part's
    │                            #   explanation (`p.explain`, copy
    │                            #   `glimpse_axis_<axis>_explanation`) or, while that has
    │                            #   no row, the muted italic `.lead-in` of #5191 (copy
    │                            #   `glimpse_axis_<axis>_lead_in`). Its answers are the
    │                            #   life page's cards, `ul.stances.grid.pair.oneof` of
    │                            #   `button.stance`, two across (one on a phone). Every
    │                            #   part takes one answer (`AXIS_STEPS`, every `multi`
    │                            #   false): round marks, a second pick replaces the
    │                            #   first; `nextAxisSelection` still holds the rule for a
    │                            #   part set to take several. An answer that gives a
    │                            #   card prints it on itself (`.bonus`: `.card-name` and
    │                            #   the card's `effect_line`, from the tag's `offers[0]`);
    │                            #   choosing the answer takes the card, free, and there
    │                            #   is no `ChapterOffers` block, heading or price under
    │                            #   it. Between Trigger and The Reflection sits the
    │                            #   blackout (`ul.stances.grid.blackout`, a square
    │                            #   toggle, copy `glimpse_blackout_label` / `_text`);
    │                            #   ticked, the parts with `lostInBlackout` are not
    │                            #   drawn. The retired keys `glimpse_offers_heading*`,
    │                            #   `glimpse_axis_<axis>_prompt` and `glimpse_choose_one`
    │                            #   are not read.
    └── lineage/             # LineageStage subsections (#3617, #3648, #4395)
        ├── (KinRows.tsx retired, #5102) The named parents' fates (#4870) are a select
        │                         #   under each parent's gender in LineageStage
        │                         #   (ParentFateRow; draft_data.line_parent_fate /
        │                         #   other_parent_fate)
        ├── LifeGrids.tsx         # The life in folds (#4874, slice 9 of #4813, built
        │                         #   against the demo): one fold per stage (heading + "N of
        │                         #   M" or Unknown) and one section per beat inside. Every
        │                         #   stage and section is open on arrival and each folds by
        │                         #   itself (owner ruling 2026-11-16, #5160: "everything
        │                         #   should start as expanded"; no one-open-at-a-time). A
        │                         #   closed section reads its answers with signed points or
        │                         #   the prompt with the first name; an open one prints the
        │                         #   prompt in its body only. A section has no Next of
        │                         #   its own (#5201): its fold arrow closes it and the
        │                         #   page's Next is the only Next;
        │                         #   every grid ends on an Amnesiac card (#5102: no cost, not a
        │                         #   distinction, copy life_amnesiac_name/_text) that marks
        │                         #   its own beat unknown; the secret marks under a grid, the Cover story box
        │                         #   on a one-of row (the no-cost card is saved as the cover when
        │                         #   the secret is marked, until a click on another card;
        │                         #   clicking the real pick drops both)
        │                         #   and a cover select on an any row; a figure's name input
        │                         #   on a picked person card; no free-text box about the
        │                         #   life (#5178: the Background Notes of #5160 and the
        │                         #   Recent History box are removed, and their copy keys
        │                         #   are not read; the Background is one box on Final
        │                         #   Touches); the list of choices,
        │                         #   sent to the slot under the chapter's "Selections"
        │                         #   (#5148). The life ends on its last stage: no count
        │                         #   line and no paragraph of the picks (#5201).
        │                         #   Earlier shape, still true underneath: grids by stage
        │                         #   (#4395, the #4124 beats):
        │                         #   one block per stage the beginning offers (a struck
        │                         #   stage is absent), each beat a `ChapterOffers`
        │                         #   `layout="grid"` of its `backgrounds` offers picked
        │                         #   straight from the cards, the pick line from the
        │                         #   entry's `allowance` ("pick any", "pick up to N"; none
        │                         #   on a one-of row, and none on a beat whose
        │                         #   `allowance_is_points` is on, where the beat's own
        │                         #   prompt says the career-point allowance and a second
        │                         #   line said it twice, #5331; #4829: a ranked
        │                         #   card shows pips, `ChapterOffers` `pointsPicks`),
        │                         #   a line of the player's own once a card
        │                         #   is picked. A beginning that
        │                         #   strikes every stage shows its struck_stages_text
        │                         #   where the stages would be and nothing else, with no
        │                         #   footer. Replaces BeatsBlock. The suggested life
        │                         #   (#4867, slice 7 of #4813): once the beats load, an
        │                         #   effect calls useLoadDefaultLife when the draft has a
        │                         #   beginning its draft_data.life_loaded_for stamp does
        │                         #   not name (a ref stops a second call per mount; the
        │                         #   server's stamp is the durable guard). Clearing the
        │                         #   life is LineagePageTurn's door, not a button here
        │                         #   (#5146). Both hooks replace the draft cache and
        │                         #   refetch the distinctions, beats, Backgrounds offers
        │                         #   and CG points.
        ├── LineagePageTurn.tsx   # The foot of the Lineage stage (#5146): PageTurn with
        │                         #   "Restart: Clear All Choices" between Back and Next
        │                         #   (copy `life_restart_label`; the retired key
        │                         #   `beats_start_blank` is not read). It opens a
        │                         #   ConfirmDialog saying what goes and what stays, and
        │                         #   calls useClearLife on confirm; the door is disabled
        │                         #   while a load or a clear of the life is in flight
        │                         #   (`lifeMutationKey`). Mounted by CharacterCreationPage
        ├── UpbringingPrompts.tsx # Route prompts; `scope: 'any'` renders the pick-lists
        │                         #   asked on every path (a general write-in never
        │                         #   renders, #4395), `scope: 'path'` renders below the
        │                         #   family block, scoped to the resolved family path;
        │                         #   write-in ->
        │                         #   draft_data.origin_slots, pick-list ->
        │                         #   draft_data.origin_choices, priced off influence.
        │                         #   Each priced answer prints an `offers X` / `bundles Y`
        │                         #   line off its own `AnswerOffer[]` (#3675 Task 14); the
        │                         #   CHOSEN answer alone, when it carries a CHOICE offer,
        │                         #   mounts a `ChapterOffers` block right after the answers
        │                         #   list (`chapter="lineage"`, filtered to its own choice's
        │                         #   `offer_id`s - never by name/label, #3676 - `className=
        │                         #   "conditional"` merged onto ChapterOffers's own `.field`,
        │                         #   its bundled offers passed through as locked stances). A card
        │                         #   the route closes is absent and named nowhere (#4979).
        ├── FamilyPathSection.tsx # Path picker (when the Upbringing allows more than
        │                         #   one) plus the claim/name/none path UI; renders
        │                         #   FamilyTemplateForm (name path), VacancyPicker
        │                         #   (claim path's kin Vacancies), ServicePanel (any
        │                         #   path's retainer Vacancies), InheritedFactsPanel
        │                         #   (claim path). Reads the Upbringing's `parentage`
        │                         #   (#4024): `unknown` renders only the tarot ritual
        │                         #   (under copy `tarot_no_parents_intro`) and Service,
        │                         #   no family heading or parents card; a route whose
        │                         #   only path is "no family" prints no family heading
        │                         #   either (#5331: production words it "Select a
        │                         #   Family:", which stood over the ritual alone); `adoptive`
        │                         #   heads the section `adoptive_family_heading` and
        │                         #   titles the parents card "Adoptive parents".
        │                         #   Path labels are "An established family" / "Your
        │                         #   own family" / "No family"; with the first two
        │                         #   offered and none chosen, your own is open by default.
        │                         #   Since #5130 the claim path lists only families with
        │                         #   `has_open_seat` (plus the one the draft holds), shows
        │                         #   the seat picker under the Vacancy heading, and never
        │                         #   the parents card (a seat's parents are staff's).
        │                         #   Since #6163 a house-allowing claim path opens on
        │                         #   Pick a Family (the definer's first step); a joined
        │                         #   family shows its tree (`KinTreeGraph`) and places
        ├── HousesOverview.tsx    # Pick a Family (#6163): the realm's lands as cards
        │                         #   under the land each is sworn to (one card for a
        │                         #   county's unnamed baronies), a house's characters and
        │                         #   the free lands counted, a panel to "Join House X"
        │                         #   or "Customize" a free land, and a row for houses
        │                         #   with characters and no land. Its paragraph is the
        │                         #   `family_overview_intro` copy row, drawn only when set
        ├── FamilyTemplateForm.tsx # Aspect-pick + features form for a Family Template,
        │                         #   used by the name path (#3648); the claim path's
        │                         #   own charter form is
        │                         #   `almanach/definer/DefinerHouseChapter.tsx` (#3983
        │                         #   Plan B)
        ├── VacancyPicker.tsx     # Renders reachable Vacancies (description, importance,
        │                         #   presumed importance, price, remaining) for pick
        ├── ServicePanel.tsx      # Retainer Vacancies reachable from this Upbringing,
        │                         #   grouped by house, shown on any resolved path
        └── InheritedFactsPanel.tsx # Read-only aspects/features/liege facet panel for a
                                  #   claimed staff family (#3648)
```

## ChapterOffers, the life page's props (#4874)

`ChapterOffers` (`components/offers/`) grew five props for the life page and keeps every
default for the other chapters. A `layout="grid"` card (the life page's only layout) reads
the distinction's description under its name, not the offer's `player_line` (#5099).
`groupBy` splits a grid under `.group-h` headings
("Group (count)", the ungrouped cards last); `pricing="signed"` prints a grid card's price
as a bare `−N`/`+N` in its bottom-left corner and nothing on a free card; `terms` builds the
mechanics line from `offer.effects`. An effect whose term has a definition is one
`button.effect` holding its number and its underlined `.term` (#5206): it shows one
`.popover` through a portal to `body` with the definition from the response's `terms`,
while the pointer or the keyboard focus is on it; a click or tap pins it open, and Escape,
a scroll or any other click closes it (#5148). A button is laid out as one piece, so an
effect too long for the rest of its line starts the next one and never splits from its
number. The button and its box are `components/term/DefinedTerm.tsx` (`TermButton`,
`TermPopover`) with `useTermPopover`, shared with the sheet's Bonuses band (#5206). A
term whose definition is blank is plain text with no underline; `interceptPick` runs before a click
changes a pick and `coverOfferId` draws that card dashed (the cover flow);
`secretOfferIds`/`wordSecret`/`wordCover` label the secret pick and the cover on the cards.
`pair` (#5255) puts a grid two across in the reading column (`.stances.grid.pair`, the
Glimpse's rule) with four cards at rest where the others show three, and a grid folded
under "See N more" keeps its cards. No stage passes `pair` since the personality cards
moved to Final Touches (#5381).

The personality grid on Final Touches (#5381) adds two props. `pricing="toned"` prints a
grid card's price as a bare number in the tone of what the card is: `.advantage` (green,
`--cg-award`) when the price is above 0, `.disadvantage` (red, `--cg-disadvantage`, with
its own value on the dark ground) when it is below, and `.neutral` with a `0` for a free
card. `groupHeading(group, count)` draws a group's heading in place of "Group (count)",
so a caller prints its own words for a group's key and wraps them in `HelpWord`.

## A card is a box picked by its name (#5206)

## Staff reword a card where it is shown (#5654)

With the Edit switch on (`HelpEditSwitch`, staff only), every card `ChapterOffers` draws
carries an Edit mark (`CardEditMark`, a `button.help-edit-mark` beside the name's button,
above the card's cover: `.interview .stance .help-edit-mark` in `cg.css`). It opens
`CardWordsEditor` (`@/help/CardWordsEditor`) in the help panel on the card's distinction:
its name, its description, and each effect's words and hover text. An effect's words are its
modifier target's, so rewording one rewords every card with that effect. The editor reloads
the page's offers, the Review stage's sheet and the draft's picks after a save. An offer
line's own name and line (what a list-layout card shows under its name) are not in it.
Details: `docs/systems/help.md`.

## The cards follow the answers that open them (#5292)

An answer opens and closes cards on the server with the draft save, not through a card
pick, and the draft lets go of a card whose answer is gone. Which answers do that is the
server's rule (`offers.py`), so the page keeps no list of them: `useUpdateDraft` reads the
held cards (`distinctionKeys.draftDistinctions`, from their own endpoint: the draft's stored
picks lack `max_rank` and, when old, the lists the page iterates) and every chapter's offers
again after every draft save. `useSelectTradition` does the
same, and restarting the life or loading the suggested one reads every chapter's offers
again too. A card kept on the page after the draft let it go is sent along with the next
pick, and the server refuses that whole save. A refused save of the picks reads both lists
again. An enemy's reason is saved when a field is left or the stage changes, so its cards
show from then. The Gift stage's side
panel (`glimpseRailRows` in `GiftStage.tsx`) lists one row for each part that gives a card
(the card's name, "no card", the panel's "not yet chosen", or "not asked") and one for a
marking card ("held"), from `glimpse_cards` on the Glimpse chapter's offers; for an
answer picked since that list was read the card printed on the answer stands in. No row carries a price.

## A card click shows at once (#5134)

`useSyncDistinctions` (`@/hooks/useDistinctions`) saves the draft's whole pick list and
returns the mutation plus `pendingEntries`: the picks a save in flight is writing for that
draft, from this grid or any other on the page (every instance shares one mutation key;
`usePendingSync` reads it), null when none is. While it is set, `ChapterOffers` reads a
card's rank from it, so the clicked card is picked and an exclusive sibling let go before
the server answers; a card held some other way than by choice (bundled, carried) is in no
save and keeps its rank. Every grid's cards and the schooling stances are disabled until
the save answers: a second save would be built from the list the first is replacing. The
save's answer is put in the draft-distinctions cache as it stands, with no second request;
the draft, the purse and the offers are still refetched.

## The points move with the click (#5141)

On a page that has distinction cards, anything that prints the draft's CG points or lists
its picks reads `useShownPicks(draft)` (`useShownPicks.ts`), never `draft.cg_points_spent`
or the saved list directly: the life page's ledger, the Lineage stage's "CG points" row,
the Gift summary. It
returns `picks`, `spent` and `remaining`. With no save in flight those are the saved list
and the server's own totals. With one, `shownPicks` (`offers/syncHelpers.ts`) lays the
save's rows over the saved list (a pick left out is let go, a changed rank is re-priced
from the price the server charged per rank, a new pick is priced from its cached offer) and
the totals are re-priced: the draft's total, less the prices in `draft_data.distinctions`
(the list the server added its total up from, in the same response), plus the prices in
the list shown. When the save answers, `useSyncDistinctions` writes its list and the
re-priced totals into the cached draft at once; the draft fetch that follows replaces
them with the server's figures. A failed save shows the old totals again. A test that
mocks `@/hooks/useDistinctions` and renders one of these must give the mock a
`usePendingSync`.

The life page prints one points line, the "CG points: N of M spent" row of the panel
every stage shows (#5148); the ledger box and its Starting, Spent, Gained and Remaining
lines are gone.

## The spread follows the window (#5144)

`.interview-grid` runs the width of the window up to 120rem, a 1920px window. The contents
rail is its left column on every stage, and the chapter's own rail is the last column of
`.chapter`. A stage that is a reading column stops at 96rem, so its rails stay beside the
column on a large monitor (#6195).

- A stage's rail is its `aside`: the "Selections" record (`RecordRail`) and the
  stage's notes. Every stage shows the same record (owner ruling 2026-11-16, #5148:
  stage 3 "should appear identical to the other stages, and then just have the choices
  under it"). A stage that needs a list of its own in the panel does not replace the
  record: it gives `ChapterLeaf` `railSlot`, which keeps an empty `.rail-slot` at the foot
  of the `aside`, and a component deep inside the stage reads `useChapterRail()` and
  portals its list into the element it returns (null where there is no slot, and the list
  then renders where it is written). The life page's choices do this.
- A `railSlot` leaf (`.chapter-grids`) takes all the room; its grids widen by container
  query and its prose keeps 68ch. A leaf given `grids` takes the room the same way with
  no slot in the panel: Final Touches passes it when it has personality cards to show
  (#5630). Its grid block (`.personality-spread`) is a container and its cards take the
  life's steps, and every other direct child of the leaf keeps 38rem at the left edge
  (one `:where` rule keyed on the block, so a part with a narrower cap keeps its own).
  With no card placed the stage is a reading leaf. Every other leaf keeps a 38rem reading
  column midway between the rails. To let a stage use the width, give it a layout that does (columns of
  entries, statistics side by side) and lift its cap; do not stretch a single column,
  which puts a row's name a screen-width from its controls.
- The life's cards follow the life's own width, not the window's (`.leafwrap > .life` is
  a container): one across under 30rem of life, two from 30rem, three from 46rem and more
  above (#5200; they were two across at any width under 46rem, and on a phone a card's
  name ran out of its box and the page scrolled sideways). A card's text column is
  `minmax(0, 1fr)` and its name wraps anywhere, so a long name cannot push a card past
  its cell at any width.
- Under 74rem of window every stage's panel drops under the leaf, the life page's too.
  From 74rem the panel is sticky at any window height, and scrolls inside itself when it is
  taller than the window (#6195): an attribute's description shows in it.

## An element drawn through a portal is outside `.interview` (#5148)

## Striking features (#5283)

`appearance/StrikingFeatures` is one block under the features and the markings: a heading,
the draft's rows and one button, "Add a striking feature". A row is a feature, a quality
(Alluring, Menacing, Majestic) and the player's description of the feature, with a remove
mark. Owner rulings 2026-11-22: the first row is free and each one after it costs 1 CG
point, the price is said only in the hover on the button ("Each additional striking feature
after the first costs 1 CG point", also shown on keyboard focus), and there is no counter
and there are no tiers.

- The rows are `draft.striking_features` and the qualities on offer are
  `draft.striking_qualities`; with no quality and no row the block renders nothing. A row is
  written through `createStrikingFeature` / `updateStrikingFeature` /
  `deleteStrikingFeature` (`api.ts`, `draft-striking-features/`). When a save answers, the
  block writes the new rows and the re-priced points into the cached draft
  (`strikingFeatureCost`), then asks for the draft again. While a save is in flight the
  rows take no second change.
- The Appearance stage hands the block the features a row can sit on: a trait that has an
  option chosen (a feature with no value cannot be striking) and every marking. A feature
  that holds all three qualities is not offered, and a quality a feature holds is not
  offered on it again. A new row prefers a feature no row names yet. In the row's list a
  marking reads with its kind and region, "Seam (scar, face)" (`optionLabel`); the side
  panel and the row's own name use the marking's name alone.
- The description belongs to the feature, not the row. A trait's is
  `draft_data.form_trait_descriptors[trait]`, saved through the draft when the field is
  left; a marking's is the marking's own description, saved through `updateDraftMarking`.
  The first row on a feature carries the field (its empty text reads `<description>`), a
  later row on it shows the same words greyed as they are typed, and removing the first row
  hands the field to the next.
- `onTraitLeft` fires when the last row comes off a trait, and the Appearance stage then
  lets go of a color only a trait with a striking feature may hold.
- Striking features are not picks. Their points are in the draft's own total, and
  `useShownPicks` re-prices only the cards (`picksCost`).

A draft fixture needs `striking_features` and `striking_qualities`; `createMockDraft` gives
no rows and the three qualities.

The Gift stage's one typed field is the Glimpse story; the motif and its facets are
defined after creation (#5204). The Resonance step
stays open once the player picks in it this visit (`resonancePicked` in `GiftStage`): one
feeling completes the step, with its second question and slider still to answer. The
Anima Check step, which did the same for its ritual name, is gone (#5394).

## Key Features

- **Free navigation**: All stages clickable, incomplete stages show warning badge
- **Real-time validation**: Stage completion tracked, submit blocked until all required stages complete
- **Folio primitives** (entries, instrument frames, fields, choice rows) now back Origin,
  Heritage, Path, Gift, Attributes & Skills, Appearance, Identity, Final Touches, and Review;
  Lineage alone still carries the pre-Folio card/badge markup, pending Plan C (#3630).
  `SkillsSection`, mounted inside AttributesStage's frame, still uses the shadcn Accordion for
  its per-skill specialization panels. The Distinctions stage is retired (#3675): every
  chapter now offers its own distinctions through `ChapterOffers` instead.
- Interface chrome is OOC and plain (stages, Next/Back, Select/Selected); in-character text is confined to
  realm/codex prose and the player's own words; the game never speaks for the player (#3540)
- **Staff-only features**: "Add to Roster" button visible only to staff
- **Player-GM direct-to-roster (#3268)**: a non-staff account that owns at least one active
  GM-role table sees a "Finalize for a Table" button beside Submit, gated by the same
  completeness condition. Opens `FinalizeForTableDialog` — picks the target table, names a
  story, and finalizes onto that table's Available roster (`POST .../finalize-gm/`) without
  going through staff review.

## API Endpoints Used

- `GET /api/character-creation/starting-areas/` - List accessible areas
- `GET /api/character-creation/species/` - List species (filtered)
- `GET /api/character-creation/families/?area_id=&kind=` - List families, optionally
  filtered by area and one or more `FamilyKind` ids (the claimed-path Upbringing's
  `claimable_kind_ids`, #3617)
- `GET /api/roster/families/{id}/slots/` - The claimed family's open seats and counted
  openings, each seat with its `head_relation`, plus the house head's `head_name` (#5130)
- `GET /api/character-creation/can-create/` - Check eligibility
- `GET /api/character-creation/drafts/` - List user's drafts (returns array with 0-1 items)
- `POST /api/character-creation/drafts/` - Create new draft
- `GET/PATCH/DELETE /api/character-creation/drafts/{id}/` - Draft detail operations
- `GET /api/character-creation/gifts/?draft_id=X` - List gifts pickable for the draft's tradition + path.
  `useCGGifts(draftId, pathId, traditionId)` keys the cached list on all three
  (`characterCreationKeys.cgGiftsFor`, which starts with `cgGifts(draftId)`), so a change of
  path or tradition asks again (#5198)
- `GET /api/character-creation/technique-options/?draft_id=X&gift_id=Y` - List technique options (pool ∪ tradition grant) for the chosen gift
- `GET /api/character-creation/combat-styles/?draft_id=X` - The combat styles the draft's Tradition teaches, with how each attacks and defends (#4921)
- `GET /api/magic/resonances/` - Every Resonance with its `affinity_name`, unpaginated (the Gift
  stage's Resonance step; `GET /api/magic/affinities/` lists the Affinities, #4665)
- `GET /api/character-creation/glimpse-tags/` - List the active glimpse tag catalog (guided Glimpse flow, #2427)
- `GET /api/character-creation/form-options/{species_id}/?draft=X` - Trait palettes (`{traits, inherited}`; traits carry `is_required`, `?draft=` appends cross-line option groups from the draft's parents, #2815)
- `POST /api/character-creation/drafts/{id}/submit/` - Submit for review
- `POST /api/character-creation/drafts/{id}/add-to-roster/` - Staff direct add
- `POST /api/character-creation/drafts/{id}/finalize-gm/` - Player-GM direct-to-roster for a
  table they own (`target_table`, `story_title`, optional `story_description`) (#3268)
- `GET /api/character-creation/drafts/{id}/sheet/` - The waiting sheet (#5206): the draft's
  account and staff, while the application is submitted, in review or sent back; 404
  otherwise (`fetchWaitingSheet` returns null)
- `GET /api/character-creation/drafts/{id}/review/` - The same payload at any point in
  creation, for Review (#5203, `fetchReviewSheet`)
- `DELETE /api/character-creation/drafts/{id}/` - Restart: withdraws a live application
  first (#5203); the restart dialog says so when there is one. The page asks for the
  application only while that dialog is open, and Restart waits for the answer
- `GET /api/character-creation/drafts/{id}/beats/` - The life's beats as this draft meets
  them (#4124, #4395: each with its `allowance`); the `backgrounds` offers come through
  `GET /api/character-creation/drafts/{id}/offers/?chapter=backgrounds` (#4872: each offer
  carries its `group`, `asks_figure_name` and `effects` with magnitudes; the response's
  `terms` give each lever's definition for the term popovers)
- `GET /api/character-creation/beginnings/{id}/perspectives/` - A beginning's shop-window
  perspective entries, ungated by codex knowledge (ADR-0224, #3281)
- `GET /api/character-creation/traditions/{id}/perspectives/` - Same, for a tradition
  (ADR-0224, #3281)

## Route

`/characters/create` - Main character creation page
`/characters/create/sheet` - The waiting sheet (#5206), `?draft=<id>` for staff

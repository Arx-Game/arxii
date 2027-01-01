# Character Creation & Identity

## Built (2026-12-31, #6163: Pick a Family, the houses of a realm on one screen)

Before this, a player choosing a noble family saw a grid of house cards and, under it, the
house builder's own list of lands. Nothing showed where a house stood in its realm or which
houses had a character to take. Now the claim
path opens on Pick a Family: the realm drawn from its top land down, each card saying how many
characters its house can still seat and how many lands under it are free for a new house. A
name with text shows a short line on the mouse and its long text on a click. "Join House X"
shows the house's family tree above its places. "Customize" on a free land holds it (#6162)
and opens the house builder at naming the house; a county's unnamed baronies are one card.
The functions are in the Lineage step section of
[character_creation.md](../systems/character_creation.md), "Pick a Family".

**Owed on production:** the paragraph above the cards is the `family_overview_intro` text,
written by staff with the Edit switch on the Lineage stage. Until then the screen has no
paragraph, and the Required content page lists it.

**Left out:** the standing bar the old house card drew, a count on the barony card, and any
group-application rule for a duchy (the Upbringing's claim tier still decides what is free).

## Built (2026-12-31, #6162: a pick in the Lineage stage is held for its application)

Before this, two players could each write a whole application for the same named slot or the
same land, and the loser learned at approval. Now a pick (`claimed_kin_slot`, `claimed_kin_pool`,
`selected_vacancy`, or the new `claimed_title`) is held for the application that made it.
Other players are not offered it, and counts read lower for a pool or a counted opening. There
is no "Reserved" marker. A player's hold ends after seven days without activity.
The player's own requests write `CharacterDraft.last_active_on`, and a staff save never does.
A staff account's hold never ends by time, and the week does not run while staff have the
application. A denied or withdrawn application frees its pick, a filed house's land included. A player who comes back
to a taken pick reads the game's existing line on the Lineage stage, which also blocks submit.
The rule lives in `world/character_creation/holds.py`; the Lineage step section of
[character_creation.md](../systems/character_creation.md) has the functions and the reads that
use it. See ADR-6162, which amends ADR-0314, ADR-0273 and ADR-5130. Finalize's checks stay as
the last guard.

**Left out:** a staff button that releases another player's hold, a message to a player whose
hold ended, a waiting list for a held place, and any marker that names who holds a pick.

## Built (2026-12-12, #5317: a card that changes a statistic or a skill is counted once)

Previously a card's effect on a statistic or a skill counted twice. Character creation added
it to the statistics points a player places, and approval also wrote it as a modifier on the
sheet. A skill bonus widened the statistics budget too, because skill targets sit in the same
`stat` category. Now the budget is 350, plus the species' bonuses, plus the points a card buys
through the `attribute_free_points` target (`CharacterDraft.free_stat_points`). A card's effect
on a statistic or a skill is a modifier on the sheet and nothing else. The Attributes stage no
longer prints a card's number beside a statistic. The card shows its effect, and the sheet
shows it on the statistic and on the Bonuses band.

The owner's direction (2026-11-26) is that a card gives its bonus on an aspect or a kind of
check, never on a statistic or a skill, with one exception ruled on 2026-12-09: a lifelong
flaw may lower a statistic. So a new card of this kind is flagged and not refused. The Required
content dashboard has a row, "Cards that change a statistic or a skill", that lists every such
effect on an active card with a link to the card.

Not built: moving the existing cards. Production held 18 such effects on 15 cards on
2026-12-12, and which aspect or check each one becomes is the owner's to write (#5341).
Details: `docs/systems/character_creation.md`, `docs/systems/mechanics.md`.

## Built (2026-12-05, #5381: Final Touches offers personality cards in one grid, and a player writes likes, struggles and goals)

Owner rulings 2026-11-28 to 2026-12-05. Previously Final Touches opened with three open
questions and the personality cards sat on the Identity stage. The owner: the questions
"are such big questions they are more likely to intimidate someone", and the purpose is to
"let someone add depth to their character layer by layer". Now the page gives a player a
few concrete choices to build on, and nothing on it asks an open question.

- **The three questions are removed everywhere.** `Profile.never_do`, `protect` and `fear`
  are gone (migration 0126; no profile on production held an answer), with their draft
  keys, the sheet's three keys, the telnet `sheet` lines and the same three fields of a
  cover persona's guise sheet. The owner may bring them back later.
- **One grid of personality cards.** Final Touches shows the cards in the grid the Lineage
  stage uses, under three headings: advantages, neutral cards and disadvantages. An
  advantage's price is green and a disadvantage's is red. The grid reads one offer chapter,
  `personality`, which replaced the `actors_sheet` and `identity` chapters. The Identity
  stage offers no card. Staff place a card with the Distinction list's "Offer in the
  personality grid" action or the Builder's `personality` paste token (ADR-5381-H).
- **Likes and Struggles.** Under the grid a player writes likes and struggles in their own
  words. Each has a name and a description of any length and no point value. A card never
  writes one for the player. Both are new (`world/quirks`), and a player adds and changes them in
  play with no limit.
- **What the two kinds are called.** The negative quirk is a Struggle; the owner renamed it
  from "Hang-up" on 2026-12-05. The names of a like, a struggle and a goal are written once
  on the server (`EntryNames` in `world/secrets/constants.py`) and once on the web
  (`frontend/src/quirks/labels.ts`), and every label, sentence and telnet word that names a
  kind is built from those rows, so another rename is a change to one row on each side
  (ADR-5381-I).
- **Goals without domains.** A goal is a title, a long description and its points. Goal
  domains, the once-a-week limit on moving points and the unused `GoalInstance` are gone.
  An active goal holds at least 1 point and at most the limit for one goal. Active goals
  together hold at most the character's total. The server checks both rules in the draft,
  at finalize and in play. Both numbers start at 30 and a card can change either. The
  heading shows the points used of the total. Before this no goal could be saved in
  creation on production, because every goal needed a goal domain and none existed.
- **Goals are one list (owner ruling 2026-12-06).** Previously a goal was short term or
  long term, numbered within each, and Final Touches had two groups with an add button
  each. Now a character's goals are one numbered list with one "Add goal" button, and a
  goal is named by its number in play. `CharacterGoal.horizon` is removed (migrations 0130
  to 0132, which renumber each character's goals with the short term ones first).
- **Who can see an entry.** A like, a struggle and a goal are each Private or Public. A
  private entry may be marked "Shareable" (a flag only: sharing with a chosen reader is
  #4113). A public entry is a rumor, at one of the four secret levels the player picks,
  or is well known. Finalize writes the entries and each rumor's secret once the character
  stands in its start room (ADR-5381-D).
- **The waiting sheet** shows the same likes, struggles and goals as the finished sheet,
  and lists each rumor among the character's own secrets.

Owed on production (in #5341): an offer line on the personality chapter for each card (the
grid and its heading are hidden while no card is placed), the cards themselves and their
effects, and help entries for Likes, Struggles, Goals and Reveries. Copy the owner has not
written yet: the three group headings and the two legend sentences of the grid (seeded as
placeholders), `finaltouches_intro`, which still reads "Questions for the character", the
chapter title `finaltouches_heading`, which still reads "Actor's Sheet", and
`finaltouches_how_note`, which still describes "a pool of thirty".

Not built: a "Not Yet Implemented" mark on a card (the owner dropped it; the two addiction
cards are takeable and do nothing until #5427), a card that starts an entry as legendary,
and sharing an entry with a chosen reader (#4113). What a player does with these entries
in play is in `docs/roadmap/character-progression.md`, "Goals, quirks and reveries".
Details: `docs/systems/character_creation.md`, `docs/systems/quirks.md`,
`docs/systems/goals.md`, ADR-5381-D and ADR-5381-H.

## Built (2026-12-12, #5204: the Magic stage asks for no motif, and a list of one arrives open)

Owner rulings 2026-11-18 and 2026-12-12. Previously the Magic stage held a Motif box and a
facets control under its funnel, and a draft carried a motif text and up to five facet
picks. Now the motif and its facets are defined after creation, on the sheet's Magic tab.
Nothing leads a new character there yet; the motif was left out of #5210 by ruling.

- **The Motif box and the facets control are gone from the stage.** The funnel is followed
  by the Glimpse. The draft keys `motif_description` and `selected_gift_facet_ids` are
  gone, and Review lists no Motif line.
- **Approval still gives the character a Motif that holds the lead resonance,** because a
  technique's perks need it. It ties no facets, and creation offers no perk that needs a
  facet; that perk is bought in play once the facet is tied.
- **A list of one arrives open.** Where a stage lists exactly one city, beginning, species,
  Path, tradition, gift or technique, the entry shows its description on arrival and its
  Select button takes one click. Nothing is selected for the player.
- **Words taken from the code left the page:** the "Pool" tag on a technique, the "0 of 1
  chosen" line (the step and the side panel now name the chosen techniques), and the note
  that techniques "are capped at 1 pick". A character who may take more than one technique
  reads "Choose up to 2 techniques".
- **Not changed:** the resonance step, which the owner and TehomCD are still rethinking.

## Built (2026-12-02, #5394: the Path card names the stat and skill of the magic check, the Path's skill starts at 10, and the Anima Check leaves creation)

Owner rulings 2026-12-01 and 2026-12-02. Previously the Magic stage ended with the Anima Check:
the player chose a stat and a skill and named a ritual, and every technique she used rolled that
pair. Now creation asks for none of the three. "the anima check that is in CG is dated and is no
longer used", and "someone in CG would pick Path of Steel which has stamina as the path's stat,
and manifestation as its skill."

- **The Path card.** Each Path card on the Path stage names the Path's statistic and its skill
  as two lines, beside the aspects it already showed. No number stands beside either, because
  the stat has no minimum. A Path whose stat staff have not set shows the skill alone.
- **The Path's skill starts at 10.** "The Path skill starts at 10, they can raise it higher if
  they wish." The Tradition training pool is what raises it. The training step reads the skill at
  10 before any point is spent, it cannot go under 10, and a draft with an empty pool finishes
  creation with it at exactly 10. Changing the Path trims points that no longer fit on the new
  Path's skill.
- **No Anima Check and no ritual.** The Magic stage has no Anima Check step, the draft's three
  Anima Check keys are retired, and finalize writes no anima ritual. The Resonance is the last
  step every draft has, followed by the training step when it applies (the fighting style moved to the character sheet, #6214).
- **The sheet.** The waiting sheet and the character sheet read "Magic check: Stamina +
  Manifestation" on the Spellbook tab, and show no anima ritual for a new character.
- **Staff.** Grant magic and the NPC powers form ask for no stat or skill.

Owed on production (in #5341): set the stat of each of the five starting Paths in admin. Until
then the Required content dashboard lists them, and a magic check on that Path rolls without a
stat. Built: a player creates her anima ritual from the sheet's Magic tab (#5210), or learns it
from an NPC once staff place one (#5603). Not built: the rest of the trimmed Magic stage (#5204). The roll itself is in `docs/roadmap/magic.md`,
"The magic check rolls the Path's stats and skill"; details in
`docs/systems/character_creation.md` and ADR-5394.

## Built (2026-11-29, #5346: a heading or label explains itself through a help entry, and staff edit the page in place)

Owner rulings 2026-11-28 and 29. An out-of-character explanation of a mechanic is a help
entry, never a codex entry: the codex is game lore. Help entries are Evennia's own
(`HelpEntry`), so telnet `help` prints them; `world.help` adds the mouse-over text and the
earlier versions of each text. Every chapter heading, section heading and plain field label
in character creation is wrapped in `HelpWord` and finds its entry by its own words. With an
entry it is underlined, shows the mouse-over text on hover and on keyboard focus, and opens
the entry at the top of the stage's side panel on click; clicking it again closes it. With
no entry it is exactly as it was. Nothing already clickable is linked.

Staff have an Edit switch on every stage (the character sheet's own switch). With it on, each
heading and label carries an Edit mark that opens an editor in the side panel for the
heading's words, the paragraph under it and its help entry. The server refuses every save
from an account that is not staff. Nothing deletes from the web, a save writes words only,
help text is drawn as plain text, and every text a save replaces is kept with a Restore
control. Rewording a heading renames its help entry and keeps the old words as an alias. The
fallback for the stage two heading is now "Heritage".

Owed on production (in #5341): reword the two stage two heading rows, move the paragraphs
that should become help into entries by hand, and write the entries. Nothing is linked
until an entry exists. Not built: a help page with a search box, linked words outside
character creation, and formatting inside an entry's text. Details: `docs/systems/help.md`,
ADR-5346.

## Built (2026-11-28, #5292: the Glimpse gives a magical bonus from each of four parts, every part takes one answer, and a Glimpse written in play gives the same bonuses)

Owner rulings 2026-11-22 to 24. The Glimpse gives something for free, as "a monumental,
traumatic event" should. An answer of Trigger, The Reflection, Tone or Consequence can
carry one card that only the Glimpse gives, and choosing the answer takes the card: the
card is printed on the answer, there is no second list, and nothing costs or pays CG
points. Every part takes one answer. The Gift stage opens the Glimpse with the owner's
paragraph and three ways in, labelled as the owner ruled: "Create Glimpse in CG",
"Amnesiac, No Memory of Glimpse", "Create Glimpse Post-CG". A blackout (one tick between
Trigger and The Reflection) takes The Reflection and Tone together. A blackout and no
memory are each marked by a card, so a GM can find the character and run the story that
settles it. A beginning can be ticked as having no memory of the Glimpse (the Sleeper).
Part titles are larger, and a part shows its explanation under the title once the owner
writes one. "Skip for now" is gone.

A part not answered in character creation gives its card when it is written on the
character in play: the sheet's "Finish the Glimpse" editor stages the picks, shows the
card on each answer and saves on one confirm, and an answered part is then final for the
player. With no memory the player cannot write the Glimpse at all, and after a blackout
not The Reflection or Tone; the server refuses the write. Staff set the memory in the staff
sheet editor and can open the same editor with every part open. A card held by an answer
only showed after a reload before this; a draft save that changes the Glimpse now refreshes
the held cards and the offers.

The live pass also found that the character sheet kept the list of cards it first loaded:
a card gained or removed in play (a Glimpse answer's, a GM's award) did not show until the
server let go of the sheet. The sheet now reloads the list after any card is saved or
deleted (`CharacterSheet.cached_distinctions`).

Migration `glimpse_lines_cleared` deletes the 26 priced pairings under Glimpse answers (a
deliberate discard under ADR-0237; the owner ruled they were not theirs) and sets any other
Glimpse line to arrive bundled; `glimpse_memory` adds `DistinctionOffer.glimpse_memory`,
`CharacterAura.glimpse_memory` and `Beginnings.no_glimpse_memory`. See ADR-5292.

**Owed on production, all the owner's:** the rewritten answers; the Glimpse cards and
their lines, once TehomCD has said what a magical bonus can aim at (the Distinction
Builder, or "Add from a table" with `glimpse:<answer>`); the Glimpse Mystery card with a
line for each memory state (`memory:blacked out`, `memory:no memory`), which the Required
content page flags until it exists; the tick on the Sleeper's beginning; the copy rows,
among them the last sentence of the Glimpse's paragraph (`glimpse_intro`) and each part's
explanation (`glimpse_axis_<part>_explanation`). An export of offer lines made before this
deploy no longer matches (the memory state joined the line's natural key) and is made
again from the database afterwards. The eight Personality cards that sat only under
Glimpse answers are offered nowhere until placed on Identity (#5208).

## Built (2026-12-09, #5203: Review shows the whole character and what is left unspent)

Review groups every stage's answers under the stage's name, each group and each value opening
its stage, filled from the waiting sheet's builder through a new `review` action that answers
at any point in creation. The name, the surname and the tarot card show where "Family:
Unknown" stood. A card reads "Rank N" only when it can take more than one rank and names how
it arrived only when it was not simply picked. One list above Submit names the unused CG,
career, skill and goal points and technique picks (owner ruling 2026-12-09: points and picks
only). Restarting a submitted character now withdraws its application and says so; before,
the application stayed in the staff queue with no draft behind it.

## Built (2026-11-25, #5206: a player awaiting approval can read their character's sheet)

A player whose character is submitted, in review, or sent back for revisions follows "Review
Sheet" from the Review stage to `/characters/create/sheet` and reads the character's sheet as
it will read in play, in the in-game sheet's own plate, panels and tabs, with an "Awaiting
approval" mark. The owner ruled that the sheet is built from the draft and nothing is created
before approval (2026-11-25). `sheet_preview.build_waiting_sheet` reads the draft into the
in-game payload's typed sections, `GET /api/character-creation/drafts/{id}/sheet/` serves it
to the draft's account and staff (staff open any draft with `?draft=<id>`), and anyone else
gets 404. Where finalize computed a value with a function that writes, the read half was split
out so finalize and the waiting sheet call the same code. A parity test approves a full draft
and compares the waiting sheet with the owner's in-game sheet key by key, and fails on any
in-game key it has not classified, so the two cannot drift silently.

Every sheet, waiting or in play, gained a Bonuses band on the Sheet tab under Abilities: one
group per bonus kind, one row per thing the bonuses add to, with the total and each source's
share, valued the way rolls value them (cards, a home's comfort, achievement rewards and worn
equipment). It follows the statistics visibility. Bonuses used up inside creation are left out
through a new `ModifierTarget.spent_at_creation` column, set on four targets by a data
migration.

The Review stage's status lines became short and name the character ("<name> submitted and
awaiting review."), and the submitted plate links "Review Sheet" then "View Application". The
Path stage's note and the Skills opening about path skill suggestions print only when the path
has suggestions, since production holds none yet.

Two production defects were fixed on the way. A character made in creation read its surname
twice on its sheet; `compose_fullname` now says the family's name once. A newly approved
player read their own sheet as a stranger until a restart, because the roster entry kept a
stale cached tenure list; a tenure's save now clears it. Each fix added a reviewer check
(`identity-map-write-reviewer`, `player-facing-label-reviewer`).

**Owed on production:** nothing to author. `max_height_band_bonus` is marked
`spent_at_creation`, and since #5315 the Appearance stage reads it: each point opens one more
height band above the tallest selectable one.

## Built (2026-11-21, #5255: the enemy is asked only of a card that starts with one; personality cards are picked on Identity) (the cards moved to Final Touches in #5381)

Owner rulings 2026-11-21 on the last writing stages. The enemy section of Final Touches is
no longer asked of every draft ("feels like a non-sequitur that wouldn't be applicable to
many PCs"). It shows only to a draft holding a card that starts the character with an
enemy (`FinalTouchesPrompt.ENEMY`, set by staff on the card), under that card's name; the
words "Who wants you to fail" are gone from the page. Without such a card a saved enemy
pays no CG points, opens no reason or degree offer and reaches no sheet, and the answer is
kept for the card's return. Nothing about a finished character's enemy record changed.

The personality cards have a home again: the Identity stage has a Personality block
between the quote and worship, the life page's cards two across, four at rest and the
rest under "See N more", or every card under its heading once staff group the lines. It
reads a new offer chapter, Identity, which takes no opener, and the Distinction Builder
and its paste table (`identity`, `identity:<heading>`) place cards there; for cards that
already exist, the Distinction list has an "Offer on the Identity stage" action that
places every selected card at once. A card has one line there and it is always a choice.
Migration `identity_chapter_and_enemy_prompt` changes choices and help text and adds the
one-line-per-card constraint; it writes no row. The Required content page gains a row for an Identity stage
with no card, and its row for enemy reasons is a gap only once a card asks for an enemy.
See ADR-5255, which supersedes ADR-0279 in part.

**Owed on production:** the Personality block is empty until staff place the cards: on
the Distinction list, filter by the Personality category, select the cards and run "Offer
on the Identity stage". No card asks for an enemy yet, so nobody sees the enemy section
until the owner authors one (the Distinction Builder's "Final Touches prompt" field).
Attractive, Leal Agent and Generational Talent still have no offer line anywhere, the
three Actor's Sheet questions and the Appearance sections still offer no card, and the
Appearance stage has no section to put one in.

## Built (2026-11-22, #5201: Lineage folds its tarot deck and loses the per-beat Next and the boxes at its foot)

Owner rulings 2026-11-18 on the Lineage stage. On a route with no family the Naming Ritual
shows the surname, "Draw Random Card", the upright and reversed switch, and one closed door,
"Choose a card"; the 78 cards are drawn only while that door is open
(`TarotNamingRitual` in `LineageStage.tsx`). A beat has no Next of its own: the fold arrow
at its heading closes it and the page's Next is the only Next. The foot of the life holds
no box: the "N taken, N of M points spent" line, the paragraph of the picks and the
`LineageRecord` box (the route, its priced answers and the CG points again) are removed,
since the selections panel lists the picks and the points and each priced answer prints
its own price. The "CG points" row of the selections panel says on hover what becomes of
unspent points ("CG points left unspent convert to XP when the character is approved, N XP
for each point."), on the nine stages that show the panel (Review has none and says the
same in its own sentence). N is the active budget's rate, or 2 when no budget row exists,
which is production's state (`folio/pointsHint.ts`, provided once by
`CharacterCreationPage`). The copy keys
`life_next`, `beats_foot` and `life_testament_empty` are no longer read. Lineage keeps its
older card style; restyling it in the Folio style is not part of this.

## Built (2026-11-30, #5283: striking features stored as the modifier itself)

Owner rulings 2026-11-21 and 2026-11-22. The Appearance stage has one block, "Striking
features", under the features and the markings. A row is a feature, a quality (Alluring,
Menacing, Majestic) and the player's description of the feature. The first row is free and
each one after it costs 1 CG point; the price is said only in the hover on "Add a striking
feature", and there is no counter and there are no tiers. The same feature can be picked
again with another quality, and the later row shows the first row's description greyed.

A striking feature is stored as the allure, menace or majesty modifier itself: one
`CharacterModifier` of +2 whose `ModifierSource` names the feature (`feature_trait`,
`feature_marking`, new). The three qualities are named in code
(`forms.constants.StrikingQuality`) and found by the modifier's name, so nothing is
authored for them and the block works on production as soon as the code is deployed. A
draft's rows live in `DraftStrikingFeature` and finalize turns each into its modifier. On
the sheet a feature reads its value with the description after it in brackets ("Eye color:
Grey (grey as a winter sea)"), and a "Striking features" block lists each feature with its
quality words. A covered marking still gives nothing. (A trait holding a striking feature
reached every option the trait carries until #5605 ended it.)

Removed, all holding nothing on production: `Distinction.taken_per_feature` and
`cg_max_rank`, `CharacterDistinction.feature_trait` and `feature_marking`,
`DistinctionOffer.feature_rows`, the feature keys on draft distinction entries, the staff
grant's feature pair, the sample seed for the three rows, and the ten free points.
Migration `0495_striking_features`, schema only. See ADR-5283, which amends ADR-0287 and
supersedes ADR-5241 in part.

**Not built:** a way to gain or lose a striking feature after creation, and the generated
short description that names striking features (the next spec, owner ruling 2026-11-22).

## Built (2026-11-21, #5241: Appearance in compact controls, colour swatches, ten free points of feature qualities)

Owner rulings 2026-11-21 on the Appearance stage. The birthday is typed as two numbers,
month then day, on one line with the age, and read back as "Day 14 of <the game's name for
that month>"; the row of twelve month names is gone. Height band and build are dropdowns on
one line with the height in inches. Each physical feature is one compact control, two
across: a dropdown for a list of names, and for a colour a strip of swatches drawn in each
option's own colour (`FormTraitOption.color_hex`, new; a first pass of values for the 62
single-colour options production held, which staff correct in the admin with a colour
picker). A marking's name, kind and region are asked on one line, the kind and region as
dropdowns. The qualities (Alluring, Menacing, Majestic) sit on one line under every feature
and marking, always visible, and a click sets a tier: the one-point "Make It Distinctive"
pick of #3739 and the two flags behind it are removed, a feature holding any tier is
distinctive, and the first ten points of qualities cost no CG points
(`FEATURE_FREE_POINTS`), further tiers costing CG points at the quality's own price. The
page and the side panel say how many of the ten are spent. Migrations
`feature_qualities_and_swatch_colour` and `swatch_colour_fill`. See ADR-5241, which
supersedes ADR-0287 in part.

The qualities line, its tiers and the ten free points were replaced by #5283 (below);
nothing is owed on production for them.

## Built (2026-11-21, #5231: creation asks what gives a character strength)

The Gift stage's Resonance step replaces the weighted collection of resonances (#5123) with one Primal pick, the
feeling that gives the character strength, and at most one Celestial or Abyssal pick for what she does to others.
`resonance_weights_error` refuses a list with no Primal pick ("Pick the feeling that gives you strength."), more
than one ("Pick one feeling."), or a second pick that is not Celestial or Abyssal ("Pick one resonance for what
you do to others, or none."); a draft saved under the old rule reads the stage incomplete. The step is
`StrengthStep` (three questions, the cards with each resonance's `color_hex`, one slider that splits the creation
points, and `AuraSwirl` drawing the aura as one swirling mass); each question appears once the one before it is
answered, the slider only with two picks to balance; fourteen `gift_strength_*` CG explanation keys hold its words. A stored list that breaks the rule shows nothing chosen. An even
split is Primal. Staff's Grant magic is unchanged. Journey: `test_strength_in_creation_journeys.py`. Staff owe each
resonance a colour (it starts grey).

## Built (2026-11-17, #5178: one Background box on Final Touches)

Character creation asks for the character's history once. The owner ruled that a text box
for each stage of the life made creation overwhelming ("No separate fields per stage of
life, I think it's just a bad design"), so the Background Notes box at the end of each life
stage (#4872, #5160) and the Recent History box under the last stage (#4830) are gone from
the life page. Final Touches has one Background box, after the enemy and before the faces'
doors, with an italic placeholder saying the text is listed as the character's Background
on the sheet. It saves as `draft_data.background` (4000 characters), the Review stage quotes
it, and finalize writes it to `Profile.background` word for word. Nothing the game composes
from the picks is added to it any more, so a player who writes nothing has an empty
Background; the composed prose (`assemble_origin_prose`) is still what the Durance testament
reads. A second face keeps its own Background box inside its door. The draft serializer
refuses the retired `stage_descriptions` and `recent_history` keys and drops them from a
saved draft on its next save; `CharacterOriginSlot.life_stage` is removed (migrations 0450
and 0451). Decision record: ADR-5178.

## Built (2026-11-16, #5160: the life page opens expanded, and a stage ends on Background Notes)

The life page opens with every life stage and every section in it expanded (owner ruling:
"everything should start as expanded"). It used to open on the first stage's first section
with the rest folded, and opening one fold shut the one that was open. Each fold now opens
and closes by itself. Next folds its own section, opens the one below if the player had
folded it, and brings the folded section's line back into the window so the one below reads
from its top (*changed by #5201, above: a section has no Next of its own*). An open section prints its prompt once, in its body, not again on its line.
The box at the end of a stage is labelled "Background Notes" (it was "Description
(Optional)", which the owner expected to confuse people) and, while empty, shows in italics
the owner's sentence saying the text joins the Background on the character sheet. The box is
taller at a phone's width so the whole sentence shows. The label and the placeholder are copy
keys `life_stage_notes_label` and `life_stage_notes_placeholder`; `life_stage_description_label`
is no longer read. (The Background Notes box itself was removed the next day by #5178; the
expanded folds stand.)

## Built (2026-11-16, #5146: Restart: Clear All Choices, and Back matches Next)

The life page's "Start blank" button is gone (the owner could not tell from the words what
it did). The door that empties the life reads "Restart: Clear All Choices", stands at the
foot of the Lineage stage between Back and Next, and asks before it clears; the
confirmation says what goes (every choice under Life So Far) and what stays. On every
stage Back is now the same button as Next, where it was an italic underlined link.

## Built (2026-11-16, #5148: the codex opens beside creation, traits explain themselves, stage 3's panel matches)

Three things the owner found on production. "View in Codex" navigated away from character
creation, which has no way back but the browser's own button; it now opens the codex in a
new tab and leaves the page and its overlay as they were. The underlined traits on a
life card (poise, menace) showed nothing on hover: the definition opened only on a click,
and what it opened was a blank sheet, because the box is drawn outside the page's styled
root and none of its style rules reached it (true since #4874). The rules now reach it,
and the definition shows on hover and on keyboard focus; a click or tap pins it. A trait
with no description written prints without an underline. Stage 3's right-hand panel was
a ledger box of its own; it is now the same "CG selections" panel as every other stage
(Origin, Beginnings, Species, Gender, "CG points: N of M spent", "Stage 3 of 10") with the
life's choices listed under it, and under 74rem of window it stands under the stage like
the others. The Starting and Remaining lines are gone with the box.

## Built (2026-11-16, #5144: character creation uses the width of the window)

The spread stopped at 84rem, so a desktop window showed an empty margin on each side and
the life page's cards stayed two to a row. The spread now follows the window up to 150rem:
the contents rail stands at its left edge and every stage's rail at its right. On the life
page the CG points ledger is that rail (it was a column inside the life), beside the whole
stage from the heading down, and the card grids take the room between: four to a row at
1920px, six at 2560px. The other nine stages keep their 38rem reading column, midway
between the two rails. Under 74rem of window every stage is laid out as it was. Not built: layouts that use the width on those nine stages (stretched
as they are, a statistic's name lands a screen-width from its buttons). Since #6220 the
spread stops at 120rem, a 1920px window, with four cards to a row.

## Built (2026-11-15, #5141: the CG points move with a card click)

After a clicked card began to show at once (#5134) the CG points beside the life still
waited for the save and then for a whole draft fetch, so the totals named a list the cards
no longer showed. The page now re-prices them itself (`useShownPicks`): the draft's total,
less the prices in the draft's own list, plus the prices in the list on screen, with a
save in flight laid over the saved list. The ledger's rows, its totals, the foot line, the
Lineage record's line and the Gift summary all move with the click (*the foot line and the
Lineage record were removed by #5201, above*); the save's answer is
written into the cached draft at once and the draft fetch replaces it with the server's
figures. The ledger's Spent and Gained lines are gone (owner ruling 2026-11-15): it prints
Starting and Remaining.

## Built (2026-11-03, #4979: a closed card is absent; a blocked card says why)

The test is whether the player could change what blocks a pick (owner ruling, ADR-4979).
A card the route closes is now absent from every chapter with nothing in its place: the
"Closed by your route" hint went from Appearance, Final Touches, the Glimpse axes and the
route questions, with its three copy keys, the `closed` key on the offers payload,
`closed_for`, and the route's `closed_reason` field (dropped from the Upbringing Builder;
migration 0369, deliberate discard). A card a held pick excludes stays visible, disabled,
and reads "Unavailable because mutually exclusive with <name>"; the sync refusal says the
same. Every future lock reason starts "Unavailable because".

## Built (2026-11-03, #4978: a beat offered only to the Beginnings it lists)

A life beat's list of Beginnings now has a meaning switch, `offered_to`: "Every
beginning except these" (what the list always meant) or "Only these". The Misbegotten's
"How the Tree's children are raised" carries one row instead of one per other
beginning, and a Beginning added later never meets an only-these beat until it is
listed, which is the failure mode the maintainer wanted after authoring fourteen
exclusion rows by hand. `beat_pool` reads the switch; the Life beat admin shows it under
"Who meets it" above the list, and the Beginning admin's inline shows each listing beat's
setting read-only. Route closed lists are unchanged.

## Built (2026-10-18, #4395: a beginning is a frame and a strike-list; the life is grids by stage)

A beginning now carries a frame (the prose every character who starts here shares,
read at the pick beside its station), and strikes whole stages out of the life: the
Sleeper strikes the three before the Glimpse and meets the Glimpse row and "what you
carry" alone. The Upbringing pick retired; the beginning's one route comes with it
(production had one each), and the thirty-four general write-in prompts never show
again, because creation asks no free-form lore question. The life is picked from grids
by stage (reading A of the demo): each beat a grid of its answers taken straight from
the cards, a one-of swapping, an age-scaled beat allowing one more pick per decade
(nineteen is one "known for", fifty is four), a line of the player's own under a beat
once something is picked. The Lineage step seats a twin, spouses and children beside the
parents, and finalize writes them into the kinship graph. Remaining: the beats'
content (eight beats, about seventy options) is ApostateCD's to author; the staff
builder for beats and beginnings; a Glimpse row "you remember a life you never lived"
(a past-life source exists, `PAST_LIFE`, the option is content).

## Built (2026-12-20, #5612: a vampire or a dhampir in character creation)

A player can now pick Vampire and is then asked for Life Before Undeath, the species they
were, from the beginning's `allowed_base_species`; there is no default. The character
carries both species (`world.species.layers.species_layers`): both species' gifts,
languages, codex entries, stat bonuses, prices and traits, and the base species' colors.
The sheet, the draft list and Review name it "Human Vampire". A dhampir is never asked:
the base comes from the vampire mother or father of the slot they claim, and a slot whose
dominant parent is a vampire takes only a dhampir. A vampire named as the other parent is
named with their own Life Before Undeath and passes that species' colors (ADR-5612).
What a vampire does after creation (feeding, hunger, the Blood Patriarch, concealment) is
part 2, written up on #5612.

## Built (2026-12-20, #5611: exact shades, a second color and Uncanny colors)

Pressing a swatch on the Appearance stage is still enough. A Customize link at the end
of a chosen color's row opens a panel under it: five shades of the color and a color
wheel, a pattern with a second color (streaks, tips, roots or two-tone for hair; an eye
each, a ring or flecks for eyes; skin takes a shade only), and the result drawn beside
the feature's name. The feature reads in words everywhere: "Auburn, deep, with light
blonde streaks" on the stage, the side panel, the waiting sheet, the finished sheet, the
look and telnet's `sheet`. A color off the wheel is named by where it falls: close to a
color the character is allowed it takes that color's name and a shade word, close only
to another line's color it is refused, and close to none it is an Uncanny color, named
by one of sixteen color bands with a few words of the player's own ("Teal (sea-glass)"),
open only to a character whose parent has such a color recorded (#5605). The choices are
the character's natural coloring, stored apart from dyes, so a dye in play covers them
and washing it out brings them back (ADR-5611). Remaining for staff: no color trait on
production has its Uncanny option set, so no such color can be reached there until the
option is authored and recorded on a parent.

## Built (2026-12-19, #5605: colors come from the species and the parents)

A draft's color choices are now its species' list, every color a parent has recorded
(magical colors included), and, for a parent of another species with nothing recorded on a
trait, that species' list. One function, `world.roster.services.heredity.allowed_trait_options`,
gives this, and the form options page, the draft check, the approval-time pinning and the
cleanup after each draft save read it. Changing the parents clears a color only the old
parent gave back to unselected. A striking feature opens no colors any more, and two
recorded same-species parents no longer narrow the child to their colors (ADR-5605).

## Built (2026-09-10, #3739: distinctive physical features)

*Changed by #5241 (above), and then replaced by #5283 (above): no distinction is held per
feature any more. A striking feature is stored as the allure, menace or majesty modifier
itself; the covered-marking rule and the Unnatural umbrella stand (players read
"Uncanny" for it since #5611). The widened palette was
ended by #5605 (below).*

A feature is any trait row or any marking, species-required markers included.
One CG point on "Make It Distinctive" opens that feature's description, widens
its palette to every option the trait carries (including a new off-species
"Unnatural" umbrella on hair, eyes and skin), and puts Alluring, Menacing and
Majestic up for sale on it at 2 a tier for +2 a tier, up to three tiers in
character creation and five in play. A marking's name and description stay free,
so the point buys only its axes. Mechanically a distinction can now be held once
per feature (`taken_per_feature`), so `CharacterDistinction` names the feature and
every draft-entry reader keys by `(distinction, feature)`. Majesty (formerly regal) is bound at last,
to a newly seeded Command check (presence + Leadership), which also wakes the item
accent that has been dormant since #2886. A bonus travels with visibility: a
marking-bound modifier drops out while the worn layers cover its region. "In your
own words" is gone. Migration 0117. See ADR-0287 and
[forms.md](../systems/forms.md)'s "Striking features".

**Still open:** the axis magnitudes and the four rows' prose are PLACEHOLDER,
authored over by the reviewer's own catalogue pass; and in-play enhancement above
tier 3 has a ceiling (`max_rank` 5) but no purchase path yet.

## Built (2026-09-08, #3709: offers hang off the question and the reason)

Every chapter's offer line now names what opens it, and the leaf groups by it:
the Actor's Sheet mounts one block per question (Rules, Devotions, Fears), the
enemy asks why from an authored reason list (`EnemyReason`) before the own words
and the picked reason opens its offers, the two worst degrees bundle their marks
as offer lines (the `ENEMY_DEGREE_DISTINCTION_NAMES` constant is gone), and
Appearance renders one block per authored section (`AppearanceSection`). A
Beginning pins a first look per line (`OfferFirstLook`); `ChapterOffers` folds
the rest under "See N more", prints a held distinction as held, carries the
compact `+X; -Y` effect line, and reads "Awards N" in green against costs in the
realm ink. The Distinction Builder shows the openers and a "First look for"
column, two change lists hold the reasons and sections, and "Add from a table"
lands scores of new distinctions at once, additions only. Migration 0114. The
catalogue itself (rewriting the 29 rows and adding the rest) is the reviewer's
own later content pass, in the reviewer's voice; nothing is seeded. See
ADR-0282, [character_creation.md](../systems/character_creation.md)'s
"Distinction offers" and "The Actor's Sheet", and `src/web/admin/CLAUDE.md`'s
"Distinction Builder".

## Built (2026-09-07, #3675: retire the Distinctions stage)

The standalone Distinctions stage is gone; each CG chapter now offers the
distinctions that belong to it, priced and explained at the moment of choice. What
was built: (1) `character_creation.DistinctionOffer` (distinction, chapter, how it
arrives -- choice/bundled/carried, an opener FK scoped to its chapter) replaces the
three separate couplings that used to link a chapter to a distinction
(`BeginningTradition.required_distinction`, `GlimpseTagDistinctionSuggestion`,
`OriginTemplateSlotChoice.grants_distinction`), read by the one module
`world.character_creation.offers`; (2) a tradition's slate line
(`BeginningTradition.state`: self-taught/teachers-gone/living-masters) prints one of
three staff-authored standard lines (`TraditionStateLine`, per-tradition
`own_wording`, never its own price) and, for a living tradition, offers the standard
schooling set (`SchoolingLine`, rank 0-2); (3) `OriginTemplate.closed_distinctions`/
`closed_reason` closes distinctions by field, never by name; (4) the Gift tradition
step, the Glimpse (`GlimpseAxes`, one offer sub-block per chosen tag), Lineage
answers, Appearance and the Actor's Sheet each mount `ChapterOffers` against
`GET .../drafts/{id}/offers/?chapter=`; (5) four staff admin builders (Distinction
Builder, the tradition slate page, the Upbringing Builder's per-answer offers +
route closes, a `GlimpseTag` change-form inline) author this surface, reachable
from a Builders panel on the Authoring Workbench dashboard, one click from the row
each edits. Migrations 0109-0111 expand, backfill, then drop the three retired
couplings and the unused `DistinctionPrerequisite` model (0 rows in production,
never wired to a live check). See ADR-0280,
[distinctions.md](../systems/distinctions.md)'s "CG Integration" and
[character_creation.md](../systems/character_creation.md)'s "Distinction offers"
section.

## Built (2026-11-01, #4874: the life page, leaf; slice 9 of #4813, the last)

The accordion on the real leaf, demo-fidelity reviewed against
https://claude.ai/artifact/D7gFL3Cm8wL52jK94SAj28: stages fold to a heading and a count with
one open at a time (since #5160 everything opens expanded and each fold moves by itself);
sections fold to their answers with signed points or the beat's prompt
with the first name; Next walks down; Unknown is a mark on the stage; a secret pick opens the
Cover story box with the no-cost card standing as the cover until another is chosen; a cover
select on an any row; a figure's name on a person card; Description (Optional) per stage (Background Notes since #5160, removed by #5178);
group headings with counts; a bare signed price in each card's corner and none on a free
card; every term on a mechanics line opens its definition (on hover since #5148); the ledger rail beside the life (since #5148 the life's choices under the shared "CG selections" panel)
with the grids widening by container width; the life so far in one paragraph; the first name
asked on the Origin leaf and shown on Identity. This closes the nine slices of #4813.

## Built (2026-11-01, #4872: the life page, backend; slice 9 of #4813)

What the approved accordion (demo https://claude.ai/artifact/D7gFL3Cm8wL52jK94SAj28) needs
under it, with the leaf itself the next slice: a heading per beat answer
(`DistinctionOffer.group`, the paste's `beat:<stage>/<beat>/<group>`); one paragraph per stage
(`draft_data.stage_descriptions`, a `CharacterOriginSlot` stage row, printed under the stage's
name in the told background; removed by #5178; a stage all of whose beats are unknown reads
"<Stage>: unknown" in the composed prose);
a secret mark and a cover story on a beat's answer (`secret_offer_ids`, `cover_offer_id`; the
secret pick is minted a Secret, the cover a held `CharacterDistinction.is_cover` row that grants
nothing and that a stranger's sheet lists in the secret's place); a figure's name on a person
card (`Distinction.asks_figure_name`, the paste's `figure`; the name in the pick's notes and on
a granted NPC asset); the magnitudes and term definitions a card's mechanics line prints
(`VisibleOffer.effects`, `OffersResponse.terms` from `Trait`/`Aspect`/`ModifierTarget.description`);
the first name asked on the Origin stage. Unremarkable is content: a no-cost card attached to
each one-of beat.

## Built (2026-11-12, #5102: creation polish)

Origin's empty name field is boxed until a name is saved, and the letters-only rule shows
only under a refused name; the rail reads "CG selections"; the doubled realm-change note is
gone. Heritage reads a beginning's station on its closed row and its cost beside the codex
link. Kin rows left creation (ADR-5102-A; a player's own family is #5103), and the life
page's per-stage Unknown mark became an Amnesiac card at the end of every section's grid
(ADR-5102-B).

## Built (2026-11-01, #4870: kin-row states; slice 8 of #4813) (kin rows retired by #5102)

A fate on each named parent (alive, dead, missing; `ParentFate` on the invented parents),
a betrothed row (a union of the kind marked `UnionKind.is_betrothal`, through
`kinship.betrothal_union_kind`), a separated spouse (`Union.separated_at` through
`kinship.separate_union`, the marriage standing), a dead twin, and "fled" reading "Missing".
Backend and leaf in one slice. A Betrothal union kind is production authoring.

## Built (2026-11-01, #4865: default lives, backend; slice 7 of #4813)

Every beginning can carry a suggested life: its starred first-look pins
(`OfferFirstLook.preselected`, a "Suggested life" inline on the Beginning admin, a leading
star in the paste's last column). `load_default_life` loads them as priced picks in the grid's
order, one per one-of beat, as many careers as the age's points buy, once per beginning
(`draft_data.life_loaded_for`); `clear_life` is Start blank. The fifteen lives of the plan are
authored by the paste on production once the cards are there. The leaf's load on first opening
and its Start blank button are the frontend half.

## Built (2026-11-01, #4856: a second persona and an organization tie from a card, backend; slice 6 of #4813)

The maintainer ruled the two forks (2026-11-01): the Officially dead door of #4396 is Presumed
Dead's, at 5, and Shady Alter Ego is a second face the character is not wearing, at 5; a tie's
renown starts at the Favored tier's floor. `scenes.DistinctionPersonaGrant` (`worn`) gates the
door on a held card and mints the unworn face from `draft_data.alter_ego`;
`societies.DistinctionOrganizationTie` (`org_type`) asks at Final Touches for one of the
realm's admitting organizations of its kind and a kind of tie, a membership at the entry rank
through `join_organization` or renown at `FAVORED_FLOOR` through `bump_organization_reputation`.
The leaf's gate on the door and its two new blocks are the frontend half.

## Built (2026-11-01, #4852: the grants reconciled at finalize, backend; slice 6 of #4813)

Three of the parent's slice 6 grants, each a sidecar in the `DistinctionStartingGrant` shape
paid once by finalize and raising its own ask at Final Touches. A card starts a character
with a flat prestige, positive or negative (`societies.DistinctionPrestigeGrant`, through
`award_deed_prestige`; the player's story about it becomes the pick's notes). A card opens a
membership (`societies.DistinctionOrganizationGrant`: its own organization, or the player's
pick from the realm's organizations that `admits_player_characters`, seated through
`join_organization`). Capable Mentor's +5 lands on the Path's stronger Aspect
(`classes.DistinctionPathAspectGrant`, one `CharacterModifier` sourced to the pick). The
paste's `+150 prestige` token makes the prestige sidecar. The leaf's three blocks are the
frontend half; the persona grants and the organization ties wait on two maintainer rulings
(the Officially dead door already does Presumed Dead's job; what row "a tie" writes).

## Built (2026-11-01, #4846: the Final Touches chapter, backend; slice 5 of #4813)

Final Touches gained the card-gated chapter the rulings of 2026-10-29 describe. A distinction
line in the new `final_touches` offer chapter shows only while the draft holds the card that
unlocks it (`DistinctionOffer.unlocked_by`, the chapter's one opener, authored on the
Distinction Builder or by the paste's `unlocked:<card>` token), and a card can carry an optional
prompt the chapter asks (`Distinction.final_touches_prompt`). The first prompt is Jailbird's:
the player may name the crime, a kind from the justice list and a sentence, and finalize records
it as a staff-only `justice.CharacterCrimeNote` with no heat and no deed tag. The leaf that
renders the chapter (hidden when nothing is unlocked) is the frontend half; the prestige blurb's
prompt arrives with the starting prestige event of slice 6.

## Built (2026-10-17, #4396: faces)

A character can start officially dead: the Final Touches door names the established face the
world meets, with that face's own concept, quote, three answers and story, worn from the first
day while the true face (and its kin node) is believed dead. A distinction can give an eye for one
kind of mask (the `disguise_sight` lever, one target per `DisguiseKind`); since #5337 it eases
the identification check against that kind and never reveals a face by itself. A face's own texts (`Persona.profile`, #1270) and a disguise's kind
(`DisguiseKind`, #1110) were already built; this wired the two doors on top of them.

## Built (2026-09-07, #3621: the Actor's Sheet) (the three questions, goal domains and the short term and long term split removed by #5381)

Final Touches replaced the free-text personality field with the Actor's Sheet: three
questions ("What would you never do?", "What would you protect at all costs?", "What are
you deathly afraid of?") on the profile as versioned prose; goals numbered within short and
long term, any number per domain; one enemy, a person priced by power or a group by reach at
one of four degrees, awarding CG points into the shared purse and collected at finalize
through the group's opinion, a Distinction at the worst two degrees and pinned pursuit heat
(ADR-0279); and The Introductions, three white journals in the character's voice (First
Journal on an Arx start, Application, Whispers), the Whispers' lines seeded as Level-1
secrets with gossip heat. The sheet shows the block above Origins, the enemy as its public
line. Later: institution reading rooms for the First Journal and the Application, and
writing a First Journal at the Archive in play.

## Built (2026-09-06, #3663: Misbegotten CG age ceiling grows with IC time)

`Heritage.first_appeared_ic` (Misbegotten: 980 AS) anchors a computed CG age ceiling:
`character_creation.services.age_bounds` composes the general cap, eternal youth and the
whole IC years since the anchor (floor 18) against `get_ic_now()`; the serializer validates
against it, the draft payload carries `age_min`/`age_max`, and the Appearance stage clamps
to the payload and states "The first Misbegotten were born in 980 AS." A `HeritageAdmin`
sets the date on production. The stage's hard-coded age constants are gone.

## Built (2026-09-06, #3660: formative connections)

Upbringing prompts now carry entity-linked, life-stage-tagged connections instead of
prose alone. What was built: (1) `OriginTemplateSlot.kind` (`QuestionKind`: text, pick,
"pick a group", "name a person") and, on a group question, `connection_kind` (what the
tie was) and `life_stage` (when); (2) `AnchorSource` resolves who a group question
offers: a pool of matching Organizations, a named list, the same group an earlier
question resolved to, the served house, or the character's own family, evaluated in
one place (`questionnaire.py`) shared by validation, pricing, and finalize; (3) a
question may show only after an earlier one, and only for certain answers to it
(`follow_up_to`, `shown_for_choices`); (4) an answer may grant a Distinction bundled
free (`grants_distinction`) and seed the anchor's opinion at finalize
(`reputation_seed`, via `bump_organization_reputation`); a named person on a PERSON
question becomes the granted Distinction's spawned NPC's display name; (5) staff
author a whole route (Upbringing, questions, answers) on one page, the Upbringing
Builder (`src/web/admin/upbringing_builder/`), credited to the operator on save, with
a live right rail (matched groups, placeholder counts, open Vacancy count, authoring
checks, cost spread) and a player-view preview; (6) the character sheet's Origins
panel (`OriginsSection.tsx`) shows each connection: the linked group, its tags, the
viewer's own standing with it, and any named figures. See ADR-0277,
[character_creation.md](../systems/character_creation.md)'s "Question kinds and
connections" subsection, and [family-authoring-recipes.md](../systems/family-authoring-recipes.md)
recipes 13-15.

Deferred: authored stance sets and a shared prompt library both need design work before
they're worth building (repeating the same GROUP/PERSON shape by hand across
Upbringings today); the granted NPC asset has no player-facing surface yet beyond the
sheet's Origins panel; a Vacancy still cannot carry answers from its own connection
questions; and Organization influence stays the only lever a connection's cost reads
from (no separate "how much this group values you" axis).

## Built (2026-09-05, #3648: Family Templates and Vacancies)

Generalized the noble house-template pipeline to every family kind and gave a
character a recorded place in a staff family. What was built: (1) `HouseTemplate`
("Family Template") gains a required `org_type` and blank `served_house_choices`,
with `liege`/`default_succession_law` now nullable, so a Caretaker household, a
crime family, an Infernal noble house and a Reaver crew all author through the same
model (`OriginTemplate.family_templates` M2M replaces the retired
`named_family_kind`); (2) `Vacancy` (`world/societies/models.py`), a staff-authored
opening on a family's org with two authored axes (`importance`,
`presumed_importance`), flat-plus-per-influence pricing (ADR-0269 extended), and a
blank `count_remaining` for a standing vacancy; kin versus retainer is derived from
whether it links a `KinSlotPool`/`Kinsperson`; (3) the Lineage stage's family block
resolves a Family Template on the name path (aspect picks, served house) and offers
reachable Vacancies on any path via `GET .../vacancies/?draft=`, bound at finalize by
`_bind_vacancy` before the kinship bind; (4) `build_family_org` is now the one
builder both the noble title-claim path and the CG name path share. See ADR-0273,
[character_creation.md](../systems/character_creation.md)'s Lineage step section,
and [family-authoring-recipes.md](../systems/family-authoring-recipes.md) recipes
10-12.

## Built (2026-09-04, #3540: character creation gets the Folio treatment)

Folio treatment (#3540): interview shell, Origin / Attributes & Skills / Review
chapters, two night moments; the other stages adopt the frame with old internals
(Plan B); interface chrome is OOC by ruling (2026-09-04).

## Built (2026-09-04, #3630: Plan B, remaining stage internals)

Plan B's remaining stage-internal work: Heritage, Distinctions, Path, Gift,
Appearance, Identity, and Final Touches moved off the interview shell's carried-over
card/badge/accordion markup onto the folio primitives (entries, instrument frames,
fields, choice rows). `CGPointsWidget` is retired; the CG points purse now sits at
the head of the Distinctions and Final Touches instruments instead of a standalone
sticky card. Four primitives were added to the folio chassis to carry this work:
`ChoiceRow` (a segmented choice), `Field` (an inscription label over a control),
`Paragraphs` (blank-line-separated prose split into paragraphs), and `CodexLine`
(the "Codex: {name}" line an entry body carries when the thing it describes has a
codex entry, and nothing at all when it does not). Lineage keeps its pre-Folio
markup, deferred to a Plan C once #3617 lands.

## Built (2026-07-25, #2698 — character-creation family stops inventing content; ratchet at zero)

The last 11 `CONTENT_MODELS` entries the seeder guard (`world.seeds.tests
.test_no_content_slop.SEEDER_GRANDFATHERED_MODELS`) still tracked were all in this
app's cluster: `character_creation.CGExplanation`, `character_sheets.Gender`,
`distinctions.Distinction`/`DistinctionCategory`/`DistinctionEffect`,
`forms.Build`/`FormTrait`/`FormTraitOption`/`HeightBand`/`SpeciesFormTrait`, and
`species.Species`. Every call site in `world/seeds/character_creation.py`,
`world/seeds/social_relationships.py` (`ensure_attractive_distinction`), and
`world/seeds/styling.py` (`_seed_exotic_style`) now goes through
`world.seeds.sample_content.authored_or_sample()` — look the row up, invent a
sample only under `SEED_SAMPLE_CONTENT`. Two were genuine inventions with no
authored counterpart (the 5 `CGExplanation` `*_lore_intro` rows; the
`forms.FormTraitOption` "court_coils" row) and are now gated the same way rather
than authored. `_seed_cg_explanations()` also dropped its `update_or_create`
resync — a staff edit to a seeded `CGExplanation` row now survives a re-seed,
matching every other content row. `SEEDER_GRANDFATHERED_MODELS` is now an empty
frozenset: the guard is a plain invariant (seeders never write content) rather
than a ratchet being paid down. See `docs/systems/character_creation.md`'s
"Seeded content + Game Setup hub" section and ADR-0168.

## Built (2026-07-18, #2474 — CG magic catalog is lore-repo content, not seed data)

The Gift-stage catalog CG's magic funnel picks from (Path → Tradition → Gift →
Technique, #2426) previously existed only as synthetic in-repo seed data
(`seed_starter_gift_catalog()`). It's now real lore-repo content: `Resonance`,
`Gift`, `Technique` (natural key `(gift, name)`), `PathGiftGrant`, and
`TraditionGiftGrant` — including the "Unbound" `Tradition` itself — all gained
natural keys and ride the ordinary `CONTENT_MODELS` → arx2-lore fixtures →
`load_world_content()` pipeline. `world.seeds.database.seed_dev_database()` now
loads content (raising `ContentError` loudly if `CONTENT_REPO_PATH` is
unset/missing) BEFORE any `CLUSTER_SEEDERS` entry runs, and seeds one narrow
config prerequisite first (`ensure_technique_cast_content()` — the shared
"Technique Cast" `ActionTemplate` the lore-repo `Technique` fixtures FK by
natural key) so a fresh database's very first content load can resolve every
row. `seed_character_creation_dev()`'s `seed_beginning_traditions()` /
`seed_metallic_order_tradition()` (this file's own cluster) look up the Unbound
`Tradition` by name exactly as before — only its origin changed. Test suites
without a real content-repo checkout use `MagicContent
.create_starter_gift_catalog()` or the enriched `stub_content_root()` in place
of the retired seed function. Rationale + rejected alternative: ADR-0142. Full
detail: `docs/systems/magic.md`, `docs/systems/character_creation.md`,
`docs/roadmap/magic.md`.

## Built (2026-07-17, #2427 — guided, tag-driven Glimpse story)

The Gift stage's always-visible Glimpse textarea (the character's first-magical-awakening
narrative, `CharacterAura.glimpse_story`) is replaced by a guided flow: pick authored
`GlimpseTag` catalog rows across four narrative axes (Tone, Consequence, Witness & Secrecy,
Sensory & Discovery — `GlimpseTagAxis`/`GLIMPSE_AXIS_CONFIG`), then write the prose, with
curated tag→distinction suggestions surfaced alongside a manual link fallback. One shared,
presentational `GlimpseFlow` component (`frontend/src/magic/components/glimpse/`) backs two
mounts: CG's `GlimpseSection` (inside `GiftStage`) and the character sheet's
`GlimpseEditorDialog` ("finish your Glimpse later" — the flow renders gracefully with an
empty catalog, so this stage is exercisable before any lore-repo content is authored).

- **Models** (`world/magic/models/glimpse.py`): `GlimpseTag` (content model, lore-repo
  authored, no factory-seeded catalog) + `CharacterGlimpseTag` (instance data, never
  exported) + `GlimpseTagDistinctionSuggestion` (content model, grants nothing — a
  suggestion surface only; retired #3675, replaced by `character_creation
  .DistinctionOffer` rows opened by the tag). `CharacterAura.glimpse_state` (`GlimpseState`:
  NOT_STARTED/TAGS_ONLY/COMPLETE) is a cache maintained exclusively by
  `world.magic.services.glimpse`; `CharacterDistinction.from_glimpse` (nullable FK,
  SET_NULL) records provenance — both mirror the `.secret` FK-presence-is-state pattern.
- **Finalize wiring:** `finalize_magic_data` consumes two `draft_data` keys
  (`glimpse_tag_ids`, `glimpse_story`) through the glimpse services, so `glimpse_state`
  is always consistent post-CG; distinction-to-Glimpse provenance links through the
  offers system instead of a separate `glimpse_linked_distinction_ids` key (#3675).
- **APIs:** CG catalog `GET /api/character-creation/glimpse-tags/`
  (`CGGlimpseTagViewSet`, embeds `offers` per tag as of #3675, was
  `suggested_distinctions`) + four
  `CharacterAuraViewSet` actions (`set-glimpse-tags` / `set-glimpse-prose` /
  `link-glimpse-distinction` / `unlink-glimpse-distinction`) that also power the
  post-CG editor. Sheet payload: `AuraData.glimpse_story`/`.glimpse_state`/
  `.glimpse_tags`/`.can_finish_glimpse` (privileged-only) and
  `DistinctionEntry.is_from_glimpse`.
- **Deviation from spec (no behavior change):** distinction suggestions are embedded
  directly on the catalog endpoint rather than a separate
  `suggested_distinctions_for` live endpoint — same information, one fewer round-trip;
  the standalone endpoint/service was dropped as it would have had no caller.
- **Out of scope, verified against code:** no mechanics hooks off tag picks, no LLM
  anywhere in the flow, no new privacy axis beyond the existing Witness tags, and no
  authored `GlimpseTag`/`GlimpseTagDistinctionSuggestion` rows ship with this repo
  (lore-repo content, authored later).
- See `docs/systems/magic.md`'s "Guided Glimpse Story (#2427)" section for full
  model/service/endpoint detail.

## Built (2026-07-17 — Arx beginnings authored as lore-repo content; content-only-in-lore-repo ruling)

- The three Arx `Beginnings` (Caretaker / Sleeper / Misbegotten) are now real
  authored content — but they live **entirely in the private lore repo** as
  natural-key fixtures (`fixtures/character_creation/beginnings.json` +
  `beginningtradition.json`, canonical prose + rulings in `beginnings/arx.md`),
  loaded via `load_world_content` and exported back via `content_export`.
  **Ruling (TehomCD):** real content never expands this repo's seed data — the
  public-repo leak risk is permanent — so seeds keep only generic bootstrap
  placeholders, and content work needs no arxii PR unless schema/structure
  changes. This PR's arxii side is structural only: `character_creation.
  beginnings` + `cgexplanation` joined `CONTENT_MODELS` (CGExplanation gained
  its natural key), and `ensure_content_repo.sh` enables the lore repo's
  pre-push guard hook after fresh clones.
- Content still to author (lore repo) / open issues: ghost-tutor training for
  the orphaned Arx traditions (#2460, needs-design), "the Keeping"
  coming-of-age house grant (#2461, needs-design), waking-tomb + Cradle rooms
  (#2462, grid epic #2436), Arvani Common + elf/Daeva form traits (#2463 —
  `Language` has zero rows anywhere yet).

## Built (2026-07-17, #2428 — Academy sponsorship: Golden Hare entrance obligations)

CG finalize now gives every character a Shroudwatch Academy entrance record
(`societies.OrganizationObligation`, ADR-0137): the self-taught `Unbound` start `OWED` one
`currency.FavorTokenDetails` ("Golden Hare") — no Tradition sponsor covered their entrance
fee — while every other character starts `SETTLED_BY_SPONSOR`, because their Tradition
literally spent a Hare on their behalf (a lore-recorded deed-coin transaction, not a minted
item at CG time). `_finalize_academy_entrance_obligation` resolves the "Shroudwatch Academy"
`Organization` by name (`world.seeds.character_creation.ensure_shroudwatch_academy`,
`tradition=None`) and is `get_or_create`-idempotent. Orphaned Traditions (no living trainer)
read `state=TraditionState.TEACHERS_GONE` on their `BeginningTradition` row (#3675, was a
`required_distinction` FK pre-#3675); the TEACHERS_GONE `TraditionStateLine` carries the
"Orphaned Tradition" drawback `Distinction`, the same mechanism the Unbound drawback uses
(SELF_TAUGHT), so a recovery quest restoring a tradition's teachers is a staff row edit
(`state=LIVING_MASTERS`), not a code change. Paying
down the obligation, in-play tradition switching, and the in-play technique-training loop that
consumes it are built in `world/magic` and `world/npc_services` — see
`docs/roadmap/magic.md`'s "Tradition sponsorship, Academy training, and the in-play loop"
section for the full #2428/#2440/#2441/#2442 build record.

## Built (2026-07-16, #2426 — CG magic revamp: Path → Tradition → Gift → Technique)

- The old "Magic" stage (freeform cantrip creation) is retired. Stage 5 **Path** is
  now explicitly the magical-Path pick (the Path of your Durance); Stage 6 **Gift**
  runs a guided funnel — Tradition → Gift → Technique picks → gift resonance →
  **Anima Check** (the stat + skill pair every cast rolls, replacing a silent
  Willpower + highest-skill default) — all against staff-authored catalogs instead
  of per-character cantrip creation. Skills moved in with Attributes as Stage 7.
  (The Anima Check step was removed by #5394: the magic check rolls the Path's
  stats and skill. See the 2026-12-02 entry at the top.)
- Every character has exactly one Tradition, including the self-taught `Unbound`
  tradition (no more NULL-tradition special-casing). `TraditionGiftGrant`
  (tradition × gift → signature technique extras) drives the CG gift list; the
  shared `PathGiftGrant.starter_techniques` pool (already used by
  `grant_path_magic` at the level-3 Durance crossing, ADR-0063 — unchanged) is
  reinterpreted as CG pick *availability*, not an automatic grant. The rankable
  **Tradition Training** distinction adds +1 starting technique pick per rank
  above the Unbound baseline of 1.
- `Organization.tradition` (nullable FK) lets orgs act as a tradition's teaching
  structure (chapters/academies); `Tradition.society` (no live consumer) is
  dropped. `Gift`/`Technique` gained `codex_entry` FKs so every CG catalog card
  can open a lore modal (#2410 pattern).
- Removed: the `Cantrip` model and its full API/admin/frontend stack, CG facet
  selection (`selected_facet_id` — verified dead at finalize), CG custom gift
  name/description, and the CG "Outcome Flavor" pick (`selected_consequence_pool_id`
  — only worked by baking a pool into a per-character technique row, which shared
  catalog techniques make impossible without new cast-path machinery).
- Rationale + rejected alternative (per-character gift/cantrip creation) recorded
  in ADR-0136. See `docs/systems/magic.md` and `docs/systems/character_creation.md`
  for the current model/endpoint shape.

## Built (2026-10-01, #4099: Personalizing magic from the start)

- The Gift stage gained a "make it yours" panel (`PersonalizationPanel`) under each
  chosen technique: a free name and description, plus up to three priced picks, a
  thread perk (a signature flourish until #4458), an early specialized form, and a price. Each priced pick is
  offered only when its catalog row carries a `creation_point_cost`, backed by `GET
  drafts/{id}/personalization-options/` and validated/costed through
  `draft_data["technique_personalizations"]` (a new `"magic"` CG-points breakdown
  category). Each of the four pieces draws as a collapsed summary row (the
  approved demo's Screen 1 funnel door) showing its current pick (or the
  `personalize_summary_none` copy key) and that pick's cost; clicking a row
  expands it to the picker beneath.
- Picks are written at finalize onto the hold (`CharacterTechnique.custom_name`
  /`custom_description`/`price`/`early_form`), never onto the shared catalog
  `Technique`; a perk pick (draft key `perk_id`) also weaves a TECHNIQUE thread (up to
  `CREATION_PERSONALIZATION_MAX_LEVEL`, 10, a new character's level cap per #4585 in stored
  thread levels since #5091) so an early perk never skips a
  crossing, and writes the holding at no perk points (`grant_creation_perk`). A Motif is seeded
  for every new character at finalize so a perk pick that needs a facet (a price or
  name/description pick carries no resonance of its own) can be offered once the gift
  resonance resolves.
- Personalization is creation-only this release (owner ruling, 2026-10-01); nothing
  in play lets a character rename or re-price a technique they already hold.
- Play surfaces (the sheet, the castable list, cast and combat narration) now show
  the owner's own name and price wherever the technique itself is already visible to
  that viewer.
- Rationale + rejected alternatives recorded in ADR-4099, which supersedes in part
  ADR-0136's "personalization starts at level 3" clause. See `docs/systems/magic.md`'s
  "Technique personalization" section and `docs/systems/character_creation.md`'s Magic
  API section for the full model/service/endpoint detail.

## Built (2026-07-11, #2162 — CGExplanation stage copy seeded)

- The `character_creation` cluster seeder now writes real heading/intro/desc prose
  for every one of the 11 stages via `CG_EXPLANATION_COPY`
  (`world.seeds.character_creation._seed_cg_explanations`, called from
  `seed_character_creation_dev()`), covering all 28 `copy?.<key>` lookups the stage
  components read (`frontend/src/character-creation/components/*Stage.tsx`). Rows
  are re-synced (`update_or_create`) on every seeder run so in-repo copy fixes keep
  reaching already-seeded deploys; staff can still edit any row directly in the
  admin. `CGExplanation` is now listed under the `character_creation` cluster in
  `seeded_models_by_cluster()` (Game Setup inventory).

## Built (2026-07-09, #2121 — guaranteed starting room)

- Every seeded `StartingArea`/`Beginnings` now resolves to a real room. The dev-seeded
  "Arx City" `StartingArea` gets a canonical fallback `Room`
  (`world.seeds.character_creation.ensure_canonical_fallback_room`) wired onto its
  `default_starting_room` whenever that FK is unset. `CharacterDraft.get_starting_room()`
  gained a third, loud-logged fallback tier (the same canonical room, looked up by its
  stable `db_key`) for any hand-built `StartingArea`/`Beginnings` combo that's missing a
  room — a freshly approved character never spawns with `location=None`; the prior
  "valid for early testing" silent-`None` behavior is retired.
- **2026-09-13, #3818:** the fallback room is found by its `RoomProfile.fixture_key`
  (`arx/fallback-starting-room`) through
  `world.character_creation.services.resolve_fallback_starting_room`, with the seeded
  name only as a last resort for a room seeded before fixture keys existed. Staff
  renamed the room "City Center" on production and the by-name lookup missed it, so
  Apostate landed nowhere. The seeder reuses the renamed room instead of minting a
  second one, and `Character.at_pre_puppet` sends a character with no location and no
  home there too, so entry always completes.

## Built (2026-07-07, #2062 — kinship graph; ADR-0097)

- Person-node genealogy replaces the FamilyMember stub: `Kinsperson` at five
  definition tiers (NPC-ladder aligned), typed parentage edges (biological /
  tree-of-souls / vampiric / adoptive / foster / acknowledged — N parents,
  any composition), `Union` edges (in-laws + step-parents DERIVED, never
  ambiguous again), `FamilyMembership` claims, and `Soul`/`SoulIncarnation`
  chains with per-life knowledge.
- Truth vs public record on every fact; hidden truths anchor Secrets
  (subject-unaware supported — the Misbegotten discovery loop rides
  investigation/clues natively).
- The app-in slot mountain: appable nodes with constraints + `KinSlotPool`
  fuzzy capacity; CG lineage stage claims a position (`KinSlotPicker`) and
  finalization binds the sheet, inheriting a living tree. Since #5130 the seat is
  the only way into an established family (no free entry, a family with no open
  seat is not offered), and each seat card says what the seat is to the head of the
  house (ADR-5130). Deferred
  definitions (leave parents blank, define later, review-gated).
- Surfaces: viewer-aware tree + slots REST (families list filterable by
  `has_open_positions`/`area_id`), telnet `sheet/family`, staff admin,
  PLACEHOLDER ducal demo seed (cluster `kinship`). (#3003) Character-sheet
  web surface: `kin/tree/<character_id>/` + `kin/relationship/?a=&b=` REST,
  rendered by the `KinshipPanel` sheet tab (`KinTreeGraph` + relationship
  readout). (#4210) The Kin block reads the family's own description and
  links a selected sheeted kinsperson to their sheet by a new
  `roster_entry_id` on the node. (#4209) The family page at `/families/:id`
  (keyed by the Family pk): the house's gate, the family's description, the
  roll in full-formal names with every played person linked, the tree in
  short names, the selected person with their relatedness to the viewer's
  own character, and the open seats; the sheet's House row, the org page's
  house block and the realm hub link to it, and no definition tier appears
  on any player kin surface (ADR-4209).
- Consumed next by #1884 (recognition, succession law, fealty).


**Status:** skeleton
**Depends on:** Magic, Traits, Skills, Distinctions, Species, Paths

## Overview
The 11-stage character creation flow that takes a player from concept to approved character. CG is the first experience every player has with the game, so it must be polished, informative, and exciting — setting the tone for everything that follows.

## Key Design Points
- 11 stages: Origin, Heritage, Lineage, Distinctions, Path, Gift, Attributes & Skills, Appearance, Identity, Final Touches, Review (#2426 — Skills moved in with Attributes; the old standalone "Magic" stage split into Path + Gift)
- Draft system allows saving and resuming in-progress characters
- Application review workflow with staff conversation threads
- Admin-editable CG copy text (CGExplanation key-value system) so lore text can be updated without code changes
- Tradition-gated staff-authored catalogs (`TraditionGiftGrant`/`PathGiftGrant`), not per-character-authored magic — a guided Tradition → Gift → Technique funnel narrows a bounded pick from real content instead of freeform creation (#2426)
- Tarot card naming ritual for familyless characters (78-card deck with surname derivation)
- Points budget system configurable via admin

## What Exists
- **Models:** Full stage models, CharacterDraft with stage tracking, DraftApplication with review workflow, CGExplanation KV store, CGPointBudget, `BeginningTradition` (tradition-per-beginning slate row, `state`/`own_wording`, #3675), `TraditionStateLine`, `SchoolingLine`, `DistinctionOffer`
- **APIs:** Complete viewsets and serializers for all stages, including the Gift-stage catalog reads (`gifts`, `technique-options`, #2426)
- **Frontend:** Full React components for all 11 stages — OriginStage, HeritageStage, LineageStage, DistinctionsStage, PathStage, GiftStage, AttributesStage, AppearanceStage, IdentityStage, FinalTouchesStage, ReviewStage. GiftStage runs the Tradition → Gift → Technique → Resonance funnel, then the fighting style and the magical training steps when they apply (the Anima Check step was removed by #5394); CG Points widget, Species cards, Tarot selection
- CG perspective panels (#3281): see the codex roadmap for what was built.
- Lineage step is per-beginning Upbringings (#3617): costed options, family paths, typed
  prompts with costed choices; family kinds are rows; recipe doc + ADR-0268/0269
- **Tests:** Comprehensive coverage of stages, serializers, services, application workflow

## What's Needed for MVP
- Email verification and approval flow needs testing/completion
- Hundreds of distinctions still need to be authored as game content
- Roster character system integration (characters that change players need strong records)
- Polish pass on UX — the skeleton works but the experience needs to feel exciting and informative

## Notes

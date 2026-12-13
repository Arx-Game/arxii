# Character Creation Frontend

Reference detail for this folder is in `REFERENCE.md` beside this file (the file tree, the
ChapterOffers props, per-stage behaviour, API endpoints); the system doc is `docs/systems/character_creation.md`.

This module provides the staged character creation UI flow.

## Structure

The file tree, with what each component draws, is in `REFERENCE.md`.

## A card is a box picked by its name (#5206)

A button may hold no other control: HTML forbids it, and a screen reader reads a button's
contents as one label, so a control inside it is never offered by itself. An unranked
`ChapterOffers` card therefore is a plain `div.stance.pickable` (plus `picked`, `busy`,
`cover`), and its name is the `button.pick-name` that picks it (`PickName`). The button's
`::after` is laid over the whole card, so a click anywhere on the card still picks it and
the keyboard's ring goes round the card; an effect's button is drawn above that cover
(`.stance .effect`). The button carries `aria-pressed`, and its `aria-describedby` names
the card's line, effects, lock reason and price, so they are read after the name. A test
finds a card through its button (`getByRole('button', { name })`, then
`.closest('.stance')` for the card's other text). A ranked card was already a
`div[role=group]` holding real buttons. The Glimpse tags, the schooling stances and the
Amnesiac card hold no other control and are still each one `button.stance`. The
`nested-control-reviewer` agent reads a diff for a control put inside a button, and
`LifeGrids.test.tsx` holds that the life page has none.

## A card click shows at once (#5134)

Every grid's cards and the schooling stances are disabled until the save answers: a second save would be built from the list the first is replacing.

## The points move with the click (#5141)

On a page that has distinction cards, anything that prints the draft's CG points or lists its picks reads `useShownPicks(draft)` (`useShownPicks.ts`), never `draft.cg_points_spent` or the saved list directly: the life page's ledger, the Lineage stage's "CG points" row, the Gift summary. A test that mocks `@/hooks/useDistinctions` and renders one of these must give the mock a `usePendingSync`.

## The spread follows the window (#5144)

Every stage shows the same record (owner ruling 2026-11-16, #5148: stage 3 "should appear identical to the other stages, and then just have the choices under it"). A stage that needs a list of its own in the panel does not replace the record: it gives `ChapterLeaf` `railSlot`, which keeps an empty `.rail-slot` at the foot of the `aside`, and a component deep inside the stage reads `useChapterRail()` and portals its list into the element it returns (null where there is no slot, and the list then renders where it is written). The life page's choices do this. To let a stage use the width, give it a layout that does (columns of entries, statistics side by side) and lift its cap; do not stretch a single column, which puts a row's name a screen-width from its controls.

## An element drawn through a portal is outside `.interview` (#5148)

Every rule in `cg.css` is written `.interview <selector>`, a descendant of the page's
root. An element rendered with `createPortal(..., document.body)` is not a descendant of
that root, so none of those rules reach it. The term definition box shipped that way in
#4874 and was a blank page-high sheet in the wrong place until #5148: its markup and
class names were right and no rule applied. Such an element carries the root class
itself (`className="interview popover"`, for the inks) and its rules name both classes on
the one element (`.interview.popover`), taking back what the root rule adds (the page's
`min-height`). `__tests__/portaledStyles.test.ts` holds this for every such element, and
the `portaled-style-reach-reviewer` agent reads a diff for the shape. Evidence for a
styled element is its computed style and its box in a browser, never its class name.

## Striking features (#5283)

Striking features are not picks. Their points are in the draft's own total, and `useShownPicks` re-prices only the cards (`picksCost`). A draft fixture needs `striking_features` and `striking_qualities`; `createMockDraft` gives no rows and the three qualities.

## Counts and names in copy (#5207)

A string built from a count uses `countNoun(count, noun)` (`utils.ts`), so one of a thing
reads "1 pick" and "1 kind". A name the server sends in lower case (a statistic) goes
through `capitalize` before it is printed beside a name that is not.

## The draft's name is composed in one place (#5369)

Anything that prints the character's full name calls `draftFullName(draft, fallback)`
(`utils.ts`): the first name, then the server's `draft.surname`, wearing the family's born
particle when the surname is the claimed family's own name ("Ysolde arn Valeweep"). The
side panel's Name row (`cgRecord`), Identity and Review all read it; they printed the bare
family name while Lineage's preview printed the particle. `joinParticle` lives beside it.
The Family row keeps the bare name. A draft fixture with a family needs `surname` set, as
the server sets it.

## What is typed is saved when its field is left (#5369)

Gift, Appearance, Identity and Final Touches each register one save with the page (Gift
and Identity through `useStageFormSave`, which holds the save they share)
(`BeforeLeave` in `types.ts`, through `onRegisterBeforeLeave`). The page runs it before
the stage changes and, quietly, whenever an input, textarea or select on the stage loses
focus (`handleFieldBlur` on `.chapter-column`), so a reload keeps what was typed. A quiet
save that fails returns false and asks nothing; only the save before leaving shows the
"Discard changes" question. `runStageSave` runs one save at a time: Next pressed from a
field waits for the field's save, then finds nothing left to send. A stage's save clears
its own dirty state after it answers (`reset(getValues())`), or every later blur would
send the same values again.

## A list of one arrives open (#5204)

Owner ruling 2026-11-18: "A list of one arrives open with its description and takes one
click. Nothing is chosen for the player." Every pick list of `Entry` rows passes
`open={isChosen || list.length === 1}`: the cities, beginnings, species (and the kinds
under a parent species), Paths, traditions, gifts and techniques. Never select the sole
entry for the player. The fighting styles show their description in the row itself and
stay closed.

## A stage opens at its top (#5198)

`CharacterCreationPage` sets the window's scroll to 0 when `draft.current_stage` changes,
whether by Next, Back or the stage list. A refetch of the same stage does not scroll.

## Key Features

Interface chrome is OOC and plain (stages, Next/Back, Select/Selected); in-character text is confined to realm/codex prose and the player's own words; the game never speaks for the player (#3540)

## Help entries on headings and labels (#5346)

Every chapter heading, section heading and plain field label is wrapped in `HelpWord`
(`@/help/HelpWord`). It finds a help entry by the words it shows; with none it renders the
words unchanged. Pass `copyKey` (and `paragraphKey`) when the words come from
`CGExplanation` rows, so staff can reword them in place with the Edit switch. Rules a new
stage must keep:

- Wrap a new heading or plain label. Do not wrap anything already clickable (an `Entry`,
  a card, a `ChoiceRow` option, a radio or switch label, the contents rail).
- A paragraph given as `paragraphKey` must draw nothing when its row is empty. Write
  `{copy?.x_desc && <p>...</p>}`, never `copy?.x_desc ?? 'fallback'` inside a `<p>`.
- Do not add an explaining paragraph under a heading. The explanation is the help entry.

Details: `docs/systems/help.md`.

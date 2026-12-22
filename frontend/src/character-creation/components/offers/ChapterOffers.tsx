/**
 * ChapterOffers (#3675), the reusable offers block every CG chapter mounts
 * in place of the retired Distinctions stage.
 *
 * A chapter (the tradition step, the Glimpse, Lineage, Appearance, the
 * personality grid) asks `useDraftOffers(draft.id, chapter)` for its own
 * visible/closed distinctions and hands them here. Selection reads
 * `useDraftDistinctions` (an offer is picked when a draft entry's
 * `offer_ids` includes it) and writes through `useSyncDistinctions`
 * immediately on toggle or rank change, there is no deferred save: the
 * stage that deferred is gone. Every current CHOICE entry (one whose
 * `arrivals` list actually contains `'choice'`, `syncHelpers.choiceOfferId`)
 * is resent on every sync so a toggle in one chapter never drops another
 * chapter's picks; carried and bundled-only entries are never sent, the
 * server reconciles those itself.
 *
 * Wraps ITSELF in the folio `.field`; callers pass `heading`/`hint` as
 * props and never wrap this component in a `.field` of their own. A caller
 * that needs an extra class on that same div (Lineage's `.field.conditional`
 * shape, #3675 fix round 1) passes `className`, merged onto `.field` -
 * never wraps this component in a second div of its own.
 */

import { Fragment, useCallback, useId, useMemo, type CSSProperties, type ReactNode } from 'react';
import { TermButton, TermPopover } from '@/components/term/DefinedTerm';
import { useTermPopover, type TermPopoverState } from '@/components/term/useTermPopover';
import { useHelp } from '@/help/helpContext';
import { useDraftDistinctions, useSyncDistinctions } from '@/hooks/useDistinctions';
import { cn } from '@/lib/utils';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import { useDraftOffers } from '../../queries';
import type { CharacterDraft, OfferChapter, OfferTerm, VisibleOffer } from '../../types';
import { RankControl } from './RankControl';
import { choiceEntries, choiceOfferId } from './syncHelpers';

interface ChapterOffersProps {
  draft: CharacterDraft;
  chapter: OfferChapter;
  /** Scope the chapter's offers to one axis's tags via `opener_label` (the Glimpse). */
  filter?: (offer: VisibleOffer) => boolean;
  /** Staff copy printed above the list, e.g. a question label. */
  heading?: string;
  /**
   * A `.tags > .tag.soft` chip printed right after `heading`, e.g. "optional"
   * (#3675 fix round 2, the demo marks every per-tag offer heading this
   * way). Omitted when `heading` itself is omitted.
   */
  headingTag?: string;
  /** Staff copy printed below the list, e.g. an explanatory note. */
  hint?: string;
  /**
   * Print the "From {opener_label}." attribution line. Defaults to true;
   * pass false when the caller's own `heading` already disambiguates which
   * tag opened the offer (the Glimpse's one-sub-block-per-tag layout,
   * #3675 fix round 1; the attribution line was compensating for the
   * per-axis heading that merged multiple tags' offers together).
   */
  showOpener?: boolean;
  /**
   * Locked "bundled" stances rendered BEFORE the offered ones, no toggle or
   * rank control - the answer already granted these for free (or a refund),
   * this just shows what arrived (#3675 Task 14). `player_line` is optional:
   * a bundled distinction's own line, when the caller has it. Keyed by
   * `offer_id`, the same id the offered rows key by (never the name - #3676).
   */
  bundled?: {
    offer_id: number;
    name: string;
    player_line?: string;
    cost_per_rank: number;
    max_rank: number;
  }[];
  /**
   * Merged onto this component's own `.field` div (#3675 fix round 1) so a
   * caller that needs the demo's `.field.conditional` shape (Lineage's
   * `ChosenAnswerOffers`) doesn't have to wrap this component in a second,
   * redundant div.
   */
  className?: string;
  /**
   * `.hint` line printed when the sync mutation fails (#3675 final fix F2).
   * Threaded from the caller's own copy query (mirrors `heading`/`hint`) off
   * copy key `offers_sync_error`; defaults to 'That pick did not save. Try
   * again.'.
   */
  syncErrorHint?: string;
  /**
   * The price-grammar words below (#3675 final fix F5), each threaded from
   * the caller's own copy query the same way `heading` is; every default
   * is the word that printed before this fix, so the demo-fidelity
   * assertions still hold with no caller override at all.
   */
  wordBundled?: string;
  wordPerRank?: string;
  wordSpent?: string;
  wordAwards?: string;
  /**
   * The fold (#3709): with `firstLook` (default true) a block of `foldUnder`
   * (default 5) or more offers shows the Beginning's pinned lines at rest, or
   * the first three by the server's order when none is pinned, and the rest
   * under one "See N more" line (`wordSeeMore`, with `{count}` filled in). A
   * shorter block never folds. `wordHeld` prints on a line whose distinction
   * the draft already holds from another offer.
   */
  firstLook?: boolean;
  foldUnder?: number;
  wordSeeMore?: string;
  wordHeld?: string;
  /**
   * One-of (#4124): the block's offers are alternatives, drawn across as a row of
   * cards with a round dot, and picking one drops any sibling already picked. The
   * server refuses two answers on a one-of beat as well; this keeps the page in
   * step without a round trip.
   */
  exclusive?: boolean;
  /**
   * The life grids (#4395): every offer a card in a three-column grid, its own label
   * first and the distinction under it when the label is the author's own words.
   */
  layout?: 'list' | 'grid';
  /**
   * A grid in the reading column (#5255): two cards across and one on a phone
   * (`.stances.grid.pair`, the Glimpse's rule), where the default three across is too
   * narrow for a description. A folded pair shows four cards at rest, two full rows,
   * where the other layouts show three.
   */
  pair?: boolean;
  /**
   * How many of this block's offers may be picked at once (#4395): an age-scaled
   * beat's allowance. At the allowance the unpicked cards read disabled; the server
   * refuses the extra pick as well. `null` or omitted is any number.
   */
  maxPicks?: number | null;
  /**
   * The block spends career points (#4829): `maxPicks` counts ranks, not cards, and a
   * ranked card shows its ranks as pips in its top right (a click sets the rank, the
   * pips past the points left are dimmed) instead of the +/- stepper.
   */
  pointsPicks?: boolean;
  /**
   * The life page (#4874, slice 9 of #4813). `groupBy` splits a grid under `.group-h`
   * headings, "Group (count)", in first-seen order, the ungrouped cards last with no
   * heading. `pricing="signed"` prints a grid card's price as a bare signed number in
   * its corner, `-N` in ink when you pay and `+N` in green when the world pays you,
   * nothing at all for a free card (Unremarkable); the default keeps the words the
   * list layouts print. `terms` turns the mechanics line into `+10 sailing; -5 martial`
   * built from `offer.effects`, each term showing its definition on hover (#5148).
   * `interceptPick` runs before a card click changes a pick; returning true means the
   * caller handled it (the cover-story flow: the next click after a secret mark sets
   * the cover instead of swapping). `coverOfferId` draws that card dashed.
   *
   * The personality grid (#5381) adds two. `pricing="toned"` prints a grid card's price
   * as a bare number coloured by what the card is: green for an advantage (it costs its
   * points), red for a disadvantage (it gives them back) and `0` in the soft ink for a
   * neutral card. `groupHeading` draws a group's heading in place of "Group (count)",
   * so a caller can print its own words for a group's key and wrap them in `HelpWord`.
   */
  groupBy?: (offer: VisibleOffer) => string;
  groupHeading?: (group: string, count: number) => ReactNode;
  pricing?: 'words' | 'signed' | 'toned';
  terms?: OfferTerm[];
  interceptPick?: (offer: VisibleOffer, selected: boolean) => boolean;
  coverOfferId?: number | null;
  /** The picks on this block marked secret (#4874): each wears `wordSecret`; the cover
   * card wears `wordCover`. */
  secretOfferIds?: number[];
  wordSecret?: string;
  wordCover?: string;
  /**
   * One more card drawn last in the block's grid (#5102): the life page's Amnesiac card. It
   * keeps the grid on the page even when the block has no offers open, so a section whose
   * answers the card closed can still un-pick it.
   */
  trailing?: ReactNode;
}

interface PriceWords {
  perRank: string;
  spent: string;
  awards: string;
}

/** Lines shown at rest when a folding block has no pinned line (#3709 fork a). */
const FIRST_LOOK_FALLBACK = 3;
/** Two across (#5255), four at rest fill two rows where three leave a lone card. */
const FIRST_LOOK_FALLBACK_PAIR = 4;
/** A block shorter than this never folds (#3709 fork e). */
const FOLD_UNDER = 5;

/** A signed price (#4874): the number a life card wears in its corner. `-N` when you
 * pay, `+N` when the world pays you, nothing for a free card. */
/**
 * The line under a card's name. A life-page (grid) card reads the distinction's own
 * description (#5099): the backgrounds offers' `player_line` is only the card's name again.
 */
function cardLine(offer: VisibleOffer, layout: 'list' | 'grid'): string {
  return layout === 'grid' ? offer.distinction_description : offer.player_line;
}

function SignedPrice({ cost, rank }: { cost: number; rank: number }) {
  const total = cost * Math.max(rank, 1);
  if (total === 0) return null;
  return total < 0 ? (
    <span className="award">{`+${-total}`}</span>
  ) : (
    <span className="cost">{`\u2212${total}`}</span>
  );
}

/** A toned price (#5381): the number a personality card wears in its corner. The colour
 * says which way the points go, and the card's group heading says it in words: green
 * for an advantage, which costs its points, red for a disadvantage, which gives them
 * back, and the soft ink for a neutral card's 0. */
function TonedPrice({ cost, rank }: { cost: number; rank: number }) {
  const total = cost * Math.max(rank, 1);
  if (total === 0) return <span className="neutral">0</span>;
  return <span className={total > 0 ? 'advantage' : 'disadvantage'}>{Math.abs(total)}</span>;
}

/** A grid card's price in its corner, or the list layouts' price line in words. */
function CardPrice({
  offer,
  rank,
  pricing,
  words,
}: {
  offer: VisibleOffer;
  rank: number;
  pricing: 'words' | 'signed' | 'toned';
  words: PriceWords;
}) {
  if (pricing === 'signed') return <SignedPrice cost={offer.cost_per_rank} rank={rank} />;
  if (pricing === 'toned') return <TonedPrice cost={offer.cost_per_rank} rank={rank} />;
  return <PriceLine offer={offer} rank={rank} words={words} />;
}

/** What stands before a term on the mechanics line: the signed magnitude (with a percent
 * sign for a percent lever, #5337), the immunity's words, or nothing for an effect with no
 * number. */
function effectPrefix(effect: VisibleOffer['effects'][number]): string {
  if (effect.immune) return 'Immune to negative ';
  if (effect.value === null) return '';
  const unit = effect.reads_as === 'percent' ? '%' : '';
  return `${effect.value < 0 ? '\u2212' : '+'}${Math.abs(effect.value)}${unit} `;
}

/** The mechanics line built from the effect rows (#4874): `+10 sailing; -5 martial`.
 * An effect whose term has a definition is a button (#5206): its number and its term
 * together, the term underlined. It shows the definition while the pointer or the keyboard
 * focus is on it (#5148); a click or tap pins it open, for a screen with no pointer. A
 * button is laid out as one piece, so the number goes inside it with the term: a term too
 * long for the rest of its line would otherwise drop to the next and leave its number
 * behind. An effect too long for the rest of the line starts the next one, and the
 * semicolon stays with the effect it ends. A term nobody has written a definition for is
 * plain text: the underline promises an explanation. An immunity reads as the list layouts
 * print it. The button is named by its own text, so the card's description, which reads
 * this line, says each effect once and nothing more. */
function EffectTerms({
  id,
  offer,
  defined,
  popover,
}: {
  /** The line's id: the card's pick button names it as part of its description. */
  id: string;
  offer: VisibleOffer;
  /** Whether a term has a definition to show. */
  defined: (name: string) => boolean;
  popover: TermPopoverState;
}) {
  if (offer.effects.length === 0) return null;
  const last = offer.effects.length - 1;
  return (
    <span className="fx" id={id}>
      {offer.effects.map((effect, i) => {
        const prefix = effectPrefix(effect);
        const end = i < last ? ';' : '';
        return (
          <Fragment key={`${effect.target}-${i}`}>
            {i > 0 && ' '}
            {defined(effect.target) ? (
              <TermButton name={effect.target} className="effect" popover={popover}>
                {prefix}
                <span className="term">{effect.label}</span>
                {end}
              </TermButton>
            ) : (
              `${prefix}${effect.label}${end}`
            )}
          </Fragment>
        );
      })}
    </span>
  );
}

/**
 * The name of an unranked card, as the button that picks it (#5206). The card around it is
 * a plain box, so a term on the card can be a button too: a button may hold no other
 * control. The button's `::after` covers the card (`cg.css`, `.stance .pick-name`), so a click
 * anywhere on the card still picks it. The card's other lines are the button's
 * description, read after its name.
 */
function PickName({
  offer,
  selected,
  busy,
  disabled,
  describedBy,
  onPick,
}: {
  offer: VisibleOffer;
  selected: boolean;
  /** The card cannot be picked now: locked, saving, or its block is full. */
  busy: boolean;
  /** Whether the button also refuses the click; false while a caller intercepts it. */
  disabled: boolean;
  describedBy: string;
  onPick: () => void;
}) {
  return (
    <button
      type="button"
      className="pick-name"
      aria-pressed={selected}
      aria-disabled={busy || undefined}
      aria-describedby={describedBy}
      disabled={disabled}
      onClick={onPick}
    >
      {offer.name}
    </button>
  );
}

/**
 * The Edit mark on a card (#5654), drawn only for staff with the Edit switch on. It opens
 * the card's words in the staff editor: the name, the description and each effect's words.
 * It stands beside the name's button, never inside it, and above the cover that button
 * lays over the card (`cg.css`, `.stance .help-edit-mark`), so pressing it does not pick.
 */
function CardEditMark({ offer }: { offer: VisibleOffer }) {
  const help = useHelp();
  if (!help?.editing) return null;
  return (
    <button
      type="button"
      className="help-edit-mark"
      aria-label={`Edit ${offer.distinction_name}`}
      aria-pressed={help.editTarget?.distinctionId === offer.distinction_id}
      onClick={(event) => {
        event.stopPropagation();
        help.edit({ name: offer.distinction_name, distinctionId: offer.distinction_id });
      }}
    >
      Edit
    </button>
  );
}

/** Which of a card's optional lines it shows. */
interface CardLines {
  distinction: boolean;
  effects: boolean;
  locked: boolean;
  secret: boolean;
  cover: boolean;
}

/** The ids of the lines a card shows under its name, in reading order. */
function cardLineIds(about: string, lines: CardLines): string {
  return [
    lines.distinction && `${about}-distinction`,
    `${about}-line`,
    lines.effects && `${about}-fx`,
    lines.locked && `${about}-locked`,
    lines.secret && `${about}-secret`,
    lines.cover && `${about}-cover`,
    `${about}-price`,
  ]
    .filter(Boolean)
    .join(' ');
}

/** Which optional lines this card shows, for its layout and its marks. */
function cardLines(
  offer: VisibleOffer,
  layout: 'list' | 'grid',
  withTerms: boolean,
  marks: { secret: boolean; cover: boolean }
): CardLines {
  return {
    distinction:
      layout === 'grid' && Boolean(offer.distinction_name) && offer.distinction_name !== offer.name,
    effects: withTerms ? offer.effects.length > 0 : Boolean(offer.effect_line),
    locked: offer.is_locked,
    secret: marks.secret,
    cover: marks.cover,
  };
}

/** A card's mechanics line: the effects with their terms where the block has terms, the
 * offer's own written line where it has not. */
function CardEffects({
  id,
  offer,
  withTerms,
  defined,
  popover,
}: {
  id: string;
  offer: VisibleOffer;
  withTerms: boolean;
  defined: (name: string) => boolean;
  popover: TermPopoverState;
}) {
  if (withTerms) return <EffectTerms id={id} offer={offer} defined={defined} popover={popover} />;
  if (!offer.effect_line) return null;
  return (
    <span className="fx" id={id}>
      {offer.effect_line}
    </span>
  );
}

/** The lines under a card's name. Each carries the id the pick button's description names
 * (`cardLineIds`), so what is listed there is rendered here. */
function CardText({
  about,
  offer,
  lines,
  layout,
  showOpener,
  effects,
  wordSecret,
  wordCover,
}: {
  about: string;
  offer: VisibleOffer;
  lines: CardLines;
  layout: 'list' | 'grid';
  showOpener: boolean;
  effects: ReactNode;
  wordSecret?: string;
  wordCover?: string;
}) {
  return (
    <>
      {lines.distinction && (
        <span className="g" id={`${about}-distinction`}>
          {offer.distinction_name}
        </span>
      )}
      <span className="g" id={`${about}-line`}>
        {cardLine(offer, layout)}
        {showOpener && offer.opener_label && <i> From {offer.opener_label}.</i>}
      </span>
      {effects}
      {lines.locked && (
        <span className="locked" id={`${about}-locked`}>
          {offer.lock_reason}
        </span>
      )}
      {lines.secret && (
        <span className="secret" id={`${about}-secret`}>
          {wordSecret ?? 'Secret: select a cover story below'}
        </span>
      )}
      {lines.cover && (
        <span className="secret" id={`${about}-cover`}>
          {wordCover ?? 'Cover story'}
        </span>
      )}
    </>
  );
}

/** What a card's block lends it: whether it is full, saving, spends career points and how
 * many are left, and whether a full block can move a point to an unpicked card. */
interface BlockState {
  full: boolean;
  saving: boolean;
  pointsPicks: boolean;
  pointsLeft: number | null;
  canSwap: boolean;
}

/** How one card stands in its block (#4829, #5202). */
function cardState(offer: VisibleOffer, rank: number, block: BlockState) {
  const selected = rank > 0;
  const ranked = offer.max_rank > 1;
  // A full career-point block does not grey the cards it could still swap into: a press
  // moves a point from the lowest pick to this card (#5202).
  const swapsIn = block.canSwap && !selected && !offer.held;
  const waiting = block.full && !selected && !swapsIn;
  const busy = offer.is_locked || block.saving || waiting;
  // On a career-point grid a ranked card's rank is its pips (`RankPips`, #4829).
  const pips = block.pointsPicks && ranked && !offer.held;
  // A swap gives the card one point, so a full block leaves an unpicked card its first pip.
  const roomLeft = block.pointsLeft === null ? offer.max_rank : rank + block.pointsLeft;
  const reach = swapsIn ? 1 : roomLeft;
  // An unranked card nobody holds is picked by its name (`PickName`); so is a ranked card
  // on a career-point grid until it has a rank, and the name's cover makes the whole card
  // press for rank one (#5202).
  const pickable = !offer.held && (!ranked || (pips && !selected));
  return { selected, ranked, swapsIn, busy, pips, reach, pickable };
}

/** A ranked card's ranks as pips (#4829), in the card's top right on a career-point grid.
 * A pip at or under the held rank is on; one past the points this card could still take
 * is off; a click sets that rank (the first pip of an unpicked card picks it; the held
 * rank's own pip clears it). Each pip is a 1.5rem press target around a smaller dot
 * (`cg.css`, #5202). */
function RankPips({
  offer,
  rank,
  reach,
  saving,
  onRank,
}: {
  offer: VisibleOffer;
  rank: number;
  /** The highest rank the block's remaining points allow this card. */
  reach: number;
  saving: boolean;
  onRank: (rank: number) => void;
}) {
  const pips = Array.from({ length: offer.max_rank }, (_, i) => i + 1);
  return (
    <span
      className="pips"
      role="group"
      aria-label={`${offer.name}, rank ${rank} of ${offer.max_rank}`}
    >
      {pips.map((pip) => {
        const on = pip <= rank;
        const off = pip > reach;
        return (
          <button
            key={pip}
            type="button"
            className={cn('pip', on && 'on', off && 'off')}
            aria-pressed={on}
            aria-label={`${offer.name}, rank ${pip}`}
            disabled={(offer.is_locked || saving || off) && !on}
            onClick={(e) => {
              e.stopPropagation();
              onRank(pip === rank ? 0 : pip);
            }}
          />
        );
      })}
    </span>
  );
}

/** The price line: per-rank (plus a spent/refund total once picked) for a
 * ranked offer, a refund, or the flat cost for an unranked one. */
function PriceLine({
  offer,
  rank,
  words,
}: {
  offer: VisibleOffer;
  rank: number;
  words: PriceWords;
}) {
  if (offer.max_rank > 1) {
    const spent = offer.cost_per_rank * rank;
    return (
      <>
        <span className={offer.cost_per_rank < 0 ? 'award' : 'cost'}>
          {offer.cost_per_rank} {words.perRank}
        </span>
        {rank > 0 && (
          <span className={spent < 0 ? 'award' : 'cost'}>
            {spent} {words.spent}
          </span>
        )}
      </>
    );
  }
  if (offer.cost_per_rank < 0) {
    return (
      <span className="award">
        {words.awards} {-offer.cost_per_rank}
      </span>
    );
  }
  return <span className="cost">{offer.cost_per_rank}</span>;
}

/** The price line for a `bundled` row: same shape as `PriceLine`, off a
 * plain `{cost_per_rank, max_rank}` pair rather than a full `VisibleOffer` -
 * a bundled distinction carries no rank state of its own to spend against. */
function BundledPriceLine({
  item,
  words,
}: {
  item: { cost_per_rank: number; max_rank: number };
  words: PriceWords;
}) {
  if (item.max_rank > 1) {
    return (
      <span className={item.cost_per_rank < 0 ? 'award' : 'cost'}>
        {item.cost_per_rank} {words.perRank}
      </span>
    );
  }
  if (item.cost_per_rank < 0) {
    return (
      <span className="award">
        {words.awards} {-item.cost_per_rank}
      </span>
    );
  }
  return <span className="cost">{item.cost_per_rank}</span>;
}

function partitionOffers(
  offers: VisibleOffer[],
  firstLook: boolean,
  foldUnder: number,
  fallback: number
) {
  let atRest = offers;
  let folded: VisibleOffer[] = [];
  if (firstLook && offers.length >= foldUnder) {
    const pinned = offers.filter((o) => o.first_look);
    atRest = pinned.length > 0 ? pinned : offers.slice(0, fallback);
    folded = pinned.length > 0 ? offers.filter((o) => !o.first_look) : offers.slice(fallback);
  }
  return { atRest, folded };
}

function groupOffers(
  atRest: VisibleOffer[],
  groupBy: ChapterOffersProps['groupBy']
): [string, VisibleOffer[]][] {
  const grouped = new Map<string, VisibleOffer[]>();
  for (const offer of atRest) {
    const key = groupBy ? groupBy(offer) : '';
    const list = grouped.get(key) ?? [];
    list.push(offer);
    grouped.set(key, list);
  }
  const groups: [string, VisibleOffer[]][] = [
    ...[...grouped.entries()].filter(([key]) => key !== ''),
    ...[...grouped.entries()].filter(([key]) => key === ''),
  ];
  if (groups.length === 0) groups.push(['', []]);

  return groups;
}

export function ChapterOffers({
  draft,
  chapter,
  filter,
  heading,
  headingTag,
  hint,
  showOpener = true,
  bundled = [],
  className,
  syncErrorHint,
  wordBundled,
  wordPerRank,
  wordSpent,
  wordAwards,
  firstLook = true,
  foldUnder = FOLD_UNDER,
  wordSeeMore,
  wordHeld,
  exclusive = false,
  layout = 'list',
  pair = false,
  maxPicks = null,
  pointsPicks = false,
  groupBy,
  groupHeading,
  pricing = 'words',
  terms,
  interceptPick,
  coverOfferId = null,
  secretOfferIds = [],
  wordSecret,
  wordCover,
  trailing,
}: ChapterOffersProps) {
  const { data: offersData, isLoading } = useDraftOffers(draft.id, chapter);
  const { data: draftDistinctions } = useDraftDistinctions(draft.id);
  const syncDistinctions = useSyncDistinctions(draft.id);
  // The one open term popover (#4874, #5148): hovering or focusing shows it, a click pins
  // it (the shared ``useTermPopover``, which the sheet's Bonuses band uses too).
  const termPopover = useTermPopover();
  const openTerm = termPopover.openTerm;
  // The stem of every card line's id on this block.
  const blockId = useId();
  const termDefinition = useMemo(() => {
    const map = new Map<string, OfferTerm>();
    for (const term of terms ?? []) map.set(term.name, term);
    return map;
  }, [terms]);
  const termDefined = useCallback(
    (name: string) => Boolean(termDefinition.get(name)?.definition.trim()),
    [termDefinition]
  );
  const priceWords: PriceWords = {
    perRank: wordPerRank ?? 'per rank',
    spent: wordSpent ?? 'spent',
    awards: wordAwards ?? 'Awards',
  };

  const entryByOfferId = useMemo(() => {
    const map = new Map<number, DraftDistinctionEntry>();
    for (const entry of draftDistinctions ?? []) {
      for (const id of entry.offer_ids) {
        if (typeof id === 'number') map.set(id, entry);
      }
    }
    return map;
  }, [draftDistinctions]);

  // While a save is in flight the cards read what it is writing (#5134): the clicked
  // card is picked, and an exclusive sibling let go, before the server answers. A card
  // held some other way than by choice (bundled, carried) is not in a save and keeps
  // its rank. When the save fails the cards fall back to the saved list.
  const pendingSync = syncDistinctions.pendingEntries ?? null;
  const saving = pendingSync !== null || syncDistinctions.isPending;
  const rankOf = useCallback(
    (offerId: number): number => {
      const entry = entryByOfferId.get(offerId);
      if (pendingSync === null) return entry?.rank ?? 0;
      const writing = pendingSync.filter((e) => e.offer_id === offerId).map((e) => e.rank);
      if (writing.length > 0) return Math.max(...writing);
      return entry && choiceOfferId(entry) !== offerId ? entry.rank : 0;
    },
    [entryByOfferId, pendingSync]
  );

  // The block's own offer ids (#4124): an exclusive block drops a sibling pick when
  // another is taken.
  const blockOfferIds = useMemo(
    () =>
      new Set(
        (offersData?.offers ?? [])
          .filter((offer) => (filter ? filter(offer) : true))
          .map((offer) => offer.offer_id)
      ),
    [offersData, filter]
  );

  const applyRank = useCallback(
    (offer: VisibleOffer, rank: number) => {
      const base = choiceEntries(draftDistinctions).filter(
        (e) =>
          e.id !== offer.distinction_id && !(exclusive && rank > 0 && blockOfferIds.has(e.offer_id))
      );
      const next =
        rank > 0 ? [...base, { id: offer.distinction_id, rank, offer_id: offer.offer_id }] : base;
      syncDistinctions.mutate(next);
    },
    [draftDistinctions, syncDistinctions, exclusive, blockOfferIds]
  );

  const applySwap = (offer: VisibleOffer, lowest: VisibleOffer) => {
    // One save: the lowest-ranked pick gives up a point (its last one removes it) and the
    // pressed card takes rank one (#5202).
    const lowestRank = rankOf(lowest.offer_id);
    const base = choiceEntries(draftDistinctions).flatMap((e) => {
      if (e.id !== lowest.distinction_id) return [e];
      return lowestRank > 1 ? [{ ...e, rank: lowestRank - 1 }] : [];
    });
    syncDistinctions.mutate([
      ...base,
      { id: offer.distinction_id, rank: 1, offer_id: offer.offer_id },
    ]);
  };

  if (isLoading) {
    return (
      <p className="ledger-line" aria-busy="true">
        Loading offers…
      </p>
    );
  }

  // A card the route closes is absent from `offers` and named nowhere: the player chose
  // the beginning, so there is nothing to swap and nothing to explain (#4979).
  const offers = (offersData?.offers ?? []).filter((offer) => (filter ? filter(offer) : true));

  if (offers.length === 0 && bundled.length === 0 && !trailing) return null;

  // The allowance (#4395): once this block holds as many picks as it allows, the rest
  // wait; an exclusive block swaps instead, so it never counts as full. A block that
  // spends career points (#4829) counts ranks: a rank-four card is four of them.
  const pickedHere = pointsPicks
    ? offers.reduce((sum, o) => sum + rankOf(o.offer_id), 0)
    : offers.filter((o) => rankOf(o.offer_id) > 0).length;
  const full =
    !exclusive && maxPicks !== null && (pointsPicks || maxPicks > 1) && pickedHere >= maxPicks;
  // The points still free in this block, for the pips (#4829); null when nothing bounds it.
  const pointsLeft = pointsPicks && maxPicks !== null ? Math.max(0, maxPicks - pickedHere) : null;
  // Where a point comes from when a full career-point block takes another card (#5202):
  // the lowest-ranked pick, the first in the grid's order on a tie.
  const lowestPick =
    full && pointsPicks
      ? offers
          .filter((o) => !o.held && rankOf(o.offer_id) > 0)
          .reduce<VisibleOffer | null>(
            (low, o) => (low === null || rankOf(o.offer_id) < rankOf(low.offer_id) ? o : low),
            null
          )
      : null;

  // The fold (#3709): the Beginning's pinned lines show at rest; when none is
  // pinned the first three by the server's order stand in; everything else waits
  // under one "See N more" line. A short block never folds.
  const { atRest, folded } = partitionOffers(
    offers,
    firstLook,
    foldUnder,
    pair ? FIRST_LOOK_FALLBACK_PAIR : FIRST_LOOK_FALLBACK
  );
  const seeMore = (wordSeeMore ?? 'See {count} more').replace('{count}', String(folded.length));
  // The groups (#4874): headings in first-seen order, the ungrouped cards last under
  // none; without `groupBy` one unnamed group holds every card at rest.
  const groups = groupOffers(atRest, groupBy);

  const renderOffer = (offer: VisibleOffer) => {
    const rank = rankOf(offer.offer_id);
    const { selected, ranked, swapsIn, busy, pips, reach, pickable } = cardState(offer, rank, {
      full,
      saving,
      pointsPicks,
      pointsLeft,
      canSwap: lowestPick !== null,
    });
    const isCover = coverOfferId !== null && coverOfferId === offer.offer_id;
    // The card's own press takes rank one, or swaps a point in when the block is full.
    const takeOne = () => {
      if (swapsIn && lowestPick !== null) applySwap(offer, lowestPick);
      else applyRank(offer, 1);
    };
    const toggle = () => {
      if (interceptPick?.(offer, selected)) return;
      if (selected) applyRank(offer, 0);
      else takeOne();
    };
    const setRank = (next: number) => {
      if (rank === 0 && next === 1) takeOne();
      else applyRank(offer, next);
    };
    const about = `${blockId}-${offer.offer_id}`;
    const withTerms = Boolean(terms);
    const lines = cardLines(offer, layout, withTerms, {
      secret: secretOfferIds.includes(offer.offer_id),
      cover: isCover,
    });
    const body = (
      <>
        <span className={exclusive ? 'dot' : 'dot sq'} />
        <span>
          <b>
            {pickable ? (
              <PickName
                offer={offer}
                selected={selected}
                busy={busy}
                disabled={busy && !interceptPick}
                describedBy={cardLineIds(about, lines)}
                onPick={toggle}
              />
            ) : (
              offer.name
            )}
            <CardEditMark offer={offer} />
            {ranked && !offer.held && !pips && (
              <RankControl
                name={offer.name}
                rank={rank}
                max={offer.max_rank}
                disabled={busy}
                onChange={(next) => applyRank(offer, next)}
              />
            )}
          </b>
          <CardText
            about={about}
            offer={offer}
            lines={lines}
            layout={layout}
            showOpener={showOpener}
            effects={
              <CardEffects
                id={`${about}-fx`}
                offer={offer}
                withTerms={withTerms}
                defined={termDefined}
                popover={termPopover}
              />
            }
            wordSecret={wordSecret}
            wordCover={wordCover}
          />
        </span>
        <span className="price" id={`${about}-price`}>
          {offer.held && <span className="locked">{wordHeld ?? 'held'}</span>}
          <CardPrice offer={offer} rank={rank} pricing={pricing} words={priceWords} />
        </span>
        {pips && (
          <RankPips offer={offer} rank={rank} reach={reach} saving={saving} onRank={setRank} />
        )}
      </>
    );
    // Held elsewhere (#3709): the draft already has this distinction from
    // another line, so this one reads held and offers no toggle.
    if (offer.held) {
      return (
        <li key={offer.offer_id}>
          <div className="stance" aria-pressed="true" aria-disabled="true">
            {body}
          </div>
        </li>
      );
    }
    return (
      <li key={offer.offer_id}>
        {ranked ? (
          <div
            className={cn(
              'stance',
              pips && 'ranked',
              pickable && 'pickable',
              // A card with a rank is picked: its box is filled, as an unranked card's is.
              selected && 'picked',
              isCover && 'cover'
            )}
            style={pips ? ({ '--pips': offer.max_rank } as CSSProperties) : undefined}
            role="group"
            aria-label={offer.name}
            aria-disabled={busy || undefined}
          >
            {body}
          </div>
        ) : (
          <div
            className={cn(
              'stance',
              'pickable',
              selected && 'picked',
              busy && 'busy',
              isCover && 'cover'
            )}
          >
            {body}
          </div>
        )}
      </li>
    );
  };

  return (
    <div className={cn('field', className)}>
      {heading && (
        <label>
          {heading}
          {headingTag && (
            <span className="tags">
              <span className="tag soft">{headingTag}</span>
            </span>
          )}
        </label>
      )}
      {groups.map(([group, members]) => (
        <div key={group || '\u0000'} className="offer-group">
          {group && (
            <div className="group-h">
              {groupHeading ? groupHeading(group, members.length) : `${group} (${members.length})`}
            </div>
          )}
          <ul
            className={cn(
              'stances',
              exclusive && 'oneof',
              layout === 'grid' && 'grid',
              pair && 'pair'
            )}
          >
            {group === groups[0][0] &&
              bundled.map((item) => (
                <li key={item.offer_id}>
                  <div className="stance" aria-pressed="true" aria-disabled="true">
                    <span className="dot sq" />
                    <span>
                      <b>{item.name}</b>
                      {item.player_line && <span className="g">{item.player_line}</span>}
                    </span>
                    <span className="price">
                      <span className="locked">{wordBundled ?? 'bundled'}</span>
                      <BundledPriceLine item={item} words={priceWords} />
                    </span>
                  </div>
                </li>
              ))}
            {members.map(renderOffer)}
            {group === groups.at(-1)?.[0] && trailing}
          </ul>
        </div>
      ))}
      {/* Through a portal (#4874): the life block is a size container, which would
          otherwise anchor a fixed box to itself instead of the viewport. */}
      <TermPopover
        openTerm={openTerm}
        label={(openTerm && termDefinition.get(openTerm.name)?.label) ?? openTerm?.name ?? ''}
        definition={(openTerm && termDefinition.get(openTerm.name)?.definition) ?? ''}
        scope="interview"
      />
      {folded.length > 0 && (
        <details className="more">
          <summary>{seeMore}</summary>
          {/* A folded grid keeps its cards (#5255). */}
          <ul className={cn('stances', layout === 'grid' && 'grid', pair && 'pair')}>
            {folded.map(renderOffer)}
          </ul>
        </details>
      )}
      {hint && <span className="hint">{hint}</span>}
      {syncDistinctions.isError && (
        <span className="hint">{syncErrorHint ?? 'That pick did not save. Try again.'}</span>
      )}
    </div>
  );
}

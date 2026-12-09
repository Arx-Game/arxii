/**
 * ChapterOffers Component Tests (#3675).
 *
 * The reusable offers block every CG chapter mounts in place of the retired
 * Distinctions stage: renders a chapter's visible offers as folio stances,
 * writes selection through `useSyncDistinctions` immediately, and prints the
 * closed list with its reason.
 */

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { ChapterOffers } from '../../../components/offers/ChapterOffers';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import type { OffersResponse, VisibleOffer } from '../../../types';
import { createMockDraft } from '../../fixtures';
import { renderWithCharacterCreationProviders } from '../../testUtils';
import { unreachableClasses } from './classGuard';

const mutate = vi.fn();
// Mutable so a test can flip isPending/isError before rendering (F2, #3675
// final fix): a real useMutation() exposes both while a PUT is in flight or
// after it fails.
// `pendingEntries` is the picks a save in flight is writing (#5134), from this grid
// or another on the page; absent in a test that does not set it.
let syncState: {
  isPending: boolean;
  isError: boolean;
  pendingEntries?: { id: number; rank: number; offer_id: number }[] | null;
} = { isPending: false, isError: false };

vi.mock('../../../queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../queries')>()),
  useDraftOffers: () => ({ data: offersResponse, isLoading: false }),
}));

vi.mock('@/hooks/useDistinctions', () => ({
  useDraftDistinctions: () => ({ data: draftDistinctions }),
  useSyncDistinctions: () => ({ mutate, ...syncState }),
}));

const silverTongue: VisibleOffer = {
  offer_id: 101,
  distinction_id: 1,
  name: 'Silver Tongue',
  distinction_name: 'Silver Tongue',
  distinction_description: '',
  player_line: 'You always know the right thing to say.',
  chapter: 'glimpse',
  arrives_as: 'choice',
  opener_label: 'Mark',
  cost_per_rank: -25,
  max_rank: 1,
  is_locked: false,
  lock_reason: '',
  opener_key: '',
  first_look: false,
  held: false,
  effect_line: '',
  group: '',
  asks_figure_name: false,
  effects: [],
};

const magicalScar: VisibleOffer = {
  offer_id: 102,
  distinction_id: 2,
  name: 'Magical Scar',
  distinction_name: 'Magical Scar',
  distinction_description: '',
  player_line: 'A scar that answers magic. Deeper answers more.',
  chapter: 'glimpse',
  arrives_as: 'choice',
  opener_label: '',
  cost_per_rank: 5,
  max_rank: 3,
  is_locked: false,
  lock_reason: '',
  opener_key: '',
  first_look: false,
  held: false,
  effect_line: '',
  group: '',
  asks_figure_name: false,
  effects: [],
};

const highborn: VisibleOffer = {
  offer_id: 103,
  distinction_id: 3,
  name: 'Highborn',
  distinction_name: 'Highborn',
  distinction_description: '',
  player_line: 'Blood runs true.',
  chapter: 'glimpse',
  arrives_as: 'choice',
  opener_label: 'Public',
  cost_per_rank: 20,
  max_rank: 1,
  is_locked: true,
  lock_reason: 'Unavailable because mutually exclusive with Generational Talent',
  opener_key: '',
  first_look: false,
  held: false,
  effect_line: '',
  group: '',
  asks_figure_name: false,
  effects: [],
};

/** A CHOICE entry from a different chapter's offer, to prove a toggle never drops it. */
const otherChapterEntry: DraftDistinctionEntry = {
  distinction_id: 50,
  distinction_name: 'Leal Agent',
  distinction_slug: 'leal-agent',
  category_slug: 'social',
  rank: 2,
  max_rank: 1,
  cost: 10,
  notes: '',
  offer_ids: [999],
  sources: ['A house bought you out'],
  arrivals: ['choice'],
};

let offersResponse: OffersResponse;
let draftDistinctions: DraftDistinctionEntry[];

beforeEach(() => {
  mutate.mockClear();
  syncState = { isPending: false, isError: false };
  offersResponse = {
    offers: [silverTongue, magicalScar, highborn],
    terms: [],
    glimpse_cards: [],
  };
  draftDistinctions = [otherChapterEntry];
});

describe('ChapterOffers', () => {
  it('renders offers with their price, opener label and award/per-rank formats', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(screen.getByText('Silver Tongue')).toBeInTheDocument();
    expect(screen.getByText('You always know the right thing to say.')).toBeInTheDocument();
    expect(screen.getByText('From Mark.')).toBeInTheDocument();
    expect(screen.getByText('Awards 25')).toBeInTheDocument();
    expect(screen.getByText('Magical Scar')).toBeInTheDocument();
    expect(screen.getByText('5 per rank')).toBeInTheDocument();
  });

  it('the price-grammar words route through their own props (#3675 final fix F5)', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers
        draft={createMockDraft()}
        chapter="glimpse"
        wordPerRank="par la marque"
        wordAwards="Rembourse"
      />
    );
    expect(screen.getByText('Rembourse 25')).toBeInTheDocument();
    expect(screen.getByText('5 par la marque')).toBeInTheDocument();
    expect(screen.queryByText('Awards 25')).not.toBeInTheDocument();
    expect(screen.queryByText('5 per rank')).not.toBeInTheDocument();
  });

  it('a bundled row prints its own wordBundled override', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers
        draft={createMockDraft()}
        chapter="glimpse"
        wordBundled="groupé"
        bundled={[{ offer_id: 700, name: 'A Bundled Grant', cost_per_rank: 0, max_rank: 1 }]}
      />
    );
    expect(screen.getByText('groupé')).toBeInTheDocument();
    expect(screen.queryByText('bundled')).not.toBeInTheDocument();
  });

  it('toggling an offer syncs every CHOICE entry, including the new offer_id', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    await user.click(screen.getByRole('button', { name: /Silver Tongue/ }));
    expect(mutate).toHaveBeenCalledWith([
      { id: 50, rank: 2, offer_id: 999 },
      { id: 1, rank: 1, offer_id: 101 },
    ]);
  });

  it('toggling an offer sends a sync body without a bundled-only entry (#3675 final fix F1)', async () => {
    const bundledOnly: DraftDistinctionEntry = {
      distinction_id: 60,
      distinction_name: 'Household Retainer',
      distinction_slug: 'household-retainer',
      category_slug: 'social',
      rank: 1,
      max_rank: 1,
      cost: 0,
      notes: '',
      offer_ids: [888],
      sources: ['A group question'],
      arrivals: ['bundled'],
    };
    draftDistinctions = [otherChapterEntry, bundledOnly];
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    await user.click(screen.getByRole('button', { name: /Silver Tongue/ }));
    expect(mutate).toHaveBeenCalledWith([
      { id: 50, rank: 2, offer_id: 999 },
      { id: 1, rank: 1, offer_id: 101 },
    ]);
    const [syncBody] = mutate.mock.calls[0];
    expect(syncBody.some((row: { id: number }) => row.id === 60)).toBe(false);
  });

  it('disables the toggle and rank controls while the sync mutation is pending (#3675 final fix F2)', () => {
    syncState = { isPending: true, isError: false };
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(screen.getByRole('button', { name: /Silver Tongue/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Raise Magical Scar' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Lower Magical Scar' })).toBeDisabled();
  });

  describe('while a save is in flight (#5134)', () => {
    const silverTongueHeld: DraftDistinctionEntry = {
      ...otherChapterEntry,
      distinction_id: 1,
      distinction_name: 'Silver Tongue',
      rank: 1,
      offer_ids: [101],
    };

    it('the card being saved shows picked before the server answers', () => {
      // The saved list does not hold Silver Tongue yet; the save in flight does.
      syncState = {
        isPending: true,
        isError: false,
        pendingEntries: [
          { id: 50, rank: 2, offer_id: 999 },
          { id: 1, rank: 1, offer_id: 101 },
        ],
      };
      renderWithCharacterCreationProviders(
        <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
      );
      expect(screen.getByRole('button', { name: /Silver Tongue/ })).toHaveAttribute(
        'aria-pressed',
        'true'
      );
    });

    it('a card the save lets go shows unpicked at once', () => {
      draftDistinctions = [otherChapterEntry, silverTongueHeld];
      syncState = {
        isPending: true,
        isError: false,
        pendingEntries: [{ id: 50, rank: 2, offer_id: 999 }],
      };
      renderWithCharacterCreationProviders(
        <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
      );
      expect(screen.getByRole('button', { name: /Silver Tongue/ })).toHaveAttribute(
        'aria-pressed',
        'false'
      );
    });

    it('a card held some other way than by choice keeps its state through a save', () => {
      // Bundled by a Lineage answer: no save carries it, so no save lets it go.
      draftDistinctions = [{ ...silverTongueHeld, arrivals: ['bundled'] }];
      syncState = { isPending: true, isError: false, pendingEntries: [] };
      renderWithCharacterCreationProviders(
        <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
      );
      expect(screen.getByRole('button', { name: /Silver Tongue/ })).toHaveAttribute(
        'aria-pressed',
        'true'
      );
    });

    it("another grid's save holds this grid's cards too", () => {
      // This grid's own mutation is idle; the save is another grid's on the same page.
      // A click here would be computed from the list that save is about to replace.
      syncState = {
        isPending: false,
        isError: false,
        pendingEntries: [{ id: 50, rank: 2, offer_id: 999 }],
      };
      renderWithCharacterCreationProviders(
        <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
      );
      expect(screen.getByRole('button', { name: /Silver Tongue/ })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Raise Magical Scar' })).toBeDisabled();
    });

    it('with no save in flight the cards read the saved list', () => {
      draftDistinctions = [otherChapterEntry, silverTongueHeld];
      syncState = { isPending: false, isError: false, pendingEntries: null };
      renderWithCharacterCreationProviders(
        <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
      );
      const card = screen.getByRole('button', { name: /Silver Tongue/ });
      expect(card).toHaveAttribute('aria-pressed', 'true');
      expect(card).not.toBeDisabled();
    });
  });

  it('prints the sync error hint when the mutation fails', () => {
    syncState = { isPending: false, isError: true };
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(screen.getByText('That pick did not save. Try again.')).toBeInTheDocument();
  });

  it('the syncErrorHint prop overrides the default error copy', () => {
    syncState = { isPending: false, isError: true };
    renderWithCharacterCreationProviders(
      <ChapterOffers
        draft={createMockDraft()}
        chapter="glimpse"
        syncErrorHint="Staff-authored fallback"
      />
    );
    expect(screen.getByText('Staff-authored fallback')).toBeInTheDocument();
    expect(screen.queryByText('That pick did not save. Try again.')).not.toBeInTheDocument();
  });

  it('prints no error hint while the mutation has not failed', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(screen.queryByText('That pick did not save. Try again.')).not.toBeInTheDocument();
  });

  it('a locked row is aria-disabled, shows its reason, and cannot be toggled', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    const row = screen.getByRole('button', { name: /Highborn/ });
    expect(row).toHaveAttribute('aria-disabled', 'true');
    expect(row).toBeDisabled();
    expect(
      screen.getByText('Unavailable because mutually exclusive with Generational Talent')
    ).toBeInTheDocument();
    await user.click(row);
    expect(mutate).not.toHaveBeenCalled();
  });

  it("a ranked offer's control raises its rank and syncs the new entry", async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    await user.click(screen.getByRole('button', { name: 'Raise Magical Scar' }));
    expect(mutate).toHaveBeenCalledWith([
      { id: 50, rank: 2, offer_id: 999 },
      { id: 2, rank: 1, offer_id: 102 },
    ]);
  });

  it("a ranked offer's row is a group labeled by its name, never aria-pressed (#3675 final fix F6)", () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    const group = screen.getByRole('group', { name: 'Magical Scar' });
    expect(group).toHaveClass('stance');
    expect(group).not.toHaveAttribute('aria-pressed');
    expect(group).not.toHaveAttribute('aria-disabled');
    // Only the row's own interactive controls (the rank stepper) carry a
    // button role; aria-pressed appears only on those, never on the group.
    for (const button of within(group).getAllByRole('button')) {
      expect(button).not.toHaveAttribute('aria-pressed');
    }
  });

  it("a selected ranked offer's price line adds a second 'N spent' total", () => {
    draftDistinctions = [
      otherChapterEntry,
      {
        distinction_id: 2,
        distinction_name: 'Magical Scar',
        distinction_slug: 'magical-scar',
        category_slug: 'magic',
        rank: 2,
        max_rank: 1,
        cost: 10,
        notes: '',
        offer_ids: [102],
        sources: ['The Glimpse'],
        arrivals: ['choice'],
      },
    ];
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(screen.getByText('5 per rank')).toBeInTheDocument();
    expect(screen.getByText('10 spent')).toBeInTheDocument();
  });

  it('no spent line prints for a ranked offer at rank 0', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(screen.queryByText(/spent$/)).not.toBeInTheDocument();
  });

  it('a selected ranked offer with a per-rank award gets the award class on its spent line', () => {
    const refundRanked: VisibleOffer = {
      offer_id: 104,
      distinction_id: 4,
      name: 'Fading Mark',
      distinction_name: 'Fading Mark',
      distinction_description: '',
      player_line: 'It softens with every year you carry it.',
      chapter: 'glimpse',
      arrives_as: 'choice',
      opener_label: 'Mark',
      cost_per_rank: -5,
      max_rank: 3,
      is_locked: false,
      lock_reason: '',
      opener_key: '',
      first_look: false,
      held: false,
      effect_line: '',
      group: '',
      asks_figure_name: false,
      effects: [],
    };
    offersResponse = { ...offersResponse, offers: [...offersResponse.offers, refundRanked] };
    draftDistinctions = [
      otherChapterEntry,
      {
        distinction_id: 4,
        distinction_name: 'Fading Mark',
        distinction_slug: 'fading-mark',
        category_slug: 'magic',
        rank: 2,
        max_rank: 1,
        cost: -10,
        notes: '',
        offer_ids: [104],
        sources: ['The Glimpse'],
        arrivals: ['choice'],
      },
    ];
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    const spentLine = screen.getByText('-10 spent');
    expect(spentLine).toHaveClass('award');
  });

  it('showOpener={false} omits the "From X." attribution line', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" showOpener={false} />
    );
    expect(screen.getByText('Silver Tongue')).toBeInTheDocument();
    expect(screen.queryByText('From Mark.')).not.toBeInTheDocument();
  });

  it('showOpener defaults to true (the attribution line prints without the prop)', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(screen.getByText('From Mark.')).toBeInTheDocument();
  });

  it('headingTag prints a .tag.soft chip right after the heading', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers
        draft={createMockDraft()}
        chapter="glimpse"
        heading="What it left in you"
        headingTag="optional"
      />
    );
    const chip = screen.getByText('optional');
    expect(chip).toHaveClass('tag', 'soft');
    expect(chip.closest('.tags')).toBeInTheDocument();
  });

  it('headingTag renders nothing when heading itself is omitted', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" headingTag="optional" />
    );
    expect(screen.queryByText('optional')).not.toBeInTheDocument();
  });

  it('a bundled row renders locked, ahead of the offered rows, with its refund', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers
        draft={createMockDraft()}
        chapter="glimpse"
        bundled={[
          {
            offer_id: 201,
            name: 'Impoverished',
            player_line: 'Nothing but the clothes.',
            cost_per_rank: -25,
            max_rank: 1,
          },
        ]}
      />
    );
    const impoverished = screen.getByText('Impoverished');
    const stance = impoverished.closest('.stance');
    expect(stance).not.toBeNull();
    expect(stance).toHaveAttribute('aria-pressed', 'true');
    expect(stance).toHaveAttribute('aria-disabled', 'true');
    expect(stance?.querySelector('.locked')).toHaveTextContent('bundled');
    expect(stance?.querySelector('.award')).toHaveTextContent('Awards 25');
    expect(screen.getByText('Nothing but the clothes.')).toBeInTheDocument();
    // The bundled row prints before the offered ones.
    const stances = Array.from(document.querySelectorAll('.stances > li'));
    expect(stances[0].textContent).toContain('Impoverished');
    expect(stances[1].textContent).toContain('Silver Tongue');
  });

  it('a bundled row with no player_line renders no description span', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers
        draft={createMockDraft()}
        chapter="glimpse"
        bundled={[{ offer_id: 202, name: 'Impoverished', cost_per_rank: -25, max_rank: 1 }]}
      />
    );
    const stance = screen.getByText('Impoverished').closest('.stance');
    expect(stance?.querySelector('.g')).toBeNull();
  });

  it('bundled rows alone (no offers) still render the block', () => {
    offersResponse = { offers: [], terms: [], glimpse_cards: [] };
    renderWithCharacterCreationProviders(
      <ChapterOffers
        draft={createMockDraft()}
        chapter="glimpse"
        bundled={[{ offer_id: 202, name: 'Impoverished', cost_per_rank: -25, max_rank: 1 }]}
      />
    );
    expect(screen.getByText('Impoverished')).toBeInTheDocument();
  });

  it('emits no class hook that cg.css has no rule reaching it (#3667 shape)', () => {
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <ChapterOffers
          draft={createMockDraft()}
          chapter="glimpse"
          heading="What it left in you"
          headingTag="optional"
          hint="staff copy"
        />
      </div>
    );
    expect(unreachableClasses(container)).toEqual([]);
  });
});

describe('ChapterOffers fold, held state and effect line (#3709)', () => {
  const many = (count: number, pinned: number[] = []): VisibleOffer[] =>
    Array.from({ length: count }, (_, i) => ({
      ...silverTongue,
      offer_id: 200 + i,
      distinction_id: 20 + i,
      name: `Trait ${i}`,
      cost_per_rank: 5,
      first_look: pinned.includes(200 + i),
    }));

  it('a block of five or more shows the pinned lines at rest and folds the rest', () => {
    offersResponse = { offers: many(6, [203, 205]), terms: [], glimpse_cards: [] };
    const { container } = renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    const atRest = container.querySelector<HTMLElement>('ul.stances')!;
    expect(within(atRest).getByText('Trait 3')).toBeInTheDocument();
    expect(within(atRest).getByText('Trait 5')).toBeInTheDocument();
    expect(within(atRest).queryByText('Trait 0')).not.toBeInTheDocument();
    const fold = container.querySelector<HTMLElement>('details.more')!;
    expect(fold).not.toBeNull();
    expect(within(fold).getByText('See 4 more')).toBeInTheDocument();
    expect(within(fold).getByText('Trait 0')).toBeInTheDocument();
  });

  it('with nothing pinned the first three stand in for the first look', () => {
    offersResponse = { offers: many(7), terms: [], glimpse_cards: [] };
    const { container } = renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" wordSeeMore="{count} further" />
    );
    const atRest = container.querySelector<HTMLElement>('ul.stances')!;
    expect(within(atRest).getByText('Trait 2')).toBeInTheDocument();
    expect(within(atRest).queryByText('Trait 3')).not.toBeInTheDocument();
    expect(screen.getByText('4 further')).toBeInTheDocument();
  });

  it('a block under five never folds', () => {
    offersResponse = { offers: many(4), terms: [], glimpse_cards: [] };
    const { container } = renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(container.querySelector('details.more')).toBeNull();
    expect(screen.getByText('Trait 3')).toBeInTheDocument();
  });

  it('firstLook={false} shows everything at rest', () => {
    offersResponse = { offers: many(6, [200]), terms: [], glimpse_cards: [] };
    const { container } = renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" firstLook={false} />
    );
    expect(container.querySelector('details.more')).toBeNull();
    expect(screen.getByText('Trait 5')).toBeInTheDocument();
  });

  it('a held line renders pressed and disabled with the held word and no toggle', async () => {
    const user = userEvent.setup();
    offersResponse = {
      offers: [{ ...magicalScar, held: true }, silverTongue],
      terms: [],
      glimpse_cards: [],
    };
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" wordHeld="yours already" />
    );
    const stance = screen.getByText('Magical Scar').closest('.stance')!;
    expect(stance).toHaveAttribute('aria-pressed', 'true');
    expect(stance).toHaveAttribute('aria-disabled', 'true');
    expect(stance.querySelector('.locked')).toHaveTextContent('yours already');
    expect(stance.querySelector('.rank')).toBeNull();
    await user.click(stance as HTMLElement);
    expect(mutate).not.toHaveBeenCalled();
  });

  it('prints the effect line in its own fx span under the player line', () => {
    offersResponse = {
      offers: [{ ...silverTongue, effect_line: '+Deception; -Willpower' }],
      terms: [],
      glimpse_cards: [],
    };
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
      </div>
    );
    const fx = screen.getByText('+Deception; -Willpower');
    expect(fx).toHaveClass('fx');
    expect(unreachableClasses(container)).toEqual([]);
  });

  it('a plain cost carries the cost class and an award the award class', () => {
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" />
    );
    expect(screen.getByText('Awards 25')).toHaveClass('award');
    expect(screen.getByText('20')).toHaveClass('cost');
  });
});

describe('ChapterOffers toned prices and group headings (#5381)', () => {
  const free: VisibleOffer = {
    ...silverTongue,
    offer_id: 104,
    distinction_id: 4,
    name: 'Plain',
    distinction_name: 'Plain',
    cost_per_rank: 0,
  };
  const tone = (offer: VisibleOffer) => (offer.cost_per_rank > 0 ? 'costs' : 'other');

  beforeEach(() => {
    offersResponse = {
      offers: [highborn, free, silverTongue],
      terms: [],
      glimpse_cards: [],
    };
  });

  it('prints a toned price as a bare number in the tone of what the card is', () => {
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <ChapterOffers draft={createMockDraft()} chapter="glimpse" layout="grid" pricing="toned" />
      </div>
    );
    const price = (name: string) =>
      screen.getByText(name).closest('.stance')!.querySelector('.price')!;
    // An advantage costs its points; a disadvantage gives them back, with no sign or word.
    expect(price('Highborn')).toHaveTextContent(/^20$/);
    expect(price('Highborn').firstElementChild).toHaveClass('advantage');
    expect(price('Silver Tongue')).toHaveTextContent(/^25$/);
    expect(price('Silver Tongue').firstElementChild).toHaveClass('disadvantage');
    // A free card reads 0, where a signed price prints nothing.
    expect(price('Plain')).toHaveTextContent(/^0$/);
    expect(price('Plain').firstElementChild).toHaveClass('neutral');
    expect(unreachableClasses(container)).toEqual([]);
  });

  it('a toned price on a ranked card is the price of the ranks held', () => {
    offersResponse = { offers: [magicalScar], terms: [], glimpse_cards: [] };
    draftDistinctions = [
      {
        ...otherChapterEntry,
        distinction_id: magicalScar.distinction_id,
        rank: 2,
        offer_ids: [magicalScar.offer_id],
      },
    ];
    renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" layout="grid" pricing="toned" />
    );
    expect(screen.getByText('10')).toHaveClass('advantage');
  });

  it('groupHeading draws a group heading in place of "Group (count)"', () => {
    const { container, unmount } = renderWithCharacterCreationProviders(
      <ChapterOffers draft={createMockDraft()} chapter="glimpse" layout="grid" groupBy={tone} />
    );
    const headings = () =>
      Array.from(container.querySelectorAll('.group-h')).map((heading) => heading.textContent);
    expect(headings()).toEqual(['costs (1)', 'other (2)']);
    unmount();

    const second = renderWithCharacterCreationProviders(
      <ChapterOffers
        draft={createMockDraft()}
        chapter="glimpse"
        layout="grid"
        groupBy={tone}
        groupHeading={(group, count) => <em>{`${group.toUpperCase()} of ${count}`}</em>}
      />
    );
    expect(
      Array.from(second.container.querySelectorAll('.group-h')).map(
        (heading) => heading.textContent
      )
    ).toEqual(['COSTS of 1', 'OTHER of 2']);
  });
});

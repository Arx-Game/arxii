/**
 * FinalTouchesStage Component Tests (#3621, #5381): the personality grid, the likes, the
 * struggles and the goals, then what the held cards ask, the enemy, the Background, the
 * faces and The Introductions.
 */

import { act, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { FinalTouchesStage } from '../../components/FinalTouchesStage';
import { createMockDraft, mockCGExplanations } from '../fixtures';
import { renderWithCharacterCreationProviders } from '../testUtils';
import type { EnemyOffer, FinalTouchesCard, OffersResponse, VisibleOffer } from '../../types';
import { ApiError } from '@/lib/errors';
import { unreachableClasses } from './offers/classGuard';

const mutateAsync = vi.fn().mockResolvedValue({});

const EMPTY_FACE_FOR_TEST = {
  face_name: '',
  concept: '',
  quote: '',
  background: '',
};
/** A private entry that is not shared, the four keys a draft stores for it (#5381). */
const PRIVATE = {
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
} as const;
const NO_OFFERS: OffersResponse = { offers: [], terms: [], glimpse_cards: [] };
// The personality grid's cards (#5381), the enemy chapter's offers and the card-unlocked
// chapter's (#4846), each answered to its own chapter; empty unless a test fills it.
let personalityOffers: OffersResponse = NO_OFFERS;
let enemyOffers: OffersResponse = NO_OFFERS;
let finalTouchesOffers: OffersResponse = NO_OFFERS;
const offersFor: Record<string, () => OffersResponse> = {
  personality: () => personalityOffers,
  enemy: () => enemyOffers,
  final_touches: () => finalTouchesOffers,
};
const requestedChapters: string[] = [];
vi.mock('../../queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../queries')>()),
  useCGExplanations: () => ({ data: mockCGExplanations }),
  useUpdateDraft: () => ({ mutate: vi.fn(), mutateAsync }),
  useDraftOffers: (_draftId: number, chapter: string) => {
    requestedChapters.push(chapter);
    return { data: offersFor[chapter]?.() ?? NO_OFFERS, isLoading: false };
  },
}));
vi.mock('@/hooks/useDistinctions', () => ({
  useDraftDistinctions: () => ({ data: [] }),
  useSyncDistinctions: () => ({ mutate: vi.fn() }),
  usePendingSync: () => null,
}));

const hedonistic: VisibleOffer = {
  offer_id: 301,
  distinction_id: 31,
  name: 'Hedonistic',
  distinction_name: 'Hedonistic',
  distinction_description: 'If the vibes are good, you are good.',
  player_line: 'Hedonistic',
  chapter: 'personality',
  arrives_as: 'choice',
  opener_label: '',
  cost_per_rank: 0,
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

const voracious: VisibleOffer = {
  offer_id: 302,
  distinction_id: 32,
  name: 'Voracious',
  distinction_name: 'Voracious',
  distinction_description: 'Need that borders on compulsion.',
  player_line: 'Voracious',
  chapter: 'personality',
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

const melodramatic: VisibleOffer = {
  ...hedonistic,
  offer_id: 303,
  distinction_id: 33,
  name: 'Melodramatic',
  distinction_name: 'Melodramatic',
  distinction_description: 'Every setback is a tragedy in five acts.',
  player_line: 'Melodramatic',
  cost_per_rank: -15,
};

const rouault: EnemyOffer = {
  kind: 'group',
  organization_id: 7,
  name: 'the Rouault',
  reach: 'house',
  power_tier: '',
  why: '',
  source: 'lineage',
  reason_id: null,
};
const republic: EnemyOffer = {
  kind: 'group',
  organization_id: 8,
  name: 'The Republic of Luxen',
  reach: 'realm',
  power_tier: '',
  why: 'it does not keep the Gifted',
  source: 'beginning',
  reason_id: null,
};

/** The card that starts the character with an enemy (#5255): it alone opens the section. */
const grudge: FinalTouchesCard = {
  distinction_id: 90,
  name: 'Old Grudge',
  prompt: 'enemy',
  detail: '',
  choices: [],
};
const enemyAsked = {
  final_touches_prompts: ['enemy' as const],
  final_touches_cards: [grudge],
};

describe('FinalTouchesStage', () => {
  beforeEach(() => {
    // The server sends the grid ordered advantages, neutral cards, disadvantages.
    personalityOffers = {
      offers: [voracious, hedonistic, melodramatic],
      terms: [],
      glimpse_cards: [],
    };
    enemyOffers = NO_OFFERS;
    requestedChapters.length = 0;
  });
  afterEach(() => mutateAsync.mockClear());

  it('asks none of the three questions and no chapter the server retired (#5381)', () => {
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.queryByLabelText('What would you never do?')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('What would you protect at all costs?')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('What are you deathly afraid of?')).not.toBeInTheDocument();
    expect(requestedChapters).toContain('personality');
    expect(requestedChapters).not.toContain('actors_sheet');
    expect(requestedChapters).not.toContain('identity');
  });

  it('numbers goals in one list, each a title, a description and its points', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({
      draft_data: {
        goals: [
          {
            title: 'Rule the docks',
            description: 'By the thaw.',
            points: 10,
          },
          { title: 'Keep Tessaline', description: '', points: 12 },
          { title: 'Decide the doors', description: '', points: 8 },
        ],
      },
    });
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.getByDisplayValue('Keep Tessaline')).toHaveAttribute(
      'id',
      expect.stringMatching(/title$/)
    );
    // One list (the owner's ruling of 2026-12-06): no short term and long term groups.
    expect(screen.getByLabelText('Goal 1')).toHaveDisplayValue('Rule the docks');
    expect(screen.getByLabelText('Goal 2')).toHaveDisplayValue('Keep Tessaline');
    expect(screen.getByLabelText('Goal 3')).toHaveDisplayValue('Decide the doors');
    expect(screen.queryByText('Short term goals')).not.toBeInTheDocument();
    expect(screen.queryByText('Long term goals')).not.toBeInTheDocument();
    // The long description is a textarea of its own, one per goal.
    const descriptions = screen.getAllByLabelText('Description');
    expect(descriptions).toHaveLength(3);
    expect(descriptions[0].tagName).toBe('TEXTAREA');
    expect(descriptions[0]).toHaveValue('By the thaw.');
    // No goal asks for a domain.
    expect(screen.queryByLabelText('Domain')).not.toBeInTheDocument();
    // One add button, and the new goal takes the next number.
    await user.click(screen.getByRole('button', { name: 'Add goal' }));
    expect(screen.getByLabelText('Goal 4')).toHaveDisplayValue('');
  });

  it("shows the points used out of the server's total beside the Goals heading (#5381)", async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({
      // A card has moved both numbers: neither is the 30 a draft starts with.
      goal_points: { total: 40, limit: 15 },
      draft_data: {
        goals: [{ title: 'Rule the docks', description: '', points: 10 }],
      },
    });
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const heading = screen.getByRole('heading', { name: /^Goals/ });
    expect(heading).toHaveTextContent('10 / 40 goal points');
    expect(screen.queryByText(/Points remaining/)).not.toBeInTheDocument();

    // One goal holds at least 1 and at most the limit for one goal.
    const points = screen.getByLabelText('Points');
    expect(points).toHaveAttribute('min', '1');
    expect(points).toHaveAttribute('max', '15');
    expect(points).toBeRequired();
    await user.clear(points);
    await user.type(points, '99');
    expect(points).toHaveValue(15);
    expect(heading).toHaveTextContent('15 / 40 goal points');

    // A new goal starts on the least a goal may hold, and the heading counts it.
    await user.click(screen.getByRole('button', { name: 'Add goal' }));
    expect(screen.getAllByLabelText('Points')[1]).toHaveValue(1);
    expect(heading).toHaveTextContent('16 / 40 goal points');
  });

  it('announces the points over or remaining in the number the count takes', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({
      goal_points: { total: 30, limit: 30 },
      draft_data: { goals: [{ title: 'Rule the docks', description: '', points: 28 }] },
    });
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const points = screen.getByLabelText('Points');
    const line = () => screen.getAllByRole('status')[0];
    await user.clear(points);
    await user.type(points, '29');
    expect(line()).toHaveTextContent('1 point remains.');
    await user.clear(points);
    await user.type(points, '28');
    expect(line()).toHaveTextContent('2 points remain.');
    await user.clear(points);
    await user.type(points, '30');
    await user.click(screen.getByRole('button', { name: 'Add goal' }));
    expect(line()).toHaveTextContent('1 point over.');
    await user.click(screen.getByRole('button', { name: 'Add goal' }));
    expect(line()).toHaveTextContent('2 points over.');
  });

  it('saves goals as title, description and points, and no blank row (#5381)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft()}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    const addGoal = screen.getByRole('button', { name: 'Add goal' });
    await user.click(addGoal);
    await user.type(screen.getByLabelText('Goal 1'), 'Win the summer tourney');
    await user.type(screen.getByLabelText('Description'), 'Before the court leaves.');
    await user.clear(screen.getByLabelText('Points'));
    await user.type(screen.getByLabelText('Points'), '10');
    // A second row left empty is no goal.
    await user.click(addGoal);
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            goals: [
              {
                title: 'Win the summer tourney',
                description: 'Before the court leaves.',
                points: 10,
                ...PRIVATE,
              },
            ],
          }),
        },
      })
    );
  });

  it("shows the server's refusal when the save is rejected (#5381)", async () => {
    const user = userEvent.setup();
    let leave: ((options?: { quiet?: boolean }) => Promise<boolean>) | null = null;
    mutateAsync.mockRejectedValueOnce(
      new ApiError('draft_data: Total goal points exceed the maximum of 30.', {
        status: 400,
        fieldErrors: { draft_data: ['Total goal points exceed the maximum of 30.'] },
      })
    );
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft()}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Add goal' }));
    await user.type(screen.getByLabelText('Goal 1'), 'Win the summer tourney');
    await act(async () => {
      expect(await leave!({ quiet: true })).toBe(false);
    });
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Total goal points exceed the maximum of 30.'
    );
    expect(screen.getByRole('alert')).not.toHaveTextContent('draft_data');

    // The next save passes, and nothing stands refused.
    await act(async () => {
      expect(await leave!({ quiet: true })).toBe(true);
    });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('asks for an enemy only when a held card starts the character with one (#5255)', () => {
    const { unmount } = renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ enemy_offers: [rouault, republic] })}
        onRegisterBeforeLeave={vi.fn()}
      />
    );
    expect(screen.queryByRole('list', { name: 'Enemies offered' })).not.toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Kind of enemy' })).not.toBeInTheDocument();
    expect(screen.queryByText('Who wants you to fail')).not.toBeInTheDocument();
    expect(screen.queryByText('Enemy')).not.toBeInTheDocument();
    // The enemy card by itself opens no "cards leave to settle" section either.
    unmount();

    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ ...enemyAsked, enemy_offers: [rouault, republic] })}
        onRegisterBeforeLeave={vi.fn()}
      />
    );
    expect(screen.getByRole('heading', { name: 'Old Grudge' })).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Enemies offered' })).toBeInTheDocument();
    expect(screen.queryByText('Who wants you to fail')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'What the cards leave to settle' })
    ).not.toBeInTheDocument();
  });

  it('prices an offered group at each degree and writes the ledger line', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({ ...enemyAsked, enemy_offers: [rouault, republic] });
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={draft} onRegisterBeforeLeave={vi.fn()} />
    );
    const offers = screen.getByRole('list', { name: 'Enemies offered' });
    expect(within(offers).getByText('the Rouault')).toBeInTheDocument();
    expect(within(offers).getByText('The Republic of Luxen')).toBeInTheDocument();
    await user.click(within(offers).getAllByRole('button', { name: 'Name them' })[0]);
    const degrees = screen.getByRole('group', { name: 'How badly' });
    expect(
      within(degrees).getByRole('button', { name: /thwarted · Awards 16 CG points/ })
    ).toBeInTheDocument();
    expect(
      within(degrees).getByRole('button', { name: /destroy you · Awards 48 CG points/ })
    ).toBeInTheDocument();
    expect(
      within(degrees).getByRole('button', { name: /ruined · Awards 32 CG points · bundles Marked/ })
    ).toBeInTheDocument();
    await user.click(within(degrees).getByRole('button', { name: /thwarted/ }));
    expect(
      screen.getByText(/They want you thwarted: the Rouault · Awards 16 CG points/)
    ).toBeInTheDocument();
    const grids = screen.getAllByRole('table', { name: 'The two scales' });
    expect(grids).toHaveLength(2);
    expect(within(grids[0]).getByRole('cell', { name: '16' })).toHaveClass('on');
  });

  it('offers the First Journal only on an Arx start and folds a skipped one away', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ draft_data: { first_name: 'Aurelie' } })}
        onRegisterBeforeLeave={vi.fn()}
      />
    );
    const journal = screen.getByRole('heading', { name: /Aurelie's First Journal/ });
    expect(journal).toBeInTheDocument();
    expect(screen.queryByLabelText('What should the world know of you first?')).toBeNull();
    await user.click(within(journal.closest('section')!).getByRole('button', { name: 'Write it' }));
    expect(screen.getByLabelText('What should the world know of you first?')).toBeInTheDocument();
  });

  it('hides the First Journal when the start is not Arx', () => {
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ introductions_offered: { first_journal: false } })}
        onRegisterBeforeLeave={vi.fn()}
      />
    );
    expect(screen.queryByRole('heading', { name: /First Journal/ })).toBeNull();
    expect(
      screen.getByRole('heading', { name: /An Application to Shroudwatch Academy/ })
    ).toBeInTheDocument();
  });

  it('asks why from the reason list, filtered to the kind, and the picked reason opens its offers (#3709)', async () => {
    const user = userEvent.setup();
    const lightSleeper: VisibleOffer = {
      ...hedonistic,
      offer_id: 401,
      distinction_id: 41,
      name: 'Light Sleeper',
      distinction_name: 'Light Sleeper',
      distinction_description: '',
      player_line: 'No whole night since.',
      chapter: 'enemy',
      opener_key: 'reason:1',
      cost_per_rank: -5,
      effect_line: '-Daily AP',
    };
    enemyOffers = { offers: [lightSleeper], terms: [], glimpse_cards: [] };
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          ...enemyAsked,
          enemy_offers: [rouault],
          enemy_reasons: [
            {
              id: 1,
              name: 'You know what they did',
              player_line: 'And they know.',
              fits: 'either',
            },
            { id: 2, name: 'You were meant to marry', player_line: '', fits: 'person' },
          ],
        })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Name them' }));
    const reasons = screen.getByRole('group', { name: /Why they want it/ });
    expect(
      within(reasons).getByRole('button', { name: 'You know what they did' })
    ).toBeInTheDocument();
    expect(
      within(reasons).queryByRole('button', { name: 'You were meant to marry' })
    ).not.toBeInTheDocument();
    expect(screen.queryByText('Light Sleeper')).not.toBeInTheDocument();
    await user.click(within(reasons).getByRole('button', { name: 'You know what they did' }));
    expect(screen.getByText('What it left behind')).toBeInTheDocument();
    expect(screen.getByText('Light Sleeper')).toBeInTheDocument();
    expect(screen.getByText('-Daily AP')).toHaveClass('fx');
    expect(screen.getByText('Awards 5')).toHaveClass('award');
    expect(screen.getByLabelText('The story behind it')).toBeInTheDocument();
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            enemy: expect.objectContaining({ organization_id: 7, reason_id: 1 }),
          }),
        },
      })
    );
  });

  it('emits no class hook that cg.css has no rule for (#3667 shape)', async () => {
    const user = userEvent.setup();
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <FinalTouchesStage
          draft={createMockDraft({
            ...enemyAsked,
            enemy_offers: [rouault],
            draft_data: {
              goals: [{ title: 'A', description: 'B', points: 1 }],
            },
          })}
          onRegisterBeforeLeave={vi.fn()}
        />
      </div>
    );
    await user.click(screen.getByRole('button', { name: 'Name them' }));
    await user.click(screen.getByRole('button', { name: /ruined/ }));
    for (const door of screen.getAllByRole('button', { name: 'Write it' })) {
      await user.click(door);
    }
    // The person kind and the free-written path emit their own hooks.
    await user.click(screen.getByRole('button', { name: 'A person' }));
    await user.click(screen.getByRole('button', { name: 'Write a new one' }));
    // Ranked offer's control raises its rank, and toggle the unranked one, so
    // ChapterOffers's rank-control and pressed-stance markup both render.
    await user.click(screen.getByRole('button', { name: 'Raise Voracious' }));
    await user.click(screen.getByRole('button', { name: /Hedonistic/ }));
    // A like, a struggle and a public goal emit the entries' hooks (#5381).
    await user.click(screen.getByRole('button', { name: 'Add like' }));
    await user.click(screen.getByRole('button', { name: 'Add struggle' }));
    await user.click(screen.getAllByRole('button', { name: 'Public' })[0]);
    // App-wide utilities and pre-existing folio-chassis classes with no rule
    // reaching the bare element (only a descendant selector) - not created by
    // this task's offers markup, same escape hatch every other class-guard
    // test uses.
    const styledElsewhere = new Set(['leaf-body', 'chosen', 'entry', 'note-group']);
    expect(unreachableClasses(container, styledElsewhere)).toEqual([]);
  });

  it('groups the personality cards under three headings and tones each price (#5381)', () => {
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
      </div>
    );
    expect(screen.getByRole('heading', { name: 'Personality' })).toBeInTheDocument();
    // The three headings, in the order the server sends the cards, with no count.
    const headings = Array.from(container.querySelectorAll('.group-h')).map(
      (heading) => heading.textContent
    );
    expect(headings).toEqual(['Advantages', 'Neutral', 'Disadvantages']);
    // Each card is the Lineage stage's card: its name picks it, its description is under it.
    const card = (name: string) =>
      screen.getByRole('button', { name }).closest('.stance') as HTMLElement;
    expect(card('Melodramatic')).toHaveTextContent('Every setback is a tragedy in five acts.');
    expect(container.querySelector('.stances.grid')).not.toBeNull();
    // An advantage's price is a bare number in the advantage tone, a disadvantage's in the
    // disadvantage tone, and a neutral card reads 0.
    expect(within(card('Melodramatic')).getByText('15')).toHaveClass('disadvantage');
    expect(within(card('Hedonistic')).getByText('0')).toHaveClass('neutral');
    const voraciousCard = screen.getByRole('group', { name: 'Voracious' });
    expect(within(voraciousCard).getByText('5')).toHaveClass('advantage');
    expect(screen.queryByText(/Awards/)).not.toBeInTheDocument();
    // No card is folded away, and none wears a "Not Yet Implemented" mark.
    expect(screen.queryByText(/See \d+ more/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Not Yet Implemented/i)).not.toBeInTheDocument();
    // The legend's first word wears the tone it explains.
    const legend = container.querySelector('p.legend')!;
    expect(legend).toHaveTextContent(
      'Green is an advantage and costs its points. Red is a disadvantage and gives them back.'
    );
    expect(within(legend as HTMLElement).getByText('Green')).toHaveClass('advantage');
    expect(within(legend as HTMLElement).getByText('Red')).toHaveClass('disadvantage');
  });

  it('leads from the grid into Likes, Struggles and Goals, then what the cards ask (#5381)', () => {
    finalTouchesOffers = {
      offers: [{ ...hedonistic, offer_id: 501, name: 'Escape Artist', chapter: 'final_touches' }],
      terms: [],
      glimpse_cards: [],
    };
    const { container } = renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    finalTouchesOffers = NO_OFFERS;
    const order = Array.from(container.querySelectorAll('h2')).map((heading) =>
      heading.textContent?.replace(/\d+ \/ \d+ goal points/, '')
    );
    expect(order.slice(0, 5)).toEqual([
      'Personality',
      'Likes',
      'Struggles',
      'Goals',
      'What the cards leave to settle',
    ]);
  });

  it('shows no Personality section when staff have placed no card in the grid (#5381)', () => {
    personalityOffers = NO_OFFERS;
    const { container } = renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.queryByRole('heading', { name: 'Personality' })).not.toBeInTheDocument();
    expect(container.querySelector('p.legend')).toBeNull();
    // The entries do not depend on the cards.
    expect(screen.getByRole('heading', { name: 'Likes' })).toBeInTheDocument();
  });

  it('writes a like and a struggle in place, and removes one (#5381)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft()}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    // A card never writes an entry: both lists start empty.
    expect(screen.queryByRole('group', { name: 'Like 1' })).not.toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Struggle 1' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Add like' }));
    await user.click(screen.getByRole('button', { name: 'Add like' }));
    await user.click(screen.getByRole('button', { name: 'Add struggle' }));
    const like = screen.getByRole('group', { name: 'Like 1' });
    await user.type(within(like).getByRole('textbox', { name: 'Name' }), ' Being admired ');
    await user.type(
      within(like).getByRole('textbox', { name: 'Description' }),
      'A room that turns to look.'
    );
    const struggle = screen.getByRole('group', { name: 'Struggle 1' });
    await user.type(within(struggle).getByRole('textbox', { name: 'Name' }), 'Flattery');
    // The second like is written, then removed; a row left empty would not be saved either.
    const second = screen.getByRole('group', { name: 'Like 2' });
    await user.type(within(second).getByRole('textbox', { name: 'Name' }), 'Wine');
    await user.click(within(second).getByRole('button', { name: 'Remove' }));
    expect(screen.queryByRole('group', { name: 'Like 2' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add like' }));

    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            quirks: [
              {
                kind: 'like',
                name: 'Being admired',
                description: 'A room that turns to look.',
                ...PRIVATE,
              },
              { kind: 'struggle', name: 'Flattery', description: '', ...PRIVATE },
            ],
          }),
        },
      })
    );
  });

  it('opens on the likes and struggles the draft holds, and edits one (#5381)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    const held = [
      {
        kind: 'struggle' as const,
        name: 'The sight of the poor',
        description: 'She does not hide it well.',
        ...PRIVATE,
        is_shareable: true,
      },
      {
        kind: 'like' as const,
        name: 'Being admired',
        description: '',
        visibility: 'public' as const,
        is_shareable: false,
        public_reach: 'well_known' as const,
        secret_level: null,
      },
    ];
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ draft_data: { quirks: held } })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    const like = screen.getByRole('group', { name: 'Like 1' });
    expect(within(like).getByRole('textbox', { name: 'Name' })).toHaveValue('Being admired');
    expect(within(like).getByRole('button', { name: 'Public' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    expect(within(like).getByRole('combobox', { name: 'How widely known' })).toHaveValue(
      'well_known'
    );
    const struggle = screen.getByRole('group', { name: 'Struggle 1' });
    expect(within(struggle).getByRole('button', { name: 'Shareable' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    // Nothing changed, so nothing is sent.
    await leave!();
    expect(mutateAsync).not.toHaveBeenCalled();

    await user.type(within(struggle).getByRole('textbox', { name: 'Description' }), ' At all.');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            quirks: [{ ...held[0], description: 'She does not hide it well. At all.' }, held[1]],
          }),
        },
      })
    );
  });

  it('sets who can see an entry: shareable when private, a rumor level or well known when public (#5381)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft()}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    for (const name of ['Add like', 'Add like', 'Add like', 'Add struggle']) {
      await user.click(screen.getByRole('button', { name }));
    }
    const entry = (name: string) => screen.getByRole('group', { name });
    const names = ['Like 1', 'Like 2', 'Like 3', 'Struggle 1'];
    for (const name of names) {
      await user.type(within(entry(name)).getByRole('textbox', { name: 'Name' }), name);
    }

    // A new entry is private and not shared; the tick belongs to a private entry.
    const first = entry('Like 1');
    const visibility = within(first).getByRole('group', { name: 'Visibility' });
    expect(within(visibility).getByRole('button', { name: 'Private' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    expect(within(first).queryByRole('combobox')).not.toBeInTheDocument();
    await user.click(within(first).getByRole('button', { name: 'Shareable' }));

    // A public entry picks a rumor's level or Well known: the four secret levels, Uncommon
    // Knowledge first and chosen until another is picked, then Well known.
    const second = entry('Like 2');
    await user.click(within(second).getByRole('button', { name: 'Public' }));
    expect(within(second).queryByRole('button', { name: 'Shareable' })).not.toBeInTheDocument();
    const known = within(second).getByRole('combobox', { name: 'How widely known' });
    expect(
      within(known)
        .getAllByRole('option')
        .map((option) => option.textContent)
    ).toEqual([
      'Rumor: Uncommon Knowledge',
      'Rumor: Whispers',
      'Rumor: Carefully Kept',
      'Rumor: Dangerous Secret',
      'Well known',
    ]);
    expect(known).toHaveDisplayValue('Rumor: Uncommon Knowledge');

    const third = entry('Like 3');
    await user.click(within(third).getByRole('button', { name: 'Public' }));
    await user.selectOptions(
      within(third).getByRole('combobox', { name: 'How widely known' }),
      'Rumor: Carefully Kept'
    );

    const struggle = entry('Struggle 1');
    await user.click(within(struggle).getByRole('button', { name: 'Public' }));
    await user.selectOptions(
      within(struggle).getByRole('combobox', { name: 'How widely known' }),
      'Well known'
    );

    await leave!();
    const rumor = { visibility: 'public', is_shareable: false, public_reach: 'rumor' };
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            quirks: [
              { kind: 'like', name: 'Like 1', description: '', ...PRIVATE, is_shareable: true },
              { kind: 'like', name: 'Like 2', description: '', ...rumor, secret_level: 1 },
              { kind: 'like', name: 'Like 3', description: '', ...rumor, secret_level: 3 },
              {
                kind: 'struggle',
                name: 'Struggle 1',
                description: '',
                visibility: 'public',
                is_shareable: false,
                public_reach: 'well_known',
                secret_level: null,
              },
            ],
          }),
        },
      })
    );
  });

  it('a private entry made public and private again is no longer shared (#5381)', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    await user.click(screen.getByRole('button', { name: 'Add like' }));
    const like = screen.getByRole('group', { name: 'Like 1' });
    await user.click(within(like).getByRole('button', { name: 'Shareable' }));
    await user.click(within(like).getByRole('button', { name: 'Public' }));
    await user.click(within(like).getByRole('button', { name: 'Private' }));
    expect(within(like).getByRole('button', { name: 'Shareable' })).toHaveAttribute(
      'aria-pressed',
      'false'
    );
  });

  it('gives a goal the same visibility controls and saves the choice (#5381)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    const draft = createMockDraft({
      draft_data: {
        // A goal saved before the visibility keys existed reads as private.
        goals: [{ title: 'Rule the docks', description: '', points: 10 }],
      },
    });
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={draft}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    const row = screen.getByDisplayValue('Rule the docks').closest('.goal-row') as HTMLElement;
    expect(within(row).getByRole('button', { name: 'Private' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    // The goal keeps its title, description and points beside the new controls.
    expect(within(row).getByLabelText('Description')).toBeInTheDocument();
    expect(within(row).getByLabelText('Points')).toHaveValue(10);
    await leave!();
    expect(mutateAsync).not.toHaveBeenCalled();

    await user.click(within(row).getByRole('button', { name: 'Public' }));
    await user.selectOptions(
      within(row).getByRole('combobox', { name: 'How widely known' }),
      'Rumor: Whispers'
    );
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            goals: [
              {
                title: 'Rule the docks',
                description: '',
                points: 10,
                visibility: 'public',
                is_shareable: false,
                public_reach: 'rumor',
                secret_level: 2,
              },
            ],
          }),
        },
      })
    );
  });

  it('marks a like that has a description and no name, which the server refuses (#5381)', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    await user.click(screen.getByRole('button', { name: 'Add like' }));
    const like = screen.getByRole('group', { name: 'Like 1' });
    const name = within(like).getByRole('textbox', { name: 'Name' });
    expect(name).toHaveAttribute('aria-invalid', 'false');
    await user.type(within(like).getByRole('textbox', { name: 'Description' }), 'Text.');
    expect(name).toHaveAttribute('aria-invalid', 'true');
    await user.type(name, 'Wine');
    expect(name).toHaveAttribute('aria-invalid', 'false');
  });

  it('saves a face from an older draft without the three removed answers (#5381)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    const olderFace = {
      ...EMPTY_FACE_FOR_TEST,
      face_name: 'Cambria',
      never_do: 'Beg',
      protect: '',
      fear: '',
    };
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          final_touches_prompts: ['officially_dead'],
          draft_data: { officially_dead: olderFace },
        })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.queryByLabelText('What would this face never do?')).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Concept'), 'A widow of means');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            // The server refuses a face with a key it does not know.
            officially_dead: {
              face_name: 'Cambria',
              concept: 'A widow of means',
              quote: '',
              background: '',
            },
          }),
        },
      })
    );
  });

  it('names the face the world meets behind the Officially dead door (#4396)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ final_touches_prompts: ['officially_dead'] })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.getByRole('heading', { name: 'Officially dead' })).toBeInTheDocument();
    expect(screen.queryByLabelText('The face the world meets')).toBeNull();
    const doors = screen.getAllByRole('button', { name: 'Write it' });
    const door = within(
      screen.getByRole('heading', { name: 'Officially dead' }).closest('section')!
    ).getByRole('button', { name: 'Write it' });
    expect(doors).toContain(door);
    await user.click(door);
    await user.type(screen.getByLabelText('The face the world meets'), 'Cambria');
    await user.type(screen.getByLabelText('Concept'), 'A widow of means');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            officially_dead: expect.objectContaining({
              face_name: 'Cambria',
              concept: 'A widow of means',
              background: '',
            }),
          }),
        },
      })
    );
  });

  it('skipping the door takes the face back and saves null (#4396)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          final_touches_prompts: ['officially_dead'],
          draft_data: { officially_dead: { ...EMPTY_FACE_FOR_TEST, face_name: 'Cambria' } },
        })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.getByLabelText('The face the world meets')).toHaveValue('Cambria');
    const section = screen.getByRole('heading', { name: 'Officially dead' }).closest('section')!;
    await user.click(within(section).getByRole('button', { name: 'Skip' }));
    expect(screen.queryByLabelText('The face the world meets')).toBeNull();
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: { draft_data: expect.objectContaining({ officially_dead: null }) },
      })
    );
  });

  it('saves the likes, enemy and introductions in one PATCH on leave', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ ...enemyAsked, enemy_offers: [rouault] })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    await user.click(screen.getByRole('button', { name: 'Add like' }));
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'Being admired');
    await user.click(screen.getByRole('button', { name: 'Name them' }));
    await user.click(screen.getByRole('button', { name: /ruined/ }));
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({
            quirks: [{ kind: 'like', name: 'Being admired', description: '', ...PRIVATE }],
            enemy: expect.objectContaining({ kind: 'group', organization_id: 7, degree: 'ruined' }),
            introductions: expect.objectContaining({ whispers: '' }),
          }),
        },
      })
    );
  });

  it('has one Background box, saved with the stage as draft_data.background (#5178)', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft()}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.getByRole('heading', { name: 'Background' })).toBeInTheDocument();
    const box = screen.getByRole('textbox', { name: 'Background' });
    expect(box).toHaveValue('');
    expect(box).toHaveAttribute('maxlength', '4000');
    expect(box).toHaveAttribute(
      'placeholder',
      'You can write an optional description of the character’s background, and it will be listed as their Background on the character sheet.'
    );
    expect(box).toHaveClass('background-text');
    // The box comes before the doors and The Introductions, after the enemy.
    const introductions = screen.getByRole('heading', { name: 'The Introductions' });
    expect(
      box.compareDocumentPosition(introductions) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    await user.type(box, 'Third daughter of a chandler.');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: {
          draft_data: expect.objectContaining({ background: 'Third daughter of a chandler.' }),
        },
      })
    );
  });

  it('shows the Background the draft holds, and an unchanged one sends nothing (#5178)', async () => {
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ draft_data: { background: 'Raised on the river.' } })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.getByRole('textbox', { name: 'Background' })).toHaveValue('Raised on the river.');
    await leave!();
    expect(mutateAsync).not.toHaveBeenCalled();
  });
});

describe('FinalTouchesStage (the card-unlocked chapter, #4846)', () => {
  const theft = { id: 5, slug: 'theft', name: 'Theft', description: '' };
  const arson = { id: 6, slug: 'arson', name: 'Arson', description: '' };
  const escapeArtist: VisibleOffer = {
    ...hedonistic,
    offer_id: 401,
    distinction_id: 41,
    name: 'Escape Artist',
    distinction_name: 'Escape Artist',
    distinction_description: '',
    player_line: 'Locks open for you.',
    chapter: 'final_touches',
    opener_key: 'unlocked:31',
    opener_label: 'Jailbird',
  };
  const HEADING = 'What the cards leave to settle';
  const PROMPT = 'The crime, if you care to name it.';

  beforeEach(() => {
    personalityOffers = NO_OFFERS;
    enemyOffers = NO_OFFERS;
  });
  afterEach(() => {
    finalTouchesOffers = { offers: [], terms: [], glimpse_cards: [] };
    mutateAsync.mockClear();
  });

  it('is absent when no held card unlocks a line or asks a question', () => {
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.queryByText(HEADING)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(PROMPT)).not.toBeInTheDocument();
  });

  it('shows the lines a held card unlocks, with no crime prompt when no card asks', () => {
    finalTouchesOffers = {
      offers: [escapeArtist],
      terms: [],
      glimpse_cards: [],
    };
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.getByText(HEADING)).toBeInTheDocument();
    expect(screen.getByText('Escape Artist')).toBeInTheDocument();
    expect(screen.getByText('Locks open for you.')).toBeInTheDocument();
    expect(screen.queryByLabelText(PROMPT)).not.toBeInTheDocument();
  });

  it('asks the crime when a held card does, lists the kinds, caps the line and saves it', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | undefined;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ final_touches_prompts: ['crime'], crime_kinds: [theft, arson] })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.getByText(HEADING)).toBeInTheDocument();
    const kind = screen.getByLabelText(PROMPT);
    expect(within(kind).getByRole('option', { name: 'Unnamed' })).toBeInTheDocument();
    expect(within(kind).getByRole('option', { name: 'Theft' })).toBeInTheDocument();
    expect(within(kind).getByRole('option', { name: 'Arson' })).toBeInTheDocument();
    const line = screen.getByLabelText('In a sentence');
    expect(line).toHaveAttribute('maxlength', '500');
    expect(
      screen.getByText('Nothing follows from this unless a GM picks it up.')
    ).toBeInTheDocument();
    await user.selectOptions(kind, '5');
    await user.type(line, 'A purse that was not mine.');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          draft_data: expect.objectContaining({
            crime: { kind_id: 5, line: 'A purse that was not mine.' },
          }),
        }),
      })
    );
  });

  it('opens on the crime already saved and saves null once the kind is cleared', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | undefined;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          final_touches_prompts: ['crime'],
          crime_kinds: [theft],
          draft_data: { crime: { kind_id: 5, line: 'A purse.' } },
        })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    const kind = screen.getByLabelText(PROMPT);
    expect(kind).toHaveValue('5');
    expect(screen.getByLabelText('In a sentence')).toHaveValue('A purse.');
    await user.selectOptions(kind, '');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ draft_data: expect.objectContaining({ crime: null }) }),
      })
    );
  });
});

describe('FinalTouchesStage (the grants the cards reconcile, #4852)', () => {
  const HEADING = 'What the cards leave to settle';
  const STORY_PROMPT = 'What people say happened.';
  const ORG_PROMPT = 'The body that marked your coming of age takes you in.';
  const drama = {
    distinction_id: 61,
    name: 'Explosive Drama',
    prompt: 'prestige_story' as const,
    detail: '',
    choices: [],
  };
  const honors = {
    distinction_id: 62,
    name: 'With Honors',
    prompt: 'organization' as const,
    detail: '',
    choices: [],
  };
  const mentor = {
    distinction_id: 63,
    name: 'Capable Mentor',
    prompt: 'path_aspect' as const,
    detail: 'Warfare',
    choices: [],
  };
  const lodge = { id: 7, name: 'The Honor Lodge', is_covert: false };

  beforeEach(() => {
    personalityOffers = NO_OFFERS;
    enemyOffers = NO_OFFERS;
  });
  afterEach(() => mutateAsync.mockClear());

  it('renders none of the blocks when no held card raises an ask', () => {
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.queryByText(HEADING)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(STORY_PROMPT)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(ORG_PROMPT)).not.toBeInTheDocument();
    expect(screen.queryByText(/lessons settle on/)).not.toBeInTheDocument();
  });

  it('asks the story, the organization and shows the mentor line, then saves both answers', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | undefined;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          final_touches_prompts: ['prestige_story', 'organization', 'path_aspect'],
          final_touches_cards: [drama, honors, mentor],
          organization_choices: [lodge],
        })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.getByText(HEADING)).toBeInTheDocument();
    expect(screen.getByText('Explosive Drama')).toBeInTheDocument();
    const story = screen.getByLabelText(STORY_PROMPT);
    expect(story).toHaveAttribute('maxlength', '500');
    expect(
      screen.getByText(
        'A sentence or two. This is the story attached to your name, not the truth of it.'
      )
    ).toBeInTheDocument();
    expect(screen.getByText('With Honors')).toBeInTheDocument();
    const pick = screen.getByLabelText(ORG_PROMPT);
    const options = within(pick).getAllByRole('option');
    expect(options.map((o) => o.textContent)).toEqual(['None', 'The Honor Lodge']);
    expect(screen.getByText('Capable Mentor')).toBeInTheDocument();
    expect(
      screen.getByText("Your mentor's lessons settle on Warfare, the stronger Aspect of your Path.")
    ).toBeInTheDocument();
    expect(screen.getByText('Applied for you.')).toBeInTheDocument();

    await user.type(story, 'They say the duel emptied a chapel.');
    await user.selectOptions(pick, '7');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          draft_data: expect.objectContaining({
            prestige_stories: { '61': 'They say the duel emptied a chapel.' },
            organizations: { '62': 7 },
          }),
        }),
      })
    );
  });

  it('reads the generic line before a Path is picked', () => {
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          final_touches_prompts: ['path_aspect'],
          final_touches_cards: [{ ...mentor, detail: '' }],
        })}
        onRegisterBeforeLeave={vi.fn()}
      />
    );
    expect(
      screen.getByText(
        "Your mentor's lessons settle on your Path's stronger Aspect, the stronger Aspect of your Path."
      )
    ).toBeInTheDocument();
  });

  it('opens on the saved answers, drops a blanked story and saves null for None', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | undefined;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          final_touches_prompts: ['prestige_story', 'organization'],
          final_touches_cards: [drama, honors],
          organization_choices: [lodge],
          draft_data: { prestige_stories: { '61': 'A chapel.' }, organizations: { '62': 7 } },
        })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    const story = screen.getByLabelText(STORY_PROMPT);
    expect(story).toHaveValue('A chapel.');
    const pick = screen.getByLabelText(ORG_PROMPT);
    expect(pick).toHaveValue('7');
    await user.clear(story);
    await user.selectOptions(pick, '');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          draft_data: expect.objectContaining({
            prestige_stories: {},
            organizations: { '62': null },
          }),
        }),
      })
    );
  });

  it('emits no class hook that cg.css has no rule for in the grant blocks (#3667 shape)', () => {
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <FinalTouchesStage
          draft={createMockDraft({
            final_touches_prompts: ['prestige_story', 'organization', 'path_aspect'],
            final_touches_cards: [drama, honors, mentor],
            organization_choices: [lodge],
          })}
          onRegisterBeforeLeave={vi.fn()}
        />
      </div>
    );
    const styledElsewhere = new Set(['leaf-body', 'chosen', 'entry', 'note-group']);
    expect(unreachableClasses(container, styledElsewhere)).toEqual([]);
  });
});

describe('FinalTouchesStage (the second face and the tie, #4856)', () => {
  const catspaw = {
    distinction_id: 71,
    name: 'The Catspaw',
    prompt: 'tie' as const,
    detail: 'gang',
    choices: [{ id: 9, name: 'The Ashfingers', is_covert: false }],
  };

  beforeEach(() => {
    personalityOffers = NO_OFFERS;
    enemyOffers = NO_OFFERS;
  });
  afterEach(() => mutateAsync.mockClear());

  it('shows neither door when no held card asks for a face (#4856)', () => {
    renderWithCharacterCreationProviders(
      <FinalTouchesStage draft={createMockDraft()} onRegisterBeforeLeave={vi.fn()} />
    );
    expect(screen.queryByRole('heading', { name: 'Officially dead' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'A second face' })).toBeNull();
  });

  it('names a second face behind its own door and saves it', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ final_touches_prompts: ['alter_ego'] })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.queryByRole('heading', { name: 'Officially dead' })).toBeNull();
    const section = screen.getByRole('heading', { name: 'A second face' }).closest('section')!;
    await user.click(within(section).getByRole('button', { name: 'Write it' }));
    await user.type(screen.getByLabelText('The name the other circles know'), 'The Lamplighter');
    await user.type(within(section).getByLabelText('Concept'), 'Known in three cellars');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          draft_data: expect.objectContaining({
            alter_ego: expect.objectContaining({
              face_name: 'The Lamplighter',
              concept: 'Known in three cellars',
            }),
            officially_dead: null,
          }),
        }),
      })
    );
  });

  it('skipping a saved second face takes it back and saves null', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          final_touches_prompts: ['alter_ego'],
          draft_data: { alter_ego: { ...EMPTY_FACE_FOR_TEST, face_name: 'The Lamplighter' } },
        })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.getByLabelText('The name the other circles know')).toHaveValue('The Lamplighter');
    const section = screen.getByRole('heading', { name: 'A second face' }).closest('section')!;
    await user.click(within(section).getByRole('button', { name: 'Skip' }));
    expect(screen.queryByLabelText('The name the other circles know')).toBeNull();
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({ draft_data: expect.objectContaining({ alter_ego: null }) }),
      })
    );
  });

  it('offers the tie: the organizations with None first, then the kind, and saves the pick', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({ final_touches_prompts: ['tie'], final_touches_cards: [catspaw] })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    expect(screen.getByText('The Catspaw')).toBeInTheDocument();
    const pick = screen.getByLabelText('The ones who remember you.');
    expect(
      within(pick)
        .getAllByRole('option')
        .map((o) => o.textContent)
    ).toEqual(['None', 'The Ashfingers']);
    expect(screen.queryByRole('button', { name: 'A name they already know' })).toBeNull();
    await user.selectOptions(pick, '9');
    await user.click(screen.getByRole('button', { name: 'A name they already know' }));
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          draft_data: expect.objectContaining({
            ties: { '71': { organization_id: 9, kind: 'renown' } },
          }),
        }),
      })
    );
  });

  it('opens on a saved tie and None saves null', async () => {
    const user = userEvent.setup();
    let leave: (() => Promise<boolean>) | null = null;
    renderWithCharacterCreationProviders(
      <FinalTouchesStage
        draft={createMockDraft({
          final_touches_prompts: ['tie'],
          final_touches_cards: [catspaw],
          draft_data: { ties: { '71': { organization_id: 9, kind: 'membership' } } },
        })}
        onRegisterBeforeLeave={(check) => {
          leave = check;
        }}
      />
    );
    const pick = screen.getByLabelText('The ones who remember you.');
    expect(pick).toHaveValue('9');
    expect(screen.getByRole('button', { name: 'A place at the bottom rung' })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    await user.selectOptions(pick, '');
    await leave!();
    expect(mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        data: expect.objectContaining({
          draft_data: expect.objectContaining({ ties: { '71': null } }),
        }),
      })
    );
  });

  it('emits no class hook that cg.css has no rule for in the new blocks (#3667 shape)', () => {
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <FinalTouchesStage
          draft={createMockDraft({
            final_touches_prompts: ['officially_dead', 'alter_ego', 'tie'],
            final_touches_cards: [catspaw],
            draft_data: { ties: { '71': { organization_id: 9, kind: 'membership' } } },
          })}
          onRegisterBeforeLeave={vi.fn()}
        />
      </div>
    );
    const styledElsewhere = new Set(['leaf-body', 'chosen', 'entry', 'note-group']);
    expect(unreachableClasses(container, styledElsewhere)).toEqual([]);
  });
});

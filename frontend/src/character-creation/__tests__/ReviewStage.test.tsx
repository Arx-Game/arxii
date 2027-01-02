/**
 * ReviewStage Component Tests
 *
 * The folio treatment (#3540 Task 6): the plate quotes the player's own
 * writing verbatim, the record lists chosen values as doors back to their
 * chapters, and Submit closes with a reason until every other chapter is
 * written. Post-submission renders the second night plate (design law §1).
 */

import { act, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import type { DraftMarking } from '../api';
import { ReviewStage } from '../components/ReviewStage';
import type { ReviewSheet } from '../reviewGroups';
import { Stage, type SkillPointBudget } from '../types';
import { unreachableClasses } from './components/offers/classGuard';
import {
  createMockDraft,
  mockCGExplanations,
  mockCompleteDraft,
  mockIncompleteDraft,
  mockUpbringingUnknown,
} from './fixtures';
import { mockPlayerAccount, mockStaffAccount } from './mocks';
import {
  createTestQueryClient,
  renderWithCharacterCreationProviders,
  seedCharacterCreationQueries,
} from './testUtils';

let draftDistinctions: DraftDistinctionEntry[] = [];
vi.mock('@/hooks/useDistinctions', () => ({
  useDraftDistinctions: () => ({ data: draftDistinctions }),
}));

let reviewSheet: ReviewSheet | undefined;
let skillBudget: SkillPointBudget | undefined;
let markings: DraftMarking[] = [];

const submit = vi.fn();
const resubmit = vi.fn();
let resubmitError: Error | null = null;
let submittedLast = 0;
let noteSent = () => {};
vi.mock('../queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../queries')>();
  return {
    ...actual,
    useSubmitDraft: (onSent: () => void) => {
      noteSent = onSent;
      return { mutate: submit, isPending: false, isError: false, submittedAt: submittedLast };
    },
    useAddToRoster: () => ({ mutate: vi.fn(), isPending: false, isError: false, submittedAt: 0 }),
    useUnsubmitDraft: () => ({ mutate: vi.fn(), isPending: false, isError: false, submittedAt: 0 }),
    useWithdrawDraft: () => ({ mutate: vi.fn(), isPending: false, isError: false, submittedAt: 0 }),
    useResubmitDraft: () => ({
      mutate: resubmit,
      isPending: false,
      isError: resubmitError !== null,
      error: resubmitError,
      submittedAt: resubmitError ? 1 : 0,
    }),
    useDraftApplication: vi.fn(() => ({ data: null })),
    // No query data: cgRemaining/conversionRate fall back to the draft prop's
    // own cg_points_remaining, so each test controls it via the draft fixture
    // rather than a fixed hook return (mockCompleteDraft's own remaining is 0,
    // so this changes nothing for the brief's verbatim assertions).
    useDraftCGPoints: () => ({ data: undefined }),
    // The whole character the server builds (#5203); each test sets what it needs.
    useReviewSheet: () => ({ data: reviewSheet }),
    useSkillPointBudget: () => ({ data: skillBudget }),
  };
});
vi.mock('../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api')>()),
  listDraftMarkings: vi.fn(async () => markings),
}));
vi.mock('@/tables/queries', () => ({
  useTables: vi.fn(() => ({ data: { results: [] } })),
}));
const mockNavigate = vi.fn();
vi.mock('react-router-dom', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router-dom')>()),
  useNavigate: () => mockNavigate,
}));

import { useTables } from '@/tables/queries';
import { useDraftApplication } from '../queries';
import { makeGMTable } from '@/test/utils/tableFixtures';
import { makeDraftDistinction } from '@/test/utils/characterCreationFixtures';

/** A whole character with nothing in it, as the server builds one for an empty draft. */
const emptySheet: ReviewSheet = {
  identity: {
    name: '',
    fullname: '',
    concept: '',
    quote: '',
    age: null,
    birthday: null,
    chronological_age: null,
    biological_age: null,
    withered_years: null,
    gender: null,
    pronouns: { subject: '', object: '', possessive: '' },
    species: null,
    heritage: null,
    beginnings: [],
    family: null,
    tarot_card: null,
    origin: null,
    path: null,
    worship: null,
    worship_sincere: null,
    mood: [],
    vacancy: null,
  },
  appearance: {
    height_inches: null,
    height_band: null,
    build: null,
    description: '',
    form_traits: [],
    striking_features: [],
    unknown_lines: [],
  },
  stats: {},
  skills: [],
  magic: {
    gifts: [],
    motif: null,
    magic_check: null,
    anima_ritual: null,
    aura: null,
    resonances: [],
    ultimates: [],
  },
  beats: [],
  combat_style: null,
  actor_sheet: { enemy_public_line: '', enemy: null, introductions: [] },
};

function sheetWith(over: Partial<ReviewSheet>): ReviewSheet {
  return { ...emptySheet, ...over };
}

function skill(
  id: number,
  name: string,
  category: string,
  value: number,
  specializations: { id: number; name: string; value: number }[] = []
): ReviewSheet['skills'][number] {
  return {
    skill: { id, name, category },
    value,
    modifier: 0,
    at_boundary: false,
    specializations,
  };
}

/** A complete draft with every pool spent: no goal points left over. */
const spentDraft = createMockDraft({
  ...mockCompleteDraft,
  cg_points_remaining: 0,
  goal_points: { total: 0, limit: 0 },
});

function renderReview(
  draft: typeof mockCompleteDraft,
  options: {
    isStaff?: boolean;
    onStageSelect?: (stage: Stage) => void;
    account?: typeof mockPlayerAccount;
    explanations?: Record<string, string>;
  } = {}
) {
  const { isStaff = false, onStageSelect = vi.fn(), account, explanations } = options;
  const queryClient = createTestQueryClient();
  seedCharacterCreationQueries(queryClient, { explanations: explanations ?? mockCGExplanations });
  return renderWithCharacterCreationProviders(
    <ReviewStage draft={draft} isStaff={isStaff} onStageSelect={onStageSelect} />,
    { queryClient, account }
  );
}

describe('ReviewStage', () => {
  beforeEach(() => {
    window.localStorage.clear();
    submit.mockClear();
    resubmit.mockClear();
    resubmitError = null;
    submittedLast = 0;
    mockNavigate.mockClear();
    draftDistinctions = [];
    reviewSheet = undefined;
    skillBudget = undefined;
    markings = [];
    vi.mocked(useTables).mockReturnValue({
      data: { results: [] },
    } as unknown as ReturnType<typeof useTables>);
    vi.mocked(useDraftApplication).mockReturnValue({
      data: null,
    } as unknown as ReturnType<typeof useDraftApplication>);
  });

  it('quotes the player’s own writing under plain labels and composes nothing', async () => {
    renderReview({
      ...mockCompleteDraft,
      draft_data: {
        ...mockCompleteDraft.draft_data,
        glimpse_story: 'I intend to be a captain.',
        background: 'Third daughter.',
      },
    });
    expect(await screen.findByText('I intend to be a captain.')).toBeInTheDocument();
    expect(screen.getByText('Background')).toHaveClass('written-label');
    // The Background written on Final Touches is quoted under that label (#5178).
    expect(screen.getByText('Third daughter.')).toBeInTheDocument();
    expect(screen.queryByText(/quick of hand/i)).toBeNull();
  });

  it('keeps Submit closed beside its reason while a chapter is unwritten', async () => {
    renderReview(mockIncompleteDraft);
    const door = await screen.findByRole('button', { name: /submit for review/i });
    expect(door).toHaveAttribute('aria-disabled', 'true');
    expect(door).toHaveAttribute('aria-describedby', 'door-reason');
    await userEvent.click(door);
    expect(submit).not.toHaveBeenCalled();
  });

  it('submits and closes the record on the night plate', async () => {
    renderReview(spentDraft);
    await userEvent.click(await screen.findByRole('button', { name: /submit for review/i }));
    expect(submit).toHaveBeenCalledWith({ draftId: mockCompleteDraft.id, submissionNotes: '' });
  });

  it('lists every record value as a door back to its chapter', async () => {
    const onStageSelect = vi.fn();
    renderReview(mockCompleteDraft, { onStageSelect });
    await userEvent.click(
      await screen.findByRole('button', { name: mockCompleteDraft.selected_area!.name })
    );
    expect(onStageSelect).toHaveBeenCalledWith(Stage.ORIGIN);
  });

  it('marks only the exception on a held card: a rank above one, a card not picked (#5203)', () => {
    const card = (over: Partial<DraftDistinctionEntry>): DraftDistinctionEntry =>
      makeDraftDistinction({
        distinction_id: 10,
        category_slug: 'advantages',
        cost: 2,
        offer_ids: [201],
        sources: ['Wonder'],
        ...over,
      });
    draftDistinctions = [
      card({}),
      card({ distinction_id: 11, distinction_name: 'Old Debts', rank: 2, max_rank: 3 }),
      card({
        distinction_id: 12,
        distinction_name: 'Orphaned Stances',
        offer_ids: ['state:TEACHERS_GONE'],
        arrivals: ['carried'],
      }),
    ];
    renderReview(mockCompleteDraft);
    expect(screen.getByText('Distinctions')).toBeInTheDocument();
    const row = (name: string) => screen.getByText(name).closest('li')!.textContent;
    // A one-rank card the player picked carries neither "Rank 1" nor "choice".
    expect(row('Keen Senses')).toBe('Keen Senses');
    expect(row('Old Debts')).toBe('Old DebtsRank 2');
    expect(row('Orphaned Stances')).toBe('Orphaned Stancescarried');
    expect(screen.queryByText('choice')).not.toBeInTheDocument();
    expect(screen.queryByText('Rank 1')).not.toBeInTheDocument();
  });

  it('the arrival words route through their own copy keys (#3675 final fix F5)', () => {
    draftDistinctions = [
      makeDraftDistinction({
        distinction_id: 10,
        category_slug: 'advantages',
        offer_ids: [201],
        sources: ['Wonder'],
        arrivals: ['bundled'],
      }),
    ];
    renderReview(mockCompleteDraft, {
      explanations: { ...mockCGExplanations, review_arrival_bundled: 'Inclus' },
    });
    expect(screen.getByText('Inclus')).toBeInTheDocument();
    expect(screen.queryByText('bundled')).not.toBeInTheDocument();
  });

  it('lists the likes, struggles and goals written on Final Touches, read-only (#5381)', async () => {
    const onStageSelect = vi.fn();
    renderReview(
      {
        ...mockCompleteDraft,
        draft_data: {
          ...mockCompleteDraft.draft_data,
          quirks: [
            {
              kind: 'like',
              name: 'Risking herself',
              description: 'An absolute daredevil who loves going all out.',
              visibility: 'public',
              is_shareable: false,
              public_reach: 'well_known',
              secret_level: null,
            },
            {
              kind: 'struggle',
              name: 'Taking the bait',
              description: '',
              visibility: 'public',
              is_shareable: false,
              public_reach: 'rumor',
              secret_level: 1,
            },
            // A row with no name is one the stage does not save, and is not listed.
            {
              kind: 'struggle',
              name: ' ',
              description: '',
              visibility: 'private',
              is_shareable: false,
              public_reach: '',
              secret_level: null,
            },
          ],
          goals: [{ title: 'Win the summer tourney', description: '', points: 10 }],
        },
      },
      { onStageSelect }
    );

    const rows = (name: string) =>
      within(screen.getByRole('list', { name })).getAllByRole('listitem');
    expect(rows('Likes').map((row) => row.textContent)).toEqual(['Risking herselfWell known']);
    expect(rows('Struggles').map((row) => row.textContent)).toEqual([
      'Taking the baitRumor: Uncommon Knowledge',
    ]);
    // A goal saved with no visibility keys reads as private.
    expect(rows('Goals').map((row) => row.textContent)).toEqual([
      'Win the summer tourney10 ptsPrivate',
    ]);
    // Nothing is edited here: they sit in the Final Touches group, whose heading opens it.
    expect(screen.queryByRole('textbox', { name: 'Name' })).not.toBeInTheDocument();
    const group = screen.getByRole('region', { name: 'Final Touches' });
    expect(within(group).getByRole('list', { name: 'Likes' })).toBeInTheDocument();
    await userEvent.click(within(group).getByRole('button', { name: 'Final Touches' }));
    expect(onStageSelect).toHaveBeenCalledWith(Stage.FINAL_TOUCHES);
  });

  it('prints no list of likes, struggles or goals when the draft holds none (#5381)', () => {
    renderReview({
      ...mockCompleteDraft,
      draft_data: { ...mockCompleteDraft.draft_data, background: '', quirks: [], goals: [] },
    });
    expect(screen.queryByRole('list', { name: 'Likes' })).not.toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Goals' })).not.toBeInTheDocument();
  });

  it('prints no distinctions ledger when the draft carries none', () => {
    draftDistinctions = [];
    renderReview(mockCompleteDraft);
    expect(screen.queryByText('Distinctions')).not.toBeInTheDocument();
  });

  it('emits no class hook that cg.css has no rule for, in the distinctions ledger (#3667 shape)', () => {
    draftDistinctions = [
      makeDraftDistinction({
        distinction_id: 10,
        category_slug: 'advantages',
        cost: 2,
        offer_ids: [201],
        sources: ['Wonder'],
      }),
    ];
    const queryClient = createTestQueryClient();
    seedCharacterCreationQueries(queryClient, { explanations: mockCGExplanations });
    const { container } = renderWithCharacterCreationProviders(
      <div className="interview">
        <ReviewStage draft={mockCompleteDraft} isStaff={false} onStageSelect={vi.fn()} />
      </div>,
      { queryClient }
    );
    // Pre-existing folio-chassis/review classes with no rule reaching the bare
    // element (only a descendant selector) - ChapterLeaf/Marginalia/record-frame
    // primitives this stage already mounts, not created by this task's ledger
    // markup, same escape hatch every other class-guard test uses.
    const styledElsewhere = new Set([
      'review',
      'leaf-body',
      'note-group',
      'plate-name',
      'plate-kicker',
      'written',
      'written-label',
      'quiet-link',
      'record-frame',
      'unwritten',
      // LabelParts: Tailwind utilities, not cg.css.
      'inline-flex',
      'flex-wrap',
      'items-baseline',
      'gap-x-3',
    ]);
    expect(unreachableClasses(container, styledElsewhere)).toEqual([]);
  });

  it('names the surname and the tarot card on a route with no family, never "Unknown" (#5203)', () => {
    const noFamily = createMockDraft({
      ...mockCompleteDraft,
      family: null,
      selected_origin_template: mockUpbringingUnknown,
      family_path: 'none',
      surname: 'Cup',
    });
    reviewSheet = sheetWith({
      identity: { ...emptySheet.identity, tarot_card: { id: 3, name: 'Two of Cups' } },
    });
    renderReview(noFamily);
    expect(screen.queryByText('Unknown')).not.toBeInTheDocument();
    const lineage = screen.getByRole('region', { name: 'Lineage' });
    expect(within(lineage).getByText('Surname').closest('.row')!.textContent).toBe('SurnameCup');
    expect(within(lineage).getByText('Tarot card').closest('.row')!.textContent).toBe(
      'Tarot cardTwo of Cups'
    );
    expect(screen.getByText('Cup', { selector: '.plate-kicker *' })).toBeInTheDocument();
  });

  it('shows every stage as a group, each opening its stage, filled from the whole character (#5203)', async () => {
    const onStageSelect = vi.fn();
    reviewSheet = sheetWith({
      // In the payload's order, not the stage's: Review lists Strength first.
      stats: { wits: 20, strength: 30 },
      skills: [
        skill(1, 'Melee', 'combat', 20, [{ id: 5, name: 'Swords', value: 10 }]),
        skill(2, 'Manifestation', 'magic', 10),
        skill(3, 'Etiquette', 'social', 0),
      ],
      magic: {
        ...emptySheet.magic!,
        gifts: [
          {
            name: 'Ember Gift',
            description: '',
            resonances: [],
            techniques: [{ name: 'Kindle' } as never, { name: 'Flare' } as never],
          },
        ],
        // A gift lists none before approval; the picks are the magic section's list.
        resonances: [{ name: 'Wrath', balance: 0, lifetime_earned: 10 }],
      },
      appearance: {
        ...emptySheet.appearance,
        form_traits: [
          {
            trait: 'Eye Color',
            value: 'Amber',
            plain: 'Amber',
            pattern: '',
            colors: [],
            eye: false,
          },
        ],
        striking_features: [{ feature: 'Eye Color', qualities: ['Alluring'] }],
      },
      beats: [
        {
          beat_id: 1,
          name: 'Schooling',
          life_stage: 'youth',
          prompt: '',
          unknown: false,
          line: '',
          answers: ['Temple Ward'],
        },
      ],
    });
    markings = [{ id: 1, body_region: 'face', kind: 'scar', name: 'Seam', description: '' }];
    renderReview(mockCompleteDraft, { onStageSelect });
    // The markings arrive from their own request.
    expect(await screen.findByText('Markings')).toBeInTheDocument();

    const names = screen.getAllByRole('region').map((group) => group.getAttribute('aria-label'));
    expect(names).toEqual([
      'Origin',
      'Heritage',
      'Lineage',
      'Path',
      'Gift',
      'Attributes & Skills',
      'Appearance',
      'Identity',
      'Final Touches',
    ]);
    const rowsOf = (stage: string) =>
      [...within(screen.getByRole('region', { name: stage })).queryAllByRole('term')].map(
        (term) => `${term.textContent}: ${term.nextElementSibling!.textContent}`
      );
    expect(rowsOf('Attributes & Skills')).toEqual([
      'Strength: 30',
      'Wits: 20',
      'Melee: 20',
      'Melee: Swords: 10',
    ]);
    expect(rowsOf('Gift')).toEqual(
      expect.arrayContaining([
        'Gift: Ember Gift',
        'Techniques: Kindle, Flare',
        'Resonances: Wrath',
        'Manifestation: 10',
      ])
    );
    expect(rowsOf('Lineage')).toContain('Youth: Schooling: Temple Ward');
    expect(rowsOf('Appearance')).toEqual(
      expect.arrayContaining([
        'Eye Color: Amber',
        'Markings: Seam',
        'Striking features: Eye Color (Alluring)',
      ])
    );
    expect(rowsOf('Identity')).toEqual(
      expect.arrayContaining(['Concept: A warrior seeking redemption.'])
    );

    const gift = screen.getByRole('region', { name: 'Gift' });
    await userEvent.click(within(gift).getByRole('button', { name: 'Gift' }));
    expect(onStageSelect).toHaveBeenLastCalledWith(Stage.GIFT);
    await userEvent.click(within(gift).getByRole('button', { name: 'Ember Gift' }));
    expect(onStageSelect).toHaveBeenLastCalledWith(Stage.GIFT);
  });

  it('prints no Upbringing row: the route comes with the beginning and is not a pick (#5331)', async () => {
    renderReview(mockCompleteDraft);
    await screen.findByText('Beginning');
    expect(screen.queryByText('Upbringing')).toBeNull();
    expect(
      screen.queryByRole('button', { name: mockCompleteDraft.selected_origin_template!.name })
    ).toBeNull();
  });

  it('opens Appearance from the Age and Birthday rows, where both are asked (#5331)', async () => {
    const onStageSelect = vi.fn();
    renderReview(createMockDraft({ ...mockCompleteDraft, birthday_month: 3, birthday_day: 14 }), {
      onStageSelect,
    });
    await userEvent.click(await screen.findByRole('button', { name: '25' }));
    expect(onStageSelect).toHaveBeenLastCalledWith(Stage.APPEARANCE);
    const birthday = screen.getByText('Birthday').closest('.row') as HTMLElement;
    await userEvent.click(within(birthday).getByRole('button'));
    expect(onStageSelect).toHaveBeenLastCalledWith(Stage.APPEARANCE);
    expect(onStageSelect).not.toHaveBeenCalledWith(Stage.HERITAGE);
  });

  describe('what is left unspent, listed once above Submit (#5203)', () => {
    const listed = () =>
      within(screen.getByRole('list', { name: 'Unspent' }))
        .getAllByRole('listitem')
        .map((item) => item.textContent);

    it('lists every pool the player could still spend, each opening its stage', async () => {
      const onStageSelect = vi.fn();
      skillBudget = {
        id: 1,
        path_points: 0,
        free_points: 0,
        total_points: 100,
        points_per_tier: 10,
        specialization_unlock_threshold: 30,
        max_skill_value: 50,
        max_specialization_value: 30,
      };
      const draft = createMockDraft({
        ...mockCompleteDraft,
        cg_points_remaining: 15,
        cg_points_spent: 85,
        career_points_unspent: 1,
        starting_technique_picks: 3,
        goal_points: { total: 30, limit: 30 },
        draft_data: {
          ...mockCompleteDraft.draft_data,
          skills: { '1': 60 },
          specializations: { '5': 10 },
          selected_gift_id: 4,
          selected_technique_ids: [7],
          goals: [{ title: 'Win the tourney', description: '', points: 10 }],
        },
      });
      renderReview(draft, { onStageSelect });
      expect(listed()).toEqual([
        '15 CG points (30 XP at approval)',
        '1 career point',
        '30 skill points',
        '2 technique picks',
        '20 goal points',
      ]);
      // The list stands above Submit.
      const list = screen.getByRole('list', { name: 'Unspent' });
      const door = screen.getByRole('button', { name: /submit for review/i });
      expect(list.compareDocumentPosition(door) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      await userEvent.click(screen.getByRole('button', { name: '30 skill points' }));
      expect(onStageSelect).toHaveBeenLastCalledWith(Stage.ATTRIBUTES);
    });

    it('lists nothing when every pool is spent', () => {
      renderReview(spentDraft);
      expect(screen.queryByRole('list', { name: 'Unspent' })).not.toBeInTheDocument();
    });

    it('asks before a submit that leaves something unspent, naming the same things', async () => {
      const draft = createMockDraft({
        ...spentDraft,
        career_points_unspent: 2,
      });
      renderReview(draft, { account: mockPlayerAccount });
      await userEvent.click(await screen.findByRole('button', { name: /submit for review/i }));
      expect(screen.getByRole('heading', { name: 'Unspent' })).toBeInTheDocument();
      expect(screen.getByText('2 career points', { selector: 'p' })).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: /submit anyway/i }));
      expect(submit).toHaveBeenCalled();
    });

    it('does not ask when everything is spent', async () => {
      renderReview(spentDraft, { account: mockPlayerAccount });
      await userEvent.click(await screen.findByRole('button', { name: /submit for review/i }));
      expect(screen.queryByRole('button', { name: /submit anyway/i })).not.toBeInTheDocument();
      expect(submit).toHaveBeenCalled();
    });

    it('closes the question on Go Back without submitting', async () => {
      renderReview(createMockDraft({ ...spentDraft, cg_points_remaining: 15 }), {
        account: mockPlayerAccount,
      });
      await userEvent.click(await screen.findByRole('button', { name: /submit for review/i }));
      await userEvent.click(await screen.findByRole('button', { name: /go back/i }));
      expect(screen.queryByRole('button', { name: /submit anyway/i })).not.toBeInTheDocument();
      expect(submit).not.toHaveBeenCalled();
    });
  });

  describe('staff-only doors', () => {
    it('does not show "Add to Roster" for a regular player', () => {
      renderReview(mockCompleteDraft, { isStaff: false, account: mockPlayerAccount });
      expect(screen.queryByRole('button', { name: /add to roster/i })).not.toBeInTheDocument();
    });

    it('shows "Add to Roster" for staff, disabled while a chapter is unwritten', () => {
      renderReview(mockIncompleteDraft, { isStaff: true, account: mockStaffAccount });
      const rosterDoor = screen.getByRole('button', { name: /add to roster/i });
      expect(rosterDoor).toBeDisabled();
    });

    it('enables "Add to Roster" for staff once every chapter is written', () => {
      renderReview(mockCompleteDraft, { isStaff: true, account: mockStaffAccount });
      const rosterDoor = screen.getByRole('button', { name: /add to roster/i });
      expect(rosterDoor).not.toBeDisabled();
    });
  });

  describe('resubmitting (#5773)', () => {
    beforeEach(() => {
      vi.mocked(useDraftApplication).mockReturnValue({
        data: {
          status: 'revisions_requested',
          reviewer_name: null,
          expires_at: null,
          comments: [],
        },
      } as unknown as ReturnType<typeof useDraftApplication>);
    });

    it('names the unfinished stage and links to it, as the first submission does', async () => {
      const onStageSelect = vi.fn();
      renderReview(
        {
          ...mockCompleteDraft,
          stage_completion: { ...mockCompleteDraft.stage_completion, [Stage.GIFT]: false },
        },
        { onStageSelect }
      );
      const again = screen.getByRole('button', { name: 'Resubmit for review' });
      expect(again).toHaveAttribute('aria-disabled', 'true');
      expect(again).toHaveAccessibleDescription(/^Finish this stage before submitting: Gift/);
      await userEvent.click(again);
      expect(resubmit).not.toHaveBeenCalled();
      const door = document.getElementById('incomplete-link')!;
      expect(door).toHaveFocus();
      await userEvent.click(door);
      expect(onStageSelect).toHaveBeenCalledWith(Stage.GIFT);
    });

    it('sends a finished character with its note', async () => {
      renderReview(mockCompleteDraft);
      await userEvent.type(screen.getByLabelText('Notes for staff (optional)'), 'Eyes changed');
      await userEvent.click(screen.getByRole('button', { name: 'Resubmit for review' }));
      expect(resubmit).toHaveBeenCalledWith({
        draftId: mockCompleteDraft.id,
        comment: 'Eyes changed',
      });
    });

    it("prints the server's own reason when it refuses", () => {
      resubmitError = new Error('Draft is not complete enough to submit.');
      renderReview(mockCompleteDraft);
      expect(screen.getByRole('alert')).toHaveTextContent(
        'Draft is not complete enough to submit.'
      );
      expect(screen.queryByText(/something went wrong/i)).not.toBeInTheDocument();
    });
  });

  // Regression for #6265.
  it('keeps the note for staff while the player looks at another stage, until it is sent', async () => {
    const note = () => screen.getByLabelText('Notes for staff (optional)');
    const first = renderReview(spentDraft);
    await userEvent.type(note(), 'See my Gift');
    first.unmount();
    const second = renderReview(spentDraft);
    expect(note()).toHaveValue('See my Gift');

    await userEvent.click(screen.getByRole('button', { name: 'Submit for Review' }));
    expect(submit.mock.calls[0][0]).toMatchObject({ submissionNotes: 'See my Gift' });
    act(() => noteSent());
    expect(note()).toHaveValue('');
    second.unmount();
    renderReview(spentDraft);
    expect(note()).toHaveValue('');
  });

  it('forgets a refusal once a later door is answered (#5773)', () => {
    vi.mocked(useDraftApplication).mockReturnValue({
      data: { status: 'submitted', reviewer_name: null, expires_at: null, comments: [] },
    } as unknown as ReturnType<typeof useDraftApplication>);
    resubmitError = new Error('Draft is not complete enough to submit.');
    submittedLast = 2;
    renderReview(mockCompleteDraft);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('does not promise that a submitted stage can be reopened (#5773)', () => {
    renderReview(mockCompleteDraft);
    expect(screen.queryByText(/reopen any stage/i)).not.toBeInTheDocument();
  });

  describe('approved testament', () => {
    it('keeps a door into the world and navigates to /game on click', async () => {
      vi.mocked(useDraftApplication).mockReturnValue({
        data: { status: 'approved', reviewer_name: null, expires_at: null, comments: [] },
      } as unknown as ReturnType<typeof useDraftApplication>);
      renderReview(mockCompleteDraft);
      const enterWorld = await screen.findByRole('button', { name: /enter the world/i });
      await userEvent.click(enterWorld);
      expect(mockNavigate).toHaveBeenCalledWith('/game');
    });
  });

  describe('application status (#5206)', () => {
    const withStatus = (status: string, expires_at: string | null = null) =>
      vi.mocked(useDraftApplication).mockReturnValue({
        data: { status, reviewer_name: 'Staffer', expires_at, comments: [] },
      } as unknown as ReturnType<typeof useDraftApplication>);

    it('titles the submitted plate with the first name and links the sheet before the application', async () => {
      withStatus('submitted');
      renderReview(mockCompleteDraft);
      expect(
        await screen.findByRole('heading', { name: 'Testchar submitted and awaiting review.' })
      ).toBeInTheDocument();
      const sheet = screen.getByRole('link', { name: 'Review Sheet' });
      const thread = screen.getByRole('link', { name: 'View Application' });
      expect(sheet).toHaveAttribute('href', '/characters/create/sheet');
      expect(thread).toHaveAttribute('href', '/characters/create/application');
      expect(sheet.compareDocumentPosition(thread) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    });

    it('titles the plate in review without the reviewer', async () => {
      withStatus('in_review');
      renderReview(mockCompleteDraft);
      expect(
        await screen.findByRole('heading', { name: 'Testchar in review.' })
      ).toBeInTheDocument();
      expect(screen.getByRole('link', { name: 'Review Sheet' })).toBeInTheDocument();
    });

    it('shows what staff wrote when the character is sent back (#5746)', async () => {
      vi.mocked(useDraftApplication).mockReturnValue({
        data: {
          status: 'revisions_requested',
          expires_at: null,
          submission_notes: '',
          comments: [
            {
              id: 1,
              author: 2,
              author_name: 'Staffer',
              text: 'Please rework the background.',
              comment_type: 'message',
              created_at: '2026-01-02T00:00:00Z',
            },
          ],
        },
      } as unknown as ReturnType<typeof useDraftApplication>);
      renderReview(mockCompleteDraft);
      expect(await screen.findByText('Please rework the background.')).toBeInTheDocument();
      expect(screen.getByText('Staffer')).toBeInTheDocument();
      expect(screen.queryByPlaceholderText('Add a comment...')).not.toBeInTheDocument();
    });

    it('puts Review Sheet beside Resubmit when revisions are requested', async () => {
      withStatus('revisions_requested');
      renderReview(mockCompleteDraft);
      expect(await screen.findByText('Testchar sent back for revisions.')).toBeInTheDocument();
      const resubmit = screen.getByRole('button', { name: 'Resubmit for review' });
      const sheet = screen.getByRole('link', { name: 'Review Sheet' });
      expect(sheet).toHaveAttribute('href', '/characters/create/sheet');
      expect(resubmit.parentElement).toBe(sheet.parentElement);
      expect(screen.getByRole('link', { name: 'View Application' })).toHaveAttribute(
        'href',
        '/characters/create/application'
      );
    });

    it('reads approved in the same short style', async () => {
      withStatus('approved');
      renderReview(mockCompleteDraft);
      expect(await screen.findByText('Testchar approved.')).toBeInTheDocument();
      expect(screen.queryByRole('link', { name: 'Review Sheet' })).not.toBeInTheDocument();
    });

    it('names no date on a denied or withdrawn draft: nothing is deleted on it (#5773)', async () => {
      const expires = '2026-12-31T12:00:00Z';
      withStatus('denied', expires);
      const { unmount } = renderReview(mockCompleteDraft);
      expect(await screen.findByText('Testchar denied.')).toBeInTheDocument();
      unmount();
      withStatus('withdrawn', expires);
      renderReview(mockCompleteDraft);
      expect(await screen.findByText('Testchar withdrawn.')).toBeInTheDocument();
      expect(screen.queryByRole('link', { name: 'Review Sheet' })).not.toBeInTheDocument();
    });
  });

  describe('Finalize for a Table (#3268)', () => {
    it('does not show the door when the account owns no active GM table', () => {
      renderReview(mockCompleteDraft, { isStaff: false, account: mockPlayerAccount });
      expect(
        screen.queryByRole('button', { name: /finalize for a table/i })
      ).not.toBeInTheDocument();
    });

    it('shows the door for a non-staff account that owns an active GM table', () => {
      vi.mocked(useTables).mockReturnValue({
        data: { results: [makeGMTable()] },
      } as unknown as ReturnType<typeof useTables>);
      renderReview(mockCompleteDraft, { isStaff: false, account: mockPlayerAccount });
      expect(screen.getByRole('button', { name: /finalize for a table/i })).toBeInTheDocument();
    });

    it('closes the door while stages are incomplete (reuses the Submit condition)', () => {
      vi.mocked(useTables).mockReturnValue({
        data: { results: [makeGMTable()] },
      } as unknown as ReturnType<typeof useTables>);
      renderReview(mockIncompleteDraft, { isStaff: false, account: mockPlayerAccount });
      expect(screen.getByRole('button', { name: /finalize for a table/i })).toBeDisabled();
    });

    it('ignores tables where the account is not the GM (viewer_role !== "gm")', () => {
      vi.mocked(useTables).mockReturnValue({
        data: { results: [makeGMTable({ viewer_role: 'member' })] },
      } as unknown as ReturnType<typeof useTables>);
      renderReview(mockCompleteDraft, { isStaff: false, account: mockPlayerAccount });
      expect(
        screen.queryByRole('button', { name: /finalize for a table/i })
      ).not.toBeInTheDocument();
    });

    it('does not show the door for staff even if they own a GM table', () => {
      vi.mocked(useTables).mockReturnValue({
        data: { results: [makeGMTable()] },
      } as unknown as ReturnType<typeof useTables>);
      renderReview(mockCompleteDraft, { isStaff: true, account: mockStaffAccount });
      expect(
        screen.queryByRole('button', { name: /finalize for a table/i })
      ).not.toBeInTheDocument();
    });

    it('opens the dialog on click', async () => {
      vi.mocked(useTables).mockReturnValue({
        data: { results: [makeGMTable()] },
      } as unknown as ReturnType<typeof useTables>);
      renderReview(mockCompleteDraft, { isStaff: false, account: mockPlayerAccount });
      await userEvent.click(screen.getByRole('button', { name: /finalize for a table/i }));
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByText('Story Title *')).toBeInTheDocument();
    });
  });
});

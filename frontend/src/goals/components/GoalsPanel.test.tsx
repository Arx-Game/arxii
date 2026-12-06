/**
 * GoalsPanel tests (#3045, #5381). Mocks the active-character resolution chain
 * (mirrors GMAdjudicationPanel.test.tsx) and `../queries` (no msw).
 */

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { toast } from 'sonner';
import { vi } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { GoalsPanel } from './GoalsPanel';
import type {
  useCompleteGoalMutation,
  useCreateGoalJournalMutation,
  useMyGoalsQuery,
  useUpdateGoalsMutation,
} from '../queries';
import type { CharacterGoal, CompleteGoalResponse } from '../types';

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({
    data: [{ id: 1, name: 'GoalChar', character_id: 42 }],
  })),
}));

// #3479: useBrowsingIdentity() reads `browsingEntryId` (id 1, matching the
// mocked roster entry below), not `active` (a name) any more.
vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({ game: { browsingEntryId: 1 }, auth: {} })
  ),
}));

vi.mock('../queries', () => ({
  useMyGoalsQuery: vi.fn(),
  useUpdateGoalsMutation: vi.fn(),
  useCompleteGoalMutation: vi.fn(),
  useCreateGoalJournalMutation: vi.fn(),
}));

import * as goalsQueries from '../queries';

const tourney: CharacterGoal = {
  id: 1,
  title: 'Win the summer tourney',
  description: 'Before the court leaves for the coast.',
  ordinal: 1,
  points: 10,
  status: 'active',
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
  completed_at: null,
  updated_at: '',
};
const mother: CharacterGoal = {
  id: 2,
  title: 'Outshine her mother',
  description: '',
  ordinal: 3,
  points: 5,
  status: 'active',
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
  completed_at: null,
  updated_at: '',
};
const shelved: CharacterGoal = {
  id: 3,
  title: 'Learn the old tongue',
  description: '',
  ordinal: 4,
  points: 4,
  status: 'inactive',
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
  completed_at: null,
  updated_at: '',
};
const done: CharacterGoal = {
  id: 4,
  title: 'Pay the debt',
  description: '',
  ordinal: 2,
  points: 6,
  status: 'completed',
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
  completed_at: '2026-12-01T00:00:00Z',
  updated_at: '',
};

function setupMocks(options?: {
  goals?: CharacterGoal[];
  pointsTotal?: number;
  pointLimit?: number;
  isLoading?: boolean;
  logProgressError?: Error;
  updateError?: Error;
}) {
  const logMutate = vi.fn();
  const updateMutate = vi.fn();
  const completeMutate = vi.fn();
  const goals = options?.goals ?? [tourney];
  const pointsUsed = goals
    .filter((goal) => goal.status === 'active')
    .reduce((sum, goal) => sum + goal.points, 0);
  const pointsTotal = options?.pointsTotal ?? 30;

  vi.mocked(goalsQueries.useMyGoalsQuery).mockReturnValue({
    data: {
      goals,
      points_used: pointsUsed,
      points_total: pointsTotal,
      points_remaining: pointsTotal - pointsUsed,
      point_limit: options?.pointLimit ?? 30,
    },
    isLoading: options?.isLoading ?? false,
    error: null,
  } as unknown as ReturnType<typeof useMyGoalsQuery>);

  vi.mocked(goalsQueries.useUpdateGoalsMutation).mockReturnValue({
    mutate: updateMutate,
    reset: vi.fn(),
    isPending: false,
    isError: !!options?.updateError,
    error: options?.updateError ?? null,
  } as unknown as ReturnType<typeof useUpdateGoalsMutation>);

  vi.mocked(goalsQueries.useCompleteGoalMutation).mockReturnValue({
    mutate: completeMutate,
    isPending: false,
  } as unknown as ReturnType<typeof useCompleteGoalMutation>);

  vi.mocked(goalsQueries.useCreateGoalJournalMutation).mockReturnValue({
    mutate: logMutate,
    isPending: false,
    isError: !!options?.logProgressError,
    error: options?.logProgressError ?? null,
  } as unknown as ReturnType<typeof useCreateGoalJournalMutation>);

  return { logMutate, updateMutate, completeMutate };
}

describe('GoalsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('resolves the goals query against the active character id', () => {
    setupMocks();
    renderWithProviders(<GoalsPanel />);
    expect(goalsQueries.useMyGoalsQuery).toHaveBeenCalledWith(42);
  });

  it('lists a goal by its number and title, with its description and points', () => {
    setupMocks({ pointsTotal: 40 });
    renderWithProviders(<GoalsPanel />);
    expect(screen.getByText('1. Win the summer tourney')).toBeInTheDocument();
    expect(screen.getByText('Before the court leaves for the coast.')).toBeInTheDocument();
    expect(screen.getByText('10 pts')).toBeInTheDocument();
    // Points used out of the character's own total, from the server.
    expect(screen.getByText('10 / 40 goal points')).toBeInTheDocument();
  });

  it('marks the status of a goal that is no longer active, and no other', () => {
    setupMocks({ goals: [tourney, shelved, done] });
    renderWithProviders(<GoalsPanel />);
    const rows = screen.getAllByTestId('goals-row');
    // One list, each goal under its own number.
    expect(rows.map((row) => within(row).getByText(/^\d\. /).textContent)).toEqual([
      '1. Win the summer tourney',
      '2. Pay the debt',
      '4. Learn the old tongue',
    ]);
    expect(within(rows[0]).queryByText('Active')).not.toBeInTheDocument();
    expect(within(rows[1]).getByText('Completed')).toBeInTheDocument();
    expect(within(rows[2]).getByText('Inactive')).toBeInTheDocument();
    // Only an active goal can be completed; only an inactive one taken up again.
    expect(within(rows[0]).getByRole('button', { name: 'Complete' })).toBeInTheDocument();
    expect(within(rows[1]).queryByRole('button')).not.toBeInTheDocument();
    expect(within(rows[2]).getByRole('button', { name: 'Reactivate' })).toBeInTheDocument();
    // Records do not count toward the points used.
    expect(screen.getByText('10 / 30 goal points')).toBeInTheDocument();
  });

  it('shows the empty state when no goals are set', () => {
    setupMocks({ goals: [] });
    renderWithProviders(<GoalsPanel />);
    expect(screen.getByTestId('goals-empty')).toBeInTheDocument();
  });

  it("completes a goal and shows the server's message", async () => {
    const { completeMutate } = setupMocks();
    const message = 'You completed a goal for the month. Hurray! 10 xp awarded.';
    completeMutate.mockImplementation(
      (_goalId: number, handlers: { onSuccess: (result: CompleteGoalResponse) => void }) =>
        handlers.onSuccess({
          goals: [{ ...tourney, status: 'completed' }],
          points_used: 0,
          points_total: 30,
          points_remaining: 30,
          point_limit: 30,
          detail: message,
          xp_awarded: 10,
        })
    );
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByRole('button', { name: 'Complete' }));

    expect(completeMutate).toHaveBeenCalledWith(1, expect.anything());
    expect(screen.getByTestId('goals-server-message')).toHaveTextContent(message);
  });

  it("shows the server's refusal when a goal cannot be completed", async () => {
    const { completeMutate } = setupMocks();
    completeMutate.mockImplementation(
      (_goalId: number, handlers: { onError: (err: unknown) => void }) =>
        handlers.onError(new Error('That goal is not active.'))
    );
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByRole('button', { name: 'Complete' }));

    expect(screen.getByRole('alert')).toHaveTextContent('That goal is not active.');
  });

  it('reactivating an inactive goal saves it beside the active ones', async () => {
    const { updateMutate } = setupMocks({ goals: [tourney, shelved, done] });
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByRole('button', { name: 'Reactivate' }));

    expect(updateMutate).toHaveBeenCalledWith(
      [
        {
          id: 1,
          title: 'Win the summer tourney',
          description: 'Before the court leaves for the coast.',
          points: 10,
        },
        { id: 3, title: 'Learn the old tongue', description: '', points: 4 },
      ],
      expect.anything()
    );
  });

  it('the edit dialog saves the active goals with their changes and a new goal', async () => {
    const { updateMutate } = setupMocks({ goals: [tourney, mother, done], pointLimit: 12 });
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByTestId('goals-edit-trigger'));
    // The dialog opens on the active goals only; the completed one is a record.
    const rows = screen.getAllByTestId('goals-edit-row');
    expect(rows).toHaveLength(2);
    expect(screen.getByTestId('goals-edit-points')).toHaveTextContent('15 / 30 goal points');

    // One goal holds at most the server's limit for one goal.
    const points = within(rows[0]).getByLabelText('Points');
    expect(points).toHaveAttribute('max', '12');
    await userEvent.clear(points);
    await userEvent.type(points, '99');
    expect(points).toHaveValue(12);

    // A goal has no short term or long term to pick.
    expect(within(rows[1]).queryByLabelText('Term')).not.toBeInTheDocument();

    await userEvent.click(screen.getByTestId('goals-edit-add'));
    const added = screen.getAllByTestId('goals-edit-row')[2];
    // A goal with no title cannot be saved.
    expect(screen.getByTestId('goals-edit-save')).toBeDisabled();
    await userEvent.type(within(added).getByLabelText('Title'), 'Find the lost ledger');
    await userEvent.type(within(added).getByLabelText('Description'), 'It names the buyer.');

    await userEvent.click(screen.getByTestId('goals-edit-save'));

    expect(updateMutate).toHaveBeenCalledWith(
      [
        {
          id: 1,
          title: 'Win the summer tourney',
          description: 'Before the court leaves for the coast.',
          points: 12,
        },
        { id: 2, title: 'Outshine her mother', description: '', points: 5 },
        {
          title: 'Find the lost ledger',
          description: 'It names the buyer.',
          points: 1,
        },
      ],
      expect.anything()
    );
  });

  it('a goal removed in the edit dialog is left out of the save', async () => {
    const { updateMutate } = setupMocks({ goals: [tourney, mother] });
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByTestId('goals-edit-trigger'));
    const rows = screen.getAllByTestId('goals-edit-row');
    await userEvent.click(within(rows[0]).getByRole('button', { name: 'Remove' }));
    await userEvent.click(screen.getByTestId('goals-edit-save'));

    expect(updateMutate).toHaveBeenCalledWith(
      [{ id: 2, title: 'Outshine her mother', description: '', points: 5 }],
      expect.anything()
    );
  });

  it("the edit dialog shows the server's refusal inline", async () => {
    setupMocks({ updateError: new Error('Total goal points exceed the maximum of 30.') });
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByTestId('goals-edit-trigger'));

    expect(screen.getByTestId('goals-edit-error')).toHaveTextContent(
      'Total goal points exceed the maximum of 30.'
    );
  });

  it('a progress entry is written against one of the goals', async () => {
    const { logMutate } = setupMocks({ goals: [done, tourney, mother] });
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByTestId('goals-log-progress-trigger'));
    // The first active goal is chosen until another is picked.
    expect(screen.getByTestId('goals-log-goal-select')).toHaveValue('1');
    await userEvent.selectOptions(screen.getByTestId('goals-log-goal-select'), '2');
    await userEvent.type(screen.getByTestId('goals-log-title-input'), 'A step forward');
    await userEvent.type(screen.getByTestId('goals-log-content-input'), 'Today I made progress.');
    await userEvent.click(screen.getByTestId('goals-log-submit'));

    expect(logMutate).toHaveBeenCalledWith(
      {
        goal: 2,
        title: 'A step forward',
        content: 'Today I made progress.',
        is_public: false,
      },
      expect.anything()
    );
  });

  it('says why a progress entry paid no XP: the weekly cap', async () => {
    const { logMutate } = setupMocks();
    const success = vi.spyOn(toast, 'success').mockImplementation(() => '');
    logMutate.mockImplementation(
      (_body: unknown, handlers: { onSuccess: (entry: { xp_awarded: number }) => void }) =>
        handlers.onSuccess({ xp_awarded: 0 })
    );
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByTestId('goals-log-progress-trigger'));
    await userEvent.type(screen.getByTestId('goals-log-title-input'), 'A step forward');
    await userEvent.type(screen.getByTestId('goals-log-content-input'), 'Today I made progress.');
    await userEvent.click(screen.getByTestId('goals-log-submit'));

    expect(success).toHaveBeenCalledWith('Logged — no XP awarded (weekly cap reached).');
    success.mockRestore();
  });

  it('disables submit until both title and content are filled in', async () => {
    setupMocks();
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByTestId('goals-log-progress-trigger'));
    expect(screen.getByTestId('goals-log-submit')).toBeDisabled();

    await userEvent.type(screen.getByTestId('goals-log-title-input'), 'Title only');
    expect(screen.getByTestId('goals-log-submit')).toBeDisabled();
  });

  it('renders a gate refusal reason inline (not just a toast) — #3412 T4', async () => {
    setupMocks({
      logProgressError: new Error('You are captured; smuggle a message out to reach the world.'),
    });
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByTestId('goals-log-progress-trigger'));

    expect(screen.getByTestId('goals-log-progress-error')).toHaveTextContent(
      'You are captured; smuggle a message out to reach the world.'
    );
  });

  it('renders no inline error block when the log-progress mutation has not errored', async () => {
    setupMocks();
    renderWithProviders(<GoalsPanel />);

    await userEvent.click(screen.getByTestId('goals-log-progress-trigger'));

    expect(screen.getByTestId('goals-log-submit')).toBeInTheDocument();
    expect(screen.queryByTestId('goals-log-progress-error')).not.toBeInTheDocument();
  });

  it('says nothing about a weekly limit', async () => {
    setupMocks({ goals: [tourney, shelved, done] });
    renderWithProviders(<GoalsPanel />);
    await userEvent.click(screen.getByTestId('goals-edit-trigger'));
    expect(document.body).not.toHaveTextContent(/week/i);
  });
});

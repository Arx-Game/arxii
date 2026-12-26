import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { vi } from 'vitest';
import type { CheckCallTargetEntry } from '@/checks/types';

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({
    data: [{ id: 1, name: '<Corin>', character_id: 42 }],
  })),
}));

vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({ game: { active: '<Corin>' } })
  ),
}));

const mutateAsync = vi.fn(() => Promise.resolve({ success: true, message: '' }));

vi.mock('@/combat/queries', () => ({
  useDispatchPlayerAction: vi.fn(() => ({ mutateAsync, isPending: false })),
}));

// The Context is tested on its own; here a press stands for a player filling it in.
vi.mock('@/quirks/components/CheckContext', () => ({
  CheckContext: ({
    characterId,
    onChange,
  }: {
    characterId: number | null;
    onChange: (value: { goalId: number; quirkId: number; spendReverie: boolean }) => void;
  }) => (
    <button
      type="button"
      data-testid="check-context"
      data-character-id={characterId ?? ''}
      onClick={() => onChange({ goalId: 11, quirkId: 22, spendReverie: true })}
    >
      Context
    </button>
  ),
}));

vi.mock('@tanstack/react-query', async () => {
  const actual =
    await vi.importActual<typeof import('@tanstack/react-query')>('@tanstack/react-query');
  return { ...actual, useQueryClient: () => ({ invalidateQueries: vi.fn() }) };
});

const call: CheckCallTargetEntry = {
  id: 1,
  call_id: 9,
  check_type_name: '<Perception>',
  check_card: makeCheckCard({
    check_name: '<Perception>',
    difficulty_word: '<Even>',
    rank_gap: 1,
    results: [
      { success_level: 1, name: '<Good>', chance_percent: 60, can_kill: false, outcomes: [] },
      { success_level: -1, name: '<Bad>', chance_percent: 40, can_kill: false, outcomes: [] },
    ],
  }),
  caller_display_name: '<The GM>',
  scene_id: 3,
  created_at: '2026-01-01T00:00:00Z',
};

vi.mock('@/checks/queries', () => ({
  useMyCheckCalls: vi.fn(() => ({ data: [call] })),
  sceneCheckKeys: { myCheckCalls: () => ['my-check-calls'] },
}));

import { CheckCallPromptCard } from './CheckCallPromptCard';
import { makeCheckCard } from '@/test/utils/checkFixtures';

test('the prompt draws the caller, the card word with its gap, and Roll and Decline', () => {
  render(<CheckCallPromptCard />);

  expect(screen.queryByText('Check called')).not.toBeInTheDocument();
  expect(screen.getByText('calls for a check', { exact: false })).toHaveTextContent(
    '<The GM> calls for a check'
  );
  const pill = screen.getByTestId('difficulty-word');
  expect(pill).toHaveTextContent('<Even>');
  expect(pill).toHaveTextContent('(+1)');
  expect(screen.getByRole('button', { name: 'Roll' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Decline' })).toBeInTheDocument();
});

// Regression for #5373.
test('the prompt lists no results when none of them leads to an outcome', () => {
  render(<CheckCallPromptCard />);

  expect(screen.queryByText('Results')).toBeNull();
  expect(screen.queryByText('<Good>')).toBeNull();
  expect(screen.queryByText('<Bad>')).toBeNull();
});

test('answering sends the Context of the roll, and declining sends none of it (#5381)', async () => {
  mutateAsync.mockClear();
  render(<CheckCallPromptCard />);

  const context = screen.getByTestId('check-context');
  expect(context).toHaveAttribute('data-character-id', '42');
  fireEvent.click(context);
  fireEvent.click(screen.getByRole('button', { name: 'Decline' }));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(1));
  expect(mutateAsync).toHaveBeenLastCalledWith({
    ref: { backend: 'registry', registry_key: 'decline_check_call' },
    kwargs: { call_id: 9 },
  });

  fireEvent.click(screen.getByRole('button', { name: 'Roll' }));
  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(2));
  expect(mutateAsync).toHaveBeenLastCalledWith({
    ref: { backend: 'registry', registry_key: 'answer_check_call' },
    kwargs: { call_id: 9, tag_goal_id: 11, tag_quirk_id: 22, spend_reverie: true },
  });
});

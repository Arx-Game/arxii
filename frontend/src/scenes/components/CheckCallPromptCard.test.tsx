import { render, screen } from '@testing-library/react';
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

vi.mock('@/combat/queries', () => ({
  useDispatchPlayerAction: vi.fn(() => ({ mutateAsync: vi.fn(), isPending: false })),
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
  check_card: {
    check_name: '<Perception>',
    difficulty_word: '<Even>',
    rank_gap: 1,
    can_kill: false,
    modifiers: [],
    results: [
      { success_level: 1, name: '<Good>', chance_percent: 60, can_kill: false, outcomes: [] },
      { success_level: -1, name: '<Bad>', chance_percent: 40, can_kill: false, outcomes: [] },
    ],
  },
  caller_display_name: '<The GM>',
  scene_id: 3,
  created_at: '2026-01-01T00:00:00Z',
};

vi.mock('@/checks/queries', () => ({
  useMyCheckCalls: vi.fn(() => ({ data: [call] })),
  sceneCheckKeys: { myCheckCalls: () => ['my-check-calls'] },
}));

import { CheckCallPromptCard } from './CheckCallPromptCard';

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

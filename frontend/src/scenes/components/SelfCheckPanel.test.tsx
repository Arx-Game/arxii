import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { vi } from 'vitest';

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({
    data: [{ id: 1, name: '<Mara>', character_id: 42 }],
  })),
}));

vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({ game: { active: '<Mara>' } })
  ),
}));

const mutateAsync = vi.fn();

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

vi.mock('@/worship/components/CallOnFavor', () => ({
  CallOnFavor: () => null,
}));

vi.mock('@/checks/queries', () => ({
  usePlayerCheckTypeCatalog: vi.fn(() => ({ data: [] })),
  useDifficultyWords: vi.fn(() => ({
    data: [
      { key: 'normal', word: '<Even>', rank_gap: 1 },
      { key: 'hard', word: '<Steep>', rank_gap: -1 },
    ],
  })),
  useCheckCard: vi.fn(() => ({ data: undefined })),
}));

import { usePlayerCheckTypeCatalog } from '@/checks/queries';
import { SelfCheckPanel } from './SelfCheckPanel';

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SelfCheckPanel sceneId={1} />
    </QueryClientProvider>
  );
}

test('the difficulty select lists the server words and submits their keys', () => {
  renderPanel();

  const options = within(screen.getByLabelText('Difficulty')).getAllByRole('option');
  expect(options.map((o) => o.textContent)).toEqual(['<Even>', '<Steep>']);
  expect(options.map((o) => (o as HTMLOptionElement).value)).toEqual(['normal', 'hard']);
});

test('the roll carries what it is about and the reverie from the Context (#5381)', async () => {
  vi.mocked(usePlayerCheckTypeCatalog).mockReturnValue({
    data: [{ id: 5, name: '<Nerve>', trait_summary: '' }],
  } as unknown as ReturnType<typeof usePlayerCheckTypeCatalog>);
  mutateAsync.mockResolvedValue({ success: true, message: '' });
  renderPanel();

  const context = screen.getByTestId('check-context');
  expect(context).toHaveAttribute('data-character-id', '42');
  fireEvent.click(context);
  fireEvent.change(screen.getByTestId('self-check-type-select'), { target: { value: '5' } });
  fireEvent.click(screen.getByTestId('self-check-submit'));

  await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(1));
  expect(mutateAsync.mock.calls[0][0]).toEqual({
    ref: { backend: 'registry', registry_key: 'scene_self_check' },
    kwargs: {
      check_type_ref: 5,
      difficulty: 'normal',
      tag_goal_id: 11,
      tag_quirk_id: 22,
      spend_reverie: true,
    },
  });
});

import { render, screen, within } from '@testing-library/react';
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

vi.mock('@/combat/queries', () => ({
  useDispatchPlayerAction: vi.fn(() => ({ mutateAsync: vi.fn(), isPending: false })),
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

import { SelfCheckPanel } from './SelfCheckPanel';

test('the difficulty select lists the server words and submits their keys', () => {
  render(<SelfCheckPanel sceneId={1} />);

  const options = within(screen.getByLabelText('Difficulty')).getAllByRole('option');
  expect(options.map((o) => o.textContent)).toEqual(['<Even>', '<Steep>']);
  expect(options.map((o) => (o as HTMLOptionElement).value)).toEqual(['normal', 'hard']);
});

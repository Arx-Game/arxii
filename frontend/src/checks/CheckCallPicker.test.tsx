import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import type { CheckCallPreview } from './types';

const WORDS = [
  { key: 'easy', word: '<Easy>', rank_gap: 3 },
  { key: 'normal', word: '<Normal>', rank_gap: 1 },
  { key: 'hard', word: '<Hard>', rank_gap: -1 },
  { key: 'daunting', word: '<Daunting>', rank_gap: -3 },
  { key: 'harrowing', word: '<Harrowing>', rank_gap: -5 },
  { key: 'trivial', word: '<Trivial>', rank_gap: 5 },
];

let preview: CheckCallPreview | undefined;

vi.mock('./queries', () => ({
  useDifficultyWords: vi.fn(() => ({ data: WORDS })),
  useCheckCallPreview: vi.fn(() => ({ data: preview })),
}));

import { CheckCallPicker } from './CheckCallPicker';

function renderPicker(onChange = vi.fn()) {
  render(
    <CheckCallPicker
      sceneId={3}
      checkTypeId={7}
      targetIds={[11, 12]}
      value="hard"
      onChange={onChange}
    />
  );
  return onChange;
}

beforeEach(() => {
  preview = {
    story_level: 3,
    rollers: [
      { sheet_id: 11, name: '<Mara>', level: 3, difficulty_word: '<Hard>', rank_gap: -1 },
      { sheet_id: 12, name: '<Corin>', level: 5, difficulty_word: '<Normal>', rank_gap: 1 },
    ],
  };
});

test('the six words come from the server and the chosen one is checked', () => {
  renderPicker();

  const group = screen.getByRole('radiogroup', { name: 'Difficulty' });
  expect(within(group).getAllByRole('radio')).toHaveLength(6);
  expect(within(group).getByRole('radio', { name: '<Hard>' })).toBeChecked();
});

test('choosing a word reports its key', async () => {
  const onChange = renderPicker();

  await userEvent.click(screen.getByRole('radio', { name: '<Daunting>' }));

  expect(onChange).toHaveBeenCalledWith('daunting');
});

test('each roller row shows that roller own word and gap', () => {
  renderPicker();

  const rows = screen.getAllByTestId('check-call-roller');
  expect(rows[0]).toHaveTextContent('<Mara> · level 3');
  expect(rows[0]).toHaveTextContent('<Hard>(−1)');
  expect(rows[1]).toHaveTextContent('<Corin> · level 5');
  expect(rows[1]).toHaveTextContent('<Normal>(+1)');
  expect(screen.getByText('Story level')).toBeInTheDocument();
});

test('the story level row is absent when each roller is measured from their own level', () => {
  preview = { ...preview!, story_level: null };
  renderPicker();

  expect(screen.queryByText('Story level')).not.toBeInTheDocument();
  expect(screen.getAllByTestId('check-call-roller')).toHaveLength(2);
});

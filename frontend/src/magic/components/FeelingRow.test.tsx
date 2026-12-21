/**
 * FeelingRow tests (#5614): a word that kindles says what and what a level costs, a word at its
 * cap leaves its reason and depth inputs off, and a plain word offers neither.
 */

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { feelingFields, NO_FEELING, type FeelingDraft } from '@/magic/feeling';
import type { MoodChoice } from '@/magic/types';
import { FeelingRow } from './FeelingRow';

vi.mock('@/magic/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/magic/api')>()),
  getMoodChoices: vi.fn(),
}));

import * as api from '@/magic/api';

const words: MoodChoice[] = [
  {
    id: 1,
    name: 'Seething',
    fatigue_category: 'mental',
    level_cost: 3,
    description: 'Anger held in and kept hot.',
    resonance_names: ['Fury', 'Spite'],
    carried: 1,
    cap: 3,
  },
  {
    id: 2,
    name: 'Quiet Fury',
    fatigue_category: 'mental',
    level_cost: 3,
    description: '',
    resonance_names: ['Fury'],
    carried: 3,
    cap: 3,
  },
  {
    id: 3,
    name: 'Content',
    fatigue_category: '',
    level_cost: 0,
    description: '',
    resonance_names: [],
    carried: 0,
    cap: 0,
  },
];

let latest: FeelingDraft = NO_FEELING;

function Harness() {
  const [value, setValue] = useState<FeelingDraft>(NO_FEELING);
  latest = value;
  return <FeelingRow characterSheetId={7} value={value} onChange={setValue} />;
}

async function chooseWord(user: ReturnType<typeof userEvent.setup>, id: string) {
  await user.click(await screen.findByTestId('feeling-toggle'));
  await user.selectOptions(screen.getByTestId('feeling-select'), id);
}

describe('FeelingRow', () => {
  beforeEach(() => {
    latest = NO_FEELING;
    vi.mocked(api.getMoodChoices).mockReset().mockResolvedValue(words);
  });

  it('says what a word kindles, what it is, how deep she is and what a level costs', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Harness />);
    await chooseWord(user, '1');

    expect(screen.getByTestId('feeling-kindles')).toHaveTextContent('Kindles Fury and Spite');
    expect(screen.getByTestId('feeling-help')).toHaveTextContent('Anger held in and kept hot.');
    expect(screen.getByTestId('feeling-depth')).toHaveTextContent('Depth 1/3');
    expect(screen.getByTestId('feeling-cost')).toHaveTextContent('Costs: 3 mental fatigue');

    await user.clear(screen.getByLabelText('Add'));
    await user.type(screen.getByLabelText('Add'), '2');
    expect(screen.getByTestId('feeling-depth')).toHaveTextContent('Depth 1/3');
    expect(screen.getByTestId('feeling-cost')).toHaveTextContent('Costs: 6 mental fatigue');
  });

  it('sends the word alone, and the reason and depth only with a reason', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Harness />);
    await chooseWord(user, '1');
    expect(feelingFields(latest)).toEqual({ mood_id: 1 });

    await user.type(screen.getByLabelText('Why'), 'He struck her');
    expect(feelingFields(latest)).toEqual({
      mood_id: 1,
      mood_reason: 'He struck her',
      mood_depth: 1,
    });
  });

  it('keeps the depth within what is left under the cap', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Harness />);
    await chooseWord(user, '1');

    await user.clear(screen.getByLabelText('Add'));
    await user.type(screen.getByLabelText('Add'), '9');
    expect(latest.depth).toBe(2);
  });

  it('turns off the reason and the depth at the cap', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Harness />);
    await chooseWord(user, '2');

    expect(screen.getByLabelText('Why')).toBeDisabled();
    expect(screen.getByLabelText('Add')).toBeDisabled();
    expect(screen.getByTestId('feeling-depth')).toHaveTextContent('Depth 3/3');
    expect(screen.queryByTestId('feeling-cost')).toBeNull();
  });

  it('offers a plain word no reason and no depth', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Harness />);
    await chooseWord(user, '3');

    expect(screen.queryByLabelText('Why')).toBeNull();
    expect(screen.queryByLabelText('Add')).toBeNull();
    expect(screen.queryByTestId('feeling-kindles')).toBeNull();
    expect(feelingFields(latest)).toEqual({ mood_id: 3 });
  });
});

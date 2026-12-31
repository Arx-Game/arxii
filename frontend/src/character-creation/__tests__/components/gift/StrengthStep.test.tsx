/**
 * StrengthStep (#5231): a feeling, a side and a balance. Each change writes one whole list that
 * obeys the server's rule, the aura is named for the balance, and a draft saved under the old
 * rule renders without error and shows only what the rule allows.
 */

import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { StrengthStep } from '../../../components/gift/StrengthStep';
import {
  mainAffinityOf,
  picksFromWeights,
  strengthPicksComplete,
  weightsFromPicks,
} from '../../../resonanceWeights';
import type { Affinity, Resonance, ResonanceWeightPick } from '../../../types';

function resonance(id: number, name: string, affinity: string, hex: string): Resonance {
  return {
    id,
    name,
    affinity: 1,
    affinity_name: affinity,
    description: `${name} describes itself.`,
    codex_entry_id: null,
    color_hex: hex,
  };
}

const resonances: Resonance[] = [
  resonance(1, 'Arderi', 'Primal', '#E0642A'),
  resonance(2, 'Sereni', 'Primal', '#7FB7D0'),
  resonance(3, 'Bene', 'Celestial', '#F6EFA0'),
  resonance(4, 'Misera', 'Celestial', '#F4D6E2'),
  resonance(5, 'Praedari', 'Abyssal', '#3A1D1D'),
  resonance(6, 'Dominari', 'Abyssal', '#26153A'),
];

let saved: ResonanceWeightPick[] = [];

function Harness({
  budget = 8,
  start = [],
  copy,
  affinities,
}: {
  budget?: number;
  start?: ResonanceWeightPick[];
  copy?: Record<string, string>;
  affinities?: Affinity[];
}) {
  const [weights, setWeights] = useState(start);
  return (
    <StrengthStep
      resonances={resonances}
      affinities={affinities}
      weights={weights}
      budget={budget}
      copy={copy}
      onChange={(next) => {
        saved = next;
        setWeights(next);
      }}
    />
  );
}

beforeEach(() => {
  saved = [];
});

describe('StrengthStep', () => {
  it('shows each affinity description with its cards, and nothing for a blank one', async () => {
    // Regression for #5293: staff write each affinity's description and no screen showed it.
    const affinities: Affinity[] = [
      { id: 1, name: 'Primal', description: 'What you feel.' },
      { id: 2, name: 'Celestial', description: 'What you give to others.' },
      { id: 3, name: 'Abyssal', description: '' },
    ];
    render(<Harness affinities={affinities} start={[{ resonance_id: 1, weight: 8 }]} />);
    expect(
      screen.getAllByTestId('strength-affinity-description').map((p) => p.textContent)
    ).toEqual(['What you feel.']);

    await userEvent.click(screen.getByRole('button', { name: 'Helping them' }));
    expect(
      screen.getAllByTestId('strength-affinity-description').map((p) => p.textContent)
    ).toEqual(['What you feel.', 'What you give to others.']);

    await userEvent.click(screen.getByRole('button', { name: 'Hurting them' }));
    expect(
      screen.getAllByTestId('strength-affinity-description').map((p) => p.textContent)
    ).toEqual(['What you feel.']);
  });

  it('asks one question at a time, each once the one before it is answered', async () => {
    render(<Harness affinities={[{ id: 1, name: 'Primal', description: 'What you feel.' }]} />);
    const others = 'Does what you do to other people give you strength';
    const outward = 'Which of these gives you strength';
    const balance = 'Which gives you more strength';
    const feeling = screen.getByText('Which feeling gives you strength');
    // The write-up comes first, so the question sits right above the cards that answer it.
    expect(feeling.previousElementSibling).toHaveTextContent('What you feel.');
    expect(feeling.nextElementSibling).toHaveTextContent('Arderi describes itself.');
    for (const later of [others, outward, balance]) {
      expect(screen.queryByText(later)).not.toBeInTheDocument();
    }
    expect(document.querySelector('.strength-plate')).toBeNull();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Arderi/ }));
    expect(screen.getByText(others)).toBeInTheDocument();
    expect(screen.getByText('All your strength comes from what you feel.')).toBeInTheDocument();
    expect(screen.queryByText(balance)).not.toBeInTheDocument();
    // Picking a feeling answers nothing about others.
    for (const name of ['Helping them', 'Hurting them', 'Neither']) {
      expect(screen.getByRole('button', { name, pressed: false })).toBeInTheDocument();
    }

    await userEvent.click(screen.getByRole('button', { name: 'Hurting them' }));
    expect(screen.getByText(outward)).toBeInTheDocument();
    // The aura waits for the pick: until then it would say the feeling is all of it.
    expect(document.querySelector('.strength-plate')).toBeNull();

    await userEvent.click(screen.getByRole('button', { name: /Dominari/ }));
    expect(screen.getByText(balance)).toBeInTheDocument();
    expect(screen.getByRole('slider')).toBeEnabled();
  });

  it('reads its words from the copy keys', () => {
    render(<Harness copy={{ gift_strength_heading: 'Your strength, in the words staff wrote' }} />);
    expect(screen.getByText('Your strength, in the words staff wrote')).toBeInTheDocument();
  });

  it('sends the feeling alone with every point, keeps it when a side is chosen, then the pick', async () => {
    render(<Harness />);
    await userEvent.click(screen.getByRole('button', { name: /Arderi/ }));
    expect(saved).toEqual([{ resonance_id: 1, weight: 8 }]);
    // Picking a feeling answers nothing about others.
    expect(screen.getByRole('button', { name: 'Neither', pressed: false })).toBeInTheDocument();

    saved = [];
    await userEvent.click(screen.getByRole('button', { name: 'Hurting them' }));
    // Choosing the side writes nothing and picks nothing.
    expect(saved).toEqual([]);
    expect(screen.getByRole('button', { name: 'Neither', pressed: false })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Praedari/, pressed: false })).toBeInTheDocument();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Praedari/ }));
    // The feeling gave up a share to her pick, in one write.
    expect(saved).toEqual([
      { resonance_id: 1, weight: 6 },
      { resonance_id: 5, weight: 2 },
    ]);
    expect(screen.getByRole('button', { name: /Praedari/, pressed: true })).toBeInTheDocument();
    expect(screen.getByRole('slider')).toBeEnabled();

    await userEvent.click(screen.getByRole('button', { name: /Dominari/ }));
    expect(saved).toEqual([
      { resonance_id: 1, weight: 6 },
      { resonance_id: 6, weight: 2 },
    ]);
  });

  it('clears a second pick from the other side when the side changes, and picks nothing new', async () => {
    render(
      <Harness
        start={[
          { resonance_id: 1, weight: 5 },
          { resonance_id: 5, weight: 3 },
        ]}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: 'Helping them' }));
    expect(saved).toEqual([{ resonance_id: 1, weight: 8 }]);
    expect(screen.queryByRole('button', { name: /Praedari/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Bene/, pressed: false })).toBeInTheDocument();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Bene/ }));
    expect(saved).toEqual([
      { resonance_id: 1, weight: 6 },
      { resonance_id: 3, weight: 2 },
    ]);
  });

  it('divides the points with the slider, the feeling first', () => {
    render(
      <Harness
        start={[
          { resonance_id: 1, weight: 6 },
          { resonance_id: 5, weight: 2 },
        ]}
      />
    );
    const slider = screen.getByRole('slider');
    expect(slider).toHaveAttribute('min', '1');
    expect(slider).toHaveAttribute('max', '7');
    fireEvent.change(slider, { target: { value: '6' } });
    expect(saved).toEqual([
      { resonance_id: 1, weight: 2 },
      { resonance_id: 5, weight: 6 },
    ]);
    expect(screen.getByText('Arderi 2')).toBeInTheDocument();
    expect(screen.getByText('Praedari 6')).toBeInTheDocument();
    expect(screen.getByText('Abyssal, with a Primal side')).toBeInTheDocument();
    expect(
      screen.getByText('Most of your strength comes from what you do to others.')
    ).toBeInTheDocument();
  });

  it('names the aura Primal on an even split', () => {
    render(
      <Harness
        start={[
          { resonance_id: 1, weight: 4 },
          { resonance_id: 3, weight: 4 },
        ]}
      />
    );
    expect(screen.getByText('Primal, with a Celestial side')).toBeInTheDocument();
    expect(screen.getByText('Most of your strength comes from what you feel.')).toBeInTheDocument();
  });

  it('sends the feeling alone for Neither, hides the second cards and the slider', async () => {
    render(
      <Harness
        start={[
          { resonance_id: 1, weight: 5 },
          { resonance_id: 3, weight: 3 },
        ]}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: 'Neither' }));
    expect(saved).toEqual([{ resonance_id: 1, weight: 8 }]);
    expect(screen.queryByRole('button', { name: /Bene/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
    expect(screen.getByText('Primal')).toBeInTheDocument();
    expect(screen.getByText('All your strength comes from what you feel.')).toBeInTheDocument();
  });

  it('shows nothing chosen for two Primal picks, or a Celestial and an Abyssal pick', () => {
    const { unmount } = render(
      <Harness
        start={[
          { resonance_id: 1, weight: 4 },
          { resonance_id: 2, weight: 4 },
        ]}
      />
    );
    expect(document.querySelectorAll('[aria-pressed="true"]')).toHaveLength(0);
    unmount();
    render(
      <Harness
        start={[
          { resonance_id: 3, weight: 4 },
          { resonance_id: 5, weight: 4 },
        ]}
      />
    );
    expect(document.querySelectorAll('[aria-pressed="true"]')).toHaveLength(0);
  });

  it('still shows a valid feeling-only list with every point as chosen', () => {
    render(<Harness start={[{ resonance_id: 1, weight: 8 }]} />);
    expect(screen.getByRole('button', { name: /Arderi/, pressed: true })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Neither', pressed: true })).toBeInTheDocument();
  });

  it('shows a valid second-pick-only list as chosen, with no aura name', () => {
    render(<Harness start={[{ resonance_id: 5, weight: 8 }]} />);
    expect(screen.getByRole('button', { name: 'Hurting them', pressed: true })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Praedari/, pressed: true })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Arderi/, pressed: false })).toBeInTheDocument();
    expect(document.querySelector('.strength-named')).toBeNull();
  });
});

describe('the picks helpers', () => {
  it('reads the picks, writes them back, and judges a list against the rule', () => {
    const list = [
      { resonance_id: 1, weight: 5 },
      { resonance_id: 3, weight: 3 },
    ];
    const picks = picksFromWeights(list, resonances, 8);
    expect(picks).toEqual({ primal: 1, lean: 'give', outward: 3, primalPoints: 5 });
    expect(weightsFromPicks(picks, 8)).toEqual(list);
    expect(mainAffinityOf(picks, 8)).toBe('Primal');
    expect(mainAffinityOf({ ...picks, primalPoints: 3 }, 8)).toBe('Celestial');
    expect(strengthPicksComplete(list, resonances, 8)).toBe(true);
    expect(strengthPicksComplete([{ resonance_id: 1, weight: 8 }], resonances, 8)).toBe(true);
    expect(strengthPicksComplete([], resonances, 8)).toBe(false);
    expect(strengthPicksComplete([{ resonance_id: 5, weight: 8 }], resonances, 8)).toBe(false);
    expect(picksFromWeights([{ resonance_id: 5, weight: 8 }], resonances, 8)).toMatchObject({
      primal: null,
      lean: 'take',
      outward: 5,
    });
    expect(picksFromWeights([{ resonance_id: 1, weight: 3 }], resonances, 8)).toEqual({
      primal: null,
      lean: null,
      outward: null,
      primalPoints: 8,
    });
  });
});

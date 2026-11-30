import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import {
  CompulsionBanner,
  CompulsionChosenLine,
  CompulsionMark,
  compulsionCost,
} from '../CompulsionBanner';

const COMPULSION = {
  condition_name: 'Berserk',
  wants_label: 'Attack an opponent',
  attack_target_name: 'Bandit Captain',
  check_name: 'Resist compulsion',
  wants: 'attack_opponent',
  forced_burn_bands: [],
  resonance_name: null,
  break_free_mode: 'none',
  break_free_check_name: null,
  break_free_difficulty: null,
  against: [
    { action_key: 'flee', label: 'Flee', difficulty: 36, forbidden: true, extra_difficulty: 5 },
    {
      action_key: 'technique_no_target',
      label: null,
      difficulty: 31,
      forbidden: false,
      extra_difficulty: 0,
    },
  ],
};

describe('CompulsionBanner', () => {
  it('says what compels and what going against it needs', () => {
    render(<CompulsionBanner compulsion={COMPULSION} />);
    const banner = screen.getByTestId('compulsion-banner');
    expect(banner).toHaveTextContent('Berserk compels: attack an opponent.');
    expect(banner).toHaveTextContent(
      'Attacking is free. Any other action needs a Resist compulsion check this round. ' +
        'If the check fails, you attack instead.'
    );
  });
});

describe('CompulsionBanner under a resonance nudge', () => {
  it('names the check and what each missed resist burns in', () => {
    render(
      <CompulsionBanner
        compulsion={{
          ...COMPULSION,
          condition_name: 'The Abyss wants to be used',
          wants: 'work_resonance',
          wants_label: 'Work a resonance into her magic',
          check_name: 'Resolve',
          forced_burn_bands: [
            { outcome_name: 'Failure', forced_burn_percent: 25 },
            { outcome_name: 'Critical Failure', forced_burn_percent: 100 },
          ],
        }}
      />
    );
    const banner = screen.getByTestId('compulsion-banner');
    expect(banner).toHaveTextContent(
      'The Abyss wants to be used compels: work a resonance into your magic.'
    );
    expect(screen.getByTestId('compulsion-forced-burn')).toHaveTextContent(
      'Each cast with a pulled thread needs a Resolve check. ' +
        'A missed resist burns part of your reach into the cast: ' +
        'Failure burns 25%, Critical Failure burns 100%.'
    );
    expect(banner).not.toHaveTextContent('Attacking is free');
  });
});

describe('CompulsionMark', () => {
  it('outlines an action against the compulsion and shows its difficulty', () => {
    render(
      <CompulsionMark compulsion={COMPULSION} actionKey="flee">
        <button type="button">Flee</button>
      </CompulsionMark>
    );
    expect(screen.getByTestId('compulsion-mark-flee')).toBeInTheDocument();
    expect(screen.getByTestId('compulsion-difficulty-flee')).toHaveTextContent(
      'Forbidden, difficulty 36'
    );
  });

  it('leaves an action the compulsion does not cost, or no compulsion, unmarked', () => {
    const { rerender } = render(
      <CompulsionMark compulsion={COMPULSION} actionKey="charge">
        <button type="button">Charge</button>
      </CompulsionMark>
    );
    expect(screen.queryByTestId('compulsion-mark-charge')).not.toBeInTheDocument();
    rerender(
      <CompulsionMark compulsion={null} actionKey="flee">
        <button type="button">Flee</button>
      </CompulsionMark>
    );
    expect(screen.queryByTestId('compulsion-mark-flee')).not.toBeInTheDocument();
    expect(compulsionCost(COMPULSION, 'technique_no_target')?.difficulty).toBe(31);
  });
});

describe('CompulsionChosenLine', () => {
  it('says what a forbidden action adds to the difficulty', () => {
    render(<CompulsionChosenLine compulsion={COMPULSION} actionKey="flee" />);
    expect(screen.getByTestId('compulsion-chosen-line')).toHaveTextContent(
      'Against Berserk. Berserk forbids Flee: Resist compulsion check, difficulty 36 ' +
        '(31 to resist, +5 because it is forbidden). ' +
        'If the check fails, you strike Bandit Captain with your simplest attack, as things stand.'
    );
  });

  it('gives the plain check for an action that is not forbidden', () => {
    render(<CompulsionChosenLine compulsion={COMPULSION} actionKey="technique_no_target" />);
    expect(screen.getByTestId('compulsion-chosen-line')).toHaveTextContent(
      'Against Berserk. Resist compulsion check, difficulty 31.'
    );
  });

  it('says you do not act when the rage has nobody to strike', () => {
    render(
      <CompulsionChosenLine
        compulsion={{ ...COMPULSION, attack_target_name: null }}
        actionKey="flee"
      />
    );
    expect(screen.getByTestId('compulsion-chosen-line')).toHaveTextContent(
      'If the check fails, you do not act, as things stand.'
    );
  });
});

describe('the chosen-action box', () => {
  it('is amber, apart from the red banner', () => {
    render(
      <>
        <CompulsionBanner compulsion={COMPULSION} />
        <CompulsionChosenLine compulsion={COMPULSION} actionKey="flee" />
      </>
    );
    expect(screen.getByTestId('compulsion-chosen-line')).toHaveClass(
      'border-amber-500/60',
      'bg-amber-50',
      'text-amber-900'
    );
    expect(screen.getByTestId('compulsion-banner')).toHaveClass('border-red-500/60');
  });
});

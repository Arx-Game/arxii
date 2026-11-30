import { render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { PullBurnInput, type PullBurnInputProps } from '../PullBurnInput';
import { burnRows, effectiveBurn, rowMaximum, type HeldResonance } from '../../../burn';
import type { BurnPartPreview, BurnPreview, CastPowerPreview, SafeAmount } from '../../../types';

const part = (overrides: Partial<BurnPartPreview>): BurnPartPreview => ({
  resonance_id: 1,
  resonance_name: 'Devotion',
  balance: 14,
  requested: 0,
  capped: 0,
  ceiling: 12,
  strain_units_per_point: '1',
  hasty_fall: false,
  off_affinity: false,
  corruption_affinity_name: null,
  ...overrides,
});

const DEVOTION = part({});
const CRUELTY = part({
  resonance_id: 2,
  resonance_name: 'Cruelty',
  balance: 9,
  off_affinity: true,
  corruption_affinity_name: 'Abyssal',
});

const BURN: BurnPreview = {
  ceiling: 12,
  capped: 10,
  available: true,
  ceiling_tier_name: 'Tier 2',
  parts: [DEVOTION, CRUELTY],
};

const HELD: HeldResonance[] = [
  { id: 1, name: 'Devotion', affinityName: 'Primal', balance: 14 },
  { id: 2, name: 'Cruelty', affinityName: 'Abyssal', balance: 9 },
];

const SAFE: SafeAmount = {
  thread_share_percent: 20,
  spare_control: 2,
  safe: 4,
  abyss_reached: 7,
  surplus: 3,
  waived: false,
};

const POWER: CastPowerPreview = {
  lines: [
    { kind: 'technique', label: 'Ember Lash', value: 18, detail: '', name: '' },
    { kind: 'kindled', label: 'Kindled Devotion', value: 6, detail: '', name: 'Devotion' },
    { kind: 'burn', label: 'Stoked Cruelty', value: 10, detail: '', name: 'Cruelty' },
    {
      kind: 'edge',
      label: 'Edge against a Primal target, Abyss part',
      value: 3,
      detail: '10 power x (25% edge x Villainy worth 120%) = 30%',
      name: 'Abyssal',
    },
  ],
  total: 45,
  primal_alone_total: 39,
  primal_alone_affinity_name: 'Primal',
  primal_alone_points: 10,
  surplus_waived: false,
  corruption_percent: 15,
  place_lines: [],
  place_stage: null,
  place_forces_abyss: false,
};

function props(overrides: Partial<PullBurnInputProps> = {}): PullBurnInputProps {
  return {
    preview: BURN,
    safe: SAFE,
    power: POWER,
    held: HELD,
    points: { 1: 3, 2: 7 },
    onChange: vi.fn(),
    ...overrides,
  };
}

describe('PullBurnInput', () => {
  it('renders nothing without burn numbers or power', () => {
    const { container } = render(<PullBurnInput {...props({ preview: null, power: null })} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows one row per resonance with something in balance, each with its own amount', () => {
    render(
      <PullBurnInput
        {...props({
          preview: { ...BURN, parts: [DEVOTION, part({ resonance_id: 3, balance: 0 })] },
        })}
      />
    );
    expect(screen.getByTestId('pull-burn-label-1')).toHaveTextContent('Devotion (Primal)');
    expect(screen.getByTestId('pull-burn-input-1')).toHaveValue(3);
    expect(screen.getByTestId('pull-burn-balance-1')).toHaveTextContent('of 14 in balance');
    expect(screen.queryByTestId('pull-burn-row-3')).not.toBeInTheDocument();
  });

  it('shows the shared ceiling at the tier the server names', () => {
    render(<PullBurnInput {...props()} />);
    expect(screen.getByTestId('pull-burn-ceiling')).toHaveTextContent(
      '10 of 12 at the Tier 2 ceiling'
    );
  });

  it('marks the safe amount and warns of the surplus only past safe', () => {
    const { rerender } = render(<PullBurnInput {...props()} />);
    expect(screen.queryByTestId('safe-abyss-number')).not.toBeInTheDocument();
    expect(screen.getByTestId('safe-abyss')).not.toHaveTextContent('Safe Abyss');
    expect(screen.queryByTestId('safe-abyss-parts')).not.toBeInTheDocument();
    expect(screen.getByTestId('safe-abyss-surplus')).toHaveTextContent(
      'Past the safe margin. This can cause mishaps and corruption.'
    );
    expect(screen.getByTestId('pull-burn-cells-2')).toHaveAttribute(
      'aria-label',
      'Cruelty stoked: 4 safe points and 3 past safe'
    );
    expect(screen.getByTestId('pull-burn-safe-tick-2')).toHaveTextContent('safe 4');
    rerender(
      <PullBurnInput
        {...props({ points: { 2: 4 }, safe: { ...SAFE, surplus: 0, abyss_reached: 4 } })}
      />
    );
    expect(screen.queryByTestId('safe-abyss-surplus')).not.toBeInTheDocument();
    expect(screen.queryByTestId('safe-abyss')).not.toBeInTheDocument();
  });

  it('says the surplus is waived in a fight nobody can die in', () => {
    render(<PullBurnInput {...props({ safe: { ...SAFE, surplus: 0, waived: true } })} />);
    expect(screen.queryByTestId('safe-abyss-surplus')).not.toBeInTheDocument();
    expect(screen.getByTestId('safe-abyss-waived')).toHaveTextContent(
      'Nobody can die in this fight. Going past the safe margin costs nothing more.'
    );
  });

  it('shows one past-safe box and no separate corruption box with a number or a Sineater', () => {
    render(<PullBurnInput {...props()} />);
    expect(screen.queryByTestId('pull-burn-corruption')).not.toBeInTheDocument();
    expect(screen.getByTestId('pull-burn')).not.toHaveTextContent('Sineater');
    expect(screen.getByTestId('pull-burn-check')).toHaveTextContent(
      'A strain roll decides how much of what you stoke takes hold.'
    );
  });

  it('lists the power lines and the total, with no comparison line', () => {
    render(<PullBurnInput {...props()} />);
    expect(screen.getByTestId('cast-power-line-technique')).toHaveTextContent('Ember Lash18');
    expect(screen.getByTestId('cast-power-line-burn')).toHaveTextContent('Stoked Cruelty+10');
    expect(screen.getByTestId('cast-power-detail')).toHaveTextContent(
      '25% edge x Villainy worth 120%'
    );
    expect(screen.getByTestId('cast-power-total')).toHaveTextContent('Power45');
    expect(screen.queryByTestId('cast-power-alone')).not.toBeInTheDocument();
    expect(screen.getByTestId('cast-power')).not.toHaveTextContent('alone');
  });

  it('warns of a hasty fall on the row that has one', () => {
    render(
      <PullBurnInput
        {...props({
          preview: { ...BURN, parts: [DEVOTION, { ...CRUELTY, hasty_fall: true }] },
        })}
      />
    );
    expect(screen.getByTestId('pull-burn-hasty')).toHaveTextContent(
      'Hasty fall. No rite, so it leaves extra Abyssal corruption.'
    );
  });

  it('reports a whole number clamped to what the balance and the shared ceiling leave', () => {
    const onChange = vi.fn();
    render(<PullBurnInput {...props({ onChange })} />);
    const input = screen.getByTestId('pull-burn-input-2');
    fireEvent.change(input, { target: { value: '4' } });
    expect(onChange).toHaveBeenLastCalledWith(2, 4);
    fireEvent.change(input, { target: { value: '50' } });
    expect(onChange).toHaveBeenLastCalledWith(2, 9);
    fireEvent.change(input, { target: { value: '-2' } });
    expect(onChange).toHaveBeenLastCalledWith(2, 0);
    fireEvent.change(screen.getByTestId('pull-burn-input-1'), { target: { value: '50' } });
    expect(onChange).toHaveBeenLastCalledWith(1, 5);
  });

  it('shows a part a Compulsion set as set by the Abyss and locks it', () => {
    render(<PullBurnInput {...props({ forcedResonanceIds: [2] })} />);
    expect(screen.getByTestId('pull-burn-forced-2')).toHaveTextContent('Set by the Abyss');
    expect(screen.getByTestId('pull-burn-input-2')).toBeDisabled();
    expect(screen.getByTestId('pull-burn-input-1')).not.toBeDisabled();
  });
});

describe('burn helpers', () => {
  it('holds each part to its balance and the whole to the one ceiling, in order', () => {
    expect(effectiveBurn(BURN, { 1: 20, 2: 9 })).toEqual([{ resonance_id: 1, points: 12 }]);
    expect(effectiveBurn(BURN, { 1: 3, 2: 20 })).toEqual([
      { resonance_id: 1, points: 3 },
      { resonance_id: 2, points: 9 },
    ]);
    expect(effectiveBurn({ ...BURN, available: false }, { 1: 3 })).toEqual([]);
    expect(effectiveBurn(null, { 1: 3 })).toEqual([]);
  });

  it('shows no rows when no strain check is designated', () => {
    expect(burnRows({ ...BURN, available: false }, HELD)).toEqual([]);
  });

  it('leaves a row the ceiling the other rows have not taken', () => {
    expect(rowMaximum(BURN, { 1: 3, 2: 7 }, 1)).toBe(5);
    expect(rowMaximum(BURN, { 1: 3, 2: 7 }, 2)).toBe(9);
  });
});

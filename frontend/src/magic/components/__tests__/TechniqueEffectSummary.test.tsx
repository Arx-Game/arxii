import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { TechniqueEffectSummary } from '../../types';
import { TechniqueEffectSummaryDisplay } from '../TechniqueEffectSummary';

const SUMMARY: TechniqueEffectSummary = {
  relationship: 'enemy',
  hostile: false,
  target_type: 'single',
  reach: 'same',
  reach_hops: 0,
  arena: 'physical',
  anima_cost: 0,
  applies: [],
  removes: [],
  damage: [],
  treatments: [],
  grants: [{ name: 'ranged_attack', description: '', base_value: 1 }],
  summary: 'Cast on an enemy.',
  is_underspecified: false,
};

describe('TechniqueEffectSummaryDisplay', () => {
  /** Regression for the capability chip that showed players "Ranged_attack". */
  it('names a granted capability in words', () => {
    render(<TechniqueEffectSummaryDisplay summary={SUMMARY} />);

    expect(screen.getByText('Ranged attack')).toBeInTheDocument();
    expect(screen.queryByText(/_/)).not.toBeInTheDocument();
  });
});

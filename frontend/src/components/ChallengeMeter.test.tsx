import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ChallengeMeter } from './ChallengeMeter';

const example = {
  label: 'Grip',
  low: -5,
  high: 5,
  value: 0,
  lower_label: 'Free',
  upper_label: 'Pinned',
  two_way: true,
};

describe('ChallengeMeter', () => {
  it('explains signed ranges and both outcomes', () => {
    render(<ChallengeMeter meter={example} testId="bar" />);
    const bar = screen.getByRole('meter', { name: 'Grip' });
    expect(bar).toHaveAttribute('aria-valuetext', 'Free · 0 · Pinned');
    expect(screen.getByTestId('bar')).toHaveStyle({ width: '50%' });
  });
  it('keeps the signed value readable below zero and never draws negative widths', () => {
    render(<ChallengeMeter meter={{ ...example, low: 0, value: -3 }} testId="bar" />);
    expect(screen.getByTestId('bar')).toHaveStyle({ width: '0%' });
    expect(screen.getByText('-3 / 5')).toBeInTheDocument();
  });
});

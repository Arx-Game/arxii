import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { ChargeBlock } from '@/hooks/types';
import { ChargePanel } from './ChargePanel';

const dread = {
  resonance_id: 7,
  resonance_name: 'Dread',
  affinity_name: 'Abyssal',
  step_name: 'Heavy',
};

describe('ChargePanel', () => {
  it('shows a band word for each resonance the viewer senses', () => {
    const charge: ChargeBlock = { sensed: [dread], line: 'You sense Dread here: Heavy.' };
    render(<ChargePanel charge={charge} />);

    const panel = within(screen.getByTestId('charge-panel'));
    expect(panel.getByText('You sense')).toBeInTheDocument();
    expect(panel.getByText('Dread: Heavy')).toBeInTheDocument();
    expect(panel.queryByText(/until you leave/)).not.toBeInTheDocument();
  });

  it('says a sighted row lasts only while she stays', () => {
    render(<ChargePanel charge={{ sensed: [{ ...dread, from_sighting: true }], line: '' }} />);

    expect(screen.getByText('You see this until you leave the place.')).toBeInTheDocument();
  });

  it('draws nothing, not even a heading, when she senses nothing', () => {
    render(<ChargePanel charge={{ sensed: [], line: '' }} />);

    expect(screen.queryByTestId('charge-panel')).not.toBeInTheDocument();
    expect(screen.queryByText('You sense')).not.toBeInTheDocument();
  });
});

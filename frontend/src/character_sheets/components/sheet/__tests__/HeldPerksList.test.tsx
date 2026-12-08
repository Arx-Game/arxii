/**
 * HeldPerksList (#4458): held perks grouped by thread, read-only, and nothing at all when no
 * thread holds one. The magic API module is mocked with HeldThreadPerksSerializer's shape.
 */

import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import type { HeldThreadPerks, OwnedThreadPerk } from '@/magic/types';
import { HeldPerksList } from '../HeldPerksList';

vi.mock('@/magic/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/magic/api')>()),
  getHeldPerks: vi.fn(),
}));

import * as api from '@/magic/api';

const perk = (overrides: Partial<OwnedThreadPerk> = {}): OwnedThreadPerk => ({
  holding_id: 1,
  perk_id: 5,
  staff_name: 'Small Stamina Perk',
  staff_description: 'What it usually looks like.',
  description_guidance: '',
  custom_name: '',
  custom_description: '',
  staff_look_text: '',
  staff_sight_text: '',
  custom_look_text: '',
  custom_sight_text: '',
  inherited_look_text: '',
  inherited_sight_text: '',
  shown_persona_ids: [],
  display_name: 'Small Stamina Perk',
  display_description: 'What it usually looks like.',
  resonance: null,
  affinity: null,
  effects: [],
  points_spent: 1,
  active: true,
  inactive_reason: '',
  requires_name: '',
  ...overrides,
});

const group = (overrides: Partial<HeldThreadPerks>): HeldThreadPerks => ({
  thread_id: 1,
  thread_name: 'Stamina',
  target_kind: 'TRAIT',
  owned: [],
  ...overrides,
});

beforeEach(() => {
  vi.clearAllMocks();
});

describe('HeldPerksList', () => {
  it('groups held perks under their thread with the staff name, custom name and resonance', async () => {
    vi.mocked(api.getHeldPerks).mockResolvedValue([
      group({
        owned: [
          perk({
            holding_id: 1,
            custom_name: 'Ember Marrow',
            display_name: 'Ember Marrow',
            resonance: { id: 2, name: 'Wildfire' },
            effects: ['<check type> checks +2'],
          }),
          perk({ holding_id: 2, staff_name: 'Second Perk', active: false }),
        ],
      }),
      group({
        thread_id: 2,
        thread_name: 'Quicksilver',
        owned: [perk({ holding_id: 3, staff_name: 'Technique Perk' })],
      }),
    ]);
    renderWithProviders(<HeldPerksList sheetId={100} />);

    const stamina = await screen.findByTestId('held-perks-thread-1');
    expect(api.getHeldPerks).toHaveBeenCalledWith(100);
    expect(stamina).toHaveTextContent('Stamina');
    expect(stamina).toHaveTextContent('Ember Marrow');
    expect(stamina).toHaveTextContent('Small Stamina Perk');
    expect(stamina).toHaveTextContent('Wildfire');
    expect(stamina).toHaveTextContent('<check type> checks +2');
    expect(stamina).toHaveTextContent('Second Perk');
    expect(stamina).toHaveTextContent('Inactive');
    const quicksilver = screen.getByTestId('held-perks-thread-2');
    expect(quicksilver).toHaveTextContent('Technique Perk');
    expect(quicksilver).not.toHaveTextContent('Ember Marrow');
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('titles an upgrade with the text she wrote for the perk under it and shows that text', async () => {
    vi.mocked(api.getHeldPerks).mockResolvedValue([
      group({
        owned: [
          perk({
            staff_name: 'Better Small Perk',
            display_name: 'Ember Marrow',
            display_description: 'She wrote this for the perk under it.',
          }),
        ],
      }),
    ]);
    renderWithProviders(<HeldPerksList sheetId={100} />);
    const row = await screen.findByTestId('held-perk');
    expect(row).toHaveTextContent('Ember Marrow');
    expect(row).toHaveTextContent('Better Small Perk');
    expect(row).toHaveTextContent('She wrote this for the perk under it.');
  });

  it('renders nothing when no thread holds a perk', async () => {
    vi.mocked(api.getHeldPerks).mockResolvedValue([group({ owned: [] })]);
    const { container } = renderWithProviders(<HeldPerksList sheetId={100} />);
    await vi.waitFor(() => expect(api.getHeldPerks).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});

/**
 * TraditionPicker: a list of one arrives open (#5204).
 *
 * Owner ruling 2026-11-18: "A list of one arrives open with its description and takes one
 * click. Nothing is chosen for the player."
 */

import { screen } from '@testing-library/react';
import { vi } from 'vitest';
import { TraditionPicker } from '../../components/TraditionPicker';
import type { Tradition } from '../../types';
import {
  mockCGExplanations,
  mockDraftWithArea,
  mockSelfTaughtTradition,
  mockTradition,
} from '../fixtures';
import { renderWithCharacterCreationProviders } from '../testUtils';

const mutate = vi.fn();
let offered: Tradition[] = [];
vi.mock('../../queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../queries')>()),
  useTraditions: () => ({ data: offered, isLoading: false, error: null }),
  useSelectTradition: () => ({ mutate, isPending: false }),
  useTraditionPerspectives: () => ({ data: [] }),
  useCGExplanations: () => ({ data: mockCGExplanations }),
}));

function openAndChosen() {
  const view = renderWithCharacterCreationProviders(
    <TraditionPicker draft={mockDraftWithArea} beginningId={1} />
  );
  const list = screen.getByRole('list', { name: 'Traditions' });
  const found = {
    open: list.querySelectorAll('details[open]').length,
    chosen: list.querySelectorAll('li.chosen').length,
  };
  view.unmount();
  return found;
}

describe('TraditionPicker', () => {
  it('opens the one tradition and chooses nothing; two traditions stay closed', () => {
    offered = [mockTradition, mockSelfTaughtTradition];
    expect(openAndChosen()).toEqual({ open: 0, chosen: 0 });

    offered = [mockTradition];
    expect(openAndChosen()).toEqual({ open: 1, chosen: 0 });
    expect(mutate).not.toHaveBeenCalled();
  });
});

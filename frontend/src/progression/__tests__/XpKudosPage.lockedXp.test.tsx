/**
 * The experience card counts what is locked to the character being played (#5828).
 */

import { screen } from '@testing-library/react';
import { vi } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { XpKudosPage } from '../XpKudosPage';
import * as progressionQueries from '../queries';

vi.mock('../queries', () => ({
  useAccountProgressionQuery: vi.fn(),
  useClaimKudosMutation: vi.fn(),
  useCharacterXpLedgerQuery: vi.fn(),
}));
vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => ({ entryId: 1, name: 'Ysmay', entry: { character_id: 42 } }),
}));
vi.mock('@/magic/queries', () => ({ usePendingAlterations: () => ({ data: undefined }) }));
vi.mock('../components/NominationsPanel', () => ({ NominationsPanel: () => null }));
vi.mock('../components/RandomScenePanel', () => ({ RandomScenePanel: () => null }));
vi.mock('@/goals/components/GoalsPanel', () => ({ GoalsPanel: () => null }));

describe('XpKudosPage — experience locked to the character (#5828)', () => {
  it('adds it to what is available and says how much it is', () => {
    vi.mocked(progressionQueries.useAccountProgressionQuery).mockReturnValue({
      data: {
        xp: { total_earned: 10, total_spent: 0, current_available: 10 },
        kudos: { total_earned: 0, total_claimed: 0, current_available: 0 },
        xp_transactions: [],
        kudos_transactions: [],
        claim_categories: [],
      },
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof progressionQueries.useAccountProgressionQuery>);
    vi.mocked(progressionQueries.useCharacterXpLedgerQuery).mockReturnValue({
      data: { earned: 0, spent: 0, locked: 20 },
    } as unknown as ReturnType<typeof progressionQueries.useCharacterXpLedgerQuery>);

    renderWithProviders(<XpKudosPage />);

    expect(screen.getByText('30')).toBeInTheDocument();
    expect(screen.getByText('Locked from creation: 20')).toBeInTheDocument();
    expect(progressionQueries.useCharacterXpLedgerQuery).toHaveBeenCalledWith(42);
  });
});

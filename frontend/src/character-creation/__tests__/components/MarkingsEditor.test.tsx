/**
 * MarkingsEditor (#2985, #5241, #5283).
 *
 * Removing a marking is not only a change to the markings list. The server removes the
 * striking features on that marking in the same request, and their points with them, so
 * the draft's rows, its totals and its CG points all change. The page has to ask for
 * those again; left with the old draft it would keep counting the removed marking's
 * point.
 */

import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { MarkingsEditor } from '../../components/MarkingsEditor';
import { distinctionKeys } from '@/hooks/useDistinctions';
import { characterCreationKeys } from '../../queries';
import { createMockDraft } from '../fixtures';
import { createTestQueryClient, renderWithCharacterCreationProviders } from '../testUtils';

const deleteDraftMarking = vi.fn();

vi.mock('../../api', () => ({
  listDraftMarkings: vi.fn(async () => [
    { id: 12, body_region: 'face', kind: 'scar', name: 'Seam', description: 'An old cut.' },
  ]),
  createDraftMarking: vi.fn(),
  deleteDraftMarking: (id: number) => deleteDraftMarking(id),
}));
vi.mock('../../queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../queries')>()),
  useDraftOffers: () => ({ data: { offers: [], terms: [], glimpse_cards: [] }, isLoading: false }),
}));
vi.mock('@/hooks/useDistinctions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/hooks/useDistinctions')>()),
  useDraftDistinctions: () => ({ data: [] }),
  useSyncDistinctions: () => ({ mutate: vi.fn(), pendingEntries: null }),
}));

describe('MarkingsEditor', () => {
  beforeEach(() => {
    deleteDraftMarking.mockReset();
    deleteDraftMarking.mockResolvedValue(undefined);
  });

  it('asks again for the draft and the points when a marking is removed', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({ id: 7 });
    const queryClient = createTestQueryClient();
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');
    renderWithCharacterCreationProviders(<MarkingsEditor draft={draft} />, { queryClient });

    await user.click(await screen.findByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(deleteDraftMarking).toHaveBeenCalledWith(12));

    const asked = () => invalidate.mock.calls.map(([filters]) => filters?.queryKey);
    // The marking's striking features go with it on the server (#5283), so the draft's
    // rows and its points are asked for again. The picks are not: no pick names a marking.
    await waitFor(() => expect(asked()).toContainEqual(characterCreationKeys.draft()));
    expect(asked()).toContainEqual(characterCreationKeys.draftCGPoints(7));
    expect(asked()).not.toContainEqual(distinctionKeys.draftDistinctions(7));
  });

  // Regression for #6265.
  it('opens a half-written marking again after the player looks at another stage', async () => {
    const user = userEvent.setup();
    const draft = createMockDraft({ id: 7 });
    const first = renderWithCharacterCreationProviders(<MarkingsEditor draft={draft} />);
    await user.click(screen.getByRole('button', { name: 'Add marking' }));
    await user.type(screen.getByLabelText('Description'), 'A burn');
    first.unmount();

    const second = renderWithCharacterCreationProviders(<MarkingsEditor draft={draft} />);
    expect(screen.getByLabelText('Description')).toHaveValue('A burn');
    await user.click(screen.getByRole('button', { name: 'Close the new marking' }));
    second.unmount();
    renderWithCharacterCreationProviders(<MarkingsEditor draft={draft} />);
    expect(screen.getByRole('button', { name: 'Add marking' })).toBeInTheDocument();
  });
});

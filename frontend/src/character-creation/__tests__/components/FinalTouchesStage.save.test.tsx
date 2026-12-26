/**
 * Final Touches saves what is on the page when a field is left (#5381, live pass).
 *
 * The page runs the stage's one save whenever a field loses focus (`handleFieldBlur` in
 * `CharacterCreationPage`), one at a time. These tests run the real stage with the real
 * `useUpdateDraft` and a mocked PATCH, and a harness that serialises the stage's save the
 * way the page's `runStageSave` does. The PATCH is held open so an edit can be made
 * while an earlier save is in flight, as it is on a live server.
 */

import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useQuery } from '@tanstack/react-query';
import { useCallback, useRef } from 'react';
import { Toaster } from 'sonner';
import { vi } from 'vitest';
import { ApiError } from '@/lib/errors';
import { FinalTouchesStage } from '../../components/FinalTouchesStage';
import { characterCreationKeys } from '../../queries';
import type { BeforeLeave, CharacterDraft, CharacterDraftUpdate } from '../../types';
import { createMockDraft, mockCGExplanations } from '../fixtures';
import { renderWithCharacterCreationProviders } from '../testUtils';

const updateDraftApi =
  vi.fn<(draftId: number, data: CharacterDraftUpdate) => Promise<CharacterDraft>>();

vi.mock('../../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api')>()),
  updateDraft: (draftId: number, data: CharacterDraftUpdate) => updateDraftApi(draftId, data),
}));
vi.mock('../../queries', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../queries')>()),
  useCGExplanations: () => ({ data: mockCGExplanations }),
  useDraftOffers: () => ({
    data: { offers: [], terms: [], glimpse_cards: [] },
    isLoading: false,
  }),
}));
vi.mock('@/hooks/useDistinctions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/hooks/useDistinctions')>()),
  useDraftDistinctions: () => ({ data: [] }),
  useSyncDistinctions: () => ({ mutate: vi.fn() }),
  usePendingSync: () => null,
}));

const PRIVATE = {
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
} as const;

/** A PATCH the test settles by hand, so a save can be in flight while the player types. */
interface HeldSave {
  data: CharacterDraftUpdate;
  settle: () => void;
}
const held: HeldSave[] = [];

/** The draft as the server holds it, updated by each PATCH that settles. */
let serverDraft: CharacterDraft;

function goalPoints(data: CharacterDraftUpdate | CharacterDraft): number[] {
  return (data.draft_data?.goals ?? []).map((goal) => goal.points);
}

/**
 * The page's side of the contract: the stage registers one save, and a field losing focus
 * runs it, one at a time (`runStageSave`).
 */
function PageHarness() {
  const { data: draft } = useQuery({
    queryKey: characterCreationKeys.draft(),
    queryFn: () => Promise.resolve(serverDraft),
    initialData: serverDraft,
    staleTime: Infinity,
  });
  const saveRef = useRef<BeforeLeave | null>(null);
  const savingRef = useRef<Promise<boolean> | null>(null);
  const runStageSave = useCallback(async () => {
    if (savingRef.current) await savingRef.current;
    const save = saveRef.current;
    if (!save) return true;
    const pending = save({ quiet: true });
    savingRef.current = pending;
    try {
      return await pending;
    } finally {
      if (savingRef.current === pending) savingRef.current = null;
    }
  }, []);
  const register = useCallback((check: BeforeLeave) => {
    saveRef.current = check;
    return () => {
      saveRef.current = null;
    };
  }, []);
  return (
    <div
      onBlur={(event) => {
        if (event.target.matches('input, textarea, select')) void runStageSave();
      }}
    >
      <FinalTouchesStage draft={draft} onRegisterBeforeLeave={register} />
    </div>
  );
}

/** Type a number into a goal's points box and leave the box with Tab. */
async function typePoints(user: ReturnType<typeof userEvent.setup>, index: number, value: string) {
  const box = screen.getAllByLabelText('Points')[index];
  await user.clear(box);
  await user.type(box, value);
  await user.tab();
}

describe('FinalTouchesStage saves every edit when a field is left (#5381)', () => {
  beforeEach(() => {
    held.length = 0;
    serverDraft = createMockDraft({
      goal_points: { total: 60, limit: 30 },
      draft_data: {
        goals: [
          { title: 'Rule the docks', description: '', points: 30, ...PRIVATE },
          { title: 'Keep Tessaline', description: '', points: 15, ...PRIVATE },
        ],
      },
    });
    updateDraftApi.mockImplementation(
      (_draftId, data) =>
        new Promise<CharacterDraft>((resolve) => {
          held.push({
            data,
            settle: () => {
              serverDraft = {
                ...serverDraft,
                draft_data: { ...serverDraft.draft_data, ...(data.draft_data ?? {}) },
              };
              resolve(serverDraft);
            },
          });
        })
    );
  });
  afterEach(() => updateDraftApi.mockReset());

  // Regression for a refused save told twice: on the page and in a toast.
  it("says the server's refusal once, and still says that a cut line lost the save", async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const user = userEvent.setup();
    const refusal = 'Total goal points exceed the maximum of 30.';
    updateDraftApi.mockRejectedValueOnce(
      new ApiError(refusal, { status: 400, fieldErrors: { draft_data: [refusal] } })
    );
    renderWithCharacterCreationProviders(
      <>
        <PageHarness />
        <Toaster />
      </>
    );
    await typePoints(user, 0, '20');
    expect(await screen.findByRole('alert')).toHaveTextContent(refusal);
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(screen.getAllByText(refusal)).toHaveLength(1);

    updateDraftApi.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    await typePoints(user, 0, '25');
    expect(await screen.findByText('That did not save. Try again.')).toBeInTheDocument();
    vi.mocked(console.error).mockRestore();
  });

  it('sends the value just typed, and the last edit, though a save is in flight', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(<PageHarness />);

    // First goal to 20: the save sends 20, and stays in flight.
    await typePoints(user, 0, '20');
    await waitFor(() => expect(held).toHaveLength(1));
    expect(goalPoints(held[0].data)).toEqual([20, 15]);

    // Second goal to 25 while that save is still in flight.
    await typePoints(user, 1, '25');
    held[0].settle();
    // The edit made during the first save is sent by the save its blur asked for.
    await waitFor(() => expect(held).toHaveLength(2));
    expect(goalPoints(held[1].data)).toEqual([20, 25]);
    held[1].settle();

    // Second goal to 30, first goal to 30, one after the other with a save in flight.
    await typePoints(user, 1, '30');
    await waitFor(() => expect(held).toHaveLength(3));
    expect(goalPoints(held[2].data)).toEqual([20, 30]);
    await typePoints(user, 0, '30');
    held[2].settle();
    await waitFor(() => expect(held).toHaveLength(4));
    expect(goalPoints(held[3].data)).toEqual([30, 30]);
    held[3].settle();

    // What the server holds is what the page shows.
    await waitFor(() => expect(goalPoints(serverDraft)).toEqual([30, 30]));
    expect(
      screen.getAllByLabelText('Points').map((box) => (box as HTMLInputElement).value)
    ).toEqual(['30', '30']);
  });

  it('does not send the same values twice', async () => {
    const user = userEvent.setup();
    renderWithCharacterCreationProviders(<PageHarness />);
    await typePoints(user, 0, '20');
    await waitFor(() => expect(held).toHaveLength(1));
    held[0].settle();
    // Leaving a field that changed nothing sends nothing.
    await user.click(screen.getAllByLabelText('Points')[1]);
    await user.tab();
    expect(held).toHaveLength(1);
  });
});

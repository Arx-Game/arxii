/**
 * useCastPullSelection — unit tests
 *
 * Mocks ``useThreads`` and ``useCharacterResonances`` from ``@/magic/queries``
 * to avoid network/query-client overhead. Uses ``renderHook`` + ``act`` from
 * @testing-library/react, mirroring the style in useThreading.test.ts and
 * src/magic/__tests__/queries.test.tsx.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { createElement } from 'react';
import { useCastPullSelection } from '../useCastPullSelection';

// ---------------------------------------------------------------------------
// Mock @/magic/queries so no real network calls are made.
// ---------------------------------------------------------------------------

vi.mock('@/magic/queries', () => ({
  useThreads: vi.fn(),
  useCharacterResonances: vi.fn(),
  usePullBurnPreview: vi.fn(),
}));

import { useThreads, useCharacterResonances, usePullBurnPreview } from '@/magic/queries';
import { makePullPreview } from '@/test/utils/threadFixtures';

const mockUseThreads = vi.mocked(useThreads);
const mockUseCharacterResonances = vi.mocked(useCharacterResonances);
const mockUsePullBurnPreview = vi.mocked(usePullBurnPreview);

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function createWrapper() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children);
  };
}

/**
 * Three test threads:
 *   id=1 → resonance 10
 *   id=2 → resonance 10  (same resonance as thread 1)
 *   id=3 → resonance 20  (different resonance)
 */
const THREAD_1 = { id: 1, resonance: 10, resonance_name: 'Dawnlight', name: 'Alpha' };
const THREAD_2 = { id: 2, resonance: 10, resonance_name: 'Dawnlight', name: 'Beta' };
const THREAD_3 = { id: 3, resonance: 20, resonance_name: 'Gloam', name: 'Gamma' };

function setupThreads(threads = [THREAD_1, THREAD_2, THREAD_3]) {
  mockUseThreads.mockReturnValue({
    data: { results: threads },
    isLoading: false,
  } as ReturnType<typeof useThreads>);
}

function setupResonances(
  resonances: Array<{
    resonance: number;
    balance: number;
    resonance_name?: string;
    resonance_detail?: { affinity_name: string };
  }> = [
    { resonance: 10, balance: 5 },
    { resonance: 20, balance: 3 },
  ]
) {
  // Each row carries the name and affinity the real serializer sends.
  const rows = resonances.map((r) => ({
    resonance_name: `Resonance ${r.resonance}`,
    resonance_detail: { affinity_name: 'Primal' },
    ...r,
  }));
  mockUseCharacterResonances.mockReturnValue({
    data: rows,
    isLoading: false,
  } as ReturnType<typeof useCharacterResonances>);
}

const baseParams = {
  selectedTechnique: {
    id: 42,
    name: 'Flamecall',
    anima_cost: 1,
    tier: 1,
    intensity: 1,
    control: 1,
    hostile: false,
  } as Parameters<typeof useCastPullSelection>[0]['selectedTechnique'],
  characterId: 7,
  castTargetPersonaId: null,
  sceneId: '99',
  castOpen: true,
};

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

beforeEach(() => {
  vi.clearAllMocks();
  setupThreads();
  setupResonances();
  mockUsePullBurnPreview.mockReturnValue({ data: undefined } as ReturnType<
    typeof usePullBurnPreview
  >);
});

describe('useCastPullSelection', () => {
  // Regression for #6072.
  it("asks for the caster's threads, not the whole account's", () => {
    renderHook(() => useCastPullSelection(baseParams), { wrapper: createWrapper() });
    expect(mockUseThreads).toHaveBeenCalledWith({ enabled: true, characterSheetId: 7 });
  });

  // -------------------------------------------------------------------------
  // Case 1: grouping revert + notice
  // -------------------------------------------------------------------------
  describe('handlePullsChange — one tier, any resonances (#5066)', () => {
    it('keeps threads of different resonances at the same tier together', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });

      act(() => result.current.handlePullsChange({ 1: 2, 2: 0, 3: 0 }));
      // Thread 3 is of another resonance (20) at the same tier: no conflict.
      act(() => result.current.handlePullsChange({ 1: 2, 2: 0, 3: 2 }));
      expect(result.current.selectedPulls).toEqual({ 1: 2, 2: 0, 3: 2 });
      expect(result.current.pullNotice).toBeNull();
    });

    it('reverts pulls at a different tier', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });

      act(() => result.current.handlePullsChange({ 1: 2, 2: 0, 3: 0 }));
      // Thread 3 newly raised at tier 3; thread 1 disagrees on tier and is reverted.
      act(() => result.current.handlePullsChange({ 1: 2, 2: 0, 3: 3 }));
      expect(result.current.selectedPulls).toEqual({ 1: 0, 2: 0, 3: 3 });
      expect(result.current.pullNotice).toMatch(/single tier/i);
    });

    it('clears pullNotice when all paid pulls are deselected', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });

      act(() => result.current.handlePullsChange({ 1: 2, 2: 0, 3: 0 }));
      act(() => result.current.handlePullsChange({ 1: 2, 2: 3, 3: 0 }));
      expect(result.current.pullNotice).not.toBeNull();

      act(() => result.current.handlePullsChange({ 1: 0, 2: 0, 3: 0 }));
      expect(result.current.pullNotice).toBeNull();
    });
  });

  // -------------------------------------------------------------------------
  // Case 2: unresolved resonance passes through unconstrained
  // -------------------------------------------------------------------------
  describe('handlePullsChange — unresolved thread resonance', () => {
    it('passes through unconstrained when the changed thread is not in the cache', () => {
      // Only threads 1 and 2 in cache — thread 99 is unknown
      setupThreads([THREAD_1, THREAD_2]);
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });

      // Thread 1 at tier 2 first
      act(() => result.current.handlePullsChange({ 1: 2 }));
      // Thread 99 not in cache — pass through without reverting thread 1
      act(() => result.current.handlePullsChange({ 1: 2, 99: 2 }));
      expect(result.current.selectedPulls).toEqual({ 1: 2, 99: 2 });
    });
  });

  // -------------------------------------------------------------------------
  // Case 3: buildPullPayload — paid / none
  // -------------------------------------------------------------------------
  describe('buildPullPayload', () => {
    it('returns { pull } with correct fields for paid pulls sharing a group', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });

      act(() => result.current.handlePullsChange({ 1: 2, 2: 2, 3: 0 }));
      const payload = result.current.buildPullPayload();
      expect(payload).toEqual({
        pull: {
          tier: 2,
          thread_ids: [1, 2],
        },
      });
    });

    it('returns {} when no paid pulls are selected', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });

      // Leave all at tier 0
      const payload = result.current.buildPullPayload();
      expect(payload).toEqual({});
    });

    // -----------------------------------------------------------------------
    // Case 4: buildPullPayload error when thread not in cache
    // -----------------------------------------------------------------------
    it('returns { error } when the first paid thread is not in the resolved cache', () => {
      // Empty thread cache
      setupThreads([]);
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });

      // Manually set selectedPulls via handlePullsChange on a thread not in cache
      // Since thread 99 is not in cache, the changed-thread resonance is undefined
      // and the selection passes through unconstrained.
      act(() => result.current.handlePullsChange({ 99: 1 }));
      expect(result.current.selectedPulls).toEqual({ 99: 1 });

      const payload = result.current.buildPullPayload();
      expect('error' in payload).toBe(true);
      expect((payload as { error: string }).error).toMatch(/still loading/i);
    });
  });

  // -------------------------------------------------------------------------
  // Case 5: balanceByResonanceId mapping
  // -------------------------------------------------------------------------
  describe('balanceByResonanceId', () => {
    it('maps resonance id to balance from useCharacterResonances', () => {
      setupResonances([
        { resonance: 10, balance: 7 },
        { resonance: 20, balance: 2 },
      ]);
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      expect(result.current.balanceByResonanceId).toEqual({ 10: 7, 20: 2 });
    });

    it('returns {} when resonances data is not yet available', () => {
      mockUseCharacterResonances.mockReturnValue({
        data: undefined,
        isLoading: true,
      } as ReturnType<typeof useCharacterResonances>);
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      expect(result.current.balanceByResonanceId).toEqual({});
    });
  });

  // -------------------------------------------------------------------------
  // Case 6: pullsContext gating
  // -------------------------------------------------------------------------
  describe('pullsContext', () => {
    it('is null when castOpen is false', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(
        () => useCastPullSelection({ ...baseParams, castOpen: false }),
        { wrapper }
      );
      expect(result.current.pullsContext).toBeNull();
    });

    it('is null when selectedTechnique is null', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(
        () => useCastPullSelection({ ...baseParams, selectedTechnique: null }),
        { wrapper }
      );
      expect(result.current.pullsContext).toBeNull();
    });

    it('is null when characterId is null', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(
        () => useCastPullSelection({ ...baseParams, characterId: null }),
        { wrapper }
      );
      expect(result.current.pullsContext).toBeNull();
    });

    it('is populated when castOpen && selectedTechnique && characterId !== null', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      expect(result.current.pullsContext).toEqual({
        technique_id: 42,
        target_persona_id: null,
        scene_id: 99,
      });
    });
  });

  // -------------------------------------------------------------------------
  // reset()
  // -------------------------------------------------------------------------
  describe('reset', () => {
    it('clears selectedPulls and pullNotice', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });

      act(() => result.current.handlePullsChange({ 1: 2, 3: 2 }));
      // Force a notice by triggering a conflict
      act(() => result.current.setPullNotice('some notice'));
      act(() => result.current.reset());

      expect(result.current.selectedPulls).toEqual({});
      expect(result.current.pullNotice).toBeNull();
    });
  });

  // -------------------------------------------------------------------------
  // Burn (#4736)
  // -------------------------------------------------------------------------
  describe('burn', () => {
    const burnData = (ceiling: number) =>
      ({
        data: makePullPreview({
          resonance_cost: 2,
          anima_cost: 0,
          burn: {
            ceiling,
            capped: 0,
            available: true,
            ceiling_tier_name: 'Amplified',
            parts: [
              {
                resonance_id: 10,
                resonance_name: 'Dawnlight',
                balance: 7,
                requested: 0,
                capped: 0,
                ceiling,
                strain_units_per_point: '1',
                hasty_fall: false,
                off_affinity: false,
                corruption_affinity_name: null,
              },
              {
                resonance_id: 20,
                resonance_name: 'Gloam',
                balance: 5,
                requested: 0,
                capped: 0,
                ceiling,
                strain_units_per_point: '1',
                hasty_fall: false,
                off_affinity: true,
                corruption_affinity_name: 'Abyssal',
              },
            ],
          },
        }),
      }) as unknown as ReturnType<typeof usePullBurnPreview>;

    it('answers with the burn preview only once a pull is chosen', () => {
      mockUsePullBurnPreview.mockReturnValue(burnData(4));
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      expect(result.current.burnPreview).toBeNull();
      expect(result.current.pullTier).toBeNull();

      act(() => result.current.handlePullsChange({ 1: 2 }));
      expect(result.current.burnPreview?.ceiling).toBe(4);
      expect(result.current.burnPreview?.ceiling_tier_name).toBe('Amplified');
      expect(result.current.pullTier).toBe(2);
    });

    it('drops the burn when the technique changes', () => {
      mockUsePullBurnPreview.mockReturnValue(burnData(4));
      const wrapper = createWrapper();
      const { result, rerender } = renderHook(
        (params: typeof baseParams) => useCastPullSelection(params),
        { wrapper, initialProps: baseParams }
      );
      act(() => result.current.handlePullsChange({ 1: 2 }));
      act(() => result.current.setBurnPoint(10, 3));
      expect(result.current.burnPoints).toEqual({ 10: 3 });
      rerender({
        ...baseParams,
        selectedTechnique: { ...baseParams.selectedTechnique!, id: 43 },
      });
      expect(result.current.burnPoints).toEqual({});
    });

    it('adds every part to the pull payload, held to the ceiling they share', () => {
      mockUsePullBurnPreview.mockReturnValue(burnData(4));
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2 }));
      act(() => result.current.setBurnPoint(10, 3));
      act(() => result.current.setBurnPoint(20, 9));
      expect(result.current.buildPullPayload()).toEqual({
        pull: {
          tier: 2,
          thread_ids: [1],
          burn: [
            { resonance_id: 10, points: 3 },
            { resonance_id: 20, points: 1 },
          ],
        },
      });
    });

    it('asks the preview about every resonance she holds, not only the pulled ones', () => {
      setupResonances([
        {
          resonance: 10,
          resonance_name: 'Dawnlight',
          balance: 5,
          resonance_detail: { affinity_name: 'Primal' },
        },
        {
          resonance: 20,
          resonance_name: 'Gloam',
          balance: 3,
          resonance_detail: { affinity_name: 'Abyssal' },
        },
        {
          resonance: 30,
          resonance_name: 'Wonder',
          balance: 0,
          resonance_detail: { affinity_name: 'Celestial' },
        },
      ] as never);
      mockUsePullBurnPreview.mockReturnValue(burnData(4));
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2 }));
      act(() => result.current.setBurnPoint(20, 2));
      expect(mockUsePullBurnPreview).toHaveBeenLastCalledWith(
        expect.objectContaining({
          burn_parts: [
            { resonance_id: 10, points: 0 },
            { resonance_id: 20, points: 2 },
          ],
        })
      );
    });

    it('omits the burn when nothing is set and clears it on reset', () => {
      mockUsePullBurnPreview.mockReturnValue(burnData(4));
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2 }));
      expect(result.current.buildPullPayload()).toEqual({
        pull: { tier: 2, thread_ids: [1] },
      });
      act(() => result.current.setBurnPoint(10, 3));
      act(() => result.current.reset());
      expect(result.current.burnPoints).toEqual({});
    });
  });
  // -------------------------------------------------------------------------
  // Payers (#5123)
  // -------------------------------------------------------------------------
  describe('payers', () => {
    it('sends only the payers the lists name, for threads still pulled', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2, 3: 2 }));
      act(() => result.current.resolvePayer(1, 20));
      act(() => result.current.resolvePayer(2, 20));
      // Thread 2 is not pulled, so it is left out; thread 3 names none.
      expect(result.current.buildPullPayload()).toEqual({
        pull: { tier: 2, thread_ids: [1, 3], payers: { 1: 20 } },
      });
    });

    it('keeps a pick for the list to show but sends nothing until the list names it', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2 }));
      act(() => result.current.setPayer(1, 20));
      expect(result.current.payerPicks).toEqual({ 1: 20 });
      expect(result.current.buildPullPayload()).toEqual({ pull: { tier: 2, thread_ids: [1] } });
    });

    it('stops sending a payer once its list no longer names one (a tier change)', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 3 }));
      act(() => result.current.setPayer(1, 20));
      act(() => result.current.resolvePayer(1, 20));
      expect(result.current.buildPullPayload()).toEqual({
        pull: { tier: 3, thread_ids: [1], payers: { 1: 20 } },
      });
      // At tier 1 the leader can pay: the list shows no choice and names nobody.
      act(() => result.current.handlePullsChange({ 1: 1 }));
      act(() => result.current.resolvePayer(1, null));
      expect(result.current.buildPullPayload()).toEqual({ pull: { tier: 1, thread_ids: [1] } });
      expect(mockUsePullBurnPreview).toHaveBeenLastCalledWith(
        expect.not.objectContaining({ payers: expect.anything() })
      );
    });

    it('omits payers when nobody picked one: the leading resonance pays', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2 }));
      expect(result.current.buildPullPayload()).toEqual({ pull: { tier: 2, thread_ids: [1] } });
    });

    it("still names a pulled thread's payer when its row is hidden, but not once deselected", () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2, 3: 2 }));
      act(() => result.current.resolvePayer(1, 20));
      // A hidden row reports nothing, so the cast still names the pick.
      expect(result.current.buildPullPayload()).toEqual({
        pull: { tier: 2, thread_ids: [1, 3], payers: { 1: 20 } },
      });
      // Deselecting the thread leaves it out of the pull, and its payer with it.
      act(() => result.current.handlePullsChange({ 1: 0, 3: 2 }));
      expect(result.current.buildPullPayload()).toEqual({
        pull: { tier: 2, thread_ids: [3] },
      });
    });

    it('sends the picks to the burn preview and clears them on reset', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(baseParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2 }));
      act(() => result.current.setPayer(1, 20));
      act(() => result.current.resolvePayer(1, 20));
      expect(mockUsePullBurnPreview).toHaveBeenLastCalledWith(
        expect.objectContaining({ thread_ids: [1], payers: { 1: 20 } })
      );
      act(() => result.current.reset());
      expect(result.current.payers).toEqual({});
      expect(result.current.payerPicks).toEqual({});
    });
  });

  describe("a scene action's pull (#5381)", () => {
    const socialParams = { ...baseParams, selectedTechnique: null, social: true };

    it('asks about the target with no technique, and leaves Gift threads out', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(socialParams), { wrapper });
      expect(result.current.pullsContext).toEqual({
        target_persona_id: baseParams.castTargetPersonaId,
        scene_id: Number(baseParams.sceneId),
        exclude_gift: true,
      });
    });

    it('has no context until the action is being set up', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(
        () => useCastPullSelection({ ...socialParams, castOpen: false }),
        { wrapper }
      );
      expect(result.current.pullsContext).toBeNull();
    });

    it('sends tier, threads and payers, previews no burn and never sends one', () => {
      const wrapper = createWrapper();
      const { result } = renderHook(() => useCastPullSelection(socialParams), { wrapper });
      act(() => result.current.handlePullsChange({ 1: 2 }));
      act(() => result.current.setBurnPoint(10, 3));
      expect(mockUsePullBurnPreview).toHaveBeenLastCalledWith(null);
      expect(result.current.buildPullPayload()).toEqual({ pull: { tier: 2, thread_ids: [1] } });
    });
  });
});

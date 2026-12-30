/**
 * Character Creation Query Hooks Tests
 *
 * Tests for React Query hooks used in character creation.
 */

import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';
import type { ReactNode } from 'react';
import {
  useStartingAreas,
  useSpecies,
  useFamilies,
  useDraft,
  useCanCreateCharacter,
  useUpdateDraft,
  useCGGifts,
  useDraftApplication,
  characterCreationKeys,
} from '../queries';
import type { CharacterDraft } from '../types';
import { distinctionKeys } from '@/hooks/useDistinctions';
import type { DraftDistinctionEntry } from '@/types/distinctions';
import { mockStartingAreas, mockSpeciesList, mockFamilies, mockDraftWithArea } from './fixtures';
import { mockCanCreateYes, mockCanCreateNo } from './mocks';

// Mock the API module
vi.mock('../api', () => ({
  getStartingAreas: vi.fn(),
  getSpecies: vi.fn(),
  getFamilies: vi.fn(),
  getDraft: vi.fn(),
  canCreateCharacter: vi.fn(),
  createDraft: vi.fn(),
  updateDraft: vi.fn(),
  deleteDraft: vi.fn(),
  submitDraftForReview: vi.fn(),
  addToRoster: vi.fn(),
  getCGExplanations: vi.fn(),
  getCGGifts: vi.fn(),
  getDraftApplication: vi.fn(),
}));

import * as api from '../api';
import { makeDraftDistinction } from '@/test/utils/characterCreationFixtures';

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: 0,
      },
    },
  });

  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

describe('Character Creation Query Hooks', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe('useStartingAreas', () => {
    it('fetches starting areas successfully', async () => {
      vi.mocked(api.getStartingAreas).mockResolvedValue(mockStartingAreas);

      const { result } = renderHook(() => useStartingAreas(), {
        wrapper: createWrapper(),
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data).toEqual(mockStartingAreas);
      expect(api.getStartingAreas).toHaveBeenCalledTimes(1);
    });

    it('handles fetch error', async () => {
      vi.mocked(api.getStartingAreas).mockRejectedValue(new Error('Network error'));

      const { result } = renderHook(() => useStartingAreas(), {
        wrapper: createWrapper(),
      });

      await waitFor(() => {
        expect(result.current.isError).toBe(true);
      });

      expect(result.current.error).toBeDefined();
    });
  });

  describe('useSpecies', () => {
    it('fetches all species', async () => {
      vi.mocked(api.getSpecies).mockResolvedValue(mockSpeciesList);

      const { result } = renderHook(() => useSpecies(), {
        wrapper: createWrapper(),
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data).toEqual(mockSpeciesList);
      expect(api.getSpecies).toHaveBeenCalledTimes(1);
    });
  });

  describe('useFamilies', () => {
    it('fetches families for given area', async () => {
      vi.mocked(api.getFamilies).mockResolvedValue(mockFamilies);

      const { result } = renderHook(() => useFamilies(1), {
        wrapper: createWrapper(),
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data).toEqual(mockFamilies);
      expect(api.getFamilies).toHaveBeenCalledWith(1, []);
    });

    it('does not fetch when areaId is undefined', () => {
      const { result } = renderHook(() => useFamilies(undefined), {
        wrapper: createWrapper(),
      });

      expect(result.current.isLoading).toBe(false);
      expect(result.current.fetchStatus).toBe('idle');
      expect(api.getFamilies).not.toHaveBeenCalled();
    });
  });

  describe('useDraft', () => {
    it('fetches existing draft', async () => {
      vi.mocked(api.getDraft).mockResolvedValue(mockDraftWithArea);

      const { result } = renderHook(() => useDraft(), {
        wrapper: createWrapper(),
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data).toEqual(mockDraftWithArea);
    });

    it('returns null when no draft exists', async () => {
      vi.mocked(api.getDraft).mockResolvedValue(null);

      const { result } = renderHook(() => useDraft(), {
        wrapper: createWrapper(),
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data).toBeNull();
    });
  });

  describe('useDraftApplication', () => {
    // Regression for #6111: a page left open never learned that staff had approved.
    it('asks again while the player waits, and stops once it is gone', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const ask = vi.mocked(api.getDraftApplication);
      type Application = Awaited<ReturnType<typeof api.getDraftApplication>>;
      ask.mockResolvedValue({ status: 'submitted' } as Application);
      const { result } = renderHook(() => useDraftApplication(1), { wrapper: createWrapper() });
      await waitFor(() => expect(result.current.data?.status).toBe('submitted'));

      // Approval deletes the draft and its application.
      ask.mockResolvedValue(null);
      await act(() => vi.advanceTimersByTimeAsync(60_000));
      await waitFor(() => expect(result.current.data).toBeNull());

      const asked = ask.mock.calls.length;
      await act(() => vi.advanceTimersByTimeAsync(120_000));
      expect(ask).toHaveBeenCalledTimes(asked);
      vi.useRealTimers();
    });
  });

  describe('useCanCreateCharacter', () => {
    it('returns true when user can create', async () => {
      vi.mocked(api.canCreateCharacter).mockResolvedValue(mockCanCreateYes);

      const { result } = renderHook(() => useCanCreateCharacter(), {
        wrapper: createWrapper(),
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data).toEqual(mockCanCreateYes);
      expect(result.current.data?.can_create).toBe(true);
    });

    it('returns false with reason when user cannot create', async () => {
      vi.mocked(api.canCreateCharacter).mockResolvedValue(mockCanCreateNo);

      const { result } = renderHook(() => useCanCreateCharacter(), {
        wrapper: createWrapper(),
      });

      await waitFor(() => {
        expect(result.current.isSuccess).toBe(true);
      });

      expect(result.current.data?.can_create).toBe(false);
      expect(result.current.data?.reason).toBe(
        'You have reached the maximum number of characters.'
      );
    });
  });

  describe('useUpdateDraft', () => {
    it('shows a picked seat before the server answers (#5130)', async () => {
      // The PATCH writes claimed_kin_slot_id and the draft reads claimed_kin_slot:
      // the optimistic merge has to carry the pick across, or the card waits for
      // the whole round trip.
      const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: Infinity } },
      });
      const held = { ...mockDraftWithArea, claimed_kin_slot: null, claimed_kin_pool: 4 };
      queryClient.setQueryData(characterCreationKeys.draft(), held);
      // A server that never answers: whatever the cache shows is the optimistic value.
      vi.mocked(api.updateDraft).mockReturnValue(new Promise(() => {}));
      const { result } = renderHook(() => useUpdateDraft(), {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      });

      result.current.mutate({
        draftId: held.id,
        data: { claimed_kin_slot_id: 7, claimed_kin_pool_id: null },
      });

      await waitFor(() => {
        const cached = queryClient.getQueryData<CharacterDraft>(characterCreationKeys.draft());
        expect(cached?.claimed_kin_slot).toBe(7);
        expect(cached?.claimed_kin_pool).toBeNull();
      });
    });

    it('sends one save at a time, so an earlier one cannot land last', async () => {
      // Regression for quick clicks on the statistics that lost the last raise: every save
      // holds the whole spread, and two at once could reach the server in the other order.
      const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: Infinity } },
      });
      queryClient.setQueryData(characterCreationKeys.draft(), mockDraftWithArea);
      const answers: Array<(draft: CharacterDraft) => void> = [];
      vi.mocked(api.updateDraft).mockImplementation(
        () => new Promise<CharacterDraft>((resolve) => answers.push(resolve))
      );
      const { result } = renderHook(() => useUpdateDraft(), {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      });
      const spread = (first_name: string) => ({
        draftId: mockDraftWithArea.id,
        data: { draft_data: { first_name } },
      });

      result.current.mutate(spread('Wren'));
      result.current.mutate(spread('Wrenna'));

      // The page shows the second change at once, while only the first is on its way.
      await waitFor(() => {
        const cached = queryClient.getQueryData<CharacterDraft>(characterCreationKeys.draft());
        expect(cached?.draft_data.first_name).toBe('Wrenna');
      });
      expect(api.updateDraft).toHaveBeenCalledTimes(1);

      answers[0](mockDraftWithArea);
      await waitFor(() => expect(api.updateDraft).toHaveBeenCalledTimes(2));
      expect(vi.mocked(api.updateDraft).mock.calls[1][1]).toEqual({
        draft_data: { first_name: 'Wrenna' },
      });
    });

    it('a picked Vacancy shows at once and lets go of a hand-picked seat', async () => {
      const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: Infinity } },
      });
      const held = { ...mockDraftWithArea, claimed_kin_slot: 7, selected_vacancy: null };
      queryClient.setQueryData(characterCreationKeys.draft(), held);
      vi.mocked(api.updateDraft).mockReturnValue(new Promise(() => {}));
      const { result } = renderHook(() => useUpdateDraft(), {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      });

      result.current.mutate({ draftId: held.id, data: { selected_vacancy_id: 12 } });

      await waitFor(() => {
        const cached = queryClient.getQueryData<CharacterDraft>(characterCreationKeys.draft());
        expect(cached?.selected_vacancy).toBe(12);
        expect(cached?.claimed_kin_slot).toBeNull();
      });
    });

    it("a saved Glimpse answer's card is held without a reload (#5292)", async () => {
      // A Glimpse answer gives its card with the save. The selections panel and every
      // later stage read the held cards and the draft's offers, so both have to follow
      // the save or the card only shows after a reload.
      const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: Infinity } },
      });
      const held = {
        ...mockDraftWithArea,
        draft_data: { ...mockDraftWithArea.draft_data, glimpse_tag_ids: [], distinctions: [] },
      };
      const given: DraftDistinctionEntry = makeDraftDistinction({
        distinction_id: 31,
        distinction_name: 'Stormcalled',
        category_slug: 'glimpse',
        offer_ids: [9],
        sources: ['Wonder'],
        arrivals: ['bundled'],
      });
      const answered = {
        ...held,
        draft_data: { ...held.draft_data, glimpse_tag_ids: [5], distinctions: [given] },
      };
      queryClient.setQueryData(characterCreationKeys.draft(), held);
      queryClient.setQueryData(distinctionKeys.draftDistinctions(held.id), []);
      const offersKey = characterCreationKeys.draftOffers(held.id, 'glimpse');
      queryClient.setQueryData(offersKey, { offers: [] });
      vi.mocked(api.updateDraft).mockResolvedValue(answered);
      const { result } = renderHook(() => useUpdateDraft(), {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      });

      result.current.mutate({ draftId: held.id, data: { draft_data: { glimpse_tag_ids: [5] } } });

      await waitFor(() => expect(result.current.isSuccess).toBe(true));
      const heldKey = distinctionKeys.draftDistinctions(held.id);
      expect(queryClient.getQueryState(heldKey)?.isInvalidated).toBe(true);
      expect(queryClient.getQueryState(offersKey)?.isInvalidated).toBe(true);
    });

    it('a change of beginning refreshes the held cards and the offers too (#5292)', async () => {
      // A beginning can have no memory of the Glimpse: the answers' cards go and the
      // marking card comes, on a stage the Glimpse is not on.
      const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: Infinity } },
      });
      const marker: DraftDistinctionEntry = makeDraftDistinction({
        distinction_id: 40,
        distinction_name: 'Glimpse Mystery',
        category_slug: 'glimpse',
        offer_ids: [12],
        sources: ['No memory'],
        arrivals: ['bundled'],
      });
      const answered = {
        ...mockDraftWithArea,
        draft_data: { ...mockDraftWithArea.draft_data, distinctions: [marker] },
      };
      queryClient.setQueryData(characterCreationKeys.draft(), mockDraftWithArea);
      queryClient.setQueryData(distinctionKeys.draftDistinctions(mockDraftWithArea.id), []);
      const offersKey = characterCreationKeys.draftOffers(mockDraftWithArea.id, 'glimpse');
      queryClient.setQueryData(offersKey, { offers: [] });
      vi.mocked(api.updateDraft).mockResolvedValue(answered);
      const { result } = renderHook(() => useUpdateDraft(), {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      });

      result.current.mutate({ draftId: mockDraftWithArea.id, data: { selected_beginnings_id: 3 } });

      await waitFor(() => expect(result.current.isSuccess).toBe(true));
      const heldKey = distinctionKeys.draftDistinctions(mockDraftWithArea.id);
      expect(queryClient.getQueryState(heldKey)?.isInvalidated).toBe(true);
      expect(queryClient.getQueryState(offersKey)?.isInvalidated).toBe(true);
    });

    it('every save marks the offers to be read again, whatever it sent (#5292)', async () => {
      // Which answers open cards is the server's rule, so the page keeps no list of them.
      const queryClient = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: Infinity } },
      });
      queryClient.setQueryData(characterCreationKeys.draft(), mockDraftWithArea);
      const offersKey = characterCreationKeys.draftOffers(mockDraftWithArea.id, 'glimpse');
      queryClient.setQueryData(offersKey, { offers: [] });
      vi.mocked(api.updateDraft).mockResolvedValue(mockDraftWithArea);
      const { result } = renderHook(() => useUpdateDraft(), {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      });

      result.current.mutate({
        draftId: mockDraftWithArea.id,
        data: { draft_data: { glimpse_story: 'It rained.' } },
      });

      await waitFor(() => expect(result.current.isSuccess).toBe(true));
      expect(queryClient.getQueryState(offersKey)?.isInvalidated).toBe(true);
    });
  });

  describe('characterCreationKeys', () => {
    it('generates correct query keys', () => {
      expect(characterCreationKeys.all).toEqual(['character-creation']);
      expect(characterCreationKeys.startingAreas()).toEqual([
        'character-creation',
        'starting-areas',
      ]);
      expect(characterCreationKeys.species()).toEqual(['character-creation', 'species']);
      expect(characterCreationKeys.families(1)).toEqual(['character-creation', 'families', 1]);
      expect(characterCreationKeys.draft()).toEqual(['character-creation', 'draft']);
      expect(characterCreationKeys.canCreate()).toEqual(['character-creation', 'can-create']);
    });
  });

  // #5198: the gift list was cached by draft alone, so a change of path left the old
  // path's answer ("No gifts are available") on screen until a reload.
  describe('useCGGifts', () => {
    it('asks again when the path or the tradition changes, and not otherwise', async () => {
      vi.mocked(api.getCGGifts).mockResolvedValue([]);

      const { result, rerender } = renderHook(
        ({ pathId, traditionId }: { pathId: number; traditionId: number }) =>
          useCGGifts(7, pathId, traditionId),
        { wrapper: createWrapper(), initialProps: { pathId: 1, traditionId: 16 } }
      );
      await waitFor(() => expect(result.current.isSuccess).toBe(true));
      expect(api.getCGGifts).toHaveBeenCalledTimes(1);

      rerender({ pathId: 1, traditionId: 16 });
      expect(api.getCGGifts).toHaveBeenCalledTimes(1);

      rerender({ pathId: 2, traditionId: 16 });
      await waitFor(() => expect(api.getCGGifts).toHaveBeenCalledTimes(2));

      rerender({ pathId: 2, traditionId: 17 });
      await waitFor(() => expect(api.getCGGifts).toHaveBeenCalledTimes(3));
    });

    it('keeps the draft prefix, so invalidating a draft reaches every path and tradition', () => {
      const key = characterCreationKeys.cgGiftsFor(7, 2, 16);
      expect(key.slice(0, characterCreationKeys.cgGifts(7).length)).toEqual(
        characterCreationKeys.cgGifts(7)
      );
    });
  });
});

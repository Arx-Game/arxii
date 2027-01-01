import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';
import { dispatchCanvasAction } from '@/map-canvas/dispatch';
import type { PaginatedResponse } from '@/shared/types';
import type {
  FashionPresentation,
  FashionReview,
  JudgementPayload,
  PresentationPayload,
} from './types';

const PRESENTATIONS_KEY = 'fashion-presentations';

function eventPresentationsKey(eventId: number) {
  return [PRESENTATIONS_KEY, eventId];
}

async function fetchEventPresentations(eventId: number): Promise<FashionPresentation[]> {
  const res = await apiFetch(`/api/items/fashion-presentations/?event=${eventId}`);
  if (!res.ok) {
    throw new Error('Failed to load fashion presentations.');
  }
  const data = (await res.json()) as PaginatedResponse<FashionPresentation>;
  return data.results;
}

async function presentOutfit(payload: PresentationPayload): Promise<FashionPresentation> {
  const res = await apiFetch('/api/items/fashion-presentations/', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    await throwApiError(res, 'Failed to present your look.');
  }
  return res.json();
}

async function judgePresentation(payload: JudgementPayload): Promise<void> {
  const res = await apiFetch('/api/items/fashion-judgements/', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    await throwApiError(res, 'Failed to record your judgement.');
  }
}

/** Presentations recorded for one event. */
export function useEventPresentationsQuery(eventId: number | undefined) {
  return useQuery({
    queryKey: eventPresentationsKey(eventId as number),
    queryFn: () => fetchEventPresentations(eventId as number),
    enabled: eventId !== undefined,
  });
}

/** Present the viewer's current look at an event; refreshes the event's list. */
export function usePresentOutfitMutation(eventId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: PresentationPayload) => presentOutfit(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: eventPresentationsKey(eventId) });
    },
  });
}

/** Endorse another presentation; refreshes the event's list (acclaim moves). */
export function useJudgePresentationMutation(eventId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: JudgementPayload) => judgePresentation(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: eventPresentationsKey(eventId) });
    },
  });
}

const REVIEW_KEY = 'fashion-review';

async function fetchFashionReview(): Promise<FashionReview> {
  const res = await apiFetch('/api/items/fashion-review/');
  if (!res.ok) {
    throw new Error('The Fashion Review could not be loaded.');
  }
  return res.json();
}

/** The yearly Fashion Review as this tab's character sees it (#6166). */
export function useFashionReviewQuery(characterId: number | undefined) {
  return useQuery({
    queryKey: [REVIEW_KEY, characterId],
    queryFn: fetchFashionReview,
    enabled: characterId !== undefined,
    // It says whether the character is at the Whisper House, and they may have walked since.
    staleTime: 0,
  });
}

/** Nominate or vote, then say what the game answered and read the Review and the purse again. */
export function useFashionReviewAction(
  characterId: number,
  key: 'nominate_outfit' | 'vote_fashion_review'
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (kwargs: Record<string, number>) => {
      const { message, success } = await dispatchCanvasAction(characterId, key, kwargs);
      if (success === false) throw new Error(message);
      return message;
    },
    onSuccess: (message) => {
      toast.success(message);
      void queryClient.invalidateQueries({ queryKey: [REVIEW_KEY] });
      void queryClient.invalidateQueries({ queryKey: ['status', 'purse'] });
    },
    onError: (error: Error) => {
      toast.error(error.message);
    },
  });
}

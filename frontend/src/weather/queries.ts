/**
 * Weather React Query hooks (#1522).
 */

import { useQuery } from '@tanstack/react-query';

import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import { fetchWeatherConditions } from './api';

/**
 * Current IC time + weather at a room. Disabled until a room is known —
 * unless `fallbackToSelection` (the Hall's Time plate, #3539), where a null
 * room asks the server to resolve the acting character's room: the tab's
 * character, which `apiFetch` sends as `X-Character-ID` (#5593). The tab's
 * browsing identity rides in the query key so a switch of character refetches.
 * Re-polls each minute so the IC clock (and a fresh weather roll) stays current.
 */
export function useWeatherConditions(
  roomId: number | null,
  { fallbackToSelection = false }: { fallbackToSelection?: boolean } = {}
) {
  const { entryId } = useBrowsingIdentity();
  return useQuery({
    queryKey: ['weather', 'conditions', roomId, { entryId }],
    queryFn: () => fetchWeatherConditions(roomId),
    enabled: roomId != null || fallbackToSelection,
    staleTime: 60_000,
    refetchInterval: 60_000,
  });
}

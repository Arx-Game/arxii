import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { apiFetch } from '@/evennia_replacements/api';
import type { components } from '@/generated/api';

export type PlayerMap = components['schemas']['PlayerMap'];

/** A public room a search found. */
export interface FoundRoom {
  id: number;
  name: string;
  area_name: string | null;
}

/** The map of the city `areaId` is in; null where there is no city. */
async function fetchPlayerMap(areaId: number): Promise<PlayerMap | null> {
  const res = await apiFetch(`/api/areas/${areaId}/city-map/`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error('Failed to load the city map.');
  return (await res.json()) as PlayerMap;
}

export function usePlayerMapQuery(areaId: number | null) {
  return useQuery({
    queryKey: ['player-city-map', areaId],
    queryFn: () => fetchPlayerMap(areaId as number),
    enabled: areaId != null,
    staleTime: 5 * 60 * 1000,
    // Walking into the next neighborhood asks again for the same city.
    placeholderData: keepPreviousData,
  });
}

async function findRooms(text: string): Promise<FoundRoom[]> {
  const res = await apiFetch(`/api/areas/rooms/?search=${encodeURIComponent(text)}`);
  if (!res.ok) throw new Error('Failed to search for a place.');
  return ((await res.json()) as { results: FoundRoom[] }).results;
}

export function useFoundRoomsQuery(text: string) {
  return useQuery({
    queryKey: ['public-rooms', text],
    queryFn: () => findRooms(text),
    enabled: text.length > 1,
    staleTime: 60 * 1000,
    placeholderData: keepPreviousData,
  });
}

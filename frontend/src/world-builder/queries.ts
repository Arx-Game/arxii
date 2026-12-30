import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';

import {
  dispatchWorldBuilder,
  fetchAreaManager,
  fetchCityMap,
  fetchMyGrants,
  fetchWorldBuilderArea,
  fetchWorldBuilderAreas,
  fetchRoomDetail,
  searchWorldBuilderRooms,
  fetchUnfiledRooms,
  fetchRegionMapPips,
  fetchRegionMaps,
  uploadRegionMapFile,
  type AreaListParams,
} from './api';
import type { WorldBuilderActionKey } from './types';

/** Hierarchical key namespace with matchable prefixes (project convention). */
export const worldBuilderKeys = {
  all: ['world-builder'] as const,
  areas: (params: AreaListParams = {}) => [...worldBuilderKeys.all, 'areas', params] as const,
  area: (areaId: number) => [...worldBuilderKeys.all, 'area', areaId] as const,
  manager: (areaId: number) => [...worldBuilderKeys.all, 'manager', areaId] as const,
  cityMap: (areaId: number) => [...worldBuilderKeys.all, 'city-map', areaId] as const,
  regionMaps: () => [...worldBuilderKeys.all, 'region-maps'] as const,
  regionMapPips: (regionId: number) =>
    [...worldBuilderKeys.all, 'region-map-pips', regionId] as const,
};

export function useWorldBuilderAreasQuery(params: AreaListParams = {}, enabled = true) {
  return useQuery({
    queryKey: worldBuilderKeys.areas(params),
    queryFn: () => fetchWorldBuilderAreas(params),
    enabled,
    staleTime: 30_000,
  });
}

export function useWorldBuilderAreaQuery(areaId: number | null | undefined) {
  return useQuery({
    queryKey: worldBuilderKeys.area(areaId ?? 0),
    queryFn: () => fetchWorldBuilderArea(areaId!),
    enabled: areaId != null,
    staleTime: 30_000,
  });
}

/**
 * One area's page. `keepPrevious` leaves the last area's answer in place while the next one
 * loads, marked `isPlaceholderData`, so a city's map stays drawn from ward to ward (#6002).
 */
export function useAreaManagerQuery(areaId: number | null | undefined, keepPrevious = false) {
  return useQuery({
    queryKey: worldBuilderKeys.manager(areaId ?? 0),
    queryFn: () => fetchAreaManager(areaId!),
    enabled: areaId != null,
    staleTime: 15_000,
    placeholderData: keepPrevious ? keepPreviousData : undefined,
  });
}

/** The whole city an area is in (#6002). Every part of one city reads the same map. */
export function useCityMapQuery(areaId: number | null) {
  return useQuery({
    queryKey: worldBuilderKeys.cityMap(areaId ?? 0),
    queryFn: () => fetchCityMap(areaId!),
    enabled: areaId != null,
    staleTime: 15_000,
    placeholderData: keepPreviousData,
  });
}

/** Selection-time room detail (#3269); refetches with the manager payload. */
export function useRoomDetailQuery(roomId: number | null) {
  return useQuery({
    queryKey: [...worldBuilderKeys.all, 'room-detail', roomId ?? 0] as const,
    queryFn: () => fetchRoomDetail(roomId!),
    enabled: roomId != null,
    staleTime: 10_000,
  });
}

/** Debounce-friendly cross-area room search (#3269); disabled under 2 chars. */
/** The caller's warrant shape (#3534) — drives atlas rooting, ceiling gating, budgets. */
export function useMyGrantsQuery() {
  return useQuery({
    queryKey: ['world-builder', 'my-grants'],
    queryFn: fetchMyGrants,
    staleTime: 60_000,
  });
}

/** The index rail's Unfiled rooms (#3860); staff only, so the caller gates `enabled`. */
export function useUnfiledRoomsQuery(enabled = true) {
  return useQuery({
    queryKey: [...worldBuilderKeys.all, 'unfiled-rooms'] as const,
    queryFn: fetchUnfiledRooms,
    enabled,
    staleTime: 30_000,
  });
}

export function useRoomSearchQuery(term: string) {
  return useQuery({
    queryKey: [...worldBuilderKeys.all, 'room-search', term] as const,
    queryFn: () => searchWorldBuilderRooms(term),
    enabled: term.trim().length >= 2,
    staleTime: 10_000,
  });
}

export interface WorldBuilderActionInput {
  key: WorldBuilderActionKey;
  kwargs: Record<string, unknown>;
}

/** Actions that reshape the area tree itself, not just one area's manager payload. */
/** Actions that redraw the world map (#4242). */
const REGION_MAP_KEYS: ReadonlySet<WorldBuilderActionKey> = new Set([
  'atlas_create_region_map',
  'atlas_carve_footprint',
  'atlas_clear_footprint',
  'atlas_restore_footprint',
  'atlas_move_seat',
  'atlas_paint_terrain',
  'atlas_paint_river',
  'atlas_reset_rivers',
]);

const AREA_TREE_KEYS: ReadonlySet<WorldBuilderActionKey> = new Set([
  'create_area',
  'edit_area',
  'promote_area',
  'staff_remove_area',
  'staff_move_room',
]);

/**
 * The one mutation every staff world-builder verb goes through: dispatch by
 * registry key, toast the action's message, refresh the area manager payload
 * (pattern: `buildings/queries.ts:126-142`). Area-tree-shaping actions
 * additionally invalidate the areas list/detail — the key factory's
 * `['world-builder', 'areas']` prefix matches every cached params variant.
 * A `success: false` dispatch (a business-rule refusal — HTTP 200, see
 * `DispatchResult` in `./api`) toasts an error and skips every cache
 * invalidation instead, so a refused action never looks like it landed.
 */
export function useWorldBuilderAction(characterId: number, areaId: number | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ key, kwargs }: WorldBuilderActionInput) =>
      dispatchWorldBuilder(characterId, key, kwargs),
    onSuccess: ({ message, success }, { key }) => {
      if (success === false) {
        toast.error(message);
        return;
      }
      toast.success(message);
      // Every area on show, not only the open one: a room may be added or moved elsewhere.
      // The region map works on no area, and its strokes change no room list.
      if (areaId != null) {
        queryClient.invalidateQueries({ queryKey: [...worldBuilderKeys.all, 'manager'] });
      }
      queryClient.invalidateQueries({ queryKey: [...worldBuilderKeys.all, 'room-detail'] });
      queryClient.invalidateQueries({ queryKey: [...worldBuilderKeys.all, 'city-map'] });
      queryClient.invalidateQueries({ queryKey: [...worldBuilderKeys.all, 'unfiled-rooms'] });
      if (AREA_TREE_KEYS.has(key)) {
        queryClient.invalidateQueries({ queryKey: [...worldBuilderKeys.all, 'areas'] });
        queryClient.invalidateQueries({ queryKey: [...worldBuilderKeys.all, 'area'] });
      }
      if (REGION_MAP_KEYS.has(key)) {
        queryClient.invalidateQueries({ queryKey: [...worldBuilderKeys.all, 'region-maps'] });
        queryClient.invalidateQueries({ queryKey: [...worldBuilderKeys.all, 'region-map-pips'] });
      }
    },
    onError: (error: Error) => {
      toast.error(error.message);
    },
  });
}

export function useRegionMapsQuery(enabled = true) {
  return useQuery({
    queryKey: worldBuilderKeys.regionMaps(),
    queryFn: fetchRegionMaps,
    enabled,
  });
}

export function useRegionMapPipsQuery(regionId: number | null) {
  return useQuery({
    queryKey: worldBuilderKeys.regionMapPips(regionId ?? 0),
    queryFn: () => fetchRegionMapPips(regionId as number),
    enabled: regionId != null,
    staleTime: 60_000,
    // A carve in another tab (#4993) shows on return, however recently this one fetched.
    refetchOnWindowFocus: 'always',
  });
}

/** Upload a generator file for a region; on success the map redraws. */
export function useRegionMapUpload(regionId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => uploadRegionMapFile(regionId, file),
    onSuccess: ({ pip_count }) => {
      toast.success(`${pip_count} pips rasterized.`);
      queryClient.invalidateQueries({ queryKey: worldBuilderKeys.regionMaps() });
      queryClient.invalidateQueries({ queryKey: worldBuilderKeys.regionMapPips(regionId) });
    },
    onError: (error: Error) => {
      toast.error(error.message);
    },
  });
}

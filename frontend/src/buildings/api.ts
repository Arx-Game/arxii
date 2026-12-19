import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';
import { dispatchCanvasAction, type DispatchResult } from '@/map-canvas/dispatch';

import type {
  BuildingManagerPayload,
  ForRoomResult,
  PaginatedArchitecturalStyleList,
  PaginatedBuildingKindList,
  PaginatedDecorationTemplateList,
  PaginatedRoomSizeTierList,
  RoomBuilderActionKey,
  RoomComfortBreakdown,
} from './types';

export type { DispatchResult };

async function getJson<T>(url: string, fallbackError: string): Promise<T> {
  const res = await apiFetch(url);
  if (!res.ok) await throwApiError(res, fallbackError);
  return (await res.json()) as T;
}

export function fetchBuildingManager(buildingId: number): Promise<BuildingManagerPayload> {
  return getJson(`/api/buildings/manager/${buildingId}/`, 'Failed to load the building.');
}

export function fetchBuildingForRoom(roomId: number): Promise<ForRoomResult> {
  return getJson(`/api/buildings/manager/for-room/${roomId}/`, 'Failed to resolve the building.');
}

export function fetchRoomComfort(roomId: number): Promise<RoomComfortBreakdown> {
  return getJson(
    `/api/buildings/manager/room/${roomId}/comfort/`,
    'Failed to load the comfort readout.'
  );
}

export function fetchRoomSizeTiers(): Promise<PaginatedRoomSizeTierList> {
  return getJson('/api/buildings/room-size-tiers/', 'Failed to load room sizes.');
}

export function fetchDecorationTemplates(
  search?: string
): Promise<PaginatedDecorationTemplateList> {
  const params = search ? `?search=${encodeURIComponent(search)}` : '';
  return getJson(
    `/api/buildings/decoration-templates/${params}`,
    'Failed to load the decoration catalog.'
  );
}

export function fetchBuildingKinds(search?: string): Promise<PaginatedBuildingKindList> {
  const params = search ? `?search=${encodeURIComponent(search)}` : '';
  return getJson(`/api/buildings/building-kinds/${params}`, 'Failed to load building kinds.');
}

export function fetchArchitecturalStyles(
  search?: string
): Promise<PaginatedArchitecturalStyleList> {
  const params = new URLSearchParams();
  if (search) params.set('search', search);
  const query = params.toString();
  return getJson(
    `/api/buildings/architectural-styles/${query ? `?${query}` : ''}`,
    'Failed to load architectural styles.'
  );
}

/**
 * Dispatch a Room Builder REGISTRY action for `characterId` (the #1470
 * `editRoom` shape, generalized). Kwargs carry the explicit `room_id`
 * anchor so the canvas can operate building-wide. Thin wrapper pinning
 * `RoomBuilderActionKey` over the shared `dispatchCanvasAction`
 * (`@/map-canvas/dispatch`).
 */
export function dispatchRoomBuilder(
  characterId: number,
  registryKey: RoomBuilderActionKey,
  kwargs: Record<string, unknown>
): Promise<DispatchResult> {
  return dispatchCanvasAction(characterId, registryKey, kwargs);
}

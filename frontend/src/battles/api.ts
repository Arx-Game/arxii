import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';

import type {
  BattleDetail,
  PaginatedBattleListList,
  PaginatedBattleMapBlueprintList,
  PaginatedBattleUnitTemplateList,
} from './types';

async function getJson<T>(url: string, fallbackError: string): Promise<T> {
  const res = await apiFetch(url);
  if (!res.ok) await throwApiError(res, fallbackError);
  return (await res.json()) as T;
}

// The battle roster marks only the tab's character's row `is_mine` (#5290); `apiFetch` sends
// that character and the view reads it, so the reads below carry no character of their own.
export function fetchBattlesForScene(sceneId: number): Promise<PaginatedBattleListList> {
  return getJson(`/api/battles/?scene=${sceneId}`, 'Failed to load the battle.');
}

export function fetchBattleDetail(battleId: number): Promise<BattleDetail> {
  return getJson(`/api/battles/${battleId}/`, 'Failed to load the battle.');
}

/**
 * GM staging catalogs (#2010, Task 5) — active-only, page_size=100 since
 * these back a picker `<select>`, not a browsable/paginated list UI.
 */
export function fetchBattleMapBlueprints(): Promise<PaginatedBattleMapBlueprintList> {
  return getJson(
    '/api/battles/map-blueprints/?is_active=true&page_size=100',
    'Failed to load battle-map blueprints.'
  );
}

export function fetchBattleUnitTemplates(): Promise<PaginatedBattleUnitTemplateList> {
  return getJson(
    '/api/battles/unit-templates/?is_active=true&page_size=100',
    'Failed to load battle-unit templates.'
  );
}

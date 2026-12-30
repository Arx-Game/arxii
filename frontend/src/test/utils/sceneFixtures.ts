/** Shared builders for a scene: the page's own `SceneDetail` and the socket's `SceneSummary`. */

import type { SceneSummary } from '@/hooks/types';
import type { SceneDetail } from '@/scenes/types';

/** An active scene the viewer neither owns nor runs. */
export function makeSceneDetail(overrides: Partial<SceneDetail> = {}): SceneDetail {
  return {
    id: 1,
    name: 'Test Scene',
    description: '',
    privacy_mode: 'public',
    art_url: null,
    date_started: '2026-01-01T00:00:00Z',
    location: { id: 10, name: 'Room' },
    participants: [],
    is_active: true,
    is_owner: false,
    viewer_can_gm: false,
    positions: [],
    position_adjacency: [],
    persona_positions: [],
    active_round: null,
    position_nodes: [],
    position_edges: [],
    running_beat: null,
    declared_risk: null,
    clock: null,
    ...overrides,
  };
}

/** The scene a room-state or scene frame carries. */
export function makeSceneSummary(overrides: Partial<SceneSummary> = {}): SceneSummary {
  return {
    id: 1,
    name: 'Test Scene',
    description: '',
    privacy_mode: 'public',
    has_unseen_observer: false,
    ...overrides,
  };
}

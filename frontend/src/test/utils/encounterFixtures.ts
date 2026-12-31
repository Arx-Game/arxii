/** Shared builders for a fight: the encounter, both its sides and the places they stand. */

import type { PositionNodeLike } from '@/areas/components/TacticalMap';
import type { EncounterDetail, Opponent, Participant, PendingAttack } from '@/combat/types';

/** Round 1 of a fight the viewer is in, open for declarations, before anyone is seated. */
export function makeEncounter(overrides: Partial<EncounterDetail> = {}): EncounterDetail {
  return {
    id: 1,
    scene: 1,
    room: null,
    encounter_type: 'party_combat',
    status: 'declaring',
    risk_level: 'moderate',
    stakes_level: 'local',
    pace_mode: 'timed',
    pace_timer_minutes: 10,
    is_paused: false,
    round_number: 1,
    round_started_at: null,
    is_participant: true,
    may_join_after_attack: false,
    is_gm: false,
    objective: null,
    standoff: null,
    gm_standoff: null,
    gm_climax: null,
    standoff_summary: null,
    participants: [],
    opponents: [],
    current_round_actions: [],
    clashes: [],
    engagement_locks: [],
    marks: [],
    pending_attacks: [],
    pending_selections: [],
    sustained_actions: [],
    protection_commitments: [],
    companion_orders: [],
    declared_set_off: null,
    created_at: '2026-01-01T00:00:00Z',
    outcome: '',
    completed_at: null,
    escalation_curve: null,
    escalation_curve_name: null,
    escalation_start_round: null,
    escalation_tick_narration: null,
    forced_escape: false,
    resolution_order: [],
    position_adjacency: [],
    position_nodes: [],
    position_edges: [],
    held_positions: [],
    volatile_objects: [],
    is_lethal: false,
    duel_winner: null,
    surge_beats: [],
    ...overrides,
  };
}

/** A healthy player character; the sheet id follows the participant id unless a test names it. */
export function makeParticipant(overrides: Partial<Participant> = {}): Participant {
  const id = overrides.id ?? 1;
  return {
    id,
    character_sheet_id: id + 1000,
    persona_id: null,
    is_ready: false,
    character_name: 'Aerande',
    status: 'active',
    health: 8,
    max_health: 10,
    character_status: 'healthy',
    fatigue: null,
    active_conditions: [],
    audere_state: null,
    thumbnail_url: '',
    thumbnail_media_url: null,
    escalation_level: null,
    intensity_modifier: null,
    control_modifier: null,
    fury_control_surrendered: null,
    current_square: null,
    current_position: null,
    aftermath: null,
    reactions_used: null,
    dodge_plan: null,
    compulsion: null,
    dig_deep: null,
    conjure: null,
    strike_weapons: null,
    rally_eases: null,
    ...overrides,
  };
}

/** A participant whose three fatigue pools are partly spent. */
export function makeTiredParticipant(overrides: Partial<Participant> = {}): Participant {
  return makeParticipant({
    fatigue: {
      physical: { current: 3, capacity: 12 },
      social: { current: 1, capacity: 9 },
      mental: { current: 4, capacity: 11 },
    },
    ...overrides,
  });
}

/** An unhurt elite opponent whose hidden numbers the viewer is not sent. */
export function makeOpponent(overrides: Partial<Opponent> = {}): Opponent {
  return {
    id: 1,
    objectdb_id: null,
    persona_id: null,
    name: 'Bog Knight',
    description: '',
    tier: 'elite',
    status: 'active',
    allegiance: 'enemy',
    health: 10,
    max_health: 10,
    level: null,
    soak_value: null,
    probing_current: 0,
    probing_threshold: null,
    current_phase: 1,
    phase_count: null,
    damage_multiplier: null,
    break_bar_current: null,
    break_bar_threshold: null,
    vulnerability_rounds_remaining: null,
    morale: null,
    max_morale: null,
    morale_state: 'steady',
    is_enraged: false,
    is_wall_broken: false,
    active_conditions: [],
    thumbnail_url: '',
    thumbnail_media_url: null,
    current_square: null,
    current_position: null,
    harvest_offers: [],
    mirrors_participant_id: null,
    is_viewer: false,
    belongs_to_viewer: false,
    ...overrides,
  };
}

/** A plain place on the tactical map, with no terrain, cover or rampart. */
export function makePositionNode(overrides: Partial<PositionNodeLike> = {}): PositionNodeLike {
  return {
    id: 1,
    name: 'Courtyard',
    kind: 'primary',
    elevation_anchor_id: null,
    layout_x: null,
    layout_y: null,
    rampart_element: null,
    rampart_integrity: null,
    rampart_max_integrity: null,
    rampart_crack_state: null,
    is_roofed: false,
    screens_ranged: false,
    area_x: null,
    area_y: null,
    area_w: null,
    area_h: null,
    terrain_name: null,
    terrain_art_url: null,
    features: [],
    ...overrides,
  };
}

/** A declared attack that lands next round, on nobody and no place yet. */
export function makePendingAttack(overrides: Partial<PendingAttack> = {}): PendingAttack {
  return {
    id: 1,
    opponent_id: 10,
    opponent_name: 'Ogre',
    target_participant_id: null,
    target_name: null,
    declared_round: 1,
    resolves_round: 2,
    rounds_until_landing: 1,
    downgrades: 0,
    called_out: false,
    damage_scale: 1,
    cancelled: false,
    attack_name: 'Strike',
    covered_position_id: null,
    covered_position_name: null,
    ...overrides,
  };
}

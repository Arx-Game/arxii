/** Shared builders for the signed-in player: the account, its characters and their faces. */

import type { AccountData } from '@/evennia_replacements/types';
import type { SwitchablePersona } from '@/game/personaQueries';
import type { MyRosterEntry } from '@/roster/types';

/** A player with a verified email, four free character slots and no staff or GM standing. */
export function makeAccount(overrides: Partial<AccountData> = {}): AccountData {
  return {
    id: 1,
    username: 'tester',
    display_name: 'Tester',
    last_login: null,
    email: 'tester@test.com',
    email_verified: true,
    can_create_characters: true,
    character_slots: { total: 4, used: 0, activity_total: 1, activity_used: 0, holders: [] },
    is_staff: false,
    is_gm: false,
    is_guide: false,
    available_characters: [],
    pending_applications: [],
    selected_entry_id: null,
    selected_entry: null,
    ...overrides,
  };
}

/** One of the player's own characters, wearing their primary face unless a test says otherwise. */
export function makeRosterEntry(overrides: Partial<MyRosterEntry> = {}): MyRosterEntry {
  const primaryPersonaId =
    overrides.primary_persona_id === undefined ? 7 : overrides.primary_persona_id;
  return {
    id: 1,
    name: 'Aria',
    character_id: 42,
    profile_picture_url: null,
    loan: null,
    npc_notes: null,
    is_crowd_voice: false,
    is_story_npc: false,
    primary_persona_id: primaryPersonaId,
    active_persona_id: primaryPersonaId,
    unread_narrative_count: 0,
    unread_direct: 0,
    has_ambient_unread: false,
    attention_as_of_id: 0,
    lifecycle_state: 'ALIVE',
    roster_type: 'Active',
    character_type: 'PC',
    activity_state: 'ACTIVE',
    activity_requirement: 'NONE',
    creation_provenance: 'player',
    thaw_available_at: null,
    session_count: 0,
    room_name: null,
    ...overrides,
  };
}

/** A face a character can present as; only a temporary face has a fake name by default. */
export function makeSwitchablePersona(
  overrides: Partial<SwitchablePersona> = {}
): SwitchablePersona {
  return {
    id: 7,
    name: 'Aria',
    persona_type: 'primary',
    is_fake_name: overrides.persona_type === 'temporary',
    thumbnail_url: null,
    thumbnail_media_url: null,
    guise_concept: '',
    guise_quote: '',
    guise_background: '',
    description: '',
    has_portrait: false,
    ...overrides,
  };
}

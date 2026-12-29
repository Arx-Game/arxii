import { apiFetch } from '@/evennia_replacements/api';

/** A `who` row: an online character's active-persona name + a coarse idle state. */
export interface WhoEntry {
  name: string;
  /** "" (active), "idle", or "away" — deliberately coarse (never exact minutes). */
  idle: string;
  /** The active persona's pk, for the persona menu (#4030). */
  persona_id: number;
}

/** Somebody on the where list, by the face they wear (#6062). */
export interface WherePerson {
  persona_id: number;
  name: string;
  first_name: string;
  is_friend: boolean;
}

/** A public room with people in it. Its name and its areas' names carry color codes. */
export interface WhereRoom {
  room_id: number;
  room_name: string;
  /** Outermost first. */
  areas: { id: number; name: string }[];
  people: WherePerson[];
}

export interface PresencePayload {
  who: WhoEntry[];
  where: WhereRoom[];
}

/** GET the online presence (who + where) for the game-view presence panel (#1463). */
export async function getPresence(): Promise<PresencePayload> {
  const res = await apiFetch('/api/areas/presence/');
  if (!res.ok) {
    throw new Error('Failed to load presence.');
  }
  return res.json() as Promise<PresencePayload>;
}

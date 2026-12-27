/**
 * Which side a row of a fight is on.
 *
 * A fight can hold a player twice: as a participant, and as an opponent somebody else strikes
 * (the player's body). A duel does that to both players, and a cast at a player does it to
 * that player.
 */

import type { Opponent, Participant } from './types';

export type Side = 'ally' | 'enemy';

/**
 * Whether an opponent row is this participant's body. A duel names the participant. A cast
 * does not, so its body is known by the face the server shows on both rows.
 */
function isBodyOf(opponent: Opponent, participant: Participant): boolean {
  if (opponent.status === 'removed') return false;
  return (
    opponent.mirrors_participant_id === participant.id ||
    (participant.persona_id != null && opponent.persona_id === participant.persona_id)
  );
}

/** The participant this opponent row is the body of, if it is one. */
export function fighterOf(
  opponent: Opponent,
  participants: Participant[]
): Participant | undefined {
  return participants.find((p) => isBodyOf(opponent, p));
}

export function sideOfOpponent(opponent: Opponent): Side {
  return opponent.allegiance === 'ally' ? 'ally' : 'enemy';
}

/** The colour on the map: a player with a body is an enemy, unless that player is the viewer. */
export function sideOfParticipant(
  participant: Participant,
  opponents: Opponent[],
  viewerId: number | null
): Side {
  if (participant.id === viewerId) return 'ally';
  return opponents.some((o) => isBodyOf(o, participant)) ? 'enemy' : 'ally';
}

/**
 * The participants a fighter may guard and heal, the viewer included: everybody but a duel's
 * rival. A player a cast struck is one of them, for the friends who join to help.
 */
export function ownSide(
  participants: Participant[],
  opponents: Opponent[],
  viewerId: number | null
): Participant[] {
  const duelists = new Set(opponents.map((o) => o.mirrors_participant_id));
  return participants.filter((p) => p.id === viewerId || !duelists.has(p.id));
}

/** The opponents a fighter may aim at: every one but their own body. */
export function targetsFor(opponents: Opponent[]): Opponent[] {
  return opponents.filter((o) => !o.is_viewer);
}

/**
 * The health the panel shows for a participant. A duel lowers the health on the body and never
 * the character's own.
 */
export function shownHealth(
  participant: Participant,
  opponents: Opponent[]
): { health: number | null; max_health: number | null } {
  const duelBody = opponents.find((o) => o.mirrors_participant_id === participant.id);
  const { health, max_health } = duelBody ?? participant;
  return { health, max_health };
}

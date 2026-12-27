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
 * Whether an opponent row is this participant's body. The server marks the viewer's own. A
 * duel names the participant. A cast does not, so the body of anybody else is known by the
 * face the server shows on both rows.
 */
function isBodyOf(opponent: Opponent, participant: Participant, viewerId: number | null): boolean {
  if (opponent.status === 'removed') return false;
  if (opponent.is_viewer) return participant.id === viewerId;
  return (
    opponent.mirrors_participant_id === participant.id ||
    (participant.persona_id != null && opponent.persona_id === participant.persona_id)
  );
}

/** The participant this opponent row is the body of, if it is one. */
export function fighterOf(
  opponent: Opponent,
  participants: Participant[],
  viewerId: number | null
): Participant | undefined {
  return participants.find((p) => isBodyOf(opponent, p, viewerId));
}

/**
 * A companion or a summon is stored as an ally, whoever it belongs to. In a duel only the
 * viewer's own is on the viewer's side.
 */
export function sideOfOpponent(opponent: Opponent, opponents: Opponent[]): Side {
  if (opponent.allegiance !== 'ally') return 'enemy';
  const isDuel = opponents.some((o) => o.mirrors_participant_id != null);
  return opponent.belongs_to_viewer || !isDuel ? 'ally' : 'enemy';
}

/** The colour on the map: a player with a body is an enemy, unless that player is the viewer. */
export function sideOfParticipant(
  participant: Participant,
  opponents: Opponent[],
  viewerId: number | null
): Side {
  if (participant.id === viewerId) return 'ally';
  return opponents.some((o) => isBodyOf(o, participant, viewerId)) ? 'enemy' : 'ally';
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

interface Pool {
  health: number | null;
  max_health: number | null;
}

function share({ health, max_health }: Pool): number | null {
  return health === null || !max_health ? null : health / max_health;
}

/**
 * The health the panel shows for a participant. Somebody with a body can be beaten through it or
 * through the character: a blow in a duel lowers the body, and what a duelist's own blow costs
 * them lowers the character. So the panel shows the one with less left. The server hides the
 * health of somebody else's character, and then nobody can say which is lower. A duel shows the
 * body's there. A player a cast struck shows none.
 */
export function shownHealth(
  participant: Participant,
  opponents: Opponent[],
  viewerId: number | null
): Pool {
  const body = opponents.find((o) => isBodyOf(o, participant, viewerId));
  const own = share(participant);
  const onBody = body ? share(body) : null;
  const useBody =
    own === null ? body?.mirrors_participant_id != null : onBody !== null && onBody < own;
  const shown = body && useBody ? body : participant;
  return { health: shown.health, max_health: shown.max_health };
}

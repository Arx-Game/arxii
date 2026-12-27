/**
 * Who stands on which side for one fighter.
 *
 * A duel between players holds each duelist twice: as a participant, and as the opponent the
 * other one strikes (`Opponent.mirrors_participant_id`). In any other fight these two change
 * nothing.
 */

import type { Opponent, Participant } from './types';

/** The opponents without the viewer's own body. Somebody who only watches sees them all. */
export function opponentsFacing(opponents: Opponent[], viewerId: number | null): Opponent[] {
  if (viewerId === null) return opponents;
  return opponents.filter((o) => o.mirrors_participant_id !== viewerId);
}

/** The participants on the viewer's side, the viewer included: the other duelist is not. */
export function ownSide(
  participants: Participant[],
  opponents: Opponent[],
  viewerId: number | null
): Participant[] {
  const duelists = new Set(opponents.map((o) => o.mirrors_participant_id));
  return participants.filter((p) => p.id === viewerId || !duelists.has(p.id));
}

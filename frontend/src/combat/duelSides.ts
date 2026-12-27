/**
 * Who a fighter may pick as a target and as an ally.
 *
 * A fight can hold a player twice: as a participant, and as an opponent somebody else strikes.
 * A duel does that to both players, and a cast at a player does it to that player.
 */

import type { Opponent, Participant } from './types';

/** The opponents a fighter may aim at: every one but their own body. */
export function targetsFor(opponents: Opponent[]): Opponent[] {
  return opponents.filter((o) => !o.is_viewer);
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

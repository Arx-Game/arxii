import { toast } from 'sonner';
import type { NavigateFunction } from 'react-router-dom';
import type { MyRosterEntry } from '@/roster/types';
import type { AppDispatch } from '@/store/store';
import { myRosterEntry, switchTabCharacter } from '@/store/switchTabCharacter';
import { readAgain } from '@/lib/readAgain';
import { queryClient } from '@/queryClient';
import { readSwapAgain, tradeKeys } from '@/trade/queries';
import type { TradeStatus } from '@/trade/api';

/**
 * Payload for the ``trade_state`` WS message (``TradeStatePayload`` in
 * ``src/web/webclient/message_types.py``). Hand-authored mirror of the backend dataclass.
 */
export interface TradeStatePayload {
  session_id: number;
  status: TradeStatus;
  /** The face proposing, on a new proposal to this character; empty on every other frame. */
  offered_by: string;
}

/**
 * A trade of this character's changed and committed (#5758): read it again, and once it is
 * done, everything the swap moved. A new proposal is also announced, wherever the player is,
 * with the way to it; the game page's `TradeWindow` takes the answer. The notice sits at the
 * top, clear of the line a player types on.
 */
export function handleTradeStatePayload(
  character: MyRosterEntry['name'],
  payload: TradeStatePayload,
  dispatch: AppDispatch,
  navigate: NavigateFunction,
  connect: (name: MyRosterEntry['name']) => unknown
) {
  readAgain(queryClient, tradeKeys.all);
  // The menu on the other side's name offers Trade only while none is open between them.
  readAgain(queryClient, ['persona-menu']);
  if (payload.status === 'completed') readSwapAgain(queryClient);
  const noticeId = `trade-${payload.session_id}`;
  if (payload.status !== 'proposed') toast.dismiss(noticeId);
  if (!payload.offered_by) return;
  toast(`${payload.offered_by} offers ${character} a trade`, {
    id: noticeId,
    position: 'top-center',
    action: {
      label: 'View',
      onClick: () => {
        const entry = myRosterEntry((each) => each.name === character);
        if (entry) void dispatch(switchTabCharacter(entry, connect));
        if (window.location.pathname !== '/game') navigate('/game');
      },
    },
  });
}

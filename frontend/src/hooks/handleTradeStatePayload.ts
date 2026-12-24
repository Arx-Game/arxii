import { toast } from 'sonner';
import type { NavigateFunction } from 'react-router-dom';
import type { MyRosterEntry } from '@/roster/types';
import type { AppDispatch } from '@/store/store';
import { writeTabIdentity } from '@/store/browsingIdentity';
import { setActiveSession, setBrowsingIdentity } from '@/store/gameSlice';
import { inventoryKeys } from '@/inventory/hooks/useInventory';
import { readAgain } from '@/lib/readAgain';
import { queryClient } from '@/queryClient';
import { tradeKeys } from '@/trade/queries';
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
  navigate: NavigateFunction
) {
  readAgain(queryClient, tradeKeys.all);
  if (payload.status === 'completed') {
    readAgain(queryClient, inventoryKeys.all);
    readAgain(queryClient, ['equipped']);
    readAgain(queryClient, ['status', 'purse']);
  }
  const noticeId = `trade-${payload.session_id}`;
  if (payload.status !== 'proposed') toast.dismiss(noticeId);
  if (!payload.offered_by) return;
  toast(`${payload.offered_by} offers ${character} a trade`, {
    id: noticeId,
    position: 'top-center',
    action: {
      label: 'View',
      onClick: () => {
        // The tab's identity goes with the character, as on a tab switch (#3479): the
        // window's reads are sent as whoever the tab names.
        const entry = queryClient
          .getQueryData<MyRosterEntry[]>(['my-roster-entries'])
          ?.find((each) => each.name === character);
        if (entry) {
          writeTabIdentity(entry);
          dispatch(setBrowsingIdentity(entry.id));
        }
        dispatch(setActiveSession(character));
        if (window.location.pathname !== '/game') navigate('/game');
      },
    },
  });
}

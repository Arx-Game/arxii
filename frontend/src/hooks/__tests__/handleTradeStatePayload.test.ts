import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { toast } from 'sonner';
import { handleTradeStatePayload } from '../handleTradeStatePayload';
import type { AppDispatch } from '@/store/store';
import { inventoryKeys } from '@/inventory/hooks/useInventory';
import { queryClient } from '@/queryClient';
import { readTabIdentity } from '@/store/browsingIdentity';
import { setActiveSession, setBrowsingIdentity } from '@/store/gameSlice';
import { tradeKeys } from '@/trade/queries';

vi.mock('sonner', () => ({
  toast: Object.assign(vi.fn(), { dismiss: vi.fn() }),
}));

/** What a page holds of a trade and of what it moves, read once and fresh. */
const HELD = {
  open: tradeKeys.open(100),
  inventory: inventoryKeys.inventory(100),
  equipped: inventoryKeys.equipped(100),
  purse: ['status', 'purse', 100],
};

function stale() {
  return Object.entries(HELD)
    .filter(([, key]) => queryClient.getQueryState(key)?.isInvalidated)
    .map(([name]) => name);
}

describe('handleTradeStatePayload', () => {
  /** Runs a thunk as the store would, for a session of Hobb's that is connected. */
  const dispatch = vi.fn((action: unknown): unknown =>
    typeof action === 'function'
      ? action(dispatch, () => ({ game: { sessions: { Hobb: { isConnected: true } } } }))
      : action
  );
  const navigate = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    Object.values(HELD).forEach((key) => queryClient.setQueryData(key, []));
  });
  afterEach(() => queryClient.clear());

  it('reads the trade again on any change, and takes the notice of the proposal away', () => {
    const payload = { session_id: 3, status: 'active', offered_by: '' } as const;
    handleTradeStatePayload('Hobb', payload, dispatch as unknown as AppDispatch, navigate, vi.fn());
    expect(stale()).toEqual(['open']);
    expect(toast).not.toHaveBeenCalled();
    expect(toast.dismiss).toHaveBeenCalledWith('trade-3');
  });

  it('reads both inventories and the purse again once the trade is done', () => {
    const payload = { session_id: 3, status: 'completed', offered_by: '' } as const;
    handleTradeStatePayload('Hobb', payload, dispatch as unknown as AppDispatch, navigate, vi.fn());
    expect(stale()).toEqual(['open', 'inventory', 'equipped', 'purse']);
  });

  it('announces a proposal and takes the player to the character it is for', () => {
    queryClient.setQueryData(['my-roster-entries'], [{ id: 5, name: 'Hobb', character_id: 100 }]);
    const payload = { session_id: 3, status: 'proposed', offered_by: 'Owl Mask' } as const;
    handleTradeStatePayload('Hobb', payload, dispatch as unknown as AppDispatch, navigate, vi.fn());
    const [text, options] = vi.mocked(toast).mock.calls[0];
    expect(text).toBe('Owl Mask offers Hobb a trade');
    expect(options?.id).toBe('trade-3');
    (options?.action as unknown as { onClick: () => void }).onClick();
    expect(readTabIdentity()).toMatchObject({ entryId: 5, characterId: 100 });
    const actions = dispatch.mock.calls.filter(([action]) => typeof action !== 'function');
    expect(actions).toEqual([[setBrowsingIdentity(5)], [setActiveSession('Hobb')]]);
    expect(navigate).toHaveBeenCalledWith('/game');
  });
});

/** TradeWindow (#5758): which trades it shows, and who it says is not in the room. */

import { render, screen } from '@testing-library/react';
import { vi } from 'vitest';
import { TradeWindow } from '../TradeWindow';
import type { TradeSession } from '../../api';

const open = vi.fn();
vi.mock('../../queries', () => {
  const idle = () => ({ mutateAsync: vi.fn(), isPending: false });
  return {
    useOpenTradeSessions: () => ({ data: open() }),
    useTradeSession: (id: number) => ({
      data: open().find((session: TradeSession) => session.id === id),
    }),
    useAcceptTrade: idle,
    useStageTradeItem: idle,
    useUnstageTradeItem: idle,
    useSetTradeCoin: idle,
    useConfirmTrade: idle,
    useCancelTrade: idle,
  };
});
vi.mock('@/inventory/hooks/useInventory', () => ({ useInventory: () => ({ data: [] }) }));

const TRADE: TradeSession = {
  id: 3,
  viewer_is_initiator: false,
  initiator_name: 'Owl Mask',
  counterparty_name: 'Hobb',
  partner_persona_id: 7,
  status: 'active',
  initiator_confirmed: false,
  counterparty_confirmed: false,
  initiator_coppers: 0,
  counterparty_coppers: 0,
  item_stakes: [],
  created_at: '2026-12-24T00:00:00Z',
  resolved_at: null,
};
const person = (persona_id: number) => ({ name: 'a figure', thumbnail_url: null, persona_id });

describe('TradeWindow', () => {
  it('takes no room without an open trade', () => {
    open.mockReturnValue([]);
    const { container } = render(<TradeWindow characterId={100} present={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it.each([
    ['in the room', [person(7)], false],
    ['gone, or under another face', [person(8)], true],
    ['not known yet', null, false],
  ])('partner %s', (_when, present, away) => {
    open.mockReturnValue([TRADE]);
    render(<TradeWindow characterId={100} present={present} />);
    expect(screen.getByText('Trade with Owl Mask')).toBeInTheDocument();
    expect(screen.queryByText('Owl Mask is not here.') !== null).toBe(away);
  });
});

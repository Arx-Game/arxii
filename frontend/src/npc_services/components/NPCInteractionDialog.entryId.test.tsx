/**
 * #5593: NPCInteractionDialog names no character in its calls to startInteraction /
 * resolveOffer / endInteraction: `apiFetch` sends the tab's character as `X-Character-ID`.
 */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';

const startInteraction = vi.fn();
const resolveOffer = vi.fn();
const endInteraction = vi.fn();
vi.mock('../interaction', () => ({
  startInteraction: (...args: unknown[]) => startInteraction(...args),
  resolveOffer: (...args: unknown[]) => resolveOffer(...args),
  endInteraction: (...args: unknown[]) => endInteraction(...args),
}));

// The dialog reads the tab's character only to open the ritual form for her (#5603).
vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => ({ entryId: 5, name: 'Wren', entry: { character_id: 77 } }),
}));

import { NPCInteractionDialog } from './NPCInteractionDialog';

const OPEN_STATE = {
  closed: false,
  last_result_message: null,
  available_offers: [{ id: 44, label: 'Ask for work', kind: 'mission' }],
};

beforeEach(() => {
  vi.clearAllMocks();
  startInteraction.mockResolvedValue(OPEN_STATE);
  resolveOffer.mockResolvedValue({ ...OPEN_STATE, closed: true, available_offers: [] });
  endInteraction.mockResolvedValue({ ...OPEN_STATE, closed: true });
});

describe('NPCInteractionDialog acts as the tab character (#5593)', () => {
  it('starts the interaction and resolves offers with the bare ids', async () => {
    const user = userEvent.setup();
    render(
      <NPCInteractionDialog roleId={12} title="Old Marta" open onOpenChange={() => undefined} />
    );

    await waitFor(() => expect(startInteraction).toHaveBeenCalledWith(12));

    await user.click(await screen.findByRole('button', { name: /ask for work/i }));
    await waitFor(() => expect(resolveOffer).toHaveBeenCalledWith(44, false));
  });

  // Regression for #6119: the dialog could not accept a dangerous job.
  it('shows what a dangerous job puts at stake, then takes it', async () => {
    const user = userEvent.setup();
    resolveOffer.mockResolvedValueOnce({ ...OPEN_STATE, risk_warning: 'Lorem danger.' });
    render(
      <NPCInteractionDialog roleId={12} title="Old Marta" open onOpenChange={() => undefined} />
    );

    await user.click(await screen.findByRole('button', { name: /ask for work/i }));
    expect(await screen.findByText('Lorem danger.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Take the job' }));
    await waitFor(() => expect(resolveOffer).toHaveBeenLastCalledWith(44, true));
    expect(await screen.findByRole('button', { name: 'Done' })).toBeInTheDocument();
  });

  it('ends an abandoned interaction with no arguments', async () => {
    const onOpenChange = vi.fn();
    const { rerender } = render(
      <NPCInteractionDialog roleId={12} title="Old Marta" open onOpenChange={onOpenChange} />
    );
    await waitFor(() => expect(startInteraction).toHaveBeenCalled());

    // Radix close path goes through the dialog's own close handler; simulate
    // it directly via the Escape key on the open dialog.
    const user = userEvent.setup();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(endInteraction).toHaveBeenCalledWith());
    rerender(
      <NPCInteractionDialog
        roleId={12}
        title="Old Marta"
        open={false}
        onOpenChange={onOpenChange}
      />
    );
  });
});

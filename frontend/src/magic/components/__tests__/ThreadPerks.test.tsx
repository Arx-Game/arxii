/**
 * Thread perks screens (#4458): the panel's rows for an inactive perk and for a perk that
 * cannot be bought yet, the buy dialog's prefilled and refused states, and the refund dialog's
 * confirm and refusal. The magic API module is mocked with the serializers' own shapes
 * (OwnedThreadPerkSerializer, AvailableThreadPerkSerializer); the hooks and components are real.
 */

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { ApiError } from '@/lib/errors';
import type { AvailableThreadPerk, OwnedThreadPerk, ThreadPerkList } from '@/magic/types';
import { ThreadPerksPanel } from '../ThreadPerksPanel';
import { ThreadPerkBuyDialog } from '../ThreadPerkBuyDialog';
import { ThreadPerkRefundDialog } from '../ThreadPerkRefundDialog';

vi.mock('@/magic/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/magic/api')>()),
  getThreadPerks: vi.fn(),
  buyThreadPerk: vi.fn(),
  renameThreadPerk: vi.fn(),
  refundThreadPerk: vi.fn(),
  previewThreadPerk: vi.fn(),
}));

import * as api from '@/magic/api';

const owned = (overrides: Partial<OwnedThreadPerk> = {}): OwnedThreadPerk => ({
  holding_id: 11,
  perk_id: 5,
  staff_name: 'Small Stamina Perk',
  staff_description: 'What the perk usually looks like.',
  description_guidance: '',
  custom_name: '',
  custom_description: '',
  staff_look_text: '',
  staff_sight_text: '',
  custom_look_text: '',
  custom_sight_text: '',
  inherited_look_text: '',
  inherited_sight_text: '',
  shown_persona_ids: [],
  display_name: 'Small Stamina Perk',
  display_description: 'What the perk usually looks like.',
  resonance: null,
  affinity: null,
  effects: [],
  points_spent: 1,
  active: true,
  inactive_reason: '',
  requires_name: '',
  ...overrides,
});

const available = (overrides: Partial<AvailableThreadPerk> = {}): AvailableThreadPerk => ({
  perk_id: 7,
  staff_name: 'Capability Perk',
  staff_description: 'What this perk usually looks like.',
  description_guidance: 'Keep it to what the body can do.',
  resonance: null,
  affinity: null,
  cost: 6,
  can_buy: true,
  blocked_reason: '',
  effects: [],
  points_short: 0,
  resonance_points_needed: 0,
  resonance_points_have: 0,
  requires_name: '',
  requires_held: true,
  refunded_custom_name: '',
  refunded_custom_description: '',
  refunded_custom_look_text: '',
  refunded_custom_sight_text: '',
  staff_look_text: '',
  staff_sight_text: '',
  inherited_look_text: '',
  inherited_sight_text: '',
  ...overrides,
});

const listing = (overrides: Partial<ThreadPerkList> = {}): ThreadPerkList => ({
  points: { earned: 30, spent: 13, free: 17 },
  refund_ap_cost: 1,
  owned: [],
  available: [],
  ...overrides,
});

beforeEach(() => {
  vi.clearAllMocks();
});

describe('ThreadPerksPanel', () => {
  async function renderPanel(data: ThreadPerkList) {
    vi.mocked(api.getThreadPerks).mockResolvedValue(data);
    renderWithProviders(<ThreadPerksPanel threadId={3} characterSheetId={100} />);
    await screen.findByTestId('thread-perks-panel');
  }

  it('reads the list for the thread as its owner and shows the counters', async () => {
    await renderPanel(listing());
    expect(api.getThreadPerks).toHaveBeenCalledWith(3, 100);
    const counters = screen.getByTestId('thread-perk-points');
    expect(counters).toHaveTextContent('30 perk points earned');
    expect(counters).toHaveTextContent('13 perk points spent');
    expect(counters).toHaveTextContent('17 perk points free');
  });

  it('shows an inactive perk with its reason, its staff text beside her own, and its points', async () => {
    await renderPanel(
      listing({
        owned: [
          owned({
            custom_name: 'Ember Marrow',
            custom_description: 'Her own account of it.',
            display_name: 'Ember Marrow',
            display_description: 'Her own account of it.',
            resonance: { id: 2, name: 'Wildfire' },
            points_spent: 12,
            active: false,
            inactive_reason: 'This perk needs 8 points of Wildfire. This thread has 6 points.',
          }),
        ],
      })
    );
    const row = screen.getByTestId('thread-perk-owned-11');
    expect(screen.getByTestId('thread-perk-owned-title')).toHaveTextContent('Ember Marrow');
    expect(screen.getByTestId('thread-perk-staff-name')).toHaveTextContent(
      'Small Stamina Perk · 12 points'
    );
    expect(screen.getByTestId('thread-perk-staff-description')).toHaveTextContent(
      'What the perk usually looks like.'
    );
    expect(screen.getByTestId('thread-perk-custom-description')).toHaveTextContent(
      'Her own account of it.'
    );
    expect(row).toHaveTextContent('Inactive');
    expect(screen.getByTestId('thread-perk-inactive-reason')).toHaveTextContent(
      'This perk needs 8 points of Wildfire. This thread has 6 points.'
    );
    expect(screen.getByTestId('perk-tag-chip')).toHaveTextContent('Wildfire');
  });

  it('names what stands in the way of a perk and offers no Buy', async () => {
    await renderPanel(
      listing({
        available: [
          available({
            perk_id: 8,
            staff_name: 'Perk Of Tides',
            resonance: { id: 4, name: 'Tides' },
            resonance_points_needed: 10,
            resonance_points_have: 4,
            can_buy: false,
          }),
          available({
            perk_id: 9,
            staff_name: 'Costly Perk',
            cost: 20,
            points_short: 3,
            can_buy: false,
          }),
          available({
            perk_id: 10,
            staff_name: 'Better Perk',
            cost: 3,
            requires_name: 'Ember Marrow',
            requires_held: false,
            can_buy: false,
          }),
        ],
      })
    );
    expect(screen.getByTestId('thread-perk-available-8')).toHaveTextContent(
      'This perk needs 10 points of Tides. This thread has 4 points.'
    );
    expect(screen.getByTestId('thread-perk-available-9')).toHaveTextContent('3 perk points short.');
    expect(screen.getByTestId('thread-perk-available-10')).toHaveTextContent(
      'Requires Ember Marrow'
    );
    expect(screen.queryByRole('button', { name: 'Buy' })).not.toBeInTheDocument();
  });

  it('draws effect chips after the resonance chip on owned and available rows', async () => {
    await renderPanel(
      listing({
        owned: [owned({ effects: ['<check type> checks +2'] })],
        available: [
          available({
            resonance: { id: 4, name: 'Tides' },
            effects: ['<capability>', '<damage type> resistance +3'],
          }),
        ],
      })
    );
    const ownedRow = screen.getByTestId('thread-perk-owned-11');
    expect(within(ownedRow).getByTestId('perk-effect-chip')).toHaveTextContent(
      '<check type> checks +2'
    );
    const row = screen.getByTestId('thread-perk-available-7');
    const chips = within(row)
      .getAllByTestId(/perk-(tag|effect)-chip/)
      .map((chip) => chip.textContent);
    expect(chips).toEqual(['Tides', '<capability>', '<damage type> resistance +3']);
  });

  it('says why a perk is blocked and draws no Buy on it', async () => {
    await renderPanel(
      listing({
        available: [
          available({
            can_buy: false,
            blocked_reason: 'The Motif needs the Wolf facet for this perk.',
          }),
        ],
      })
    );
    expect(screen.getByTestId('thread-perk-blocked')).toHaveTextContent(
      'The Motif needs the Wolf facet for this perk.'
    );
    expect(screen.queryByRole('button', { name: 'Buy' })).not.toBeInTheDocument();
  });

  it('titles an upgrade with the text she wrote for the perk under it, without repeating staff', async () => {
    await renderPanel(
      listing({
        owned: [
          owned({
            holding_id: 21,
            staff_name: 'Better Small Perk',
            staff_description: 'Staff text for the upgrade.',
            display_name: 'Ember Marrow',
            display_description: 'She wrote this for the perk under it.',
          }),
          owned({ holding_id: 22 }),
        ],
      })
    );
    const upgrade = screen.getByTestId('thread-perk-owned-21');
    expect(within(upgrade).getByTestId('thread-perk-owned-title')).toHaveTextContent(
      'Ember Marrow'
    );
    expect(within(upgrade).getByTestId('thread-perk-staff-name')).toHaveTextContent(
      'Better Small Perk · 1 point'
    );
    expect(within(upgrade).getByTestId('thread-perk-custom-description')).toHaveTextContent(
      'She wrote this for the perk under it.'
    );
    // A perk with no text of her own titles itself with the staff name once, with no repeat
    // line for the staff description.
    const plain = screen.getByTestId('thread-perk-owned-22');
    expect(within(plain).getByTestId('thread-perk-staff-name')).toHaveTextContent(/^1 point$/);
    expect(within(plain).queryByTestId('thread-perk-custom-description')).not.toBeInTheDocument();
  });

  it('offers Buy on a perk that can be bought, with its cost', async () => {
    await renderPanel(listing({ available: [available()] }));
    const row = screen.getByTestId('thread-perk-available-7');
    expect(row).toHaveTextContent('6 points');
    await userEvent.click(screen.getByRole('button', { name: 'Buy' }));
    expect(await screen.findByTestId('thread-perk-dialog')).toBeInTheDocument();
  });
});

describe('ThreadPerkBuyDialog', () => {
  function renderDialog(target: Parameters<typeof ThreadPerkBuyDialog>[0]['target']) {
    const onOpenChange = vi.fn();
    renderWithProviders(
      <ThreadPerkBuyDialog
        threadId={3}
        characterSheetId={100}
        target={target}
        freePoints={17}
        open
        onOpenChange={onOpenChange}
      />
    );
    return onOpenChange;
  }

  it('starts filled with the text a refund kept and shows cost, free points and guidance', () => {
    renderDialog({
      kind: 'buy',
      perk: available({
        refunded_custom_name: 'Ember Marrow',
        refunded_custom_description: 'Kept from before.',
      }),
    });
    expect(screen.getByLabelText('Custom name')).toHaveValue('Ember Marrow');
    expect(screen.getByLabelText('Custom description')).toHaveValue('Kept from before.');
    expect(screen.getByTestId('thread-perk-guidance')).toHaveTextContent(
      'Keep it to what the body can do.'
    );
    expect(screen.getByText('Capability Perk')).toBeInTheDocument();
    expect(screen.getByRole('dialog')).toHaveTextContent('Costs 6 perk points');
    expect(screen.getByRole('dialog')).toHaveTextContent('17 perk points free');
  });

  it('draws the perk effects as chips above her two fields', () => {
    renderDialog({
      kind: 'buy',
      perk: available({ effects: ['<capability>', '<damage type> resistance +3'] }),
    });
    const chips = screen.getAllByTestId('perk-effect-chip').map((chip) => chip.textContent);
    expect(chips).toEqual(['<capability>', '<damage type> resistance +3']);
  });

  it('buys with the typed text and closes', async () => {
    vi.mocked(api.buyThreadPerk).mockResolvedValue({
      detail: 'Bought Ember Marrow.',
      holding_id: 12,
      perk_id: 7,
      thread_id: 3,
      points_spent: 6,
    });
    const onOpenChange = renderDialog({ kind: 'buy', perk: available() });
    await userEvent.type(screen.getByLabelText('Custom name'), 'Ember Marrow');
    await userEvent.click(screen.getByRole('button', { name: 'Buy' }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(api.buyThreadPerk).toHaveBeenCalledWith(100, {
      thread: 3,
      perk: 7,
      custom_name: 'Ember Marrow',
      custom_description: '',
    });
  });

  it('shows a too-long field under its field and a refusal in the dialog', async () => {
    vi.mocked(api.buyThreadPerk).mockRejectedValueOnce(
      new ApiError('custom_name: Ensure this field has no more than 80 characters.', {
        status: 400,
        fieldErrors: { custom_name: ['Ensure this field has no more than 80 characters.'] },
      })
    );
    renderDialog({ kind: 'buy', perk: available() });
    await userEvent.click(screen.getByRole('button', { name: 'Buy' }));
    expect(await screen.findByTestId('thread-perk-name-error')).toHaveTextContent(
      'Ensure this field has no more than 80 characters.'
    );
    expect(screen.queryByTestId('thread-perk-refusal')).not.toBeInTheDocument();
  });

  it('shows the refusal line when the server refuses the buy', async () => {
    vi.mocked(api.buyThreadPerk).mockRejectedValueOnce(
      new ApiError('The Motif needs the Wolf facet for this perk.', {
        status: 400,
        detail: 'The Motif needs the Wolf facet for this perk.',
      })
    );
    renderDialog({ kind: 'buy', perk: available() });
    await userEvent.click(screen.getByRole('button', { name: 'Buy' }));
    expect(await screen.findByTestId('thread-perk-refusal')).toHaveTextContent(
      'The Motif needs the Wolf facet for this perk.'
    );
  });

  // Regression for #5403.
  it.each([
    ['Look text', 'custom_look_text'],
    ['Sight text', 'custom_sight_text'],
  ])('clears the refusal under %s once the text changes (#5403)', async (label, field) => {
    const message = 'Braces take a slot or one verb.';
    vi.mocked(api.buyThreadPerk).mockRejectedValueOnce(
      new ApiError(`${field}: ${message}`, { status: 400, fieldErrors: { [field]: [message] } })
    );
    renderDialog({ kind: 'buy', perk: available() });
    await userEvent.type(screen.getByLabelText(label), 'A first line.');
    await userEvent.click(screen.getByRole('button', { name: 'Buy' }));
    expect(await screen.findByText(message)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(label), ' A second.');
    await waitFor(() => expect(screen.queryByText(message)).not.toBeInTheDocument());
  });

  // Regression for #5403.
  it('heads the preview "as the Stag", lowercasing a leading "The" (#5403)', async () => {
    vi.mocked(api.previewThreadPerk).mockResolvedValue({
      persona_name: 'The Stag',
      look_line: 'The Stag gleams.',
      sight_line: 'The Stag carries a slow white current.',
    });
    renderDialog({ kind: 'buy', perk: available({ staff_look_text: '{name} gleams.' }) });
    expect(await screen.findByText('Look text as the Stag')).toBeInTheDocument();
    expect(screen.getByText('Sight text as the Stag')).toBeInTheDocument();
  });

  it('edits a held perk: her own text starts in the fields and Save renames it', async () => {
    vi.mocked(api.renameThreadPerk).mockResolvedValue({
      detail: 'Saved Ember Marrow.',
      holding_id: 11,
      perk_id: 5,
      thread_id: 3,
    });
    const onOpenChange = renderDialog({
      kind: 'edit',
      perk: owned({ custom_name: 'Ember Marrow', custom_description: 'First draft.' }),
    });
    expect(screen.getByLabelText('Custom name')).toHaveValue('Ember Marrow');
    expect(screen.getByRole('dialog')).not.toHaveTextContent('Costs');
    await userEvent.clear(screen.getByLabelText('Custom description'));
    await userEvent.type(screen.getByLabelText('Custom description'), 'Second draft.');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(api.renameThreadPerk).toHaveBeenCalledWith(100, 11, {
      custom_name: 'Ember Marrow',
      custom_description: 'Second draft.',
    });
  });
});

describe('ThreadPerkRefundDialog', () => {
  function renderRefund(refundApCost = 1) {
    const onOpenChange = vi.fn();
    renderWithProviders(
      <ThreadPerkRefundDialog
        threadId={3}
        characterSheetId={100}
        perk={owned({ display_name: 'Ember Marrow', points_spent: 12 })}
        refundApCost={refundApCost}
        open
        onOpenChange={onOpenChange}
      />
    );
    return onOpenChange;
  }

  it('says how many points come back and refunds on confirm', async () => {
    vi.mocked(api.refundThreadPerk).mockResolvedValue({
      detail: '12 perk points come back',
      holding_id: 11,
      perk_id: 5,
      thread_id: 3,
      points_returned: 12,
    });
    const onOpenChange = renderRefund();
    expect(screen.getByRole('dialog')).toHaveTextContent('Refund Ember Marrow');
    expect(screen.getByTestId('thread-perk-refund-points')).toHaveTextContent(
      '12 perk points come back'
    );
    await userEvent.click(screen.getByTestId('thread-perk-refund-confirm'));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(api.refundThreadPerk).toHaveBeenCalledWith(100, 11);
  });

  it('shows the action point cost with its singular and plural, and no line at zero', () => {
    const { unmount } = renderWithProviders(
      <ThreadPerkRefundDialog
        threadId={3}
        characterSheetId={100}
        perk={owned()}
        refundApCost={1}
        open
        onOpenChange={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-perk-refund-cost')).toHaveTextContent('Costs 1 action point');
    unmount();
    renderWithProviders(
      <ThreadPerkRefundDialog
        threadId={3}
        characterSheetId={100}
        perk={owned()}
        refundApCost={2}
        open
        onOpenChange={vi.fn()}
      />
    );
    expect(screen.getByTestId('thread-perk-refund-cost')).toHaveTextContent(
      'Costs 2 action points'
    );
  });

  it('draws no cost line when a refund costs no action points', () => {
    renderRefund(0);
    expect(screen.queryByTestId('thread-perk-refund-cost')).not.toBeInTheDocument();
    expect(screen.getByTestId('thread-perk-refund-points')).toBeInTheDocument();
  });

  it("shows the server's refusal line in place of the points", async () => {
    vi.mocked(api.refundThreadPerk).mockRejectedValueOnce(
      new ApiError('A perk cannot be refunded during a scene.', {
        status: 400,
        detail: 'A perk cannot be refunded during a scene.',
      })
    );
    renderRefund();
    await userEvent.click(screen.getByTestId('thread-perk-refund-confirm'));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A perk cannot be refunded during a scene.'
    );
    expect(screen.queryByTestId('thread-perk-refund-points')).not.toBeInTheDocument();
    expect(screen.queryByTestId('thread-perk-refund-confirm')).not.toBeInTheDocument();
  });
});

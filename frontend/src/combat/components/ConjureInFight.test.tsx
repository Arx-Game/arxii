import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { ConjureInFight } from './ConjureInFight';

const shadow = {
  gift_id: 7,
  label: 'shadow',
  effective_cost: 3,
  already_present: false,
  can_conjure: true,
  cost_line: '3 anima',
  balance_line: 'Anima: 30 · after: 27',
};

describe('ConjureInFight', () => {
  it('says what conjuring costs and dispatches the registry action', async () => {
    const dispatchAction = vi
      .fn()
      .mockResolvedValue({ backend: 'registry', deferred: false, success: true, message: '' });
    render(
      <ConjureInFight
        offer={{ offers: [shadow], conjured_this_round: false }}
        isLocked={false}
        dispatchAction={dispatchAction}
      />
    );

    expect(screen.getByTestId('conjure-cost')).toHaveTextContent('3 anima');
    await userEvent.click(screen.getByTestId('conjure-button'));

    expect(dispatchAction).toHaveBeenCalledWith({
      ref: { backend: 'registry', registry_key: 'conjure_substance' },
      kwargs: { gift_id: 7, confirm_soulfray_risk: false },
    });
  });

  it('is spent once this round, and asks once past the soulfray warning', async () => {
    const { rerender } = render(
      <ConjureInFight
        offer={{ offers: [shadow], conjured_this_round: true }}
        isLocked={false}
        dispatchAction={vi.fn()}
      />
    );
    expect(screen.getByTestId('conjure-button')).toBeDisabled();

    const dispatchAction = vi
      .fn()
      .mockResolvedValue({ backend: 'registry', deferred: false, success: true, message: '' })
      .mockResolvedValueOnce({
        backend: 'registry',
        deferred: false,
        success: false,
        message: 'Conjuring shadow will cost 3 anima and may worsen your condition.',
        data: { needs_soulfray_confirm: true },
      });
    rerender(
      <ConjureInFight
        offer={{ offers: [shadow], conjured_this_round: false }}
        isLocked={false}
        dispatchAction={dispatchAction}
      />
    );
    await userEvent.click(screen.getByTestId('conjure-button'));
    await userEvent.click(await screen.findByText('Conjure it anyway'));

    expect(dispatchAction).toHaveBeenLastCalledWith({
      ref: { backend: 'registry', registry_key: 'conjure_substance' },
      kwargs: { gift_id: 7, confirm_soulfray_risk: true },
    });
  });
});

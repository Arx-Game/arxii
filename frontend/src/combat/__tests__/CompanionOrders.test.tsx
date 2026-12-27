import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/lib/errors';
import { CompanionOrders } from '../sections/CompanionOrders';
import { makeEncounter, makeOpponent, makeParticipant } from '@/test/utils/encounterFixtures';

const { mutateAsync } = vi.hoisted(() => ({ mutateAsync: vi.fn() }));

vi.mock('@/companions/queries', () => ({
  useMyCompanions: () => ({
    data: [
      {
        id: 7,
        name: 'Ash',
        archetype: { name: 'Direwolf' },
        objectdb_id: 11,
      },
    ],
  }),
}));

vi.mock('../queries', () => ({
  useRegistryDispatch: () => ({ mutateAsync, isPending: false }),
}));

const encounter = makeEncounter({
  id: 3,
  round_number: 2,
  opponents: [
    makeOpponent({ id: 22, objectdb_id: 11, name: 'Goblin' }),
    makeOpponent({ id: 23, objectdb_id: 12, name: 'Ogre' }),
  ],
  participants: [makeParticipant({ id: 4, character_name: 'Mira' })],
  companion_orders: [
    {
      companion_id: 7,
      companion_name: 'Ash',
      order_kind: 'attack_target',
      target_opponent_id: 22,
      defending_participant_id: null,
    },
  ],
});

describe('CompanionOrders', () => {
  beforeEach(() => {
    mutateAsync.mockReset();
    mutateAsync.mockResolvedValue({ success: true, message: 'Order accepted.' });
  });

  it('highlights the saved order and offers reset for a draft change', async () => {
    const user = userEvent.setup();
    render(<CompanionOrders encounter={encounter} encounterId={3} characterId={9} />);

    expect(screen.getByTestId('companion-attack_target-7')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('companion-hold-7')).toHaveAttribute('aria-pressed', 'false');

    await user.click(screen.getByTestId('companion-defend_ally-7'));
    expect(screen.getByTestId('companion-reset-7')).toBeInTheDocument();

    await user.click(screen.getByTestId('companion-reset-7'));
    expect(screen.getByTestId('companion-attack_target-7')).toHaveAttribute('aria-pressed', 'true');
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it('sends a companion in a duel at the rival and never at its owner', async () => {
    const user = userEvent.setup();
    const duel = makeEncounter({
      participants: [
        makeParticipant({ id: 4, character_sheet_id: 9, character_name: 'Mira' }),
        makeParticipant({ id: 5, character_sheet_id: null, character_name: 'Tobias' }),
      ],
      opponents: [
        makeOpponent({ id: 20, name: 'Mira', mirrors_participant_id: 4, is_viewer: true }),
        makeOpponent({ id: 21, name: 'Tobias', mirrors_participant_id: 5 }),
        makeOpponent({ id: 22, objectdb_id: 11, name: 'Ash', allegiance: 'ally' }),
      ],
    });
    render(<CompanionOrders encounter={duel} encounterId={3} characterId={9} />);

    await user.click(screen.getByTestId('companion-attack_target-7'));
    await user.click(screen.getByRole('combobox'));
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['Tobias']);
    await user.keyboard('{Escape}');

    await user.click(screen.getByTestId('companion-defend_ally-7'));
    await user.click(screen.getByRole('combobox'));
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['Mira']);
  });

  it('dispatches Hold immediately through the registry seam', async () => {
    const user = userEvent.setup();
    render(<CompanionOrders encounter={encounter} encounterId={3} characterId={9} />);

    await user.click(screen.getByTestId('companion-hold-7'));
    expect(mutateAsync).toHaveBeenCalledWith({
      registryKey: 'order_companion',
      kwargs: { companion_id: 7, order_kind: 'hold' },
    });
  });

  it.each([
    [
      new ApiError('The dead cannot do that.', {
        status: 400,
        detail: 'The dead cannot do that.',
      }),
      'The dead cannot do that.',
    ],
    [new TypeError('Failed to fetch'), 'The companion order could not be sent.'],
  ])('shows the sentence for a request that fails with %s', async (failure, sentence) => {
    mutateAsync.mockRejectedValue(failure);
    const user = userEvent.setup();
    render(<CompanionOrders encounter={encounter} encounterId={3} characterId={9} />);

    await user.click(screen.getByTestId('companion-hold-7'));

    expect(await screen.findByText(sentence)).toBeInTheDocument();
  });
});

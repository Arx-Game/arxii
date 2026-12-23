import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { store } from '@/store/store';
import { dismissRoulette, enqueueRoulette, setRouletteLanded } from '@/store/rouletteSlice';
import type { CheckWheelPayload } from '@/checks/types';
import { EncounterOutcomeBanner } from '../EncounterOutcomeBanner';
import { makeCheckWheel } from '@/test/utils/checkFixtures';

const WHEEL: CheckWheelPayload = makeCheckWheel();

describe('EncounterOutcomeBanner', () => {
  it('renders the outcome label', () => {
    render(<EncounterOutcomeBanner outcome="victory" />);

    expect(screen.getByRole('status')).toHaveTextContent('Victory');
  });

  // #2197: the "Return to Scene" link was removed — the banner now renders
  // inline on the scene page itself (CombatRail), so it would have been
  // self-referential.
  it('does not render a Return to Scene link', () => {
    render(<EncounterOutcomeBanner outcome="defeat" />);

    expect(screen.queryByRole('link', { name: /return to scene/i })).not.toBeInTheDocument();
  });

  describe('while a wheel spins', () => {
    afterEach(() => {
      act(() => {
        while (store.getState().roulette.current) store.dispatch(dismissRoulette());
      });
    });

    // Regression for #5373.
    it('shows no verdict until the wheel lands', () => {
      act(() => {
        store.dispatch(enqueueRoulette(WHEEL));
      });

      render(<EncounterOutcomeBanner outcome="victory" />);
      expect(screen.queryByText('Victory')).toBeNull();

      act(() => {
        store.dispatch(setRouletteLanded(true));
      });
      expect(screen.getByRole('status')).toHaveTextContent('Victory');
    });
  });
});

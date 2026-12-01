import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { store } from '@/store/store';
import { dismissRoulette, enqueueRoulette, setRouletteLanded } from '@/store/rouletteSlice';
import type { CheckWheelPayload } from '@/checks/types';
import { EncounterOutcomeBanner } from '../EncounterOutcomeBanner';

const WHEEL: CheckWheelPayload = {
  title: '<Wheel>',
  roller_name: '<Roller>',
  roller_persona_id: 1,
  check_name: '<Check>',
  difficulty_word: null,
  rank_gap: null,
  levels: [
    { success_level: 1, name: '<Good>', weight: 1000, percent: 100, can_kill: false, outcomes: [] },
  ],
  landed_level: 1,
  landed_outcome_index: null,
  revealed_label: null,
  discovery: null,
};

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

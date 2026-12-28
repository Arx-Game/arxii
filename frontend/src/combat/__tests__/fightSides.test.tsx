/**
 * Who the fight panel puts on which side, and whose health it shows.
 */

import { render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { configureStore } from '@reduxjs/toolkit';
import { Provider } from 'react-redux';
import { describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';

import { deepLinkModalSlice } from '@/store/deepLinkModalSlice';
import { makeEncounter, makeOpponent, makeParticipant } from '@/test/utils/encounterFixtures';
import { CombatantsList } from '../sections/CombatantsList';
import { VitalPools } from '../sections/VitalPools';

vi.mock('@/magic/queries', () => ({
  useCharacterAnima: () => ({ data: undefined, isLoading: false }),
}));

function Wrapper({ children }: { children: ReactNode }) {
  const store = configureStore({ reducer: { deepLinkModal: deepLinkModalSlice.reducer } });
  return (
    <Provider store={store}>
      <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
    </Provider>
  );
}

/** Wynn is losing: her body in the duel is at 12, her own health is untouched. */
const DUEL = makeEncounter({
  encounter_type: 'duel',
  participants: [
    makeParticipant({ id: 5, character_sheet_id: 10, health: 50, max_health: 50 }),
    makeParticipant({ id: 6, character_sheet_id: null, health: null, max_health: null }),
  ],
  opponents: [
    makeOpponent({
      id: 11,
      mirrors_participant_id: 5,
      health: 12,
      max_health: 50,
      is_viewer: true,
    }),
    makeOpponent({ id: 12, mirrors_participant_id: 6, health: 44, max_health: 50 }),
  ],
});

describe('fight panel sides and health', () => {
  // Regression for #5991.
  it('shows the health of the duel among a duelist own pools', () => {
    render(<VitalPools encounter={DUEL} characterId={10} characterSheetId={10} />, {
      wrapper: Wrapper,
    });
    expect(screen.getByTestId('vital-health-bar')).toHaveTextContent('12 / 50');
  });

  // Regression for #5991. A bare-handed blow at a tougher rival costs the character's own health.
  it('shows a duelist the own health when that is the lower one', () => {
    const [wynn, rival] = DUEL.participants;
    const hurt = { ...DUEL, participants: [{ ...wynn, health: 7 }, rival] };
    render(<VitalPools encounter={hurt} characterId={10} characterSheetId={10} />, {
      wrapper: Wrapper,
    });
    expect(screen.getByTestId('vital-health-bar')).toHaveTextContent('7 / 50');
  });

  // Regression for #5991.
  it('shows the health of the duel in each row under Players', () => {
    render(<CombatantsList encounter={DUEL} characterId={10} />, { wrapper: Wrapper });
    expect(screen.getByTestId('participant-row-5')).toHaveTextContent('12/50');
    expect(screen.getByTestId('participant-row-6')).toHaveTextContent('44/50');
  });

  // Regression for #5991.
  it('lists a companion who fights for the players under Allies', () => {
    const fight = makeEncounter({
      participants: [makeParticipant({ id: 5 })],
      opponents: [
        makeOpponent({ id: 11, name: 'Bog Knight' }),
        makeOpponent({ id: 13, name: 'Ash', allegiance: 'ally' }),
      ],
    });
    render(<CombatantsList encounter={fight} characterId={10} />, { wrapper: Wrapper });
    const under = (heading: string) =>
      within(screen.getByText(heading, { selector: 'p' }).parentElement as HTMLElement);
    expect(under('Allies').getByText('Ash')).toBeInTheDocument();
    expect(under('Opponents').queryByText('Ash')).not.toBeInTheDocument();
    expect(under('Opponents').getByText('Bog Knight')).toBeInTheDocument();
  });

  // Regression for #5991.
  it('lists the companion of a duel rival under Opponents, and the own one under Allies', () => {
    const fight = {
      ...DUEL,
      opponents: [
        ...DUEL.opponents,
        makeOpponent({ id: 13, name: 'Ash', allegiance: 'ally', belongs_to_viewer: true }),
        makeOpponent({ id: 14, name: 'Fang', allegiance: 'ally' }),
      ],
    };
    render(<CombatantsList encounter={fight} characterId={10} />, { wrapper: Wrapper });
    const under = (heading: string) =>
      within(screen.getByText(heading, { selector: 'p' }).parentElement as HTMLElement);
    expect(under('Allies').getByText('Ash')).toBeInTheDocument();
    expect(under('Allies').queryByText('Fang')).not.toBeInTheDocument();
    expect(under('Opponents').getByText('Fang')).toBeInTheDocument();
  });

  // Regression for #5991. Blows at a player whom a cast struck lower the body, and those of an
  // NPC lower the character. Either one beats them.
  it.each([
    ['the body', 8, 50, '8 / 50'],
    ['the character', 40, 12, '12 / 50'],
  ])('shows a struck player the lower health, on %s', (_where, onBody, own, shown) => {
    const fight = makeEncounter({
      participants: [
        makeParticipant({
          id: 5,
          character_sheet_id: 10,
          persona_id: 90,
          health: own,
          max_health: 50,
        }),
      ],
      opponents: [
        makeOpponent({ id: 11, persona_id: 90, health: onBody, max_health: 50, is_viewer: true }),
      ],
    });
    render(<VitalPools encounter={fight} characterId={10} characterSheetId={10} />, {
      wrapper: Wrapper,
    });
    expect(screen.getByTestId('vital-health-bar')).toHaveTextContent(shown);
  });

  // Regression for #5991. The server hides a character's health from other players, and a body
  // that a cast made starts at full health.
  it("shows a friend no health for a struck player, whose character's is hidden", () => {
    const fight = makeEncounter({
      participants: [
        makeParticipant({ id: 5, character_sheet_id: 10 }),
        makeParticipant({
          id: 6,
          character_sheet_id: null,
          persona_id: 90,
          health: null,
          max_health: null,
        }),
      ],
      opponents: [makeOpponent({ id: 12, persona_id: 90, health: 50, max_health: 50 })],
    });
    render(<CombatantsList encounter={fight} characterId={10} />, { wrapper: Wrapper });
    expect(screen.getByTestId('participant-row-6')).not.toHaveTextContent('50/50');
    expect(screen.getByTestId('opponent-row-12')).toHaveTextContent('50/50');
  });

  // Regression for #5991. The server stops sending the face on a body after a change of face.
  it('still knows the body of a struck viewer who has changed face', () => {
    const fight = makeEncounter({
      participants: [
        makeParticipant({
          id: 5,
          character_sheet_id: 10,
          persona_id: 91,
          health: 40,
          max_health: 50,
        }),
      ],
      opponents: [
        makeOpponent({ id: 11, persona_id: null, health: 8, max_health: 50, is_viewer: true }),
      ],
    });
    render(<VitalPools encounter={fight} characterId={10} characterSheetId={10} />, {
      wrapper: Wrapper,
    });
    expect(screen.getByTestId('vital-health-bar')).toHaveTextContent('8 / 50');
  });

  // Regression for #5991. A cast at one player says nothing about the companion of another.
  it('leaves the companion of a third player under Allies after a cast at a friend', () => {
    const fight = makeEncounter({
      participants: [
        makeParticipant({ id: 5, character_sheet_id: 10, character_name: 'Aerande' }),
        makeParticipant({ id: 6, character_sheet_id: null, persona_id: 90 }),
      ],
      opponents: [
        makeOpponent({ id: 11, name: 'Brute' }),
        makeOpponent({ id: 12, name: 'Tobias', persona_id: 90 }),
        makeOpponent({ id: 13, name: 'Ash', allegiance: 'ally' }),
      ],
    });
    render(<CombatantsList encounter={fight} characterId={10} />, { wrapper: Wrapper });
    const allies = screen.getByText('Allies', { selector: 'p' }).parentElement as HTMLElement;
    expect(within(allies).getByText('Ash')).toBeInTheDocument();
  });
});

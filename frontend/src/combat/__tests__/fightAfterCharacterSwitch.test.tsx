/**
 * One player with two characters in the same fight or battle, in one tab: what they chose or
 * finished as the first character does not stay on the panel of the second.
 *
 * The panels, their hooks and the store are real; only `apiFetch` answers.
 */

import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { Provider } from 'react-redux';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { BattleActionPanel } from '@/battles/components/BattleActionPanel';
import type { BattleDetail } from '@/battles/types';
import { apiFetch } from '@/evennia_replacements/api';
import { setAccount } from '@/store/authSlice';
import { setActiveSession, startSession } from '@/store/gameSlice';
import { store } from '@/store/store';
import { mockAccount } from '@/test/mocks/account';
import { CombatPickProvider } from '../CombatPickContext';
import { CombatRail } from '../components/CombatRail';
import { useCombatPick } from '../combatPick';

vi.mock('@/evennia_replacements/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/evennia_replacements/api')>()),
  apiFetch: vi.fn(),
}));

const MIRA = { id: 1, name: 'Mira', character_id: 100, primary_persona_id: 11 };
const TOMAS = { id: 2, name: 'Tomas', character_id: 101, primary_persona_id: 12 };

const json = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });

const seat = (id: number, who: typeof MIRA) => ({
  id,
  character_sheet_id: who.character_id,
  character_name: who.name,
  status: 'active',
  active_conditions: [],
});

const fight = {
  id: 7,
  scene: 1,
  encounter_type: 'open_encounter',
  status: 'declaring',
  pace_mode: 'ready',
  round_number: 1,
  is_participant: true,
  participants: [seat(1, MIRA), seat(2, TOMAS)],
  opponents: [],
  current_round_actions: [],
  clashes: [],
  engagement_locks: [],
  marks: [],
  pending_attacks: [],
  position_adjacency: [],
  position_nodes: [],
  position_edges: [],
  held_positions: [],
  volatile_objects: [],
};

function answer(encounter: object) {
  vi.mocked(apiFetch).mockImplementation(async (url, options) => {
    if (options?.method === 'POST') return json({ success: true, message: 'Done.' });
    if (url === '/api/roster/entries/mine/') return json([MIRA, TOMAS]);
    if (url === '/api/combat/7/') return json(encounter);
    if (url.includes('/castable')) return json([]);
    if (/conditions|resonances|combos/.test(url)) return json([]);
    return json({ results: [] });
  });
}

function show(page: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <Provider store={store}>
      <QueryClientProvider client={client}>
        <MemoryRouter>{page}</MemoryRouter>
      </QueryClientProvider>
    </Provider>
  );
}

/** The map in small: it picks a place, and says which one is picked. */
function MapPick() {
  const { castPosition, setCastPosition } = useCombatPick();
  return (
    <button type="button" onClick={() => setCastPosition({ destinationId: 4 })}>
      Picked place: {castPosition.destinationId ?? 'none'}
    </button>
  );
}

const rail = (
  <CombatPickProvider encounterId={7}>
    <MapPick />
    <CombatRail sceneId={1} encounterId={7} />
  </CombatPickProvider>
);

/** Wait until the panel asks the server as `who`. */
const actsAs = (who: typeof MIRA) =>
  waitFor(() =>
    expect(vi.mocked(apiFetch).mock.calls.map(([url]) => url)).toContainEqual(
      expect.stringContaining(`/characters/${who.character_id}/`)
    )
  );

async function play(who: typeof MIRA) {
  act(() => void store.dispatch(setActiveSession(who.name)));
  await actsAs(who);
}

describe('the panel after the tab changes its character', () => {
  beforeEach(() => {
    vi.mocked(apiFetch).mockReset();
    store.dispatch(setAccount(mockAccount));
    store.dispatch(startSession(TOMAS.name));
    store.dispatch(startSession(MIRA.name));
    store.dispatch(setActiveSession(MIRA.name));
  });

  // Regression for a second character locked out of the round once the first had submitted.
  it('lets the second character declare when the first is ready', async () => {
    answer(fight);
    show(rail);
    await actsAs(MIRA);
    await userEvent.click(await screen.findByRole('button', { name: 'Submit and mark ready' }));
    expect(await screen.findByTestId('ready-badge')).toBeInTheDocument();

    await play(TOMAS);

    await waitFor(() => expect(screen.queryByTestId('ready-badge')).not.toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Submit and mark ready' })).toBeEnabled();
  });

  // Regression for the risk warning of a lethal duel hidden from a character who had not read it.
  it('asks the second character to acknowledge the risk too', async () => {
    answer({ ...fight, encounter_type: 'duel', is_lethal: true });
    show(rail);
    await actsAs(MIRA);
    await userEvent.click(await screen.findByTestId('duel-acknowledge-risk-btn'));
    await waitFor(() =>
      expect(screen.queryByTestId('duel-acknowledge-risk-btn')).not.toBeInTheDocument()
    );

    await play(TOMAS);

    expect(await screen.findByTestId('duel-acknowledge-risk-btn')).toBeInTheDocument();
  });

  // Regression for a place picked for one character's technique that rode the other's.
  it('forgets the place picked on the map', async () => {
    answer(fight);
    show(rail);
    await actsAs(MIRA);
    await screen.findByRole('button', { name: 'Submit and mark ready' });
    await userEvent.click(screen.getByRole('button', { name: /Picked place/ }));
    expect(screen.getByText('Picked place: 4')).toBeInTheDocument();

    await play(TOMAS);

    expect(await screen.findByText('Picked place: none')).toBeInTheDocument();
  });

  // Regression for a battle action chosen for one character that stayed for the other.
  it('starts the battle action of the second character afresh', async () => {
    answer(fight);
    const mine = { id: 1, side_id: 1, is_mine: true, status: 'active', persona: { id: 11 } };
    const detail = {
      id: 3,
      units: [],
      places: [],
      participants: [mine],
      round: { status: 'declaring' },
    } as unknown as BattleDetail;
    show(<BattleActionPanel sceneId={1} battle={{ id: 3 }} detail={detail} />);
    const kind = () => screen.getByTestId<HTMLSelectElement>('battle-declaration-kind');
    await screen.findByTestId('battle-declaration-section');
    await userEvent.selectOptions(kind(), 'rally');
    expect(kind()).toHaveValue('rally');

    act(() => void store.dispatch(setActiveSession(TOMAS.name)));

    await waitFor(() => expect(kind()).toHaveValue('strike'));
  });
});

/**
 * A voyage's leader is a persona, and the panel is given a character: the two numbers differ.
 * Found by playing: the leader read "Waiting for the leader to depart…" and had no button.
 * The network answers; everything else is the real component, store and queries.
 */
import { QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import { Provider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { queryClient } from '@/queryClient';
import { setAccount } from '@/store/authSlice';
import { resetGame } from '@/store/gameSlice';
import { store } from '@/store/store';
import { VoyagePanel } from './VoyagePanel';
import { makeAccount, makeRosterEntry } from '@/test/utils/accountFixtures';

const CHARACTER_ID = 38;
const PERSONA_ID = 3;
const OTHER_PERSONA_ID = 2;

const MINE = makeRosterEntry({
  id: 9,
  name: 'Isaura',
  character_id: CHARACTER_ID,
  primary_persona_id: PERSONA_ID,
});

let leaderId: number;
let status: 'DRAFT' | 'IN_TRANSIT';

function server(input: RequestInfo | URL): Promise<Response> {
  const path = new URL(String(input), 'http://localhost').pathname;
  const body: Record<string, unknown> = {
    '/api/roster/entries/mine/': [MINE],
    '/api/travel/voyages/': [
      {
        id: 1,
        leader_id: leaderId,
        leader_name: 'Isaura',
        status,
        destination_name: 'Far Harbor',
        travel_method_name: 'Ferry',
        current_leg_index: 0,
        route_hubs: [1, 2],
        participants: [],
      },
    ],
  };
  return Promise.resolve(
    new Response(JSON.stringify(body[path] ?? []), {
      headers: { 'Content-Type': 'application/json' },
    })
  );
}

function renderPanel() {
  return render(
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <VoyagePanel characterId={CHARACTER_ID} />
      </QueryClientProvider>
    </Provider>
  );
}

beforeEach(() => {
  status = 'DRAFT';
  leaderId = PERSONA_ID;
  queryClient.clear();
  store.dispatch(resetGame());
  store.dispatch(setAccount(makeAccount({ id: 7, username: 'isaura' })));
  vi.stubGlobal('fetch', vi.fn(server));
});

afterEach(() => {
  cleanup();
  store.dispatch(setAccount(null));
  vi.unstubAllGlobals();
});

describe('VoyagePanel', () => {
  it('gives the leader Depart and Cancel', async () => {
    renderPanel();
    expect(await screen.findByRole('button', { name: 'Depart' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    expect(screen.queryByText(/Waiting for the leader/)).not.toBeInTheDocument();
  });

  it('tells somebody else in the party to wait', async () => {
    leaderId = OTHER_PERSONA_ID;
    renderPanel();
    expect(await screen.findByText(/Waiting for the leader/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Depart' })).not.toBeInTheDocument();
  });

  // Regression for #6277: with no travel methods the player was given an empty list to pick from.
  it('offers no list to pick from when there are no travel methods', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response('[]', { headers: { 'Content-Type': 'application/json' } }))
    );
    renderPanel();
    expect(await screen.findByText('No travel methods available.')).toBeInTheDocument();
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  });
});

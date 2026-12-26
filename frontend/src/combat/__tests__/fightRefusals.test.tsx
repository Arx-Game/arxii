/**
 * A refused request of the fight panel shows the server's sentence (#5838).
 *
 * The panel and its hooks are real; only `apiFetch` answers. Each test presses one
 * button, gets the refusal the server sends, and reads the sentence on the screen. A combat
 * route refuses with a 400; the dispatch route, which Guard uses, with `success: false`.
 */

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { Provider } from 'react-redux';
import { Toaster } from 'sonner';
import { describe, expect, it, vi } from 'vitest';

import { apiFetch } from '@/evennia_replacements/api';
import { store } from '@/store/store';
import { CombatTurnPanel } from '../CombatTurnPanel';

vi.mock('@/evennia_replacements/api', () => ({ apiFetch: vi.fn() }));

const seat = (id: number, sheet: number, name: string) => ({
  id,
  character_sheet_id: sheet,
  character_name: name,
  status: 'active',
  active_conditions: [],
});

const fight = (status: string, joined: boolean) => ({
  id: 7,
  scene: 1,
  encounter_type: 'open_encounter',
  status,
  round_number: 1,
  is_participant: joined,
  participants: joined ? [seat(1, 100, 'Mira'), seat(2, 101, 'Tomas')] : [seat(2, 101, 'Tomas')],
  opponents: [],
  current_round_actions: [],
  clashes: [],
  engagement_locks: [],
  marks: [],
  pending_attacks: [],
  waiting_for: [],
  position_adjacency: [],
  position_nodes: [],
  position_edges: [],
  held_positions: [],
  volatile_objects: [],
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

const combo = {
  combo_id: 3,
  combo_name: 'Twin Fang',
  known_by_participant: true,
  slot_count: 0,
  filled_count: 0,
  complete: true,
  bonus_damage: 0,
  bypass_soak: false,
  slots: [],
};

const choice = {
  id: 5,
  participant_id: 1,
  options: [{ id: 'fire', label: 'Fire', description: '' }],
  resolved: false,
};

const bandit = {
  id: 9,
  name: 'Bandit',
  status: 'active',
  tier: 'mook',
  health_percentage: 100,
  active_conditions: [],
  harvest_offers: [],
};

/** The body of the declaration the page posted: a combat route's, or a dispatch's kwargs. */
function posted(): Record<string, unknown> {
  const call = vi.mocked(apiFetch).mock.calls.find(([, options]) => options?.method === 'POST');
  const body = JSON.parse(String(call?.[1]?.body));
  return body.kwargs ?? body;
}

/** Show the panel for one fight; every POST is refused with `sentence`, in its route's way. */
function showPanel(status: string, joined: boolean, sentence: string, extra: object = {}) {
  vi.mocked(apiFetch).mockClear();
  vi.mocked(apiFetch).mockImplementation(async (url, options) => {
    if (url.endsWith('/dispatch/')) return json({ success: false, message: sentence });
    if (options?.method === 'POST') return json({ detail: sentence }, 400);
    if (url === '/api/combat/7/') return json({ ...fight(status, joined), ...extra });
    if (url.endsWith('/available_combos/')) return json([combo]);
    // Two reads of the panel answer with a bare list, not a page.
    if (/conditions|resonances/.test(url)) return json([]);
    return json({ results: [] });
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <Provider store={store}>
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <CombatTurnPanel encounterId={7} characterId={42} characterSheetId={100} />
          <Toaster />
        </MemoryRouter>
      </QueryClientProvider>
    </Provider>
  );
}

describe('the fight panel says why the server refused', () => {
  it('on Join', async () => {
    showPanel('between_rounds', false, 'A GM removed you from this fight.');

    await userEvent.click(await screen.findByTestId('open-encounter-join-btn'));

    expect(await screen.findByText('A GM removed you from this fight.')).toBeInTheDocument();
  });

  it('on Leave', async () => {
    showPanel('between_rounds', true, 'You cannot break away.');

    await userEvent.click(await screen.findByTestId('open-encounter-leave-btn'));

    expect(await screen.findByText('You cannot break away.')).toBeInTheDocument();
  });

  it('on Flee, beside the button', async () => {
    showPanel('declaring', true, 'Cannot flee: character is dead.');

    await userEvent.click(await screen.findByTestId('flee-btn'));

    expect(await screen.findByTestId('maneuver-error')).toHaveTextContent(
      'Cannot flee: character is dead.'
    );
    expect(screen.getAllByText('Cannot flee: character is dead.')).toHaveLength(1);
  });

  it('on Guard, beside the button', async () => {
    showPanel('declaring', true, 'Cannot interpose: character is dead.');

    await userEvent.click(await screen.findByTestId('guard-confirm-btn'));

    expect(await screen.findByTestId('maneuver-error')).toHaveTextContent(
      'Cannot interpose: character is dead.'
    );
  });

  it.each([
    ['Cover', 'cover', 'maneuver-error'],
    ['Rally', 'rally', 'rally-error'],
  ])('on %s, beside the button', async (_, control, error) => {
    showPanel('declaring', true, `Cannot ${control}: character is dead.`);

    await userEvent.click(await screen.findByTestId(`${control}-ally-select`));
    await userEvent.click(await screen.findByRole('option', { name: 'Tomas' }));
    await userEvent.click(screen.getByTestId(`${control}-confirm-btn`));

    expect(await screen.findByTestId(error)).toHaveTextContent(
      `Cannot ${control}: character is dead.`
    );
  });

  it.each([
    ['Cover', 'cover', 'maneuver-error'],
    ['Rally', 'rally', 'rally-error'],
  ])('on %s, sends the name it showed beside the id', async (_, control, error) => {
    showPanel('declaring', true, "'Tomas' not found.");

    await userEvent.click(await screen.findByTestId(`${control}-ally-select`));
    await userEvent.click(await screen.findByRole('option', { name: 'Tomas' }));
    await userEvent.click(screen.getByTestId(`${control}-confirm-btn`));

    expect(await screen.findByTestId(error)).toHaveTextContent("'Tomas' not found.");
    expect(posted()).toMatchObject({
      ally_participant_id: 2,
      labels: { ally_participant_id: 'Tomas' },
    });
  });

  it('on Parley, sends the name it showed beside the id', async () => {
    showPanel('declaring', true, "'Bandit' not found.", { opponents: [bandit] });

    await userEvent.click(await screen.findByTestId('opponent-menu-trigger-9'));
    await userEvent.click(await screen.findByRole('menuitem', { name: /Parley/ }));

    expect(await screen.findByText("'Bandit' not found.")).toBeInTheDocument();
    expect(posted()).toMatchObject({ opponent_id: 9, labels: { opponent_id: 'Bandit' } });
  });

  it('on a combo upgrade', async () => {
    showPanel('declaring', true, 'Combo is not available for this declared action.');

    await userEvent.click(await screen.findByTestId('combo-upgrade-btn-3'));

    expect(
      await screen.findByText('Combo is not available for this declared action.')
    ).toBeInTheDocument();
  });

  it('on a specialist choice', async () => {
    const sentence = 'That specialist choice is no longer available.';
    showPanel('declaring', true, sentence, { pending_selections: [choice] });

    await userEvent.click(await screen.findByRole('button', { name: 'Fire' }));
    await userEvent.click(screen.getByRole('button', { name: 'Apply choice' }));

    expect(await screen.findByText(sentence)).toBeInTheDocument();
  });
});

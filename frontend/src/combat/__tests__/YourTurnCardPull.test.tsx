/**
 * A pull picked in the focused card's thread list reaches the dispatch request (#3771).
 *
 * Only the network is faked (`apiFetch`): YourTurn, the card, the pull picker and the
 * dispatch mutation are the real ones, and the assertions read the request bodies sent.
 */

import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/evennia_replacements/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/evennia_replacements/api')>();
  return { ...actual, apiFetch: vi.fn() };
});

import { apiFetch } from '@/evennia_replacements/api';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { YourTurn } from '../sections/YourTurn';
import type { EncounterDetail } from '../types';
import type { PlayerAction } from '@/scenes/actionTypes';

const THREAD = {
  id: 31,
  owner: 100,
  resonance: 5,
  resonance_name: 'Veil',
  resonances: [
    { resonance: 5, resonance_name: 'Veil', amount: 10, leads: true },
    { resonance: 6, resonance_name: 'Ember', amount: 5, leads: false },
  ],
  target_kind: 'GIFT',
  target_trait_id: null,
  target_technique_id: null,
  name: 'Tidal Anchor',
  display_name: 'Tidal Anchor',
  level: 3,
  retired_at: null,
};

function payer(resonanceId: number, name: string) {
  return {
    resonance_id: resonanceId,
    resonance_name: name,
    cost: 1,
    balance: 20,
    affordable: true,
    effects: [],
    kindled_strength: null,
    stronger: false,
    place_hint: '',
    place_hint_stage: null,
  };
}

const TECHNIQUE = {
  backend: 'combat',
  display_name: 'Tidal Fury',
  description: '',
  difficulty: null,
  prerequisite_met: true,
  prerequisite_reasons: [],
  check_type: { id: 1, name: 'Attack' },
  action_template: null,
  ref: {
    backend: 'combat',
    challenge_instance_id: null,
    approach_id: null,
    technique_id: 101,
    registry_key: null,
    clash_id: null,
    clash_action_slot: null,
  },
  target_spec: null,
  enhancements: [],
  strain: null,
  soulfray_warning: null,
  available_fury_tiers: [],
  eligible_fury_resonances: [],
} as unknown as PlayerAction;

const ENCOUNTER = {
  id: 1,
  status: 'declaring',
  round_number: 1,
  is_participant: true,
  is_gm: false,
  participants: [],
  opponents: [],
  current_round_actions: [],
  clashes: [],
  engagement_locks: [],
  pending_attacks: [],
} as unknown as EncounterDetail;

/** The server's answer for each URL the turn panel reads. */
function answerFor(url: string): unknown {
  if (url.includes('/dispatch/')) return { backend: 'combat', deferred: true };
  if (url.includes('/available/')) return { count: 1, results: [TECHNIQUE] };
  if (url.includes('/applicable-pulls/')) {
    return [{ thread_id: THREAD.id, applicable: true, inapplicable_reason: null }];
  }
  if (url.includes('preview')) {
    return {
      resonance_cost: 1,
      anima_cost: 0,
      affordable: true,
      capped_intensity: false,
      resolved_effects: [],
      per_thread: [{ thread_id: THREAD.id, options: [payer(5, 'Veil'), payer(6, 'Ember')] }],
      burn: null,
    };
  }
  if (url.includes('/character-resonances/')) {
    return [
      { resonance: 5, resonance_name: 'Veil', balance: 20 },
      { resonance: 6, resonance_name: 'Ember', balance: 20 },
    ];
  }
  if (url.includes('/threads/')) return { count: 1, results: [THREAD] };
  if (url.includes('kindled') || url.includes('combo') || url.includes('rally')) {
    return { count: 0, results: [] };
  }
  if (url.includes('inventory') || url.includes('items')) return { count: 0, results: [] };
  return { count: 0, results: [] };
}

function sentDispatches(): { kwargs: Record<string, unknown> }[] {
  return vi
    .mocked(apiFetch)
    .mock.calls.filter(([url]) => String(url).includes('/dispatch/'))
    .map(([, init]) => JSON.parse(String(init?.body)));
}

function renderTurn() {
  renderWithProviders(
    <YourTurn
      encounterId={1}
      characterId={10}
      characterSheetId={100}
      roundNumber={1}
      availableActions={[TECHNIQUE]}
      encounter={ENCOUNTER}
      readOnly={false}
    />
  );
}

/** Picks the technique on the focused card, which is the first one. */
async function pickFocusedTechnique() {
  const [technique] = await screen.findAllByRole('button', { name: 'Tidal Fury' });
  await userEvent.click(technique);
}

async function renderAndPickTierTwo() {
  renderTurn();
  await pickFocusedTechnique();
  const [tierTwo] = await screen.findAllByTestId(`tier-btn-${THREAD.id}-2`);
  await userEvent.click(tierTwo);
}

describe('YourTurn: a pull picked on the focused card', () => {
  beforeEach(() => {
    vi.mocked(apiFetch).mockReset();
    vi.mocked(apiFetch).mockImplementation(
      async (url) =>
        new Response(JSON.stringify(answerFor(String(url))), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
    );
  });

  // Regression for #3771: the card counted "1 pulled" and Submit sent no pull.
  it('is sent with the focused declaration', async () => {
    await renderAndPickTierTwo();
    expect(screen.getByText('1 pulled')).toBeInTheDocument();

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => expect(sentDispatches()).toHaveLength(1));
    expect(sentDispatches()[0].kwargs).toMatchObject({
      pull_tier: 2,
      pull_thread_ids: [THREAD.id],
    });
    expect(sentDispatches()[0].kwargs).not.toHaveProperty('pull_payers');
  });

  // Regression for #3771: the payer picked on the card was dropped with the pull.
  it('names the payer picked on the card', async () => {
    await renderAndPickTierTwo();
    await userEvent.click(await screen.findByRole('radio', { name: /Ember/ }));

    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => expect(sentDispatches()).toHaveLength(1));
    expect(sentDispatches()[0].kwargs).toMatchObject({
      pull_tier: 2,
      pull_thread_ids: [THREAD.id],
      pull_payers: { [THREAD.id]: 6 },
    });
  });

  // Regression for #3771: passive cards, and a turn with no focused technique, offered a
  // pull that no declaration carried.
  it('is offered only once the focused technique is chosen, and only there', async () => {
    renderTurn();
    await screen.findAllByRole('button', { name: 'Tidal Fury' });

    expect(screen.queryByTestId('thread-pull-picker')).not.toBeInTheDocument();
    expect(screen.queryByTestId('open-pull-dialog-btn')).not.toBeInTheDocument();

    await pickFocusedTechnique();

    expect(await screen.findAllByTestId('thread-pull-picker')).toHaveLength(1);
    expect(screen.getByTestId('open-pull-dialog-btn')).toBeInTheDocument();
  });
});

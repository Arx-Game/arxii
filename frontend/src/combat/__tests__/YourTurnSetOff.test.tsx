/**
 * "Set off" rows on the combat turn panel (#4154).
 *
 * Only the network is faked (`apiFetch`): YourTurn, the card and the dispatch mutation are
 * the real ones, and the assertions read the request bodies sent.
 */

import { useState } from 'react';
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

const OIL = 77;
const MASK = 41;

const NO_REF_FIELDS = {
  challenge_instance_id: null,
  approach_id: null,
  technique_id: null,
  registry_key: null,
  clash_id: null,
  clash_action_slot: null,
};

const BASE_ACTION = {
  description: '',
  difficulty: null,
  prerequisite_met: true,
  prerequisite_reasons: [],
  check_type: { id: 1, name: 'Wits' },
  action_template: null,
  target_spec: null,
  enhancements: [],
};

/** The set-off action nobody has declared yet: a world interaction aimed at the oil. */
const WORLD_INTERACTION_SET_OFF = {
  ...BASE_ACTION,
  backend: 'world_interaction',
  display_name: 'Set off the oil',
  ref: {
    ...NO_REF_FIELDS,
    backend: 'world_interaction',
    application_id: 12,
    target_object_id: OIL,
  },
  target_object_id: OIL,
} as unknown as PlayerAction;

/** The same set-off once a participant has declared it: a challenge, carrying its object id. */
const CHALLENGE_SET_OFF = {
  ...BASE_ACTION,
  backend: 'challenge',
  display_name: 'Set off the oil',
  ref: { ...NO_REF_FIELDS, backend: 'challenge', challenge_instance_id: 31, approach_id: 4 },
  target_object_id: OIL,
} as unknown as PlayerAction;

/** A challenge at an ordinary object: no row. */
const OTHER_CHALLENGE = {
  ...CHALLENGE_SET_OFF,
  display_name: 'Pick the lock',
  ref: { ...NO_REF_FIELDS, backend: 'challenge', challenge_instance_id: 32, approach_id: 5 },
  target_object_id: 999,
} as unknown as PlayerAction;

const FIREBALL = {
  ...BASE_ACTION,
  backend: 'combat',
  display_name: 'Fireball',
  check_type: { id: 1, name: 'Attack' },
  ref: { ...NO_REF_FIELDS, backend: 'combat', technique_id: 101 },
  soulfray_warning: null,
  available_fury_tiers: [],
  eligible_fury_resonances: [],
  volatile_object_options: [
    { object_id: OIL, object_name: 'Spilled lamp oil', position_id: 5, position_name: 'Landing' },
  ],
} as unknown as PlayerAction;

function encounterWith(
  caughtNames: string[],
  declaredSetOff: { object_id: number; object_name: string } | null = null
): EncounterDetail {
  return {
    id: 1,
    status: 'declaring',
    round_number: 1,
    is_participant: true,
    is_gm: false,
    participants: [],
    opponents: [
      {
        id: 61,
        objectdb_id: 600,
        name: 'Hunter',
        status: 'active',
        current_position: { id: 5, name: 'Landing' },
      },
    ],
    volatile_objects: [
      {
        id: OIL,
        name: 'Spilled lamp oil',
        position_id: 5,
        position_name: 'Landing',
        description: 'Slick lamp oil.',
        caught_names: caughtNames,
      },
    ],
    declared_set_off: declaredSetOff,
    current_round_actions: [],
    clashes: [],
    engagement_locks: [],
    pending_attacks: [],
  } as unknown as EncounterDetail;
}

/** The server's answer for each URL the turn panel reads. */
function answerFor(url: string): unknown {
  if (url.includes('/dispatch/')) return { backend: 'world_interaction', deferred: true };
  if (url.includes('/available/')) return { count: 1, results: [FIREBALL] };
  if (url.includes('/character-resonances/') || url.includes('/applicable-pulls/')) return [];
  return { count: 0, results: [] };
}

function sentDispatches(): { ref: Record<string, unknown>; kwargs: Record<string, unknown> }[] {
  return vi
    .mocked(apiFetch)
    .mock.calls.filter(([url]) => String(url).includes('/dispatch/'))
    .map(([, init]) => JSON.parse(String(init?.body)));
}

function renderTurn(availableActions: PlayerAction[], encounter: EncounterDetail) {
  renderWithProviders(
    <YourTurn
      encounterId={1}
      characterId={10}
      characterSheetId={100}
      roundNumber={1}
      availableActions={availableActions}
      encounter={encounter}
      readOnly={false}
    />
  );
}

/**
 * The turn panel as the app feeds it: after the dispatch the lists are refetched, and the
 * world_interaction action has become the minted challenge. The button stands for the refetch.
 */
function RefetchingTurn() {
  const [refetched, setRefetched] = useState(false);
  return (
    <>
      <button type="button" data-testid="refetch" onClick={() => setRefetched(true)} />
      <YourTurn
        encounterId={1}
        characterId={10}
        characterSheetId={100}
        roundNumber={1}
        availableActions={[refetched ? CHALLENGE_SET_OFF : WORLD_INTERACTION_SET_OFF]}
        encounter={encounterWith(
          ['Hunter'],
          refetched ? { object_id: OIL, object_name: 'Spilled lamp oil' } : null
        )}
        readOnly={false}
      />
    </>
  );
}

describe('YourTurn: Set off rows', () => {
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

  it('lists a world interaction on a volatile object and dispatches its exact ref', async () => {
    renderTurn([WORLD_INTERACTION_SET_OFF], encounterWith(['Hunter', 'Lookout']));

    const row = await screen.findByRole('button', { name: /Set off Spilled lamp oil/ });
    expect(row).toHaveTextContent('catches enemies at Landing: Hunter, Lookout');
    expect(row).toHaveTextContent('volatile');

    await userEvent.click(row);

    await waitFor(() => expect(sentDispatches()).toHaveLength(1));
    expect(sentDispatches()[0]).toEqual({
      ref: WORLD_INTERACTION_SET_OFF.ref,
      kwargs: {},
    });
  });

  it('lists the minted challenge for the same object, and no row for another object', async () => {
    renderTurn([CHALLENGE_SET_OFF, OTHER_CHALLENGE], encounterWith(['Hunter']));

    const row = await screen.findByRole('button', { name: /Set off Spilled lamp oil/ });
    expect(screen.queryByText(/Pick the lock/)).not.toBeInTheDocument();

    await userEvent.click(row);

    await waitFor(() => expect(sentDispatches()).toHaveLength(1));
    expect(sentDispatches()[0].ref).toEqual(CHALLENGE_SET_OFF.ref);
  });

  it('says when no enemy is at the spot', async () => {
    renderTurn([WORLD_INTERACTION_SET_OFF], encounterWith([]));

    const row = await screen.findByRole('button', { name: /Set off Spilled lamp oil/ });
    expect(row).toHaveTextContent('no enemy at Landing');
    expect(row).not.toHaveTextContent('catches enemies');
  });

  it('offers the object as a cast target and sends only the object', async () => {
    renderTurn([FIREBALL], encounterWith(['Hunter']));

    const [technique] = await screen.findAllByRole('button', { name: 'Fireball' });
    await userEvent.click(technique);
    const row = await screen.findByTestId(`cast-set-off-${OIL}`);
    expect(row).toHaveTextContent('Set off Spilled lamp oil');
    expect(row).toHaveTextContent('catches enemies at Landing: Hunter');
    expect(row).toHaveTextContent('volatile');

    await userEvent.click(row);
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => expect(sentDispatches()).toHaveLength(1));
    const { kwargs } = sentDispatches()[0];
    expect(kwargs).toMatchObject({ volatile_object_target_id: OIL });
    expect(kwargs).not.toHaveProperty('focused_opponent_target_id');
  });

  it('sends the face of a character it was sent no number for (regression #5403)', async () => {
    const listed = encounterWith(['Hunter']);
    const encounter: EncounterDetail = {
      ...listed,
      volatile_objects: [
        { ...listed.volatile_objects[0], id: null, persona_id: MASK, name: 'Owl Mask' },
      ],
    };
    const byHand = {
      ...WORLD_INTERACTION_SET_OFF,
      ref: { ...WORLD_INTERACTION_SET_OFF.ref, target_object_id: null, target_persona_id: MASK },
      target_object_id: null,
      target_persona_id: MASK,
    } as unknown as PlayerAction;
    const cast = {
      ...FIREBALL,
      volatile_object_options: [
        {
          object_id: null,
          persona_id: MASK,
          object_name: 'Owl Mask',
          position_id: 5,
          position_name: 'Landing',
        },
      ],
    } as unknown as PlayerAction;
    renderTurn([byHand, cast], encounter);

    expect(await screen.findByRole('button', { name: /Set off Owl Mask/ })).toBeInTheDocument();
    const [technique] = await screen.findAllByRole('button', { name: 'Fireball' });
    await userEvent.click(technique);
    await userEvent.click(await screen.findByTestId(`cast-set-off-${-MASK}`));
    await userEvent.click(screen.getByTestId('submit-declarations-btn'));

    await waitFor(() => expect(sentDispatches()).toHaveLength(1));
    const { kwargs } = sentDispatches()[0];
    expect(kwargs).toMatchObject({ volatile_object_target_persona_id: MASK });
    expect(kwargs).not.toHaveProperty('volatile_object_target_id');
  });

  it('keeps the declared set-off pressed, and named, once the refetch swaps in the challenge', async () => {
    renderWithProviders(<RefetchingTurn />);
    const row = await screen.findByRole('button', { name: /Set off Spilled lamp oil/ });
    expect(row).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByTestId('declared-set-off')).not.toBeInTheDocument();

    await userEvent.click(row);
    await waitFor(() => expect(sentDispatches()).toHaveLength(1));
    await userEvent.click(screen.getByTestId('refetch'));

    const pressed = await screen.findByRole('button', { name: /Set off Spilled lamp oil/ });
    expect(pressed).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('declared-set-off')).toHaveTextContent('Set off Spilled lamp oil');
  });
});

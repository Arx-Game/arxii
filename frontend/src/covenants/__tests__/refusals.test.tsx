/**
 * Each request of the covenant page shows the server's reason when it is refused (#5794).
 *
 * The real panels, hooks and api functions run; only `apiFetch` is answered here.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { apiFetch } from '@/evennia_replacements/api';
import { CovenantDetailInner } from '@/covenants/pages/CovenantDetailPage';

const OWN = 42;

vi.mock('@/evennia_replacements/api', async (original) => ({
  ...(await original<typeof import('@/evennia_replacements/api')>()),
  apiFetch: vi.fn(),
}));
vi.mock('@/gm-adjudication/useActiveCharacterId', () => ({ useActiveCharacterId: () => OWN }));
vi.mock('@/covenants/components/RitesPanel', () => ({ RitesPanel: () => null }));
vi.mock('@/covenants/components/RolePowersPanel', () => ({ RolePowersPanel: () => null }));

const RIGHTS = {
  can_invite: false,
  can_kick: true,
  can_manage_ranks: true,
  can_lead_rituals: false,
  can_request_gm: true,
};
const RANKS = [
  { id: 1, covenant: 7, name: 'Founder', tier: 1, description: '', ...RIGHTS },
  { id: 2, covenant: 7, name: 'Member', tier: 2, description: '' },
];
const ROLE = {
  id: 5,
  name: 'Lanternbearer',
  sword_weight: '1',
  shield_weight: '0',
  crown_weight: '0',
  technique_specialties: [],
};

const member = (id: number, sheet: number, name: string, rank: object, more: object = {}) => ({
  id,
  character_sheet: sheet,
  display_name: name,
  covenant: 7,
  covenant_role: ROLE,
  anchor_role: ROLE,
  rank,
  standing: 'core',
  engaged: false,
  can_engage: true,
  engage_blocked_reason: null,
  joined_at: '2026-01-01T00:00:00Z',
  left_at: null,
  is_active: true,
  viewer_capabilities: RIGHTS,
  ...more,
});

const page = (results: object[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
});
const reply = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

let covenantMore: object;
let engaged: boolean;
let openRequest: object[];
/** How the server answers a change, and each change it was sent. */
let answer: () => Response;
let sent: { method: string; url: string; body: Record<string, unknown> }[];

function openPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <CovenantDetailInner covenantId={7} />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  covenantMore = {};
  engaged = false;
  openRequest = [];
  sent = [];
  vi.mocked(apiFetch).mockImplementation(async (input, init) => {
    const url = String(input);
    if (init?.method && init.method !== 'GET') {
      sent.push({ method: init.method, url, body: JSON.parse(String(init.body)) });
      return answer();
    }
    if (url.includes('/covenants/covenants/7/')) {
      return reply(200, {
        id: 7,
        name: 'The Lantern Oath',
        covenant_type: 'durance',
        covenant_type_display: 'Covenant of the Durance',
        member_count: 2,
        level: 1,
        is_active: true,
        treasury_balance: 0,
        ...covenantMore,
      });
    }
    if (url.includes('/character-roles/')) {
      return reply(
        200,
        page([member(100, OWN, 'Ysmay', RANKS[0], { engaged }), member(101, 43, 'Hobb', RANKS[1])])
      );
    }
    if (url.includes('/ranks/')) return reply(200, page(RANKS));
    if (url.includes('/group-story-requests/')) return reply(200, page(openRequest));
    return reply(200, page([]));
  });
});

const rowOf = async (name: string) =>
  (await screen.findAllByTestId('member-row')).find((row) => within(row).queryByText(name))!;
const ladderRow = async (name: string) =>
  (await screen.findAllByTestId('rank-row')).find((row) => within(row).queryByText(name))!;
const press = (inside: HTMLElement, name: string) =>
  userEvent.click(within(inside).getByRole('button', { name }));
const confirm = async (name: string) => press(await screen.findByRole('alertdialog'), name);

/** Each request: what is done on the page, and where the reason has to stand. */
const REQUESTS: [string, () => Promise<HTMLElement>][] = [
  [
    'engage',
    async () => {
      const row = await rowOf('Ysmay');
      await press(row, 'Engage');
      return row;
    },
  ],
  [
    'disengage',
    async () => {
      const row = await rowOf('Ysmay');
      await press(row, 'Disengage');
      return row;
    },
  ],
  [
    'leave',
    async () => {
      const row = await rowOf('Ysmay');
      await press(row, 'Leave');
      await confirm('Leave');
      return row;
    },
  ],
  [
    'kick',
    async () => {
      const row = await rowOf('Hobb');
      await press(row, 'Remove');
      await confirm('Remove');
      return row;
    },
  ],
  [
    'give a rank',
    async () => {
      const row = await rowOf('Hobb');
      await userEvent.selectOptions(await within(row).findByRole('combobox'), '1');
      return row;
    },
  ],
  [
    'change a rank',
    async () => {
      const row = await ladderRow('Founder');
      await press(row, 'Edit');
      await press(row, 'Save');
      return row;
    },
  ],
  [
    'move a rank up',
    async () => {
      const row = await ladderRow('Member');
      await press(row, 'Move rank up');
      return row;
    },
  ],
  [
    'move a rank down',
    async () => {
      const row = await ladderRow('Founder');
      await press(row, 'Move rank down');
      return row;
    },
  ],
  [
    'delete a rank',
    async () => {
      const row = await ladderRow('Founder');
      await press(row, 'Delete');
      await confirm('Delete');
      return row;
    },
  ],
  [
    'create a rank',
    async () => {
      const panel = await screen.findByTestId('rank-management-panel');
      await userEvent.type(within(panel).getByPlaceholderText('New rank name'), 'Herald');
      await press(panel, 'Create');
      return panel;
    },
  ],
];

const REASON = 'The covenant must keep at least one member who can manage ranks.';

describe('a refusal on the covenant page', () => {
  it.each(REQUESTS)('is shown for: %s', async (request, act) => {
    answer = () => reply(400, { detail: REASON });
    if (request === 'disengage') engaged = true;
    openPage();

    const place = await act();

    expect(await within(place).findByRole('alert')).toHaveTextContent(REASON);
    expect(sent).toHaveLength(1);
  });

  it('keeps the message to the GM when the request is refused', async () => {
    answer = () => reply(200, { success: false, message: 'A request is already open.' });
    openPage();

    await userEvent.click(await screen.findByTestId('request-gm-button'));
    await userEvent.type(screen.getByLabelText('Message to prospective GMs'), 'We need a road.');
    await userEvent.click(screen.getByTestId('submit-gm-request-button'));

    expect(await screen.findByRole('alert')).toHaveTextContent('A request is already open.');
    expect(screen.getByLabelText('Message to prospective GMs')).toHaveValue('We need a road.');
  });

  it('is shown when a request to a GM cannot be withdrawn', async () => {
    openRequest = [{ id: 9, covenant: 7, message: 'We need a road.', status: 'pending' }];
    answer = () => reply(200, { success: false, message: 'That request is no longer open.' });
    openPage();

    await userEvent.click(await screen.findByTestId('withdraw-gm-request-button'));

    expect(await screen.findByRole('alert')).toHaveTextContent('That request is no longer open.');
  });

  it('is shown when the banners cannot be lowered', async () => {
    covenantMore = { covenant_type: 'battle', is_dormant: false, battle_binding: 'campaign' };
    answer = () => reply(400, { detail: 'This action requires a standing battle covenant.' });
    openPage();

    await userEvent.click(await screen.findByTestId('battle-stand-down-button'));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This action requires a standing battle covenant.'
    );
  });

  it('goes away with the change when the form is closed', async () => {
    answer = () => reply(400, { detail: REASON });
    openPage();
    const row = await ladderRow('Founder');
    await press(row, 'Edit');
    await userEvent.click(within(row).getByRole('checkbox', { name: 'can_manage_ranks' }));
    await press(row, 'Save');
    await within(row).findByRole('alert');

    await userEvent.click(within(row).getAllByRole('button', { name: 'Cancel' })[0]);
    expect(within(row).queryByRole('alert')).not.toBeInTheDocument();
    await press(row, 'Edit');
    expect(within(row).getByRole('checkbox', { name: 'can_manage_ranks' })).toBeChecked();
  });

  it('goes away when the next request is accepted', async () => {
    answer = () => reply(400, { detail: REASON });
    openPage();
    const row = await rowOf('Ysmay');
    await press(row, 'Engage');
    await within(row).findByRole('alert');

    answer = () => reply(200, {});
    await press(row, 'Engage');

    await waitFor(() => expect(within(row).queryByRole('alert')).not.toBeInTheDocument());
  });
});

describe('the right to ask for a GM', () => {
  it('is given to a rank with its box', async () => {
    answer = () => reply(200, RANKS[1]);
    openPage();
    const founder = await ladderRow('Founder');
    await press(founder, 'Edit');
    expect(within(founder).getByRole('checkbox', { name: 'can_request_gm' })).toBeChecked();
    const row = await ladderRow('Member');
    await press(row, 'Edit');
    const box = within(row).getByRole('checkbox', { name: 'can_request_gm' });
    expect(box).not.toBeChecked();

    await userEvent.click(box);
    await press(row, 'Save');

    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      method: 'PATCH',
      url: '/api/covenants/ranks/2/',
      body: { can_request_gm: true, can_manage_ranks: false },
    });
  });
});

describe('the question before leaving', () => {
  it('says what leaving does', async () => {
    openPage();
    await press(await rowOf('Ysmay'), 'Leave');

    const question = await screen.findByRole('alertdialog');
    expect(question).toHaveTextContent(
      'You lose your role and rank here, and you can only return if the covenant inducts you again.'
    );
    expect(question).not.toHaveTextContent('dissolve');
  });
});

/**
 * The likes, struggles and goals on a player's own sheet (#5381, demo screen 4).
 *
 * The server is `apiFetch`, answered here in the shapes of `QuirkSerializer`,
 * `goals_payload`, `TaggedCheckSerializer`, `QuirkJournalSerializer` and
 * `GoalJournalSerializer`. Each test reads what the page shows and what it sent.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { CharacterGoal, MyGoalsResponse } from '@/goals/types';
import type { Quirk, TaggedCheck } from '../../types';

const apiFetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: (url: string, init?: RequestInit) => apiFetch(url, init),
}));

import { OwnEntries } from './OwnEntries';

const KATHRYN = 42;

const PRIVATE = {
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
} as const;

function quirk(over: Partial<Quirk>): Quirk {
  return {
    id: 1,
    kind: 'like',
    name: 'Risking herself',
    description: 'An absolute daredevil who loves going all out.',
    status: 'active',
    ...PRIVATE,
    created_at: '2026-11-01T00:00:00Z',
    updated_at: '2026-11-01T00:00:00Z',
    ...over,
  } as Quirk;
}

function goal(over: Partial<CharacterGoal>): CharacterGoal {
  return {
    id: 3,
    title: 'Win the summer tourney',
    description: 'Before the court leaves for the coast.',
    ordinal: 1,
    points: 10,
    status: 'active',
    ...PRIVATE,
    completed_at: null,
    updated_at: '2026-11-01T00:00:00Z',
    ...over,
  };
}

function usedOn(over: Partial<TaggedCheck>): TaggedCheck {
  return {
    id: 91,
    goal: null,
    goal_title: null,
    quirk: 13,
    quirk_name: 'Taking the bait',
    quirk_kind: 'struggle',
    interaction: 501,
    scene_id: 8,
    scene_name: 'The Gilded Hart',
    check_name: 'Intimidation',
    outcome_name: 'Failure',
    success_level: -1,
    goal_bonus: 0,
    reverie_spent: false,
    note: '',
    created_at: '2026-11-26T20:00:00Z',
    ...over,
  };
}

const BAIT = quirk({
  id: 13,
  kind: 'struggle',
  name: 'Taking the bait',
  description: 'Challenge her and she will rise to it, whatever it costs.',
  visibility: 'public',
  public_reach: 'rumor',
  secret_level: 1,
});
const WAIT = quirk({
  id: 14,
  kind: 'struggle',
  name: 'Being told to wait',
  description: '',
  status: 'hidden',
});
const RISK = quirk({ id: 11 });

const TOURNEY = goal({});
const DEBT = goal({
  id: 4,
  title: 'Pay the debt',
  description: '',
  ordinal: 2,
  points: 6,
  status: 'completed',
  completed_at: '2026-11-20T00:00:00Z',
});

function goalsPayload(goals: CharacterGoal[]): MyGoalsResponse {
  const used = goals.filter((g) => g.status === 'active').reduce((sum, g) => sum + g.points, 0);
  return {
    goals,
    points_used: used,
    points_total: 30,
    points_remaining: 30 - used,
    point_limit: 30,
  };
}

interface Sent {
  method: string;
  url: string;
  character: string | undefined;
  body: unknown;
}

/** What the fake server holds and how it answers; a test changes it before rendering. */
interface Server {
  quirks: Quirk[];
  goals: CharacterGoal[];
  /** The record of each entry, by `quirk=<id>` or `goal=<id>`. */
  records: Record<string, TaggedCheck[]>;
  /** A count the record reports in place of its length (a hidden entry's uses). */
  recordCounts: Record<string, number>;
  quirkJournals: Record<number, unknown[]>;
  goalJournals: Record<number, unknown[]>;
  /** A refusal for a method and path, in the server's words. */
  refusals: Record<string, string>;
}

let server: Server;
let sent: Sent[];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function page(results: unknown[], count = results.length) {
  return { count, next: null, previous: null, results };
}

function answer(url: string, init?: RequestInit): Response {
  const method = init?.method ?? 'GET';
  const [path, query = ''] = url.split('?');
  const params = new URLSearchParams(query);
  const body: unknown = init?.body ? JSON.parse(String(init.body)) : undefined;
  // The character comes in `?character_sheet=`; record it apart from the rest of the url.
  const character = params.get('character_sheet') ?? undefined;
  params.delete('character_sheet');
  const search = params.toString();
  sent.push({ method, url: search ? `${path}?${search}` : path, character, body });

  const refusal = server.refusals[`${method} ${path}`];
  if (refusal) return json({ detail: refusal }, 400);

  if (path === '/api/quirks/my-quirks/' && method === 'GET') return json({ quirks: server.quirks });
  if (path === '/api/quirks/my-quirks/' && method === 'POST') {
    const made = quirk({ id: 99, ...(body as Partial<Quirk>) });
    server.quirks = [...server.quirks, made];
    return json(made, 201);
  }
  const quirkPath = /^\/api\/quirks\/my-quirks\/(\d+)\/$/.exec(path);
  if (quirkPath && method === 'PATCH') {
    const id = Number(quirkPath[1]);
    server.quirks = server.quirks.map((row) =>
      row.id === id ? ({ ...row, ...(body as Partial<Quirk>) } as Quirk) : row
    );
    return json(server.quirks.find((row) => row.id === id));
  }
  if (quirkPath && method === 'DELETE') {
    server.quirks = server.quirks.filter((row) => row.id !== Number(quirkPath[1]));
    return new Response(null, { status: 204 });
  }
  if (path === '/api/quirks/tagged-checks/') {
    const key = params.has('quirk') ? `quirk=${params.get('quirk')}` : `goal=${params.get('goal')}`;
    const rows = server.records[key] ?? [];
    return json(page(rows, server.recordCounts[key] ?? rows.length));
  }
  const usePath = /^\/api\/quirks\/tagged-checks\/(\d+)\/$/.exec(path);
  if (usePath && method === 'PATCH') {
    const id = Number(usePath[1]);
    const note = (body as { note: string }).note;
    for (const key of Object.keys(server.records)) {
      server.records[key] = server.records[key].map((row) =>
        row.id === id ? { ...row, note } : row
      );
    }
    return json(usedOn({ id, note }));
  }
  if (path === '/api/quirks/journals/' && method === 'GET') {
    return json(page(server.quirkJournals[Number(params.get('quirk'))] ?? []));
  }
  if (path === '/api/quirks/journals/' && method === 'POST') {
    const written = body as { quirk: number; title: string; content: string; is_public: boolean };
    const row = { id: 700, xp_awarded: 1, created_at: '2026-12-02T00:00:00Z', ...written };
    server.quirkJournals[written.quirk] = [row, ...(server.quirkJournals[written.quirk] ?? [])];
    return json(row, 201);
  }
  if (path === '/api/goals/journals/' && method === 'GET') {
    return json(server.goalJournals[Number(params.get('goal'))] ?? []);
  }
  if (path === '/api/goals/my-goals/' && method === 'GET') return json(goalsPayload(server.goals));
  if (path === '/api/goals/my-goals/update/' && method === 'POST') {
    const rows = (body as { goals: Partial<CharacterGoal>[] }).goals;
    const kept = new Set(rows.map((row) => row.id));
    server.goals = [
      ...server.goals
        .filter((row) => row.status !== 'active' || kept.has(row.id))
        .map((row) => {
          const sentRow = rows.find((candidate) => candidate.id === row.id);
          return sentRow ? ({ ...row, ...sentRow, status: 'active' } as CharacterGoal) : row;
        }),
      ...rows
        .filter((row) => row.id == null)
        .map((row, index) => goal({ ...row, id: 200 + index, ordinal: 9 + index })),
    ];
    return json(goalsPayload(server.goals));
  }
  const completePath = /^\/api\/goals\/my-goals\/(\d+)\/complete\/$/.exec(path);
  if (completePath && method === 'POST') {
    const id = Number(completePath[1]);
    server.goals = server.goals.map((row) =>
      row.id === id ? { ...row, status: 'completed', completed_at: '2026-12-02T00:00:00Z' } : row
    );
    return json({
      ...goalsPayload(server.goals),
      detail: 'You completed a goal for the month. Hurray! 10 xp awarded.',
      xp_awarded: 10,
    });
  }
  return json({ detail: `unexpected ${method} ${url}` }, 500);
}

function renderEntries() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <div className="refsheet">
          <OwnEntries characterId={KATHRYN} />
        </div>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

/** The requests that changed something, as `METHOD url`. */
function writes(): Sent[] {
  return sent.filter((request) => request.method !== 'GET');
}

beforeEach(() => {
  sent = [];
  server = {
    quirks: [RISK, BAIT, WAIT],
    goals: [TOURNEY, DEBT],
    records: {
      'quirk=13': [
        usedOn({ id: 91, goal: 3, goal_title: 'Win the summer tourney' }),
        usedOn({
          id: 92,
          scene_id: 9,
          scene_name: 'A wager at the docks',
          check_name: 'Composure',
          outcome_name: 'Success',
          success_level: 1,
          note: 'Walked away from a bet. Hated it.',
          created_at: '2026-11-19T20:00:00Z',
        }),
        usedOn({
          id: 93,
          scene_id: 10,
          scene_name: 'Training yard',
          check_name: null,
          outcome_name: null,
          success_level: null,
          created_at: '2026-11-12T20:00:00Z',
        }),
      ],
    },
    recordCounts: { 'quirk=14': 4 },
    quirkJournals: {},
    goalJournals: {},
    refusals: {},
  };
  apiFetch.mockReset();
  apiFetch.mockImplementation((url, init) => Promise.resolve(answer(url, init)));
});

describe("the player's own likes, struggles and goals", () => {
  it('lists every entry in its section, with the goal points used out of the total', async () => {
    renderEntries();

    const likes = await screen.findByRole('region', { name: 'Likes' });
    expect(within(likes).getByRole('button', { name: 'Risking herself' })).toBeInTheDocument();
    expect(
      within(likes).getByText('An absolute daredevil who loves going all out.')
    ).toBeInTheDocument();

    const struggles = screen.getByRole('region', { name: 'Struggles' });
    expect(within(struggles).getByRole('button', { name: 'Taking the bait' })).toBeInTheDocument();

    const goals = await screen.findByRole('region', { name: 'Goals' });
    // Only the active goal counts: 10 of 30, though a completed goal held 6.
    expect(within(goals).getByTestId('goal-points')).toHaveTextContent('10 / 30');
    expect(
      within(goals).getByRole('button', { name: '1. Win the summer tourney' })
    ).toBeInTheDocument();
    // Every request names the sheet's character.
    expect(sent.every((request) => request.character === String(KATHRYN))).toBe(true);
  });

  it('folds a hidden entry to its name and its uses, last in its section', async () => {
    renderEntries();

    const hidden = await screen.findByRole('group', { name: 'Being told to wait' });
    expect(await within(hidden).findByText('Hidden. 4 uses.')).toBeInTheDocument();
    const struggles = screen.getByRole('region', { name: 'Struggles' });
    const rows = within(struggles).getAllByRole('group');
    expect(rows[rows.length - 1]).toBe(hidden);

    await userEvent.click(within(hidden).getByRole('button', { name: 'Show' }));

    await waitFor(() =>
      expect(writes()).toEqual([
        expect.objectContaining({
          method: 'PATCH',
          url: '/api/quirks/my-quirks/14/',
          body: { status: 'active' },
        }),
      ])
    );
    expect(await screen.findByRole('button', { name: 'Being told to wait' })).toBeInTheDocument();
  });

  it('opens an entry to its record: the scene, the roll, the other entry and the note', async () => {
    renderEntries();

    await userEvent.click(await screen.findByRole('button', { name: 'Taking the bait' }));

    const record = await screen.findByRole('list', { name: 'Record' });
    const [first, second, third] = within(record).getAllByRole('listitem');
    expect(within(first).getByRole('link', { name: 'The Gilded Hart' })).toHaveAttribute(
      'href',
      '/scenes/8'
    );
    expect(first).toHaveTextContent('Intimidation: Failure · with the goal Win the summer tourney');
    expect(within(first).getByText('No note written.')).toBeInTheDocument();
    expect(second).toHaveTextContent('Composure: Success');
    expect(within(second).getByText('Walked away from a bet. Hated it.')).toBeInTheDocument();
    // A tag on an interaction with no roll has no check and no result.
    expect(third).toHaveTextContent('Training yard · no roll');
    expect(sent.map((request) => request.url)).toContain(
      '/api/quirks/tagged-checks/?quirk=13&page_size=100'
    );
  });

  it("writes the player's note on one use", async () => {
    renderEntries();
    await userEvent.click(await screen.findByRole('button', { name: 'Taking the bait' }));
    const record = await screen.findByRole('list', { name: 'Record' });
    const first = within(record).getAllByRole('listitem')[0];

    await userEvent.click(within(first).getByRole('button', { name: 'Add a note' }));
    await userEvent.type(
      within(first).getByRole('textbox', { name: 'Note' }),
      'Accepted the duel before he finished the sentence.'
    );
    await userEvent.click(within(first).getByRole('button', { name: 'Save' }));

    expect(
      await screen.findByText('Accepted the duel before he finished the sentence.')
    ).toBeInTheDocument();
    expect(writes()).toEqual([
      expect.objectContaining({
        method: 'PATCH',
        url: '/api/quirks/tagged-checks/91/',
        body: { note: 'Accepted the duel before he finished the sentence.' },
      }),
    ]);
  });

  it('changes who can see an entry with the control Final Touches uses', async () => {
    renderEntries();
    const row = await screen.findByRole('group', { name: 'Risking herself' });

    await userEvent.click(within(row).getByRole('button', { name: 'Public' }));

    // A newly public entry is a rumor of Uncommon Knowledge until another is picked.
    await waitFor(() =>
      expect(writes()).toEqual([
        expect.objectContaining({
          method: 'PATCH',
          url: '/api/quirks/my-quirks/11/',
          body: {
            visibility: 'public',
            is_shareable: false,
            public_reach: 'rumor',
            secret_level: 1,
          },
        }),
      ])
    );
    const reach = await within(row).findByRole('combobox', { name: 'How widely known' });
    await userEvent.selectOptions(reach, 'Well known');
    await waitFor(() =>
      expect(writes()[1]).toEqual(
        expect.objectContaining({
          body: {
            visibility: 'public',
            is_shareable: false,
            public_reach: 'well_known',
            secret_level: null,
          },
        })
      )
    );
  });

  it('writes a journal entry about a like, with its public switch', async () => {
    renderEntries();
    await userEvent.click(await screen.findByRole('button', { name: 'Risking herself' }));
    expect(await screen.findByText('No entries yet.')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Write an entry' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Title' }), 'The bell tower');
    const entry = screen.getByRole('textbox', { name: 'Entry' });
    await userEvent.type(entry, 'She climbed it twice.');
    // The journal's own switch, not the entry's visibility beside its name.
    const form = within(entry.closest('form') as HTMLFormElement);
    await userEvent.click(form.getByRole('button', { name: 'Public' }));
    await userEvent.click(form.getByRole('button', { name: 'Save' }));

    const journal = await screen.findByRole('list', { name: 'Journal' });
    expect(within(journal).getByText('She climbed it twice.')).toBeInTheDocument();
    expect(journal).toHaveTextContent('The bell tower · Public · 1 XP');
    expect(writes()).toEqual([
      expect.objectContaining({
        method: 'POST',
        url: '/api/quirks/journals/',
        body: {
          quirk: 11,
          title: 'The bell tower',
          content: 'She climbed it twice.',
          is_public: true,
        },
      }),
    ]);
  });

  it('offers Delete only on an entry with no record and no journal entry', async () => {
    renderEntries();

    // "Taking the bait" has three uses: it can be hidden or made inactive, never deleted.
    await userEvent.click(await screen.findByRole('button', { name: 'Taking the bait' }));
    const bait = screen.getByRole('group', { name: 'Taking the bait' });
    await within(bait).findByRole('list', { name: 'Record' });
    expect(within(bait).getByRole('button', { name: 'Hide' })).toBeInTheDocument();
    expect(within(bait).getByRole('button', { name: 'Make inactive' })).toBeInTheDocument();
    expect(within(bait).queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();

    // "Risking herself" has nothing on it.
    await userEvent.click(screen.getByRole('button', { name: 'Risking herself' }));
    const risk = screen.getByRole('group', { name: 'Risking herself' });
    await userEvent.click(await within(risk).findByRole('button', { name: 'Delete' }));
    await userEvent.click(within(risk).getByRole('button', { name: 'Yes' }));

    await waitFor(() =>
      expect(screen.queryByRole('group', { name: 'Risking herself' })).not.toBeInTheDocument()
    );
    expect(writes()).toEqual([
      expect.objectContaining({ method: 'DELETE', url: '/api/quirks/my-quirks/11/' }),
    ]);
  });

  it("shows the server's refusal in its own words", async () => {
    server.refusals['DELETE /api/quirks/my-quirks/11/'] =
      'This like has a record and cannot be deleted. Make it inactive or hide it instead.';
    renderEntries();
    await userEvent.click(await screen.findByRole('button', { name: 'Risking herself' }));
    const risk = screen.getByRole('group', { name: 'Risking herself' });

    await userEvent.click(await within(risk).findByRole('button', { name: 'Delete' }));
    await userEvent.click(within(risk).getByRole('button', { name: 'Yes' }));

    expect(await within(risk).findByRole('alert')).toHaveTextContent(
      'This like has a record and cannot be deleted. Make it inactive or hide it instead.'
    );
  });

  it('edits the words of a like and adds a new one', async () => {
    renderEntries();
    await userEvent.click(await screen.findByRole('button', { name: 'Risking herself' }));
    const risk = screen.getByRole('group', { name: 'Risking herself' });
    await userEvent.click(await within(risk).findByRole('button', { name: 'Edit' }));
    const name = within(risk).getByRole('textbox', { name: 'Name' });
    await userEvent.clear(name);
    await userEvent.type(name, 'Risking her neck');
    await userEvent.click(within(risk).getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('button', { name: 'Risking her neck' })).toBeInTheDocument();

    const likes = screen.getByRole('region', { name: 'Likes' });
    await userEvent.click(within(likes).getByRole('button', { name: 'Add like' }));
    await userEvent.type(within(likes).getByRole('textbox', { name: 'Name' }), 'A crowd watching');
    await userEvent.type(
      within(likes).getByRole('textbox', { name: 'Description' }),
      'She is at her best with an audience.'
    );
    await userEvent.click(within(likes).getByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('button', { name: 'A crowd watching' })).toBeInTheDocument();
    expect(writes().map((request) => [request.method, request.url, request.body])).toEqual([
      [
        'PATCH',
        '/api/quirks/my-quirks/11/',
        { name: 'Risking her neck', description: 'An absolute daredevil who loves going all out.' },
      ],
      [
        'POST',
        '/api/quirks/my-quirks/',
        {
          kind: 'like',
          name: 'A crowd watching',
          description: 'She is at her best with an audience.',
        },
      ],
    ]);
  });
});

describe("the player's own goals", () => {
  it('keeps goals that are no longer active apart, as history', async () => {
    renderEntries();

    const goals = await screen.findByRole('region', { name: 'Goals' });
    expect(within(goals).getByText('Past goals')).toBeInTheDocument();
    const lists = within(goals).getAllByRole('list');
    expect(
      within(lists[0]).getByRole('button', { name: '1. Win the summer tourney' })
    ).toBeInTheDocument();
    const past = within(lists[1]).getByRole('listitem', { name: 'Pay the debt' });
    expect(past).toHaveTextContent('Completed');
    // History has no visibility control and nothing to do but read it.
    expect(within(past).queryByRole('group', { name: 'Visibility' })).not.toBeInTheDocument();
  });

  it('changes the points of a goal through the one save of the active goals', async () => {
    renderEntries();
    await userEvent.click(await screen.findByRole('button', { name: '1. Win the summer tourney' }));
    const row = screen.getByRole('listitem', { name: 'Win the summer tourney' });
    await userEvent.click(await within(row).findByRole('button', { name: 'Edit' }));
    const points = within(row).getByRole('spinbutton', { name: 'Points' });
    await userEvent.clear(points);
    await userEvent.type(points, '15');
    await userEvent.click(within(row).getByRole('button', { name: 'Save' }));

    const goals = screen.getByRole('region', { name: 'Goals' });
    await waitFor(() =>
      expect(within(goals).getByTestId('goal-points')).toHaveTextContent('15 / 30')
    );
    expect(writes()).toEqual([
      expect.objectContaining({
        method: 'POST',
        url: '/api/goals/my-goals/update/',
        body: {
          goals: [
            {
              id: 3,
              title: 'Win the summer tourney',
              description: 'Before the court leaves for the coast.',
              points: 15,
            },
          ],
        },
      }),
    ]);
  });

  it('retires a goal that has a record by leaving it out of the save', async () => {
    server.records['goal=3'] = [usedOn({ id: 95, goal: 3, goal_title: 'Win the summer tourney' })];
    renderEntries();
    await userEvent.click(await screen.findByRole('button', { name: '1. Win the summer tourney' }));
    const row = screen.getByRole('listitem', { name: 'Win the summer tourney' });
    await within(row).findByRole('list', { name: 'Record' });

    // With a record on it the door reads Retire, and the server keeps the goal as inactive.
    expect(within(row).queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    await userEvent.click(within(row).getByRole('button', { name: 'Retire' }));

    await waitFor(() =>
      expect(writes()).toEqual([
        expect.objectContaining({ url: '/api/goals/my-goals/update/', body: { goals: [] } }),
      ])
    );
  });

  it("completes a goal and shows the server's line", async () => {
    renderEntries();
    await userEvent.click(await screen.findByRole('button', { name: '1. Win the summer tourney' }));
    const row = screen.getByRole('listitem', { name: 'Win the summer tourney' });

    await userEvent.click(await within(row).findByRole('button', { name: 'Complete' }));
    await userEvent.click(within(row).getByRole('button', { name: 'Yes' }));

    expect(await screen.findByRole('status')).toHaveTextContent(
      'You completed a goal for the month. Hurray! 10 xp awarded.'
    );
    const goals = screen.getByRole('region', { name: 'Goals' });
    expect(within(goals).getByTestId('goal-points')).toHaveTextContent('0 / 30');
    expect(writes()).toEqual([
      expect.objectContaining({ method: 'POST', url: '/api/goals/my-goals/3/complete/' }),
    ]);
  });

  it("shows the server's refusal when the points do not fit", async () => {
    server.refusals['POST /api/goals/my-goals/update/'] =
      'Points on one goal exceed the maximum of 30.';
    renderEntries();
    const goals = await screen.findByRole('region', { name: 'Goals' });
    await userEvent.click(within(goals).getByRole('button', { name: 'Add goal' }));
    await userEvent.type(within(goals).getByRole('textbox', { name: 'Title' }), 'Pay the debt');
    await userEvent.click(within(goals).getByRole('button', { name: 'Save' }));

    expect(await within(goals).findByRole('alert')).toHaveTextContent(
      'Points on one goal exceed the maximum of 30.'
    );
  });
});

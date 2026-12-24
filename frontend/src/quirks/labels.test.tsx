/**
 * The name of a kind of entry is written in one place on the web (#5381).
 *
 * The owner renamed the negative quirk from "Hang-up" to "Struggle" on 2026-12-05, with the
 * rule that a name change should be a small change. `labels.ts` holds each kind's names
 * once. Here the three rows are swapped for other names, and every place that names a kind
 * must then read the other name: a chip, a quirk's row and its add button, the groups of
 * the Context menu, the sheet's sections, and the error for a list that would not load. A component that typed a
 * name out would still read it and fail.
 */

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { vi } from 'vitest';
import type { MyGoalsResponse } from '@/goals/types';
import type { EntryLabels } from './labels';
import type { MyQuirksResponse, Reveries } from './types';

const apiFetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>();
const fetchMyGoals = vi.fn<(characterId: number) => Promise<MyGoalsResponse>>();
const updateMyGoals = vi.fn<(characterId: number, goals: unknown[]) => Promise<MyGoalsResponse>>();
const toastError = vi.fn<(message: string) => void>();

vi.mock('./labels', () => {
  const other = (one: string, many: string): EntryLabels => ({
    one,
    oneLower: one.toLowerCase(),
    many,
    manyLower: many.toLowerCase(),
    add: `Add ${one.toLowerCase()}`,
  });
  return {
    ENTRY_LABELS: {
      like: other('Fondness', 'Fondnesses'),
      struggle: other('Vexation', 'Vexations'),
      goal: other('Aim', 'Aims'),
    },
  };
});
vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: (url: string, init?: RequestInit) => apiFetch(url, init),
}));
vi.mock('@/goals/api', () => ({
  fetchMyGoals: (characterId: number) => fetchMyGoals(characterId),
  updateMyGoals: (characterId: number, goals: unknown[]) => updateMyGoals(characterId, goals),
}));
vi.mock('@/roster/useBrowsingIdentity', () => ({
  useBrowsingIdentity: () => ({ entryId: 1, name: 'Kathryn', entry: { character_id: 42 } }),
}));
vi.mock('sonner', () => ({ toast: { error: (message: string) => toastError(message) } }));

import { QuirkSection } from '@/character-creation/components/finaltouches/PersonalEntries';
import { fetchMyQuirks } from './api';
import { CheckContext } from './components/CheckContext';
import { CheckContextChips } from './components/CheckContextChips';
import { ReadOnlyEntries } from './components/sheet/KnownFor';
import { NO_CHECK_CONTEXT } from './checkContext';
import { GoalsPanel } from '@/goals/components/GoalsPanel';
import { makeQuirk } from '@/test/utils/quirkFixtures';

/** The real names, which nothing on the page may still read once the rows are swapped. */
const REAL_NAMES = /Struggle|Like|Goal/;

const PRIVATE = {
  visibility: 'private',
  is_shareable: false,
  public_reach: '',
  secret_level: null,
} as const;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('the names of a like, a struggle and a goal', () => {
  it('reach a chip from the labels module', () => {
    render(
      <CheckContextChips
        context={{
          tagged_check_id: 91,
          tags: [
            { entry_kind: 'goal', id: 3, name: 'Win the summer tourney' },
            { entry_kind: 'like', id: 11, name: 'Risking herself' },
            { entry_kind: 'struggle', id: 13, name: 'Taking the bait' },
          ],
          reverie_spent: false,
        }}
      />
    );

    const chips = screen.getByTestId('check-context-chips');
    expect(chips).toHaveTextContent('Aim: Win the summer tourney');
    expect(chips).toHaveTextContent('Fondness: Risking herself');
    expect(chips).toHaveTextContent('Vexation: Taking the bait');
    expect(chips.textContent).not.toMatch(REAL_NAMES);
  });

  it("reach a quirk's row and its add button from the labels module", () => {
    render(
      <QuirkSection
        kind="struggle"
        heading="Heading"
        entries={[
          { key: 1, quirk: { kind: 'struggle', name: 'Flattery', description: '', ...PRIVATE } },
        ]}
        onAdd={() => {}}
        onPatch={() => {}}
        onRemove={() => {}}
      />
    );

    expect(screen.getByRole('group', { name: 'Vexation 1' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add vexation' })).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: /Struggle/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /struggle/i })).not.toBeInTheDocument();
  });

  it('reach the groups of the Context menu from the labels module', async () => {
    const quirks: MyQuirksResponse = {
      quirks: [
        makeQuirk({
          ...PRIVATE,
          created_at: '2026-12-01T00:00:00Z',
          updated_at: '2026-12-01T00:00:00Z',
          id: 11,
          name: 'Risking herself',
        }),
        makeQuirk({
          ...PRIVATE,
          created_at: '2026-12-01T00:00:00Z',
          updated_at: '2026-12-01T00:00:00Z',
          id: 13,
          kind: 'struggle',
          name: 'Taking the bait',
        }),
      ],
    };
    const reveries: Reveries = { held: 0, limit: 7 };
    apiFetch.mockImplementation((url) =>
      Promise.resolve(json(url.includes('reveries') ? reveries : quirks))
    );
    fetchMyGoals.mockResolvedValue({
      goals: [],
      points_used: 0,
      points_total: 30,
      points_remaining: 30,
      point_limit: 30,
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <CheckContext characterId={42} value={NO_CHECK_CONTEXT} onChange={() => {}} rolls />
      </QueryClientProvider>
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Context' }));
    const groups = within(screen.getByRole('combobox', { name: 'Quirk' })).getAllByRole('group');
    expect(groups.map((group) => group.getAttribute('label'))).toEqual(['Fondnesses', 'Vexations']);
  });

  it("reach the sheet's sections from the labels module", () => {
    render(
      <ReadOnlyEntries
        quirks={[
          {
            id: 11,
            kind: 'like',
            name: 'Risking herself',
            description: '',
            status: 'active',
            ...PRIVATE,
          },
          {
            id: 13,
            kind: 'struggle',
            name: 'Flattery',
            description: '',
            status: 'active',
            ...PRIVATE,
          },
        ]}
        goals={[
          {
            id: 3,
            title: 'Win the summer tourney',
            description: '',
            ordinal: 1,
            points: 10,
            status: 'active',
            ...PRIVATE,
          },
        ]}
      />
    );

    const sections = screen
      .getAllByRole('region')
      .map((section) => section.getAttribute('aria-label'));
    expect(sections).toEqual(['Fondnesses', 'Vexations', 'Aims']);
    expect(screen.getAllByRole('heading').map((heading) => heading.textContent)).toEqual([
      'Fondnesses',
      'Vexations',
      'Aims',
    ]);
  });

  it("reach the goals panel's title, button, empty line and refusal from the labels module", async () => {
    fetchMyGoals.mockResolvedValue({
      goals: [],
      points_used: 0,
      points_total: 30,
      points_remaining: 30,
      point_limit: 30,
    });
    updateMyGoals.mockRejectedValue(new Error(''));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <GoalsPanel />
      </QueryClientProvider>
    );

    expect(await screen.findByText('No aims set yet.')).toBeInTheDocument();
    const panel = screen.getByTestId('goals-panel');
    expect(within(panel).getByText('Aims')).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'Edit Aims' }));
    const dialog = await screen.findByRole('dialog', { name: 'Edit Aims' });
    expect(within(dialog).getByRole('button', { name: 'Add a aim' })).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith('Could not save aims.'));
    expect(panel.textContent).not.toMatch(REAL_NAMES);
    expect(dialog.textContent).not.toMatch(REAL_NAMES);
  });

  it('reach the error for a list that would not load from the labels module', async () => {
    apiFetch.mockResolvedValue(json({}, 500));

    await expect(fetchMyQuirks(42)).rejects.toThrow('Failed to load fondnesses and vexations');
  });
});

describe('the labels module itself', () => {
  it('writes each kind once and works the other forms out from it', async () => {
    const { ENTRY_LABELS } = await vi.importActual<typeof import('./labels')>('./labels');

    expect(Object.keys(ENTRY_LABELS).sort()).toEqual(['goal', 'like', 'struggle']);
    for (const labels of Object.values(ENTRY_LABELS)) {
      expect(labels.manyLower).toBe(labels.many.toLowerCase());
      expect(labels.add).toBe(`Add ${labels.one.toLowerCase()}`);
    }
    expect(ENTRY_LABELS.struggle.one).toBe('Struggle');
    expect(ENTRY_LABELS.struggle.many).toBe('Struggles');
  });
});

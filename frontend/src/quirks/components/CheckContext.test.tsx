/**
 * The Context of a roll (#5381): what it offers, what it hides and what a set-up sends from it.
 *
 * The expected fields are the server's three request fields (`tag_goal_id`, `tag_quirk_id`,
 * `spend_reverie`, `world/quirks/check_context.py`) and the demo's rules: one goal and one
 * quirk at most, one "Reverie" checkbox with held/limit, nothing shown that has no data.
 */

import { useState } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { vi } from 'vitest';
import type { CharacterGoal, MyGoalsResponse } from '@/goals/types';
import { NO_CHECK_CONTEXT, checkContextFields, entryTagFields } from '../checkContext';
import type { CheckContextDraft, MyQuirksResponse, Quirk, Reveries } from '../types';

const fetchMyGoals = vi.fn<(characterId: number) => Promise<MyGoalsResponse>>();
const fetchMyQuirks = vi.fn<(characterId: number) => Promise<MyQuirksResponse>>();
const fetchReveries = vi.fn<(characterId: number) => Promise<Reveries>>();

vi.mock('@/goals/api', () => ({
  fetchMyGoals: (characterId: number) => fetchMyGoals(characterId),
}));
vi.mock('../api', () => ({
  fetchMyQuirks: (characterId: number) => fetchMyQuirks(characterId),
  fetchReveries: (characterId: number) => fetchReveries(characterId),
}));

import { CheckContext, ContextField } from './CheckContext';

function goal(over: Partial<CharacterGoal>): CharacterGoal {
  return {
    id: 1,
    title: 'Win the summer tourney',
    description: '',
    ordinal: 1,
    points: 10,
    status: 'active',
    visibility: 'private',
    is_shareable: false,
    public_reach: '',
    secret_level: null,
    completed_at: null,
    updated_at: '2026-12-01T00:00:00Z',
    ...over,
  };
}

function quirk(over: Partial<Quirk>): Quirk {
  return {
    id: 1,
    kind: 'like',
    name: 'Risking herself',
    description: '',
    status: 'active',
    visibility: 'private',
    is_shareable: false,
    public_reach: '',
    secret_level: null,
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    ...over,
  } as Quirk;
}

function goalsOf(goals: CharacterGoal[]): MyGoalsResponse {
  return { goals, points_used: 0, points_total: 30, points_remaining: 30, point_limit: 30 };
}

const KATHRYN_GOALS = goalsOf([
  goal({ id: 4, ordinal: 3, title: 'Outshine her mother' }),
  goal({ id: 3, title: 'Win the summer tourney' }),
  goal({ id: 5, ordinal: 2, title: 'A goal she finished', status: 'completed' }),
]);
const KATHRYN_QUIRKS: MyQuirksResponse = {
  quirks: [
    quirk({ id: 11, name: 'Risking herself' }),
    quirk({ id: 12, name: 'A crowd watching' }),
    quirk({ id: 13, kind: 'struggle', name: 'Taking the bait' }),
    quirk({ id: 14, kind: 'struggle', name: 'Being told to wait' }),
    quirk({ id: 15, kind: 'struggle', name: 'A struggle she set aside', status: 'inactive' }),
    quirk({ id: 16, name: 'A like she hid', status: 'hidden' }),
  ],
};

interface HarnessProps {
  characterId?: number | null;
  rolls?: boolean;
  start?: CheckContextDraft;
  children?: React.ReactNode;
}

/** A set-up in miniature: it holds the draft and shows what it would send. */
function Harness({ characterId = 42, rolls = true, start, children }: HarnessProps) {
  const [draft, setDraft] = useState<CheckContextDraft>(start ?? NO_CHECK_CONTEXT);
  return (
    <>
      <CheckContext characterId={characterId} value={draft} onChange={setDraft} rolls={rolls}>
        {children}
      </CheckContext>
      <output data-testid="sent">
        {JSON.stringify(rolls ? checkContextFields(draft) : entryTagFields(draft))}
      </output>
    </>
  );
}

function renderContext(props: HarnessProps = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Harness {...props} />
    </QueryClientProvider>
  );
}

function sent(): unknown {
  return JSON.parse(screen.getByTestId('sent').textContent ?? '{}');
}

async function openContext() {
  fireEvent.click(await screen.findByRole('button', { name: 'Context' }));
}

beforeEach(() => {
  fetchMyGoals.mockReset().mockResolvedValue(KATHRYN_GOALS);
  fetchMyQuirks.mockReset().mockResolvedValue(KATHRYN_QUIRKS);
  fetchReveries.mockReset().mockResolvedValue({ held: 2, limit: 7 });
});

describe('CheckContext', () => {
  it("reads the active character's own entries and no one else's", async () => {
    renderContext({ characterId: 42 });
    await openContext();
    expect(fetchMyGoals).toHaveBeenCalledWith(42);
    expect(fetchMyQuirks).toHaveBeenCalledWith(42);
    expect(fetchReveries).toHaveBeenCalledWith(42);
  });

  it('lists active goals, and active quirks under Likes and Struggles', async () => {
    renderContext();
    await openContext();

    const goals = within(screen.getByRole('combobox', { name: 'Goal' })).getAllByRole('option');
    expect(goals.map((option) => option.textContent)).toEqual([
      'None',
      '1. Win the summer tourney',
      '3. Outshine her mother',
    ]);

    const quirks = screen.getByRole('combobox', { name: 'Quirk' });
    const groups = within(quirks).getAllByRole('group');
    expect(groups.map((group) => group.getAttribute('label'))).toEqual(['Likes', 'Struggles']);
    expect(
      within(groups[0])
        .getAllByRole('option')
        .map((o) => o.textContent)
    ).toEqual(['Risking herself', 'A crowd watching']);
    expect(
      within(groups[1])
        .getAllByRole('option')
        .map((o) => o.textContent)
    ).toEqual(['Taking the bait', 'Being told to wait']);

    expect(screen.getByRole('checkbox', { name: 'Reverie' })).toBeEnabled();
    expect(screen.getByTestId('check-context-reveries')).toHaveTextContent('2/7');
  });

  it('sends nothing until something is chosen, then the three fields', async () => {
    renderContext();
    await openContext();
    expect(sent()).toEqual({});

    fireEvent.change(screen.getByRole('combobox', { name: 'Goal' }), { target: { value: '3' } });
    fireEvent.change(screen.getByRole('combobox', { name: 'Quirk' }), { target: { value: '13' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Reverie' }));
    expect(sent()).toEqual({ tag_goal_id: 3, tag_quirk_id: 13, spend_reverie: true });

    // One quirk at most: choosing another replaces the first, and None clears it.
    fireEvent.change(screen.getByRole('combobox', { name: 'Quirk' }), { target: { value: '11' } });
    expect(sent()).toEqual({ tag_goal_id: 3, tag_quirk_id: 11, spend_reverie: true });
    fireEvent.change(screen.getByRole('combobox', { name: 'Quirk' }), { target: { value: '' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Reverie' }));
    expect(sent()).toEqual({ tag_goal_id: 3 });
  });

  it('disables the Reverie checkbox when none is held', async () => {
    fetchReveries.mockResolvedValue({ held: 0, limit: 7 });
    renderContext();
    await openContext();

    const reverie = await screen.findByRole('checkbox', { name: 'Reverie' });
    expect(reverie).toBeDisabled();
    expect(screen.getByTestId('check-context-reveries')).toHaveTextContent('0/7');
    fireEvent.click(reverie);
    expect(sent()).toEqual({});
  });

  it('shows no menu for a character with no goals, no quirks and no reverie held', async () => {
    fetchMyGoals.mockResolvedValue(goalsOf([]));
    fetchMyQuirks.mockResolvedValue({ quirks: [] });
    fetchReveries.mockResolvedValue({ held: 0, limit: 7 });
    renderContext();

    await waitFor(() => expect(fetchReveries).toHaveBeenCalled());
    await waitFor(() => expect(fetchMyGoals).toHaveBeenCalled());
    expect(screen.queryByTestId('check-context')).not.toBeInTheDocument();
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  });

  it('shows no empty select: only the kinds of entry the character has', async () => {
    fetchMyGoals.mockResolvedValue(goalsOf([]));
    fetchMyQuirks.mockResolvedValue({
      quirks: [quirk({ id: 13, kind: 'struggle', name: 'Bait' })],
    });
    renderContext();
    await openContext();

    expect(await screen.findByRole('combobox', { name: 'Quirk' })).toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: 'Goal' })).not.toBeInTheDocument();
    const groups = within(screen.getByRole('combobox', { name: 'Quirk' })).getAllByRole('group');
    expect(groups.map((group) => group.getAttribute('label'))).toEqual(['Struggles']);
  });

  it('leaves the reverie out where nothing is rolled, and never asks for it', async () => {
    renderContext({ rolls: false });
    await openContext();

    expect(await screen.findByRole('combobox', { name: 'Goal' })).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: 'Reverie' })).not.toBeInTheDocument();
    expect(fetchReveries).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole('combobox', { name: 'Goal' }), { target: { value: '4' } });
    expect(sent()).toEqual({ tag_goal_id: 4 });
  });

  it('asks for nothing and lists no entry with no character, and still holds a set-up control', async () => {
    renderContext({
      characterId: null,
      children: (
        <ContextField label="Effort">
          <button type="button">Medium</button>
        </ContextField>
      ),
    });
    await openContext();

    expect(screen.getByText('Effort')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Medium' })).toBeInTheDocument();
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
    expect(fetchMyGoals).not.toHaveBeenCalled();
    expect(fetchMyQuirks).not.toHaveBeenCalled();
    expect(fetchReveries).not.toHaveBeenCalled();
  });

  it('drops a pick the character no longer has, so it is never sent', async () => {
    // Goal 5 is completed and quirk 15 set aside; the reverie was spent elsewhere.
    fetchReveries.mockResolvedValue({ held: 0, limit: 7 });
    renderContext({ start: { goalId: 5, quirkId: 15, spendReverie: true } });

    await waitFor(() => expect(sent()).toEqual({}));
  });
});

/**
 * The tie page (#3957) — one side of a tie, shaped by the audience the server sent.
 *
 * The page never decides what a viewer may know. It reads the nulls: no `depth` means
 * no Depth readout anywhere on the page, and an audience that is not the owner means
 * no AP field, no label doors and no tier claim. A tie the viewer may not see arrives
 * as a 404 and renders as not found, never as a refusal.
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { TieNotFoundError } from '../../api';
import { TiePage } from '../TiePage';
import { makeLabel, makeTie, STREAM, TYPES } from '../../components/__tests__/fixtures';

const useTie = vi.fn();
const useTieStream = vi.fn();
const declare = vi.fn();

vi.mock('@/relationships/queries', () => ({
  useTie: (id: number | null) => useTie(id),
  useTieStream: (id: number | null) => useTieStream(id),
  useRelationshipTypes: () => ({ data: TYPES, isLoading: false }),
  useDeclareLabel: () => ({ mutate: declare, isPending: false }),
  useShiftLabel: () => ({ mutate: vi.fn(), isPending: false }),
  useEndLabel: () => ({ mutate: vi.fn(), isPending: false }),
  useAdvanceAwareness: () => ({ mutate: vi.fn(), isPending: false }),
  useSetTieAllocation: () => ({ mutate: vi.fn(), isPending: false }),
  useAdvanceTier: () => ({ mutate: vi.fn(), isPending: false }),
  useSetTieSummary: () => ({ mutate: vi.fn(), isPending: false }),
}));

const useRosterEntryQuery = vi.fn();
const useMyRosterEntriesQuery = vi.fn();
vi.mock('@/roster/queries', () => ({
  useRosterEntryQuery: (id: number) => useRosterEntryQuery(id),
  useMyRosterEntriesQuery: () => useMyRosterEntriesQuery(),
}));

const useCharacterSheetQuery = vi.fn();
vi.mock('@/character_sheets/queries', () => ({
  useCharacterSheetQuery: (id: number) => useCharacterSheetQuery(id),
}));

const useJournalEntries = vi.fn();
vi.mock('@/journals/queries', () => ({
  useJournalEntries: () => useJournalEntries(),
}));

const usePersonaSearch = vi.fn();
vi.mock('@/roster/usePersonaSearch', () => ({
  usePersonaSearch: (term: string) => usePersonaSearch(term),
}));

function renderPage(tieId = '77', search = '') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/characters/9/ties/${tieId}${search}`]}>
        <Routes>
          <Route path="/characters/:id/ties/:tieId" element={<TiePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useTie.mockReturnValue({ data: makeTie(), isLoading: false, error: null });
  useTieStream.mockReturnValue({ data: STREAM, isLoading: false, error: null });
  useCharacterSheetQuery.mockReturnValue({ data: { plate_ink: 'verdigris' } });
  useJournalEntries.mockReturnValue({ data: { results: [] } });
  usePersonaSearch.mockReturnValue({ results: [], isFetching: false });
  useRosterEntryQuery.mockReturnValue({
    data: { id: 9, character: { id: 5, name: 'Ilsavet du Verane' }, fullname: 'Ilsavet du Verane' },
    isLoading: false,
  });
  useMyRosterEntriesQuery.mockReturnValue({ data: [{ id: 9 }] });
});

describe('TiePage', () => {
  it('names the other side, with the viewed character above it', () => {
    renderPage();
    expect(screen.getByRole('heading', { name: 'Corvin Ashe' })).toBeInTheDocument();
    expect(screen.getByText('Ilsavet du Verane and')).toBeInTheDocument();
  });

  it('prints the depth against the next threshold, and the tier under it', () => {
    renderPage();
    expect(screen.getByRole('button', { name: /340/ })).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByText('Tier 2')).toBeInTheDocument();
  });

  it('carries the labels and the summary', () => {
    renderPage();
    expect(screen.getByText('Lover (Clandestine)')).toBeInTheDocument();
    expect(screen.getByText('Enemy (Private)')).toBeInTheDocument();
    expect(screen.getByText('He was waiting at the north gate.')).toBeInTheDocument();
  });

  it('says there is no thread rather than leaving the line off', () => {
    renderPage();
    expect(screen.getByText('Thread: none yet.')).toBeInTheDocument();
  });

  it('gives the owner the write blocks', () => {
    renderPage();
    expect(screen.getByLabelText('AP this week')).toBeInTheDocument();
    expect(screen.getByText('Advance Relationship Tier')).toBeInTheDocument();
    // The server's number (7 XP per tier, tier 3), not ten per tier.
    expect(screen.getByText('Cost: 21 XP')).toBeInTheDocument();
  });

  // Regression for #6123: the server refuses every tier claim about a companion.
  it('offers no tier on a tie with a companion', () => {
    useTie.mockReturnValue({
      data: makeTie({ target_persona: null, target_companion: 4 }),
      isLoading: false,
      error: null,
    });
    renderPage();
    expect(screen.queryByText('Advance Relationship Tier')).not.toBeInTheDocument();
  });

  // Regression for #6081: an entry already used for a tier was offered, then refused.
  it('offers only entries that no tier has used', () => {
    useJournalEntries.mockReturnValue({
      data: {
        results: [
          { id: 501, title: 'What I did not say to Corvin' },
          { id: 510, title: 'A fresh page' },
        ],
      },
    });
    renderPage();
    expect(screen.getByRole('button', { name: 'A fresh page' })).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: 'What I did not say to Corvin' })
    ).not.toBeInTheDocument();
  });

  // Regression for #6081: with nothing to pick, the box did not say what it wanted.
  it('says an entry is needed when there is none to use', () => {
    renderPage();
    expect(screen.getByText('Write a journal entry about Corvin Ashe first.')).toBeInTheDocument();
  });

  it('gives a third party no numbers, no AP and no doors', () => {
    useTie.mockReturnValue({
      data: makeTie({
        audience: 'third_party',
        is_own_side: false,
        labels: [makeLabel({ id: 1, awareness: 'public', type_name: 'Rival' })],
        depth: null,
        next_tier_threshold: null,
        next_tier_cost: null,
        breakdown: null,
        thread: null,
        ap_this_week: null,
      }),
      isLoading: false,
      error: null,
    });
    renderPage();
    expect(screen.getByRole('heading', { name: 'Corvin Ashe' })).toBeInTheDocument();
    expect(screen.getByText('Rival')).toBeInTheDocument();
    expect(screen.queryByText('Depth')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('AP this week')).not.toBeInTheDocument();
    expect(screen.queryByText('Advance Relationship Tier')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Declare another' })).not.toBeInTheDocument();
    expect(screen.queryByText('Ilsavet du Verane and')).not.toBeInTheDocument();
  });

  it('renders a tie it may not see as not found', () => {
    useTie.mockReturnValue({ data: undefined, isLoading: false, error: new TieNotFoundError() });
    renderPage();
    expect(screen.getByText('Tie not found.')).toBeInTheDocument();
  });

  it('offers only the picker when declaring a new tie', () => {
    renderPage('new');
    expect(useTie).toHaveBeenCalledWith(null);
    expect(screen.getByLabelText('About a character')).toBeInTheDocument();
    expect(screen.queryByLabelText('AP this week')).not.toBeInTheDocument();
  });

  // C1: `--plate-ground` and `--plate-accent` are declared only by `.refsheet[data-ink=…]`,
  // so without the attribute the night plate has no ground and its near-white ink lands
  // on paper. The class being in the markup is not the rule reaching the page.
  it("prints the plate in the owner's ink", () => {
    const { container } = renderPage();
    expect(container.querySelector('.refsheet')).toHaveAttribute('data-ink', 'verdigris');
  });

  it('falls back to the default ink before the sheet payload arrives', () => {
    useCharacterSheetQuery.mockReturnValue({ data: undefined });
    const { container } = renderPage();
    expect(container.querySelector('.refsheet')).toHaveAttribute('data-ink', 'ember');
  });

  it('inks the declare page too', () => {
    const { container } = renderPage('new');
    expect(container.querySelector('.refsheet')).toHaveAttribute('data-ink', 'verdigris');
  });

  // C2: `tie_audience` short-circuits on staffness, so STAFF says nothing about whose
  // side this is — and four of the seven writes resolve their side from the CALLER's
  // sheet, so a door opened here wrote a row on the staff character's own tie.
  it("gives staff reading someone else's tie no write doors at all", () => {
    useTie.mockReturnValue({
      data: makeTie({ audience: 'staff', is_own_side: false }),
      isLoading: false,
      error: null,
    });
    renderPage();
    expect(screen.getByRole('heading', { name: 'Corvin Ashe' })).toBeInTheDocument();
    expect(screen.queryByLabelText('AP this week')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Declare another' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
    expect(screen.queryByText('Advance Relationship Tier')).not.toBeInTheDocument();
  });

  it('gives staff their write doors back on their own tie', () => {
    useTie.mockReturnValue({
      data: makeTie({ audience: 'staff', is_own_side: true }),
      isLoading: false,
      error: null,
    });
    renderPage();
    expect(screen.getByLabelText('AP this week')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Declare another' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument();
  });

  // I2: the page must name the person a Declare would write toward, and the id it writes
  // must come from a match it printed — never from the query string on its own.
  it('names the preselected character before anything can be declared', () => {
    usePersonaSearch.mockReturnValue({
      results: [{ id: 91, name: 'Corvin Ashe', character_sheet: 12 }],
      isFetching: false,
    });
    renderPage('new', '?persona=91&name=Corvin%20Ashe');
    expect(screen.getByRole('heading', { name: 'Corvin Ashe' })).toBeInTheDocument();
    expect(screen.getByLabelText('About a character')).toHaveValue('Corvin Ashe');
  });

  it('opens the new tie once it is declared', async () => {
    usePersonaSearch.mockReturnValue({
      results: [{ id: 91, name: 'Corvin Ashe', character_sheet: 12 }],
      isFetching: false,
    });
    declare.mockImplementation((_body, { onSuccess }) =>
      onSuccess({ success: true, message: '', data: { relationship_id: 88 } })
    );
    renderPage('new', '?persona=91&name=Corvin%20Ashe');
    await userEvent.click(screen.getByRole('button', { name: new RegExp(TYPES[0].name) }));
    await userEvent.click(screen.getByRole('button', { name: 'Declare' }));
    expect(useTie).toHaveBeenLastCalledWith(88);
    expect(screen.queryByLabelText('About a character')).not.toBeInTheDocument();
  });

  it('opens no heading at all until a person is chosen', () => {
    renderPage('new');
    expect(screen.queryByRole('heading')).not.toBeInTheDocument();
    expect(screen.queryByText('Declare a tie')).not.toBeInTheDocument();
  });

  // The route's `:id` and `:tieId` are independent, so a hand-typed URL could otherwise
  // print one character's name above another character's tie — the same shape as C2.
  it('never wears a journal band on a scene row, private or not', () => {
    // `is_public` carries two different meanings in one stream: on an entry it is the
    // white/black journal distinction, on a scene it is the scene's own privacy mode.
    // A PRIVATE scene the viewer took part in is not a black journal (#3957 final review).
    renderPage();
    const scene = screen.getByText('The long room, after').closest('article');
    expect(scene).not.toBeNull();
    expect(scene).not.toHaveClass('jr-black');
    expect(scene?.textContent).not.toMatch(/Black journal/i);
    // The black ENTRY still wears it, so this is a guard and not a silencing.
    const entry = screen.getByText('What I did not say to Corvin').closest('article');
    expect(entry?.textContent).toMatch(/Black journal/i);
  });

  it('will not name a route character who does not own the side', () => {
    useRosterEntryQuery.mockReturnValue({
      data: { id: 9, character: { id: 404, name: 'Someone Else' }, fullname: 'Someone Else' },
      isLoading: false,
    });
    renderPage();
    expect(screen.getByRole('heading', { name: 'Corvin Ashe' })).toBeInTheDocument();
    expect(screen.queryByText('Someone Else and')).not.toBeInTheDocument();
    // And the stream's "By {owner}" pill vanishes rather than reading "By ".
    expect(screen.queryByRole('button', { name: /^By / })).toHaveTextContent('By Corvin');
  });

  it('will not name a route character the viewer does not play on the declare page', () => {
    // The eyebrow is nested inside the `matched &&` block, so this has to resolve a
    // persona first — without one the whole Stack never mounts and the ownership check
    // is never reached, which is exactly how the first spelling of this test passed
    // whether or not the gate existed.
    usePersonaSearch.mockReturnValue({
      results: [{ id: 91, name: 'Corvin Ashe', character_sheet: 12 }],
      isFetching: false,
    });
    useMyRosterEntriesQuery.mockReturnValue({ data: [{ id: 1234 }] });
    renderPage('new', '?persona=91&name=Corvin%20Ashe');
    // The person the declare would write toward is still named...
    expect(screen.getByRole('heading', { name: 'Corvin Ashe' })).toBeInTheDocument();
    // ...but the route's character is not the caller's, so nothing claims the other end.
    expect(screen.queryByText('Ilsavet du Verane and')).not.toBeInTheDocument();
  });
});

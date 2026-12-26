/**
 * Switching characters on a page that keeps lists under one name for all of them.
 *
 * Regression for #5831.
 *
 * The real Hall card, training card and voyage panel, the app's own query client (five
 * minute `staleTime`) and `apiFetch`; only `fetch` is faked, and it answers by the
 * `X-Character-ID` it is sent, as the server does.
 */
import { QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ErrorBoundary } from 'react-error-boundary';
import { Provider } from 'react-redux';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { AuthProvider } from '@/components/AuthProvider';
import type { AccountData } from '@/evennia_replacements/types';
import { CharactersBand } from '@/home/hall/CharactersBand';
import { WorldBand } from '@/home/hall/WorldBand';
import { OrgBooksPage } from '@/org_books/pages/OrgBooksPage';
import { TrainingCard } from '@/progression/components/advancement/TrainingCard';
import { queryClient } from '@/queryClient';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import type { MyRosterEntry } from '@/roster/types';
import { setAccount } from '@/store/authSlice';
import { resetGame } from '@/store/gameSlice';
import { store } from '@/store/store';
import { VoyagePanel } from '@/travel/components/VoyagePanel';

function entry(id: number, characterId: number, name: string): MyRosterEntry {
  return {
    id,
    name,
    character_id: characterId,
    profile_picture_url: null,
    loan: null,
    npc_notes: null,
    is_crowd_voice: false,
    is_story_npc: false,
    primary_persona_id: id,
    active_persona_id: id,
    unread_narrative_count: 0,
    unread_direct: 0,
    has_ambient_unread: false,
    attention_as_of_id: 0,
    lifecycle_state: 'ALIVE',
    roster_type: 'Active',
    character_type: 'PC',
    activity_state: 'ACTIVE',
    activity_requirement: 'NONE',
    creation_provenance: 'player',
    thaw_available_at: null,
    session_count: 0,
    room_name: null,
  };
}

const ARIA = entry(1, 42, 'Aria');
const BIANCA = entry(2, 43, 'Bianca');
const ROSTER = [ARIA, BIANCA];

/** What each character has; the empty string is a request that names no character. */
const SKILL: Record<string, string> = { '42': 'Fencing', '43': 'Sailing' };
const DESTINATION: Record<string, string> = { '42': 'Arx Harbour', '43': 'Far Isle' };

const BOOKS = {
  organization_id: 4,
  organization_name: 'House Coffers',
  balance: 0,
  graft_pct: 10,
  uncollected_total: 50,
  steward_role_id: 9,
  spend_rank_max: 1,
  income_streams: [],
  debts: [],
  obligations: [],
  contributions: [],
  ledger: [],
};

/** The account's saved character, moved by `POST /api/roster/entries/select/`. */
let saved: MyRosterEntry | null;
/** Every list request, as `<path> <character>`. */
let asked: string[];
/** Set to hold the next training answer back until it is called. */
let holdTraining: { release?: () => void } | null;
/** The books and the Crier do not get through, as during a restart of the server. */
let cutOff: boolean;

function account(): AccountData {
  return {
    id: 7,
    username: 'two-characters',
    is_staff: false,
    is_gm: false,
    available_characters: ROSTER.map((each) => ({
      roster_entry_id: each.id,
      name: each.name,
    })),
    selected_entry: saved && {
      id: saved.id,
      name: saved.name,
      character_id: saved.character_id,
    },
  } as unknown as AccountData;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

async function server(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const path = new URL(String(input)).pathname;
  // As the server does: a request that names no character is answered for the saved one.
  const character =
    new Headers(init?.headers).get('X-Character-ID') ?? String(saved?.character_id ?? '');
  if (path === '/api/user/') return json(account());
  if (path === '/api/roster/entries/mine/') return json(ROSTER);
  if (path === '/api/roster/entries/select/') {
    const id = JSON.parse(String(init?.body)).entry_id as number | null;
    // The save lands after the requests that left with it.
    await new Promise((resolve) => setTimeout(resolve, 20));
    saved = ROSTER.find((each) => each.id === id) ?? null;
    return json({ selected_entry_id: id, selected_entry: account().selected_entry });
  }
  if (path === '/api/skills/training-allocations/') {
    asked.push(`training ${character}`);
    const skill = SKILL[character];
    const answer = json({
      remaining_weekly_budget: 10,
      allocations: skill
        ? [
            {
              id: Number(character),
              skill: { id: 1, name: skill },
              specialization: null,
              mentor: null,
              ap_amount: 3,
              is_self_study: true,
            },
          ]
        : [],
    });
    if (holdTraining && !holdTraining.release) {
      return new Promise((resolve) => {
        holdTraining!.release = () => resolve(answer);
      });
    }
    return answer;
  }
  if (path === '/api/currency/org-books/4/') {
    asked.push(`books ${character}`);
    if (cutOff) throw new TypeError('Failed to fetch');
    // Only Aria belongs to the house.
    return character === '42'
      ? json(BOOKS)
      : json({ detail: 'You are not a member of that organization.' }, 403);
  }
  if (path === '/api/travel/voyages/') {
    asked.push(`voyages ${character}`);
    const destination = DESTINATION[character];
    return json(
      destination
        ? [
            {
              id: Number(character),
              status: 'DRAFT',
              destination_name: destination,
              travel_method_name: 'Ship',
              leader_id: Number(character),
              participants: [],
              route_hubs: [],
              current_leg_index: 0,
            },
          ]
        : []
    );
  }
  if (path === '/api/narrative/gemits/') {
    asked.push(`crier ${character}`);
    if (cutOff) throw new TypeError('Failed to fetch');
    const body = character === '42' ? 'The gates are shut.' : 'The gates are open.';
    return json({ results: [{ id: 1, body, sent_at: '2026-12-25T20:00:00Z' }] });
  }
  if (path.startsWith('/api/clock')) return json(null);
  return json([]);
}

/** The voyage panel takes its character from the page, as the real pages give it. */
function Voyages() {
  const { entry: mine } = useBrowsingIdentity();
  return <VoyagePanel characterId={mine?.character_id ?? 0} />;
}

function renderPage() {
  return render(
    <Provider store={store}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <MemoryRouter>
            <CharactersBand characters={ROSTER} />
            <TrainingCard />
            <Voyages />
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>
    </Provider>
  );
}

/** A character's card in the Hall, not its actions menu. */
function card(name: string): HTMLElement {
  return screen.getByText(name, { selector: 'span.theme-heading' }).closest('button')!;
}

/** Waits until nothing is being asked, so a count of the requests is final. */
async function settled() {
  await waitFor(() => expect(queryClient.isFetching()).toBe(0));
}

function lists(): string[] {
  return [...asked].sort();
}

beforeEach(() => {
  saved = ARIA;
  asked = [];
  holdTraining = null;
  cutOff = false;
  sessionStorage.clear();
  queryClient.clear();
  store.dispatch(resetGame());
  store.dispatch(setAccount(null));
  vi.stubGlobal('fetch', vi.fn(server));
});

afterEach(async () => {
  // A save still on its way would move the next test's saved character.
  await waitFor(() => expect(queryClient.isMutating()).toBe(0));
  vi.unstubAllGlobals();
});

describe('a tab that changes its character (#5831)', () => {
  it("reads the second character's rows after the Hall card is pressed", async () => {
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText('Fencing')).toBeInTheDocument();
    expect(await screen.findByText('Draft Voyage to Arx Harbour')).toBeInTheDocument();

    await user.click(card('Bianca'));

    expect(await screen.findByText('Sailing')).toBeInTheDocument();
    expect(await screen.findByText('Draft Voyage to Far Isle')).toBeInTheDocument();
    expect(screen.queryByText('Fencing')).not.toBeInTheDocument();
    expect(screen.queryByText('Draft Voyage to Arx Harbour')).not.toBeInTheDocument();
  });

  it('asks for each list once in a fresh tab, and once more for a switch', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText('Fencing');
    await settled();
    // A fresh tab has stored no character yet, so its first requests name none or the
    // saved one. Either way there is one request for each list.
    expect(asked.map((each) => each.split(' ')[0]).sort()).toEqual(['training', 'voyages']);

    asked = [];
    await user.click(card('Bianca'));
    await screen.findByText('Sailing');
    await settled();

    expect(lists()).toEqual(['training 43', 'voyages 43']);
  });

  it('does not bring the old character back after Clear Active Character', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText('Fencing');
    await settled();
    asked = [];

    await user.click(screen.getByRole('button', { name: /Clear Active Character/i }));
    expect(await screen.findByTestId('training-empty')).toBeInTheDocument();
    await settled();

    expect(store.getState().game.browsingEntryId).toBeNull();
    expect(sessionStorage.getItem('arx.tabIdentity')).toBeNull();
    // Asked once the server has saved "none", so no list is answered for Aria again.
    expect(asked).toContain('training ');
    expect(asked.filter((each) => each.endsWith('42'))).toEqual([]);
    expect(screen.queryByText('Fencing')).not.toBeInTheDocument();
  });

  it('reads again when a tab with no saved character picks one', async () => {
    saved = null;
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByTestId('training-empty')).toBeInTheDocument();
    await settled();

    await user.click(card('Aria'));

    expect(await screen.findByText('Fencing')).toBeInTheDocument();
  });

  it('refuses a page to one character and still shows it to the other', async () => {
    // Regression for #5831. A refusal stood in the way of the character who may read the
    // page, and it was asked for three times while the other character's figures showed.
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const user = userEvent.setup();
    render(
      <Provider store={store}>
        <QueryClientProvider client={queryClient}>
          <AuthProvider>
            <MemoryRouter>
              <CharactersBand characters={ROSTER} />
              <Link to="/orgs/4/books">Books</Link>
              <Link to="/">Hall</Link>
              <Routes>
                <Route path="/" element={null} />
                <Route path="/orgs/:orgId/books" element={<OrgBooksPage />} />
              </Routes>
            </MemoryRouter>
          </AuthProvider>
        </QueryClientProvider>
      </Provider>
    );
    const openBooksAs = async (name: string) => {
      await user.click(screen.getByRole('link', { name: 'Hall' }));
      await user.click(card(name));
      asked = [];
      await user.click(screen.getByRole('link', { name: 'Books' }));
    };
    const refusal = 'You are not a member of that organization.';

    await openBooksAs('Bianca');
    expect(await screen.findByText(refusal)).toBeInTheDocument();

    await openBooksAs('Aria');
    expect(await screen.findByText(/House Coffers/)).toBeInTheDocument();

    await openBooksAs('Bianca');
    expect(await screen.findByText(refusal)).toBeInTheDocument();
    expect(screen.queryByText(/House Coffers/)).not.toBeInTheDocument();
    expect(asked).toEqual(['books 43']);
  });

  it("keeps a page through a failed read, and never the other character's", async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const defaults = queryClient.getDefaultOptions();
    queryClient.setDefaultOptions({ queries: { ...defaults.queries, retry: false } });
    const user = userEvent.setup();
    render(
      <Provider store={store}>
        <QueryClientProvider client={queryClient}>
          <AuthProvider>
            <MemoryRouter initialEntries={['/orgs/4/books']}>
              <CharactersBand characters={ROSTER} />
              <Routes>
                <Route path="/orgs/:orgId/books" element={<OrgBooksPage />} />
              </Routes>
            </MemoryRouter>
          </AuthProvider>
        </QueryClientProvider>
      </Provider>
    );
    expect(await screen.findByText(/House Coffers/)).toBeInTheDocument();
    await settled();

    cutOff = true;
    await act(() => queryClient.invalidateQueries({ queryKey: ['org-books'] }));
    // The page hears of a failed read one turn after the read has ended.
    await act(() => new Promise((resolve) => setTimeout(resolve)));
    expect(asked).toEqual(['books 42', 'books 42']);
    expect(screen.getByText(/House Coffers/)).toBeInTheDocument();

    await user.click(card('Bianca'));
    expect(await screen.findByText('Something went wrong')).toBeInTheDocument();
    expect(screen.queryByText(/House Coffers/)).not.toBeInTheDocument();
    expect(asked).toEqual(['books 42', 'books 42', 'books 43']);
    queryClient.setDefaultOptions(defaults);
  });

  // Regression for a Hall that a switch replaced with "Something went wrong": the Crier had
  // failed to read again for the character before, and the server was back.
  it('shows the Hall to the next character once the server is back', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const defaults = queryClient.getDefaultOptions();
    queryClient.setDefaultOptions({ queries: { ...defaults.queries, retry: false } });
    const user = userEvent.setup();
    render(
      <Provider store={store}>
        <QueryClientProvider client={queryClient}>
          <AuthProvider>
            <MemoryRouter>
              <CharactersBand characters={ROSTER} />
              <ErrorBoundary fallback={<p>Something went wrong</p>}>
                <WorldBand />
              </ErrorBoundary>
            </MemoryRouter>
          </AuthProvider>
        </QueryClientProvider>
      </Provider>
    );
    expect(await screen.findByText('The gates are shut.')).toBeInTheDocument();
    await settled();

    cutOff = true;
    await act(() => queryClient.refetchQueries({ queryKey: ['narrative', 'gemits'] }));
    await act(() => new Promise((resolve) => setTimeout(resolve)));
    expect(screen.getByText('The gates are shut.')).toBeInTheDocument();
    cutOff = false;

    await user.click(card('Bianca'));
    expect(await screen.findByText('The gates are open.')).toBeInTheDocument();
    expect(screen.queryByText('Something went wrong')).not.toBeInTheDocument();
    expect(asked.filter((each) => each.startsWith('crier'))).toEqual([
      'crier 42',
      'crier 42',
      'crier 43',
    ]);
    queryClient.setDefaultOptions(defaults);
  });

  it('drops an answer still on its way for the character before', async () => {
    const user = userEvent.setup();
    holdTraining = {};
    renderPage();
    await screen.findByText('Draft Voyage to Arx Harbour');
    await waitFor(() => expect(holdTraining?.release).toBeDefined());

    await user.click(card('Bianca'));
    expect(await screen.findByText('Sailing')).toBeInTheDocument();
    await act(async () => holdTraining!.release!());

    expect(screen.getByText('Sailing')).toBeInTheDocument();
    expect(screen.queryByText('Fencing')).not.toBeInTheDocument();
  });
});

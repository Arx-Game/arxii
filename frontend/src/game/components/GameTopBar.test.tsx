import { screen, within, fireEvent, render, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import type { ReactNode } from 'react';
import { Provider } from 'react-redux';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';

import { GameTopBar } from './GameTopBar';
import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { store } from '@/store/store';
import {
  resetGame,
  startSession,
  setSessionConnectionStatus,
  setSessionRoom,
  addSceneInteraction,
  addSessionMessage,
  setSceneBaseline,
} from '@/store/gameSlice';
import type { MyRosterEntry } from '@/roster/types';
import type { InteractionWsPayload } from '@/hooks/types';

// GameTopBar reads `sessions`/`active` from Redux (via useAppSelector) and calls
// useGameSocket() — both are safe to exercise for real here, mirroring
// GamePage.test.tsx's "shows game interface when authenticated" case, which
// renders the same component tree without mocking either. WeatherWidget/
// ComfortWidget's queries are `enabled: false` when there's no active
// room/character, so no network calls fire.

// #3412 S4 — GameTopBar's ClockReadout reuses the Hall's useClockQuery
// directly (no relocation needed — see the import comment in GameTopBar.tsx),
// so the mock target is the Hall's queries module, mirroring WorldBand.test.tsx.
const mockUseClockQuery = vi.fn();
vi.mock('@/home/hall/queries', () => ({
  useClockQuery: () => mockUseClockQuery(),
}));

const rosterEntry: MyRosterEntry = {
  id: 1,
  name: 'Aria',
  character_id: 42,
  profile_picture_url: null,
  loan: null,
  npc_notes: null,
  is_crowd_voice: false,
  is_story_npc: false,
  primary_persona_id: 7,
  active_persona_id: 7,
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

// A second, background puppet (#2166) — Aria stays active; Bianca's session
// carries whatever attention state each test sets up.
const rosterEntry2: MyRosterEntry = {
  id: 2,
  name: 'Bianca',
  character_id: 43,
  profile_picture_url: null,
  loan: null,
  npc_notes: null,
  is_crowd_voice: false,
  is_story_npc: false,
  primary_persona_id: 8,
  active_persona_id: 8,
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

function makeWhisperInteraction(
  overrides: Partial<InteractionWsPayload> = {}
): InteractionWsPayload {
  return {
    id: 1,
    persona: { id: 99, name: 'Other', thumbnail_url: '' },
    content: 'psst.',
    mode: 'whisper',
    timestamp: '2026-01-01T00:00:00Z',
    scene_id: 100,
    place_id: null,
    place_name: null,
    receiver_persona_ids: [8],
    target_persona_ids: [],
    ...overrides,
  };
}

describe('GameTopBar', () => {
  beforeEach(() => {
    // Default: no clock resolved yet (loading/disabled) — matches
    // WeatherWidget's own hide-until-resolved default so unrelated tests
    // aren't tripped up by a stray clock readout.
    mockUseClockQuery.mockReturnValue({ data: undefined });
  });

  afterEach(() => {
    // Components are still mounted here; reset inside act so they re-render cleanly.
    act(() => {
      store.dispatch(resetGame());
    });
    vi.clearAllMocks();
  });

  it('shows the "No characters yet" message with both links when the account has zero characters', () => {
    renderWithProviders(<GameTopBar characters={[]} />);

    expect(screen.getByText(/no characters yet/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /browse the roster/i })).toHaveAttribute(
      'href',
      '/roster'
    );
    expect(screen.getByRole('link', { name: /create one/i })).toHaveAttribute(
      'href',
      '/characters/create'
    );
  });

  it('does not show the "No characters yet" message once the account has a character', () => {
    renderWithProviders(<GameTopBar characters={[rosterEntry]} />);

    expect(screen.queryByText(/no characters yet/i)).not.toBeInTheDocument();
  });

  it('distinguishes a connected session that has no confirmed location yet', () => {
    store.dispatch(startSession('Aria'));
    store.dispatch(setSessionConnectionStatus({ character: 'Aria', status: true }));

    renderWithProviders(<GameTopBar characters={[rosterEntry]} />);

    expect(screen.getByText('Waiting for location')).toBeInTheDocument();
    expect(screen.queryByText('In world')).not.toBeInTheDocument();
  });

  // Regression for #4321. A walk pushes `room_state` down this tab's socket; the
  // roster list is not refetched on a move, so its `room_name` is the old room.
  it("names the room this tab's socket is in, and follows a walk", () => {
    const enterRoom = (id: number, name: string) =>
      store.dispatch(
        setSessionRoom({
          character: 'Aria',
          room: {
            id,
            name,
            description: '',
            thumbnail_url: null,
            characters: [],
            objects: [],
            exits: [],
            is_owner: false,
            is_public: true,
            hub: null,
            viewer_place_id: null,
          },
        })
      );
    store.dispatch(startSession('Aria'));
    store.dispatch(setSessionConnectionStatus({ character: 'Aria', status: true }));
    enterRoom(2, 'The Cloister Yard');
    const fromRoster = { ...rosterEntry, session_count: 1, room_name: 'The Cloister Yard' };

    renderWithProviders(<GameTopBar characters={[fromRoster]} />);
    act(() => {
      enterRoom(3, 'The Ashen Chapel');
    });

    expect(screen.getByTestId('tab-room')).toHaveTextContent('The Ashen Chapel');
  });

  describe('background-session attention badge (#2166)', () => {
    function seedBackgroundBianca() {
      // Bianca's session is created first, then Aria's — startSession makes
      // the most-recently-started character active, so this leaves Aria
      // active and Bianca as a background alt session.
      store.dispatch(startSession('Bianca'));
      store.dispatch(startSession('Aria'));
    }

    it('badges a background session with an unseen whisper as a numeric direct count', () => {
      seedBackgroundBianca();
      store.dispatch(setSceneBaseline({ character: 'Bianca', baselineId: 0 }));
      store.dispatch(
        addSceneInteraction({ character: 'Bianca', interaction: makeWhisperInteraction() })
      );

      renderWithProviders(<GameTopBar characters={[rosterEntry, rosterEntry2]} />);

      const biancaButton = screen.getByTitle('Switch to Bianca');
      expect(within(biancaButton).getByText('1')).toBeInTheDocument();
    });

    it('shows a muted ambient dot for a background session with unread but no direct attention', () => {
      seedBackgroundBianca();
      store.dispatch(
        addSessionMessage({
          character: 'Bianca',
          message: { content: 'The room stirs.', timestamp: Date.now(), type: 'text' },
        })
      );

      renderWithProviders(<GameTopBar characters={[rosterEntry, rosterEntry2]} />);

      const biancaButton = screen.getByTitle('Switch to Bianca');
      expect(within(biancaButton).queryByText(/[0-9]/)).not.toBeInTheDocument();
      expect(biancaButton.querySelector('.bg-muted-foreground\\/60')).not.toBeNull();
    });

    it('renders no badge for a background session with no unread attention', () => {
      seedBackgroundBianca();

      renderWithProviders(<GameTopBar characters={[rosterEntry, rosterEntry2]} />);

      const biancaButton = screen.getByTitle('Switch to Bianca');
      expect(within(biancaButton).queryByText(/[0-9]/)).not.toBeInTheDocument();
      expect(biancaButton.querySelector('.bg-muted-foreground\\/60')).toBeNull();
      expect(biancaButton.querySelector('.bg-red-500')).toBeNull();
    });
  });

  describe('server attention baseline (#3774)', () => {
    it('badges a character with no local session from the server value alone', () => {
      store.dispatch(startSession('Aria'));

      renderWithProviders(
        <GameTopBar characters={[rosterEntry, { ...rosterEntry2, unread_direct: 2 }]} />
      );

      // Bianca has no session at all (not started above), so this is the
      // fresh-device case #3774 exists for: the server count must render on
      // its own, not fall through a `sessions[name]` lookup to zero.
      const biancaButton = screen.getByTitle('Connect as Bianca');
      expect(within(biancaButton).getByText('2')).toBeInTheDocument();
    });

    it('adds the live session delta to the server count without double-counting', () => {
      store.dispatch(startSession('Bianca'));
      store.dispatch(startSession('Aria'));
      store.dispatch(setSceneBaseline({ character: 'Bianca', baselineId: 0 }));
      // Below the watermark (attention_as_of_id: 5) -- the server already
      // counted this one, so it must not add to the delta.
      store.dispatch(
        addSceneInteraction({ character: 'Bianca', interaction: makeWhisperInteraction({ id: 3 }) })
      );
      // Above the watermark -- arrived after the server's count, so it's a
      // genuine delta.
      store.dispatch(
        addSceneInteraction({ character: 'Bianca', interaction: makeWhisperInteraction({ id: 9 }) })
      );

      renderWithProviders(
        <GameTopBar
          characters={[rosterEntry, { ...rosterEntry2, unread_direct: 2, attention_as_of_id: 5 }]}
        />
      );

      const biancaButton = screen.getByTitle('Switch to Bianca');
      expect(within(biancaButton).getByText('3')).toBeInTheDocument();
    });

    it('never badges the active character, even when its own server count is nonzero', () => {
      store.dispatch(startSession('Aria'));

      renderWithProviders(<GameTopBar characters={[{ ...rosterEntry, unread_direct: 4 }]} />);

      expect(screen.queryByText('4')).not.toBeInTheDocument();
    });
  });

  describe('no-active duplicate render (#3774 review fold-in)', () => {
    it('renders each character exactly once when there is no active character', () => {
      renderWithProviders(<GameTopBar characters={[rosterEntry, rosterEntry2]} />);

      for (const entry of [rosterEntry, rosterEntry2]) {
        const matches = screen
          .getAllByRole('button')
          .filter(
            (btn) =>
              btn.textContent?.includes(entry.name) ||
              btn.getAttribute('title')?.includes(entry.name)
          );
        expect(matches).toHaveLength(1);
      }
    });
  });

  describe('own-sheet link (#3412 S4)', () => {
    it('renders the sheet link for the active entry, pointing at its RosterEntry id in a new tab', () => {
      store.dispatch(startSession('Aria'));
      renderWithProviders(<GameTopBar characters={[rosterEntry]} />);

      const link = screen.getByRole('link', { name: 'Your character sheet' });
      expect(link).toHaveAttribute('href', '/characters/1');
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener');
    });

    it('omits the sheet link when there is no active entry', () => {
      renderWithProviders(<GameTopBar characters={[rosterEntry]} />);

      expect(screen.queryByRole('link', { name: 'Your character sheet' })).not.toBeInTheDocument();
    });
  });

  describe('clock readout (#3412 S4)', () => {
    it('renders season only (WeatherWidget already shows hh:mm), full date/time/phase in the title tooltip', () => {
      mockUseClockQuery.mockReturnValue({
        data: {
          ic_datetime: '2026-08-20T12:00:00Z',
          year: 1247,
          month: 3,
          month_name: 'Thawing',
          date_display: 'the 12th of the Month of Thawing, Year 1247',
          day: 12,
          hour: 14,
          minute: 5,
          phase: 'day',
          season: 'summer',
          light_level: 1,
          paused: false,
        },
      });
      renderWithProviders(<GameTopBar characters={[]} />);

      const readout = screen.getByLabelText('The world clock');
      expect(readout).toHaveTextContent('Summer');
      expect(readout).not.toHaveTextContent('14:05');
      expect(readout).toHaveAttribute(
        'title',
        'the 12th of the Month of Thawing, Year 1247, 14:05 — Day'
      );
      expect(screen.queryByText('(Paused)')).not.toBeInTheDocument();
    });

    it('shows a paused indicator when the clock is paused', () => {
      mockUseClockQuery.mockReturnValue({
        data: {
          ic_datetime: '2026-08-20T12:00:00Z',
          year: 1247,
          month: 3,
          month_name: 'Thawing',
          date_display: 'the 12th of the Month of Thawing, Year 1247',
          day: 12,
          hour: 14,
          minute: 5,
          phase: 'day',
          season: 'summer',
          light_level: 1,
          paused: true,
        },
      });
      renderWithProviders(<GameTopBar characters={[]} />);

      expect(screen.getByText('(Paused)')).toBeInTheDocument();
    });

    it('hides entirely while loading (no layout jump)', () => {
      mockUseClockQuery.mockReturnValue({ data: undefined });
      renderWithProviders(<GameTopBar characters={[]} />);

      expect(screen.queryByLabelText('The world clock')).not.toBeInTheDocument();
    });

    it('hides entirely on error — no throwOnError, data resolves undefined', () => {
      mockUseClockQuery.mockReturnValue({ data: undefined, isError: true });
      renderWithProviders(<GameTopBar characters={[]} />);

      expect(screen.queryByLabelText('The world clock')).not.toBeInTheDocument();
    });
  });

  describe('combat banner (#3761)', () => {
    it('shows a dismissable combat banner when hasActiveEncounter is true', async () => {
      const user = userEvent.setup();
      const onJumpToCombat = vi.fn();
      renderWithProviders(
        <GameTopBar
          characters={[]}
          hasActiveEncounter={true}
          encounterId={5}
          onJumpToCombat={onJumpToCombat}
        />
      );
      const banner = screen.getByText(/in combat/i);
      expect(banner).toBeInTheDocument();

      await user.click(banner);
      expect(onJumpToCombat).toHaveBeenCalledTimes(1);

      await user.click(screen.getByRole('button', { name: /dismiss/i }));
      expect(screen.queryByText(/in combat/i)).not.toBeInTheDocument();
    });

    it('shows no banner when hasActiveEncounter is false', () => {
      renderWithProviders(<GameTopBar characters={[]} hasActiveEncounter={false} />);
      expect(screen.queryByText(/in combat/i)).not.toBeInTheDocument();
    });

    it('resets its dismissed state when the encounter id changes', () => {
      // A single stable provider tree across both render calls:
      // `renderWithProviders`'s own `rerender` re-renders a bare element with
      // no Provider/QueryClientProvider/Router and would remount the whole
      // tree, masking the dismissed-state question this test asks (same
      // pattern as GamePage.test.tsx's #3760 Task 13 coverage).
      const queryClient = new QueryClient();
      function wrap(ui: ReactNode) {
        return (
          <Provider store={store}>
            <QueryClientProvider client={queryClient}>
              <MemoryRouter>{ui}</MemoryRouter>
            </QueryClientProvider>
          </Provider>
        );
      }

      const { rerender } = render(
        wrap(
          <GameTopBar
            characters={[]}
            hasActiveEncounter={true}
            encounterId={5}
            onJumpToCombat={vi.fn()}
          />
        )
      );
      fireEvent.click(screen.getByRole('button', { name: /dismiss/i }));
      expect(screen.queryByText(/in combat/i)).not.toBeInTheDocument();

      rerender(
        wrap(
          <GameTopBar
            characters={[]}
            hasActiveEncounter={true}
            encounterId={9}
            onJumpToCombat={vi.fn()}
          />
        )
      );
      expect(screen.getByText(/in combat/i)).toBeInTheDocument();
    });
  });
});

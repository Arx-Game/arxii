/**
 * Tests for CombatRail (#2197) — migrated from the deleted CombatScenePage's
 * rail-specific smoke tests (Phase 11).
 *
 * Mocks:
 * - @/roster/queries (useMyRosterEntriesQuery)
 * - @/store/hooks (useAppSelector)
 * - @/combat/CombatTurnPanel (stub — isolates layout smoke tests)
 * - @/combat/components/CombatTacticalMap (stub)
 * - @/combat/modals/DeepLinkModalHost (stub — has its own dedicated test)
 * - fetchEncounter and getCharacterAnima (the queries themselves are real)
 */

import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn().mockReturnValue({
    data: [
      {
        id: 1,
        name: 'Aerande',
        character_id: 10,
        primary_persona_id: 99,
        active_persona_id: 99,
        profile_picture_url: null,
      },
    ],
  }),
}));

vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn().mockReturnValue('Aerande'),
  useAccount: vi.fn().mockReturnValue({ id: 1, username: 'player1' }),
}));

vi.mock('@/combat/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/combat/api')>()),
  fetchEncounter: vi.fn(),
}));

vi.mock('@/magic/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/magic/api')>()),
  getCharacterAnima: vi.fn(),
}));

// Stub CombatTurnPanel — exposes encounterId so we can assert it, and stands in for
// the anima bar by reading the same query.
vi.mock('@/combat/CombatTurnPanel', async () => {
  const { useCharacterAnima } =
    await vi.importActual<typeof import('@/magic/queries')>('@/magic/queries');
  function CombatTurnPanel({
    encounterId,
    characterId,
    characterSheetId,
  }: {
    encounterId: number;
    characterId: number;
    characterSheetId: number;
  }) {
    const { data: anima } = useCharacterAnima(characterId);
    return (
      <div
        data-testid="combat-turn-panel-stub"
        data-encounter-id={encounterId}
        data-character-id={characterId}
        data-character-sheet-id={characterSheetId}
      >
        CombatTurnPanel [{encounterId}]<span data-testid="anima-stub">{anima?.current}</span>
      </div>
    );
  }
  return { CombatTurnPanel };
});

// Stub DeepLinkModalHost — has its own dedicated test; here it would otherwise
// pull in useAppDispatch/useAppSelector against the deepLinkModal slice.
vi.mock('@/combat/modals/DeepLinkModalHost', () => ({
  DeepLinkModalHost: ({ encounterId }: { encounterId: number }) => (
    <div data-testid="deep-link-modal-host-stub" data-encounter-id={encounterId} />
  ),
}));

let mockGmTools: string[] = ['traps'];
vi.mock('@/scenes/components/GMAdjudicationPanel', () => ({
  COMBAT_GM_TOOL_TABS: ['condition', 'dramaticbeat', 'traps'],
  useGMToolTabs: (characterId: number | null) => (characterId === null ? [] : mockGmTools),
}));

// Stub CombatGMTab (#3557): has its own test; here we only assert the tab
// strip mounts it with the rail's props.
vi.mock('@/combat/components/CombatGMTab', () => ({
  CombatGMTab: ({
    sceneId,
    encounterId,
    viewerCanGm,
  }: {
    sceneId: number;
    encounterId: number;
    viewerCanGm: boolean;
  }) => (
    <div
      data-testid="combat-gm-tab-stub"
      data-scene-id={sceneId}
      data-encounter-id={encounterId}
      data-viewer-can-gm={String(viewerCanGm)}
    />
  ),
}));

import * as combatApi from '@/combat/api';
import * as magicApi from '@/magic/api';
import { combatKeys } from '@/combat/queries';
import type { EncounterDetail } from '@/combat/types';
import { CombatRail } from '../CombatRail';
import { CombatPickProvider } from '@/combat/CombatPickContext';
import { makeEncounter } from '@/test/utils/encounterFixtures';

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <CombatPickProvider encounterId={7}>{children}</CombatPickProvider>
      </QueryClientProvider>
    );
  };
}

const fetchEncounter = vi.mocked(combatApi.fetchEncounter);
const fetchAnima = vi.mocked(magicApi.getCharacterAnima);

beforeEach(() => {
  vi.clearAllMocks();
  mockGmTools = ['traps'];
  // Never answers, unless a test says otherwise.
  fetchEncounter.mockReset().mockReturnValue(new Promise(() => {}));
  fetchAnima.mockReset().mockResolvedValue(null);
});

describe('CombatRail — smoke render', () => {
  it('mounts CombatTurnPanel with the resolved encounter id', () => {
    render(<CombatRail sceneId={42} encounterId={7} />, { wrapper: createWrapper() });
    const panel = screen.getByTestId('combat-turn-panel-stub');
    expect(panel).toBeInTheDocument();
    expect(panel).toHaveAttribute('data-encounter-id', '7');
  });

  it('defaults the right rail to the "Turn" tab', () => {
    render(<CombatRail sceneId={42} encounterId={7} />, { wrapper: createWrapper() });
    expect(screen.getByTestId('combat-turn-panel-stub')).toBeInTheDocument();
    expect(screen.queryByTestId('combat-tactical-map')).not.toBeInTheDocument();
  });

  it('has no Map tab; the map is the page main view (#4670)', () => {
    render(<CombatRail sceneId={42} encounterId={7} />, { wrapper: createWrapper() });
    expect(screen.queryByTestId('rail-tab-map')).not.toBeInTheDocument();
  });

  it('passes characterId and characterSheetId from the active roster entry', () => {
    render(<CombatRail sceneId={42} encounterId={7} />, { wrapper: createWrapper() });
    const panel = screen.getByTestId('combat-turn-panel-stub');
    expect(panel).toHaveAttribute('data-character-id', '10');
    expect(panel).toHaveAttribute('data-character-sheet-id', '10');
  });

  it('mounts the deep-link modal host with the resolved encounter id', () => {
    render(<CombatRail sceneId={42} encounterId={7} />, { wrapper: createWrapper() });
    expect(screen.getByTestId('deep-link-modal-host-stub')).toHaveAttribute(
      'data-encounter-id',
      '7'
    );
  });
});

describe('CombatRail — deterministic encounter selection', () => {
  it('forwards exactly the encounter id it is given, not one it re-derives', () => {
    render(<CombatRail sceneId={42} encounterId={99} />, { wrapper: createWrapper() });

    const panel = screen.getByTestId('combat-turn-panel-stub');
    expect(panel).toBeInTheDocument();
    expect(panel).toHaveAttribute('data-encounter-id', '99');
  });
});

describe('CombatRail - GM tab (#3557)', () => {
  it('has no GM tab when the viewer cannot GM the scene', () => {
    render(<CombatRail sceneId={1} encounterId={7} />, { wrapper: createWrapper() });
    expect(screen.queryByTestId('rail-tab-gm')).not.toBeInTheDocument();
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
  });

  // Regression for #5996.
  it('has no GM tab for a player who started the scene and may use nothing in it', async () => {
    mockGmTools = [];
    fetchEncounter.mockResolvedValue(makeEncounter({ id: 7, is_gm: false }));
    render(<CombatRail sceneId={1} encounterId={7} viewerCanGm />, { wrapper: createWrapper() });
    await waitFor(() => expect(screen.queryByTestId('rail-tab-gm')).not.toBeInTheDocument());
  });

  it('shows a GM tab for a scene GM and still defaults to Turn', () => {
    render(<CombatRail sceneId={1} encounterId={7} viewerCanGm />, { wrapper: createWrapper() });
    expect(screen.getByTestId('rail-tab-gm')).toBeInTheDocument();
    expect(screen.getByTestId('rail-tab-turn')).toHaveAttribute('data-state', 'active');
    expect(screen.queryByTestId('combat-gm-tab-stub')).not.toBeInTheDocument();
  });

  it('mounts CombatGMTab with the rail props when the GM tab is selected', async () => {
    const user = userEvent.setup();
    render(<CombatRail sceneId={1} encounterId={7} viewerCanGm />, { wrapper: createWrapper() });
    await user.click(screen.getByTestId('rail-tab-gm'));
    const tab = screen.getByTestId('combat-gm-tab-stub');
    expect(tab).toHaveAttribute('data-scene-id', '1');
    expect(tab).toHaveAttribute('data-encounter-id', '7');
    expect(tab).toHaveAttribute('data-viewer-can-gm', 'true');
  });
});

describe('CombatRail: the anima bar follows the round (#5664)', () => {
  function anima(current: number) {
    return { current, maximum: 10 } as Awaited<ReturnType<typeof magicApi.getCharacterAnima>>;
  }

  function encounterAt(round: number, status: EncounterDetail['status']) {
    return makeEncounter({ id: 7, round_number: round, status });
  }

  /** A client that keeps queries after their readers unmount, as the app's does. */
  function renderRail() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <CombatPickProvider encounterId={7}>
          <CombatRail sceneId={1} encounterId={7} viewerCanGm />
        </CombatPickProvider>
      </QueryClientProvider>
    );
    /** What a poll brings back. */
    const poll = (round: number, status: EncounterDetail['status']) =>
      act(async () => {
        client.setQueryData(combatKeys.encounter(7), encounterAt(round, status));
        // React Query tells its readers on the next macrotask.
        await new Promise((resolve) => setTimeout(resolve, 0));
      });
    return { poll };
  }

  it('does not fetch anima again when the encounter first loads', async () => {
    fetchAnima.mockResolvedValue(anima(9));
    const { poll } = renderRail();
    expect(await screen.findByText('9')).toBeInTheDocument();

    await poll(1, 'declaring');
    expect(fetchAnima).toHaveBeenCalledTimes(1);
  });

  it('fetches anima again when the round or status changes, and not otherwise', async () => {
    fetchAnima.mockResolvedValue(anima(9));
    const { poll } = renderRail();
    expect(await screen.findByText('9')).toBeInTheDocument();
    await poll(1, 'declaring');
    await poll(1, 'declaring');
    expect(fetchAnima).toHaveBeenCalledTimes(1);

    fetchAnima.mockResolvedValue(anima(5));
    await poll(2, 'declaring');
    expect(await screen.findByText('5')).toBeInTheDocument();
    expect(fetchAnima).toHaveBeenCalledTimes(2);
    expect(fetchAnima).toHaveBeenLastCalledWith(10);

    fetchAnima.mockResolvedValue(anima(3));
    await poll(2, 'between_rounds');
    expect(await screen.findByText('3')).toBeInTheDocument();
    expect(fetchAnima).toHaveBeenCalledTimes(3);
  });

  it('fetches anima again for a round that resolved while the GM tab was open', async () => {
    const user = userEvent.setup();
    fetchAnima.mockResolvedValue(anima(9));
    const { poll } = renderRail();
    expect(await screen.findByText('9')).toBeInTheDocument();
    await poll(1, 'declaring');

    await user.click(screen.getByTestId('rail-tab-gm'));
    fetchAnima.mockResolvedValue(anima(5));
    await poll(2, 'declaring');
    await user.click(screen.getByTestId('rail-tab-turn'));

    expect(await screen.findByText('5')).toBeInTheDocument();
    expect(fetchAnima).toHaveBeenCalledTimes(2);
  });
});

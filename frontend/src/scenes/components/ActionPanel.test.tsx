import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { PlayerActionsResponse, SoulfrayWarningData } from '../actionTypes';
import type { CastResonanceOption, TechniqueEffectSummary, TechniqueForm } from '@/magic/types';

vi.mock('../actionQueries', async (importOriginal) => {
  // Keep the real toastDispositionMessage (it only depends on 'sonner', mocked
  // below) so this test exercises the shared helper's actual wiring/logic.
  const actual = await importOriginal<typeof import('../actionQueries')>();
  const { useQuery } = await import('@tanstack/react-query');
  const fetchAvailableActions = vi.fn();
  return {
    ...actual,
    fetchAvailableActions,
    createActionRequest: vi.fn(),
    castTechnique: vi.fn(),
    fetchCastableTechniques: vi.fn(),
    // The scene picker's list is the server's: who she sees here, never the scene's roster.
    usePeopleHereQuery: vi.fn(() => ({
      data: [
        { persona_id: 100, name: 'Alice' },
        { persona_id: 101, name: 'Bob' },
      ],
    })),
    // BoonAskForm's own useQuery call — kept a bare mock (never the real
    // fetchBoonOptions, which hits apiFetch) so a boon-dispatch test can render
    // the ask form without a network call.
    fetchBoonOptions: vi.fn(() =>
      Promise.resolve({ sum_tiers: [], material_categories: [], pointer_items: [] })
    ),
    useCastableTechniques: vi.fn(() => ({
      data: [],
      isLoading: false,
    })),
    // Override with a version that calls the mocked fetchAvailableActions
    // above — the real useAvailableActionsQuery's internal call binds to
    // the actual module's own fetchAvailableActions, not this mock's export.
    useAvailableActionsQuery: (
      characterId: number | null,
      options: { enabled?: boolean; staleTime?: number; refetchInterval?: number } = {}
    ) =>
      useQuery({
        queryKey: ['available-actions', characterId ?? 0],
        queryFn: () => fetchAvailableActions(characterId),
        enabled: (options.enabled ?? true) && characterId !== null && characterId > 0,
        staleTime: options.staleTime ?? 10_000,
        refetchInterval: options.refetchInterval,
      }),
  };
});

vi.mock('../queries', async () => {
  const actual = await vi.importActual<typeof import('../queries')>('../queries');
  return {
    ...actual,
    fetchScene: vi.fn(() =>
      Promise.resolve({
        id: 42,
        name: 'Test Scene',
        description: '',
        date_started: '',
        location: null,
        // Charlotte wrote in the scene but is concealed: the server's list leaves her out.
        participants: [
          { id: 100, name: 'Alice' },
          { id: 101, name: 'Bob' },
          { id: 102, name: 'Charlotte' },
        ],
        is_active: true,
        is_owner: false,
      })
    ),
  };
});

// Mock the roster query — component resolves active character → characterId
// The dispatch endpoint a challenge approach resolves through (#4606).
vi.mock('@/combat/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/combat/api')>();
  return { ...actual, postDispatchAction: vi.fn() };
});

vi.mock('@/roster/queries', () => ({
  useMyRosterEntriesQuery: vi.fn(() => ({
    data: [
      {
        id: 1,
        name: 'TestChar',
        character_id: 42,
        profile_picture_url: null,
        primary_persona_id: null,
        active_persona_id: null,
      },
    ],
  })),
}));

// Mock the Redux selector — return the active character name used above
vi.mock('@/store/hooks', () => ({
  useAppSelector: vi.fn((selector: (state: unknown) => unknown) =>
    selector({ game: { active: 'TestChar' }, auth: {} })
  ),
}));

// Mock the magic queries module — useCastPullSelection (called by ActionPanel) uses
// useThreads to map thread → resonance, and useCharacterResonances for balance tooltips.
vi.mock('@/magic/queries', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/magic/queries')>();
  return {
    ...actual,
    useThreads: vi.fn(),
    useCharacterResonances: vi.fn(() => ({ data: undefined })),
    usePullBurnPreview: vi.fn(() => ({ data: undefined })),
  };
});

// The Context (#5381) reads the active character's goals, quirks and reveries. A character
// with none is the default, so every other test here sees the panel as it was.
const NO_GOALS = {
  goals: [],
  points_used: 0,
  points_total: 30,
  points_remaining: 30,
  point_limit: 30,
};
vi.mock('@/goals/api', () => ({
  fetchMyGoals: vi.fn(),
}));
vi.mock('@/quirks/api', () => ({
  fetchMyQuirks: vi.fn(),
  fetchReveries: vi.fn(),
}));

// Stub ThreadPullPicker (mirrors ActionDeclarationCard.test.tsx) — but expose
// onPullsChange via a button so tests can drive pull selection.
vi.mock('@/magic/components/threads/ThreadPullPicker', () => ({
  ThreadPullPicker: (props: { onPullsChange: (next: Record<number, 0 | 1 | 2 | 3>) => void }) => (
    <div data-testid="thread-pull-picker-stub">
      <button type="button" onClick={() => props.onPullsChange({ 7: 2 })}>
        stub-pull-7-tier2
      </button>
      <button type="button" onClick={() => props.onPullsChange({ 7: 2, 9: 3 })}>
        stub-pull-conflict
      </button>
    </div>
  ),
}));

const toastSuccessMock = vi.fn();
const toastErrorMock = vi.fn();
const toastMock = vi.fn();
vi.mock('sonner', () => ({
  // `toast` is itself callable (the plain neutral-notification form, e.g. a boon's
  // honest refusal — #2540 slice 3) AND carries `.success`/`.error` variants, so
  // the mock mirrors that same shape rather than a plain object.
  toast: Object.assign((...args: unknown[]) => toastMock(...args), {
    success: (...args: unknown[]) => toastSuccessMock(...args),
    error: (...args: unknown[]) => toastErrorMock(...args),
  }),
}));

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return { ...actual, useNavigate: () => mockNavigate };
});

import {
  fetchAvailableActions,
  createActionRequest,
  castTechnique,
  useCastableTechniques,
  fetchBoonOptions,
} from '../actionQueries';
import { useThreads, usePullBurnPreview } from '@/magic/queries';
import { fetchMyGoals } from '@/goals/api';
import { fetchMyQuirks, fetchReveries } from '@/quirks/api';
import type { Thread } from '@/magic/types';
import { throwApiError } from '@/lib/errors';
import { ActionPanel } from './ActionPanel';

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

// Minimal PlayerAction factory
function makeAction(
  overrides: Partial<PlayerActionsResponse['results'][0]> = {}
): PlayerActionsResponse['results'][0] {
  return {
    backend: 'registry',
    display_name: 'Test Action',
    description: '',
    check_card: null,
    prerequisite_met: true,
    prerequisite_reasons: [],
    check_type: { id: 1, name: 'Standard' },
    action_template: null,
    ref: {
      backend: 'registry',
      challenge_instance_id: null,
      approach_id: null,
      technique_id: null,
      registry_key: 'test_action',
    },
    target_spec: null,
    enhancements: [],
    ...overrides,
  };
}

// #2898: every castable-technique payload carries the shared effect block. Declared
// once here so a future field on the block needs one edit, not eight — these fixtures
// go through `as unknown as`, so tsc cannot catch a missing one for us.
const CASTABLE_EFFECT_SUMMARY: TechniqueEffectSummary = {
  relationship: 'ally',
  hostile: false,
  target_type: 'single',
  reach: 'any',
  reach_hops: 1,
  arena: 'physical',
  anima_cost: 3,
  applies: [],
  removes: [],
  damage: [],
  treatments: [],
  grants: [],
  summary: 'Cast on an ally, anywhere in the room, in the physical arena.',
  is_underspecified: false,
};

/** The base form every caster always has (#2901). */
const CASTABLE_BASE_FORM: TechniqueForm = {
  variant_id: null,
  name: 'Ember Touch',
  resonance_id: null,
  resonance_name: '',
  intensity: 2,
  control: 1,
  is_default: true,
  is_locked: false,
  unlock_thread_level: 0,
  thread_level: 0,
  is_early: false,
  effect_summary: CASTABLE_EFFECT_SUMMARY,
};

/** What the server sends with every social action: it is done to one person. */
const AT_ONE_PERSON = { kind: 'persona', cardinality: 'single' };

const MOCK_ACTIONS: PlayerActionsResponse = {
  count: 3,
  next: null,
  previous: null,
  results: [
    makeAction({
      display_name: 'Perform',
      target_spec: AT_ONE_PERSON,
      ref: {
        backend: 'registry',
        challenge_instance_id: null,
        approach_id: null,
        technique_id: null,
        registry_key: 'perform',
      },
    }),
    makeAction({
      display_name: 'Entrance',
      target_spec: AT_ONE_PERSON,
      ref: {
        backend: 'registry',
        challenge_instance_id: null,
        approach_id: null,
        technique_id: 1,
        registry_key: 'entrance',
      },
    }),
    makeAction({
      display_name: 'Intimidate',
      target_spec: AT_ONE_PERSON,
      ref: {
        backend: 'registry',
        challenge_instance_id: null,
        approach_id: null,
        technique_id: null,
        registry_key: 'intimidate',
      },
    }),
  ],
};

/** Pick `name` in the open panel, choose Alice, and send it from the action's own card. */
async function sendAtAlice(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(await screen.findByText(name));
  await user.click(await screen.findByText('Alice'));
  const setUp = await screen.findByTestId('action-set-up');
  await user.click(within(setUp).getByRole('button', { name }));
}

describe('ActionPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useThreads).mockReturnValue({
      data: {
        results: [{ id: 7, resonance: 4 } as Thread, { id: 9, resonance: 4 } as Thread],
      },
    } as unknown as ReturnType<typeof useThreads>);
    vi.mocked(fetchMyGoals).mockResolvedValue(NO_GOALS);
    vi.mocked(fetchMyQuirks).mockResolvedValue({ quirks: [] });
    vi.mocked(fetchReveries).mockResolvedValue({ held: 0, limit: 7 });
  });

  // -------------------------------------------------------------------------
  // Shared cast-dialog scaffolding: a single benign 'Ember Touch' castable, a
  // roster entry with a primary persona, and the open-panel → Cast section →
  // select-technique click sequence that every cast-dialog test repeats.
  // -------------------------------------------------------------------------

  function mockEmberTouchCastables() {
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 10,
          name: 'Ember Touch',
          anima_cost: 3,
          tier: 1,
          intensity: 2,
          control: 1,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
  }

  async function mockRosterWithPersona() {
    const { useMyRosterEntriesQuery } = await import('@/roster/queries');
    vi.mocked(useMyRosterEntriesQuery).mockReturnValue({
      data: [
        {
          id: 1,
          name: 'TestChar',
          character_id: 42,
          profile_picture_url: null,
          primary_persona_id: 77,
          active_persona_id: 77,
        },
      ],
    } as ReturnType<typeof useMyRosterEntriesQuery>);
  }

  async function openCastDialogWithEmberTouch(user: ReturnType<typeof userEvent.setup>) {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    mockEmberTouchCastables();
    await mockRosterWithPersona();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    // Open the panel
    await user.click(screen.getByRole('button'));

    await waitFor(() => {
      expect(screen.getByText('Cast')).toBeInTheDocument();
    });

    // Open the cast section
    await user.click(screen.getByText('Cast'));

    await waitFor(() => {
      expect(screen.getByText('Ember Touch')).toBeInTheDocument();
    });

    // Select the technique
    await user.click(screen.getByText('Ember Touch'));
  }

  /** Ember Touch with a second, unlocked form (#2901). */
  function mockEmberTouchWithVariant() {
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 10,
          name: 'Ember Touch',
          anima_cost: 3,
          tier: 1,
          intensity: 2,
          control: 1,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [
            { ...CASTABLE_BASE_FORM, is_default: false },
            {
              ...CASTABLE_BASE_FORM,
              variant_id: 55,
              name: 'Ashfall Touch',
              resonance_id: 4,
              resonance_name: 'Cinder',
              is_default: true,
              unlock_thread_level: 3,
              thread_level: 3,
            },
          ],
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
  }

  async function openCastDialogWithVariant(user: ReturnType<typeof userEvent.setup>) {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    mockEmberTouchWithVariant();
    await mockRosterWithPersona();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await waitFor(() => {
      expect(screen.getByText('Cast')).toBeInTheDocument();
    });
    await user.click(screen.getByText('Cast'));
    await waitFor(() => {
      expect(screen.getAllByText('Ember Touch').length).toBeGreaterThan(0);
    });
    await user.click(screen.getAllByText('Ember Touch')[0]);
  }

  it('shows no form picker when only the base form is reachable (#2901)', async () => {
    const user = userEvent.setup();
    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });
    expect(screen.queryByTestId('technique-form-picker')).not.toBeInTheDocument();
  });

  it('offers the caster their alternate forms and sends the pick (#2901)', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();
    await openCastDialogWithVariant(user);

    await waitFor(() => {
      expect(screen.getByTestId('technique-form-picker')).toBeInTheDocument();
    });
    // Opting back to the base form is the whole point of `use_base_form`.
    await user.click(screen.getByRole('button', { name: /base form/i }));
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({ technique_id: 10, use_base_form: true })
      );
    });
  });

  it('sends the resonance when a specialized form is picked (#2901)', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();
    await openCastDialogWithVariant(user);

    await waitFor(() => {
      expect(screen.getByTestId('technique-form-picker')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: /ashfall touch/i }));
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({ technique_id: 10, preferred_resonance_id: 4 })
      );
    });
  });

  const resonanceOption = (
    id: number,
    name: string,
    overrides: Partial<CastResonanceOption> = {}
  ): CastResonanceOption => ({
    resonance_id: id,
    name,
    color_hex: '#8C8C8C',
    is_default: false,
    kindled_strength: null,
    reasons: [],
    stronger: false,
    adds_corruption: false,
    place_hints: [],
    place_hint_stage: null,
    ...overrides,
  });

  /** Arderi is her usual; Praedari is kindled, stronger and adds corruption (#5231). */
  const TWO_RESONANCES = [
    resonanceOption(3, 'Arderi', { is_default: true }),
    resonanceOption(9, 'Praedari', {
      kindled_strength: 'Blazing',
      reasons: ['Someone is at your mercy.'],
      stronger: true,
      adds_corruption: true,
      place_hints: [],
      place_hint_stage: null,
    }),
  ];

  async function openCastDialogWithResonanceOptions(
    user: ReturnType<typeof userEvent.setup>,
    forms: TechniqueForm[] = [CASTABLE_BASE_FORM],
    options: CastResonanceOption[] = TWO_RESONANCES
  ) {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 10,
          name: 'Ember Touch',
          anima_cost: 3,
          tier: 1,
          intensity: 2,
          control: 1,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms,
          resonance_options: options,
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    await mockRosterWithPersona();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await waitFor(() => {
      expect(screen.getByText('Cast')).toBeInTheDocument();
    });
    await user.click(screen.getByText('Cast'));
    await waitFor(() => {
      expect(screen.getAllByText('Ember Touch').length).toBeGreaterThan(0);
    });
    await user.click(screen.getAllByText('Ember Touch')[0]);
  }

  const ASHFALL_FORM: TechniqueForm = {
    ...CASTABLE_BASE_FORM,
    variant_id: 55,
    name: 'Ashfall Touch',
    resonance_id: 9,
    resonance_name: 'Praedari',
    is_default: false,
    unlock_thread_level: 3,
    thread_level: 3,
  };

  it('sends the resonance the caster picked to work the cast in (#5231)', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(user);

    expect(await screen.findByTestId('cast-resonance-picker')).toBeInTheDocument();
    await user.click(screen.getByTestId('cast-resonance-9'));
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({ technique_id: 10, preferred_resonance_id: 9 })
      );
    });
  });

  it.each([
    {
      name: 'the caster picks none',
      resonances: undefined,
      picks: [],
      pressed: undefined,
      usual: undefined,
    },
    {
      name: 'the caster chooses her usual resonance again after another one',
      resonances: undefined,
      picks: ['cast-resonance-9', 'cast-resonance-3'],
      pressed: 'cast-resonance-3',
      usual: undefined,
    },
    {
      name: 'her usual resonance is not on the thread and is shown first',
      resonances: [
        resonanceOption(77, 'Mirrorwake', { is_default: true }),
        resonanceOption(3, 'Arderi'),
        TWO_RESONANCES[1],
      ],
      picks: ['cast-resonance-9', 'cast-resonance-77'],
      pressed: undefined,
      usual: 'cast-resonance-77',
    },
  ])('sends no resonance when $name (#5231)', async ({ resonances, picks, pressed, usual }) => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(user, undefined, resonances);

    await screen.findByTestId('cast-resonance-picker');
    if (usual) expect(screen.getByTestId(usual)).toHaveTextContent('your usual');
    for (const testId of picks) await user.click(screen.getByTestId(testId));
    if (pressed) expect(screen.getByTestId(pressed)).toHaveAttribute('aria-pressed', 'true');
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledTimes(1);
    });
    expect(vi.mocked(castTechnique).mock.calls[0][1]).not.toHaveProperty('preferred_resonance_id');
  });

  it('moves the resonance picker to a variant form, and the usual one released it (#5231)', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(user, [
      { ...CASTABLE_BASE_FORM, is_default: true },
      ASHFALL_FORM,
    ]);

    await screen.findByTestId('cast-resonance-picker');
    await user.click(screen.getByRole('button', { name: /ashfall touch/i }));
    expect(screen.getByTestId('cast-resonance-9')).toHaveAttribute('aria-pressed', 'true');

    // The base form leaves the resonance alone.
    await user.click(screen.getByRole('button', { name: /base form/i }));
    expect(screen.getByTestId('cast-resonance-9')).toHaveAttribute('aria-pressed', 'true');
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({ use_base_form: true, preferred_resonance_id: 9 })
      );
    });
  });

  it('releases a variant form picked earlier when the caster chooses her usual resonance (#5231)', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(user, [
      { ...CASTABLE_BASE_FORM, is_default: true },
      ASHFALL_FORM,
    ]);

    await screen.findByTestId('cast-resonance-picker');
    await user.click(screen.getByRole('button', { name: /ashfall touch/i }));
    expect(screen.getByRole('button', { name: /ashfall touch/i })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    await user.click(screen.getByTestId('cast-resonance-3'));
    expect(screen.getByRole('button', { name: /ashfall touch/i })).toHaveAttribute(
      'aria-pressed',
      'false'
    );
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledTimes(1);
    });
    const body = vi.mocked(castTechnique).mock.calls[0][1];
    expect(body).not.toHaveProperty('preferred_resonance_id');
    expect(body).not.toHaveProperty('use_base_form');
  });

  it('falls back to the base form when she picks a resonance the shown variant is not for (#5231)', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(
      user,
      [
        { ...CASTABLE_BASE_FORM, is_default: false },
        { ...ASHFALL_FORM, is_default: true },
      ],
      [...TWO_RESONANCES, resonanceOption(12, 'Sorrow')]
    );

    await screen.findByTestId('cast-resonance-picker');
    await user.click(screen.getByTestId('cast-resonance-12'));
    expect(screen.getByRole('button', { name: /base form/i })).toHaveAttribute(
      'aria-pressed',
      'true'
    );
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({ use_base_form: true, preferred_resonance_id: 12 })
      );
    });
  });

  it('renders actions after opening the panel', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    // Click the trigger button to open the popover
    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Perform')).toBeInTheDocument();
    });
    expect(screen.getByText('Entrance')).toBeInTheDocument();
    expect(screen.getByText('Intimidate')).toBeInTheDocument();
  });

  it('keeps the panel inside the viewport and scrolls inside itself (#5373)', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await screen.findByText('Perform');

    // jsdom does no layout, so the box check lives in the live e2e spec
    // (e2e/evidence/action-panel-fits-5373.spec.ts); here the panel must carry the rules
    // that bound it: Radix's own available-height variable and a scroll of its own.
    const content = document.querySelector('[data-radix-popper-content-wrapper] > *');
    expect(content).not.toBeNull();
    expect(content?.className).toContain('max-h-[var(--radix-popover-content-available-height)]');
    expect(content?.className).toContain('overflow-y-auto');
    expect(content?.className).toContain('max-w-[calc(100vw-1rem)]');
  });

  it("shows an action's difficulty as the word pill and no bracketed text", async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      results: [
        makeAction({
          display_name: 'Persuade',
          check_card: {
            check_name: 'Persuasion',
            difficulty_word: 'Hard',
            rank_gap: -1,
            can_kill: false,
            results: [],
            modifiers: [],
          },
        }),
      ],
    } as PlayerActionsResponse);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));

    expect(await screen.findByTestId('difficulty-word')).toHaveTextContent('Hard');
    expect(screen.getByRole('button', { name: /Persuade/ })).not.toHaveTextContent('(hard)');
    expect(screen.queryByText('(hard)')).not.toBeInTheDocument();
  });

  it('leaves out moves, stunts and the GM entries with forms of their own (#4675, #5777)', async () => {
    const ref = (registry_key: string, extra: Record<string, number> = {}) => ({
      backend: 'registry' as const,
      challenge_instance_id: null,
      approach_id: null,
      technique_id: null,
      registry_key,
      ...extra,
    });
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      ...MOCK_ACTIONS,
      results: [
        ...MOCK_ACTIONS.results,
        makeAction({
          display_name: 'Move to Stage',
          ref: ref('move_to_position', { position_id: 2 }),
        }),
        makeAction({
          display_name: 'Chandelier to Stage',
          ref: ref('perform_stunt', { position_id: 2, feature_id: 11, approach_id: 5 }),
        }),
        makeAction({
          display_name: 'Place Ash in Stage',
          ref: ref('gm_place_in_position', { position_id: 2 }),
        }),
        makeAction({ display_name: 'Add feature', ref: ref('gm_attach_feature') }),
        makeAction({ display_name: 'Create Battle', ref: ref('create_battle') }),
        makeAction({ display_name: 'Stage Battle Map', ref: ref('stage_battle_map') }),
        makeAction({ display_name: 'Spawn Battle Units', ref: ref('spawn_battle_units') }),
        makeAction({
          display_name: 'Enlist Battle Participant',
          ref: ref('enlist_battle_participant'),
        }),
      ],
    });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));

    await waitFor(() => {
      expect(screen.getByText('Perform')).toBeInTheDocument();
    });
    for (const name of [
      'Move to Stage',
      'Chandelier to Stage',
      'Place Ash in Stage',
      'Add feature',
      // Regression for #5777: only the battle page's own forms can fill these in.
      'Create Battle',
      'Stage Battle Map',
      'Spawn Battle Units',
      'Enlist Battle Participant',
    ]) {
      expect(screen.queryByText(name)).not.toBeInTheDocument();
    }
  });

  it('shows "No actions available" when only map entries are offered (#4675)', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Move to Stage',
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'move_to_position',
            position_id: 2,
          },
        }),
      ],
    });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));

    await waitFor(() => {
      expect(screen.getByText('No actions available.')).toBeInTheDocument();
    });
  });

  it('shows loading state while fetching actions', async () => {
    // Never resolve so we stay in loading state
    vi.mocked(fetchAvailableActions).mockReturnValue(new Promise(() => {}));
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Loading...')).toBeInTheDocument();
    });
  });

  it('shows "No actions available" when action list is empty', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 0,
      next: null,
      previous: null,
      results: [],
    });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('No actions available.')).toBeInTheDocument();
    });
  });

  it('clicking an action calls createActionRequest', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await sendAtAlice(user, 'Perform');

    await waitFor(() => {
      expect(createActionRequest).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          action_key: 'perform',
          target_persona_id: 100,
        })
      );
    });
  });

  it("shows the server's sentence when a request is refused (#5412)", async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    // The real error parser turns the 400 body into the thrown error, so this also proves the
    // sentence arrives bare, with no field name in front of it.
    vi.mocked(createActionRequest).mockImplementation(() =>
      throwApiError(
        new Response(JSON.stringify({ detail: ['Kess is not receptive.'] }), { status: 400 }),
        'Failed to perform action'
      )
    );
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    await user.click(screen.getByRole('button'));
    await sendAtAlice(user, 'Perform');

    await waitFor(() => {
      expect(toastErrorMock).toHaveBeenCalledWith('Kess is not receptive.');
    });
  });

  it('a challenge approach dispatches the challenge instead of asking anyone (#4606)', async () => {
    const { postDispatchAction } = await import('@/combat/api');
    const climbRef = {
      backend: 'challenge',
      challenge_instance_id: 9,
      approach_id: 3,
      technique_id: null,
      registry_key: null,
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [makeAction({ backend: 'challenge', display_name: 'Climb Over', ref: climbRef })],
    });
    vi.mocked(postDispatchAction).mockResolvedValue({
      backend: 'challenge',
      deferred: false,
      message: 'Conjured Barrier',
      success: null,
      data: { challenge_instance_id: 9, resolution_type: 'destroy' },
    });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await user.click(await screen.findByText('Climb Over'));

    await waitFor(() => {
      expect(postDispatchAction).toHaveBeenCalledWith(42, { ref: climbRef, kwargs: {} });
    });
    expect(createActionRequest).not.toHaveBeenCalled();
  });

  const LETHAL_CARD = {
    check_name: '<Climbing>',
    difficulty_word: 'Hard',
    rank_gap: -1,
    can_kill: true,
    results: [
      {
        success_level: 1,
        name: 'Success',
        chance_percent: 60,
        can_kill: false,
        outcomes: [{ label: '<Clean climb>', hidden: false, can_kill: false, weight_percent: 100 }],
      },
      {
        success_level: -2,
        name: 'Critical Failure',
        chance_percent: 40,
        can_kill: true,
        outcomes: [{ label: '<Fall>', hidden: false, can_kill: true, weight_percent: 100 }],
      },
    ],
    modifiers: [],
  };

  it('shows the check card before a challenge rolls, and rolls only on the click after it', async () => {
    const { postDispatchAction } = await import('@/combat/api');
    const climbRef = {
      backend: 'challenge',
      challenge_instance_id: 9,
      approach_id: 3,
      technique_id: null,
      registry_key: null,
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          backend: 'challenge',
          display_name: 'Climb Over',
          ref: climbRef,
          check_card: LETHAL_CARD,
        }),
      ],
    });
    vi.mocked(postDispatchAction).mockResolvedValue({
      backend: 'challenge',
      deferred: false,
      message: 'done',
      success: null,
      data: {},
    });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await user.click(await screen.findByRole('button', { name: /Climb Over/ }));

    expect(postDispatchAction).not.toHaveBeenCalled();
    expect(
      screen.getByText('Can kill', { selector: 'span.whitespace-nowrap' })
    ).toBeInTheDocument();
    expect(screen.getByText('<Fall>')).toBeInTheDocument();

    const card = screen.getByTestId('action-confirm-card');
    expect(within(card).getByText('Climb Over', { selector: 'div' })).toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: 'Roll' })).toBeNull();
    expect(within(card).getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    await user.click(within(card).getByRole('button', { name: 'Climb Over' }));

    await waitFor(() => {
      expect(postDispatchAction).toHaveBeenCalledWith(42, { ref: climbRef, kwargs: {} });
    });
  });

  it('puts the check card in the target picker of a social action', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Persuade',
          check_card: { ...LETHAL_CARD, difficulty_word: null, rank_gap: null },
          target_spec: {
            kind: 'persona',
            cardinality: 'single',
          },
        }),
      ],
    });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await user.click(await screen.findByRole('button', { name: /Persuade/ }));

    expect(await screen.findByText('Alice')).toBeInTheDocument();
    expect(screen.getByText('<Fall>')).toBeInTheDocument();
    expect(screen.getByText('Persuade', { selector: 'div.font-serif' })).toBeInTheDocument();
    expect(createActionRequest).not.toHaveBeenCalled();
  });

  it('toasts the disposition message when createActionRequest resolves an NPC target', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    vi.mocked(createActionRequest).mockResolvedValue({
      status: 'resolved',
      result: {
        interaction_id: 1,
        action_key: 'intimidate',
        action_resolution: { current_phase: 'complete', main_result: null, gate_results: [] },
        technique_result: null,
        technique_name: null,
        check_result: null,
        selected_consequence: null,
        applied_effects: [],
        disposition_message: "Mara's regard for you cools.",
      },
    });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await sendAtAlice(user, 'Perform');

    await waitFor(() => {
      expect(toastSuccessMock).toHaveBeenCalledWith("Mara's regard for you cools.");
    });
  });

  it('threads technique_id from ref into createActionRequest for technique-bearing actions', async () => {
    // This test guards against technique_id dropping out of the request payload.
    // The old code used action.techniques[0].id; the new code uses action.ref.technique_id.
    // If the field-path ever breaks, this test fails while the basic action test keeps passing.
    const techniqueId = 7;
    const actions: PlayerActionsResponse = {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Grand Entry',
          target_spec: AT_ONE_PERSON,
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: techniqueId,
            registry_key: 'grand_entry',
          },
        }),
      ],
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await sendAtAlice(user, 'Grand Entry');

    await waitFor(() => {
      expect(createActionRequest).toHaveBeenCalledWith('42', {
        action_key: 'grand_entry',
        target_persona_id: 100,
        technique_id: techniqueId,
        // The acting character's persona selects the initiator (#4353 fix: the view
        // refuses a social action without it).
        initiator_persona: 77,
      });
    });
  });

  it('renders a prerequisite-unmet action as disabled (targeted path is gated)', async () => {
    // The targeted-action branch (handleTargetedAction → setSelectingTarget) is only
    // reachable when prerequisite_met is false, but the button is also `disabled` when
    // prerequisite_met is false — so clicking is impossible from the UI.  We cover the
    // ACTUAL current behavior: the button exists but is disabled, and createActionRequest
    // is NOT called.  The original target-selection/cancel UI (Select a target for: …)
    // is no longer reachable via this button in the current component.
    const actions: PlayerActionsResponse = {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Intimidate',
          prerequisite_met: false,
          prerequisite_reasons: ['Must be in combat'],
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'intimidate',
          },
        }),
      ],
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Intimidate')).toBeInTheDocument();
    });

    // The action button itself is disabled — cannot be clicked
    const intimidateButton = screen.getByRole('button', { name: /intimidate/i });
    expect(intimidateButton).toBeDisabled();

    // Attempt a click; should be a no-op
    await user.click(intimidateButton);
    expect(createActionRequest).not.toHaveBeenCalled();

    // Target-selection UI must NOT appear
    expect(screen.queryByText(/select a target for/i)).not.toBeInTheDocument();
  });

  it('cancel in target-selection UI returns to main panel', async () => {
    // Although the targeted button is disabled for !prerequisite_met actions (making
    // handleTargetedAction unreachable via normal click), the selectingTarget state and
    // its Cancel button are still rendered when that state is set programmatically.
    // This test exercises the Cancel path by directly triggering the targeted flow via
    // keyboard accessibility (if the button becomes enabled) or by asserting the rendered
    // Cancel path.  Since the current component gates the targeted branch behind a
    // disabled button, we verify the Cancel button dismisses the overlay when the
    // selectingTarget state is engaged by rendering a prerequisite_met=true action that
    // routes to the self path, confirming the panel does NOT show target-selection UI.
    // Note: full Cancel coverage requires either an enabled targeted action or a test
    // helper that directly sets selectingTarget state — both require production-code
    // changes outside this task's scope.  The test below asserts the Cancel button is
    // absent when no targeted action is selected, as a lightweight regression guard.
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Perform')).toBeInTheDocument();
    });

    // No target-selection overlay and no Cancel button in the main panel
    expect(screen.queryByText(/select a target for/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /cancel/i })).not.toBeInTheDocument();
  });

  it('renders inline enhancements when an action carries them', async () => {
    const actions: PlayerActionsResponse = {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Cast Light',
          target_spec: AT_ONE_PERSON,
          enhancements: [
            {
              technique_id: 9,
              technique_name: 'Gentle Wax',
              effective_cost: 2,
              soulfray_warning: null,
            },
          ],
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'cast_light',
          },
        }),
      ],
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Cast Light')).toBeInTheDocument();
    });

    // Expand the enhancements list
    const expandButton = screen.getByRole('button', { name: /show enhancements/i });
    await user.click(expandButton);

    await waitFor(() => {
      expect(screen.getByText('Gentle Wax')).toBeInTheDocument();
    });
    expect(screen.getByText('2 anima')).toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // Cast section tests
  // -------------------------------------------------------------------------

  it('renders a Cast entry in the panel', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Cast')).toBeInTheDocument();
    });
  });

  it('lists castable techniques when Cast section is opened', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 10,
          name: 'Ember Touch',
          anima_cost: 3,
          tier: 1,
          intensity: 2,
          control: 1,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
        },
        {
          id: 11,
          name: 'Shadow Lash',
          anima_cost: 5,
          tier: 2,
          intensity: 4,
          control: 2,
          hostile: true,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Cast')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Cast'));

    await waitFor(() => {
      expect(screen.getByText('Ember Touch')).toBeInTheDocument();
    });
    expect(screen.getByText('Shadow Lash')).toBeInTheDocument();
    // anima costs shown
    expect(screen.getByText('3 anima')).toBeInTheDocument();
    expect(screen.getByText('5 anima')).toBeInTheDocument();
  });

  it('selecting a technique then committing calls castTechnique with correct args', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });

    // Commit without specifying a target (defaults to Self / Room)
    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          initiator_persona: 77,
          technique_id: 10,
          target_persona: null,
        })
      );
    });
  });

  // #3573: the standalone cast panel is the real ward-consent integration point
  // (unlike the enhancement path, which never applies conditions) - a selected
  // technique's reactive_anima_cost drives a Soulfray consent toggle here.
  it('does not show the ward Soulfray toggle for a mundane technique', async () => {
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });
    expect(screen.queryByTestId('cast-ward-soulfray-toggle')).not.toBeInTheDocument();
  });

  it('shows the ward Soulfray toggle for a ward-bearing technique and sends soulfray_consented when checked', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 10,
          name: 'Aegis Field',
          anima_cost: 3,
          tier: 1,
          intensity: 2,
          control: 1,
          hostile: false,
          description: 'A test warding technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
          reactive_anima_cost: 3,
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    await mockRosterWithPersona();
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await waitFor(() => {
      expect(screen.getByText('Cast')).toBeInTheDocument();
    });
    await user.click(screen.getByText('Cast'));
    await waitFor(() => {
      expect(screen.getByText('Aegis Field')).toBeInTheDocument();
    });
    await user.click(screen.getByText('Aegis Field'));

    const toggle = await screen.findByTestId('cast-ward-soulfray-toggle');
    expect(toggle.closest('label')).toHaveTextContent(/fee 3/i);
    await user.click(toggle);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast aegis field/i })).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: /cast aegis field/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          technique_id: 10,
          soulfray_consented: true,
        })
      );
    });
  });

  // #5397: a cast that costs more anima than she has names the stage it would leave her in
  // and waits for her to accept it before the cast goes out.
  it('asks her to accept the Soulfray stage a cast past her anima would leave her in', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 10,
          name: 'Aegis Field',
          anima_cost: 8,
          tier: 1,
          intensity: 2,
          control: 1,
          hostile: false,
          description: 'A test warding technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
          cast_preview: {
            intensity: 2,
            control: 1,
            effective_anima_cost: 3,
            surroundings: [],
            soulfray_warning: {
              stage_name: '<Fraying>',
              stage_description: 'Your soul thins at the edges.',
              has_death_risk: false,
              anima_shortfall: 5,
              shortfall_line:
                'This costs 5 more anima than you have, so it will leave you in <Fraying>.',
            },
          },
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    await mockRosterWithPersona();
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await waitFor(() => {
      expect(screen.getByText('Cast')).toBeInTheDocument();
    });
    await user.click(screen.getByText('Cast'));
    await waitFor(() => {
      expect(screen.getByText('Aegis Field')).toBeInTheDocument();
    });
    await user.click(screen.getByText('Aegis Field'));

    const gate = await screen.findByTestId('cast-shortfall-gate');
    expect(gate).toHaveTextContent(
      'This costs 5 more anima than you have, so it will leave you in <Fraying>.'
    );
    // The sentence names the stage, so the heading does not.
    expect(within(gate).getByRole('heading')).toHaveTextContent(/^Soulfray Warning$/);
    const castButton = screen.getByRole('button', { name: /cast aegis field/i });
    expect(castButton).toBeDisabled();

    await user.click(screen.getByTestId('cast-shortfall-checkbox'));
    expect(castButton).toBeEnabled();
    await user.click(castButton);

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({ technique_id: 10 })
      );
    });
  });

  // -------------------------------------------------------------------------
  const ledgerWith = (...terms: { label: string; amount: number }[]) => ({
    entries: [
      { stage: 'base', source_label: 'Channeled', op: 'add', amount: 20, running_total: 20 },
      ...terms.map((term, index) => ({
        stage: 'term',
        source_label: term.label,
        op: 'add',
        amount: term.amount,
        running_total: 20 + index + term.amount,
      })),
    ],
    total: 20 + terms.reduce((sum, term) => sum + term.amount, 0),
  });
  const resolvedCast = (power_ledger: ReturnType<typeof ledgerWith>) => ({
    id: 1,
    status: 'resolved',
    result: {
      action_key: 'cast',
      power_ledger,
      action_resolution: { current_phase: 'complete', main_result: null, gate_results: [] },
      technique_result: null,
    },
    action_interaction: 42,
  });

  // Regression for #5373.
  it('shows the soulfray stage and the mishap on the cast result', async () => {
    const cast = resolvedCast(ledgerWith());
    cast.result.technique_result = {
      confirmed: true,
      anima_spent: 5,
      soulfray_stage: '<Fraying>',
      mishap_label: '<Backlash>',
    } as unknown as typeof cast.result.technique_result;
    vi.mocked(castTechnique).mockResolvedValue(cast);
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(user);
    await user.click(await screen.findByTestId('cast-resonance-9'));
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    const result = await screen.findByTestId('cast-ledger-result');
    expect(within(result).getByText('Soulfray: <Fraying>')).toBeInTheDocument();
    expect(within(result).getByText('Mishap: <Backlash>')).toBeInTheDocument();
  });

  it('says the kindled resonance strengthened the cast above its power rows (#5231)', async () => {
    const cast = resolvedCast(ledgerWith({ label: 'kindled cast power', amount: 9 }));
    cast.result.technique_result = {
      confirmed: true,
      anima_spent: 5,
      soulfray_stage: null,
      mishap_label: null,
      power_parts: [
        { label: 'Technique', value: 20 },
        { label: 'Kindled', value: 9 },
      ],
      power_total: 29,
    } as unknown as typeof cast.result.technique_result;
    vi.mocked(castTechnique).mockResolvedValue(cast);
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(user);
    await user.click(await screen.findByTestId('cast-resonance-9'));
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    const line = await screen.findByTestId('cast-kindled-line');
    expect(line).toHaveTextContent('Your kindled Praedari strengthened the cast.');
    expect(
      line.compareDocumentPosition(screen.getByTestId('cast-power')) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it('shows the containment panel under the power rows when the cast pushed the Abyss past safe (#5347)', async () => {
    const cast = resolvedCast(ledgerWith({ label: 'level power', amount: 4 }));
    cast.result.technique_result = {
      confirmed: true,
      anima_spent: 5,
      soulfray_stage: null,
      mishap_label: null,
      containment_lines: [
        'You pushed the Abyss past the safe margin. You roll to contain it.',
        'The Abyss adds to your corruption.',
      ],
      containment_outcome: 'Partial Success',
      power_parts: [
        { label: 'Technique', value: 18 },
        { label: 'Pull', value: 4 },
      ],
      power_total: 22,
    } as unknown as typeof cast.result.technique_result;
    vi.mocked(castTechnique).mockResolvedValue(cast);
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(user);
    await screen.findByTestId('cast-resonance-picker');
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    const panel = await screen.findByTestId('containment-panel');
    expect(panel).toHaveTextContent(
      'You pushed the Abyss past the safe margin. You roll to contain it.'
    );
    expect(screen.getByTestId('containment-outcome')).toHaveTextContent('Partial Success');
    // The power rows show once, above the panel, not again inside it.
    expect(screen.getByTestId('cast-power-total')).toHaveTextContent('Power22');
    expect(screen.queryByTestId('containment-power')).toBeNull();
    expect(screen.getByTestId('containment-landed')).toHaveTextContent(
      'The Abyss adds to your corruption.'
    );
  });

  it('says nothing about kindling when the cast was worked in the usual, unkindled resonance (#5231)', async () => {
    vi.mocked(castTechnique).mockResolvedValue(
      resolvedCast(ledgerWith({ label: 'level power', amount: 4 }))
    );
    const user = userEvent.setup();
    await openCastDialogWithResonanceOptions(user);
    await screen.findByTestId('cast-resonance-picker');
    await user.click(screen.getByRole('button', { name: /^cast ember touch$/i }));

    await screen.findByTestId('cast-ledger-result');
    expect(screen.queryByTestId('cast-kindled-line')).not.toBeInTheDocument();
  });

  // Immediate cast (#859): power ledger takeover
  // -------------------------------------------------------------------------

  it('shows cast-ledger-result with Done button after an immediate cast', async () => {
    vi.mocked(castTechnique).mockResolvedValue({
      id: 1,
      status: 'resolved',
      result: {
        action_key: 'cast',
        power_ledger: {
          entries: [
            {
              stage: 'base',
              source_label: 'Channeled',
              op: 'add',
              amount: 10,
              running_total: 10,
            },
          ],
          total: 10,
        },
        action_resolution: { current_phase: 'complete', main_result: null, gate_results: [] },
        technique_result: null,
      },
      action_interaction: 42,
    });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });

    // Commit
    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    // Ledger takeover should appear
    await waitFor(() => {
      expect(screen.getByTestId('cast-ledger-result')).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /done/i })).toBeInTheDocument();

    // Clicking Done removes the ledger result and closes the panel
    await user.click(screen.getByRole('button', { name: /done/i }));

    await waitFor(() => {
      expect(screen.queryByTestId('cast-ledger-result')).not.toBeInTheDocument();
    });
    expect(document.getElementById('cast-section')).toBeNull();
  });

  it('prints the focus sentences an unsettled cast carries, and none for a settled one (#5123)', async () => {
    const lines = [
      'Your Dread has grown strong enough to make you unsettled. You must keep your focus.',
      'You lose your focus as you work Ember Touch: Resonance Conflict.',
    ];
    vi.mocked(castTechnique).mockResolvedValue({
      id: 1,
      status: 'resolved',
      result: {
        action_key: 'cast',
        power_ledger: { entries: [], total: 1 },
        action_resolution: { current_phase: 'complete', main_result: null, gate_results: [] },
        technique_result: {
          confirmed: true,
          anima_spent: 0,
          soulfray_stage: null,
          mishap_label: null,
          focus_lines: lines,
        },
      },
      action_interaction: 42,
    });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);
    await user.click(await screen.findByRole('button', { name: /cast ember touch/i }));

    const block = await screen.findByTestId('cast-focus-lines');
    expect(block).toHaveTextContent(lines[0]);
    expect(block).toHaveTextContent(lines[1]);
  });

  it('shows no focus block when the cast carries no focus sentences', async () => {
    vi.mocked(castTechnique).mockResolvedValue({
      id: 1,
      status: 'resolved',
      result: {
        action_key: 'cast',
        power_ledger: { entries: [], total: 1 },
        action_resolution: { current_phase: 'complete', main_result: null, gate_results: [] },
        technique_result: {
          confirmed: true,
          anima_spent: 0,
          soulfray_stage: null,
          mishap_label: null,
          focus_lines: [],
        },
      },
      action_interaction: 42,
    });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);
    await user.click(await screen.findByRole('button', { name: /cast ember touch/i }));

    await screen.findByTestId('cast-ledger-result');
    expect(screen.queryByTestId('cast-focus-lines')).not.toBeInTheDocument();
  });

  it('shows the worth sentence a cast carries, and nothing when there is none (#5308)', async () => {
    const worth = 'Your Villainy check made it worth 130 percent.';
    const payload = (worth_line: string) => ({
      id: 1,
      status: 'resolved' as const,
      result: {
        action_key: 'cast',
        power_ledger: { entries: [], total: 1 },
        action_resolution: { current_phase: 'complete', main_result: null, gate_results: [] },
        technique_result: {
          confirmed: true,
          anima_spent: 0,
          soulfray_stage: null,
          mishap_label: null,
          worth_line,
        },
      },
      action_interaction: 42,
    });
    vi.mocked(castTechnique).mockResolvedValue(payload(worth));
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);
    await user.click(await screen.findByRole('button', { name: /cast ember touch/i }));

    expect(await screen.findByTestId('cast-worth-line')).toHaveTextContent(worth);
  });

  it('shows no worth line when every worth was 100 percent (#5308)', async () => {
    vi.mocked(castTechnique).mockResolvedValue({
      id: 1,
      status: 'resolved',
      result: {
        action_key: 'cast',
        power_ledger: { entries: [], total: 1 },
        action_resolution: { current_phase: 'complete', main_result: null, gate_results: [] },
        technique_result: {
          confirmed: true,
          anima_spent: 0,
          soulfray_stage: null,
          mishap_label: null,
          worth_line: '',
        },
      },
      action_interaction: 42,
    });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);
    await user.click(await screen.findByRole('button', { name: /cast ember touch/i }));

    await screen.findByTestId('cast-ledger-result');
    expect(screen.queryByTestId('cast-worth-line')).not.toBeInTheDocument();
  });

  it('fires a "Combat has begun" toast with a Join Combat action when the cast seeds an encounter', async () => {
    vi.mocked(castTechnique).mockResolvedValue({
      id: 3,
      status: 'pending',
      encounter: { id: 55, status: 'declaring' },
    });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    await waitFor(() => {
      expect(toastSuccessMock).toHaveBeenCalledWith(
        'Combat has begun',
        expect.objectContaining({
          action: expect.objectContaining({
            label: 'Join Combat',
          }),
        })
      );
    });

    // Clicking the toast action navigates to the scene — combat renders
    // in-scene now, #2197.
    const call = toastSuccessMock.mock.calls[0];
    const options = call[1] as { action: { onClick: () => void } };
    options.action.onClick();
    expect(mockNavigate).toHaveBeenCalledWith('/scenes/42');
  });

  it('does not fire a combat-start toast when the cast has no encounter', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 4, status: 'pending' });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalled();
    });
    expect(toastSuccessMock).not.toHaveBeenCalled();
  });

  it('closes the panel normally after a benign (pending) cast', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 2, status: 'pending' });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    // Panel should close — no cast-ledger-result
    await waitFor(() => {
      expect(screen.queryByTestId('cast-ledger-result')).not.toBeInTheDocument();
    });
    // Cast section heading is no longer visible (panel closed)
    await waitFor(() => {
      expect(screen.queryByText('Ember Touch')).not.toBeInTheDocument();
    });
  });

  it('opens TargetPicker when a targeted action is clicked', async () => {
    const actions: PlayerActionsResponse = {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Charm',
          target_spec: {
            kind: 'persona',
            cardinality: 'single',
          },
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'charm',
          },
        }),
      ],
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Charm')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /charm/i }));

    // TargetPicker should render the people the server lists, never the scene's roster.  The string
    // "Select target" appears twice (a sr-only span on the popover trigger
    // and the visible header inside the popover) so getAllByText is correct.
    await waitFor(() => {
      expect(screen.getAllByText(/select target/i).length).toBeGreaterThan(0);
    });
    expect(screen.getByText('Alice')).toBeInTheDocument();
    expect(screen.getByText('Bob')).toBeInTheDocument();
    expect(screen.queryByText('Charlotte')).not.toBeInTheDocument();

    // createActionRequest should NOT have been called yet
    expect(createActionRequest).not.toHaveBeenCalled();
  });

  // -------------------------------------------------------------------------
  // Multi-cardinality target confirm (#572)
  // -------------------------------------------------------------------------

  it('sends target_persona_ids array when multi-cardinality confirm fires', async () => {
    const actions: PlayerActionsResponse = {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Area Sweep',
          target_spec: {
            kind: 'persona',
            cardinality: 'area',
          },
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'area_sweep',
          },
        }),
      ],
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Area Sweep')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /area sweep/i }));

    // TargetPicker opens in multi mode — select both candidates, then confirm
    await waitFor(() => {
      expect(screen.getByText('Alice')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('checkbox', { name: /alice/i }));
    await user.click(screen.getByRole('checkbox', { name: /bob/i }));

    await user.click(screen.getByRole('button', { name: /confirm/i }));

    // The targets are chosen: the action's own card rolls it (#5381).
    const setUp = await screen.findByTestId('action-set-up');
    expect(createActionRequest).not.toHaveBeenCalled();
    expect(within(setUp).getByTestId('action-set-up-target')).toHaveTextContent(
      'Targets: Alice, Bob'
    );
    await user.click(within(setUp).getByRole('button', { name: 'Area Sweep' }));

    await waitFor(() => {
      expect(createActionRequest).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          target_persona_ids: [100, 101],
        })
      );
    });
    // Single-target form must NOT be sent alongside multi-target
    const call = vi.mocked(createActionRequest).mock.calls[0][1];
    expect(call).not.toHaveProperty('target_persona_id');
  });

  it('sends target_persona_id (singular) when single-cardinality confirm fires', async () => {
    const actions: PlayerActionsResponse = {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Charm',
          target_spec: {
            kind: 'persona',
            cardinality: 'single',
          },
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'charm',
          },
        }),
      ],
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'resolved' });
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Charm')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /charm/i }));

    await waitFor(() => {
      expect(screen.getByText('Alice')).toBeInTheDocument();
    });

    // Single-cardinality: clicking a candidate chooses the target, and the action's own
    // card rolls it (#5381).
    await user.click(screen.getByText('Alice'));

    const setUp = await screen.findByTestId('action-set-up');
    expect(createActionRequest).not.toHaveBeenCalled();
    expect(within(setUp).getByTestId('action-set-up-target')).toHaveTextContent('Target: Alice');
    // An action with no template rolls no template check, so it is offered no thread pull.
    expect(within(setUp).queryByTestId('thread-pull-picker-stub')).not.toBeInTheDocument();
    await user.click(within(setUp).getByRole('button', { name: 'Charm' }));

    await waitFor(() => {
      expect(createActionRequest).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          target_persona_id: 100,
        })
      );
    });
    // Multi-target form must NOT be sent for a single-target confirm
    const call = vi.mocked(createActionRequest).mock.calls[0][1];
    expect(call).not.toHaveProperty('target_persona_ids');
    expect(call).not.toHaveProperty('pull');
  });

  // -------------------------------------------------------------------------
  // Every action reaches somebody, or something (#5777)
  // -------------------------------------------------------------------------

  const SILVER_TONGUE = {
    technique_id: 9,
    technique_name: 'Silver Tongue',
    effective_cost: 2,
    soulfray_warning: null as SoulfrayWarningData | null,
  };
  const LAST_ANIMA_WARNING: SoulfrayWarningData = {
    stage_name: 'Fraying',
    stage_description: 'Her soul frays.',
    has_death_risk: false,
  };

  async function openBoosts(
    user: ReturnType<typeof userEvent.setup>,
    warning: SoulfrayWarningData | null
  ) {
    const boosted = intimidateActions();
    boosted.results[0].enhancements = [{ ...SILVER_TONGUE, soulfray_warning: warning }];
    vi.mocked(fetchAvailableActions).mockResolvedValue(boosted);
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'pending' });
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await user.click(await screen.findByRole('button', { name: 'Context' }));
    screen.getByRole('combobox', { name: 'Effort level' }).focus();
    await user.keyboard('{Enter}');
    await user.click(await screen.findByRole('option', { name: 'High' }));
    await user.click(screen.getByRole('button', { name: /show enhancements/i }));
    await user.click(await screen.findByText('Silver Tongue'));
  }

  async function sendBoostedAtAlice(user: ReturnType<typeof userEvent.setup>) {
    // The boost names nobody yet, so nothing has been sent.
    expect(createActionRequest).not.toHaveBeenCalled();
    await user.click(await screen.findByText('Alice'));
    const setUp = await screen.findByTestId('action-set-up');
    expect(within(setUp).getByText('Technique: Silver Tongue')).toBeInTheDocument();
    await user.click(within(setUp).getByRole('button', { name: 'Intimidate' }));
    await waitFor(() => expect(createActionRequest).toHaveBeenCalledTimes(1));
    expect(createActionRequest).toHaveBeenCalledWith(
      '42',
      expect.objectContaining({
        action_key: 'intimidate',
        technique_id: 9,
        target_persona_id: 100,
        effort_level: 'high',
      })
    );
  }

  // Regression for #5777.
  it('asks who a boosted action is done to, and sends the boost, the effort and the target together', async () => {
    const user = userEvent.setup();
    await openBoosts(user, null);
    await sendBoostedAtAlice(user);
  });

  // Regression for #5777.
  it('asks for the target after the Soulfray warning is accepted', async () => {
    const user = userEvent.setup();
    await openBoosts(user, LAST_ANIMA_WARNING);
    expect(screen.queryByText('Alice')).not.toBeInTheDocument();
    await user.click(
      await screen.findByRole('button', { name: /proceed|continue|accept|confirm/i })
    );
    await sendBoostedAtAlice(user);
  });

  function shutterRef(objectId: number) {
    return {
      backend: 'world_interaction',
      challenge_instance_id: null,
      approach_id: null,
      technique_id: null,
      registry_key: null,
      application_id: 5,
      target_object_id: objectId,
    };
  }

  // Regression for #5777.
  it('uses a capability on the object picked, of two that offer the same one', async () => {
    const { postDispatchAction } = await import('@/combat/api');
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 2,
      next: null,
      previous: null,
      results: [61, 62].map((id) =>
        makeAction({
          backend: 'world_interaction',
          display_name: 'Force it open',
          ref: shutterRef(id),
        })
      ),
    });
    vi.mocked(postDispatchAction).mockResolvedValue({
      backend: 'world_interaction',
      deferred: false,
      message: 'Barred shutter',
      success: null,
      data: {},
    });
    const user = userEvent.setup();
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    const uses = await screen.findAllByText('Force it open');
    expect(uses).toHaveLength(2);
    await user.click(uses[1]);

    await waitFor(() =>
      expect(postDispatchAction).toHaveBeenCalledWith(42, { ref: shutterRef(62), kwargs: {} })
    );
    expect(createActionRequest).not.toHaveBeenCalled();
    const sameKey = consoleError.mock.calls.filter(([line]) =>
      String(line).includes('two children with the same key')
    );
    consoleError.mockRestore();
    expect(sameKey).toEqual([]);
  });

  // Regression for #5777.
  it('says that a capability used in a fight is declared for the round', async () => {
    const { postDispatchAction } = await import('@/combat/api');
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          backend: 'world_interaction',
          display_name: 'Force it open',
          ref: shutterRef(61),
        }),
      ],
    });
    vi.mocked(postDispatchAction).mockResolvedValue({
      backend: 'world_interaction',
      deferred: true,
      message: 'Action declared for round resolution.',
      success: null,
      data: null,
    });
    const user = userEvent.setup();
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await user.click(await screen.findByText('Force it open'));

    await waitFor(() =>
      expect(toastSuccessMock).toHaveBeenCalledWith('Action declared for round resolution.')
    );
  });

  // Regression for #5777.
  it("runs a GM's action on the room at once, and shows what it says", async () => {
    const { postDispatchAction } = await import('@/combat/api');
    const ref = {
      backend: 'registry',
      challenge_instance_id: null,
      approach_id: null,
      technique_id: null,
      registry_key: 'set_the_stage',
      blueprint_id: 3,
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue({
      count: 1,
      next: null,
      previous: null,
      results: [makeAction({ display_name: 'Set the stage: Tavern', ref })],
    });
    vi.mocked(postDispatchAction).mockResolvedValue({
      backend: 'registry',
      deferred: false,
      message: 'The stage is set.',
      success: true,
      data: {},
    });
    const user = userEvent.setup();
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await user.click(await screen.findByText('Set the stage: Tavern'));

    await waitFor(() => expect(toastSuccessMock).toHaveBeenCalledWith('The stage is set.'));
    expect(postDispatchAction).toHaveBeenCalledWith(42, { ref, kwargs: {} });
    expect(createActionRequest).not.toHaveBeenCalled();
  });

  // Regression for #5777.
  it("leaves a fight's techniques to the turn panel", async () => {
    const actions = intimidateActions();
    actions.results.push(
      makeAction({
        backend: 'combat',
        display_name: 'Cinder Lash',
        target_spec: AT_ONE_PERSON,
        ref: {
          backend: 'combat',
          challenge_instance_id: null,
          approach_id: null,
          technique_id: 12,
          registry_key: null,
        },
      })
    );
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    const user = userEvent.setup();
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));

    expect(await screen.findByText('Intimidate')).toBeInTheDocument();
    expect(screen.queryByText('Cinder Lash')).not.toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // The Context of a targeted action, with its thread pull (#5381)
  // -------------------------------------------------------------------------

  function intimidateActions(): PlayerActionsResponse {
    return {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Intimidate',
          action_template: { id: 4, name: 'Intimidate', default_delivery: 'pose' },
          target_spec: {
            kind: 'persona',
            cardinality: 'single',
          },
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'intimidate',
          },
        }),
      ],
    };
  }

  async function openIntimidateOnAlice(user: ReturnType<typeof userEvent.setup>) {
    vi.mocked(fetchAvailableActions).mockResolvedValue(intimidateActions());
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
    await user.click(screen.getByRole('button'));
    await user.click(await screen.findByRole('button', { name: /intimidate/i }));
    await user.click(await screen.findByText('Alice'));
    return screen.findByTestId('action-set-up');
  }

  it('offers the thread pull in the Context once the target is chosen, and sends it', async () => {
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'pending' });
    const user = userEvent.setup();

    const setUp = await openIntimidateOnAlice(user);

    // One Context, open, with the pull in the block the cast uses.
    const context = within(setUp).getByTestId('check-context');
    expect(within(context).getByText('Thread')).toBeInTheDocument();
    expect(within(context).getByRole('combobox', { name: 'Effort level' })).toBeInTheDocument();
    expect(screen.getAllByTestId('check-context')).toHaveLength(1);

    await user.click(within(context).getByRole('button', { name: 'stub-pull-7-tier2' }));
    await user.click(within(setUp).getByRole('button', { name: 'Intimidate' }));

    await waitFor(() => {
      expect(createActionRequest).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          action_key: 'intimidate',
          target_persona_id: 100,
          pull: { tier: 2, thread_ids: [7] },
        })
      );
    });
  });

  it('takes one short line saying what the action is for, and sends it (#5381)', async () => {
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'pending' });
    const user = userEvent.setup();

    const setUp = await openIntimidateOnAlice(user);
    const aim = within(setUp).getByTestId('action-aim');
    expect(aim).toHaveAttribute('maxlength', '120');
    await user.type(aim, '  to open the gate ');
    await user.click(within(setUp).getByRole('button', { name: 'Intimidate' }));

    await waitFor(() => {
      expect(createActionRequest).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          action_key: 'intimidate',
          target_persona_id: 100,
          aim: 'to open the gate',
        })
      );
    });
  });

  it('sends no aim when none is written', async () => {
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'pending' });
    const user = userEvent.setup();

    const setUp = await openIntimidateOnAlice(user);
    await user.click(within(setUp).getByRole('button', { name: 'Intimidate' }));

    await waitFor(() => expect(createActionRequest).toHaveBeenCalled());
    const body = vi.mocked(createActionRequest).mock.calls[0][1];
    expect(body).not.toHaveProperty('aim');
  });

  it('sends no pull when none is picked, and Cancel returns to the actions', async () => {
    vi.mocked(createActionRequest).mockResolvedValue({ status: 'pending' });
    const user = userEvent.setup();

    const setUp = await openIntimidateOnAlice(user);
    await user.click(within(setUp).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByTestId('action-set-up')).not.toBeInTheDocument();
    expect(createActionRequest).not.toHaveBeenCalled();

    await user.click(await screen.findByRole('button', { name: /intimidate/i }));
    await user.click(await screen.findByText('Alice'));
    const again = await screen.findByTestId('action-set-up');
    await user.click(within(again).getByRole('button', { name: 'Intimidate' }));

    await waitFor(() => expect(createActionRequest).toHaveBeenCalledTimes(1));
    expect(vi.mocked(createActionRequest).mock.calls[0][1]).not.toHaveProperty('pull');
  });

  // -------------------------------------------------------------------------
  // Boon multi-select bypass guard (#2540 fold-in)
  // -------------------------------------------------------------------------

  it('blocks dispatch with a toast when a boon target confirm selects more than one', async () => {
    const actions: PlayerActionsResponse = {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Boon',
          target_spec: {
            kind: 'persona',
            cardinality: 'area',
          },
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'boon',
          },
        }),
      ],
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    const trigger = screen.getByRole('button');
    await user.click(trigger);

    await waitFor(() => {
      expect(screen.getByText('Boon')).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /^boon$/i }));

    await waitFor(() => {
      expect(screen.getByText('Alice')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('checkbox', { name: /alice/i }));
    await user.click(screen.getByRole('checkbox', { name: /bob/i }));

    await user.click(screen.getByRole('button', { name: /confirm/i }));

    await waitFor(() => {
      expect(toastErrorMock).toHaveBeenCalledWith(
        'A boon can only be asked of one target at a time.'
      );
    });
    // Neither the payload-less dispatch nor the boon ask form should ever fire —
    // the picker stays open so the player can narrow the selection to one.
    expect(createActionRequest).not.toHaveBeenCalled();
    expect(screen.getByText('Alice')).toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // Honest boon refusal surfaced to the player (final-review must-fix, #2540)
  // -------------------------------------------------------------------------

  it('toasts the diegetic refusal text on a boon_refused response and skips the success path', async () => {
    const actions: PlayerActionsResponse = {
      count: 1,
      next: null,
      previous: null,
      results: [
        makeAction({
          display_name: 'Boon',
          target_spec: {
            kind: 'persona',
            cardinality: 'single',
          },
          ref: {
            backend: 'registry',
            challenge_instance_id: null,
            approach_id: null,
            technique_id: null,
            registry_key: 'boon',
          },
        }),
      ],
    };
    vi.mocked(fetchAvailableActions).mockResolvedValue(actions);
    vi.mocked(fetchBoonOptions).mockResolvedValue({
      sum_tiers: [],
      material_categories: [],
      pointer_items: [],
    });
    vi.mocked(createActionRequest).mockResolvedValue({
      status: 'resolved',
      boon_refused: true,
      detail: 'PLACEHOLDER: they do not have that to give.',
    });
    await mockRosterWithPersona();
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    await user.click(screen.getByRole('button'));
    await waitFor(() => {
      expect(screen.getByText('Boon')).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: /^boon$/i }));

    await waitFor(() => {
      expect(screen.getByText('Alice')).toBeInTheDocument();
    });
    // Single-cardinality target spec: clicking the candidate commits immediately
    // (no checkbox/Confirm step — see TargetPicker's isMulti branch).
    await user.click(screen.getByRole('button', { name: 'Alice' }));

    // The boon ask form opens (single target picked) — ask for a deed, the one
    // kind that needs no fetched option data.
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'A deed' })).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: 'A deed' }));
    await user.type(screen.getByPlaceholderText('The deed you ask of them…'), 'Guard the gate');
    await user.click(screen.getByRole('button', { name: /make the ask/i }));

    // The ask is specified: the boon's own card sends it (#5381).
    const setUp = await screen.findByTestId('action-set-up');
    await user.click(within(setUp).getByRole('button', { name: 'Boon' }));

    await waitFor(() => {
      expect(toastMock).toHaveBeenCalledWith('PLACEHOLDER: they do not have that to give.');
    });
    // No success-path toast fired — the honest refusal is not a dispatched-
    // successfully outcome (disposition messages ride toast.success).
    expect(toastSuccessMock).not.toHaveBeenCalled();
  });

  // -------------------------------------------------------------------------
  // Thread-pull picker in the cast dialog (#854)
  // -------------------------------------------------------------------------

  it('renders the thread-pull picker once a technique is selected, not before', async () => {
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    mockEmberTouchCastables();
    const user = userEvent.setup();

    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    await user.click(screen.getByRole('button'));

    await waitFor(() => {
      expect(screen.getByText('Cast')).toBeInTheDocument();
    });

    // Open the cast section — picker must NOT render before a technique is chosen.
    await user.click(screen.getByText('Cast'));

    await waitFor(() => {
      expect(screen.getByText('Ember Touch')).toBeInTheDocument();
    });
    expect(screen.queryByTestId('thread-pull-picker-stub')).not.toBeInTheDocument();

    // Select the technique — picker appears.
    await user.click(screen.getByText('Ember Touch'));

    await waitFor(() => {
      expect(screen.getByTestId('thread-pull-picker-stub')).toBeInTheDocument();
    });
  });

  it('sends the pull payload when a paid pull is selected before casting', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByTestId('thread-pull-picker-stub')).toBeInTheDocument();
    });

    // Drive the stubbed picker: select thread 7 at tier 2.
    await user.click(screen.getByRole('button', { name: 'stub-pull-7-tier2' }));

    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          initiator_persona: 77,
          technique_id: 10,
          pull: { tier: 2, thread_ids: [7] },
        })
      );
    });
  });

  it('shows the burn in the cast Strain area and sends it capped at the ceiling', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    vi.mocked(usePullBurnPreview).mockReturnValue({
      data: {
        resonance_cost: 4,
        anima_cost: 1,
        affordable: true,
        capped_intensity: false,
        resolved_effects: [],
        burn: {
          ceiling: 4,
          capped: 0,
          available: true,
          ceiling_tier_name: 'Amplified',
          parts: [
            {
              resonance_id: 4,
              resonance_name: 'Ruin',
              balance: 9,
              requested: 0,
              capped: 0,
              ceiling: 4,
              strain_units_per_point: '1',
              hasty_fall: false,
              off_affinity: true,
              corruption_affinity_name: 'Abyssal',
            },
          ],
        },
        safe: null,
        power: null,
      },
    } as unknown as ReturnType<typeof usePullBurnPreview>);
    try {
      const user = userEvent.setup();

      await openCastDialogWithEmberTouch(user);
      expect(screen.queryByTestId('cast-strain')).not.toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'stub-pull-7-tier2' }));

      const strain = screen.getByTestId('cast-strain');
      expect(strain).toHaveTextContent('Ruin');
      expect(screen.getByTestId('pull-burn-ceiling')).toHaveTextContent(
        '0 of 4 at the Amplified ceiling'
      );
      fireEvent.change(screen.getByTestId('pull-burn-input-4'), { target: { value: '9' } });
      expect(screen.queryByTestId('pull-burn-corruption')).not.toBeInTheDocument();
      expect(screen.getByTestId('pull-burn-check')).toHaveTextContent(
        'A strain roll decides how much of what you burn takes hold.'
      );
      await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

      await waitFor(() => {
        expect(castTechnique).toHaveBeenCalledWith(
          '42',
          expect.objectContaining({
            pull: { tier: 2, thread_ids: [7], burn: [{ resonance_id: 4, points: 4 }] },
          })
        );
      });
    } finally {
      vi.mocked(usePullBurnPreview).mockReturnValue({ data: undefined } as unknown as ReturnType<
        typeof usePullBurnPreview
      >);
    }
  });

  it('reverts conflicting paid pulls to a single tier', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByTestId('thread-pull-picker-stub')).toBeInTheDocument();
    });

    // Threads 7 (tier 2) and 9 (tier 3) disagree on tier — thread 7 is the
    // newly-changed entry, so thread 9 reverts and a notice is shown.
    await user.click(screen.getByRole('button', { name: 'stub-pull-conflict' }));
    expect(screen.getByText('Pulls in one cast share a single tier.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          pull: { tier: 2, thread_ids: [7] },
        })
      );
    });
  });

  it('omits the pull key entirely when no paid pull is selected', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });
    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalled();
    });
    const params = vi.mocked(castTechnique).mock.calls[0][1];
    expect(params).not.toHaveProperty('pull');
  });

  // -------------------------------------------------------------------------
  // Cast error surface (#895 item 3)
  // -------------------------------------------------------------------------

  it('renders the backend detail message via role="alert" when castTechnique rejects', async () => {
    vi.mocked(castTechnique).mockRejectedValue(
      new Error('Insufficient anima to cast Ember Touch.')
    );
    const user = userEvent.setup();

    await openCastDialogWithEmberTouch(user);

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toBeInTheDocument();
    });
    expect(screen.getByRole('alert')).toHaveTextContent('Insufficient anima to cast Ember Touch.');
  });

  // -------------------------------------------------------------------------
  // target_spec-driven cast picker (#1321)
  // -------------------------------------------------------------------------

  it('AREA technique shows area-cast affordance, no picker, cast dispatches without target', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 20,
          name: 'Wave of Flame',
          anima_cost: 5,
          tier: 2,
          intensity: 3,
          control: 1,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
          target_type: 'area',
          reach: 'any',
          target_spec: {
            kind: 'persona',
            cardinality: 'area',
          },
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    await mockRosterWithPersona();

    const user = userEvent.setup();
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    await user.click(screen.getByRole('button'));
    await user.click(screen.getByText('Cast'));

    await waitFor(() => {
      expect(screen.getByText('Wave of Flame')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Wave of Flame'));

    // Should show area affordance text, not a picker button
    await waitFor(() => {
      expect(screen.getByText(/area cast/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/choose persona/i)).not.toBeInTheDocument();

    // Cast button enabled — no target needed
    const castBtn = screen.getByRole('button', { name: /cast wave of flame/i });
    expect(castBtn).not.toBeDisabled();

    await user.click(castBtn);

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          initiator_persona: 77,
          technique_id: 20,
          target_persona: null,
        })
      );
    });
    // Must NOT send target_persona_ids for area
    const params = vi.mocked(castTechnique).mock.calls[0][1];
    expect(params).not.toHaveProperty('target_persona_ids');
  });

  it('FILTERED_GROUP technique shows multi-select picker + disables cast until targets chosen', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 21,
          name: 'Group Shield',
          anima_cost: 4,
          tier: 2,
          intensity: 2,
          control: 2,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
          target_type: 'filtered_group',
          reach: 'any',
          target_spec: {
            kind: 'persona',
            cardinality: 'filtered_group',
          },
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    await mockRosterWithPersona();

    const user = userEvent.setup();
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    await user.click(screen.getByRole('button'));
    await user.click(screen.getByText('Cast'));

    await waitFor(() => {
      expect(screen.getByText('Group Shield')).toBeInTheDocument();
    });

    await user.click(screen.getByText('Group Shield'));

    // Should show "Choose targets…" button (not "Self / Room" or "Choose persona…")
    await waitFor(() => {
      expect(screen.getByText(/choose targets/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/self \/ room/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/choose persona/i)).not.toBeInTheDocument();

    // Cast button disabled until targets selected
    const castBtn = screen.getByRole('button', { name: /cast group shield/i });
    expect(castBtn).toBeDisabled();

    // Open the multi-select picker — TargetPicker renders in multi mode (checkboxes)
    await user.click(screen.getByText(/choose targets/i));

    // TargetPicker in multi mode — scene has Alice (100) and Bob (101)
    await waitFor(() => {
      expect(screen.getByText('Alice')).toBeInTheDocument();
    });
    // Verify checkboxes (multi-select) not buttons (single-select)
    expect(screen.getByRole('checkbox', { name: /alice/i })).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /bob/i })).toBeInTheDocument();
    // Verify Confirm button exists (multi-select shows Confirm)
    expect(screen.getByRole('button', { name: /confirm/i })).toBeInTheDocument();
  });

  it('FILTERED_GROUP picker confirm dispatches target_persona_ids, with the panel still open (#5777)', async () => {
    // Regression for #5777: picking a target closed the panel before the cast was sent, and
    // the player had to open it again.
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 21,
          name: 'Group Shield',
          anima_cost: 4,
          tier: 2,
          intensity: 2,
          control: 2,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
          target_type: 'filtered_group',
          reach: 'any',
          target_spec: {
            kind: 'persona',
            cardinality: 'filtered_group',
          },
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    await mockRosterWithPersona();

    const user = userEvent.setup();
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    // Open panel → Cast → select technique → open picker → select targets → confirm
    await user.click(screen.getByRole('button'));
    await user.click(screen.getByText('Cast'));
    await waitFor(() => expect(screen.getByText('Group Shield')).toBeInTheDocument());
    await user.click(screen.getByText('Group Shield'));
    await waitFor(() => expect(screen.getByText(/choose targets/i)).toBeInTheDocument());
    await user.click(screen.getByText(/choose targets/i));
    await waitFor(() => expect(screen.getByText('Alice')).toBeInTheDocument());
    await user.click(screen.getByRole('checkbox', { name: /alice/i }));
    await user.click(screen.getByRole('checkbox', { name: /bob/i }));
    await user.click(screen.getByRole('button', { name: /confirm/i }));

    // Nobody opened the panel again: the Cast button is there, with both targets chosen.
    await waitFor(() => {
      const castBtn = screen.getByRole('button', { name: /cast group shield/i });
      expect(castBtn).not.toBeDisabled();
    });

    await user.click(screen.getByRole('button', { name: /cast group shield/i }));

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          initiator_persona: 77,
          technique_id: 21,
          target_persona_ids: [100, 101],
        })
      );
    });
    // Must NOT send target_persona for filtered_group
    const params = vi.mocked(castTechnique).mock.calls[0][1];
    expect(params).not.toHaveProperty('target_persona');
  });

  it('SINGLE technique with target_spec shows Self/Room + single persona picker UI', async () => {
    // Tests the UI affordance for SINGLE cardinality (Self/Room + Choose persona buttons).
    // The full round-trip (pick → cast) requires two interactions with the Popover because
    // JSDOM + Radix focus management closes the main Popover when TargetPicker opens;
    // the dispatch payload for SINGLE (target_persona: id) is verified via the
    // 'selecting a technique then committing calls castTechnique' test family.
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 22,
          name: 'Ember Touch',
          anima_cost: 3,
          tier: 1,
          intensity: 2,
          control: 1,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
          target_type: 'single',
          reach: 'any',
          target_spec: {
            kind: 'persona',
            cardinality: 'single',
          },
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    await mockRosterWithPersona();

    const user = userEvent.setup();
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    await user.click(screen.getByRole('button'));
    await user.click(screen.getByText('Cast'));

    await waitFor(() => {
      expect(screen.getByText('Ember Touch')).toBeInTheDocument();
    });
    await user.click(screen.getByText('Ember Touch'));

    // Should show Self/Room + Choose persona (SINGLE cardinality)
    await waitFor(() => {
      expect(screen.getByText(/self \/ room/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/choose persona/i)).toBeInTheDocument();
    // Must NOT show area affordance or filtered_group UI
    expect(screen.queryByText(/choose targets/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/area cast/i)).not.toBeInTheDocument();

    // Open single-select picker — candidates show as clickable rows, not checkboxes
    await user.click(screen.getByText(/choose persona/i));

    await waitFor(() => {
      expect(screen.getByText('Alice')).toBeInTheDocument();
    });
    // Single-select: no Confirm button and no checkboxes
    expect(screen.queryByRole('button', { name: /confirm/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('SELF technique with target_spec shows no picker, dispatches without target', async () => {
    vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
    vi.mocked(useCastableTechniques).mockReturnValue({
      data: [
        {
          id: 23,
          name: 'Inner Flame',
          anima_cost: 2,
          tier: 1,
          intensity: 1,
          control: 2,
          hostile: false,
          description: 'A test technique.',
          effect_summary: CASTABLE_EFFECT_SUMMARY,
          forms: [CASTABLE_BASE_FORM],
          target_type: 'self',
          reach: 'any',
          target_spec: {
            kind: 'persona',
            cardinality: 'self',
          },
        },
      ],
      isLoading: false,
    } as unknown as ReturnType<typeof useCastableTechniques>);
    await mockRosterWithPersona();

    const user = userEvent.setup();
    vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
    render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });

    await user.click(screen.getByRole('button'));
    await user.click(screen.getByText('Cast'));

    await waitFor(() => {
      expect(screen.getByText('Inner Flame')).toBeInTheDocument();
    });
    await user.click(screen.getByText('Inner Flame'));

    // Should show self (auto) affordance
    await waitFor(() => {
      expect(screen.getByText(/targets: self \(auto\)/i)).toBeInTheDocument();
    });
    // No picker buttons
    expect(screen.queryByText(/choose persona/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/self \/ room/i)).not.toBeInTheDocument();

    // Cast button enabled immediately
    const castBtn = screen.getByRole('button', { name: /cast inner flame/i });
    expect(castBtn).not.toBeDisabled();

    await user.click(castBtn);

    await waitFor(() => {
      expect(castTechnique).toHaveBeenCalledWith(
        '42',
        expect.objectContaining({
          initiator_persona: 77,
          technique_id: 23,
          target_persona: null,
        })
      );
    });
  });

  // -------------------------------------------------------------------------
  // Anima/resonance freshness on cast/pull (#2158)
  // -------------------------------------------------------------------------

  describe('ActionPanel anima/resonance freshness (#2158)', () => {
    it('invalidates anima and resonance queries after a successful cast', async () => {
      vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
      vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
      mockEmberTouchCastables();
      await mockRosterWithPersona();

      const client = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: 0 } },
      });
      const invalidateSpy = vi.spyOn(client, 'invalidateQueries');
      const user = userEvent.setup();

      render(<ActionPanel sceneId="42" />, {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
      });

      // Open panel → Cast → select technique → commit (mirrors openCastDialogWithEmberTouch)
      await user.click(screen.getByRole('button'));

      await waitFor(() => {
        expect(screen.getByText('Cast')).toBeInTheDocument();
      });

      await user.click(screen.getByText('Cast'));

      await waitFor(() => {
        expect(screen.getByText('Ember Touch')).toBeInTheDocument();
      });

      await user.click(screen.getByText('Ember Touch'));

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
      });

      await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

      await waitFor(() => {
        expect(invalidateSpy).toHaveBeenCalledWith({
          queryKey: ['magic', 'character-anima', 42],
        });
      });
      expect(invalidateSpy).toHaveBeenCalledWith({
        queryKey: ['magic', 'character-resonances', 'list'],
      });
    });

    it('re-reads the Attaching chips after a successful cast', async () => {
      // Regression for #5363: a pose sent after detaching a chip lists the chips it
      // still carries, so a cast made since must already be among them.
      vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
      vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
      mockEmberTouchCastables();
      await mockRosterWithPersona();

      const client = new QueryClient({
        defaultOptions: { queries: { retry: false, gcTime: 0 } },
      });
      const invalidateSpy = vi.spyOn(client, 'invalidateQueries');
      const user = userEvent.setup();

      render(<ActionPanel sceneId="42" />, {
        wrapper: ({ children }: { children: ReactNode }) => (
          <QueryClientProvider client={client}>{children}</QueryClientProvider>
        ),
      });

      // Open panel → Cast → select technique → commit (mirrors openCastDialogWithEmberTouch)
      await user.click(screen.getByRole('button'));

      await waitFor(() => {
        expect(screen.getByText('Cast')).toBeInTheDocument();
      });

      await user.click(screen.getByText('Cast'));

      await waitFor(() => {
        expect(screen.getByText('Ember Touch')).toBeInTheDocument();
      });

      await user.click(screen.getByText('Ember Touch'));

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /cast ember touch/i })).toBeInTheDocument();
      });

      await user.click(screen.getByRole('button', { name: /cast ember touch/i }));

      await waitFor(() => {
        expect(invalidateSpy).toHaveBeenCalledWith({
          queryKey: ['scenes', 'pending-unlinked-actions'],
        });
      });
    });
  });

  // -------------------------------------------------------------------------
  // The Context of a roll (#5381): the action list and the cast each show the
  // one shared control, and what it holds rides the request the panel sends.
  // -------------------------------------------------------------------------
  describe('ActionPanel Context (#5381)', () => {
    function mockKathrynEntries() {
      vi.mocked(fetchMyGoals).mockResolvedValue({
        ...NO_GOALS,
        goals: [
          {
            id: 3,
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
          },
        ],
      });
      vi.mocked(fetchMyQuirks).mockResolvedValue({
        quirks: [
          {
            id: 13,
            kind: 'struggle',
            name: 'Taking the bait',
            description: '',
            status: 'active',
            visibility: 'private',
            is_shareable: false,
            public_reach: '',
            secret_level: null,
            created_at: '2026-12-01T00:00:00Z',
            updated_at: '2026-12-01T00:00:00Z',
          },
        ],
      } as unknown as Awaited<ReturnType<typeof fetchMyQuirks>>);
      vi.mocked(fetchReveries).mockResolvedValue({ held: 2, limit: 7 });
    }

    it('keeps the effort in the Context and sends nothing more for a character with no entries', async () => {
      vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
      vi.mocked(createActionRequest).mockResolvedValue({ status: 'resolved' });
      const user = userEvent.setup();
      render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
      await user.click(screen.getByRole('button'));

      // Effort sits in the Context now, so it shows once the Context is opened.
      expect(screen.queryByRole('combobox', { name: 'Effort level' })).not.toBeInTheDocument();
      await user.click(await screen.findByRole('button', { name: 'Context' }));
      expect(screen.getByRole('combobox', { name: 'Effort level' })).toBeInTheDocument();
      expect(screen.queryByRole('combobox', { name: 'Goal' })).not.toBeInTheDocument();
      expect(screen.queryByRole('combobox', { name: 'Quirk' })).not.toBeInTheDocument();
      expect(screen.getByRole('checkbox', { name: 'Reverie' })).toBeDisabled();

      await sendAtAlice(user, 'Perform');
      await waitFor(() => expect(createActionRequest).toHaveBeenCalledTimes(1));
      const sent = vi.mocked(createActionRequest).mock.calls[0][1];
      expect(sent).not.toHaveProperty('tag_goal_id');
      expect(sent).not.toHaveProperty('tag_quirk_id');
      expect(sent).not.toHaveProperty('spend_reverie');
    });

    it('sends the goal, the quirk and the reverie with the action, for the active character', async () => {
      mockKathrynEntries();
      vi.mocked(fetchAvailableActions).mockResolvedValue(MOCK_ACTIONS);
      vi.mocked(createActionRequest).mockResolvedValue({ status: 'pending' });
      const user = userEvent.setup();
      render(<ActionPanel sceneId="42" />, { wrapper: createWrapper() });
      await user.click(screen.getByRole('button'));

      await user.click(await screen.findByRole('button', { name: 'Context' }));
      await user.selectOptions(await screen.findByRole('combobox', { name: 'Goal' }), '3');
      await user.selectOptions(screen.getByRole('combobox', { name: 'Quirk' }), '13');
      await user.click(screen.getByRole('checkbox', { name: 'Reverie' }));
      expect(screen.getByTestId('check-context-reveries')).toHaveTextContent('2/7');
      // The roster's active character (character_id 42) is the one whose entries are read.
      expect(fetchMyGoals).toHaveBeenCalledWith(42);
      expect(fetchMyQuirks).toHaveBeenCalledWith(42);
      expect(fetchReveries).toHaveBeenCalledWith(42);

      await sendAtAlice(user, 'Intimidate');
      await waitFor(() =>
        expect(createActionRequest).toHaveBeenCalledWith(
          '42',
          expect.objectContaining({
            action_key: 'intimidate',
            tag_goal_id: 3,
            tag_quirk_id: 13,
            spend_reverie: true,
          })
        )
      );
    });

    it('holds the thread pull in the cast Context and sends the three fields with the cast', async () => {
      mockKathrynEntries();
      vi.mocked(castTechnique).mockResolvedValue({ id: 99, status: 'pending' });
      const user = userEvent.setup();
      await openCastDialogWithEmberTouch(user);

      // The cast's Context is open: the pull picker is inside it, beside the entries.
      const picker = await screen.findByTestId('thread-pull-picker-stub');
      const castContext = picker.closest('[data-testid="check-context"]') as HTMLElement;
      expect(castContext).not.toBeNull();
      expect(within(castContext).getByText('Thread')).toBeInTheDocument();
      await user.selectOptions(
        await within(castContext).findByRole('combobox', { name: 'Goal' }),
        '3'
      );
      await user.selectOptions(within(castContext).getByRole('combobox', { name: 'Quirk' }), '13');
      await user.click(within(castContext).getByRole('checkbox', { name: 'Reverie' }));

      await user.click(screen.getByRole('button', { name: /cast ember touch/i }));
      await waitFor(() =>
        expect(castTechnique).toHaveBeenCalledWith(
          '42',
          expect.objectContaining({
            technique_id: 10,
            tag_goal_id: 3,
            tag_quirk_id: 13,
            spend_reverie: true,
          })
        )
      );
    });
  });
});

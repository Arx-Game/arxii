import { render as rtlRender, screen, fireEvent, waitFor, act } from '@testing-library/react';
import type { RenderOptions } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import type { ReactElement, ReactNode } from 'react';
import { CommandInput } from './CommandInput';
import { PendingActionAttachments } from '@/scenes/components/PendingActionAttachments';
import type { ComposerMode } from './CommandInput';
import { emitActionResult } from '@/hooks/actionResultBus';
import { draftStorageKey } from '@/game/useDraftStore';
import type { Draft } from '@/game/useDraftStore';
import type { CompanionSummary } from '@/companions/types';
import type { Interaction } from '@/scenes/types';
import { makeInteraction } from '@/test/utils/interactionFixtures';

// Wrap every render call in a QueryClientProvider so useQuery hooks work in tests.
const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

function render(ui: ReactElement, options?: RenderOptions) {
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  return rtlRender(ui, { wrapper: Wrapper, ...options });
}

// #3781 — `handleActionResult` now matches on `client_request_id` rather than
// assuming the next bus event is this dispatch's own, so a test simulating
// the ack must echo back the id the component actually dispatched.
function lastDispatchedRequestId(): string {
  const calls = executeActionMock.mock.calls;
  const kwargs = calls[calls.length - 1][2] as { client_request_id: string };
  return kwargs.client_request_id;
}

// A pose outside a scene goes as the registry `pose` action with a request id (#5482),
// so the draft clears only when the server answers.
function expectScenelessPose(text: string, extra: Record<string, unknown> = {}) {
  expect(executeActionMock).toHaveBeenLastCalledWith('Alice', 'pose', {
    text,
    client_request_id: expect.any(String),
    ...extra,
  });
}

const sendMock = vi.fn(() => true);
const sendConsoleMock = vi.fn(() => true);
// #3760 Task 10 — say/whisper now dispatch via executeAction instead of send().
// Whether the action went out, as the socket answers.
const executeActionMock = vi.fn((..._args: unknown[]) => true);
// Loosely typed: submitPose resolves with the created interaction payload
// (#2183 reads `id` off it) or undefined in older tests.
const submitPoseMock = vi.fn((): Promise<unknown> => Promise.resolve());
const fetchSceneMock = vi.fn();
const dispatchMock = vi.fn();
const toastErrorMock = vi.fn();
const toastSuccessMock = vi.fn();
// #3760 Task 11 — the Task 6 writer-only lookup endpoint the "Check status"
// button queries.
const fetchPoseSubmissionMock = vi.fn();
// #2156 — the scene's ACTION rows no pose carries yet, which the "Attaching" chips list.
const fetchPendingActionsMock = vi.fn((): Promise<unknown[]> => Promise.resolve([]));

vi.mock('@/hooks/useGameSocket', () => ({
  useGameSocket: () => ({
    send: sendMock,
    sendConsole: sendConsoleMock,
    executeAction: executeActionMock,
  }),
}));

vi.mock('sonner', () => ({
  toast: {
    error: (...args: unknown[]) => toastErrorMock(...args),
    success: (...args: unknown[]) => toastSuccessMock(...args),
  },
}));

vi.mock('@/scenes/queries', () => ({
  submitPose: (...args: unknown[]) => submitPoseMock(...(args as [])),
  fetchScene: (...args: unknown[]) => fetchSceneMock(...(args as [])),
  fetchPoseSubmission: (...args: unknown[]) => fetchPoseSubmissionMock(...(args as [])),
  fetchPendingUnlinkedActions: () => fetchPendingActionsMock(),
  sceneKeys: {
    detail: (id: string) => ['scene', String(id)] as const,
  },
}));

// Bob is named by his persona, as the server names every character (#5403). A whisper goes to
// `composerMode.targetPersonaId` when this list holds that face (#5759).
//
// #3810 -- `mockRoomCharacters` is mutable (mirrors `mockUseMyCompanions`
// below) so the tag-reachability tests can vary a character's `place_id`
// per test without touching every other test in this file that relies on
// Bob's persona (501) for the whisper-target-resolution tests
// above. Reset to the default in `beforeEach`.
let mockRoomCharacters: Array<{
  name: string;
  thumbnail_url: string | null;
  dbref?: string;
  place_id?: number | null;
  persona_id?: number | null;
  in_scene?: boolean;
}> = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
// The room's live scene as the store holds it (#3867); tests set `viewer_entered`.
let mockScene: { id: number; viewer_entered: boolean } | null = null;
// The `commands` frame's names (#4346): a player's, with no staff `desc`.
const PLAYER_COMMAND_NAMES = ['look', 'who', 'sheet', 'friend', 'friends', 'pose', 'say'];
let mockCommandNames: string[] = PLAYER_COMMAND_NAMES;
// False is a session with no `room_state` yet (or a page with no live session).
let mockRoomKnown = true;
beforeEach(() => {
  mockScene = null;
  mockCommandNames = PLAYER_COMMAND_NAMES;
  mockRoomKnown = true;
});

vi.mock('@/store/hooks', () => ({
  useAppSelector: (selector: (state: unknown) => unknown) =>
    selector({
      game: {
        active: 'Alice',
        sessions: {
          Alice: {
            room: mockRoomKnown ? { characters: mockRoomCharacters } : null,
            scene: mockScene,
            commandNames: mockCommandNames,
          },
        },
      },
    }),
  useAppDispatch: () => dispatchMock,
}));

// Mock ColorPicker to avoid rendering issues
vi.mock('@/components/ColorPicker', () => ({
  ColorPicker: () => <div data-testid="color-picker" />,
}));

// Mock ActionAttachment to avoid nested query client issues
vi.mock('@/scenes/components/ActionAttachment', () => ({
  ActionAttachment: ({
    attachment,
    onDetach,
    target,
  }: {
    attachment: unknown;
    onAttach: unknown;
    onDetach: () => void;
    target?: { name: string; personaId: number } | null;
  }) => (
    <div
      data-testid="action-attachment"
      data-target={target ? `${target.name}:${target.personaId}` : ''}
    >
      {attachment ? (
        <button data-testid="detach-action" onClick={onDetach}>
          detach
        </button>
      ) : null}
    </div>
  ),
}));

// Mock EntranceTechniqueAttachment (#2183) — a thin stub that lets tests
// simulate picking a technique+target via `onChange`, without pulling in the
// real popover/TargetPicker/query machinery (covered by its own test file).
const createActionRequestMock = vi.fn(
  (..._args: [string, Record<string, unknown>]): Promise<unknown> =>
    Promise.resolve({ status: 'resolved' })
);

vi.mock('@/scenes/components/EntranceTechniqueAttachment', () => ({
  EntranceTechniqueAttachment: ({
    value,
    onChange,
  }: {
    value: { techniqueId: number; targetPersonaId?: number } | null;
    onChange: (value: { techniqueId: number; targetPersonaId?: number } | null) => void;
  }) => (
    <div data-testid="entrance-technique-attachment">
      <button
        type="button"
        data-testid="attach-entrance-technique"
        onClick={() => onChange({ techniqueId: 7, targetPersonaId: 3 })}
      >
        attach
      </button>
      {value && <span data-testid="entrance-technique-attached">{value.techniqueId}</span>}
    </div>
  ),
}));

vi.mock('@/scenes/actionQueries', () => ({
  createActionRequest: (...args: unknown[]) =>
    createActionRequestMock(...(args as [string, Record<string, unknown>])),
}));

// #3294 companion-emote branch (Finding 5, #3760 final review) — CompanionSelector
// self-fetches via useMyCompanions and renders nothing when no companion is
// present, so it's unreachable through the real UI without controlling this
// query directly. Defaults to no companions (renders null, byte-identical to
// every other test in this file); the companion-emote describe block below
// overrides it to a single present companion.
const mockUseMyCompanions = vi.fn((): { data: CompanionSummary[] } => ({ data: [] }));
const companionEmoteMock = vi.fn(
  (_companionId: number, _text: string, _clientRequestId?: string): Promise<void> =>
    Promise.resolve()
);

vi.mock('@/companions/queries', () => ({
  useMyCompanions: () => mockUseMyCompanions(),
}));

vi.mock('@/companions/api', () => ({
  companionEmote: (...args: [number, string, string?]) => companionEmoteMock(...args),
}));

// #5124 — what the character can reflect on; the "Reflecting on" row reads it.
const getReflectionOptionsMock = vi.fn((): Promise<unknown[]> =>
  Promise.resolve([
    {
      kind: 'resonance',
      id: 21,
      label: 'Your Domination · unsettling you',
      replaces_waiting: true,
    },
    {
      kind: 'deed',
      id: 33,
      label: "Barred the overseers' door · 5 Wonder",
      replaces_waiting: false,
    },
  ])
);
// #5177 — the pleas a pose can carry; the "Sineating" row reads it. Shaped like the generated
// `SineatingOption` rows.
const getSineatingOptionsMock = vi.fn((): Promise<unknown[]> => Promise.resolve([]));
// #5327 — the acts the character can point at; the "Reaching for" row reads them. Shaped like
// the recorded-acts endpoint's rows.
const getRecordedActsMock = vi.fn((): Promise<unknown[]> => Promise.resolve([]));
// #5614 — the Feeling row's words; a character with none shows no row.
const getMoodChoicesMock = vi.fn((): Promise<unknown[]> => Promise.resolve([]));
vi.mock('@/magic/api', () => ({
  getResonanceCatalog: () =>
    Promise.resolve([
      {
        id: 31,
        name: 'Cruelty',
        affinity: 1,
        affinity_name: 'Abyssal',
        description: "Pleasure taken from another person's fear or pain.",
      },
    ]),
  getReflectionOptions: () => getReflectionOptionsMock(),
  getSineatingOptions: () => getSineatingOptionsMock(),
  getRecordedActs: () => getRecordedActsMock(),
  getMoodChoices: () => getMoodChoicesMock(),
  // Read by the set-up of an attached action on someone, for its thread pull (#5381).
  getCharacterResonances: () => Promise.resolve([]),
}));

// #5381 — the composer's Context reads the active character's goals, likes and struggles and,
// with an action attached, their reveries. A character with none is the default.
const fetchMyGoalsMock = vi.fn((): Promise<unknown> => Promise.resolve({ goals: [] }));
const fetchMyQuirksMock = vi.fn((): Promise<unknown> => Promise.resolve({ quirks: [] }));
const fetchReveriesMock = vi.fn((): Promise<unknown> => Promise.resolve({ held: 0, limit: 7 }));
vi.mock('@/goals/api', () => ({
  fetchMyGoals: (...args: unknown[]) => fetchMyGoalsMock(...(args as [])),
}));
vi.mock('@/quirks/api', () => ({
  fetchMyQuirks: (...args: unknown[]) => fetchMyQuirksMock(...(args as [])),
  fetchReveries: (...args: unknown[]) => fetchReveriesMock(...(args as [])),
}));
// The writer's own row is read again once a tagged pose lands.
const refreshSceneFeedRowMock = vi.fn((..._args: unknown[]): Promise<void> => Promise.resolve());
vi.mock('@/scenes/sceneFeedCache', () => ({
  refreshSceneFeedRow: (...args: unknown[]) => refreshSceneFeedRowMock(...args),
}));

// A scene pose goes out over REST and the composer clears when it lands. Wait
// for that, so the update happens inside the test rather than after it (#4677).
async function poseLands(): Promise<void> {
  await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue(''));
}

// The composer reads the scene detail (`is_ephemeral` for the "Reaching for" row), so a scene
// answers with a body by default: a query that resolves to nothing logs an error. No `participants`,
// so the mention list falls back to the room, as it does with no scene read. A test that needs
// another scene sets its own body.
beforeEach(() => {
  fetchSceneMock.mockReset();
  fetchSceneMock.mockResolvedValue({ id: 1, is_ephemeral: false });
});

describe('CommandInput', () => {
  beforeEach(() => {
    sendMock.mockClear();
    sendConsoleMock.mockClear();
    executeActionMock.mockClear();
    submitPoseMock.mockClear();
    submitPoseMock.mockImplementation(() => Promise.resolve());
    fetchSceneMock.mockClear();
    toastErrorMock.mockClear();
    dispatchMock.mockClear();
    fetchPoseSubmissionMock.mockClear();
    fetchPoseSubmissionMock.mockResolvedValue(null);
    createActionRequestMock.mockClear();
    createActionRequestMock.mockImplementation(() => Promise.resolve({ status: 'resolved' }));
    mockUseMyCompanions.mockClear();
    mockUseMyCompanions.mockReturnValue({ data: [] });
    companionEmoteMock.mockClear();
    companionEmoteMock.mockImplementation(() => Promise.resolve());
    mockRoomCharacters = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
    queryClient.clear();
    // useDraftStore (#3760 Task 10) persists to sessionStorage under a key
    // derived from account/persona/conversation — several tests in this file
    // share the same derived key (no draftScope passed), so a leftover draft
    // from one test would otherwise leak into the next test's hydration.
    sessionStorage.clear();
  });

  describe('the slash escape and the staff Commands mode (#3857)', () => {
    const pose: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };

    it('a line starting with / is sent as the command after the slash, never wrapped', () => {
      render(<CommandInput character="Alice" composerMode={pose} />);
      const textarea = screen.getByRole('textbox');
      fireEvent.change(textarea, { target: { value: '/look' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expect(sendMock).toHaveBeenCalledWith('Alice', 'look');
      expect(executeActionMock).not.toHaveBeenCalled();
    });

    it('a / line in say mode is still a command, not speech', () => {
      const say: ComposerMode = { command: 'say', targets: [], label: 'Say' };
      render(<CommandInput character="Alice" composerMode={say} />);
      const textarea = screen.getByRole('textbox');
      fireEvent.change(textarea, { target: { value: '/get lantern' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expect(sendMock).toHaveBeenCalledWith('Alice', 'get lantern');
      expect(executeActionMock).not.toHaveBeenCalled();
    });

    it('a / line in a scene goes over the socket as typed, never to the pose endpoint', async () => {
      render(<CommandInput character="Alice" composerMode={pose} sceneId="5" personaId={9} />);
      const textarea = screen.getByRole('textbox');
      fireEvent.change(textarea, { target: { value: '/look' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expect(sendMock).toHaveBeenCalledWith('Alice', 'look');
      expect(submitPoseMock).not.toHaveBeenCalled();
      // A typed speech verb or `page` still passes through as typed; any
      // other verb is a pose, since the label is the truth.
      fireEvent.change(textarea, { target: { value: 'page Nyx=on my way' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expect(sendMock).toHaveBeenLastCalledWith('Alice', 'page Nyx=on my way');
      expect(submitPoseMock).not.toHaveBeenCalled();
      fireEvent.change(textarea, { target: { value: 'look' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expect(submitPoseMock).toHaveBeenCalledWith(
        expect.objectContaining({ scene_id: 5, content: 'look' })
      );
      await poseLands();
    });

    it('a // line in a scene poses a literal slash through the pose endpoint', async () => {
      render(<CommandInput character="Alice" composerMode={pose} sceneId="5" personaId={9} />);
      const textarea = screen.getByRole('textbox');
      fireEvent.change(textarea, { target: { value: '//shrugs' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expect(submitPoseMock).toHaveBeenCalledWith(
        expect.objectContaining({ scene_id: 5, content: '/shrugs' })
      );
      expect(sendMock).not.toHaveBeenCalled();
      await poseLands();
    });

    it('a line starting with // poses a literal slash', () => {
      render(<CommandInput character="Alice" composerMode={pose} />);
      const textarea = screen.getByRole('textbox');
      fireEvent.change(textarea, { target: { value: '//shrugs' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expectScenelessPose('/shrugs');
    });

    describe('@ and + mark a command too, and a person present wins (#4346)', () => {
      function sendLine(value: string) {
        const textarea = screen.getByRole('textbox');
        fireEvent.change(textarea, { target: { value } });
        fireEvent.keyDown(textarea, { key: 'Enter' });
        return textarea;
      }

      it('sends a + line as the command it is, never as a pose', () => {
        render(<CommandInput character="Alice" composerMode={pose} sceneId="5" personaId={9} />);
        sendLine('+friends');
        expect(sendMock).toHaveBeenCalledWith('Alice', '+friends');
        expect(submitPoseMock).not.toHaveBeenCalled();
      });

      it('sends @ and a command the character has as typed, in a scene or say mode', () => {
        mockCommandNames = [...PLAYER_COMMAND_NAMES, 'desc'];
        render(<CommandInput character="Alice" composerMode={pose} sceneId="5" personaId={9} />);
        sendLine('@desc here = A cold room');
        expect(sendMock).toHaveBeenCalledWith('Alice', '@desc here = A cold room');
        expect(submitPoseMock).not.toHaveBeenCalled();
      });

      it('sends @command in say mode as the command, not as speech', () => {
        const say: ComposerMode = { command: 'say', targets: [], label: 'Say' };
        render(<CommandInput character="Alice" composerMode={say} />);
        sendLine('@sheet');
        expect(sendMock).toHaveBeenCalledWith('Alice', '@sheet');
        expect(executeActionMock).not.toHaveBeenCalled();
      });

      it('holds @ and a command the character lacks: nothing sent, the line kept, Send off', () => {
        render(<CommandInput character="Alice" composerMode={pose} sceneId="5" personaId={9} />);
        const textarea = sendLine('@desc here = A cold room');
        expect(sendMock).not.toHaveBeenCalled();
        expect(submitPoseMock).not.toHaveBeenCalled();
        expect(textarea).toHaveValue('@desc here = A cold room');
        expect(screen.getByTestId('line-held')).toHaveTextContent(
          'No one called desc is here. There is no desc command.'
        );
        expect(screen.getByRole('button', { name: /send/i })).toBeDisabled();
      });

      it('holds a target who is not here', () => {
        render(<CommandInput character="Alice" composerMode={pose} />);
        sendLine('@Gone waves');
        expect(sendMock).not.toHaveBeenCalled();
        expect(screen.getByTestId('line-held')).toHaveTextContent('No one called Gone is here');
      });

      it('shows the note for a lone unknown word only once Send is pressed', () => {
        // A word nobody's name starts with, so the @ autocomplete stays shut
        // (with it open, Enter completes the name instead of sending).
        render(<CommandInput character="Alice" composerMode={pose} />);
        const textarea = screen.getByRole('textbox');
        fireEvent.change(textarea, { target: { value: '@Zed' } });
        expect(screen.queryByTestId('line-held')).not.toBeInTheDocument();
        fireEvent.keyDown(textarea, { key: 'Enter' });
        expect(sendMock).not.toHaveBeenCalled();
        expect(screen.getByTestId('line-held')).toHaveTextContent('No one called Zed is here');
        fireEvent.change(textarea, { target: { value: '@Zedd' } });
        expect(screen.queryByTestId('line-held')).not.toBeInTheDocument();
      });

      it('addresses someone here outside a scene through target names, keeping the name in the text', () => {
        render(<CommandInput character="Alice" composerMode={pose} />);
        sendLine('@Bob waves');
        expectScenelessPose('@Bob waves', { target_names: ['Bob'] });
      });

      it('addresses someone here in a scene through target names, keeping the name in the text', async () => {
        render(<CommandInput character="Alice" composerMode={pose} sceneId="5" personaId={9} />);
        sendLine('@bob waves');
        expect(submitPoseMock).toHaveBeenCalledWith(
          expect.objectContaining({ scene_id: 5, content: '@bob waves', target_names: ['bob'] })
        );
        expect(sendMock).not.toHaveBeenCalled();
        await poseLands();
      });

      // Regression for #5703. The pose carried "Ser", and the say and the table talk nobody.
      it.each([
        ['pose', 'pose', {}],
        ['say', 'say', {}],
        ['tt', 'pose', { place: 7 }],
      ])('addresses someone by a full name in %s mode', (command, action, extra) => {
        mockRoomCharacters = [{ name: 'Ser Aldric', thumbnail_url: null, dbref: '#503' }];
        const mode: ComposerMode = { command, targets: [], label: command };
        render(<CommandInput character="Alice" composerMode={mode} currentPlaceId={7} />);
        sendLine('@Ser Aldric nods.');
        expect(executeActionMock).toHaveBeenCalledWith('Alice', action, {
          text: '@Ser Aldric nods.',
          target_names: ['Ser Aldric'],
          client_request_id: expect.any(String),
          ...extra,
        });
      });

      it('never holds a say for naming someone elsewhere, and names nobody', () => {
        const say: ComposerMode = { command: 'say', targets: [], label: 'Say' };
        render(<CommandInput character="Alice" composerMode={say} />);
        sendLine('@Gone said you were late');
        expect(screen.queryByTestId('line-held')).not.toBeInTheDocument();
        expect(executeActionMock).toHaveBeenCalledWith('Alice', 'say', {
          text: '@Gone said you were late',
          client_request_id: expect.any(String),
        });
      });

      it('sends a picked and a typed spelling of one person as one target', async () => {
        const toBob: ComposerMode = { command: 'pose', targets: ['Bob'], label: 'Pose' };
        render(<CommandInput character="Alice" composerMode={toBob} sceneId="5" personaId={9} />);
        sendLine('@bob waves');
        expect(submitPoseMock).toHaveBeenCalledWith(
          expect.objectContaining({ target_names: ['Bob'] })
        );
        await poseLands();
      });

      it('never holds a page for naming someone elsewhere', () => {
        const toNyx: ComposerMode = { command: 'page', targets: ['Nyx'], label: 'Page Nyx' };
        render(<CommandInput character="Alice" composerMode={toNyx} />);
        sendLine('@Gone said you were late');
        expect(screen.queryByTestId('line-held')).not.toBeInTheDocument();
        expect(sendMock).toHaveBeenCalledWith('Alice', 'page Nyx=@Gone said you were late');
      });

      it('holds nobody as absent before the room is known', async () => {
        mockRoomKnown = false;
        render(<CommandInput character="Alice" composerMode={pose} sceneId="5" personaId={9} />);
        sendLine('@Nyx waves');
        expect(screen.queryByTestId('line-held')).not.toBeInTheDocument();
        expect(submitPoseMock).toHaveBeenCalledWith(
          expect.objectContaining({ content: '@Nyx waves', target_names: ['Nyx'] })
        );
        await poseLands();
      });

      it('lets someone here win over a command of the same name', () => {
        mockRoomCharacters = [{ name: 'Sheet', thumbnail_url: null, dbref: '#502' }];
        render(<CommandInput character="Alice" composerMode={pose} />);
        sendLine('@Sheet nods');
        expectScenelessPose('@Sheet nods', { target_names: ['Sheet'] });
      });

      it('poses @@ and ++ with one literal character', async () => {
        render(<CommandInput character="Alice" composerMode={pose} sceneId="5" personaId={9} />);
        sendLine('@@everyone gets a drink');
        expect(submitPoseMock).toHaveBeenLastCalledWith(
          expect.objectContaining({ content: '@everyone gets a drink' })
        );
        expect(submitPoseMock).toHaveBeenLastCalledWith(
          expect.not.objectContaining({ target_names: expect.anything() })
        );
        await poseLands();
      });

      it('sends @@ single behind a picked target, naming nobody else', () => {
        const toBob: ComposerMode = { command: 'pose', targets: ['Bob'], label: 'Pose' };
        render(<CommandInput character="Alice" composerMode={toBob} />);
        sendLine('@@everyone gets a drink');
        expectScenelessPose('@everyone gets a drink', { target_names: ['Bob'] });
      });

      it('reads the escapes before the pose action, so no doubled character reaches it', () => {
        render(<CommandInput character="Alice" composerMode={pose} />);
        sendLine('@@everyone gets a drink');
        expectScenelessPose('@everyone gets a drink');
        sendLine('++friend is a word');
        expectScenelessPose('+friend is a word');
        sendLine('+1 to that');
        expectScenelessPose('+1 to that');
      });
    });

    it('offers Commands in the selector for staff only', async () => {
      const user = userEvent.setup();
      const { unmount } = render(<CommandInput character="Alice" composerMode={pose} isStaff />);
      await user.click(screen.getByRole('button', { name: /pose/i }));
      expect(screen.getByRole('menuitem', { name: 'Commands' })).toBeInTheDocument();
      await user.keyboard('{Escape}');
      unmount();

      render(<CommandInput character="Alice" composerMode={pose} />);
      await user.click(screen.getByRole('button', { name: /pose/i }));
      expect(screen.queryByRole('menuitem', { name: 'Commands' })).not.toBeInTheDocument();
    });

    it('in Commands mode every line goes through sendConsole as typed, with the formatting hidden', () => {
      const commands: ComposerMode = { command: 'commands', targets: [], label: 'Commands' };
      render(<CommandInput character="Alice" composerMode={commands} isStaff />);
      expect(screen.queryByRole('button', { name: 'Bold' })).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: /^Console/ })).toBeInTheDocument();
      const textarea = screen.getByRole('textbox');
      expect(textarea).toHaveClass('font-mono');
      fireEvent.change(textarea, { target: { value: '@dig East = east;e, west;w' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expect(sendConsoleMock).toHaveBeenCalledWith('Alice', '@dig East = east;e, west;w');
      expect(sendMock).not.toHaveBeenCalled();
      expect(textarea).toHaveValue('');
    });

    it('picking a mode works before any mode was set', async () => {
      const user = userEvent.setup();
      const onModeChange = vi.fn();
      render(<CommandInput character="Alice" onModeChange={onModeChange} />);
      await user.click(screen.getByRole('button', { name: /pose/i }));
      await user.click(screen.getByRole('menuitem', { name: /say/i }));
      expect(onModeChange).toHaveBeenCalledWith({ command: 'say', targets: [], label: 'Say' });
    });

    // Regression for #6111: a pose sent after a whisper was addressed to its listener.
    it('drops the listener when a whisper is changed to a pose', async () => {
      const user = userEvent.setup();
      const onModeChange = vi.fn();
      const whisper: ComposerMode = {
        command: 'whisper',
        targets: ['Bob'],
        targetPersonaId: 501,
        label: 'Whisper to Bob',
      };
      render(<CommandInput character="Alice" composerMode={whisper} onModeChange={onModeChange} />);
      await user.click(screen.getByRole('button', { name: /whisper to bob/i }));
      await user.click(await screen.findByRole('menuitem', { name: 'Pose' }));
      expect(onModeChange).toHaveBeenCalledWith({
        command: 'pose',
        targets: [],
        targetPersonaId: undefined,
        label: 'Pose',
      });
    });
  });

  it('keeps drafts editable while entry is unconfirmed and blocks button and keyboard sends', () => {
    const { rerender } = render(
      <CommandInput character="Alice" ready={false} submitOnEnter={false} />
    );
    const textarea = screen.getByRole('textbox');
    expect(textarea).toBeEnabled();
    fireEvent.change(textarea, { target: { value: 'A draft while entering.' } });
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true });
    expect(sendMock).not.toHaveBeenCalled();
    expect(submitPoseMock).not.toHaveBeenCalled();
    expect(textarea).toHaveValue('A draft while entering.');

    rerender(<CommandInput character="Alice" ready submitOnEnter={false} />);
    expect(textarea).toHaveValue('A draft while entering.');
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));
    expectScenelessPose('A draft while entering.');
  });
  it('renders ghost text with mode label when composerMode is provided', () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    expect(screen.getByText('Pose in Room')).toBeInTheDocument();
  });

  it('renders ModeSelector dropdown', () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    expect(screen.getByRole('button', { name: /pose/i })).toBeInTheDocument();
  });

  it('sends prose as a pose when no composerMode is set', () => {
    render(<CommandInput character="Alice" />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'hello world' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expectScenelessPose('hello world');
  });

  it('sends prose as the composer mode when no explicit command typed', () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'stretches languidly' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expectScenelessPose('stretches languidly');
  });

  it('uses explicit command when one is typed', () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'say hello everyone' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).toHaveBeenCalledWith('Alice', 'say hello everyone');
  });

  it('sends a typed page verbatim instead of wrapping it into pose/say IC text (#3069)', () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'page Bob=meet me ooc for a sec' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).toHaveBeenCalledWith('Alice', 'page Bob=meet me ooc for a sec');
  });

  it.each(['pose', 'say'] as const)(
    'sends a typed ooc line verbatim in %s mode, never as IC speech (#4337)',
    (command) => {
      const mode: ComposerMode = { command, targets: [], label: `${command} in Room` };
      render(<CommandInput character="Alice" composerMode={mode} />);
      const textarea = screen.getByRole('textbox');

      fireEvent.change(textarea, { target: { value: 'ooc anyone up for a scene?' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });

      expect(sendMock).toHaveBeenCalledWith('Alice', 'ooc anyone up for a scene?');
      expect(executeActionMock).not.toHaveBeenCalled();
    }
  );

  it('whisper mode dispatches via executeAction with the persona id of the target and client_request_id (#3760)', () => {
    const mode: ComposerMode = {
      command: 'whisper',
      targets: ['Bob'],
      targetPersonaId: 501,
      label: 'Whisper to Bob',
    };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'secret message' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
    expect(executeActionMock).toHaveBeenCalledWith('Alice', 'whisper', {
      text: 'secret message',
      target_persona_id: 501,
      client_request_id: expect.any(String),
    });
  });

  // Regression for #5759: the person was looked up by the name the page shows.
  it('whispers to the face the mode names when two people here wear the same mask', () => {
    const anonymous = 'a man wearing a stag mask';
    mockRoomCharacters = [
      { name: anonymous, thumbnail_url: null, persona_id: 61 },
      { name: anonymous, thumbnail_url: null, persona_id: 62 },
    ];
    // The line he wrote names the mask itself, as the server's live lines do.
    const mode: ComposerMode = {
      command: 'whisper',
      targets: ['Stag Mask'],
      targetPersonaId: 62,
      label: 'Whisper to Stag Mask',
    };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'secret message' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(toastErrorMock).not.toHaveBeenCalled();
    expect(executeActionMock).toHaveBeenCalledWith('Alice', 'whisper', {
      text: 'secret message',
      target_persona_id: 62,
      client_request_id: expect.any(String),
    });
  });

  // Regression for #5759: the room list describes the mask, so its name was found nowhere here.
  it('poses to the face the mode names when that person wears a mask', () => {
    const anonymous = 'a man wearing a stag mask';
    mockRoomCharacters = [
      { name: anonymous, thumbnail_url: null, persona_id: 61 },
      { name: anonymous, thumbnail_url: null, persona_id: 62, in_scene: false },
    ];
    const answerTo = (targetPersonaId: number): ComposerMode => ({
      command: 'pose',
      targets: ['Stag Mask'],
      targetPersonaId,
      label: 'Pose to Stag Mask',
    });
    const { rerender } = render(<CommandInput character="Alice" composerMode={answerTo(61)} />);
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'bows' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    expectScenelessPose('bows', { target_names: ['Stag Mask'] });

    // The other one in the same mask has not joined the scene, and somebody else left the room.
    rerender(<CommandInput character="Alice" composerMode={answerTo(62)} />);
    expect(screen.getByText('Stag Mask has not joined the scene yet.')).toBeInTheDocument();
    rerender(<CommandInput character="Alice" composerMode={answerTo(63)} />);
    expect(screen.getByText(/^Stag Mask is across the room/)).toBeInTheDocument();
  });

  it('sends the picked targets by name with a pose', () => {
    // #3810 -- both targets must be physically in the room for the new
    // pre-emptive tag-reachability check to let this submit through; Carol
    // isn't in the default `mockRoomCharacters` roster, so she's added here.
    mockRoomCharacters = [
      { name: 'Bob', thumbnail_url: null, dbref: '#501' },
      { name: 'Carol', thumbnail_url: null, dbref: '#502' },
    ];
    const mode: ComposerMode = {
      command: 'pose',
      targets: ['Bob', 'Carol'],
      label: 'Pose to Bob, Carol',
    };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'waves hello' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expectScenelessPose('waves hello', { target_names: ['Bob', 'Carol'] });
  });

  it('appends @name to input when targetToAppend is set', () => {
    const onConsumed = vi.fn();
    const { rerender } = render(
      <CommandInput character="Alice" targetToAppend={null} onTargetConsumed={onConsumed} />
    );

    rerender(<CommandInput character="Alice" targetToAppend="Bob" onTargetConsumed={onConsumed} />);

    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
    expect(textarea.value).toBe('@Bob');
    expect(onConsumed).toHaveBeenCalled();
  });

  it('does not send when whisper mode has no target', () => {
    const mode: ComposerMode = {
      command: 'whisper',
      targets: [],
      label: 'Whisper',
    };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'secret message' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
  });

  it('does not submit empty text', () => {
    render(<CommandInput character="Alice" />);
    const textarea = screen.getByRole('textbox');

    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
  });

  it("hands the attach list the line's first target, by the persona the room names (#5381)", () => {
    mockRoomCharacters = [
      { name: 'Bob', thumbnail_url: null, dbref: '#501', persona_id: 31 },
      { name: 'Vayne', thumbnail_url: null, dbref: '#700' },
    ];
    const attach = (targets: string[], targetPersonaId?: number) => {
      const { unmount } = render(
        <CommandInput
          character="Alice"
          composerMode={{ command: 'pose', targets, targetPersonaId, label: 'Pose' }}
          sceneId="1"
          onActionAttach={vi.fn()}
          onActionDetach={vi.fn()}
          onSubmitAction={vi.fn()}
        />
      );
      const handed = screen.getByTestId('action-attachment').getAttribute('data-target');
      unmount();
      return handed;
    };

    expect(attach(['Bob', 'Vayne'], 31)).toBe('Bob:31');
    // Nobody addressed, or someone whose persona the room's state does not name.
    expect(attach([])).toBe('');
    expect(attach(['Vayne'])).toBe('');
  });

  it('calls onSubmitAction with attached action when submitting', () => {
    const onSubmitAction = vi.fn();
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };
    const action = {
      actionKey: 'intimidate',
      name: 'Intimidate',
      requiresTarget: true,
      target: 'Bob',
    };

    render(
      <CommandInput
        character="Alice"
        composerMode={mode}
        sceneId="1"
        actionAttachment={action}
        onActionAttach={vi.fn()}
        onActionDetach={vi.fn()}
        onSubmitAction={onSubmitAction}
      />
    );

    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'glares menacingly' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expectScenelessPose('glares menacingly');
    // The action goes out once the pose is acknowledged, named by the pose's request id, with
    // the Context of its roll (#5381): nothing was chosen.
    expect(onSubmitAction).not.toHaveBeenCalled();
    act(() => {
      emitActionResult({
        success: true,
        message: null,
        data: null,
        client_request_id: lastDispatchedRequestId(),
      });
    });
    expect(onSubmitAction).toHaveBeenCalledWith(action, lastDispatchedRequestId(), {});
  });

  it('does not call onSubmitAction when no action is attached', () => {
    const onSubmitAction = vi.fn();
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };

    render(
      <CommandInput
        character="Alice"
        composerMode={mode}
        sceneId="1"
        actionAttachment={null}
        onActionAttach={vi.fn()}
        onActionDetach={vi.fn()}
        onSubmitAction={onSubmitAction}
      />
    );

    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'waves hello' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(executeActionMock).toHaveBeenCalled();
    expect(onSubmitAction).not.toHaveBeenCalled();
  });

  it('renders action attachment slot when sceneId is provided', () => {
    render(<CommandInput character="Alice" sceneId="1" />);
    expect(screen.getByTestId('action-attachment')).toBeInTheDocument();
  });

  it('renders the locked mode label with no dropdown trigger when locked (#2165)', () => {
    const mode: ComposerMode = {
      command: 'whisper',
      targets: ['Alise'],
      label: 'Whisper to Alise',
      locked: true,
    };
    render(<CommandInput character="Alice" composerMode={mode} />);

    expect(screen.getByTitle('Locked to this tab')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /whisper/i })).not.toBeInTheDocument();
  });

  it('pose with detachments uses REST submitPose and skips WebSocket send', async () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };
    render(
      <CommandInput
        character="Alice"
        composerMode={mode}
        sceneId="1"
        personaId={42}
        pendingActionIds={[10, 11]}
        detachedActionIds={[11]}
        onPoseSubmitted={vi.fn()}
      />
    );
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'lunges forward' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 42,
      scene_id: 1,
      content: 'lunges forward',
      client_request_id: expect.any(String),
      action_link_ids: [10],
    });
    await poseLands();
  });

  it('pose without detachments still uses REST submitPose (scene poses always take REST)', async () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };
    render(
      <CommandInput
        character="Alice"
        composerMode={mode}
        sceneId="1"
        personaId={42}
        pendingActionIds={[10]}
        detachedActionIds={[]}
      />
    );
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'stands ready' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 42,
      scene_id: 1,
      content: 'stands ready',
      client_request_id: expect.any(String),
    });
    await poseLands();
  });

  it('plain pose (no composerMode) with sceneId/personaId uses REST submitPose', async () => {
    render(<CommandInput character="Alice" sceneId="5" personaId={9} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'looks around' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 5,
      content: 'looks around',
      client_request_id: expect.any(String),
    });
    await poseLands();
  });

  it('pose with no sceneId goes as the pose action with a request id', () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };
    render(<CommandInput character="Alice" composerMode={mode} personaId={9} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'waves' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expectScenelessPose('waves');
    expect(sendMock).not.toHaveBeenCalled();
    expect(submitPoseMock).not.toHaveBeenCalled();
  });

  // Regression for #5482: a pose outside a scene was sent raw and the draft cleared at once.
  it('a pose outside a scene keeps its text until the server answers, then clears it', () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'waves' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(textarea.value).toBe('waves');
    act(() => {
      emitActionResult({
        success: true,
        message: null,
        data: null,
        client_request_id: lastDispatchedRequestId(),
      });
    });
    expect(textarea.value).toBe('');
  });

  it('a pose outside a scene that the server refuses keeps its text and says why', () => {
    const mode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'waves' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    act(() => {
      emitActionResult({
        success: false,
        message: 'You cannot pose right now.',
        data: null,
        client_request_id: lastDispatchedRequestId(),
      });
    });

    expect(toastErrorMock).toHaveBeenCalledWith('You cannot pose right now.');
    expect(textarea.value).toBe('waves');
  });

  it('whisper composer mode with sceneId still dispatches via executeAction, never REST submitPose (#3760)', () => {
    const mode: ComposerMode = {
      command: 'whisper',
      targets: ['Bob'],
      targetPersonaId: 501,
      label: 'Whisper to Bob',
    };
    render(<CommandInput character="Alice" composerMode={mode} sceneId="5" personaId={9} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'secret message' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
    expect(submitPoseMock).not.toHaveBeenCalled();
    expect(executeActionMock).toHaveBeenCalledWith('Alice', 'whisper', {
      text: 'secret message',
      target_persona_id: 501,
      client_request_id: expect.any(String),
    });
  });

  it('directed pose composer mode sends target_names on the REST path (#2156)', async () => {
    const mode: ComposerMode = { command: 'pose', targets: ['Bob'], label: 'Pose to Bob' };
    render(<CommandInput character="Alice" composerMode={mode} sceneId="5" personaId={9} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'confronts' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 5,
      content: 'confronts',
      client_request_id: expect.any(String),
      target_names: ['Bob'],
    });
    await poseLands();
  });

  // Regression for #3771: the pose carried the casts, and their "Attaching" chips stayed,
  // so each later cast added to the pile.
  it('drops the Attaching chips once a pose carries their actions', async () => {
    let linked = false;
    fetchPendingActionsMock.mockImplementation(() =>
      Promise.resolve(
        linked ? [] : [{ id: 10, content: 'Briar Snare', mode: 'action', timestamp: '' }]
      )
    );
    submitPoseMock.mockImplementation(() => {
      linked = true;
      return Promise.resolve();
    });
    render(
      <>
        <PendingActionAttachments
          sceneId="5"
          personaId={9}
          detachedIds={[]}
          onDetach={vi.fn()}
          onUndoDetach={vi.fn()}
        />
        <CommandInput character="Alice" sceneId="5" personaId={9} pendingActionIds={[10]} />
      </>
    );
    expect(await screen.findByText('Attaching: Briar Snare')).toBeInTheDocument();

    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'the briars close' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    await poseLands();

    await waitFor(() =>
      expect(screen.queryByText('Attaching: Briar Snare')).not.toBeInTheDocument()
    );
  });

  it('keeps the draft and surfaces an error toast when submitPose rejects (#2156)', async () => {
    submitPoseMock.mockImplementation(() => Promise.reject(new Error('Not co-located.')));
    const onPoseSubmitted = vi.fn();
    render(
      <CommandInput character="Alice" sceneId="5" personaId={9} onPoseSubmitted={onPoseSubmitted} />
    );
    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'looks around' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalled();
    await waitFor(() => expect(toastErrorMock).toHaveBeenCalledWith('Not co-located.'));

    // The draft survives the rejection — never silently eaten.
    expect(textarea.value).toBe('looks around');
    expect(onPoseSubmitted).not.toHaveBeenCalled();
  });

  // ---------------------------------------------------------------------------
  // #3760 Task 16 fix — the REST submit-pose path (the "canonical route for
  // scene poses" per queries.ts) previously never sent `client_request_id`
  // at all, so every ordinary in-scene pose 400'd against the backend's
  // required field. These mirror the WS say/whisper/tt ack-gating tests
  // above, adapted for the promise-based REST flow.
  // ---------------------------------------------------------------------------

  it('a REST pose retry of unmodified content reuses the same client_request_id (#3760 fix)', async () => {
    seedDraft(
      {
        status: 'rejected',
        rejectionReason: 'Not co-located.',
        clientRequestId: 'req-pose-rejected',
        content: 'looks around',
      },
      'pose-retry-scope',
      9
    );

    render(
      <CommandInput character="Alice" sceneId="5" personaId={9} draftScope="pose-retry-scope" />
    );
    // The textarea is enabled for a `rejected` draft — the ordinary Send
    // button, not a Task-11-specific Retry affordance.
    fireEvent.click(screen.getByRole('button', { name: 'Send' }));

    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 5,
      content: 'looks around',
      client_request_id: 'req-pose-rejected',
    });
    await poseLands();
  });

  it('does not clear a newer edit made after a REST pose request was sent but before the response arrives', async () => {
    let resolveSubmit: (value: unknown) => void = () => {};
    submitPoseMock.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveSubmit = resolve;
        })
    );
    const onPoseSubmitted = vi.fn();
    render(
      <CommandInput character="Alice" sceneId="5" personaId={9} onPoseSubmitted={onPoseSubmitted} />
    );
    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'looks around' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.objectContaining({ content: 'looks around' })
    );

    // A newer, unsent edit happens while the original request is still in
    // flight — it must survive the eventual ack for the OLDER content.
    fireEvent.change(textarea, { target: { value: 'looks around, then frowns' } });

    resolveSubmit({ id: 1 });
    await waitFor(() => expect(onPoseSubmitted).toHaveBeenCalled());

    expect(textarea.value).toBe('looks around, then frowns');
  });

  // ---------------------------------------------------------------------------
  // Entrance technique attachment (#2183)
  // ---------------------------------------------------------------------------

  // #3867 — the entrance is a state the room reports, never a toggle.
  it('shows no entrance state and no technique attachment once the viewer has entered', () => {
    mockScene = { id: 1, viewer_entered: true };
    render(<CommandInput character="Alice" sceneId="1" personaId={9} />);
    expect(screen.queryByTestId('entrance-state')).toBeNull();
    expect(screen.queryByTestId('entrance-technique-attachment')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Make an entrance' })).toBeNull();
  });

  it('shows the entrance state with the technique attachment before the first pose', () => {
    mockScene = { id: 1, viewer_entered: false };
    render(<CommandInput character="Alice" sceneId="1" personaId={9} />);
    expect(screen.getByTestId('entrance-state')).toHaveTextContent('Entrance');
    expect(screen.getByTestId('entrance-technique-attachment')).toBeInTheDocument();
  });

  it('sends the first pose as the entrance', async () => {
    mockScene = { id: 1, viewer_entered: false };
    render(<CommandInput character="Alice" sceneId="1" personaId={9} />);
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'steps in from the rain.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(submitPoseMock).toHaveBeenCalledWith(expect.objectContaining({ pose_kind: 'entry' }));
    await poseLands();
  });

  it('submitting an entrance pose with an attached technique dispatches createActionRequest with the submitPose response id (#2183)', async () => {
    submitPoseMock.mockImplementation(() => Promise.resolve({ id: 123 }));

    mockScene = { id: 1, viewer_entered: false };
    render(<CommandInput character="Alice" sceneId="1" personaId={9} />);

    fireEvent.click(screen.getByTestId('attach-entrance-technique'));

    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'strides in dramatically' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 1,
      content: 'strides in dramatically',
      client_request_id: expect.any(String),
      pose_kind: 'entry',
    });

    await waitFor(() => expect(createActionRequestMock).toHaveBeenCalled());
    expect(createActionRequestMock).toHaveBeenCalledWith('1', {
      action_key: 'entrance',
      initiator_persona: 9,
      technique_id: 7,
      target_persona_id: 3,
      entry_interaction_id: 123,
    });
  });

  it('plain entrance (no technique attached) sends no action request — regression', async () => {
    submitPoseMock.mockImplementation(() => Promise.resolve({ id: 456 }));

    mockScene = { id: 1, viewer_entered: false };
    render(<CommandInput character="Alice" sceneId="1" personaId={9} />);

    // No technique attached this time.

    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'simply walks in' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 1,
      content: 'simply walks in',
      client_request_id: expect.any(String),
      pose_kind: 'entry',
    });

    await waitFor(() => expect(submitPoseMock).toHaveBeenCalled());
    expect(createActionRequestMock).not.toHaveBeenCalled();
  });

  // ---------------------------------------------------------------------------
  // Speaking-as identity chip (#2166)
  // ---------------------------------------------------------------------------

  it('renders the speaking-as chip with name and avatar when provided', () => {
    render(
      <CommandInput
        character="Alice"
        speakingAs={{ name: 'Alice', thumbnailUrl: 'https://example.com/alice.png' }}
      />
    );

    const chip = screen.getByTestId('speaking-as-chip');
    expect(chip).toHaveTextContent('Alice');
    const img = chip.querySelector('img');
    expect(img).toHaveAttribute('src', 'https://example.com/alice.png');
  });

  it('renders the speaking-as chip with initial-letter avatar when thumbnailUrl is null', () => {
    render(<CommandInput character="Alice" speakingAs={{ name: 'Bianca', thumbnailUrl: null }} />);

    const chip = screen.getByTestId('speaking-as-chip');
    expect(chip).toHaveTextContent('Bianca');
    expect(chip.querySelector('img')).toBeNull();
  });

  it('does not render the speaking-as chip when the prop is omitted (legacy callers)', () => {
    render(<CommandInput character="Alice" />);
    expect(screen.queryByTestId('speaking-as-chip')).toBeNull();
  });

  it('a plain (non-entrance) pose sends no action request — byte-identical regression', async () => {
    submitPoseMock.mockImplementation(() => Promise.resolve({ id: 789 }));

    render(<CommandInput character="Alice" sceneId="1" personaId={9} />);

    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'looks around calmly' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 1,
      content: 'looks around calmly',
      client_request_id: expect.any(String),
    });

    await waitFor(() => expect(submitPoseMock).toHaveBeenCalled());
    expect(createActionRequestMock).not.toHaveBeenCalled();
  });

  // ---------------------------------------------------------------------------
  // say/whisper via executeAction, ack-gated clearing (#3760 Task 10)
  // ---------------------------------------------------------------------------

  it('sends say via executeAction with a registry key and client_request_id, not raw text', () => {
    const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'hello' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
    expect(executeActionMock).toHaveBeenCalledWith('Alice', 'say', {
      text: 'hello',
      client_request_id: expect.any(String),
    });
  });

  // Regression for #5995. A line without a structured answer emptied the box unsent.
  it.each<[string, ComposerMode, string, typeof sendMock]>([
    ['an emit', { command: 'emit', targets: [], label: 'Emit' }, 'Rain falls.', sendMock],
    ['a typed command', { command: 'say', targets: [], label: 'Say' }, '/look', sendMock],
    [
      'a staff command',
      { command: 'commands', targets: [], label: 'Commands' },
      '@dig East',
      sendConsoleMock,
    ],
  ])('keeps %s that could not be sent, and sends it on the next try', (_what, mode, text, sent) => {
    sent.mockClear();
    sent.mockReturnValueOnce(false);
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: text } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(textarea).toBeEnabled();
    expect(textarea).toHaveValue(text);

    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(sent).toHaveBeenCalledTimes(2);
    expect(textarea).toHaveValue('');
  });

  it('keeps a line that could not be sent, and lets the player go on typing', () => {
    // Regression for #5995. With no connection the box stayed locked with the text in it.
    executeActionMock.mockReturnValueOnce(false);
    const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'hello' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(textarea).toBeEnabled();
    expect(textarea).toHaveValue('hello');
    expect(screen.getByTestId('send-rejected-banner')).toHaveTextContent(
      'Not sent. You must enter or return to the world first.'
    );

    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(executeActionMock).toHaveBeenCalledTimes(2);
    expect(textarea).toHaveAttribute('readonly');
  });

  // Regression for #6110.
  it('names table talk in words when it is picked from the list', async () => {
    const onModeChange = vi.fn();
    render(
      <CommandInput
        character="Alice"
        composerMode={{ command: 'pose', targets: [], label: 'Pose' }}
        onModeChange={onModeChange}
        isAtPlace
        currentPlaceId={7}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: /Pose/ }));
    await userEvent.click(await screen.findByText('Tabletalk'));
    expect(onModeChange).toHaveBeenCalledWith(expect.objectContaining({ label: 'Tabletalk' }));
  });

  it('tt (tabletalk) dispatches via executeAction with a place kwarg and client_request_id when currentPlaceId is known (#3760 fix)', () => {
    const mode: ComposerMode = { command: 'tt', targets: [], label: 'Tabletalk' };
    render(<CommandInput character="Alice" composerMode={mode} currentPlaceId={7} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'leans in' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
    expect(executeActionMock).toHaveBeenCalledWith('Alice', 'pose', {
      text: 'leans in',
      place: 7,
      client_request_id: expect.any(String),
    });
  });

  // Regression for #5482: table talk with no place was sent raw and the draft cleared at once.
  it('tt with no known place sends nothing and keeps the text', () => {
    // Not currently at a place, or the places query hasn't resolved yet —
    // never risk a room-wide broadcast for what the player intends as a
    // table-scoped tabletalk line.
    const mode: ComposerMode = { command: 'tt', targets: [], label: 'Tabletalk' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'leans in' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(executeActionMock).not.toHaveBeenCalled();
    expect(sendMock).not.toHaveBeenCalled();
    expect(toastErrorMock).toHaveBeenCalledWith('You are not at a table. Take a seat first.');
    expect((textarea as HTMLTextAreaElement).value).toBe('leans in');
  });

  // Regression for #5482: a whisper to a name the room does not hold was sent raw and cleared.
  it('whisper to a target the room does not hold sends nothing and keeps the text', () => {
    const mode: ComposerMode = {
      command: 'whisper',
      targets: ['Nobody'],
      targetPersonaId: 777,
      label: 'Whisper to Nobody',
    };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox');

    fireEvent.change(textarea, { target: { value: 'secret message' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(executeActionMock).not.toHaveBeenCalled();
    expect(sendMock).not.toHaveBeenCalled();
    expect(toastErrorMock).toHaveBeenCalledWith('That person is not here to hear a whisper.');
    expect((textarea as HTMLTextAreaElement).value).toBe('secret message');
  });

  it('keeps the draft until the ACTION_RESULT ack arrives, then clears it (ack-gated clearing)', () => {
    const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'hello there' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(executeActionMock).toHaveBeenCalled();
    // Unlike the old unconditional clear-on-submit, the text survives until
    // the server confirms the send.
    expect(textarea.value).toBe('hello there');

    act(() => {
      emitActionResult({
        success: true,
        message: null,
        data: null,
        client_request_id: lastDispatchedRequestId(),
      });
    });

    expect(textarea.value).toBe('');
  });

  it('ignores an ACTION_RESULT for a different dispatch, then resolves on the matching one (#3781)', () => {
    const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'hello there' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    // A concurrent, unrelated action's result (e.g. an inventory action fired
    // from another panel) must not be mistaken for this send's ack, even
    // though it arrives first on the same bus.
    act(() => {
      emitActionResult({
        success: true,
        message: null,
        data: null,
        client_request_id: 'unrelated-dispatch',
      });
    });
    expect(textarea.value).toBe('hello there');

    act(() => {
      emitActionResult({
        success: true,
        message: null,
        data: null,
        client_request_id: lastDispatchedRequestId(),
      });
    });
    expect(textarea.value).toBe('');
  });

  it('keeps the draft and surfaces an error toast when the ACTION_RESULT reports failure', () => {
    const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    render(<CommandInput character="Alice" composerMode={mode} />);
    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'hello there' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    act(() => {
      emitActionResult({
        success: false,
        message: 'You have been muted.',
        data: null,
        client_request_id: lastDispatchedRequestId(),
      });
    });

    expect(toastErrorMock).toHaveBeenCalledWith('You have been muted.');
    // The rejected content is preserved so the player can revise and resend.
    expect(textarea.value).toBe('hello there');
  });

  // ---------------------------------------------------------------------------
  // Composer delivery states: pending/rejected/unknown/stranded/storage-unavailable
  // (#3760 Task 11)
  // ---------------------------------------------------------------------------

  /**
   * Seeds the v2 useDraftStore sessionStorage row a fresh `CommandInput`
   * mount (character="Alice", no personaId/draftScope props unless
   * overridden) will hydrate from — the only way to reach the `unknown`
   * status and the stranded-draft-on-mount path from outside the component,
   * since nothing in this task wires a live trigger for either (Task 12's
   * reconnect reconciliation owns that). `personaId` defaults to 0 (matching
   * every pre-#3760-Task-16 call site, none of which pass a `personaId` prop
   * to `CommandInput`); the REST-pose tests (#3760 Task 16) pass the same
   * `personaId` they render `CommandInput` with, since that value is part of
   * the draft storage key.
   */
  function seedDraft(
    overrides: Partial<Draft>,
    conversationKey = 'character:Alice',
    personaId = 0
  ) {
    const key = draftStorageKey({ accountId: 0, personaId, conversationKey });
    const draft: Draft = {
      content: 'leans against the doorframe',
      languageId: null,
      recipients: [],
      replyTo: null,
      companion: false,
      attachment: null,
      clientRequestId: 'req-1',
      status: 'clean',
      rejectionReason: null,
      mode: null,
      ...overrides,
    };
    sessionStorage.setItem(key, JSON.stringify(draft));
  }

  describe('composer delivery states (#3760 Task 11)', () => {
    it('shows the pending "Sending…" indicator and disables the textarea while a live send is in flight', () => {
      const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
      render(<CommandInput character="Alice" composerMode={mode} />);
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

      fireEvent.change(textarea, { target: { value: 'hello' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });

      expect(screen.getByText('Sending…')).toBeInTheDocument();
      expect(textarea).toHaveAttribute('readonly');
      // A genuine live send is not a stranded draft.
      expect(screen.queryByText(/Unsent draft from/)).not.toBeInTheDocument();
    });

    it('re-enables the textarea once the pending send resolves', () => {
      const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
      render(<CommandInput character="Alice" composerMode={mode} />);
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

      fireEvent.change(textarea, { target: { value: 'hello' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      expect(textarea).toHaveAttribute('readonly');

      act(() => {
        emitActionResult({
          success: true,
          message: null,
          data: null,
          client_request_id: lastDispatchedRequestId(),
        });
      });

      expect(textarea).not.toHaveAttribute('readonly');
      expect(screen.queryByText('Sending…')).not.toBeInTheDocument();
    });

    it('shows the typed rejection reason inline and keeps the textarea editable', () => {
      const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
      render(<CommandInput character="Alice" composerMode={mode} />);
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

      fireEvent.change(textarea, { target: { value: 'hello there' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });

      act(() => {
        emitActionResult({
          success: false,
          message: 'You have been muted.',
          data: null,
          client_request_id: lastDispatchedRequestId(),
        });
      });

      expect(screen.getByText(/You have been muted\./)).toBeInTheDocument();
      expect(textarea).toBeEnabled();
    });

    // #3760 Task 11 review fix — "Check status"/Retry (the live-unknown
    // banner, demo Screen 3b) and the stranded banner (demo Screen 4) are
    // ALTERNATIVES that never render together (see `composerBanner` in
    // CommandInput.tsx). A draft hydrated from storage as `unknown` is BY
    // DEFINITION stranded (nothing dispatched this session can match its
    // `clientRequestId`), so it always resolves to the stranded banner here —
    // there is currently no way to reach the live-unknown banner from
    // CommandInput's own props/events, since nothing in this task (or yet in
    // the codebase) calls `markUnknown()` while a send is still genuinely in
    // flight in the SAME tab; that trigger is Task 12's reconnect
    // reconciliation. The "Check status"/Retry code path is intentionally
    // implemented ahead of that wiring (per the plan's task split) and is
    // exercised at the `useDraftStore` unit level (`markUnknown` tests) —
    // Task 12 should add its own CommandInput-level coverage once it can
    // actually reach this banner.
    it('a hydrated unknown-status draft resolves to the stranded banner, not the live Check status/Retry pair', () => {
      seedDraft({ status: 'unknown', clientRequestId: 'req-unknown' });

      render(<CommandInput character="Alice" />);

      expect(screen.getByText(/Unsent draft from/)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Discard' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Check status' })).not.toBeInTheDocument();
    });

    it('shows the stranded-draft banner for a pending draft hydrated from storage with no live send in flight', () => {
      const mode: ComposerMode = { command: 'pose', targets: [], label: 'The Gilded Hart' };
      seedDraft({ status: 'pending', clientRequestId: 'req-stranded' });

      render(<CommandInput character="Alice" composerMode={mode} />);

      expect(screen.getByText(/Unsent draft from The Gilded Hart/)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Discard' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
      // Mutually exclusive with every other banner (#3760 Task 11 review fix).
      expect(screen.queryByText('Sending…')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Check status' })).not.toBeInTheDocument();
    });

    // #3760 demo-fidelity review — the default room-pose state (no
    // composerMode label set, the state demo Screen 1 itself shows) must
    // never leak the raw `draftScope` cache key into this banner's copy.
    it('falls back to roomName, never the raw draftScope cache key, when no composerMode label is set', () => {
      seedDraft(
        { status: 'pending', clientRequestId: 'req-stranded' },
        'account:1:Alice:room:2',
        0
      );

      render(
        <CommandInput
          character="Alice"
          draftScope="account:1:Alice:room:2"
          roomName="The Gilded Hart"
        />
      );

      expect(screen.getByText(/Unsent draft from The Gilded Hart/)).toBeInTheDocument();
      expect(screen.queryByText(/account:1:Alice:room:2/)).not.toBeInTheDocument();
    });

    it('Discard on the stranded banner clears the draft and dismisses the banner', () => {
      const mode: ComposerMode = { command: 'pose', targets: [], label: 'The Gilded Hart' };
      seedDraft({ status: 'pending', clientRequestId: 'req-stranded' });

      render(<CommandInput character="Alice" composerMode={mode} />);
      fireEvent.click(screen.getByRole('button', { name: 'Discard' }));

      expect(screen.queryByText(/Unsent draft from/)).not.toBeInTheDocument();
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
      expect(textarea.value).toBe('');
    });

    // -------------------------------------------------------------------------
    // Critical fix (#3760 Task 11 review): an unmodified retry/resend of an
    // already-composed whisper must redispatch AS A WHISPER, never as
    // whatever mode the composer currently shows — see `resolvedSpeechMode`'s
    // doc comment in CommandInput.tsx and `beginSend`'s in useDraftStore.ts.
    // -------------------------------------------------------------------------

    it('"Resume & retry" redispatches under the ORIGINALLY stored whisper mode even though the live composerMode has since changed to pose', () => {
      // Bob is in the `@/store/hooks` mock's roomCharacters (persona 501) — see the top of
      // this file.
      seedDraft(
        {
          status: 'pending',
          clientRequestId: 'req-whisper-stranded',
          content: 'secret message',
          mode: { command: 'whisper', targets: ['Bob'], targetPersonaId: 501 },
        },
        'test-scope'
      );
      // The LIVE composer mode is now 'pose' — e.g. the tab reopened on the
      // room feed, or the player switched modes without touching the text.
      const liveMode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };

      render(<CommandInput character="Alice" composerMode={liveMode} draftScope="test-scope" />);
      fireEvent.click(screen.getByRole('button', { name: 'Retry' }));

      expect(executeActionMock).toHaveBeenCalledWith('Alice', 'whisper', {
        text: 'secret message',
        target_persona_id: 501,
        client_request_id: 'req-whisper-stranded',
      });
      expect(sendMock).not.toHaveBeenCalled();
      expect(submitPoseMock).not.toHaveBeenCalled();
    });

    it('an ordinary Send on an untouched rejected whisper draft redispatches as whisper, not the live pose mode (the Send-button leak)', () => {
      seedDraft(
        {
          status: 'rejected',
          rejectionReason: 'Bob stepped away.',
          clientRequestId: 'req-whisper-rejected',
          content: 'secret message',
          mode: { command: 'whisper', targets: ['Bob'], targetPersonaId: 501 },
        },
        'test-scope'
      );
      const liveMode: ComposerMode = { command: 'pose', targets: [], label: 'Pose' };

      render(<CommandInput character="Alice" composerMode={liveMode} draftScope="test-scope" />);
      // The textarea is enabled for a `rejected` draft — this is the ordinary
      // Send button, not a Task-11-specific Retry affordance.
      fireEvent.click(screen.getByRole('button', { name: 'Send' }));

      expect(executeActionMock).toHaveBeenCalledWith('Alice', 'whisper', {
        text: 'secret message',
        target_persona_id: 501,
        client_request_id: 'req-whisper-rejected',
      });
      expect(sendMock).not.toHaveBeenCalled();
      expect(submitPoseMock).not.toHaveBeenCalled();
    });

    it('a stranded whisper whose target has left is refused and its text kept (#5482)', () => {
      // Bob (persona 501) is the only face in this file's `@/store/hooks` mock.
      seedDraft(
        {
          status: 'pending',
          clientRequestId: 'req-legacy-fallback',
          content: 'a secret for someone gone',
          mode: { command: 'whisper', targets: ['Departed'], targetPersonaId: 777 },
        },
        'test-scope'
      );

      render(<CommandInput character="Alice" draftScope="test-scope" />);
      expect(screen.getByText(/Unsent draft from/)).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: 'Retry' }));

      expect(sendMock).not.toHaveBeenCalled();
      expect(executeActionMock).not.toHaveBeenCalled();
      expect(toastErrorMock).toHaveBeenCalledWith('That person is not here to hear a whisper.');
      // The words stay, so the player can discard them or send them another way.
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
      expect(textarea.value).toBe('a secret for someone gone');
    });

    it('an edited whisper that was refused is a new attempt, and still a whisper (#6054)', () => {
      seedDraft(
        {
          status: 'rejected',
          rejectionReason: 'Bob stepped away.',
          clientRequestId: 'req-whisper-rejected',
          content: 'secret message',
          mode: { command: 'whisper', targets: ['Bob'], targetPersonaId: 501 },
        },
        'test-scope'
      );
      const liveMode: ComposerMode = { command: 'say', targets: [], label: 'Say' };

      render(<CommandInput character="Alice" composerMode={liveMode} draftScope="test-scope" />);
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
      // Only picking another mode for the text takes the whisper off it, never the page's mode.
      fireEvent.change(textarea, { target: { value: 'secret message, revised' } });
      fireEvent.click(screen.getByRole('button', { name: 'Send' }));

      expect(executeActionMock).toHaveBeenCalledWith('Alice', 'whisper', {
        text: 'secret message, revised',
        target_persona_id: 501,
        client_request_id: expect.any(String),
      });
      const sent = executeActionMock.mock.calls[0][2] as { client_request_id: string };
      expect(sent.client_request_id).not.toBe('req-whisper-rejected');
    });

    it('shows the storage-unavailable notice when sessionStorage writes fail', () => {
      const setItemSpy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
        throw new DOMException('QuotaExceededError');
      });
      try {
        render(<CommandInput character="Alice" />);
        const textarea = screen.getByRole('textbox');
        fireEvent.change(textarea, { target: { value: 'a private-browsing draft' } });

        expect(screen.getByText('This draft will be lost on reload.')).toBeInTheDocument();
      } finally {
        setItemSpy.mockRestore();
      }
    });

    it('does not show the storage-unavailable notice when sessionStorage writes succeed', () => {
      render(<CommandInput character="Alice" />);
      const textarea = screen.getByRole('textbox');
      fireEvent.change(textarea, { target: { value: 'an ordinary draft' } });

      expect(screen.queryByText('This draft will be lost on reload.')).not.toBeInTheDocument();
    });

    // #3760 Task 12 — a reconnect mid-send is the first place `markUnknown()`
    // gets called in production (see the long comment above the effect in
    // CommandInput.tsx, and the "hydrated unknown-status draft" test above,
    // which documents why this exact scenario was previously unreachable).
    // `ready` flipping false then true again (never the initial mount) is
    // what `useGameSocket`'s reconnect-open handler (#3760 Task 12) produces
    // once it has reauthorized and reconciled every stored draft.
    describe('reconnect mid-send (#3760 Task 12)', () => {
      it('marks a live in-flight send unknown on reconnect and auto-resolves it via the lookup endpoint once it landed', async () => {
        const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
        fetchPoseSubmissionMock.mockResolvedValueOnce({ interaction_id: 7, replayed: false });

        const { rerender } = render(<CommandInput character="Alice" composerMode={mode} ready />);
        const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

        fireEvent.change(textarea, { target: { value: 'hello' } });
        fireEvent.keyDown(textarea, { key: 'Enter' });
        expect(screen.getByText('Sending…')).toBeInTheDocument();
        expect(fetchPoseSubmissionMock).not.toHaveBeenCalled();

        // The connection drops (ready -> false) and later reconnects
        // (useGameSocket's open handler flips ready back to true only after
        // it has reauthorized and reconciled every stored draft).
        rerender(<CommandInput character="Alice" composerMode={mode} ready={false} />);
        rerender(<CommandInput character="Alice" composerMode={mode} ready />);

        // The automatic lookup this reconnect triggers found the record: the
        // send had landed, so it resolves exactly like an ordinary ack —
        // never left showing "Sending…" forever for a reply that can no
        // longer arrive on the new connection.
        await waitFor(() => expect(fetchPoseSubmissionMock).toHaveBeenCalledTimes(1));
        expect(fetchPoseSubmissionMock).toHaveBeenCalledWith(expect.any(String));
        await waitFor(() => expect(screen.queryByText('Sending…')).not.toBeInTheDocument());
        expect(screen.queryByText(/Unsent draft from/)).not.toBeInTheDocument();
        expect(textarea.value).toBe('');
      });

      it('leaves the draft resolvable via the live-unknown banner when the reconnect lookup finds no record', async () => {
        const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
        fetchPoseSubmissionMock.mockResolvedValueOnce(null);

        const { rerender } = render(<CommandInput character="Alice" composerMode={mode} ready />);
        const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

        fireEvent.change(textarea, { target: { value: 'hello' } });
        fireEvent.keyDown(textarea, { key: 'Enter' });
        expect(screen.getByText('Sending…')).toBeInTheDocument();

        rerender(<CommandInput character="Alice" composerMode={mode} ready={false} />);
        rerender(<CommandInput character="Alice" composerMode={mode} ready />);

        await waitFor(() => expect(fetchPoseSubmissionMock).toHaveBeenCalledTimes(1));
        // No record found: the send's fate is genuinely unresolved. The text
        // is never lost — still editable/resendable, not silently dropped.
        expect(textarea.value).toBe('hello');
        expect(screen.queryByText('Sending…')).not.toBeInTheDocument();
      });

      // Demo-fidelity review Finding 1 (#3760) — the reconnect effect used to
      // null `pendingSpeechRef.current` BEFORE calling `markUnknown()`, so the
      // very next render's `isStrandedDraft` check saw a null ref against a
      // non-clean `draft.status` and read this as a reopened-tab stranded
      // draft (Screen 4: Discard/"Resume & retry"), never the live-unknown
      // banner (Screen 3b: Check status/Retry) the demo actually specifies for
      // a reconnect-driven transition. This drives the REAL flow (a real send
      // through `pendingSpeechRef`, a real `ready` false->true reconnect) and
      // inspects the banner BEFORE the lookup settles — the transient state a
      // player actually sees — rather than mocking `draft.status: 'unknown'`
      // directly, which is how the earlier "hydrated unknown-status draft"
      // test above sidesteps this exact bug (see its own comment).
      it('shows the LIVE unknown banner (Check status/Retry), not the stranded banner, right after a reconnect marks an in-flight send unknown', () => {
        const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
        // Never resolves within this test's assertion window — inspecting the
        // banner in the transient state between the reconnect completing and
        // the auto-triggered "Check status" lookup settling.
        fetchPoseSubmissionMock.mockImplementation(() => new Promise(() => {}));

        const { rerender } = render(<CommandInput character="Alice" composerMode={mode} ready />);
        const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

        fireEvent.change(textarea, { target: { value: 'hello' } });
        fireEvent.keyDown(textarea, { key: 'Enter' });
        expect(screen.getByText('Sending…')).toBeInTheDocument();

        rerender(<CommandInput character="Alice" composerMode={mode} ready={false} />);
        rerender(<CommandInput character="Alice" composerMode={mode} ready />);

        expect(screen.getByTestId('send-unknown-banner')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Check status' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
        expect(screen.queryByTestId('stranded-draft-banner')).not.toBeInTheDocument();
        expect(screen.queryByText(/Unsent draft from/)).not.toBeInTheDocument();
      });

      it('does not touch the draft on a plain ready toggle with nothing in flight', () => {
        const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
        const { rerender } = render(<CommandInput character="Alice" composerMode={mode} ready />);

        rerender(<CommandInput character="Alice" composerMode={mode} ready={false} />);
        rerender(<CommandInput character="Alice" composerMode={mode} ready />);

        expect(fetchPoseSubmissionMock).not.toHaveBeenCalled();
      });

      // #3760 Task 12 review fix — `useGameSocket`'s own storage-level
      // `reconcileStoredDrafts` scan (the session-wide reconciliation that
      // gates `ready` itself) can resolve this EXACT draft as landed before
      // this effect ever runs, by writing straight to sessionStorage. Proves
      // the fix in CommandInput.tsx's effect: it must notice that and
      // acknowledge, never clobber the already-correct resolution back to
      // `unknown`.
      it('does not clobber a draft the session-level reconciliation scan already resolved as landed', () => {
        const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
        const { rerender } = render(<CommandInput character="Alice" composerMode={mode} ready />);
        const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

        fireEvent.change(textarea, { target: { value: 'hello' } });
        fireEvent.keyDown(textarea, { key: 'Enter' });
        expect(screen.getByText('Sending…')).toBeInTheDocument();

        rerender(<CommandInput character="Alice" composerMode={mode} ready={false} />);

        // Simulate `useGameSocket`'s open handler resolving this exact draft
        // via its own sessionStorage-level scan WHILE `ready` is still
        // false — writing straight to storage the same way
        // `reconcileStoredDrafts` does, bypassing this hook's in-memory
        // state entirely.
        const storageKey = draftStorageKey({
          accountId: 0,
          personaId: 0,
          conversationKey: 'character:Alice',
        });
        const rawBefore = sessionStorage.getItem(storageKey);
        expect(rawBefore).not.toBeNull();
        const draftBefore = JSON.parse(rawBefore as string) as Draft;
        expect(draftBefore.status).toBe('pending');
        sessionStorage.setItem(
          storageKey,
          JSON.stringify({ ...draftBefore, status: 'clean', clientRequestId: null })
        );

        // The reconnect completes (ready -> true): this must acknowledge
        // (sync to `clean`), not mark unknown and fire a redundant lookup.
        rerender(<CommandInput character="Alice" composerMode={mode} ready />);

        expect(fetchPoseSubmissionMock).not.toHaveBeenCalled();
        expect(screen.queryByText('Sending…')).not.toBeInTheDocument();
        expect(screen.queryByText(/Unsent draft from/)).not.toBeInTheDocument();
      });
    });
  });

  // ---------------------------------------------------------------------------
  // One draft store (#3784) — the composer used to keep a second, v1-keyed
  // sessionStorage string that was what actually hydrated the textarea, and
  // hand-sync it with `useDraftStore` in five places. These cover the
  // behaviours that survived only because both copies happened to agree.
  // ---------------------------------------------------------------------------

  describe('single draft store (#3784)', () => {
    function storedDraft(conversationKey: string, personaId = 0): Draft {
      const raw = sessionStorage.getItem(
        draftStorageKey({ accountId: 0, personaId, conversationKey })
      );
      expect(raw).not.toBeNull();
      return JSON.parse(raw as string) as Draft;
    }

    it('hydrates the textarea from the stored draft content on mount', () => {
      seedDraft({ content: 'half a thought', status: 'clean', clientRequestId: null }, 'room:1');

      render(<CommandInput character="Alice" draftScope="room:1" />);

      expect(screen.getByRole('textbox')).toHaveValue('half a thought');
    });

    it('writes typed text straight to the draft row, with no second key alongside it', () => {
      // Fake timers on purpose: the retired v1 copy was written on a 500ms
      // debounce, so a real-timer assertion here would pass either way and
      // guard nothing. Letting that timer come due is what makes "exactly one
      // persisted key" a claim about the code rather than about test timing.
      vi.useFakeTimers();
      try {
        render(<CommandInput character="Alice" draftScope="room:1" />);
        fireEvent.change(screen.getByRole('textbox'), { target: { value: 'a line in progress' } });
        act(() => {
          vi.advanceTimersByTime(1000);
        });

        expect(storedDraft('room:1').content).toBe('a line in progress');
        expect(Object.keys(sessionStorage)).toEqual([
          draftStorageKey({ accountId: 0, personaId: 0, conversationKey: 'room:1' }),
        ]);
      } finally {
        vi.useRealTimers();
      }
    });

    it('swaps drafts when draftScope changes and carries no text between rooms', () => {
      seedDraft(
        { content: 'left in the taproom', status: 'clean', clientRequestId: null },
        'room:1'
      );
      const { rerender } = render(<CommandInput character="Alice" draftScope="room:1" />);
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
      expect(textarea.value).toBe('left in the taproom');

      // Walking through an exit: a different conversation, its own empty draft.
      rerender(<CommandInput character="Alice" draftScope="room:2" />);
      expect(textarea.value).toBe('');
      fireEvent.change(textarea, { target: { value: 'composed upstairs' } });

      // ...and back. Each room kept its own unsent text.
      rerender(<CommandInput character="Alice" draftScope="room:1" />);
      expect(textarea.value).toBe('left in the taproom');
      expect(storedDraft('room:2').content).toBe('composed upstairs');
    });

    // #3784 — a draft typed during "Entering world" used to vanish the moment
    // presence arrived: `GameWindow` scopes the room-anchor draft as
    // `room:${roomId ?? 'unknown'}` (#3760 Task 14), so the text persisted
    // under the placeholder while the composer re-keyed to the real room and
    // hydrated an empty row. Covered end to end by `e2e/game-entry.spec.ts`;
    // this is the component-level guard for the prop that fixes it.
    it('carries the draft into the real room when a provisional scope settles', () => {
      const { rerender } = render(
        <CommandInput
          character="Alice"
          draftScope="room:unknown"
          draftScopeSettling={{ provisional: true, conversation: 'room-anchor' }}
        />
      );
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
      fireEvent.change(textarea, { target: { value: 'A quiet beginning.' } });

      rerender(
        <CommandInput
          character="Alice"
          draftScope="room:2"
          draftScopeSettling={{ conversation: 'room-anchor' }}
        />
      );

      expect(textarea.value).toBe('A quiet beginning.');
      expect(storedDraft('room:2').content).toBe('A quiet beginning.');
      expect(
        sessionStorage.getItem(
          draftStorageKey({ accountId: 0, personaId: 0, conversationKey: 'room:unknown' })
        )
      ).toBeNull();
    });

    // A conversation tab opening before `room_state` arrives is a different
    // audience, not the same one being named — the room pose must not follow
    // it into the whisper composer.
    it('does not carry a provisional draft into a conversation tab that opens first', () => {
      seedDraft(
        { content: 'meant only for Bob', status: 'clean', clientRequestId: null },
        'whisper:9'
      );
      const { rerender } = render(
        <CommandInput
          character="Alice"
          draftScope="room:unknown"
          draftScopeSettling={{ provisional: true, conversation: 'room-anchor' }}
        />
      );
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
      fireEvent.change(textarea, { target: { value: 'a pose for the whole room' } });

      rerender(
        <CommandInput
          character="Alice"
          draftScope="whisper:9"
          draftScopeSettling={{ conversation: 'whisper:9' }}
        />
      );

      expect(textarea.value).toBe('meant only for Bob');
      expect(storedDraft('whisper:9').content).toBe('meant only for Bob');
    });

    it('appends a @target onto the existing draft and persists the result', () => {
      const onTargetConsumed = vi.fn();
      const { rerender } = render(
        <CommandInput character="Alice" draftScope="room:1" onTargetConsumed={onTargetConsumed} />
      );
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
      fireEvent.change(textarea, { target: { value: 'nods at' } });

      rerender(
        <CommandInput
          character="Alice"
          draftScope="room:1"
          targetToAppend="Bob"
          onTargetConsumed={onTargetConsumed}
        />
      );

      expect(textarea.value).toBe('nods at @Bob');
      expect(storedDraft('room:1').content).toBe('nods at @Bob');
      expect(onTargetConsumed).toHaveBeenCalled();
    });

    it('a rejected send keeps its text on screen AND in storage, ready to retry', () => {
      const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
      render(<CommandInput character="Alice" composerMode={mode} draftScope="room:1" />);
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

      fireEvent.change(textarea, { target: { value: 'hello there' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      act(() => {
        emitActionResult({
          success: false,
          message: 'You have been muted.',
          data: null,
          client_request_id: lastDispatchedRequestId(),
        });
      });

      expect(textarea.value).toBe('hello there');
      const stored = storedDraft('room:1');
      expect(stored.content).toBe('hello there');
      expect(stored.status).toBe('rejected');
    });

    it('an ack clears content and status together — the pair that used to be able to drift', () => {
      const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
      render(<CommandInput character="Alice" composerMode={mode} draftScope="room:1" />);
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

      fireEvent.change(textarea, { target: { value: 'hello there' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      act(() => {
        emitActionResult({
          success: true,
          message: null,
          data: null,
          client_request_id: lastDispatchedRequestId(),
        });
      });

      expect(textarea.value).toBe('');
      const stored = storedDraft('room:1');
      expect(stored.content).toBe('');
      expect(stored.status).toBe('clean');
      expect(stored.clientRequestId).toBeNull();
    });

    it('recalls a sent command with ArrowUp once the composer is empty again', () => {
      const mode: ComposerMode = { command: 'say', targets: [], label: 'Say' };
      render(<CommandInput character="Alice" composerMode={mode} draftScope="room:1" />);
      const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;

      fireEvent.change(textarea, { target: { value: 'hello there' } });
      fireEvent.keyDown(textarea, { key: 'Enter' });
      act(() => {
        emitActionResult({
          success: true,
          message: null,
          data: null,
          client_request_id: lastDispatchedRequestId(),
        });
      });
      expect(textarea.value).toBe('');

      fireEvent.keyDown(textarea, { key: 'ArrowUp' });

      expect(textarea.value).toBe('hello there');
      expect(storedDraft('room:1').content).toBe('hello there');
    });
  });
});

// #3294 companion-emote branch, Finding 5 (#3760 final review): the
// REST-pose branch and the WS ack handler both guard their clear-on-success
// with `if (commandRef.current === trimmed)` to protect a newer edit typed
// while the request is in flight -- the companion-emote branch cleared
// unconditionally instead.
describe('companion emote branch (#3294, Finding 5)', () => {
  const fenwick: CompanionSummary = {
    id: 42,
    name: 'Fenwick',
    archetype: { id: 1, name: 'Fox' } as CompanionSummary['archetype'],
    bonded_at: '2026-01-01T00:00:00Z',
    released_at: null,
    objectdb_id: null,
    is_present: true,
  };

  beforeEach(() => {
    mockUseMyCompanions.mockReturnValue({ data: [fenwick] });
  });

  async function selectCompanion() {
    const user = userEvent.setup();
    await user.click(screen.getByTestId('companion-selector-trigger'));
    await user.click(screen.getByText('Fenwick'));
  }

  it('dispatches companionEmote and clears the draft on success', async () => {
    render(<CommandInput character="Alice" />);
    await selectCompanion();

    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'grooms itself.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    await waitFor(() =>
      expect(companionEmoteMock).toHaveBeenCalledWith(42, 'grooms itself.', expect.any(String), {})
    );
    await waitFor(() => expect(textarea.value).toBe(''));
  });

  it('does not clear a newer edit made after a companion emote request was sent but before the response arrives', async () => {
    let resolveEmote: () => void = () => {};
    companionEmoteMock.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          resolveEmote = resolve;
        })
    );

    render(<CommandInput character="Alice" />);
    await selectCompanion();

    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'grooms itself.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(companionEmoteMock).toHaveBeenCalledWith(42, 'grooms itself.', expect.any(String), {});

    // A newer, unsent edit happens while the original request is still in
    // flight — it must survive the eventual success response for the OLDER
    // content, the same guarantee the REST-pose branch already has.
    fireEvent.change(textarea, { target: { value: 'grooms itself, then yawns.' } });

    resolveEmote();
    await waitFor(() => expect(companionEmoteMock).toHaveBeenCalledTimes(1));

    expect(textarea.value).toBe('grooms itself, then yawns.');
  });

  it('threads a client_request_id and reuses it on retry of unmodified content (#3782)', async () => {
    companionEmoteMock.mockImplementationOnce(() => Promise.reject(new Error('Fenwick left.')));

    render(<CommandInput character="Alice" />);
    await selectCompanion();

    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'grooms itself.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    await waitFor(() =>
      expect(companionEmoteMock).toHaveBeenCalledWith(42, 'grooms itself.', expect.any(String), {})
    );
    const [, , firstRequestId] = companionEmoteMock.mock.calls[0];
    expect(typeof firstRequestId).toBe('string');
    // Rejected, not acknowledged -- the text must survive for a retry.
    await waitFor(() => expect(textarea.value).toBe('grooms itself.'));

    // A retry (server rejected, or a dropped connection) of the SAME
    // unmodified content must reuse the same id, not mint a fresh one --
    // that's what makes the server's idempotency check
    // (`idempotent_record_interaction`) actually dedupe the retry.
    fireEvent.keyDown(textarea, { key: 'Enter' });

    await waitFor(() => expect(companionEmoteMock).toHaveBeenCalledTimes(2));
    const [, , secondRequestId] = companionEmoteMock.mock.calls[1];
    expect(secondRequestId).toBe(firstRequestId);
  });
});

describe('mention autocomplete source', () => {
  beforeEach(() => {
    queryClient.clear();
  });

  it('uses scene participants when sceneId is provided', async () => {
    fetchSceneMock.mockResolvedValue({
      id: 42,
      name: 'Test Scene',
      participants: [{ id: 1, name: 'ScenePersona', roster_entry: null }],
      is_active: true,
      is_owner: false,
      description: '',
      date_started: '',
      location: null,
    });

    render(<CommandInput character="Alice" sceneId="42" />);

    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement;
    Object.defineProperty(textarea, 'selectionStart', { value: 1, writable: true });
    fireEvent.change(textarea, { target: { value: '@', selectionStart: 1 } });

    await screen.findByText('ScenePersona');
    expect(screen.queryByText('Bob')).not.toBeInTheDocument();
  });
});

// #3787 Task 7 -- the reply chip's Narrator leak, wiring `reply_to` into
// `submitPose`, and the pre-emptive reachable-reply refusal (Screen 3).
function makeReplyTarget(overrides: Partial<Interaction> = {}): Interaction {
  return makeInteraction({
    id: 5,
    persona: { id: 1, name: 'Narrator' },
    content: "Kira's Frost Bolt strikes Corvin for 24 damage, leaving them Staggered.",
    mode: 'outcome',
    timestamp: '2026-01-01T00:00:05Z',
    ...overrides,
  });
}

describe('reply chip, reply_to wiring, and pre-emptive refusal (#3787)', () => {
  beforeEach(() => {
    submitPoseMock.mockClear();
    submitPoseMock.mockImplementation(() => Promise.resolve());
  });

  it('shows the excerpt alone for an outcome/action reply target -- never the Narrator bookkeeping author', () => {
    render(
      <CommandInput
        character="Alice"
        sceneId="5"
        personaId={9}
        replyTarget={makeReplyTarget({ mode: 'outcome' })}
      />
    );
    const context = screen.getByTestId('reply-context');
    expect(context).toHaveTextContent(
      "Kira's Frost Bolt strikes Corvin for 24 damage, leaving them Staggered."
    );
    expect(context).not.toHaveTextContent('Narrator');
  });

  it('still names the writer for an ordinary pose/say reply target', () => {
    render(
      <CommandInput
        character="Alice"
        sceneId="5"
        personaId={9}
        replyTarget={makeReplyTarget({ mode: 'pose', persona: { id: 2, name: 'Mirelle' } })}
      />
    );
    const context = screen.getByTestId('reply-context');
    expect(context).toHaveTextContent('Mirelle');
  });

  it('sends reply_to on the REST submit-pose call when replying, and clears the reply context on success', async () => {
    const onCancelReply = vi.fn();
    render(
      <CommandInput
        character="Alice"
        sceneId="5"
        personaId={9}
        replyTarget={makeReplyTarget({ mode: 'pose' })}
        onCancelReply={onCancelReply}
      />
    );
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'answers' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 5,
      content: 'answers',
      client_request_id: expect.any(String),
      reply_to: { id: 5, timestamp: '2026-01-01T00:00:05Z' },
    });
    await waitFor(() => expect(onCancelReply).toHaveBeenCalled());
  });

  it('omits reply_to entirely when there is no reply target (unchanged shape for an ordinary pose)', async () => {
    render(<CommandInput character="Alice" sceneId="5" personaId={9} />);
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'looks around' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 5,
      content: 'looks around',
      client_request_id: expect.any(String),
    });
    await poseLands();
  });

  it('allows a reply to a room-held target while the viewer is at a Place (#3811 -- a Place declutters, it does not isolate)', async () => {
    render(
      <CommandInput
        character="Alice"
        sceneId="5"
        personaId={9}
        replyTarget={makeReplyTarget({ mode: 'outcome', place: null })}
        isAtPlace
        currentPlaceId={7}
        currentPlaceName="the corner table"
      />
    );
    expect(screen.queryByTestId('reply-refusal')).not.toBeInTheDocument();

    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'answers anyway' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(submitPoseMock).toHaveBeenCalledWith({
      persona_id: 9,
      scene_id: 5,
      content: 'answers anyway',
      client_request_id: expect.any(String),
      reply_to: { id: 5, timestamp: '2026-01-01T00:00:05Z' },
    });
    await poseLands();
  });

  it('renders no refusal when the reply target is reachable', () => {
    render(
      <CommandInput
        character="Alice"
        sceneId="5"
        personaId={9}
        replyTarget={makeReplyTarget({ mode: 'outcome', place: null })}
        isAtPlace={false}
      />
    );
    expect(screen.queryByTestId('reply-refusal')).not.toBeInTheDocument();
  });
});

describe('tag reachability (#3810)', () => {
  it('shows the tag-refusal banner and disables Send when a mode switch carries a stale target', () => {
    // Vayne is physically in the room but not at the actor's own current
    // Place (place_id null vs. currentPlaceId 5) -- the same mismatch a
    // Tabletalk mode switch would carry forward from a stale whisper target.
    mockRoomCharacters = [{ name: 'Vayne', thumbnail_url: null, dbref: '#700', place_id: null }];
    const mode: ComposerMode = { command: 'tt', targets: ['Vayne'], label: 'Tabletalk' };
    render(<CommandInput character="Alice" composerMode={mode} isAtPlace currentPlaceId={5} />);

    const refusal = screen.getByTestId('tag-refusal');
    expect(refusal).toHaveTextContent('Vayne is across the room and will not see table talk.');
    expect(refusal).toHaveTextContent(
      'Address the room to reach them, or send a whisper. Your draft is kept.'
    );
    expect(refusal).toHaveAttribute('role', 'status');
    expect(refusal).toHaveAttribute('aria-live', 'polite');
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  });

  it('does not show the tag-refusal banner when the target shares the current place', () => {
    mockRoomCharacters = [{ name: 'Vayne', thumbnail_url: null, dbref: '#700', place_id: 5 }];
    const mode: ComposerMode = { command: 'tt', targets: ['Vayne'], label: 'Tabletalk' };
    render(<CommandInput character="Alice" composerMode={mode} isAtPlace currentPlaceId={5} />);

    expect(screen.queryByTestId('tag-refusal')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
  });

  it('does not show the tag-refusal banner in whisper mode regardless of location', () => {
    mockRoomCharacters = [{ name: 'Vayne', thumbnail_url: null, dbref: '#700', place_id: null }];
    const mode: ComposerMode = {
      command: 'whisper',
      targets: ['Vayne'],
      label: 'Whisper to Vayne',
    };
    render(<CommandInput character="Alice" composerMode={mode} isAtPlace currentPlaceId={5} />);

    expect(screen.queryByTestId('tag-refusal')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
  });

  // The three tests above all mount the component already in the refused or
  // reachable state via props -- they never prove the LIVE recompute this
  // feature's headline claim depends on. These two force a real rerender
  // after mount, without unmounting, so the useMemo actually has to fire on a
  // changed dependency rather than just render correctly given inputs it was
  // handed from the start.

  it('recomputes live on a mode switch that carries a stale target across, without unmounting', () => {
    // Vayne is physically in the room but not at the actor's current Place
    // (place_id null vs. currentPlaceId 5) -- the same mismatch a live
    // whisper-to-Tabletalk mode switch carries forward with no new
    // room_state push at all.
    mockRoomCharacters = [{ name: 'Vayne', thumbnail_url: null, dbref: '#700', place_id: null }];
    const whisperMode: ComposerMode = {
      command: 'whisper',
      targets: ['Vayne'],
      label: 'Whisper to Vayne',
    };
    const { rerender } = render(
      <CommandInput character="Alice" composerMode={whisperMode} isAtPlace currentPlaceId={5} />
    );

    expect(screen.queryByTestId('tag-refusal')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();

    const ttMode: ComposerMode = { command: 'tt', targets: ['Vayne'], label: 'Tabletalk' };
    rerender(<CommandInput character="Alice" composerMode={ttMode} isAtPlace currentPlaceId={5} />);

    expect(screen.getByTestId('tag-refusal')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  });

  it('recomputes live when a fresh room_state push moves an already-tagged target to a different place, with composerMode unchanged', () => {
    mockRoomCharacters = [{ name: 'Vayne', thumbnail_url: null, dbref: '#700', place_id: 5 }];
    const mode: ComposerMode = { command: 'tt', targets: ['Vayne'], label: 'Tabletalk' };
    const { rerender } = render(
      <CommandInput character="Alice" composerMode={mode} isAtPlace currentPlaceId={5} />
    );

    expect(screen.queryByTestId('tag-refusal')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();

    // A fresh room_state push moves Vayne to a different place -- composerMode
    // itself never changes, only the room roster the selector returns.
    mockRoomCharacters = [{ name: 'Vayne', thumbnail_url: null, dbref: '#700', place_id: 9 }];
    rerender(<CommandInput character="Alice" composerMode={mode} isAtPlace currentPlaceId={5} />);

    expect(screen.getByTestId('tag-refusal')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  });

  it('recomputes live when the actor moves to a different place, with the target and composerMode unchanged', () => {
    // Vayne stays put at place 5 the whole time. This is the symmetric case
    // to the test above: there it was the TARGET's place_id that moved out
    // from under a fixed currentPlaceId, here it is the actor's own
    // currentPlaceId that moves out from under a fixed target place_id. Both
    // go through the same `character.place_id !== venue.currentPlaceId`
    // check in tagReachability.ts, so both must recompute live the same way.
    mockRoomCharacters = [{ name: 'Vayne', thumbnail_url: null, dbref: '#700', place_id: 5 }];
    const mode: ComposerMode = { command: 'tt', targets: ['Vayne'], label: 'Tabletalk' };
    const { rerender } = render(
      <CommandInput character="Alice" composerMode={mode} isAtPlace currentPlaceId={5} />
    );

    expect(screen.queryByTestId('tag-refusal')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();

    // The actor moves to a different table. Vayne's own place_id never
    // changes, and neither does composerMode.
    rerender(<CommandInput character="Alice" composerMode={mode} isAtPlace currentPlaceId={9} />);

    expect(screen.getByTestId('tag-refusal')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  });
});

describe('the "Reflecting on" row on a pose (#5124)', () => {
  const pose: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };

  beforeEach(() => {
    sendMock.mockClear();
    executeActionMock.mockClear();
    submitPoseMock.mockClear();
    toastErrorMock.mockClear();
    toastSuccessMock.mockClear();
    dispatchMock.mockClear();
    submitPoseMock.mockImplementation(() => Promise.resolve());
    mockRoomCharacters = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
    queryClient.clear();
    sessionStorage.clear();
  });

  it('sends the picked deed and Embrace or Disown with the scene pose, then clears the pick', async () => {
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
      />
    );
    fireEvent.click(await screen.findByTestId('reflect-option-deed-33'));
    fireEvent.click(screen.getByTestId('reflect-choice-DISOWN'));
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'She sets the bar down.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.objectContaining({
        scene_id: 5,
        content: 'She sets the bar down.',
        reflect_choice: 'DISOWN',
        reflect_grant_id: 33,
      })
    );
    await poseLands();
    await waitFor(() =>
      expect(screen.getByTestId('reflect-choice-DISOWN')).toHaveAttribute('aria-pressed', 'false')
    );
  });

  it('holds the send until a picked target has its Embrace or Disown', async () => {
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
      />
    );
    fireEvent.click(await screen.findByTestId('reflect-option-deed-33'));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'She sets the bar down.' } });

    expect(screen.getByTestId('reflect-incomplete')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    expect(submitPoseMock).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId('reflect-choice-EMBRACE'));
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
  });

  it('tells the writer when the pose posted but its reflection was not recorded', async () => {
    submitPoseMock.mockImplementation(() =>
      Promise.resolve({
        id: 1,
        reflection_line: 'Your pose was posted, but your reflection was not recorded: Too late.',
        reflection_recorded: false,
      })
    );
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
      />
    );
    fireEvent.click(await screen.findByTestId('reflect-option-deed-33'));
    fireEvent.click(screen.getByTestId('reflect-choice-EMBRACE'));
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'She sets the bar down.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    await poseLands();
    expect(toastErrorMock).toHaveBeenCalledWith(expect.stringContaining('not recorded: Too late.'));
  });

  it('warns before a reflection replaces one already waiting on the unsettling resonance', async () => {
    render(<CommandInput character="Alice" characterSheetId={7} composerMode={pose} />);

    fireEvent.click(await screen.findByTestId('reflect-option-resonance-21'));

    expect(screen.getByTestId('reflect-replaces-warning')).toHaveTextContent(
      'already waiting. Posting this one replaces it.'
    );
  });

  it('sends an out-of-scene reflecting pose through the pose action, never as raw text', async () => {
    render(<CommandInput character="Alice" characterSheetId={7} composerMode={pose} />);
    fireEvent.click(await screen.findByTestId('reflect-option-resonance-21'));
    fireEvent.click(screen.getByTestId('reflect-choice-EMBRACE'));
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: '@Bob I give in.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(sendMock).not.toHaveBeenCalled();
    expect(executeActionMock).toHaveBeenCalledWith(
      'Alice',
      'pose',
      expect.objectContaining({
        text: expect.stringContaining('I give in.'),
        target_names: ['Bob'],
        reflect_choice: 'EMBRACE',
        reflect_resonance_id: 21,
      })
    );
  });

  it('puts a card with the rite of settling in the feed when a scene reflection is recorded', async () => {
    submitPoseMock.mockImplementation(() =>
      Promise.resolve({
        id: 1,
        reflection_line: 'Your reflection on the door is recorded.',
        reflection_recorded: true,
      })
    );
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
      />
    );
    fireEvent.click(await screen.findByTestId('reflect-option-deed-33'));
    fireEvent.click(screen.getByTestId('reflect-choice-EMBRACE'));
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'She sets the bar down.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    await poseLands();
    expect(dispatchMock).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'game/addFeedNote',
        payload: expect.objectContaining({
          character: 'Alice',
          note: expect.objectContaining({
            kind: 'system',
            content: 'Your reflection on the door is recorded.',
            settle: true,
          }),
        }),
      })
    );
    expect(toastSuccessMock).not.toHaveBeenCalled();
    expect(toastErrorMock).not.toHaveBeenCalled();
  });

  it('shows an error toast, not a success one, when an out-of-scene pose posts but its reflection fails', async () => {
    toastErrorMock.mockClear();
    toastSuccessMock.mockClear();
    render(<CommandInput character="Alice" characterSheetId={7} composerMode={pose} />);
    fireEvent.click(await screen.findByTestId('reflect-option-resonance-21'));
    fireEvent.click(screen.getByTestId('reflect-choice-EMBRACE'));
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'I give in.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    const line = 'Your pose was posted, but your reflection was not recorded: Too late.';
    act(() => {
      emitActionResult({
        success: true,
        message: line,
        data: { reflection_recorded: false },
        client_request_id: lastDispatchedRequestId(),
      });
    });

    expect(toastErrorMock).toHaveBeenCalledWith(line);
    expect(toastSuccessMock).not.toHaveBeenCalled();
  });

  it('offers no row when the character has nothing to reflect on', async () => {
    getReflectionOptionsMock.mockResolvedValueOnce([]);
    render(<CommandInput character="Alice" characterSheetId={7} composerMode={pose} />);

    await waitFor(() => expect(getReflectionOptionsMock).toHaveBeenCalled());
    expect(screen.queryByTestId('reflecting-on-row')).toBeNull();
  });
});

describe('the "Sineating" row on a pose (#5177)', () => {
  const pose: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
  const entreat = {
    role: 'entreat',
    partner_sheet_id: 20,
    partner_name: 'Corvin',
    max_units: 2,
    resonance_name: 'Ruin',
  };

  beforeEach(() => {
    sendMock.mockClear();
    submitPoseMock.mockClear();
    toastErrorMock.mockClear();
    dispatchMock.mockClear();
    submitPoseMock.mockImplementation(() => Promise.resolve());
    getSineatingOptionsMock.mockResolvedValue([entreat]);
    mockRoomCharacters = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
    queryClient.clear();
    sessionStorage.clear();
  });

  function renderComposer() {
    return render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
      />
    );
  }

  it('sends the plea with the scene pose and shows the writer what it did', async () => {
    submitPoseMock.mockImplementation(() =>
      Promise.resolve({
        id: 1,
        sineating_line: 'You entreat Corvin to take on 2 units of your sins.',
        sineating_recorded: true,
      })
    );
    renderComposer();
    fireEvent.click(await screen.findByTestId('sineating-option-entreat-20'));
    fireEvent.click(screen.getByTestId('sineating-units-1'));
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'Ysmay kneels and asks.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.objectContaining({
        scene_id: 5,
        content: 'Ysmay kneels and asks.',
        sineating_role: 'entreat',
        sineating_partner_id: 20,
        sineating_units: 1,
      })
    );
    await poseLands();
    expect(dispatchMock).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'game/addFeedNote',
        payload: expect.objectContaining({
          note: expect.objectContaining({
            kind: 'system',
            content: 'You entreat Corvin to take on 2 units of your sins.',
          }),
        }),
      })
    );
    await waitFor(() =>
      expect(screen.getByTestId('sineating-option-entreat-20')).toHaveAttribute(
        'aria-pressed',
        'false'
      )
    );
  });

  it('keeps the typed pose and the pick when the Sineating is refused, and shows why', async () => {
    submitPoseMock.mockImplementation(() =>
      Promise.reject(new Error('Corvin is not here to be asked.'))
    );
    renderComposer();
    fireEvent.click(await screen.findByTestId('sineating-option-entreat-20'));
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: 'Ysmay kneels and asks.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    await waitFor(() =>
      expect(toastErrorMock).toHaveBeenCalledWith('Corvin is not here to be asked.')
    );
    expect(screen.getByRole('textbox')).toHaveValue('Ysmay kneels and asks.');
    expect(screen.getByTestId('sineating-option-entreat-20')).toHaveAttribute(
      'aria-pressed',
      'true'
    );
  });

  it('carries a Sineating or a reflection, never both: picking one clears the other', async () => {
    renderComposer();
    fireEvent.click(await screen.findByTestId('reflect-option-deed-33'));
    fireEvent.click(screen.getByTestId('reflect-choice-EMBRACE'));

    fireEvent.click(await screen.findByTestId('sineating-option-entreat-20'));
    expect(screen.getByTestId('reflect-option-deed-33')).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByTestId('reflect-choice-EMBRACE')).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(screen.getByTestId('reflect-option-deed-33'));
    expect(screen.getByTestId('sineating-option-entreat-20')).toHaveAttribute(
      'aria-pressed',
      'false'
    );
  });

  it('offers no row when there is nothing to make or answer, or outside a scene', async () => {
    getSineatingOptionsMock.mockResolvedValue([]);
    renderComposer();
    await waitFor(() => expect(getSineatingOptionsMock).toHaveBeenCalled());
    expect(screen.queryByTestId('sineating-row')).toBeNull();
  });
});

describe('the "Reaching for" row on a pose (#5308, #5327)', () => {
  const pose: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
  const intimidation = {
    id: 12,
    label: 'Intimidated Hale',
    created_at: new Date(Date.now() - 2 * 60_000).toISOString(),
    suggestions: [
      {
        resonance_id: 31,
        resonance_name: 'Cruelty',
        reason: 'You left Hale in the grip of Terror.',
      },
    ],
  };
  const quietAct = {
    id: 13,
    label: 'Searched the cellar',
    created_at: new Date(Date.now() - 9 * 60_000).toISOString(),
    suggestions: [],
  };

  beforeEach(() => {
    submitPoseMock.mockClear();
    executeActionMock.mockClear();
    dispatchMock.mockClear();
    toastErrorMock.mockClear();
    getSineatingOptionsMock.mockResolvedValue([]);
    getRecordedActsMock.mockResolvedValue([intimidation, quietAct]);
    mockRoomCharacters = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
    queryClient.clear();
    sessionStorage.clear();
  });

  function renderComposer() {
    return render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
      />
    );
  }

  // The mark sits in the composer's Context (#5381, call 95), which opens on a press.
  async function openContext() {
    fireEvent.click(await screen.findByRole('button', { name: 'Context' }));
  }

  async function reachFor31() {
    await openContext();
    fireEvent.click(await screen.findByTestId('reach-toggle'));
    fireEvent.change(screen.getByTestId('reach-select'), { target: { value: '31' } });
  }

  function write(text: string) {
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: text } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
  }

  it("shows the chosen resonance's description and lists her acts with the suggestions", async () => {
    renderComposer();
    await reachFor31();

    expect(await screen.findByTestId('reach-help')).toHaveTextContent(
      "Pleasure taken from another person's fear or pain."
    );
    expect(await screen.findByTestId('reach-act-12')).toBeInTheDocument();
    expect(
      screen.getByText('Suggested: Cruelty. You left Hale in the grip of Terror.')
    ).toBeInTheDocument();
    expect(screen.getByText('No resonance suggested.')).toBeInTheDocument();
    expect(screen.getByText('2 minutes ago')).toBeInTheDocument();
    expect(screen.getByTestId('reach-act-none')).toBeChecked();
    expect(screen.getByText('Nothing (another player endorses it)')).toBeInTheDocument();
  });

  it('sends the resonance with no act when she points at nothing, and clears when it lands', async () => {
    submitPoseMock.mockImplementation(() => Promise.resolve({ id: 1 }));
    renderComposer();
    await reachFor31();
    await screen.findByTestId('reach-act-12');
    write('Mara smiles, slowly.');

    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.objectContaining({ reach_resonance_id: 31 })
    );
    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.not.objectContaining({ reach_act_id: expect.anything() })
    );
    await poseLands();
    await waitFor(() =>
      expect(screen.getByTestId('reach-toggle')).toHaveAttribute('aria-pressed', 'false')
    );
  });

  it('sends the act she points at and shows the writer the mark line', async () => {
    submitPoseMock.mockImplementation(() =>
      Promise.resolve({
        id: 1,
        mark_line: 'You gloat. Your Cruelty grows by 9.',
        mark_recorded: true,
      })
    );
    renderComposer();
    await reachFor31();
    fireEvent.click(await screen.findByTestId('reach-act-12'));
    write('Daven leans over Hale.');

    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.objectContaining({ reach_resonance_id: 31, reach_act_id: 12 })
    );
    await poseLands();
    expect(dispatchMock).toHaveBeenCalledWith(
      expect.objectContaining({
        payload: expect.objectContaining({
          note: expect.objectContaining({ content: 'You gloat. Your Cruelty grows by 9.' }),
        }),
      })
    );
  });

  it('shows a mark that paid nothing as an error line, with the pose posted', async () => {
    submitPoseMock.mockImplementation(() =>
      Promise.resolve({
        id: 1,
        mark_line: 'Hale is too worn to pay for this, so your Cruelty does not grow.',
        mark_recorded: false,
      })
    );
    renderComposer();
    await reachFor31();
    fireEvent.click(await screen.findByTestId('reach-act-12'));
    write('Daven leans over Hale.');

    await poseLands();
    expect(toastErrorMock).toHaveBeenCalledWith(
      'Hale is too worn to pay for this, so your Cruelty does not grow.'
    );
  });

  it('puts a mark outside a scene through the pose action and tells the writer its line', async () => {
    // No scene: the pose goes by the action, whose result carries the line.
    render(<CommandInput character="Alice" characterSheetId={7} composerMode={pose} />);
    await reachFor31();
    fireEvent.click(await screen.findByTestId('reach-act-12'));
    write('Daven leans over Hale.');

    expect(executeActionMock).toHaveBeenCalledWith(
      'Alice',
      'pose',
      expect.objectContaining({ reach_resonance_id: 31, reach_act_id: 12 })
    );
    act(() => {
      emitActionResult({
        success: true,
        message: 'You gloat. Your Cruelty grows by 9.',
        data: { mark_recorded: true, mark_line: 'You gloat. Your Cruelty grows by 9.' },
        client_request_id: lastDispatchedRequestId(),
      });
    });
    expect(dispatchMock).toHaveBeenCalledWith(
      expect.objectContaining({
        payload: expect.objectContaining({
          note: expect.objectContaining({ content: 'You gloat. Your Cruelty grows by 9.' }),
        }),
      })
    );
  });

  it('warns in an ephemeral scene instead of listing acts', async () => {
    fetchSceneMock.mockResolvedValue({
      id: 5,
      name: 'Roadside',
      participants: [],
      is_active: true,
      is_owner: false,
      is_ephemeral: true,
      description: '',
      date_started: '',
      location: null,
    });
    renderComposer();
    await reachFor31();

    expect(await screen.findByTestId('reach-ephemeral')).toHaveTextContent(
      'This scene is not saved, so a mark here pays nothing. Mark it in another scene or a journal entry.'
    );
    expect(screen.queryByTestId('reach-acts')).toBeNull();
  });

  it('shows no claim row', async () => {
    renderComposer();
    await openContext();
    await screen.findByTestId('reach-toggle');
    expect(screen.queryByTestId('claim-row')).toBeNull();
  });
});

describe('the Feeling row on a pose (#5614)', () => {
  const pose: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
  const seething = {
    id: 41,
    name: 'Seething',
    fatigue_category: 'mental',
    level_cost: 3,
    description: '',
    resonance_names: ['Fury'],
    carried: 0,
    cap: 3,
  };
  const SHARED_LINE = 'That cannot be done now.';

  beforeEach(() => {
    submitPoseMock.mockClear();
    executeActionMock.mockClear();
    dispatchMock.mockClear();
    toastErrorMock.mockClear();
    getSineatingOptionsMock.mockResolvedValue([]);
    getRecordedActsMock.mockResolvedValue([]);
    getMoodChoicesMock.mockResolvedValue([seething]);
    mockRoomCharacters = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
    queryClient.clear();
    sessionStorage.clear();
  });

  function renderComposer(inScene = true) {
    return render(
      inScene ? (
        <CommandInput
          character="Alice"
          characterSheetId={7}
          composerMode={pose}
          sceneId="5"
          personaId={9}
        />
      ) : (
        <CommandInput character="Alice" characterSheetId={7} composerMode={pose} />
      )
    );
  }

  // The row sits in the composer's Context, which opens on a press.
  async function feelSeething(reason: string, depth: number) {
    fireEvent.click(await screen.findByRole('button', { name: 'Context' }));
    fireEvent.click(await screen.findByTestId('feeling-toggle'));
    fireEvent.change(await screen.findByTestId('feeling-select'), { target: { value: '41' } });
    fireEvent.change(await screen.findByTestId('feeling-why'), { target: { value: reason } });
    fireEvent.change(screen.getByTestId('feeling-add'), { target: { value: String(depth) } });
  }

  // The open row has text inputs of its own ("Why"), so the composer is found by its tag.
  function composer(): HTMLElement {
    const field = screen.getAllByRole('textbox').find((el) => el.tagName === 'TEXTAREA');
    if (!field) throw new Error('the composer has no textarea');
    return field;
  }

  async function poseLandsHere(): Promise<void> {
    await waitFor(() => expect(composer()).toHaveValue(''));
  }

  function write(text: string) {
    fireEvent.change(composer(), { target: { value: text } });
    fireEvent.keyDown(composer(), { key: 'Enter' });
  }

  it('sends the word, the reason and the depth on a scene pose, and clears when it lands', async () => {
    submitPoseMock.mockImplementation(() => Promise.resolve({ id: 1 }));
    renderComposer();
    await feelSeething('Hale lied to her again.', 2);
    expect(await screen.findByTestId('feeling-kindles')).toHaveTextContent('Kindles Fury');
    write('Mara goes very still.');

    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.objectContaining({
        mood_id: 41,
        mood_reason: 'Hale lied to her again.',
        mood_depth: 2,
      })
    );
    await poseLandsHere();
    await waitFor(() =>
      expect(screen.getByTestId('feeling-toggle')).toHaveAttribute('aria-pressed', 'false')
    );
    expect(toastErrorMock).not.toHaveBeenCalled();
  });

  it('shows the line when the pose posted and the feeling did not land', async () => {
    submitPoseMock.mockImplementation(() =>
      Promise.resolve({ id: 1, mood_recorded: false, mood_line: SHARED_LINE })
    );
    renderComposer();
    await feelSeething('Hale lied to her again.', 1);
    write('Mara goes very still.');

    await poseLandsHere();
    await waitFor(() => expect(toastErrorMock).toHaveBeenCalledWith(SHARED_LINE));
    await waitFor(() =>
      expect(screen.getByTestId('feeling-toggle')).toHaveAttribute('aria-pressed', 'false')
    );
  });

  it('sends the same fields through the pose action outside a scene and shows its line', async () => {
    renderComposer(false);
    await feelSeething('Hale lied to her again.', 2);
    write('Mara goes very still.');

    expect(executeActionMock).toHaveBeenCalledWith(
      'Alice',
      'pose',
      expect.objectContaining({
        mood_id: 41,
        mood_reason: 'Hale lied to her again.',
        mood_depth: 2,
      })
    );
    act(() => {
      emitActionResult({
        success: true,
        message: 'Mara goes very still.',
        data: { mood_recorded: false, mood_line: SHARED_LINE },
        client_request_id: lastDispatchedRequestId(),
      });
    });
    await waitFor(() => expect(toastErrorMock).toHaveBeenCalledWith(SHARED_LINE));
    await waitFor(() =>
      expect(screen.getByTestId('feeling-toggle')).toHaveAttribute('aria-pressed', 'false')
    );
  });
});

describe('the Context of a pose (#5381)', () => {
  const pose: ComposerMode = { command: 'pose', targets: [], label: 'Pose in Room' };
  const intimidate = {
    actionKey: 'intimidate',
    name: 'Intimidate',
    requiresTarget: true,
    target: 'Bob',
    targetPersonaId: 501,
  };

  beforeEach(() => {
    submitPoseMock.mockClear();
    submitPoseMock.mockImplementation(() => Promise.resolve({ id: 77 }));
    refreshSceneFeedRowMock.mockClear();
    getSineatingOptionsMock.mockResolvedValue([]);
    getRecordedActsMock.mockResolvedValue([]);
    fetchMyGoalsMock.mockReset().mockResolvedValue({
      goals: [
        {
          id: 3,
          title: 'Win the summer tourney',
          description: '',
          ordinal: 1,
          points: 10,
          status: 'active',
        },
      ],
    });
    fetchMyQuirksMock.mockReset().mockResolvedValue({
      quirks: [
        { id: 11, kind: 'like', name: 'Risking herself', status: 'active' },
        { id: 13, kind: 'struggle', name: 'Taking the bait', status: 'active' },
      ],
    });
    fetchReveriesMock.mockReset().mockResolvedValue({ held: 2, limit: 7 });
    mockRoomCharacters = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
    queryClient.clear();
    sessionStorage.clear();
  });

  async function openContext() {
    fireEvent.click(await screen.findByRole('button', { name: 'Context' }));
  }

  function write(text: string) {
    const textarea = screen.getByRole('textbox');
    fireEvent.change(textarea, { target: { value: text } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
  }

  it('sends the goal and the quirk with a pose that has no roll, and offers no reverie', async () => {
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
      />
    );
    await openContext();
    // The mark sits in the same Context (call 95).
    expect(await screen.findByTestId('reach-toggle')).toBeInTheDocument();
    fireEvent.change(await screen.findByRole('combobox', { name: 'Goal' }), {
      target: { value: '3' },
    });
    fireEvent.change(screen.getByRole('combobox', { name: 'Quirk' }), { target: { value: '13' } });
    expect(screen.queryByRole('checkbox', { name: 'Reverie' })).not.toBeInTheDocument();
    expect(fetchReveriesMock).not.toHaveBeenCalled();
    // The active character's own entries, by the character's id.
    expect(fetchMyGoalsMock).toHaveBeenCalledWith(7);
    expect(fetchMyQuirksMock).toHaveBeenCalledWith(7);

    write('Mara sets her cup down very carefully.');

    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.objectContaining({ scene_id: 5, tag_goal_id: 3, tag_quirk_id: 13 })
    );
    expect(submitPoseMock).toHaveBeenCalledWith(
      expect.not.objectContaining({ spend_reverie: expect.anything() })
    );
    await poseLands();
    // The live frame carries no tag, so the writer's own row is read again.
    await waitFor(() =>
      expect(refreshSceneFeedRowMock).toHaveBeenCalledWith(expect.anything(), {
        interactionId: 77,
        sceneId: 5,
      })
    );
    // The picks clear with the pose.
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Goal' })).toHaveValue(''));
  });

  it('sends no tag field and reads no row again for a pose with nothing chosen', async () => {
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
      />
    );
    await openContext();
    await screen.findByRole('combobox', { name: 'Goal' });
    write('Mara waits.');

    await poseLands();
    const body = submitPoseMock.mock.calls[0] as unknown as [Record<string, unknown>];
    expect(body[0]).not.toHaveProperty('tag_goal_id');
    expect(body[0]).not.toHaveProperty('tag_quirk_id');
    expect(refreshSceneFeedRowMock).not.toHaveBeenCalled();
  });

  it("gives an attached action's roll the whole Context, and the pose none of it", async () => {
    const onSubmitAction = vi.fn();
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
        actionAttachment={intimidate}
        onActionAttach={vi.fn()}
        onActionDetach={vi.fn()}
        onSubmitAction={onSubmitAction}
      />
    );
    // An attached action on someone opens the Context on its set-up.
    fireEvent.change(await screen.findByRole('combobox', { name: 'Goal' }), {
      target: { value: '3' },
    });
    fireEvent.change(screen.getByRole('combobox', { name: 'Quirk' }), { target: { value: '13' } });
    const reverie = await screen.findByRole('checkbox', { name: 'Reverie' });
    expect(screen.getByTestId('check-context-reveries')).toHaveTextContent('2/7');
    fireEvent.click(reverie);

    write('Mara sets her cup down very carefully.');
    await poseLands();

    // One record of the roll: the entries ride the action, never the pose as well.
    const body = submitPoseMock.mock.calls[0] as unknown as [Record<string, unknown>];
    expect(body[0]).not.toHaveProperty('tag_goal_id');
    expect(body[0]).not.toHaveProperty('tag_quirk_id');
    expect(onSubmitAction).toHaveBeenCalledWith(intimidate, expect.any(String), {
      tag_goal_id: 3,
      tag_quirk_id: 13,
      spend_reverie: true,
    });
    expect(refreshSceneFeedRowMock).not.toHaveBeenCalled();
  });

  it("sends an attached action's set-up with it: what it is for and the effort", async () => {
    const onSubmitAction = vi.fn();
    const seduce = { ...intimidate, actionKey: 'seduce', name: 'Seduce', takesAim: true };
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
        actionAttachment={seduce}
        onActionAttach={vi.fn()}
        onActionDetach={vi.fn()}
        onSubmitAction={onSubmitAction}
      />
    );
    // The same fields the action panel's set-up card shows: the effort and the aim.
    const aim = await screen.findByTestId('action-aim');
    expect(aim).toHaveAttribute('maxlength', '120');
    fireEvent.change(aim, { target: { value: '  into leaving with her ' } });
    expect(screen.getByLabelText('Effort level')).toBeInTheDocument();

    const textarea = document.querySelector('textarea') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'Mara leans closer.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    await waitFor(() => expect(onSubmitAction).toHaveBeenCalled());

    // The pose's own send id goes with the action, so the server stores the two together.
    const sendId = (submitPoseMock.mock.calls[0] as unknown as [{ client_request_id: string }])[0]
      .client_request_id;
    expect(onSubmitAction).toHaveBeenCalledWith(seduce, sendId, {
      aim: 'into leaving with her',
    });
  });

  it('sends an action attached to a say once the say is acknowledged, named by that send', async () => {
    const onSubmitAction = vi.fn();
    const say: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={say}
        sceneId="5"
        personaId={9}
        actionAttachment={intimidate}
        onActionAttach={vi.fn()}
        onActionDetach={vi.fn()}
        onSubmitAction={onSubmitAction}
      />
    );
    await screen.findByLabelText('Effort level');
    const textarea = document.querySelector('textarea') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'You will open that gate.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    // Nothing goes out for the action until the say itself has landed.
    expect(executeActionMock).toHaveBeenCalled();
    expect(onSubmitAction).not.toHaveBeenCalled();
    const sendId = lastDispatchedRequestId();

    act(() => {
      emitActionResult({ success: true, message: null, data: null, client_request_id: sendId });
    });

    expect(onSubmitAction).toHaveBeenCalledWith(intimidate, sendId, {});
  });

  it('says an action written in a whisper is whispered, so its result stays there', async () => {
    const onSubmitAction = vi.fn();
    const whisper: ComposerMode = {
      command: 'whisper',
      targets: ['Bob'],
      targetPersonaId: 501,
      label: 'Whisper Bob',
    };
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={whisper}
        sceneId="5"
        personaId={9}
        actionAttachment={intimidate}
        onActionAttach={vi.fn()}
        onActionDetach={vi.fn()}
        onSubmitAction={onSubmitAction}
      />
    );
    await screen.findByLabelText('Effort level');
    const textarea = document.querySelector('textarea') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'Stay a little longer.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });
    expect(executeActionMock).toHaveBeenCalled();
    const sendId = lastDispatchedRequestId();

    act(() => {
      emitActionResult({ success: true, message: null, data: null, client_request_id: sendId });
    });

    expect(onSubmitAction).toHaveBeenCalledWith(intimidate, sendId, { delivery: 'whisper' });
  });

  it('sends no attached action when its say is refused', async () => {
    const onSubmitAction = vi.fn();
    const say: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={say}
        sceneId="5"
        personaId={9}
        actionAttachment={intimidate}
        onActionAttach={vi.fn()}
        onActionDetach={vi.fn()}
        onSubmitAction={onSubmitAction}
      />
    );
    await screen.findByLabelText('Effort level');
    const textarea = document.querySelector('textarea') as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'You will open that gate.' } });
    fireEvent.keyDown(textarea, { key: 'Enter' });

    act(() => {
      emitActionResult({
        success: false,
        message: 'Say what?',
        data: null,
        client_request_id: lastDispatchedRequestId(),
      });
    });

    expect(onSubmitAction).not.toHaveBeenCalled();
  });

  it('offers no aim for an attached action that takes none', async () => {
    render(
      <CommandInput
        character="Alice"
        characterSheetId={7}
        composerMode={pose}
        sceneId="5"
        personaId={9}
        actionAttachment={intimidate}
        onActionAttach={vi.fn()}
        onActionDetach={vi.fn()}
        onSubmitAction={vi.fn()}
      />
    );
    expect(await screen.findByLabelText('Effort level')).toBeInTheDocument();
    expect(screen.queryByTestId('action-aim')).not.toBeInTheDocument();
  });

  it('offers no goal or quirk outside a scene, where the pose endpoint is not used', async () => {
    render(<CommandInput character="Alice" characterSheetId={7} composerMode={pose} />);
    await openContext();

    expect(await screen.findByTestId('reach-toggle')).toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: 'Goal' })).not.toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: 'Quirk' })).not.toBeInTheDocument();
    expect(fetchMyGoalsMock).not.toHaveBeenCalled();
    expect(fetchMyQuirksMock).not.toHaveBeenCalled();
  });
});

describe('an answer is sent with the line it answers, in every mode (#5778)', () => {
  const REPLY_TO = { id: 5, timestamp: '2026-01-01T00:00:05Z' };
  const onCancelReply = vi.fn();
  const whisper: ComposerMode = {
    command: 'whisper',
    targets: ['Bob'],
    targetPersonaId: 501,
    label: 'Whisper to Bob',
    locked: true,
  };
  const table: ComposerMode = {
    command: 'tt',
    targets: [],
    label: 'Table talk at The Hearth',
    locked: true,
    placeId: 7,
  };

  beforeEach(() => {
    sessionStorage.clear();
    queryClient.clear();
    for (const mock of [
      sendMock,
      executeActionMock,
      submitPoseMock,
      toastErrorMock,
      companionEmoteMock,
      onCancelReply,
    ]) {
      mock.mockClear();
    }
    companionEmoteMock.mockImplementation(() => Promise.resolve());
    mockUseMyCompanions.mockReturnValue({ data: [] });
    mockRoomCharacters = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
  });

  function write(text: string): HTMLTextAreaElement {
    const box = screen.getByRole<HTMLTextAreaElement>('textbox');
    fireEvent.change(box, { target: { value: text } });
    fireEvent.keyDown(box, { key: 'Enter' });
    return box;
  }

  function answerIn(
    mode: ComposerMode,
    line: Interaction | null = makeReplyTarget({ mode: 'pose' })
  ) {
    return render(
      <CommandInput
        character="Alice"
        composerMode={mode}
        isAtPlace
        currentPlaceId={7}
        replyTarget={line}
        onCancelReply={onCancelReply}
      />
    );
  }

  const answerWith = (success: boolean, message: string | null = null) =>
    act(() => {
      emitActionResult({
        success,
        message,
        data: null,
        client_request_id: lastDispatchedRequestId(),
      });
    });

  it.each([
    ['say', 'say', { command: 'say', targets: [], label: 'Say' }],
    ['table talk', 'pose', table],
    ['pose with no scene', 'pose', { command: 'pose', targets: [], label: 'Pose' }],
    ['emit', 'emit', { command: 'emit', targets: [], label: 'Emit' }],
  ] as [string, string, ComposerMode][])(
    'a %s carries it, and the banner goes only when the line is taken',
    (_name, key, mode) => {
      answerIn(mode);
      const box = write('Which stone.');
      expect(executeActionMock).toHaveBeenCalledTimes(1);
      expect(executeActionMock).toHaveBeenCalledWith(
        'Alice',
        key,
        expect.objectContaining({ text: 'Which stone.', reply_to: REPLY_TO })
      );
      expect(sendMock).not.toHaveBeenCalled();
      expect(onCancelReply).not.toHaveBeenCalled();

      answerWith(true);
      expect(onCancelReply).toHaveBeenCalledTimes(1);
      expect(box.value).toBe('');
    }
  );

  const heardByAlice = makeReplyTarget({ mode: 'whisper', receiver_persona_ids: [2] });

  it('a whisper carries the whisper it answers', () => {
    answerIn(whisper, heardByAlice);
    write('Which stone.');
    expect(executeActionMock.mock.calls[0][2]).toMatchObject({ reply_to: REPLY_TO });
    expect(onCancelReply).not.toHaveBeenCalled();
    answerWith(true);
    expect(onCancelReply).toHaveBeenCalledTimes(1);
  });

  it('a whisper about a line the room heard goes to its listener without a link', () => {
    answerIn(whisper);
    write('Watch him.');
    expect(executeActionMock.mock.calls[0][1]).toBe('whisper');
    expect(executeActionMock.mock.calls[0][2]).not.toHaveProperty('reply_to');
    answerWith(true);
    expect(onCancelReply).toHaveBeenCalledTimes(1);
  });

  it('a scene pose that lands late leaves the banner of the line picked since', async () => {
    let land: () => void = () => {};
    submitPoseMock.mockImplementationOnce(() => new Promise<void>((done) => (land = done)));
    const scenePose = (lineId: number) => (
      <CommandInput
        character="Alice"
        sceneId="1"
        personaId={42}
        replyTarget={makeReplyTarget({ id: lineId, mode: 'pose' })}
        onCancelReply={onCancelReply}
      />
    );
    const { rerender } = render(scenePose(5));
    write('nods.');
    rerender(scenePose(6));
    land();
    await poseLands();
    expect(onCancelReply).not.toHaveBeenCalled();
  });

  it('a refused answer keeps the banner and the text', () => {
    answerIn(whisper, heardByAlice);
    const box = write('Which stone.');
    answerWith(false, 'You cannot reply to that.');
    expect(onCancelReply).not.toHaveBeenCalled();
    expect(screen.getByTestId('reply-context')).toBeInTheDocument();
    expect(box.value).toBe('Which stone.');
  });

  it('a line picked while the last answer is on its way keeps its banner', () => {
    const { rerender } = answerIn(whisper);
    write('Which stone.');
    rerender(
      <CommandInput
        character="Alice"
        composerMode={whisper}
        replyTarget={makeReplyTarget({ id: 6, mode: 'pose' })}
        onCancelReply={onCancelReply}
      />
    );
    answerWith(true);
    expect(onCancelReply).not.toHaveBeenCalled();
  });

  it('a companion carries it too, and never speaks into a whisper', async () => {
    mockUseMyCompanions.mockReturnValue({
      data: [
        {
          id: 42,
          name: 'Fenwick',
          archetype: { id: 1, name: 'Fox' } as CompanionSummary['archetype'],
          bonded_at: '2026-01-01T00:00:00Z',
          released_at: null,
          objectdb_id: null,
          is_present: true,
        },
      ],
    });
    const { rerender } = answerIn({ command: 'pose', targets: [], label: 'Pose' });
    const user = userEvent.setup();
    await user.click(screen.getByTestId('companion-selector-trigger'));
    await user.click(screen.getByText('Fenwick'));
    write('takes the bone.');
    expect(companionEmoteMock).toHaveBeenCalledWith(42, 'takes the bone.', expect.any(String), {
      reply_to: REPLY_TO,
    });
    await waitFor(() => expect(onCancelReply).toHaveBeenCalledTimes(1));

    companionEmoteMock.mockClear();
    rerender(<CommandInput character="Alice" composerMode={whisper} />);
    const box = write('growls at the door.');
    expect(companionEmoteMock).not.toHaveBeenCalled();
    expect(executeActionMock).not.toHaveBeenCalled();
    expect(toastErrorMock).toHaveBeenCalledTimes(1);
    expect(box.value).toBe('growls at the door.');
  });

  it('a line of a temporary scene is answered without a link', () => {
    answerIn(whisper, makeReplyTarget({ id: -1_800_000_000_000_001, mode: 'whisper' }));
    write('Which stone.');
    const sent = executeActionMock.mock.calls[0][2] as Record<string, unknown>;
    expect(sent).not.toHaveProperty('reply_to');
    answerWith(true);
    expect(onCancelReply).toHaveBeenCalledTimes(1);
  });

  it('says why a whisper to nobody here does not go out', () => {
    answerIn({ ...whisper, targets: [] }, null);
    const box = write('Which stone.');
    expect(executeActionMock).not.toHaveBeenCalled();
    expect(toastErrorMock).toHaveBeenCalledWith('That person is not here to hear a whisper.');
    expect(box.value).toBe('Which stone.');
  });

  it('table talk written to one table is not spoken at another', () => {
    answerIn({ ...table, placeId: 8 }, null);
    const box = write('folds.');
    expect(executeActionMock).not.toHaveBeenCalled();
    expect(toastErrorMock).toHaveBeenCalledWith('You are not at that place.');
    expect(box.value).toBe('folds.');
  });

  it.each([whisper, table])('a sentence that opens with "say" stays private ($command)', (mode) => {
    answerIn(mode, null);
    write('say nothing to her.');
    expect(sendMock).not.toHaveBeenCalled();
    expect(executeActionMock.mock.calls[0][2]).toMatchObject({ text: 'say nothing to her.' });
  });

  it('a page typed in a whisper is still a page', () => {
    answerIn(whisper, null);
    write('page Bob=on my way');
    expect(sendMock).toHaveBeenCalledWith('Alice', 'page Bob=on my way');
  });
});

// Regression for a page that was spoken to the room: the page row of the rail was left out when
// the whisper and the table were closed to a typed verb and to a companion (#5778).
describe('CommandInput keeps a page row private', () => {
  const pageRow: ComposerMode = {
    command: 'page',
    targets: ['Bob'],
    label: 'Page Bob',
    locked: true,
  };

  beforeEach(() => {
    [sendMock, executeActionMock, companionEmoteMock, toastErrorMock].forEach((mock) =>
      mock.mockClear()
    );
    sessionStorage.clear();
    mockUseMyCompanions.mockReturnValue({ data: [] });
  });

  function write(text: string): HTMLTextAreaElement {
    const box = screen.getByRole('textbox') as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: text } });
    fireEvent.keyDown(box, { key: 'Enter' });
    return box;
  }

  it.each(['say nothing to her yet', 'pose for the painter with me', 'ooc is fine by me'])(
    'a page that opens with a verb goes to its reader: %s',
    (text) => {
      render(<CommandInput character="Alice" composerMode={pageRow} />);
      write(text);
      expect(sendMock).toHaveBeenCalledExactlyOnceWith('Alice', `page Bob=${text}`);
      expect(executeActionMock).not.toHaveBeenCalled();
    }
  );

  it('a page typed to somebody else in a page row still goes to them', () => {
    render(<CommandInput character="Alice" composerMode={pageRow} />);
    write('page Nyx=on my way');
    expect(sendMock).toHaveBeenCalledExactlyOnceWith('Alice', 'page Nyx=on my way');
  });

  function haveFenwick() {
    mockUseMyCompanions.mockReturnValue({
      data: [
        {
          id: 42,
          name: 'Fenwick',
          archetype: { id: 1, name: 'Fox' } as CompanionSummary['archetype'],
          bonded_at: '2026-01-01T00:00:00Z',
          released_at: null,
          objectdb_id: null,
          is_present: true,
        },
      ],
    });
  }

  async function chooseFenwick() {
    const user = userEvent.setup();
    await user.click(screen.getByTestId('companion-selector-trigger'));
    await user.click(screen.getByText('Fenwick'));
  }

  // Regression for a typed page that the room read: with a companion chosen on a row the room
  // hears, the companion posed the whole line, `page Nyx=...` included.
  it.each([
    'page Nyx=the letter is under the stairs',
    '/page Nyx=the letter is under the stairs',
    'whisper Bob=not here',
  ])('a chosen companion never poses a typed command: %s', async (text) => {
    haveFenwick();
    render(
      <CommandInput character="Alice" composerMode={{ command: 'pose', targets: [], label: '' }} />
    );
    await chooseFenwick();
    write(text);
    expect(companionEmoteMock).not.toHaveBeenCalled();
    expect(sendMock).toHaveBeenCalledExactlyOnceWith('Alice', text.replace(/^\//, ''));
  });

  it('a chosen companion never poses a page to the room', async () => {
    haveFenwick();
    render(<CommandInput character="Alice" composerMode={pageRow} />);
    await chooseFenwick();
    const box = write('she knows about the letter');
    expect(companionEmoteMock).not.toHaveBeenCalled();
    expect(sendMock).not.toHaveBeenCalled();
    expect(toastErrorMock).toHaveBeenCalledTimes(1);
    expect(box.value).toBe('she knows about the letter');
  });
});

// Regression for a conversation nobody could answer: only the first person of a targeted thread
// was found under a mask (#5759), so a masked second one read as gone and held every line.
describe('CommandInput finds every masked person of a conversation', () => {
  afterEach(() => {
    mockRoomCharacters = [{ name: 'Bob', thumbnail_url: null, persona_id: 501 }];
  });

  it.each(['a man wearing a Stag Mask', 'Stag Mask (Rook)'])(
    'poses to two people when the second is shown as %s',
    (shown) => {
      sessionStorage.clear();
      executeActionMock.mockClear();
      mockRoomCharacters = [
        { name: 'Bob', thumbnail_url: null, persona_id: 501 },
        { name: shown, thumbnail_url: null, persona_id: 502 },
      ];
      render(
        <CommandInput
          character="Alice"
          composerMode={{
            command: 'pose',
            targets: ['Bob', 'Stag Mask'],
            targetPersonaId: 501,
            label: 'Pose to Bob, Stag Mask',
            locked: true,
          }}
        />
      );
      expect(screen.queryByTestId('tag-refusal')).not.toBeInTheDocument();
      const box = screen.getByRole('textbox');
      fireEvent.change(box, { target: { value: 'bows to them both.' } });
      fireEvent.keyDown(box, { key: 'Enter' });
      expectScenelessPose('bows to them both.', { target_names: ['Bob', 'Stag Mask'] });
    }
  );
});

// Regression for a page that was posted to a channel: a channel row posted every line, a typed
// command too, so everyone on the channel read `/page Bob=...`.
describe('CommandInput keeps a typed page off a channel', () => {
  const channelRow: ComposerMode = {
    command: 'channel',
    targets: [],
    label: 'Gossip',
    channelId: 7,
  };

  it.each(['/page Bob=meet me after', 'page Bob=meet me after'])(
    'sends %s to Bob and not to the channel',
    (text) => {
      sendMock.mockClear();
      sessionStorage.clear();
      mockUseMyCompanions.mockReturnValue({ data: [] });
      render(<CommandInput character="Alice" composerMode={channelRow} />);
      const box = screen.getByRole('textbox');
      fireEvent.change(box, { target: { value: text } });
      fireEvent.keyDown(box, { key: 'Enter' });
      expect(sendMock).toHaveBeenCalledExactlyOnceWith('Alice', 'page Bob=meet me after');
    }
  );
});

describe('CommandInput sends pub to the Public channel (#6266)', () => {
  const modes: Record<string, ComposerMode> = {
    'the room': { command: 'pose', targets: [], label: 'Pose in The Hall' },
    'a channel': { command: 'channel', targets: [], label: 'Gossip', channelId: 7 },
  };

  it.each([
    ['pub hi', 'the room'],
    ['/pub hi', 'the room'],
    ['/pub hi', 'a channel'],
  ])('sends %s typed in %s as the command', (text, where) => {
    sendMock.mockClear();
    submitPoseMock.mockClear();
    sessionStorage.clear();
    mockUseMyCompanions.mockReturnValue({ data: [] });
    render(<CommandInput character="Alice" composerMode={modes[where]} />);
    const box = screen.getByRole('textbox');
    fireEvent.change(box, { target: { value: text } });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(sendMock).toHaveBeenCalledExactlyOnceWith('Alice', 'pub hi');
    expect(submitPoseMock).not.toHaveBeenCalled();
  });

  it.each([
    ['Pub regulars fall silent as she enters.', 'the room'],
    ['pub after the meeting, usual back room', 'a channel'],
  ])('keeps the sentence "%s" typed in %s out of Public', (text, where) => {
    sendMock.mockClear();
    sessionStorage.clear();
    mockUseMyCompanions.mockReturnValue({ data: [] });
    render(<CommandInput character="Alice" composerMode={modes[where]} />);
    const box = screen.getByRole('textbox');
    fireEvent.change(box, { target: { value: text } });
    fireEvent.keyDown(box, { key: 'Enter' });
    expect(sendMock).not.toHaveBeenCalledWith('Alice', expect.stringMatching(/^pub\b/i));
  });
});

// Regression for #6054: a whisper that was not sent came back as a pose after a switch to
// another character, so one more press of Send would have shown it to the room.
describe('CommandInput keeps a whisper private (#6054)', () => {
  const toBob: ComposerMode = {
    command: 'whisper',
    targets: ['Bob'],
    targetPersonaId: 501,
    label: 'Whisper to Bob',
  };
  const poseHere: ComposerMode = { command: 'pose', targets: [], label: 'Pose in The Hall' };

  beforeEach(() => {
    executeActionMock.mockClear();
    submitPoseMock.mockClear();
    sessionStorage.clear();
    mockUseMyCompanions.mockReturnValue({ data: [] });
  });

  /** The game page's part: it holds the mode and drops it on a character or scene change. */
  function Page({ start, table }: { start?: ComposerMode; table?: number }) {
    const [who, setWho] = useState('Alice');
    const [mode, setMode] = useState<ComposerMode | undefined>(start);
    const lastWho = useRef(who);
    // As GamePage does it: the composer is a new one, and the mode goes in an effect after it.
    useEffect(() => {
      if (who !== lastWho.current) setMode(undefined);
      lastWho.current = who;
    }, [who]);
    return (
      <>
        <button onClick={() => setWho(who === 'Alice' ? 'Cara' : 'Alice')}>switch character</button>
        <button onClick={() => setMode(toBob)}>whisper from the card</button>
        <CommandInput
          key={who}
          character={who}
          composerMode={mode ?? poseHere}
          onModeChange={setMode}
          draftScope={`character:${who}`}
          isAtPlace={table !== undefined}
          currentPlaceId={table}
        />
      </>
    );
  }

  const box = () => screen.getByRole<HTMLTextAreaElement>('textbox');
  const switchCharacter = () => fireEvent.click(screen.getByText('switch character'));
  const modeButton = (name: RegExp) => screen.getByRole('button', { name });
  const expectWhispered = (text: string) => {
    expect(submitPoseMock).not.toHaveBeenCalled();
    expect(executeActionMock).toHaveBeenCalledExactlyOnceWith('Alice', 'whisper', {
      text,
      target_persona_id: 501,
      client_request_id: expect.any(String),
    });
  };

  it('is still a whisper after a switch to another character and back', () => {
    render(<Page start={toBob} />);
    fireEvent.change(box(), { target: { value: 'the key is under the stone' } });

    switchCharacter();
    expect(box().value).toBe('');
    expect(modeButton(/^Pose$/)).toBeInTheDocument();

    switchCharacter();
    expect(box().value).toBe('the key is under the stone');
    expect(modeButton(/^Whisper to Bob$/)).toBeInTheDocument();
    fireEvent.change(box(), { target: { value: 'the key is under the red stone' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    expectWhispered('the key is under the red stone');
  });

  it("leaves the other character's own unsent line as it was", () => {
    const pose = 'waits by the door';
    const key = draftStorageKey({ accountId: 0, personaId: 0, conversationKey: 'character:Cara' });
    sessionStorage.setItem(key, JSON.stringify({ content: pose, status: 'clean', mode: null }));
    render(<Page start={toBob} />);

    switchCharacter();
    expect(box().value).toBe(pose);
    expect(modeButton(/^Pose$/)).toBeInTheDocument();
  });

  it.each([
    { command: 'say', targets: [] },
    { command: 'whisper', targets: ['Cara'], targetPersonaId: 502 },
    null,
  ])('a refused line goes out as the whisper picked for it (refused as %o)', (mode) => {
    const key = draftStorageKey({ accountId: 0, personaId: 0, conversationKey: 'character:Alice' });
    const refused = { content: 'just for you', status: 'rejected', clientRequestId: 'req-1', mode };
    sessionStorage.setItem(key, JSON.stringify(refused));
    render(<Page />);

    fireEvent.click(screen.getByText('whisper from the card'));
    fireEvent.keyDown(box(), { key: 'Enter' });
    expectWhispered('just for you');
  });

  it('keeps a whisper that has nobody to hear it yet', () => {
    render(<Page start={{ command: 'whisper', targets: [], label: 'Whisper' }} />);
    fireEvent.change(box(), { target: { value: 'are you still there' } });

    switchCharacter();
    switchCharacter();
    expect(modeButton(/^Whisper$/)).toBeInTheDocument();
  });

  // Walking to another room without a scene changes the draft, and leaves the page's mode alone.
  it('is still a whisper after talk in another room', () => {
    const say: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    const room = (draftScope: string, mode: ComposerMode) => (
      <CommandInput
        character="Alice"
        composerMode={mode}
        onModeChange={vi.fn()}
        draftScope={draftScope}
      />
    );
    const { rerender } = render(room('room:1', toBob));
    fireEvent.change(box(), { target: { value: 'just for you' } });

    rerender(room('room:2', toBob));
    rerender(room('room:2', say));
    expect(modeButton(/^Say$/)).toBeInTheDocument();
    rerender(room('room:1', say));
    fireEvent.keyDown(box(), { key: 'Enter' });
    expectWhispered('just for you');
  });

  describe('over a line that did not get through', () => {
    const say: ComposerMode = { command: 'say', targets: [], label: 'Say' };
    const seed = (status: string, mode: object) => {
      const key = draftStorageKey({ accountId: 0, personaId: 0, conversationKey: 'room' });
      const line = { content: 'between us', clientRequestId: 'req-1', rejectionReason: 'Refused.' };
      sessionStorage.setItem(key, JSON.stringify({ ...line, status, mode }));
    };
    const composer = (mode: ComposerMode) => (
      <CommandInput
        character="Alice"
        composerMode={mode}
        onModeChange={vi.fn()}
        draftScope="room"
        isAtPlace
        currentPlaceId={1}
      />
    );

    it('a table picked in the scene page takes a refused say', () => {
      seed('rejected', say);
      const { rerender } = render(composer(say));
      rerender(composer({ command: 'tt', targets: [], label: 'Tabletalk', placeId: 1 }));
      fireEvent.keyDown(box(), { key: 'Enter' });
      expect(executeActionMock).toHaveBeenCalledExactlyOnceWith(
        'Alice',
        'pose',
        expect.objectContaining({ text: 'between us', place: 1 })
      );
    });

    it('the button names the mode a cut-off line goes out in', () => {
      seed('unknown', say);
      render(composer(toBob));
      expect(modeButton(/^Say$/)).toBeInTheDocument();
    });

    it('a new line in a whisper conversation leaves the refusal in sight', () => {
      const conversation = { ...toBob, locked: true };
      seed('rejected', conversation);
      const { rerender } = render(composer(conversation));
      expect(screen.getByText(/Refused\./)).toBeInTheDocument();
      rerender(composer({ ...conversation }));
      expect(screen.getByText(/Refused\./)).toBeInTheDocument();
    });
  });

  it('table talk stays at the table it was written at', () => {
    const { rerender } = render(
      <Page start={{ command: 'tt', targets: [], label: 'Tabletalk' }} table={1} />
    );
    fireEvent.change(box(), { target: { value: 'deals the cards' } });

    switchCharacter();
    switchCharacter();
    expect(modeButton(/^Tabletalk$/)).toBeInTheDocument();
    rerender(<Page table={2} />);
    fireEvent.change(box(), { target: { value: 'deals the last cards' } });
    fireEvent.keyDown(box(), { key: 'Enter' });
    expect(executeActionMock).not.toHaveBeenCalled();
    expect(box().value).toBe('deals the last cards');

    rerender(<Page table={1} />);
    fireEvent.keyDown(box(), { key: 'Enter' });
    expect(executeActionMock).toHaveBeenCalledExactlyOnceWith(
      'Alice',
      'pose',
      expect.objectContaining({ text: 'deals the last cards', place: 1 })
    );
  });

  it('keeps text that was already typed when the whisper was begun', () => {
    render(<Page />);
    fireEvent.change(box(), { target: { value: 'meet me later' } });
    fireEvent.click(screen.getByText('whisper from the card'));

    switchCharacter();
    switchCharacter();
    fireEvent.keyDown(box(), { key: 'Enter' });
    expectWhispered('meet me later');
    act(() =>
      emitActionResult({
        success: true,
        message: null,
        data: null,
        client_request_id: lastDispatchedRequestId(),
      })
    );
    expect(box().value).toBe('');
    expect(modeButton(/^Whisper to Bob$/)).toBeInTheDocument();
  });

  it('picks who to whisper to from the people here, and lets go when Say is picked', async () => {
    const user = userEvent.setup();
    render(<Page />);
    await user.click(modeButton(/^Pose$/));
    await user.click(screen.getByRole('menuitem', { name: 'Whisper' }));
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Bob' }));
    fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'over here' } });

    await user.click(modeButton(/^Whisper to Bob$/));
    await user.click(screen.getByRole('menuitem', { name: 'Say' }));
    expect(await screen.findByRole('button', { name: 'Say' })).toBeInTheDocument();
    expect(box().value).toBe('over here');

    switchCharacter();
    switchCharacter();
    expect(modeButton(/^Pose$/)).toBeInTheDocument();
  });
});

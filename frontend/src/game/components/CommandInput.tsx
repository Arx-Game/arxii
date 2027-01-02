import { useState, useCallback, useEffect, useMemo, useRef, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { postChannelMessage } from '@/channels/api';
import { addMessageToCache } from '@/channels/queries';
import { queryClient } from '@/queryClient';
import { useGameSocket } from '@/hooks/useGameSocket';
import { useActionResult } from '@/hooks/actionResultBus';
import { NOT_IN_WORLD } from '@/hooks/types';
import type { ActionResultPayload, RoomStateObject } from '@/hooks/types';
import { useDraftStore, readStoredDraft } from '@/game/useDraftStore';
import type { Draft, DraftKey, DraftMode, DraftScopeSettling } from '@/game/useDraftStore';
import { readComposerLine, uniqueNames, withTargetAdded } from '@/game/composerLine';
import type { ComposerLine } from '@/game/composerLine';
import { RichTextInput } from '@/components/RichTextInput';
import { PersonaAvatar } from '@/components/PersonaAvatar';
import { COMMANDS_MODE, ModeSelector, type WhisperTarget } from '@/scenes/components/ModeSelector';
import { StaffConsole } from './StaffConsole';
import { LanguageSelector } from './LanguageSelector';
import { CompanionSelector } from './CompanionSelector';
import { companionEmote } from '@/companions/api';
import type { CompanionSummary } from '@/companions/types';
import { ActionAttachment, type AttachmentTarget } from '@/scenes/components/ActionAttachment';
import {
  EntranceTechniqueAttachment,
  type EntranceTechniqueSelection,
} from '@/scenes/components/EntranceTechniqueAttachment';
import { useRefreshPendingUnlinkedActions } from '@/scenes/hooks/usePendingUnlinkedActions';
import type { TargetCandidate } from '@/scenes/components/TargetPicker';
import { useAppDispatch, useAppSelector } from '@/store/hooks';
import { addFeedNote } from '@/store/gameSlice';
import { FeelingRow } from '@/magic/components/FeelingRow';
import { ReachRow } from '@/magic/components/ReachRow';
import { ReflectingOnRow } from '@/magic/components/ReflectingOnRow';
import { SineatingRow } from '@/magic/components/SineatingRow';
import {
  useMoodChoices,
  useRefreshFeeling,
  useRefreshRecordedActs,
  useRefreshReflectionOptions,
  useRefreshSineating,
  useResonanceCatalog,
} from '@/magic/queries';
import { feelingFields, NO_FEELING, type FeelingDraft } from '@/magic/feeling';
import { NO_REACH, reachFields, type ReachDraft } from '@/magic/reach';
import { SettleAuraDialog } from '@/magic/components/SettleAuraDialog';
import { useSettleAuraRequests } from '@/magic/settleAuraRequest';
import {
  isReflecting,
  isReflectionIncomplete,
  NO_REFLECTION,
  reflectionIncompleteLine,
  reflectionFields,
  type ReflectionDraft,
} from '@/magic/reflection';
import { isSineating, NO_SINEATING, sineatingFields, type SineatingDraft } from '@/magic/sineating';
import { CheckContext } from '@/quirks/components/CheckContext';
import { NO_CHECK_CONTEXT, checkContextFields, entryTagFields } from '@/quirks/checkContext';
import type { CheckContextDraft } from '@/quirks/types';
import type { MyRosterEntry } from '@/roster/types';
import { refreshSceneFeedRow } from '@/scenes/sceneFeedCache';
import type { Interaction } from '@/scenes/types';
import type { ActionAttachmentInfo, AttachedActionFields } from '@/scenes/actionTypes';
import {
  AttachedActionSetUp,
  type AttachedActionSetUpHandle,
} from '@/scenes/components/AttachedActionSetUp';
import { createActionRequest } from '@/scenes/actionQueries';
import { useUnsavedNavigationGuard } from '../useUnsavedNavigationGuard';
import { submitPose, fetchScene, sceneKeys, fetchPoseSubmission } from '@/scenes/queries';
import type { SceneDetail, SubmitPoseResult } from '@/scenes/queries';
import { isGameWritten } from '@/scenes/hooks/useThreading';
import { replyFields } from '@/scenes/replyFields';
import { replyReachability } from '@/scenes/replyReachability';
import { tagReachability } from '@/scenes/tagReachability';
import { excerptOf } from '@/lib/formatParser';

export interface ComposerMode {
  command: string; // "pose" | "say" | "tt" | "whisper"
  targets: string[]; // persona names for @targeting
  /**
   * The face behind `targets[0]` (#5759). A whisper goes to this persona, and a pose finds them
   * in the room by it, never by the name: a mask reads one way on a line and another in the
   * room, and two people can wear the same one.
   */
  targetPersonaId?: number;
  label: string; // "Pose -> The Grand Ballroom"
  /** #2165: audience is fixed by the active conversation tab — mode switching disabled. */
  locked?: boolean;
  /**
   * #3299: the channel a `channel` mode posts to, through the channels REST API.
   * A channel row in the rail sets it only once the player has a speaker chosen
   * there; without it nothing is sent.
   */
  channelId?: number;
  /** #5778: the table a `tt` mode speaks at, when a conversation or an answer names one. */
  placeId?: number;
}

// #3069 — `page` is a real OOC telnet command (CmdPage,
// commands/evennia_overrides/communication.py); it has no telnet alias
// (no `tell`), so it's the only addition here. Without it, `page
// <name>=<message>` typed while a composer mode is set (pose/say/etc.) gets
// wrapped by buildFullCommand into IC prose instead of reaching CmdPage
// verbatim as OOC. `ooc` (#4337) is here for the same reason: `ooc <message>`
// is OOC speech to the room, and wrapped into a pose it would be the very IC
// line it exists not to be. `pub <message>` (#6266) talks on the Public channel.
const KNOWN_COMMANDS: ReadonlySet<string> = new Set([
  'pose',
  'say',
  'emit',
  'emote',
  'whisper',
  'tt',
  'tabletalk',
  'page',
  'ooc',
  'pub',
]);

// #2993 — the language selector only makes sense for speech modes (comprehension
// gating applies to say/whisper/mutter; pose/emit/tt carry no in-fiction language).
const SPEECH_COMPOSER_MODES = new Set(['say', 'whisper', 'mutter']);
const MAX_POSE_LENGTH = 10_000;

// #3760 Task 10 — composer modes dispatched via `executeAction` (structured
// ack + idempotency) instead of raw WS text. `tt` (tabletalk) dispatches
// through the same registry action as `pose` (key `"pose"`), scoped to the
// `currentPlaceId` prop -- when it's unresolved (not currently at a place,
// or the places query hasn't loaded yet) tt falls back to the legacy
// `send()` path rather than risk broadcasting room-wide.
const EXECUTE_ACTION_SPEECH_MODES = new Set(['say', 'whisper', 'tt']);

/** Said when a whisper names somebody this room does not hold; the text stays in the composer. */
const WHISPER_TARGET_ABSENT = 'That person is not here to hear a whisper.';
/** Said when table talk is sent from no table; the text stays in the composer. */
const TABLE_TALK_NO_PLACE = 'You are not at a table. Take a seat first.';
/** Said when table talk is written to a table the player is not at; the server's own words. */
const TABLE_TALK_OTHER_PLACE = 'You are not at that place.';
/** Said when a companion is chosen in a conversation the room does not hear; the text stays. */
const COMPANION_NOT_PRIVATE =
  "The whole room would see your companion's pose. Pick 'as self' to send this line.";

/** No command names yet (before the first `commands` frame): one stable empty list. */
const NO_COMMAND_NAMES: readonly string[] = [];
/** No room yet, or nobody in it: one stable empty list, so the selector does not re-render. */
const NO_ROOM_CHARACTERS: RoomStateObject[] = [];
/**
 * Modes where a leading `@Nyx` addresses someone here (#4346, #5703); elsewhere it is just
 * text. Their telnet commands run the server's target parser (`parse_targets_from_text`),
 * which reads a leading `@@` as the escape. Whisper and page do not, so they are sent the
 * spoken text instead.
 */
const ADDRESSING_MODES: ReadonlySet<string> = new Set(['pose', 'emit', 'say', 'tt']);
/** Modes where an `@` word naming nobody here is held; speech that names nobody is sent. */
const HOLDING_MODES: ReadonlySet<string> = new Set(['pose', 'emit']);

/** Keep retries in their original speech mode, even after the live mode changes. */
function resolveSpeechMode(
  composerMode: ComposerMode | undefined,
  draft: Pick<Draft, 'status' | 'mode'>,
  hasExplicitCommandOverride: boolean
) {
  const liveSpeechMode: DraftMode | null =
    !hasExplicitCommandOverride &&
    composerMode &&
    EXECUTE_ACTION_SPEECH_MODES.has(composerMode.command)
      ? {
          command: composerMode.command,
          targets: composerMode.targets,
          ...(composerMode.placeId !== undefined ? { placeId: composerMode.placeId } : {}),
          targetPersonaId: composerMode.targetPersonaId,
        }
      : null;
  const resolvedSpeechMode = draft.status !== 'clean' && draft.mode ? draft.mode : liveSpeechMode;
  return { liveSpeechMode, resolvedSpeechMode };
}

/**
 * Who is told the result of an action written in this mode (#5381). A whisper's action is
 * whispered and table talk's stays at the table; any other mode leaves the action's own
 * default. The server also follows the stored line, but a scene that stores nothing has
 * no line to follow, so the composer says it outright.
 */
function carriedDelivery(command: string | undefined, atPlace: boolean): { delivery?: string } {
  if (command === 'whisper') return { delivery: 'whisper' };
  // The server refuses table talk from someone at no place, and the line itself falls
  // back to the room then, so the action keeps its default as well.
  if (command === 'tt' && atPlace) return { delivery: 'table_talk' };
  return {};
}

/** A whisper cannot be dispatched without an addressee. */
function missingWhisperTarget(mode: DraftMode | null): boolean {
  return mode?.command === 'whisper' && mode.targets.length === 0;
}

/** The modes an unsent text keeps, whatever the page's own mode does. */
const PRIVATE_DRAFT_MODES = new Set(['whisper', 'tt']);

/** The word a player reads for a mode's command. */
function modeWord(command: string): string {
  return command === 'tt' ? 'Tabletalk' : command.charAt(0).toUpperCase() + command.slice(1);
}

/** What the mode button and the empty box call a stored mode. */
function draftModeLabel({ command, targets }: DraftMode): string {
  const label = modeWord(command);
  return command === 'whisper' && targets.length > 0 ? `${label} to ${targets[0]}` : label;
}

/** Whether two page modes are the same pick: the page also makes a new object for an old one. */
function samePick(one: ComposerMode | undefined, other: ComposerMode): boolean {
  return (
    one?.command === other.command &&
    one.targetPersonaId === other.targetPersonaId &&
    one.placeId === other.placeId &&
    one.locked === other.locked
  );
}

/**
 * The whisper or table talk a text is written in, or null. A locked one has its own draft. Table
 * talk keeps the table it was begun at, which is `tableId` where the mode names none.
 */
function privateModeOf(mode: ComposerMode | undefined, tableId?: number | null): DraftMode | null {
  if (!mode || mode.locked) return null;
  const { command, targets, targetPersonaId } = mode;
  if (command === 'whisper') return { command, targets, targetPersonaId };
  if (command !== 'tt') return null;
  return { command, targets, targetPersonaId, placeId: mode.placeId ?? tableId ?? undefined };
}

/** An explicit command or a non-pose mode must not use the pose endpoint. */
function isPoseDispatch(
  explicitCommand: boolean,
  mode: DraftMode | ComposerMode | null | undefined
): boolean {
  return !explicitCommand && (!mode || mode.command === 'pose');
}

/** The line a send reads: prose, or a command, never a held line. */
type SendableLine = Exclude<ComposerLine, { kind: 'held' }>;

/** What the line SAYS once its escape is read; a command goes as typed. */
function spokenOf(line: SendableLine, trimmed: string): string {
  return line.kind === 'prose' ? line.spoken : trimmed;
}

/** The leading `@` names a prose line addresses; a command addresses nobody. */
function typedTargetsOf(line: SendableLine): string[] {
  return line.kind === 'prose' ? line.targets : [];
}

/** The modes the whole room does not hear. */
const PRIVATE_MODES: ReadonlySet<string> = new Set(['whisper', 'tt', 'page']);

/** Rows the whole room is not reading, where a typed verb may only be a sentence. */
const VERBS_ARE_SENTENCES: ReadonlySet<string> = new Set([...PRIVATE_MODES, 'channel']);

/**
 * A `/`, `+` or `@command` line is a command whatever the mode, and so is a typed known verb.
 * In a whisper, table talk, a page or a channel the verb must say who it is for
 * (`page Bob=...`): "say nothing to her" is a sentence there, and as a command it would be
 * spoken to the room (#5778). `pub` reaches the whole game, so unslashed it is a command in
 * small letters only: "Pub regulars fall silent" is a pose (#6266).
 */
function isExplicitCommand(firstWord: string, line: SendableLine, mode?: string): boolean {
  if (line.kind === 'command') return true;
  if (!KNOWN_COMMANDS.has(firstWord)) return false;
  if (firstWord === 'pub' && !line.spoken.startsWith('pub')) return false;
  if (!mode || !VERBS_ARE_SENTENCES.has(mode)) return true;
  return (firstWord === 'page' || firstWord === 'whisper') && line.spoken.includes('=');
}

/** The mode the legacy socket line is built against, without its label. */
function socketModeOf(mode: DraftMode | ComposerMode | undefined): ComposerMode | undefined {
  return mode ? { command: mode.command, targets: mode.targets, label: '' } : undefined;
}

/**
 * Builds the socket line for a read composer line given the active composer
 * mode. A command (`/look`, `@desc ...`, `+friend ...`, #3857/#4346) goes as
 * read; prose goes through the mode. When the prose already starts with an
 * explicit known command, or there is no composer mode, it is sent verbatim.
 */
function buildFullCommand(line: SendableLine, composerMode?: ComposerMode): string {
  if (line.kind === 'command') return line.line;
  if (!composerMode) return line.socketText;

  const firstWord = line.socketText.split(' ')[0].toLowerCase();
  if (isExplicitCommand(firstWord, line, composerMode.command)) return line.socketText;

  if (composerMode.command === 'whisper' && composerMode.targets.length > 0) {
    return `whisper ${composerMode.targets[0]}=${line.spoken}`;
  }
  // A page row in the rail (#4129) addresses the composer to its correspondent.
  if (composerMode.command === 'page' && composerMode.targets.length > 0) {
    return `page ${composerMode.targets[0]}=${line.spoken}`;
  }
  // The server unescapes only a LEADING `@@`, so the doubled form is right only
  // when the typed text opens the command's arguments: a parsing verb with no
  // picked targets in front of it (#4346).
  const targets = composerMode.targets;
  const text =
    ADDRESSING_MODES.has(composerMode.command) && targets.length === 0
      ? line.socketText
      : line.spoken;
  const targetStr = targets.length > 0 ? ` @${targets.join(',@')} ` : ' ';
  return `${composerMode.command}${targetStr}${text}`;
}

interface CommandInputProps {
  character: MyRosterEntry['name'];
  /**
   * The active character's sheet id (the character's own id) — reads what a pose can reflect
   * on (#5124). Omitted, the "Reflecting on" row is not offered.
   */
  characterSheetId?: number | null;
  composerMode?: ComposerMode;
  onModeChange?: (mode: ComposerMode) => void;
  targetToAppend?: string | null;
  onTargetConsumed?: () => void;
  sceneId?: string;
  actionAttachment?: ActionAttachmentInfo | null;
  onActionAttach?: (action: ActionAttachmentInfo) => void;
  onActionDetach?: () => void;
  /**
   * Send the attached action once the pose, say, whisper or table talk it goes with is
   * accepted. `clientRequestId` is that send's own id, which the server links the action
   * to; it is absent for a line that went as raw text. `context` is what the action's roll
   * is about, the reverie spent on it, and its set-up: effort, thread pull and aim (#5381).
   */
  onSubmitAction?: (
    action: ActionAttachmentInfo,
    clientRequestId?: string,
    context?: AttachedActionFields
  ) => void;
  /** Persona id for the active character — used to call submit_pose REST endpoint. */
  personaId?: number | null;
  /** IDs of the persona's unlinked ACTION interactions in this scene (from usePendingUnlinkedActions). */
  pendingActionIds?: number[];
  /** IDs the user has explicitly detached — these will be omitted from action_link_ids. */
  detachedActionIds?: number[];
  /** Called after a successful pose submit so the parent can clear detachedActionIds. */
  onPoseSubmitted?: () => void;
  /**
   * Whether the viewer's active persona is currently present at a Place in
   * this scene (#2156) — gates the `tt` (tabletalk) mode in `ModeSelector`.
   * Derived by the composition root (`GamePage`/`SceneDetailPage`) from the
   * shared `['scene-places', id]` query so it dedupes with `PlaceBar`'s own
   * fetch. Defaults to `false` when omitted.
   */
  isAtPlace?: boolean;
  /**
   * The Place the viewer's active persona is currently present at, if any
   * (#3760 Task 10 fix) — the `pk` `tt` dispatches via `executeAction` as
   * the registry `pose` action's `place` kwarg. Same derivation/dedupe as
   * `isAtPlace` (from `GamePage`/`SceneDetailPage`'s shared
   * `['scene-places', id]` query); `null`/omitted falls back to the legacy
   * `send()` path for tt.
   */
  currentPlaceId?: number | null;
  /**
   * Human-readable name of the Place `currentPlaceId` refers to, if any
   * (#3787 Screen 3) -- used only for the pre-emptive reply refusal's hint
   * text ("Leave <name> to answer this. Your draft is kept.").
   */
  currentPlaceName?: string | null;
  /**
   * The "speaking as" identity chip (#2166 Decision 3) — the character whose
   * voice this composer speaks in. Rendered at the START of `leftSlot`,
   * before `ModeSelector`, whenever provided; absent for legacy callers that
   * haven't been threaded yet. Mis-attributed poses are the multi-character
   * equivalent of the wrong-scene-pose bug, so this is always-on (not gated
   * behind having more than one character) once the caller supplies it.
   */
  speakingAs?: { name: string; thumbnailUrl: string | null };
  /**
   * Enter sends and Shift+Enter breaks the line (the default; #3818 made the
   * narrative composer use it too). `false` keeps Enter for paragraphs and
   * sends on Cmd/Ctrl+Enter, for any surface that wants that.
   */
  submitOnEnter?: boolean;
  /** Staff see the Commands mode and the console (#3857). */
  isStaff?: boolean;
  /** Account/context-scoped draft key. Drafts remain per-tab and never contain received text. */
  draftScope?: string;
  /**
   * Whether `draftScope` is still settling, and which conversation it names
   * while it does (#3784) — `GameWindow`'s room-anchor scope carries a
   * `room:unknown` placeholder during "Entering world", before the first
   * `room_state` identifies the room. Declaring it lets the draft move with
   * the scope when it settles instead of being stranded under the
   * placeholder; see `DraftScopeSettling`. Omit it entirely when the scope is
   * settled from the first render (a conversation tab, a scene composer).
   */
  draftScopeSettling?: DraftScopeSettling;
  /**
   * Human-readable current place name (#3760 demo-fidelity review), e.g.
   * "the Gilded Hart" — used only for the stranded-draft banner's copy. Never
   * falls back to `draftScope` itself, which is an internal cache key, not
   * display text.
   */
  roomName?: string;
  replyTarget?: Interaction | null;
  onCancelReply?: () => void;
  ready?: boolean;
}

type ComposerBanner = 'stranded' | 'pending' | 'rejected' | 'unknown' | null;

/** A reopened send takes precedence over the live delivery-state banners. */
function getComposerBanner(draft: Draft, isStrandedDraft: boolean): ComposerBanner {
  if (isStrandedDraft) return 'stranded';
  if (draft.status === 'pending') return 'pending';
  if (draft.status === 'rejected' && draft.rejectionReason) return 'rejected';
  if (draft.status === 'unknown') return 'unknown';
  return null;
}

/**
 * The mark's line in a pose action's result (#5327): `data.mark_line`, empty when the pose
 * carried no mark. The same line also ends the result's message, after any reflection's line.
 */
function markLineOf(payload: ActionResultPayload): string {
  const line = payload.data?.mark_line;
  return typeof line === 'string' ? line : '';
}

/**
 * The refusal line of a declared feeling in a pose action's result (#5614): empty unless the pose
 * posted and the feeling was not recorded (`data.mood_recorded` is false).
 */
function moodLineOf(payload: ActionResultPayload): string {
  if (payload.data?.mood_recorded !== false) return '';
  const line = payload.data?.mood_line;
  return typeof line === 'string' ? line : '';
}

export function CommandInput({
  character,
  characterSheetId = null,
  composerMode: chosenMode,
  onModeChange,
  targetToAppend,
  onTargetConsumed,
  sceneId,
  actionAttachment,
  onActionAttach,
  onActionDetach,
  onSubmitAction,
  personaId,
  pendingActionIds,
  detachedActionIds,
  onPoseSubmitted,
  isAtPlace,
  currentPlaceId,
  currentPlaceName,
  speakingAs,
  submitOnEnter = true,
  draftScope,
  draftScopeSettling,
  roomName,
  isStaff = false,
  replyTarget,
  onCancelReply,
  ready = true,
}: CommandInputProps) {
  // The box grows with what is written. Five empty lines on a phone are lines of the story
  // the writer is answering, so it starts at two there.
  const emptyRows = window.matchMedia?.('(max-width: 767px)')?.matches ? 2 : 5;
  // Sent-command recall (ArrowUp). Session-only and deliberately NOT part of
  // the draft: it is a log of what already went out, not composer state.
  const [history, setHistory] = useState<string[]>([]);
  const [historyIndex, setHistoryIndex] = useState<number>(-1);
  // #3294 — pose as this bonded, present companion instead of yourself. Sticky
  // (not one-shot like isEntrance) until the player clears it back to
  // "as self" — puppeting a companion is usually more than one line.
  const [asCompanion, setAsCompanion] = useState<CompanionSummary | null>(null);
  // #2183 — optional technique+target attached to the next entrance pose.
  const [entranceTechnique, setEntranceTechnique] = useState<EntranceTechniqueSelection | null>(
    null
  );
  // #5124 — what this pose reflects on, if anything. Cleared once the pose lands, so a
  // refused or failed send keeps the writer's pick along with their text.
  const [reflection, setReflection] = useState<ReflectionDraft>(NO_REFLECTION);
  const refreshReflectionOptions = useRefreshReflectionOptions(characterSheetId);
  // #5177 — a plea or a ritual this pose carries, if anything. A pose carries a reflection or
  // a Sineating, never both: picking one clears the other. Cleared once the pose lands.
  const [sineating, setSineating] = useState<SineatingDraft>(NO_SINEATING);
  const refreshSineating = useRefreshSineating(characterSheetId);
  // #5308, #5327 — the resonance this pose reaches for and the act it points at, if any (an act
  // makes it a mark). Cleared once the pose lands.
  const [reach, setReach] = useState<ReachDraft>(NO_REACH);
  const refreshRecordedActs = useRefreshRecordedActs(characterSheetId ?? null);
  // #5614 — the feeling this pose declares, if any: a word, and with a reason the levels it adds.
  // Cleared once the pose lands.
  const [feeling, setFeeling] = useState<FeelingDraft>(NO_FEELING);
  const refreshFeeling = useRefreshFeeling(characterSheetId ?? null);
  const hasFeelings = (useMoodChoices(characterSheetId ?? null).data?.length ?? 0) > 0;
  // #5381 — the goal and the like or struggle this pose is about and, with an action attached,
  // the reverie spent on its roll. Cleared once the pose lands.
  const [checkContext, setCheckContext] = useState<CheckContextDraft>(NO_CHECK_CONTEXT);
  // The Context holds the resonance mark too (call 95); with no resonance to reach for, and
  // nothing else to show, there is no Context.
  const hasResonances = (useResonanceCatalog().data?.length ?? 0) > 0;
  const refreshPendingActions = useRefreshPendingUnlinkedActions();
  const changeReflection = useCallback((next: ReflectionDraft) => {
    setReflection(next);
    if (next.option !== null || next.choice !== null) setSineating(NO_SINEATING);
  }, []);
  const changeSineating = useCallback((next: SineatingDraft) => {
    setSineating(next);
    if (isSineating(next)) setReflection(NO_REFLECTION);
  }, []);
  // The `client_request_id` of a socket-sent pose that carries a reflection, until its ack.
  const reflectedSendRef = useRef<string | null>(null);
  // The rite of settling, opened by the button on the feed card a recorded reflection adds.
  const [settleOpen, setSettleOpen] = useState(false);
  const openSettle = useCallback(() => setSettleOpen(true), []);
  useSettleAuraRequests(openSettle);
  const dispatch = useAppDispatch();
  const showReflectionLine = useCallback(
    (line: string, recorded: boolean) => {
      if (!recorded) {
        toast.error(line);
        return;
      }
      // A card in the writer's own feed, with the button; nobody else is told.
      dispatch(
        addFeedNote({
          character,
          note: {
            kind: 'system',
            content: line,
            timestamp: new Date().toISOString(),
            settle: true,
          },
        })
      );
    },
    [dispatch, character]
  );
  // The writer's own lines after a Sineating: what the plea or the ritual did. Nobody else is told.
  const showSineatingLine = useCallback(
    (line: string, recorded: boolean) => {
      if (!recorded) {
        toast.error(line);
        return;
      }
      for (const part of line.split('\n').filter((text) => text.trim() !== '')) {
        dispatch(
          addFeedNote({
            character,
            note: { kind: 'system', content: part, timestamp: new Date().toISOString() },
          })
        );
      }
    },
    [dispatch, character]
  );
  // The writer's own line after a mark (#5327): what it paid, or why it paid nothing and what to
  // do next. Nobody else is told.
  const showMarkLine = useCallback(
    (line: string, paid: boolean) => {
      if (!paid) {
        toast.error(line);
        return;
      }
      dispatch(
        addFeedNote({
          character,
          note: { kind: 'system', content: line, timestamp: new Date().toISOString() },
        })
      );
    },
    [dispatch, character]
  );
  // The `client_request_id` of a socket-sent pose that carries a reach or a mark, until its ack.
  const reachedSendRef = useRef<string | null>(null);
  // The `client_request_id` of a socket-sent pose that declares a feeling, until its ack.
  const feltSendRef = useRef<string | null>(null);
  const submittingRef = useRef(false);
  const { send, sendConsole, executeAction: runAction } = useGameSocket();
  // #5778 — the line the last send answered, so its banner goes when that send is acknowledged
  // and stays when it is refused.
  const answeredRef = useRef<{ clientRequestId: string; lineId: number } | null>(null);
  const markAnswer = useCallback(
    (clientRequestId: string) => {
      answeredRef.current = replyTarget ? { clientRequestId, lineId: replyTarget.id } : null;
    },
    [replyTarget]
  );
  // Read through a ref: a REST send settles from the render it was sent in, and the player may
  // have picked another line to answer since. That one is still to be sent.
  const bannerRef = useRef({ lineId: replyTarget?.id, drop: onCancelReply });
  useEffect(() => {
    bannerRef.current = { lineId: replyTarget?.id, drop: onCancelReply };
  }, [replyTarget, onCancelReply]);
  const settleAnswer = useCallback((clientRequestId: string) => {
    const answered = answeredRef.current;
    if (answered?.clientRequestId !== clientRequestId) return;
    answeredRef.current = null;
    if (bannerRef.current.lineId === answered.lineId) bannerRef.current.drop?.();
  }, []);
  const isCommandsMode = chosenMode?.command === COMMANDS_MODE;

  const activeCharacter = useAppSelector((state) => state.game.active);
  const roomCharacters = useAppSelector((state) => {
    if (!activeCharacter) return NO_ROOM_CHARACTERS;
    const room = state.game.sessions[activeCharacter]?.room;
    return room?.characters ?? NO_ROOM_CHARACTERS;
  });
  // #4346 — every name this character can type a command by, so `@desc` reads as
  // a command and `@Nyx` as someone to address.
  const commandNames = useAppSelector((state) => {
    if (!activeCharacter) return NO_COMMAND_NAMES;
    return state.game.sessions[activeCharacter]?.commandNames ?? NO_COMMAND_NAMES;
  });
  // Before a `room_state` (or on a page with no live session) nobody is known to
  // be here, so nobody can be called absent either.
  const roomKnown = useAppSelector((state) =>
    activeCharacter ? Boolean(state.game.sessions[activeCharacter]?.room) : false
  );
  // #3867 — the entrance is the first pose, not a toggle: a state the composer
  // shows until the room's own `room_state` says this character has entered
  // the live scene. The server marks the pose whatever is sent; `pose_kind`
  // below just agrees with it.
  const viewerEntered = useAppSelector((state) => {
    if (!activeCharacter) return null;
    return state.game.sessions[activeCharacter]?.scene?.viewer_entered ?? null;
  });
  const isEntrance = Boolean(sceneId) && viewerEntered === false;
  // Optional chained even though `RootState.auth` isn't nullable in the real
  // store: several existing tests mock `@/store/hooks` with a partial state
  // that omits `auth` entirely, and this must not throw for them.
  const accountId = useAppSelector((state) => state.auth?.account?.id) ?? 0;

  // #3760 Task 10 / #3784 — THE draft store, and the only one. Keyed by
  // `draftScope` (falling back to a per-character default); mode-switching
  // within one conversation tab already shares a single textarea, so one
  // slot per tab covers say/whisper/tt/pose alike.
  //
  // #3784 — `draft.content` IS the textarea's value. The composer used to
  // also keep a separate `arx:play-draft:v1:<scope>` string that was what
  // actually hydrated the textarea, hand-synced with this store in five
  // places (`handleChange`, `clearStoredDraft`, the REST-pose success
  // branch, the WS ack handler, the legacy-WS fallback). Every new
  // draft-touching call site had to remember all five, which is precisely
  // the bug #3760's final review caught in the fallback branch (v1 cleared,
  // v2 left `pending`, so the stranded banner re-rendered over an empty
  // textarea). One store, so there is nothing left to keep in agreement.
  const { data: sceneDetail } = useQuery<SceneDetail>({
    queryKey: sceneKeys.detail(sceneId ?? ''),
    queryFn: () => fetchScene(sceneId!),
    enabled: !!sceneId,
  });
  // A temporary scene keeps no log, so its drafts stay in memory (#5482).
  const draftInMemoryOnly = sceneDetail?.is_ephemeral === true;
  const draftKey = useMemo<DraftKey>(
    () => ({
      accountId,
      personaId: personaId ?? 0,
      conversationKey: draftScope ?? `character:${character}`,
      memoryOnly: draftInMemoryOnly,
    }),
    [accountId, personaId, draftScope, character, draftInMemoryOnly]
  );
  // Destructured rather than held as a `draftStore` object: the hook returns
  // a fresh object literal every render, so an effect or callback that
  // depended on it would re-run every render. Each function below is a
  // `useCallback` keyed on the draft key, which is what the deps arrays
  // actually want. `reject` is aliased because this file is dense with
  // promise chains, where a bare `reject` reads as a promise rejector.
  const {
    draft,
    setContent: storeContent,
    pickMode,
    beginSend,
    acknowledge,
    reject: rejectDraft,
    markUnknown,
    discard,
    storageUnavailable,
  } = useDraftStore(draftKey, draftScopeSettling);
  // The page's mode changes on its own, with the character, the scene and what was said in
  // another room, but the text stays. Text written as a whisper or table talk stays one until
  // the player picks another mode for it (#6054).
  const { mode: draftMode, status: draftStatus } = draft;
  const writingMode = useMemo<ComposerMode | undefined>(() => {
    if (chosenMode?.locked || !draftMode || !PRIVATE_DRAFT_MODES.has(draftMode.command)) {
      return chosenMode;
    }
    return { ...draftMode, label: draftModeLabel(draftMode) };
  }, [chosenMode, draftMode]);
  // A send that is still on its way, or was cut off, goes out in the mode it was sent in, so the
  // box says that one whatever is picked meanwhile.
  const composerMode = useMemo<ComposerMode | undefined>(() => {
    const unanswered = draftStatus === 'pending' || draftStatus === 'unknown';
    if (!unanswered || !draftMode || chosenMode?.locked) return writingMode;
    if (draftMode.command === writingMode?.command) return writingMode;
    return { ...draftMode, label: draftModeLabel(draftMode) };
  }, [chosenMode, draftMode, draftStatus, writingMode]);
  // Once the player goes on with such a text the page takes its mode, so that the next line has
  // it too. The next line of table talk belongs to the table the player is at by then.
  const keepPrivate = useCallback(() => {
    if (!writingMode || writingMode === chosenMode) return;
    const { command, targetPersonaId } = writingMode;
    if (command === chosenMode?.command && targetPersonaId === chosenMode.targetPersonaId) return;
    onModeChange?.({ ...writingMode, placeId: undefined });
  }, [writingMode, chosenMode, onModeChange]);
  const setContent = useCallback(
    (content: string | ((previous: string) => string)) => {
      keepPrivate();
      storeContent(content, privateModeOf(writingMode, currentPlaceId));
    },
    [keepPrivate, storeContent, writingMode, currentPlaceId]
  );
  // A whisper begun from a character's card, or a table picked in the scene page's list, is
  // picked outside the composer, over text that may already be there. Only a change of mode
  // counts: a composer that opens on another character still has the last one's mode for a
  // moment, which is not a pick, and neither is a move to a conversation with its own draft.
  const lastPickRef = useRef({ mode: chosenMode, draftKey });
  useEffect(() => {
    const last = lastPickRef.current;
    lastPickRef.current = { mode: chosenMode, draftKey };
    if (!chosenMode || samePick(last.mode, chosenMode)) return;
    if (chosenMode.locked && last.draftKey !== draftKey) return;
    if (chosenMode.command === 'whisper' || chosenMode.placeId !== undefined) {
      pickMode(privateModeOf(chosenMode));
    }
  }, [chosenMode, draftKey, pickMode]);
  // The most recently dispatched say/whisper/tt send awaiting its
  // ACTION_RESULT. `ActionResultPayload.client_request_id` (#3781) echoes
  // back the id this component minted for the dispatch, so
  // `handleActionResult` below can match the event against this ref instead
  // of assuming the next `action_result` on the bus is this send's — a
  // concurrent dispatch from elsewhere in the app (WardrobePage, StatusPanel,
  // ...) no longer risks misattribution here.
  const pendingSpeechRef = useRef<{ clientRequestId: string; text: string } | null>(null);

  // The set-up of an attached action on someone (#5381): its effort, its thread pull and
  // what it is for. `AttachedActionSetUp` holds it with the hook and the fields the action
  // panel's set-up card uses, so an action attached here goes out with what that card
  // sends. It is mounted only while such an action is attached, and anew for each one.
  const attachmentKey = actionAttachment
    ? `${actionAttachment.actionKey}:${actionAttachment.targetPersonaId ?? ''}`
    : null;
  // Who the composer's own "Attach action" list offers actions on: the first persona the
  // line is addressed to, when the room's state names their persona. An action picked for
  // them is attached as the persona menu attaches it, so it gets this same set-up.
  const firstTargetId = composerMode?.targetPersonaId;
  const attachmentTarget = useMemo<AttachmentTarget | null>(() => {
    if (firstTargetId === undefined) return null;
    const occupant = roomCharacters.find((candidate) => candidate.persona_id === firstTargetId);
    return occupant ? { name: occupant.name, personaId: firstTargetId } : null;
  }, [firstTargetId, roomCharacters]);
  const attachedSetUpRef = useRef<AttachedActionSetUpHandle>(null);
  // The attached action of a say, a whisper or table talk in flight: it goes out once that
  // send is acknowledged, named by the send's id so the server links the two.
  const attachedSendRef = useRef<{
    clientRequestId: string;
    action: ActionAttachmentInfo;
    fields: AttachedActionFields;
  } | null>(null);

  // Every structured send of this composer goes out here, so each carries the line it answers.
  // No answer comes for a line that was not sent, so it is refused here and the text stays.
  const executeAction = useCallback(
    (
      name: string,
      key: string,
      kwargs: { client_request_id: string } & Record<string, unknown>
    ) => {
      const clientRequestId = kwargs.client_request_id;
      markAnswer(clientRequestId);
      if (runAction(name, key, { ...kwargs, ...replyFields(replyTarget, key) })) return;
      pendingSpeechRef.current = null;
      attachedSendRef.current = null;
      rejectDraft(clientRequestId, NOT_IN_WORLD);
    },
    [markAnswer, rejectDraft, runAction, replyTarget]
  );

  // #3760 Task 11 — a `pending`/`unknown` draft hydrated from storage with
  // NO live send in flight means the tab was reopened (or navigated back to)
  // mid-flight, not that a send is actively in progress right now.
  // Recomputed every render rather than latched in state: `pendingSpeechRef`
  // is set synchronously by `handleSubmit` (below) in the same tick as the
  // `beginSend()` call that flips `draft.status` to `pending`, so a genuine
  // live send's very first "pending" render already has a matching ref and
  // never reads as stranded; discarding or resuming naturally clears this
  // too, since both take `draft.status` out of pending/unknown.
  const isStrandedDraft =
    (draft.status === 'pending' || draft.status === 'unknown') &&
    pendingSpeechRef.current?.clientRequestId !== draft.clientRequestId;
  useUnsavedNavigationGuard(draft.content.trim().length > 0 || draft.status !== 'clean');
  // "Unsent draft from <context>" (demo Screen 4) — the closest available
  // stand-in for a room/place name is the active composer mode's own label
  // (e.g. "Pose in The Gilded Hart"), falling back to `roomName` for the
  // default (no-mode-selected) room-pose state. `draftScope` is deliberately
  // NEVER in this chain — it's an internal cache key (`account:1:Name:room:2`),
  // not display text (#3760 demo-fidelity review: a plain room pose with no
  // mode switch — the default state in demo Screen 1 itself — was leaking
  // that raw key into this banner).
  const strandedContext = composerMode?.label ?? roomName ?? character;

  // #3760 Task 11 review fix — exactly ONE delivery-state banner renders at a
  // time. The demo's Screen 3b ("unknown, still actively failed") and Screen
  // 4 ("stranded, reopened tab") are ALTERNATIVES, not simultaneous states:
  // a reloaded `unknown`-status draft is by definition stranded (see
  // `isStrandedDraft` above), so it gets the stranded banner's
  // Discard/"Resume & retry" pair, never the live-unknown banner's "Check
  // status"/Retry pair layered on top of it too. `checkingSubmissionStatus`
  // deliberately doesn't participate here (it's a transient loading flag on
  // the `unknown` banner itself, not a banner-selection input).
  const composerBanner = getComposerBanner(draft, isStrandedDraft);

  // #3760 Task 11 — "Check status" against the Task 6 writer-only lookup
  // endpoint. `enabled: false`: never fetched automatically, only via the
  // button's explicit `refetch()` (the established `enabled: false` +
  // manual-trigger pattern in this codebase, e.g. `stories/queries.ts`'s
  // `useSessionRequest`).
  const { refetch: checkSubmissionStatus, isFetching: checkingSubmissionStatus } = useQuery({
    queryKey: ['pose-submission', draft.clientRequestId ?? ''],
    queryFn: () => {
      const clientRequestId = draft.clientRequestId;
      return clientRequestId ? fetchPoseSubmission(clientRequestId) : Promise.resolve(null);
    },
    enabled: false,
  });

  const handleCheckStatus = useCallback(() => {
    const clientRequestId = draft.clientRequestId;
    if (!clientRequestId) return;
    checkSubmissionStatus().then((result) => {
      if (result.data) {
        // Found: the send landed after all. Clears `pendingSpeechRef` when
        // it's still tracking this exact send — the Task 12 reconnect effect
        // below deliberately leaves it set through the live `unknown`
        // transition (Finding 1 fix), so this is where that tracking is
        // finally retired now that the send is genuinely resolved.
        if (pendingSpeechRef.current?.clientRequestId === clientRequestId) {
          pendingSpeechRef.current = null;
        }
        // #3784 — `acknowledge()` clears the draft, textarea content
        // included, only while `clientRequestId` still matches; an edit
        // since the send nulls that id through `setContent()`. The
        // "don't clobber a newer, unsent edit" rule is therefore the store's
        // own invariant, not a second check here that has to agree with it.
        acknowledge(clientRequestId);
        settleAnswer(clientRequestId);
      } else if (!result.error) {
        toast.error('That was not sent.');
      } else {
        toast.error(
          result.error instanceof Error ? result.error.message : 'Failed to check status.'
        );
      }
    });
  }, [draft.clientRequestId, checkSubmissionStatus, acknowledge, settleAnswer]);

  // #3760 Task 10 — resolves the say/whisper dispatch tracked in
  // `pendingSpeechRef`: acknowledge/clear on success, reject + toast on
  // failure. Ack-gated clearing (mirrors the REST `submitPose` path just
  // below: the draft is only cleared on success — a rejected/failed send
  // must not silently eat the player's text), and a newer, unsent edit
  // survives it because `acknowledge` no-ops once `setContent` has nulled
  // the id this send was dispatched under (#3784).
  // #3781 — the event is only THIS send's ack/reject when its
  // `client_request_id` matches the id minted for `pending`; any other
  // concurrent action's result (unrelated `client_request_id`, or none) is
  // ignored and `pending` stays set, awaiting the real match.
  const handleActionResult = useCallback(
    (payload: ActionResultPayload) => {
      const pending = pendingSpeechRef.current;
      if (!pending) return;
      if (payload.client_request_id !== pending.clientRequestId) return;
      pendingSpeechRef.current = null;
      const attached =
        attachedSendRef.current?.clientRequestId === pending.clientRequestId
          ? attachedSendRef.current
          : null;
      attachedSendRef.current = null;
      if (!payload.success) {
        rejectDraft(pending.clientRequestId, payload.message ?? 'Failed to send.');
        toast.error(payload.message ?? 'Failed to send.');
        return;
      }
      // The say, whisper or table talk landed: its attached action goes out now, never
      // before it, and names this send so the server stores the two together (#5381).
      if (attached && onSubmitAction) {
        onSubmitAction(attached.action, attached.clientRequestId, attached.fields);
        setCheckContext(NO_CHECK_CONTEXT);
      }
      // A mark's line rides in the same message as a reflection's line; they are told apart.
      const markLine = markLineOf(payload);
      const moodLine = moodLineOf(payload);
      if (reflectedSendRef.current === pending.clientRequestId) {
        reflectedSendRef.current = null;
        setReflection(NO_REFLECTION);
        refreshReflectionOptions();
        const reflectionLine = (payload.message ?? '')
          .split('\n')
          .filter((line) => line !== markLine && line !== moodLine)
          .join('\n');
        if (reflectionLine) {
          showReflectionLine(reflectionLine, payload.data?.reflection_recorded !== false);
        }
      }
      if (reachedSendRef.current === pending.clientRequestId) {
        reachedSendRef.current = null;
        setReach(NO_REACH);
        if (markLine) showMarkLine(markLine, payload.data?.mark_recorded !== false);
        refreshRecordedActs();
      }
      if (feltSendRef.current === pending.clientRequestId) {
        feltSendRef.current = null;
        setFeeling(NO_FEELING);
        if (moodLine) showMarkLine(moodLine, false);
        refreshFeeling();
      }
      acknowledge(pending.clientRequestId);
      settleAnswer(pending.clientRequestId);
      // Recorded unconditionally: this text demonstrably went out, so
      // ArrowUp should recall it whether or not the player has since
      // started typing something else (#3784 — it used to ride the same
      // guard as the clear, which conflated "was it sent" with "is the
      // textarea still showing it").
      setHistory((prev) => [...prev, pending.text]);
      setHistoryIndex(-1);
    },
    [
      acknowledge,
      settleAnswer,
      rejectDraft,
      refreshReflectionOptions,
      refreshFeeling,
      showReflectionLine,
      showMarkLine,
      refreshRecordedActs,
      onSubmitAction,
    ]
  );
  useActionResult(handleActionResult);

  // #3760 Task 12 — a reconnect can happen while a say/whisper send is
  // genuinely in flight on THIS tab (`pendingSpeechRef` still set, its
  // ACTION_RESULT still outstanding). The websocket connection that would
  // have delivered that ACTION_RESULT is gone once it drops; a fresh
  // connection's message handler runs under a new connection generation
  // (#3760 Task 9) and will never receive a frame addressed to the old one,
  // so waiting for `handleActionResult` to eventually resolve this send
  // would wait forever. `useGameSocket`'s reconnect-open handler (#3760 Task
  // 12) only flips the session's `isConnected` flag - and so only lets
  // `ready` go back to true - AFTER it has reauthorized AND reconciled
  // every STORED draft; a `false -> true` transition here (never the
  // initial mount, since `wasReadyRef` seeds from the first render's own
  // `ready` value) is therefore a genuine reconnect completing. A send this
  // tab is still tracking through `pendingSpeechRef` is exactly the case
  // that storage-level reconciliation cannot see (nothing persists "a send
  // is live in this exact tab right now"), so it is handled here instead:
  // flip the draft to `unknown` (this is `markUnknown()`'s first production
  // call site) and immediately try the same lookup the "Check status"
  // button uses, rather than leaving the composer stuck showing "Sending…"
  // for a reply that will never arrive.
  //
  // #3760 Task 12 review fix — `ready` only flips true AFTER
  // `useGameSocket`'s own storage-level `reconcileStoredDrafts` scan has
  // fully settled, so by the time this effect runs that scan has ALREADY
  // had a chance to resolve this exact draft (if this conversation's
  // `client_request_id` had, in fact, landed) by writing straight to
  // `sessionStorage` — bypassing this hook's in-memory `draft` state (there
  // is no `storage`-event listener anywhere that would mirror an
  // externally-written value back into a mounted `useDraftStore`). Blindly
  // calling `markUnknown()` here would clobber that already-correct
  // resolution back to `unknown` and fire a redundant lookup on every single
  // reconnect-mid-send, right when the backend is also digesting a fresh
  // connection. So re-read the CURRENT stored value for this exact draft key
  // first: if the session-level scan already cleared it, sync this hook's
  // state to match (`acknowledge`, not `markUnknown`) instead.
  const wasReadyRef = useRef(ready);
  useEffect(() => {
    const wasReady = wasReadyRef.current;
    wasReadyRef.current = ready;
    if (wasReady || !ready) return;
    const pending = pendingSpeechRef.current;
    if (!pending) return;
    if (readStoredDraft(draftKey).status === 'clean') {
      pendingSpeechRef.current = null;
      acknowledge(pending.clientRequestId);
      settleAnswer(pending.clientRequestId);
      return;
    }
    // Demo-fidelity review Finding 1 (#3760) — deliberately do NOT null
    // `pendingSpeechRef` here. It must keep pointing at this exact send so
    // `isStrandedDraft` (above) reads the very next render as a LIVE
    // transition to `unknown` (demo Screen 3b: Check status/Retry), not a
    // reopened-tab stranded draft (Screen 4: Discard/"Resume & retry") —
    // nulling the ref before `markUnknown()` flips `draft.status` made every
    // reconnect-driven `unknown` misread as stranded, since the ref/status
    // pair briefly disagreed on the transition's own first render. The ref is
    // cleared once this send is genuinely resolved: by `handleCheckStatus`
    // below when its lookup finds a record, or by a fresh `beginSend()`/
    // `discard()` on retry — the same paths that already clear it elsewhere.
    markUnknown(pending.clientRequestId);
    handleCheckStatus();
  }, [ready, acknowledge, settleAnswer, markUnknown, draftKey, handleCheckStatus]);

  // #3787 Screen 3 -- the pre-emptive reply refusal: reachability is checked
  // against `replyTarget` as soon as Reply is clicked, before the player
  // types a single character, rather than waiting for the server's own
  // refusal on submit. `null` when there's nothing to reply to, or when the
  // one ratified holder-mismatch rule (`replyReachability`'s own doc
  // comment) doesn't apply -- every other case stays permissive here and
  // still gets caught by the server's own typed refusal on submit.
  const replyRefusal = useMemo(
    () =>
      replyTarget
        ? replyReachability(replyTarget, {
            isAtPlace: isAtPlace ?? false,
            currentPlaceId,
            currentPlaceName,
          })
        : null,
    [replyTarget, isAtPlace, currentPlaceId, currentPlaceName]
  );

  // #3810 -- the pre-emptive tag refusal: composerMode.targets (the real,
  // server-validated target list) is rechecked against tagReachability the
  // instant EITHER of two things changes: `composerMode.command` (a mode
  // switch carrying a stale whisper target into e.g. Tabletalk,
  // `handleModeChange` below), or `roomCharacters`/`isAtPlace`/
  // `currentPlaceId` (a fresh room_state push moving an already-tagged
  // target, or the actor's own place). One derived value, two triggers.
  const tagRefusal = useMemo(
    () =>
      composerMode && composerMode.targets.length > 0
        ? tagReachability(
            composerMode.targets,
            roomCharacters,
            composerMode.command,
            {
              isAtPlace: isAtPlace ?? false,
              currentPlaceId,
              currentPlaceName,
            },
            composerMode.targetPersonaId
          )
        : null,
    [composerMode, roomCharacters, isAtPlace, currentPlaceId, currentPlaceName]
  );

  // #4346 — how the line's opening reads: a command (`/`, `+`, `@` and a command
  // this character has), prose, possibly addressed (`@` and someone here), or held
  // (`@` and neither). Commands mode (staff) sends every line as typed instead.
  // An unmodified resend is read in the mode it was first sent in, as it is dispatched.
  const lineMode =
    draft.status !== 'clean' && draft.mode ? draft.mode.command : composerMode?.command;
  const peopleHere = useMemo(
    () => (roomKnown ? [...roomCharacters.map((occupant) => occupant.name), character] : null),
    [roomKnown, roomCharacters, character]
  );
  const composerLine = useMemo(
    () =>
      isCommandsMode
        ? null
        : readComposerLine(draft.content.trim(), {
            people: peopleHere,
            commandNames,
            addressing: !lineMode || ADDRESSING_MODES.has(lineMode),
            neverHeld: Boolean(lineMode) && !HOLDING_MODES.has(lineMode ?? ''),
          }),
    [isCommandsMode, draft.content, peopleHere, commandNames, lineMode]
  );
  // A lone `@wor` at the end of the line may still be mid-word, so its note waits
  // for a send; this is the text that send was refused for.
  const [heldSendFor, setHeldSendFor] = useState<string | null>(null);
  const heldNote =
    composerLine?.kind === 'held' && (composerLine.settled || heldSendFor === draft.content)
      ? composerLine
      : null;

  const handleSubmit = useCallback(() => {
    const trimmed = draft.content.trim();
    function isSendable(): boolean {
      if (!ready || submittingRef.current) return false;
      if (replyRefusal && !replyRefusal.reachable) return false;
      if (tagRefusal && !tagRefusal.reachable) return false;
      if (!trimmed) return false;
      // A reflection with a target but no choice, or the reverse, never posts half-chosen.
      if (isReflectionIncomplete(reflection)) {
        toast.error(reflectionIncompleteLine(reflection));
        return false;
      }
      if (draft.content.length > MAX_POSE_LENGTH) {
        toast.error(
          `Your pose is too long. Maximum ${MAX_POSE_LENGTH.toLocaleString()} characters.`
        );
        return false;
      }
      return true;
    }
    if (!isSendable()) return;
    keepPrivate();

    // What the attached action goes out with (#5381): the context of its roll and, for an
    // action on someone, its set-up. A pull that cannot be sent yet holds the whole send,
    // so the line never goes without the action it was written with.
    const attachmentFields = buildAttachedFields();
    if (attachmentFields === false) return;
    const attachedFields = attachmentFields;

    function buildAttachedFields(): AttachedActionFields | null | false {
      if (!actionAttachment) return null;
      const setUpFields = attachedSetUpRef.current?.requestFields() ?? {};
      if ('error' in setUpFields) {
        toast.error(setUpFields.error);
        return false;
      }
      return {
        ...checkContextFields(checkContext),
        ...setUpFields,
        ...carriedDelivery(composerMode?.command, currentPlaceId != null),
      };
    }

    function holdAttachedAction(clientRequestId: string) {
      if (actionAttachment && attachedFields && onSubmitAction && sceneId !== undefined) {
        attachedSendRef.current = {
          clientRequestId,
          action: actionAttachment,
          fields: attachedFields,
        };
      }
    }

    // #3760 Task 10 — say/whisper/tt candidate mode from the LIVE composer
    // selection right now. Only relevant when the active mode itself is
    // say/whisper/tt AND the player didn't type an explicit different
    // command inline (KNOWN_COMMANDS override stays on the legacy `send()`
    // path unchanged — that's free-text, not a structured dispatch).
    // Commands mode (#3857, staff): the line goes as typed, flagged so the
    // server tags its answer for the console. No draft ack: a raw line has
    // no structured result to wait for, so it clears the way the plain
    // WebSocket path below does.
    if (composerMode?.command === COMMANDS_MODE) {
      if (!sendConsole(character, trimmed)) return;
      discard();
      setHistory((prev) => [...prev, trimmed]);
      setHistoryIndex(-1);
      return;
    }

    // #4346 — an `@` word naming nobody here and no command of this character's is
    // never sent: the line stays, with the note saying why.
    if (!composerLine || composerLine.kind === 'held') {
      setHeldSendFor(draft.content);
      return;
    }

    const firstWord = trimmed.split(' ')[0].toLowerCase();
    // A `/`, `+` or `@command` line is a command (#3857, #4346): never a speech
    // dispatch, whatever the mode.
    // The mode that drives this send: an unchanged retry keeps the mode it was written in, and
    // anything else goes by the live one.
    const dispatchMode = draft.status !== 'clean' && draft.mode ? draft.mode : composerMode;
    const hasExplicitCommandOverride = isExplicitCommand(
      firstWord,
      composerLine,
      dispatchMode?.command
    );
    // What the line SAYS once the escape is read: `//`, `@@` and `++` leave one
    // literal character (#3857, #4346). The structured dispatches below carry
    // this; history and the in-flight record keep the line as typed.
    const spoken = spokenOf(composerLine, trimmed);
    const { liveSpeechMode, resolvedSpeechMode } = resolveSpeechMode(
      composerMode,
      draft,
      hasExplicitCommandOverride
    );

    // A companion never speaks a typed command or answers a private mode.
    const companion = hasExplicitCommandOverride ? null : asCompanion;
    if (speechRefused()) return;

    function speechRefused(): boolean {
      // I4: Whisper mode requires a target — don't send a malformed command.
      // Checked against the RESOLVED mode, not the live composerMode prop, for
      // the same reason as above.
      if (missingWhisperTarget(resolvedSpeechMode)) {
        toast.error(WHISPER_TARGET_ABSENT);
        return true;
      }
      // Table talk written to one table is never spoken at another (#5778).
      const tableId = resolvedSpeechMode?.placeId;
      if (tableId !== undefined && currentPlaceId != null && tableId !== currentPlaceId) {
        toast.error(TABLE_TALK_OTHER_PLACE);
        return true;
      }
      // A companion's pose is a pose to the room: it never speaks a typed command, which goes as
      // the character's own, and it never answers a private line (#5778).
      if (companion && dispatchMode && PRIVATE_MODES.has(dispatchMode.command)) {
        toast.error(COMPANION_NOT_PRIVATE);
        return true;
      }

      return false;
    }

    function submitChannel(): boolean {
      // #3299: a channel row posts through the channels REST API (the account's
      // own action), ack-gated like the companion emote below. With no speaker
      // chosen it has nowhere to send: the rail row carries the picker, and the
      // refusal names what to do.
      // A typed command is not a channel line: `/page Bob=...` goes to Bob alone.
      if (dispatchMode?.command === 'channel' && !hasExplicitCommandOverride) {
        const channelId = composerMode?.channelId;
        if (channelId === undefined) {
          toast.error('Choose who to speak as.');
          return true;
        }
        submittingRef.current = true;
        const clientRequestId = beginSend(null);
        pendingSpeechRef.current = { clientRequestId, text: trimmed };
        postChannelMessage(channelId, spoken)
          .then((message) => {
            addMessageToCache(queryClient, message);
            acknowledge(clientRequestId);
            setHistory((prev) => [...prev, trimmed]);
            setHistoryIndex(-1);
          })
          .catch((error: unknown) => {
            const message = error instanceof Error ? error.message : 'Failed to post to channel.';
            rejectDraft(clientRequestId, message);
            toast.error(message);
          })
          .finally(() => {
            if (pendingSpeechRef.current?.clientRequestId === clientRequestId) {
              pendingSpeechRef.current = null;
            }
            submittingRef.current = false;
          });
        return true;
      }
      return false;
    }
    if (submitChannel()) return;

    submittingRef.current = true;

    function submitCompanion(): boolean {
      // #3294 — companion-attributed pose: a dedicated dispatch, bypassing
      // ModeSelector's mode entirely (a companion emote is always a room-level
      // pose). The server re-validates ownership + room presence on every call
      // (CompanionPresentPrerequisite), so a stale toggle (companion left the
      // room mid-composition) fails loud via toast rather than ghost-posing.
      //
      // #3782 — ack-gated exactly like the REST-pose branch below: `beginSend`
      // mints/reuses a `client_request_id` so a dropped-connection retry is
      // idempotent server-side (`idempotent_record_interaction`) instead of
      // double-posting, and the draft is only cleared on a matching success —
      // a rejected request (e.g. a 409 payload conflict on id reuse) keeps the
      // player's text so a retry doesn't mean retyping the whole emote.
      if (companion) {
        const clientRequestId = beginSend(liveSpeechMode);
        pendingSpeechRef.current = { clientRequestId, text: trimmed };
        markAnswer(clientRequestId);
        companionEmote(companion.id, spoken, clientRequestId, replyFields(replyTarget))
          .then(() => {
            // Finding 5 (#3760 final review) — a newer edit made while this
            // request was in flight survives, because `acknowledge` no-ops
            // once that edit nulled the dispatched id (#3784).
            acknowledge(clientRequestId);
            settleAnswer(clientRequestId);
            setHistory((prev) => [...prev, trimmed]);
            setHistoryIndex(-1);
          })
          .catch((error: unknown) => {
            const message =
              error instanceof Error ? error.message : 'Failed to emote as companion.';
            rejectDraft(clientRequestId, message);
            toast.error(message);
          })
          .finally(() => {
            if (pendingSpeechRef.current?.clientRequestId === clientRequestId) {
              pendingSpeechRef.current = null;
            }
            submittingRef.current = false;
          });
        return true;
      }
      return false;
    }
    if (submitCompanion()) return;

    // #3760 Task 11 critical fix — `buildFullCommand`'s legacy-WS fallback
    // (used by the whisper/tt branches below when their dispatch precondition
    // fails, and by the plain-pose path) must build against `dispatchMode`,
    // never the live `composerMode` prop directly: a stored whisper/tt
    // override whose target/place can't be resolved right now still has to
    // fall through AS THE ORIGINAL MODE (e.g. `whisper <name>=...`), not as
    // whatever the live ModeSelector currently shows.
    const fullCommand = buildFullCommand(composerLine, socketModeOf(dispatchMode));

    // The typed `@Name`s a say or table talk addresses travel by name, as a pose's do (#5703).
    const typedTargets = typedTargetsOf(composerLine);
    const addressed = typedTargets.length > 0 ? { target_names: typedTargets } : {};

    // #3760 Task 10 — say/whisper dispatch via `executeAction` (structured
    // ack + idempotency), replacing the raw WS text-command send for these
    // two modes. `tt` is deliberately excluded from `executeAction` itself
    // (it rides the `pose` registry action below) — see
    // EXECUTE_ACTION_SPEECH_MODES's comment. `resolvedSpeechMode` (not a live
    // composerMode read) decides which branch fires, per the critical-fix
    // comment above `resolvedSpeechMode`'s own declaration.
    function dispatchStructuredSpeech(): boolean {
      switch (resolvedSpeechMode?.command) {
        case 'say': {
          const clientRequestId = beginSend(liveSpeechMode);
          pendingSpeechRef.current = { clientRequestId, text: trimmed };
          holdAttachedAction(clientRequestId);
          executeAction(character, 'say', {
            text: spoken,
            client_request_id: clientRequestId,
            ...addressed,
          });
          submittingRef.current = false;
          return true;
        }

        case 'whisper': {
          // The wire carries the face's id, never a name (see `ComposerMode.targetPersonaId`).
          const targetPersonaId = resolvedSpeechMode.targetPersonaId;
          if (
            targetPersonaId !== undefined &&
            roomCharacters.some((occupant) => occupant.persona_id === targetPersonaId)
          ) {
            const clientRequestId = beginSend(liveSpeechMode);
            pendingSpeechRef.current = { clientRequestId, text: trimmed };
            holdAttachedAction(clientRequestId);
            executeAction(character, 'whisper', {
              text: spoken,
              target_persona_id: targetPersonaId,
              client_request_id: clientRequestId,
            });
            submittingRef.current = false;
            return true;
          }
          // A face this room does not hold cannot hear it. The text stays in the
          // composer: it is never sent raw and cleared with no word back (#5482).
          toast.error(WHISPER_TARGET_ABSENT);
          submittingRef.current = false;
          return true;
        }

        case 'tt': {
          // tt (tabletalk) rides the `pose` registry action, scoped to the
          // viewer's current Place via the `place` kwarg (PoseAction.execute(),
          // `src/actions/definitions/communication.py` — resolves an int pk
          // itself and verifies real PlacePresence, mirroring the established
          // `_resolve_room()` REST/WS-dispatch pattern). `currentPlaceId` comes
          // from the composition root's places query (`GamePage`/
          // `SceneDetailPage`); when it's not resolved (not currently at a
          // place, or the query hasn't loaded), fall through to the legacy
          // `send()` path below rather than risk a room-wide broadcast.
          if (currentPlaceId != null) {
            const clientRequestId = beginSend(liveSpeechMode);
            pendingSpeechRef.current = { clientRequestId, text: trimmed };
            holdAttachedAction(clientRequestId);
            executeAction(character, 'pose', {
              text: spoken,
              place: currentPlaceId,
              client_request_id: clientRequestId,
              ...addressed,
            });
            submittingRef.current = false;
            return true;
          }
          // Table talk with no table must not go to the whole room, and the text stays.
          toast.error(TABLE_TALK_NO_PLACE);
          submittingRef.current = false;
          return true;
        }
      }
      return false;
    }
    if (dispatchStructuredSpeech()) return;

    function submitScenePose(sceneId: string, personaId: number) {
      // The action is correlated to this prose request and runs only after the
      // prose is accepted. This prevents an action from firing when the pose
      // is rejected, and lets retries reuse the same correlation id.
      const attachedAction = actionAttachment;
      const detachedSet = new Set(detachedActionIds ?? []);
      const hasDetachments = detachedSet.size > 0;
      // REST path: explicit action_link_ids override when the user has detached
      // one or more pending actions. WebSocket send() is intentionally skipped
      // to avoid creating two POSE Interactions for the same pose.
      //
      // #3760 Task 16 fix — this is now ack-gated exactly like the say/
      // whisper/tt `executeAction` branches above: `beginSend` mints/reuses a
      // `client_request_id` (the backend's `PoseSubmitSerializer` field is
      // REQUIRED; every REST pose submission 400'd without this) and
      // `pendingSpeechRef` tracks it so `isStrandedDraft` (above) can tell a
      // genuinely in-flight send from a reopened stranded one. The draft is
      // only cleared on a matching `acknowledge()` (#2156 review fix's
      // original intent, now enforced by the same id-matching guard Task 8
      // built rather than an unconditional clear) — a rejected request (the
      // co-location 400, or a 409 payload conflict on client_request_id
      // reuse) must not silently eat the player's text; the composer keeps
      // it and the server's error surfaces via toast so a retry doesn't mean
      // retyping the whole pose.
      // #4346 — a typed leading `@Nyx,@Bob` addresses them here too: the names
      // join the picked targets (the endpoint reads only `target_names`) and stay
      // in the text, so a name the server matches to nobody does not vanish from
      // the pose. Once each, without case.
      const composerTargets = uniqueNames([...(composerMode?.targets ?? []), ...typedTargets]);
      const clientRequestId = beginSend(liveSpeechMode);
      pendingSpeechRef.current = { clientRequestId, text: trimmed };
      const reachRequest = reachFields(reach);
      const feelingRequest = feelingFields(feeling);
      // The Context (#5381). With an action attached it belongs to that action's roll and
      // goes with the action, so the roll is recorded once; with none, the goal and the like
      // or struggle go with the pose itself.
      const rollContext = attachedFields ?? checkContextFields(checkContext);
      const poseTags = attachedAction ? {} : entryTagFields(checkContext);
      function settleContext(response: SubmitPoseResult | undefined) {
        setCheckContext(NO_CHECK_CONTEXT);
        // The live frame carries no tag, so the writer's own row is read again.
        if (Object.keys(poseTags).length > 0 && typeof response?.id === 'number') {
          refreshSceneFeedRow(queryClient, {
            interactionId: response.id,
            sceneId: Number(sceneId),
          }).catch(() => {});
        }
      }
      // What each structured attachment does once the pose is accepted, each kept out of the
      // ack callback below so the callback reads as the order of what happens.
      function settleReach(response: SubmitPoseResult | undefined) {
        if (reachRequest.reach_resonance_id === undefined) return;
        setReach(NO_REACH);
        if (response?.mark_line) {
          showMarkLine(response.mark_line, response.mark_recorded !== false);
        }
        refreshRecordedActs();
      }
      function settleFeeling(response: SubmitPoseResult | undefined) {
        if (feelingRequest.mood_id === undefined) return;
        setFeeling(NO_FEELING);
        if (response?.mood_recorded === false && response.mood_line) {
          showMarkLine(response.mood_line, false);
        }
        refreshFeeling();
      }
      function settleSineating(response: SubmitPoseResult | undefined) {
        if (!isSineating(sineating)) return;
        if (response?.sineating_line) {
          showSineatingLine(response.sineating_line, response.sineating_recorded !== false);
        }
        setSineating(NO_SINEATING);
        refreshSineating();
      }
      function settleReflection(response: SubmitPoseResult | undefined) {
        if (!isReflecting(reflection)) return;
        if (response?.reflection_line) {
          showReflectionLine(response.reflection_line, response.reflection_recorded !== false);
        }
        setReflection(NO_REFLECTION);
        refreshReflectionOptions();
      }
      function dispatchEntranceTechnique(response: SubmitPoseResult | undefined) {
        // #2183 — an entrance technique was attached: dispatch it now that
        // the entry pose exists, so EntranceAction can anchor to it. Plain
        // entrances (no technique attached) send nothing further — byte
        // identical to pre-#2183 behavior.
        if (isEntrance && entranceTechnique && sceneId !== undefined) {
          createActionRequest(sceneId, {
            action_key: 'entrance',
            initiator_persona: personaId,
            technique_id: entranceTechnique.techniqueId,
            target_persona_id: entranceTechnique.targetPersonaId,
            entry_interaction_id: typeof response?.id === 'number' ? response.id : undefined,
          }).catch((error: unknown) => {
            const message =
              error instanceof Error ? error.message : 'Failed to dispatch entrance technique.';
            toast.error(message);
          });
        }
      }
      markAnswer(clientRequestId);
      submitPose({
        persona_id: personaId,
        scene_id: Number(sceneId),
        content: spoken,
        client_request_id: clientRequestId,
        pose_kind: isEntrance ? 'entry' : undefined,
        ...(composerTargets.length > 0 ? { target_names: composerTargets } : {}),
        ...(hasDetachments
          ? {
              action_link_ids: (pendingActionIds ?? []).filter((id) => !detachedSet.has(id)),
            }
          : {}),
        ...replyFields(replyTarget),
        ...reflectionFields(reflection),
        ...sineatingFields(sineating),
        ...reachRequest,
        ...feelingRequest,
        ...poseTags,
      })
        .then((response) => {
          refreshPendingActions();
          settleReach(response);
          settleFeeling(response);
          settleSineating(response);
          settleReflection(response);
          settleContext(response);
          if (attachedAction && onSubmitAction) {
            onSubmitAction(attachedAction, clientRequestId, rollContext);
          }
          // A newer edit made after the request went out survives this ack:
          // `acknowledge` only clears while the dispatched id is still the
          // draft's, and `setContent` nulled it on that edit (#3784).
          acknowledge(clientRequestId);
          onPoseSubmitted?.();
          // The reply is now recorded -- clear the composer's reply context
          // the same way "Cancel reply" does, so a second Enter doesn't
          // re-attach the same parent to an unrelated next pose.
          settleAnswer(clientRequestId);
          // #3784's draft store now owns the stale-edit guard this branch
          // used to spell out here: `acknowledge` clears only while the
          // dispatched id is still the draft's, so a newer edit survives the
          // ack without a `commandRef` comparison of our own.
          setHistory((prev) => [...prev, trimmed]);
          setHistoryIndex(-1);
          dispatchEntranceTechnique(response);
          setEntranceTechnique(null);
        })
        .catch((error: unknown) => {
          const message = error instanceof Error ? error.message : 'Failed to submit pose.';
          rejectDraft(clientRequestId, message);
          toast.error(message);
        })
        .finally(() => {
          if (pendingSpeechRef.current?.clientRequestId === clientRequestId) {
            pendingSpeechRef.current = null;
          }
          submittingRef.current = false;
        });
      return;
    }

    function submitPoseOrCommand() {
      // Determine submission path. The REST path (submit_pose) is now the
      // canonical route for scene poses: it carries scene_id explicitly and the
      // server enforces the co-location check (actor must be in the scene's
      // room) that the WebSocket command protocol can't express. WS remains
      // for non-pose commands (say, whisper, tt, ...) and for poses outside a
      // scene (no sceneId/personaId — e.g. room-only poses with no active scene).
      // Gated on `dispatchMode` (not live `composerMode`) for the same reason
      // as `fullCommand` above — a stored whisper/tt override that fell
      // through the branches above (target/place unresolvable) must never be
      // treated as a pose and REST-submitted to the whole room.
      // An explicit command (`/look`, or a typed known verb) is never a pose,
      // whatever the mode: in a scene it goes over the socket as typed, not to
      // the pose endpoint as prose (#3857).
      const isPose = isPoseDispatch(hasExplicitCommandOverride, dispatchMode);
      const usesRestSubmit = isPose && sceneId !== undefined && personaId != null;
      if (usesRestSubmit) {
        submitScenePose(sceneId, personaId);
        return;
      }

      function submitSceneLessPose(): boolean {
        // A pose outside a scene (the quiet room) is a structured send like `tt`: the registry
        // `pose` action takes it with a request id, and the draft clears on the matching ack
        // (`handleActionResult`), never before the server answers (#5482). A pose that reflects
        // on something (#5124) or reaches for a resonance rides the same send, and its picks
        // clear with the ack.
        const reachRequest = reachFields(reach);
        const feelingRequest = feelingFields(feeling);
        if (isPose) {
          const clientRequestId = beginSend(liveSpeechMode);
          pendingSpeechRef.current = { clientRequestId, text: trimmed };
          holdAttachedAction(clientRequestId);
          if (isReflecting(reflection)) reflectedSendRef.current = clientRequestId;
          if (reachRequest.reach_resonance_id !== undefined)
            reachedSendRef.current = clientRequestId;
          if (feelingRequest.mood_id !== undefined) feltSendRef.current = clientRequestId;
          // The typed "@Name" targets travel by name, as on the scene pose, and stay in the text.
          const composerTargets = uniqueNames([...(composerMode?.targets ?? []), ...typedTargets]);
          executeAction(character, 'pose', {
            text: spoken,
            client_request_id: clientRequestId,
            ...(composerTargets.length > 0 ? { target_names: composerTargets } : {}),
            ...reflectionFields(reflection),
            ...reachRequest,
            ...feelingRequest,
          });
          submittingRef.current = false;
          return true;
        }
        return false;
      }
      if (submitSceneLessPose()) return;

      function submitEmitAnswer(): boolean {
        // #5778 — an emit goes out as raw text, which cannot name the line it answers or say
        // that it was refused. One that answers a line is a structured send like the others.
        if (!replyTarget || hasExplicitCommandOverride || dispatchMode?.command !== 'emit') {
          return false;
        }
        const clientRequestId = beginSend(liveSpeechMode);
        pendingSpeechRef.current = { clientRequestId, text: trimmed };
        holdAttachedAction(clientRequestId);
        const names = uniqueNames([...(composerMode?.targets ?? []), ...typedTargets]);
        executeAction(character, 'emit', {
          text: spoken,
          client_request_id: clientRequestId,
          ...(names.length > 0 ? { target_names: names } : {}),
        });
        submittingRef.current = false;
        return true;
      }
      if (submitEmitAnswer()) return;

      // WebSocket path: existing behavior. Server-side auto-link will attach
      // any pending ACTION interactions when the POSE is created. A line that was not sent stays
      // in the box, and so does the action attached to it.
      if (!send(character, fullCommand)) {
        submittingRef.current = false;
        return;
      }
      // A legacy command socket has no structured acknowledgement. Treat the
      // command dispatch itself as prose acceptance and dispatch the attached
      // action after it, never before it. Structured REST poses use the
      // correlated callback above instead.
      function dispatchAttachedActionAfterSocketSend() {
        if (actionAttachment && onSubmitAction) {
          onSubmitAction(actionAttachment, undefined, attachedFields ?? undefined);
          setCheckContext(NO_CHECK_CONTEXT);
        }
      }
      dispatchAttachedActionAfterSocketSend();

      // Finding 4 fix (#3760 final review) — this fallback (reached when a
      // stored whisper/tt's target/place can't be resolved right now, an
      // explicit command override, or a pose with no sceneId) never calls
      // `draftStore.beginSend()`/`acknowledge()` — it dispatches raw WS text,
      // not a structured ack. Left untouched, the v2 draft kept whatever
      // pending/rejected status it had (e.g. a "Resume & retry" on a stored
      // draft whose target has since left the room), so the stranded/rejected
      // banner re-rendered on the next tick over the now-emptied textarea,
      // dismissible only via Discard. `discard()` (not `acknowledge()`, which
      // requires a matching `clientRequestId` this fire-and-forget path never
      // tracks) resets the draft to clean — which, since #3784, is also what
      // empties the textarea: one call, not a pair that can drift apart.
      discard();

      setHistory((prev) => [...prev, trimmed]);
      setHistoryIndex(-1);
      // I3: Clear synchronously — React batches the state updates above,
      // so this runs on the same tick and prevents double-submission.
      submittingRef.current = false;
    }
    submitPoseOrCommand();
  }, [
    character,
    sendConsole,
    composerMode,
    draft,
    send,
    executeAction,
    beginSend,
    acknowledge,
    rejectDraft,
    discard,
    roomCharacters,
    currentPlaceId,
    actionAttachment,
    onSubmitAction,
    sceneId,
    personaId,
    pendingActionIds,
    asCompanion,
    detachedActionIds,
    onPoseSubmitted,
    isEntrance,
    entranceTechnique,
    ready,
    replyTarget,
    markAnswer,
    settleAnswer,
    replyRefusal,
    tagRefusal,
    composerLine,
    keepPrivate,
    reflection,
    refreshReflectionOptions,
    showReflectionLine,
    sineating,
    refreshSineating,
    showSineatingLine,
    reach,
    showMarkLine,
    refreshRecordedActs,
    feeling,
    refreshFeeling,
    refreshPendingActions,
    checkContext,
  ]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'ArrowUp' && draft.content === '') {
      e.preventDefault();
      if (history.length > 0) {
        const newIndex = historyIndex <= 0 ? history.length - 1 : historyIndex - 1;
        setHistoryIndex(newIndex);
        setContent(history[newIndex]);
      }
    }
  };

  // Once the entrance is made, an attached technique has nothing to anchor to.
  useEffect(() => {
    if (!isEntrance) setEntranceTechnique(null);
  }, [isEntrance]);

  const whisperTargets = useMemo<WhisperTarget[]>(
    () =>
      roomCharacters.flatMap(({ name, persona_id: personaId }) =>
        personaId == null ? [] : [{ name, personaId }]
      ),
    [roomCharacters]
  );
  const handleModeChange = useCallback(
    (mode: string, whisperTo?: WhisperTarget) => {
      // A mode can be picked with none set yet (#3857): the selector's label is
      // the truth, so choosing an entry always takes effect.
      if (!onModeChange || composerMode?.locked) return;
      const label = modeWord(mode);
      // The listener of a whisper is not who the next open pose is addressed to.
      const addressed = composerMode?.command === 'whisper' ? undefined : composerMode;
      const picked: ComposerMode = whisperTo
        ? {
            command: mode,
            targets: [whisperTo.name],
            targetPersonaId: whisperTo.personaId,
            label: `Whisper to ${whisperTo.name}`,
          }
        : {
            command: mode,
            targets: addressed?.targets ?? [],
            targetPersonaId: addressed?.targetPersonaId,
            label,
          };
      pickMode(privateModeOf(picked, currentPlaceId));
      onModeChange(picked);
    },
    [onModeChange, composerMode, pickMode, currentPlaceId]
  );

  const handleChange = useCallback(
    (val: string) => {
      setHistoryIndex(-1);
      // The single write path for composer text (#3784). The store holds the
      // content AND the send-state (`clientRequestId`/`status`/`mode`) that
      // `beginSend()` reads at submit time, so an edit invalidating an
      // in-flight attempt is one call that cannot half-apply. It also has to
      // happen HERE, a render ahead of any submit: `beginSend()`'s doc
      // comment warns against calling `setContent` and `beginSend` back to
      // back in one synchronous handler, since the latter reads the draft
      // from its render closure.
      setContent(val);
    },
    [setContent]
  );

  const ghostText = useMemo(() => {
    // #3294 \u2014 a companion emote overrides the normal mode ghost text entirely
    // (submission bypasses composerMode while active).
    if (asCompanion) {
      return `As ${asCompanion.name}`;
    }
    if (!composerMode) return '';
    if (composerMode.command === COMMANDS_MODE) return 'Staff command';
    const mode = modeWord(composerMode.command);
    let text: string;
    if (composerMode.targets.length > 0) {
      const lead = composerMode.command === 'page' ? 'Page' : `${mode} to`;
      text = `${lead} ${composerMode.targets.join(', ')}`;
    } else {
      text = composerMode.label || mode;
    }
    if (actionAttachment) {
      text += ` with ${actionAttachment.name}`;
      if (actionAttachment.target) text += ` on ${actionAttachment.target}`;
    }
    if (isEntrance) {
      text += ' (entrance)';
    }
    return text;
  }, [asCompanion, composerMode, actionAttachment, isEntrance]);

  // #2183 — entrance-technique target candidates: the scene's participants.
  const entranceCandidates = useMemo<TargetCandidate[]>(
    () => (sceneDetail?.participants ?? []).map((p) => ({ id: p.id, name: p.name })),
    [sceneDetail?.participants]
  );

  const autocompleteItems = useMemo(() => {
    if (sceneId && sceneDetail?.participants) {
      return sceneDetail.participants.map((p) => ({
        name: p.name,
        thumbnail_url: null as string | null,
      }));
    }
    return roomCharacters;
  }, [sceneId, sceneDetail?.participants, roomCharacters]);

  // Append @name when a pending target arrives
  useEffect(() => {
    if (!targetToAppend) return;
    // The updater form (#3784) reads the CURRENT content inside the store's
    // own setState, so this effect never has to depend on `draft.content` —
    // which would re-run it on every keystroke.
    setContent((previous) => withTargetAdded(previous, targetToAppend, peopleHere ?? []));
    onTargetConsumed?.();
  }, [targetToAppend, onTargetConsumed, setContent, peopleHere]);

  // The scene's own controls at the right of the toolbar; in Commands mode the
  // console control stands alone there (#3857).
  const sceneRightSlot = sceneId ? (
    <div className="flex items-center gap-1">
      {isStaff && <StaffConsole character={character} active={false} sendConsole={sendConsole} />}
      {isEntrance && personaId != null && (
        <span
          role="status"
          title="Your first pose is your entrance. Others can acclaim it."
          data-testid="entrance-state"
          className="flex min-h-8 items-center gap-1 rounded bg-amber-500/20 px-2 text-xs font-medium text-amber-600 dark:text-amber-400"
        >
          Entrance
        </span>
      )}
      {isEntrance && personaId != null && (
        <EntranceTechniqueAttachment
          personaId={personaId}
          candidates={entranceCandidates}
          value={entranceTechnique}
          onChange={setEntranceTechnique}
        />
      )}
      <ActionAttachment
        sceneId={sceneId}
        attachment={actionAttachment ?? null}
        onAttach={(action) => onActionAttach?.(action)}
        onDetach={() => onActionDetach?.()}
        target={attachmentTarget}
        actionRequestId={pendingSpeechRef.current?.clientRequestId}
        actingPersonaId={personaId}
      />
    </div>
  ) : undefined;

  // The Context menu of what is being sent, with the attached action's set-up placed first
  // when there is one. The resonance mark belongs to a pose alone.
  function sendContext(setUpFields: ReactNode, defaultOpen: boolean, withReach: boolean) {
    return (
      <CheckContext
        characterId={sceneId !== undefined && personaId != null ? (characterSheetId ?? null) : null}
        value={checkContext}
        onChange={setCheckContext}
        rolls={Boolean(actionAttachment)}
        defaultOpen={defaultOpen}
        className="m-2"
      >
        {setUpFields}
        {withReach && hasResonances && (
          <ReachRow
            characterSheetId={characterSheetId ?? null}
            value={reach}
            onChange={setReach}
            ephemeral={sceneDetail?.is_ephemeral === true}
            className="border-0 p-0"
          />
        )}
        {withReach && hasFeelings && (
          <FeelingRow
            characterSheetId={characterSheetId ?? null}
            value={feeling}
            onChange={setFeeling}
            className="border-0 p-0"
          />
        )}
      </CheckContext>
    );
  }

  // The Context of an attached action on someone (#5381), whatever is being sent with it: a
  // pose, a say, a whisper or table talk. Null with no such action attached.
  function attachedActionContext(withReach: boolean) {
    if (actionAttachment?.targetPersonaId == null) return null;
    return (
      <AttachedActionSetUp
        key={attachmentKey}
        ref={attachedSetUpRef}
        attachment={actionAttachment}
        characterId={characterSheetId ?? null}
        sceneId={sceneId ?? ''}
      >
        {(setUpFields) => sendContext(setUpFields, true, withReach)}
      </AttachedActionSetUp>
    );
  }

  function renderComposerFooter() {
    if (isCommandsMode || asCompanion) return null;
    const isPose = !composerMode || composerMode.command === 'pose';
    const setUp = attachedActionContext(isPose);
    if (!isPose && !setUp) return null;
    // The rows scroll in a box of their own, so the feed above the composer stays readable
    // however many of them there are. An attached action's set-up comes first in it.
    return (
      <div className="max-h-[22dvh] overflow-y-auto" data-testid="composer-footer">
        {setUp}
        {isPose && (
          <>
            <SineatingRow
              characterSheetId={characterSheetId ?? null}
              inScene={sceneId !== undefined && personaId != null}
              value={sineating}
              onChange={changeSineating}
              className="m-2"
            />
            <ReflectingOnRow
              characterSheetId={characterSheetId}
              value={reflection}
              onChange={changeReflection}
              className="m-2"
              folded
            />
            {/* The Context of the pose (#5381, call 95): the resonance mark, a goal, a
                like or a struggle and, with an action attached, the reverie for its roll.
                The entries ride the scene pose endpoint, so they show only in a scene. */}
            {!setUp && sendContext(null, reach.on, true)}
          </>
        )}
      </div>
    );
  }

  return (
    <div className="play-composer-safe shrink-0 border-t">
      {storageUnavailable && (
        <div
          className="flex items-center gap-2 bg-muted/60 px-3 py-1.5 text-xs text-muted-foreground"
          data-testid="storage-unavailable-notice"
        >
          <span>This draft will be lost on reload.</span>
        </div>
      )}
      {composerBanner === 'stranded' && (
        <div
          className="flex flex-wrap items-center gap-2 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-600"
          data-testid="stranded-draft-banner"
        >
          <span className="min-w-0 flex-1">
            <strong>Unsent draft from {strandedContext}.</strong>
          </span>
          <span className="flex shrink-0 gap-2">
            <button type="button" className="min-h-8 underline" onClick={discard}>
              Discard
            </button>
            <button type="button" className="min-h-8 underline" onClick={handleSubmit}>
              Retry
            </button>
          </span>
        </div>
      )}
      {composerBanner === 'pending' && (
        <div
          className="flex items-center gap-2 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-600"
          data-testid="send-pending-banner"
        >
          <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
          <span>Sending…</span>
        </div>
      )}
      {composerBanner === 'rejected' && (
        <div
          className="flex items-center gap-2 bg-destructive/10 px-3 py-1.5 text-xs text-destructive"
          data-testid="send-rejected-banner"
        >
          <span>Not sent. {draft.rejectionReason}</span>
        </div>
      )}
      {composerBanner === 'unknown' && (
        <div
          className="flex flex-wrap items-center gap-2 bg-muted/60 px-3 py-1.5 text-xs text-muted-foreground"
          data-testid="send-unknown-banner"
        >
          <span className="min-w-0 flex-1">Connection lost. This may not have sent.</span>
          <span className="flex shrink-0 gap-2">
            <button
              type="button"
              className="min-h-8 underline"
              onClick={handleCheckStatus}
              disabled={checkingSubmissionStatus}
            >
              Check status
            </button>
            <button type="button" className="min-h-8 underline" onClick={handleSubmit}>
              Retry
            </button>
          </span>
        </div>
      )}
      {replyTarget && !isCommandsMode && (
        <div
          className="flex items-center gap-2 bg-accent/40 px-3 py-1.5 text-xs"
          data-testid="reply-context"
        >
          <span className="min-w-0 flex-1 truncate">
            {/* #3787 -- for an `action`/`outcome` row, `replyTarget.persona`
                is the Narrator (the bookkeeping author), not the event that
                happened; naming it here is the same leak the reader's
                involvement mark had to avoid. Name the event, not the
                author: show the excerpt alone for those two modes. */}
            {isGameWritten(replyTarget) ? (
              <>Replying to: {excerptOf(replyTarget.content, 140)}</>
            ) : (
              <>
                Replying to <strong>{replyTarget.persona.name}</strong>:{' '}
                {excerptOf(replyTarget.content, 140)}
              </>
            )}
          </span>
          <button type="button" className="min-h-8 underline" onClick={onCancelReply}>
            Cancel reply
          </button>
        </div>
      )}
      {replyRefusal && !replyRefusal.reachable && (
        <div
          className="flex flex-col gap-0.5 border-l-2 border-destructive bg-destructive/10 px-3 py-1.5 text-xs"
          data-testid="reply-refusal"
          role="status"
          aria-live="polite"
        >
          <strong className="text-destructive">{replyRefusal.reason}</strong>
          {replyRefusal.hint && <span className="text-muted-foreground">{replyRefusal.hint}</span>}
        </div>
      )}
      {tagRefusal && !tagRefusal.reachable && (
        <div
          className="flex flex-col gap-0.5 border-l-2 border-destructive bg-destructive/10 px-3 py-1.5 text-xs"
          data-testid="tag-refusal"
          role="status"
          aria-live="polite"
        >
          <strong className="text-destructive">{tagRefusal.reason}</strong>
          {tagRefusal.hint && <span className="text-muted-foreground">{tagRefusal.hint}</span>}
        </div>
      )}
      {heldNote && (
        <div
          className="flex flex-col gap-0.5 border-l-2 border-destructive bg-destructive/10 px-3 py-1.5 text-xs"
          data-testid="line-held"
          role="status"
          aria-live="polite"
        >
          <strong className="text-destructive">{heldNote.reason}</strong>
        </div>
      )}
      <RichTextInput
        value={draft.content}
        onChange={handleChange}
        onSubmit={handleSubmit}
        onKeyDown={handleKeyDown}
        rows={emptyRows}
        submitOnEnter={submitOnEnter}
        formatting={!isCommandsMode}
        textareaClassName={isCommandsMode ? 'font-mono text-sm' : undefined}
        submitDisabled={
          !ready ||
          Boolean(replyRefusal && !replyRefusal.reachable) ||
          Boolean(tagRefusal && !tagRefusal.reachable) ||
          isReflectionIncomplete(reflection) ||
          heldNote !== null
        }
        disabled={draft.status === 'pending'}
        leftSlot={
          <div className="flex items-center gap-1">
            {speakingAs && (
              <span
                className="flex items-center gap-1 rounded-full bg-accent/50 py-0.5 pl-0.5 pr-2 text-xs font-medium"
                title={`Speaking as ${speakingAs.name}`}
                data-testid="speaking-as-chip"
              >
                <PersonaAvatar
                  source={{ name: speakingAs.name, thumbnailUrl: speakingAs.thumbnailUrl }}
                  size="sm"
                />
                <span>{speakingAs.name}</span>
              </span>
            )}
            <ModeSelector
              currentMode={composerMode?.command ?? 'pose'}
              onModeChange={handleModeChange}
              isAtPlace={isAtPlace ?? false}
              locked={composerMode?.locked ?? false}
              staff={isStaff}
              whisperTargets={whisperTargets}
              whisperingTo={
                composerMode?.command === 'whisper' ? composerMode.targets[0] : undefined
              }
            />
            {composerMode && SPEECH_COMPOSER_MODES.has(composerMode.command) && (
              <LanguageSelector character={character} />
            )}
            {!isCommandsMode && <CompanionSelector value={asCompanion} onChange={setAsCompanion} />}
          </div>
        }
        rightSlot={
          isCommandsMode ? (
            <StaffConsole character={character} active sendConsole={sendConsole} />
          ) : (
            sceneRightSlot
          )
        }
        footer={renderComposerFooter()}
        ghostText={ghostText}
        autocompleteItems={autocompleteItems}
      />
      {draft.content.length > MAX_POSE_LENGTH - 500 && (
        <p
          className={`px-3 py-1 text-xs ${draft.content.length > MAX_POSE_LENGTH ? 'text-destructive' : 'text-muted-foreground'}`}
          role={draft.content.length > MAX_POSE_LENGTH ? 'alert' : undefined}
        >
          {draft.content.length.toLocaleString()} / {MAX_POSE_LENGTH.toLocaleString()} characters
        </p>
      )}
      {characterSheetId != null && (
        <SettleAuraDialog
          characterSheetId={characterSheetId}
          open={settleOpen}
          onOpenChange={setSettleOpen}
        />
      )}
    </div>
  );
}

import type { CheckLineData } from '@/checks/types';
import type { FeedKind } from '@/game/feedKinds';
import type { Interaction, NarratedEvent } from '@/scenes/types';
import type { components } from '@/generated/api';

export const GAME_MESSAGE_TYPE = {
  SYSTEM: 'system',
  CHAT: 'chat',
  ACTION: 'action',
  TEXT: 'text',
  CHANNEL: 'channel',
  ERROR: 'error',
  NARRATIVE: 'narrative',
  GEMIT: 'gemit',
} as const;

export type GameMessageType = (typeof GAME_MESSAGE_TYPE)[keyof typeof GAME_MESSAGE_TYPE];

export const WS_MESSAGE_TYPE = {
  TEXT: 'text',
  LOGGED_IN: 'logged_in',
  VN_MESSAGE: 'vn_message',
  MESSAGE_REACTION: 'message_reaction',
  COMMANDS: 'commands',
  ROOM_STATE: 'room_state',
  SCENE: 'scene',
  COMMAND_ERROR: 'command_error',
  ROULETTE_RESULT: 'roulette_result',
  /** Inbound: slim ping — a battle's round transitioned; clients refetch the REST aggregate. */
  BATTLE_STATE: 'battle_state',
  /** Inbound: slim ping — a combat encounter changed and committed; clients refetch it (#4644). */
  COMBAT_ENCOUNTER_STATE: 'combat_encounter_state',
  INTERACTION: 'interaction',
  PUPPET_CHANGED: 'puppet_changed',
  /** Inbound: result of an `execute_action` invocation. */
  ACTION_RESULT: 'action_result',
  /** Outbound: invoke a registered action by name with kwargs. */
  EXECUTE_ACTION: 'execute_action',
  /** Inbound: someone applauded your content; anonymous. */
  KUDOS_RECEIVED: 'kudos_received',
  /** Inbound: a new letter arrived for one of the recipient's tenures (#2160). */
  MAIL_ARRIVED: 'mail_arrived',
  /** Inbound: an IC missive came due for one of this character's personas (#3289). */
  MISSIVE_ARRIVED: 'missive_arrived',
  /** Inbound: a message in a channel the account joined; never enters the IC feed (#3299). */
  CHANNEL_MESSAGE: 'channel_message',
  /** Inbound: staff deleted a channel message; drop the row (#3299). */
  CHANNEL_MESSAGE_REMOVED: 'channel_message_removed',
  /** Inbound: slim ping: a trade of this character's changed; refetch it (#5758). */
  TRADE_STATE: 'trade_state',
  /** Inbound: a story message was saved; read the list and the numbers again (#5796). */
  STORY_MESSAGES_CHANGED: 'story_messages_changed',
  /** Inbound: an environmental hazard entered a damaging stage; show the response card (#2846). */
  HAZARD_PROMPT: 'hazard_prompt',
  REQUEST_ROOM_STATE: 'request_room_state',
  STATE_RESYNC: 'state_resync',
  STATE_RESYNC_ERROR: 'state_resync_error',
  /** Outbound: puppet a character on this socket's session (#3933). */
  PUPPET: 'puppet',
  /** Inbound: the death condolence line, kwargs `{character, body}` (#3933). */
  CHARACTER_DIED: 'character_died',
  /** Inbound: an estate settlement opened; the REST view owns it (#3933). */
  ESTATE_SETTLEMENT_OPENED: 'estate_settlement_opened',
  /** Inbound: Evennia's own out-of-band echo (#3933). */
  OOB: 'oob',
  /** Inbound: Evennia's client-settings frame (#3933). */
  WEBCLIENT_OPTIONS: 'webclient_options',
  /** Inbound: a new GM prompt landed in this GM's queue (#4101). */
  GM_PROMPT: 'gm_prompt',
  /** Inbound: a pose's endorsements, tags or reactions changed; refetch it (#4508). */
  INTERACTION_CHANGED: 'interaction_changed',
  /** Inbound: the Server is about to end this session, kwargs `{message}` (#5679). */
  SESSION_ENDED: 'session_ended',
} as const;

export type SocketMessageType = (typeof WS_MESSAGE_TYPE)[keyof typeof WS_MESSAGE_TYPE];

/** Evennia's own client-protocol frames; no Arx meaning, never story content (#3933). */
export const EVENNIA_CONTROL_TYPES: ReadonlySet<string> = new Set([
  'channel',
  'ping',
  'heartbeat',
  'reconnect',
  'nickname',
  'subscribe',
  'unsubscribe',
  'repeat',
  'monitored',
  'send',
  'role',
  'session',
  'privmsg',
  'request_nicklist',
  'reportable_variables',
  'reported_variables',
  'sendable_variables',
]);

/** What the player reads when an action has no connection to go out on. */
export const NOT_IN_WORLD = 'You must enter or return to the world first.';

/**
 * The close reasons that mean the server ended the session on purpose, so the
 * client leaves the game and does not reconnect: the player typed `quit`, or
 * staff typed `boot` or `ban` (#5679). The Portal sends the reason on the close
 * frame. `src/web/tests/test_quit_close_reason_parity.py` reads the server's
 * reasons and fails when they are not exactly these.
 */
export const SERVER_QUIT_CLOSE_REASONS: ReadonlySet<string> = new Set([
  'quit',
  'quit/all',
  'boot',
  'boot/sid',
  'ban',
]);

/** The ones that end a single session. The others end every session of the account. */
export const ONE_SESSION_CLOSE_REASONS: ReadonlySet<string> = new Set(['quit', 'boot/sid']);

export interface GameMessage {
  content: string;
  timestamp: number;
  type: GameMessageType;
}

/**
 * One typed text line in the feed (#3856): a look result, an item line, an
 * error, an arrival or departure, a narrative emit, or a plain system line.
 * Built by the socket hook from a `text` frame and its `kwargs.type`
 * (`game/feedKinds.ts` maps the wire type to the kind); rendered by both
 * readers at its timestamp among the interactions.
 */
export interface FeedNote {
  id: string;
  kind: FeedKind;
  content: string;
  /** What a look was at, when the server names it (`kwargs.subject`). */
  subject?: string;
  /** ISO-8601, client clock at receipt; sorts as a string against interaction timestamps. */
  timestamp: string;
  /**
   * A `warning` that is good news (drawn green) or bad news (drawn red) (#3771). A warning
   * without one is amber; absent on every other kind.
   */
  tone?: 'good' | 'bad';
  /**
   * The correspondent of a page (#4129): the server tags both the line a
   * character receives and the echo the sender gets with the other party, so
   * the rail groups them under one row. Absent on every other kind.
   */
  from?: { personaId: number; name: string };
  /** True on the sender's own echo of a page, which never counts as unread. */
  outgoing?: boolean;
  /** The line names a roll's result, so it waits for the wheel that decides the roll (#5373). */
  rollResult?: boolean;
  /**
   * The note carries the "Settle the aura" button (#5124): the writer's own confirmation
   * that a reflection is recorded. Local to this client; nobody else is told.
   */
  settle?: boolean;
  /**
   * A line from a player channel (#3299), kind `channel`, built from the channel
   * message caches (never from the session): `content` is the plain message
   * text. `hiddenCount` above zero makes it the "N hidden" divider that stands
   * for a run of a blocked author's lines (`content` and `speaker` empty).
   */
  channel?: {
    id: number;
    name: string;
    messageId: number;
    speaker: string;
    hiddenCount: number;
  };
}

/**
 * One line of the staff console (#3857): the Commands-mode line as sent
 * (`sent`), or what the server said back to it.
 */
export interface ConsoleLine {
  id: string;
  content: string;
  /** The staff member's own line, echoed above its answers. */
  sent?: boolean;
  timestamp: string;
}

export type IncomingMessage = [SocketMessageType, unknown[], Record<string, unknown>?];

export type OutgoingMessage =
  | [typeof WS_MESSAGE_TYPE.TEXT, [string], Record<string, unknown>]
  | [typeof WS_MESSAGE_TYPE.EXECUTE_ACTION, [], { action: string; kwargs: Record<string, unknown> }]
  | [typeof WS_MESSAGE_TYPE.REQUEST_ROOM_STATE, [], { client_request_id: string }]
  | [typeof WS_MESSAGE_TYPE.PUPPET, [], { character: string }];

/**
 * Result payload for an `execute_action` round-trip. Mirrors the dataclass
 * returned by the backend's action dispatcher: success indicates whether the
 * service succeeded, message is a human-readable string (may be null when the
 * action has no message), and data carries any structured payload the action
 * elects to return. `client_request_id` echoes the id the dispatching client
 * sent in its `kwargs`, when it sent one (#3781) — a listener that tracks a
 * specific dispatch should compare this against its own id rather than
 * assuming the next `action_result` event on the bus is theirs.
 */
export interface ActionResultPayload {
  success: boolean;
  message: string | null;
  data: Record<string, unknown> | null;
  client_request_id?: string | null;
}

export interface VnMessagePayload {
  text: string;
  speaker: Record<string, unknown>;
  presentation: Record<string, unknown>;
  interaction: Record<string, unknown>;
  timing: Record<string, unknown>;
}

export interface MessageReactionPayload {
  message_id: string;
  reaction: string;
  actor: Record<string, unknown>;
  counts?: Record<string, number>;
}

export interface CommandPayload {
  command: string;
  params?: Record<string, unknown>;
}

export type CommandsPayload = CommandPayload[];

export interface RoomStateObject {
  /** Left out for a character, who is named by `persona_id` (#5403). */
  dbref?: string;
  name: string;
  thumbnail_url: string | null;
  description?: string;
  /** The face a character shows (#4030): what every action and read names them by. */
  persona_id?: number | null;
  /**
   * The roster entry the sheet page `/characters/:id` takes (#5403): the page of the face
   * shown. Null for a face with no roster page (a mask, a disguise, an alter ego).
   */
  roster_entry_id?: number | null;
  /** Whether the viewing character's active persona owns this room (#1470). */
  is_owner?: boolean;
  /** Whether the room is publicly listed (the editor's privacy toggle state). */
  is_public?: boolean;
  /** Whether this object has an active BOARD-kind MissionGiver bound to it (#3044). */
  is_mission_board?: boolean;
  /** The Place this character currently occupies, if any (#3810). Only ever set on `characters` entries. */
  place_id?: number | null;
  /**
   * Whether this character has entered the room's live scene (#3867): false at the
   * threshold (present, no line of their own yet), null with no live scene. Only ever
   * set on `characters` entries.
   */
  in_scene?: boolean | null;
}

/** An active class-1+ NPC placement (Functionary) standing in this room (#3044). */
export interface NpcGiver {
  /** The NPCRole pk — the kwarg `startInteraction`/`NPCInteractionDialog` expect. */
  role_id: number;
  name: string;
}

/** One local tiding carried by a room's civic-hub feature (#1450). */
export interface HubTidingsItem {
  /** Feed row kind: 'DEED' or 'SCANDAL'. */
  kind: string;
  headline: string;
  subject: string;
  /** Authored scandal-category label ("Treacherous Scandal") when the row carries one. */
  category: string | null;
  occurred_at: string;
}

/** The room's civic-hub tidings block: present only where a board/crier stands (#1450). */
export interface HubTidings {
  /** Feature strategy: 'NOTICE_BOARD' or 'TOWN_CRIER'. */
  kind: string;
  /** The feature kind's display name ("Notice Board", "Town Crier"). */
  name: string;
  /** The hub's area pk — anchors the public wanted board (#1826); null when unareaed. */
  area_id?: number | null;
  items: HubTidingsItem[];
}

/** One substance the viewer senses in a place, and the step it reads at (#5125). */
export interface PrimumSense {
  substance_id: number;
  substance_name: string;
  step_name: string;
  /** Sensed through a sighting here, not her own Gift: gone when she leaves. */
  from_sighting?: boolean;
}

/** One Primum the viewer can extract: from the lair, or from a slain creature (#5125). */
export interface HarvestOffer {
  substance_id: number;
  substance_name: string;
  /** place | creature */
  source: string;
  /** The slain foe's pk; null for a lair. */
  opponent_id: number | null;
  opponent_name: string;
  step_name: string;
  /** The harvest check she rolls; empty while none is set. */
  check_name: string;
  /** Action points one attempt costs, good roll or bad; 0 when free. */
  ap_cost: number;
  /** What her thread on a Gift of this substance adds to the check; 0 without one. */
  thread_bonus?: number;
  /** The Gift whose thread adds the bonus; empty without one. */
  thread_gift_name?: string;
  /** The played character the offer belongs to; set on a slain foe's offers only. */
  character_id?: number;
}

/** The `primum` block of a `room_state` frame, written for one viewer (#5125). */
export interface PrimumBlock {
  sensed: PrimumSense[];
  /** The look sentence; empty when nothing is sensed. */
  line: string;
  harvestable: HarvestOffer[];
}

/** One resonance the viewer senses a charge in here, and the band it reads at (#3771). */
export interface ChargeSense {
  resonance_id: number;
  resonance_name: string;
  affinity_name: string;
  /** The staff-written band word; never a number. */
  step_name: string;
  /** Sensed through a sighting here, not a resonance she holds: gone when she leaves. */
  from_sighting?: boolean;
}

/** The `charge` block of a `room_state` frame, written for one viewer (#3771). */
export interface ChargeBlock {
  sensed: ChargeSense[];
  /** The look sentence; empty when nothing is sensed. */
  line: string;
}

/** The way to a place, exit by exit (#6062). No steps: no public way there from here. */
export interface DirectionsBlock {
  destination_id: number;
  destination: string;
  steps: { exit_id: number; exit_name: string; room_id: number }[];
}

/** The room itself and its exits, which always carry a dbref. */
export type PlacedRoomObject = RoomStateObject & { dbref: string };

export interface RoomStatePayload {
  /** The character whose room this is; a socket ignores another character's (#5759). */
  character_name?: string;
  room: PlacedRoomObject & { ancestry?: { id: number }[] };
  /** Server revision used to reject stale same-socket snapshots. */
  state_epoch?: string;
  state_sequence?: number;
  /** Correlates a targeted resync snapshot with its acknowledgement. */
  resync_request_id?: string;
  characters: RoomStateObject[];
  objects: RoomStateObject[];
  exits: PlacedRoomObject[];
  /** The caller's own current Place, if any (#3810); excluded from `characters` by design. */
  viewer_place_id?: number | null;
  scene?: SceneSummary | null;
  hub?: HubTidings | null;
  /** Active NPC placements in this room (#3044); absent/empty when none stand here. */
  npc_givers?: NpcGiver[];
  /** Placed decoration names, oldest first (#2991) — decor legible in scenes. */
  decorations?: string[];
  /** The room's bare 1-10 comfort level (#2991), no per-character offset. */
  comfort_level?: number;
  /**
   * #3288 — mandatory OOC disclosure: true when ANY occupant is concealed
   * (sneaking, invisible, whatever). Identity-free by construction; room-derived,
   * so it works with or without an active scene.
   */
  has_unseen_presence?: boolean;
  /** What the viewer senses here and can extract (#5125). */
  primum?: PrimumBlock;
  /** The charge the viewer senses here, as band words (#3771). */
  charge?: ChargeBlock;
  /** The directions the character is following (#6062); null when none. */
  directions?: DirectionsBlock | null;
}

export type ScenePrivacyMode = components['schemas']['PrivacyModeEnum'];

export interface SceneSummary {
  id: number;
  name: string;
  description: string;
  /** Who may read the scene. */
  privacy_mode: ScenePrivacyMode;
  /** Whether the server lets the viewer run this scene and end it: staff, its GM, its owner (#5778). */
  viewer_can_gm?: boolean;
  /** Whether the viewer may open the scene's page and finds its lines there (#6123). */
  viewer_has_log?: boolean;
  has_unseen_observer: boolean;
  /** Whether the viewing character has entered this scene (#3867); false until their first line. */
  viewer_entered?: boolean;
}

export interface ScenePayload {
  action: 'start' | 'update' | 'end';
  scene: SceneSummary;
}

export interface CommandErrorPayload {
  command: string;
  error: string;
}

/**
 * Payload for `kudos_received` messages — anonymous by design (ADR-0033).
 * Carries no giver identity: `description` is the audited, already-anonymized
 * text from the KudosTransaction; `source_category` is the applause axis
 * (pose chip, writeup commend, weekly engagement, spread-assist).
 */
export interface KudosReceivedPayload {
  amount: number;
  source_category: string;
  description: string;
}

/**
 * Slim arrival ping for `mail_arrived` messages (#2160). Anonymity boundary:
 * `sender_display` is the sender tenure's display name only, never an
 * account id/username. Carries no mail body — clients refetch the mail list
 * / unread count on receipt.
 */
export interface MailArrivedPayload {
  mail_id: number;
  sender_display: string;
  subject: string;
}

/**
 * Arrival ping for `missive_arrived` (#3289): an IC missive came due for one of this
 * character's faces. `sender_display` is the sender as the reader knows them. Carries no
 * body; clients refetch the missive list and unread count.
 */
export interface MissiveArrivedPayload {
  missive_id: number;
  recipient_persona_name: string;
  sender_display: string;
}

/**
 * A live channel message (#3299), sent to every web session on the account (the
 * client dedupes on `message_id`). `speaker` is display text only, never an
 * account name.
 */
export interface ChannelMessagePayload {
  message_id: number;
  channel_id: number;
  channel_name: string;
  speaker: string;
  body: string;
  created_at: string;
  is_own: boolean;
  notification_level: 'all' | 'badge' | 'none';
}

/** Staff deleted a channel message (#3299); ids only. */
export interface ChannelMessageRemovedPayload {
  message_id: number;
  channel_id: number;
}

/**
 * An environmental-hazard condition (sunlight bane/allergy, #2846) crossed
 * into a damaging stage. `endure_action`/`retreat_action` are action keys the
 * client dispatches through the normal action-dispatch endpoint; cover-up and
 * seek-shade route to existing wardrobe / room surfaces.
 */
export interface HazardPromptPayload {
  character_id: number;
  condition_name: string;
  stage_name: string;
  severity: number;
  player_text: string;
  endure_action: string;
  retreat_action: string;
}

export interface InteractionWsPayload {
  id: number;
  persona: { id: number; name: string; thumbnail_url: string };
  content: string;
  /** The whole sentence for this viewer (#3858), the actor in the line; see `Interaction.line`. */
  line?: string;
  /** The check lines of a roll this row carries, one per roller (#5373). */
  check_lines?: CheckLineData[];
  mode: string;
  timestamp: string;
  scene_id: number | null;
  place_id: number | null;
  place_name: string | null;
  receiver_persona_ids: number[];
  target_persona_ids: number[];
  /** Explicit narrative topology when supplied by the play protocol. */
  thread_id?: string | null;
  /** Top of the nesting tree this row's exchange belongs to (#3787). */
  root_thread_id?: string | null;
  reply_to?: { id: string; timestamp: string } | null;
  /** Cosmetic companion pose attribution (#3294); null/absent for a normal pose. */
  attributed_companion_id?: number | null;
  attributed_companion_name?: string | null;
  /** The GM prompt this row narrates (#4101), when it narrates one. Carries the
   * raw frozen persona name as-is -- the live push has no per-viewer concept. */
  narrates?: NarratedEvent | null;
  /**
   * The actions a POSE carries, serialized as the REST feed's `action_links` are (typed from
   * the generated REST shape so the two cannot drift); `[]` for every other mode. Absent on
   * frames from before the field existed.
   */
  action_links?: components['schemas']['InteractionActionLink'][];
  /**
   * The room-wide fields of the REST feed (#4508), typed from the feed row so the two cannot
   * drift. Each is the value the feed gives a viewer-less reader; the per-viewer ones
   * (`my_pose_endorsement`, `entry_endorsed_by_me`, `is_favorited`, `is_unread`,
   * a reaction's `reacted`) are never on the frame. Absent on frames from before they existed.
   */
  visibility?: Interaction['visibility'];
  /** Only on the frame of a viewer who muted the speaker; `content` and `line` are blank. */
  is_muted?: boolean;
  pose_kind?: Interaction['pose_kind'];
  endorsee_sheet_id?: Interaction['endorsee_sheet_id'];
  endorsable_resonances?: Interaction['endorsable_resonances'];
  availability?: Interaction['availability'];
  pose_endorsers?: Interaction['pose_endorsers'];
  act_marks?: Interaction['act_marks'];
  pending_picks?: Interaction['pending_picks'];
  entry_endorsers?: Interaction['entry_endorsers'];
  reactions?: Interaction['reactions'];
  reaction_windows?: Interaction['reaction_windows'];
  dramatic_moment_tags?: Interaction['dramatic_moment_tags'];
}

/** Redux-owned pose metadata. Full body text is intentionally absent. */
export type InteractionWsMetadata = Omit<InteractionWsPayload, 'content' | 'line'>;

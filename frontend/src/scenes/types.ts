import type { CheckLineData } from '@/checks/types';
import type { components } from '@/generated/api';
import type { CheckContextPayload } from '@/quirks/types';
import type { ScenePrivacyMode } from '@/hooks/types';

export interface RosterEntryRef {
  id: number;
  name: string;
  profile_url?: string;
}

export interface SceneParticipant {
  id: number;
  name: string;
  roster_entry?: RosterEntryRef | null;
}

export interface SceneParticipantRef extends SceneParticipant {
  roster_entry: RosterEntryRef;
}

export interface SceneSummary {
  id: number;
  name: string;
  participants: SceneParticipantRef[];
}

export interface SceneLocation {
  id: number;
  name: string;
}

export interface SceneListItem {
  id: number;
  name: string;
  description: string;
  date_started: string;
  location?: SceneLocation | null;
  participants: SceneParticipant[];
}

/** A persona present in a scene (has posed/participated) — the whisper-audience pool (#907). */
export interface ScenePersona {
  id: number;
  name: string;
  persona_type?: string;
  /**
   * The persona's character (CharacterSheet pk == character ObjectDB pk). Null for a
   * disguise the viewer has not uncovered, unless they play it, are staff or GM the
   * scene (#4888).
   */
  character_sheet?: number | null;
}

/** Compact public representation of a room position (id + name). */
export interface PositionSummary {
  id: number;
  name: string;
}

/** Adjacency graph entry for one position. */
export interface PositionAdjacencyItem {
  position_id: number;
  adjacent_position_ids: number[];
}

/**
 * A position-graph node — kind, elevation-anchor, cosmetic layout coords
 * (#2006), and covering-rampart state (#2209, null when uncovered).
 */
export interface PositionNode {
  id: number;
  name: string;
  kind: string;
  elevation_anchor_id: number | null;
  layout_x: number | null;
  layout_y: number | null;
  rampart_element: string | null;
  rampart_integrity: number | null;
  rampart_max_integrity: number | null;
  rampart_crack_state: string | null;
  /** Cover facts (#4608): overhead cover, and a line-of-sight break. */
  is_roofed: boolean;
  screens_ranged: boolean;
  /** Battle-map drawing (#4651): the place's rectangle in map squares, all null or all set. */
  area_x: number | null;
  area_y: number | null;
  area_w: number | null;
  area_h: number | null;
  terrain_name: string | null;
  terrain_art_url: string | null;
  /** Features standing in the place (#4675): drawn on the map, used by stunts. */
  features: PositionFeature[];
}

/** One feature standing in a place (#4675). */
export interface PositionFeature {
  id: number;
  name: string;
  art_url: string | null;
  square_x: number | null;
  square_y: number | null;
}

/** A position-graph edge — passability/gating state for obstacle visibility (#2006). */
export interface PositionEdgeInfo {
  position_a_id: number;
  position_b_id: number;
  is_passable: boolean;
  flight_ward_level: number;
  gating_challenge_name: string | null;
  integrity: number | null;
  max_integrity: number | null;
}

/** A persona present in the scene and the position it currently occupies (or null). */
export interface PersonaPosition {
  persona_id: number;
  position: PositionSummary | null;
  square_x: number | null;
  square_y: number | null;
}

/** Round resolution mode wire values (matches SceneRoundMode TextChoices). */
export type SceneRoundModeValue = 'open' | 'pose_order' | 'strict';

/** The scene's active round state, for the round-settings control (#1467). */
export interface SceneRoundState {
  mode: SceneRoundModeValue;
  advance_quorum_pct: number;
  max_actions_per_round: number;
  per_target_repeat_lock: boolean;
  status: string;
  round_number: number;
  /** DANGER rounds are forced to OPEN and are immutable — the form locks the mode field. */
  is_danger: boolean;
}

export interface SceneDetail extends SceneListItem {
  /**
   * True when the scene stores nothing (#5327), so a mark made there pays nothing
   * (`SceneDetail.is_ephemeral` in the generated schema); absent reads as stored.
   */
  is_ephemeral?: boolean;
  privacy_mode: ScenePrivacyMode;
  is_active: boolean;
  is_owner: boolean;
  /**
   * #5534: someone hidden is in the scene's room now. Room-derived and nameless, the same
   * marker the room panel shows; false for a finished scene. Absent reads as false.
   */
  has_unseen_presence?: boolean;
  /** True when the viewer is the scene GM/owner or has staff privileges. */
  viewer_can_gm: boolean;
  /**
   * True when the viewer is the scene's GM or staff (#5327): only they may name the resonance a
   * dramatic-moment tag pays. A scene owner who is not the GM is not. Absent reads as false.
   */
  viewer_can_name_tag_resonance?: boolean;
  /** Personas reachable via the scene's interactions; the delivery-receiver pool. */
  personas?: ScenePersona[];
  /** Room positions defined for this scene's location (#1017). */
  positions: PositionSummary[];
  /** Adjacency graph — which positions are reachable from each position (#1017). */
  position_adjacency: PositionAdjacencyItem[];
  /** Current position for each persona in the scene (#1017). */
  persona_positions: PersonaPosition[];
  /** Active scene round (#1467); null when no round is in progress. */
  active_round: SceneRoundState | null;
  /** Full position-graph nodes for this scene's location (#2006). */
  position_nodes: PositionNode[];
  /** Full position-graph edges — obstacle/gate visibility (#2006). */
  position_edges: PositionEdgeInfo[];
  /**
   * The Beat this scene is currently running (#3425), null when none. Only
   * id, risk tier and authored clock size ride this payload - GM/staff
   * viewers only, server-side (`SceneListSerializer.get_running_beat`);
   * never internal beat text.
   */
  running_beat: { id: number; risk: string; clock_size: number } | null;
  /**
   * The scene's own level (#5405). null when none is set, and for a viewer who may not set it:
   * players see difficulty words, never numbers.
   */
  level?: number | null;
  /** The running beat's level, used while `level` is null; only a viewer who may set it reads it. */
  beat_level?: number | null;
  /** True for staff and for a GM of the scene (#5405). Absent reads as false. */
  viewer_can_set_level?: boolean;
  /**
   * Player-visible declared risk tier for the scene-header badge (#3433).
   * Precedence: running_beat.risk -> the active combat encounter's
   * story_beat.risk -> the scene's PENDING DecisiveCheckMarker's beat risk ->
   * null. Tier string only (RenownRisk value) -- never a beat id/name.
   * null also covers RenownRisk 'none' (undeclared risk is not "safe").
   */
  declared_risk: 'low' | 'moderate' | 'high' | 'extreme' | null;
  /**
   * The running beat's open scene clock (#3567): size and fill only, every
   * viewer. null when the scene runs no beat or the beat has no clock.
   */
  clock: { size: number; filled: number } | null;
  /**
   * The scene's room art (#3556): the room's own thumbnail, falling back to
   * the nearest ancestor area's art (the #3477 cascade). null when neither
   * the room nor any ancestor area designates art.
   */
  art_url: string | null;
}

/** #3434 GM story rail - one authored opponent line on an ENCOUNTER beat. */
export interface GMStoryRailOpponentLine {
  id: number;
  creature_template: number;
  count: number;
  position_name: string;
  order: number;
}

/** #3434 GM story rail - one authored situation/challenge template on a SITUATION beat. */
export interface GMStoryRailStagedTemplate {
  id: number;
  situation_template: number | null;
  challenge_template: number | null;
  order: number;
}

/** #3569 GM story rail - the running beat's staged battle; story-privileged viewers only. */
export interface GMStoryRailStagedBattle {
  blueprint_name: string;
  name: string;
  party_side_role: 'attacker' | 'defender';
  unit_line_count: number;
}

/**
 * #3434 GM story rail - the running beat's authored state.
 *
 * `internal_description`/`opponent_lines`/`staged_templates`/`staged_battle` are
 * null unless the viewer has standing on the running story (owner/lead-GM/staff) -
 * every other field is refereeing metadata any qualifying scene GM sees.
 */
export interface GMStoryRailBeat {
  id: number;
  kind: string;
  risk: string;
  outcome: string;
  predicate_type: string;
  clock_size: number;
  success_consequences_authored: boolean;
  failure_consequences_authored: boolean;
  expired_consequences_authored: boolean;
  internal_description: string | null;
  opponent_lines: GMStoryRailOpponentLine[] | null;
  staged_templates: GMStoryRailStagedTemplate[] | null;
  staged_battle: GMStoryRailStagedBattle | null;
}

/** #3434 GM story rail - one active StoryProtectedSubject; story-privileged viewers only. */
export interface GMStoryRailProtectedSubject {
  id: number;
  story: number;
  subject_kind: string;
  subject_sheet: number | null;
  subject_item: number | null;
  subject_society: number | null;
  subject_organization: number | null;
  subject_label: string | null;
  beat: number | null;
  is_active: boolean;
  notes: string;
  created_at: string;
}

/** #3434 GM story rail - one room clue placement; staff viewers only. */
export interface GMStoryRailCluePlacement {
  id: number;
  clue_name: string;
  detect_difficulty_level: number;
  is_active: boolean;
}

/** #3434 GM story rail - one character currently present in the scene's room. */
export interface GMStoryRailParticipant {
  character_sheet_id: number;
  name: string;
}

/** #3561 GM story rail - the fired branch for one stake, once the contract resolves it. */
export interface GMStoryRailStakeOutcome {
  column: string;
  outcome_key: string;
  resolution_summary: string;
}

/**
 * #3561 GM story rail - one stake on the running beat's contract, story-standing
 * viewers only. `severity` is the raw 1-5 integer (`StakeSeverity`); map it to a
 * label client-side, mirroring `stories/components/stakes/constants.ts`'s
 * `SEVERITY_OPTIONS` (Setback/Costly/Grave/Dire/Removal).
 */
export interface GMStoryRailStake {
  id: number;
  player_summary: string;
  severity: number;
  subject_kind: string;
  outcome: GMStoryRailStakeOutcome | null;
}

/**
 * #3561 GM story rail - the running beat's lock state: the open activation, or
 * the most recent resolved one when none is open. Null only when the beat has
 * never been activated.
 */
export interface GMStoryRailActivation {
  locked_at: string;
  effective_risk: string;
  is_ready: boolean;
}

/** GET /api/scenes/{id}/gm-rail/ response (#3434; stakes/activation #3561). */
export interface GMStoryRailPayload {
  beat: GMStoryRailBeat | null;
  protected_subjects: GMStoryRailProtectedSubject[];
  clue_placements: GMStoryRailCluePlacement[];
  participants: GMStoryRailParticipant[];
  stakes: GMStoryRailStake[];
  activation: GMStoryRailActivation | null;
}

/**
 * GET /api/scenes/{id}/scenario/ response (#3565): the mission scenario a
 * scene is running its beats on. `group_beat` (participants only) mirrors the
 * journal group-beat endpoint's shape; `gm` (staff or viewers with standing on
 * the running story) carries the referee-only view of the same beat.
 */
export type SceneScenarioPayload = components['schemas']['SceneScenario'];

/** The GM-only scenario view: current node, every ballot, the last deed (#3565). */
export type SceneScenarioGM = components['schemas']['SceneScenarioGM'];

/** The GM scenario view's most recent deed - `{option_key, outcome_name}` (#3565). */
export type SceneScenarioLastDeed = components['schemas']['SceneScenarioLastDeed'];

export interface InteractionPersona {
  id: number;
  name: string;
  thumbnail_url?: string;
}

/** #3069 — one candidate pose in a precapture consent preview (the requester's own content). */
export interface PrecapturePreviewInteraction {
  id: number;
  persona_name: string;
  content: string;
  mode: string;
  timestamp: string;
}

/** #3069 — a pending "may we fold your recent poses into this scene" ask. */
export interface PrecaptureConsentRequest {
  id: number;
  scene: number;
  scene_name: string;
  room_name: string | null;
  status: 'pending' | 'accepted' | 'denied' | 'resolved' | 'expired';
  requested_at: string;
  responded_at: string | null;
  candidates: PrecapturePreviewInteraction[];
}

export interface EndorserBadge {
  persona_id: number;
  persona_name: string;
  thumbnail_url: string;
  resonance_id: number;
}

export interface InteractionReaction {
  emoji: string;
  count: number;
  reacted: boolean;
}

/** A reaction-emoji catalog entry (#1699). Nonzero valence also nudges the author's regard. */
export interface ReactionEmojiEntry {
  emoji: string;
  valence: number;
  sort_order: number;
}

/** Minimal ACTION Interaction embedded inside an action-link chip. */
export interface InlineActionInteraction {
  id: number;
  content: string;
  mode: string;
  timestamp: string;
}

/** Bridge row linking a POSE Interaction to a linked ACTION Interaction. */
export interface ActionLink {
  id: number;
  ordering: number;
  action_interaction: InlineActionInteraction;
  /**
   * Cheap critical-outcome signal (#996): true when the linked action defeated
   * its focused opponent. Drives first-paint auto-expand of the detail panel.
   * Optional for fixture/cache leniency — absent is treated as non-critical.
   */
  has_critical_effect?: boolean;
}

/** One selectable reaction chip on a window (#904). */
export interface ReactionWindowChoice {
  slug: string;
  label: string;
}

/** One persona's recorded reaction (public kinds only). */
export interface WindowReactionRow {
  persona_id: number;
  persona_name: string;
  choice: string;
}

/** A reaction window attached to a scene event (#904). */
export interface ReactionWindowPayload {
  id: number;
  kind: string;
  is_open: boolean;
  public: boolean;
  choices: ReactionWindowChoice[];
  reactions: WindowReactionRow[];
  counts: Record<string, number>;
  my_reaction: string | null;
}

/** Compact dramatic-moment tag embedded in interaction payloads (#1139). */
export interface DramaticMomentTagSummary {
  moment_type_label: string;
  character_sheet_id: number | null;
}

/** What a GM prompt is about (#4101). Matches GMPromptKind TextChoices (wire values). */
export type GMPromptKind =
  | 'dramatic_moment'
  | 'audere_surge'
  | 'audere_ultimate'
  | 'crossing'
  | 'miracle'
  | 'death'
  | 'stake_outcome'
  | 'standoff_cause'
  | 'being_answer';

/**
 * One row of the GM prompt queue (#4101; was the #2183 dramatic-moment
 * suggestion inbox). Mirrors `world.gm.serializers.GMPromptSerializer`.
 * `status` includes `narrated` per controller amendment R6-2 — a narrated
 * prompt stays in the queue until the GM dismisses it.
 */
export interface GMPrompt {
  id: number;
  kind: GMPromptKind;
  kind_label: string;
  status: string;
  scene: number | null;
  character_sheet: number | null;
  subject_name: string;
  subject_persona_id: number | null;
  moment_type: number | null;
  moment_type_label: string;
  technique_name: string;
  stake_summary: string;
  /** standoff_cause prompts: the proposed group, its cause, and why it fires (#4354). */
  standoff_group?: number | null;
  standoff_group_name?: string;
  standoff_cause_label?: string;
  standoff_reason?: string;
  standoff_force?: string;
  /** being_answer prompts (#4333): "<being> answers <name> (<tier>)." and the table whose page answers it. */
  being_answer_summary?: string;
  being_answer_table?: number | null;
  /** True when a rite performed in the scene raised it: its panel opens in the queue (slice 5). */
  being_answer_live?: boolean;
  resolution_note?: string;
  room_text: string;
  private_text: string;
  /** What happened, for the GM only: a miracle prompt's result, what was drawn, who prayed (#4349). */
  context_text?: string;
  prepared_for_character: boolean;
  created_at: string;
}

/**
 * The GM prompt a feed row narrates (#4101). Mirrors
 * `world.scenes.types.NarratedEventPayload`. `subject_name`/`subject_persona_id`
 * are absent entirely (never present-but-null) when the event has no subject
 * sheet or no presented persona resolves — render `kind_label` alone then.
 */
export interface NarratedEvent {
  prompt_id: number;
  kind: GMPromptKind;
  kind_label: string;
  subject_name?: string;
  subject_persona_id?: number;
}

/**
 * A resonance a pose marked by pointing at an act her character took (#5327). `undone` is set
 * once staff or the scene's GM undid the reward, and `undone_by` says which; `can_undo` is true
 * only for staff and the scene's GM on a mark that is not undone, and only on a refetched row
 * (a live frame never carries it).
 */
export type ActMark = components['schemas']['InteractionList']['act_marks'][number];

/**
 * A pick on a pose that named no resonance, waiting for the poser to accept it (#5327). Sent
 * only to the endorser (`mine`), the poser, the scene's GM and staff (`can_answer`), and only
 * on a refetched row (a live frame always carries none).
 */
export type PendingPick = components['schemas']['InteractionList']['pending_picks'][number];

/**
 * An action a pose's writer is trying on someone, waiting for the target's answer (#5381).
 * `line` is the sentence the server wrote for this viewer, the target named as the viewer
 * knows them. Only on a row read over REST: a live frame always carries none.
 */
export type PendingAction = components['schemas']['InteractionList']['pending_actions'][number];

export interface Interaction {
  id: number;
  /**
   * Stable server-assigned thread identity; absent on legacy rows. This is what
   * the row ANSWERS (#3787), not which pile it sits in, so it differs per level
   * of a nested exchange; group a whole exchange by `root_thread_id` instead.
   */
  thread_id?: string | null;
  /**
   * Top of the nesting tree this row's exchange belongs to (#3787). Null when the
   * row's own thread IS the root, and on a row that answers nothing, so a reader
   * falls back to `thread_id` there.
   */
  root_thread_id?: string | null;
  /** Explicit parent reference; never inferred from ordering or names. */
  reply_to?: { id: string; timestamp: string } | null;
  /** Retained rows may use durable receipts; temporary rows are tab-local. */
  availability?: 'retained' | 'temporary';
  /** Reader-local state, supplied by the play contract when available. */
  is_unread?: boolean;
  persona: InteractionPersona;
  content: string;
  /**
   * The whole sentence this viewer reads (#3858): the actor in the line, rendered
   * by the server at display time from `content`, the card's name and `mode`.
   * Readers show this; threading, muting and targets keep reading `content`.
   * Absent on rows serialized before it existed.
   */
  line?: string;
  /** The check lines of a roll this row carries, one per roller (#5373). */
  check_lines: CheckLineData[];
  mode: string;
  visibility: string;
  timestamp: string;
  scene: number | null;
  reactions: InteractionReaction[];
  /** Reaction windows on this event (#904); absent/empty for most rows. */
  reaction_windows?: ReactionWindowPayload[];
  is_favorited: boolean;
  place: number | null;
  place_name: string | null;
  /** IDs of personas permitted to see this interaction (access control — whispers, place-scoped). */
  receiver_persona_ids: number[];
  /** IDs of personas this action is directed at (threading/narrative — visible to everyone). */
  target_persona_ids: number[];
  /** ACTION Interactions linked to this POSE (populated only for POSE-mode rows). */
  action_links?: ActionLink[];
  /** Dramatic-moment tags on this interaction (#1139); absent/empty for untagged rows. */
  dramatic_moment_tags?: DramaticMomentTagSummary[];
  /**
   * The GM prompt this row narrates (#4101), when it narrates one. NOT
   * GM-gated — a narration row is a GM's own already-delivered line; tagging
   * it is plain feed metadata every viewer sees. Absent/null for an
   * un-narrated row.
   */
  narrates?: NarratedEvent | null;
  /** Classifies the pose for entry-endorsement filtering. Matches PoseKind TextChoices (lowercase wire format). */
  pose_kind: 'standard' | 'entry' | 'departure';
  endorsee_sheet_id: number | null;
  endorsable_resonances: { id: number; name: string }[];
  /**
   * The resonance the poser reached for (#5308). Absent on a live frame, which goes out before
   * the reach is written; the ids-only `interaction_changed` frame that follows refetches the row.
   */
  reached_resonance?: { id: number; name: string } | null;
  /** Resonances this pose marked, with the act each points at (#5327); absent reads as none. */
  act_marks?: ActMark[];
  /** Picks waiting for the poser's answer, for the people who may see them (#5327). */
  pending_picks?: PendingPick[];
  /** Actions the writer is trying, not yet answered by their target (#5381); absent is none. */
  pending_actions?: PendingAction[];
  /**
   * What this viewer may read of the goal, like or struggle the row's roll (or the pose itself)
   * was about, and whether a reverie was spent on it (#5381). Null for a viewer the server
   * sends nothing to, and absent on a live frame, which never carries it: the row is read
   * again for the people it concerns.
   */
  check_context?: CheckContextPayload | null;
  pose_endorsers: EndorserBadge[];
  my_pose_endorsement: {
    id: number;
    resonance_id: number;
    settled: boolean;
    /** True while the pick waits for the poser to accept it (#5327); the row is then not an endorsement yet. */
    awaiting_acceptance?: boolean;
  } | null;
  entry_endorsers: EndorserBadge[];
  entry_endorsed_by_me: boolean;
  /** True when this interaction's persona is muted by the viewer — content is blanked (#2087). */
  is_muted?: boolean;
  /**
   * Cosmetic companion pose attribution (#3294): when set, the feed renders this bonded
   * companion as the visible actor with an owner tell built from `persona.name` (already
   * resolved with the full per-viewer display/mask treatment) rather than a second identity
   * lookup. `null`/absent for a normal, non-companion pose. Authorship (block/mute/consent)
   * always stays on `persona`, the companion's owner — this field is never a second writer.
   */
  attributed_companion?: { id: number; name: string } | null;
}

/** The single featured (fully sealed) moment of a scene's highlight reel (#1241). */
export interface HighlightReelFeatured {
  interaction_id: number;
}

/** One sealed, ranked entry in the index below the featured moment (#1241). */
export interface HighlightReelEntry {
  interaction_id: number;
  rank: number;
}

/**
 * A scene's highlight reel (#1241): a sealed featured moment + a ranked index.
 * `featured` is null when the scene has no tagged moments and no reacted poses
 * (an empty reel — the section is hidden). The payload carries ids only; a pose
 * is revealed by fetching the interaction-detail endpoint on demand.
 */
export interface HighlightReel {
  featured: HighlightReelFeatured | null;
  index: HighlightReelEntry[];
}

/**
 * #3561 player opt-in - one stake's player-visible summary (mirrors
 * GMStoryRailStake, minus subject_kind/outcome). `reward_kinds` (#3566) names
 * the WIN branch's payout categories only (money/item/knowledge) - never an
 * amount, template, clue, or codex entry.
 */
export interface SceneStakeSummary {
  id: number;
  player_summary: string;
  severity: number;
  severity_label: string;
  reward_kinds: string[];
}

/**
 * GET /api/scenes/{id}/stakes-summary/ response (#3561): what the scene's
 * running beat wagers, for the party's opt-in prompt. A player never
 * receives the running beat id from any scene payload, so this resolves it
 * server-side; `declared_risk`/`effective_risk` are null when the scene runs
 * no beat (the backend builds that shape by hand, not through
 * StakesSummarySerializer, whose fields forbid null - see
 * world.scenes.views.SceneViewSet.stakes_summary). Branch contents
 * (StakeResolution rows) are never included.
 */
export interface SceneStakesSummary {
  declared_risk: string | null;
  effective_risk: string | null;
  is_ready: boolean;
  stakes: SceneStakeSummary[];
}

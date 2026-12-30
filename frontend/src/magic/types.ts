/**
 * Types for the magic module.
 *
 * Re-exports generated schemas for Thread, CharacterResonance,
 * PendingStageAdvanceOffer, Ritual, ThreadWeavingTeachingOffer, and related list types.
 * The soul-tether / Audere / Audere Majora respond + detail endpoints are now annotated
 * with `@extend_schema` (#920), so their request/response shapes are re-exported from the
 * generated schema too. The few remaining local types cover shapes with no 1:1 serializer
 * (e.g. TetherBond, ImbueRequest/Response, the alteration-resolve union, technique design).
 */

import type { components } from '@/generated/api';
import type { BodyRegion } from '@/inventory/types';

// ---------------------------------------------------------------------------
// Re-exports from generated schema
// ---------------------------------------------------------------------------

export type Thread = components['schemas']['Thread'];
/** One thread read alone: it also says what its next level costs. */
export type ThreadDetail = components['schemas']['ThreadDetail'];
export type PaginatedThreadList = components['schemas']['PaginatedThreadList'];
export type Ritual = components['schemas']['Ritual'];
export type ThreadWeavingTeachingOffer = components['schemas']['ThreadWeavingTeachingOffer'];
export type PaginatedTeachingOfferList =
  components['schemas']['PaginatedThreadWeavingTeachingOfferList'];

// TargetKind — re-export from generated enum
export type TargetKind = components['schemas']['ThreadTargetKindEnum'];
export type CharacterResonance = components['schemas']['CharacterResonance'];
export type CharacterGift = components['schemas']['CharacterGift'];
export type PendingStageAdvanceOffer = components['schemas']['PendingStageAdvanceOffer'];
export type PaginatedPendingStageAdvanceOfferList =
  components['schemas']['PaginatedPendingStageAdvanceOfferList'];

// ---------------------------------------------------------------------------
// Soul Tether respond/detail endpoints — generated via @extend_schema (#920)
//
// These endpoints use plain `serializers.Serializer` classes. With
// `@extend_schema` on each view, drf-spectacular now emits proper request and
// response components, so we re-export the generated shapes instead of
// hand-rolling them (which could drift from the backend serializers).
// ---------------------------------------------------------------------------

export type SoulTetherDetail = components['schemas']['SoulTetherDetail'];
// The character acting is the tab's own: the request never names it.
export type DissolveRequest = components['schemas']['DissolveRequest'];

export type SineatingDeclineRequest = components['schemas']['SineatingDeclineRequest'];

// RescueRequest maps to the generated SoulTetherRescueRequest component.
export type RescueRequest = components['schemas']['SoulTetherRescueRequest'];
export type RescueOutcome = components['schemas']['RescueOutcome'];

export type StageAdvanceRespondRequest = components['schemas']['StageAdvanceRespondRequest'];
export type StageAdvanceBonusResult = components['schemas']['StageAdvanceBonusResult'];

// ---------------------------------------------------------------------------
// Tether bond — returned by getMyTetherBonds / useMyTetherBonds
//
// Derived from the caller's CharacterRelationship sides where is_soul_tether=true.
// One entry per side; bonded_character_name is the face the side is with.
// ---------------------------------------------------------------------------

export interface TetherBond {
  relationship_id: number;
  bonded_character_name: string;
}

// ---------------------------------------------------------------------------
// Thread Hub Summary
//
// GET /api/magic/thread-hub-summary/ — schema now correct via @extend_schema.
// Re-export generated shapes.
// ---------------------------------------------------------------------------

export type ResonanceBalance = components['schemas']['_ResonanceBalance'];

/** One row of the resonance catalog (`GET /api/magic/resonances/`): every resonance, held or not. */
export type CatalogResonance = components['schemas']['Resonance'];
export type NearXPLockProspect = components['schemas']['_NearXPLockProspect'];
export type ThreadHubSummary = components['schemas']['ThreadHubSummary'];

// ---------------------------------------------------------------------------
// Weave Thread (POST /api/magic/threads/)
//
// WeaveThreadRequest maps to the generated ThreadRequest schema.
// PatchThreadRequest maps to PatchedThreadRequest.
// ---------------------------------------------------------------------------

export interface WeaveThreadRequest {
  resonance: number;
  target_kind: TargetKind;
  target_id: number;
  name?: string;
  description?: string;
  /**
   * RELATIONSHIP_TRACK only (#2159): the partner's `Persona` pk. Required by
   * the backend for that kind (`ThreadSerializer._resolve_partner_sheet`);
   * omitted for every other kind.
   */
  target_persona_id?: number;
}

export interface PatchThreadRequest {
  name?: string;
  description?: string;
}

// ---------------------------------------------------------------------------
// Cross XP-lock
//
// POST /api/magic/threads/{id}/cross_xp_lock/ — schema now correct via
// @extend_schema on the backend. Re-export generated shapes.
// ---------------------------------------------------------------------------

export type CrossXPLockRequest = components['schemas']['CrossXPLockRequest'];
export type CrossXPLockResponse = components['schemas']['CrossXPLockResponse'];

// ---------------------------------------------------------------------------
// Imbue Thread
//
// Imbuing is performed via POST /api/magic/rituals/perform/ with a
// service ritual whose service_function_path = spend_resonance_for_imbuing.
// ImbueRequest carries the kwargs; the caller must resolve ritual_id first.
// ---------------------------------------------------------------------------

export interface ImbueRequest {
  ritual_id: number;
  character_sheet_id: number;
  kwargs: {
    thread_id: number;
    amount: number;
    /** The held resonance that pays; omitted, the thread's leading resonance pays (#5123). */
    resonance_id?: number;
  };
}

export interface ImbueResponse {
  success: boolean;
  message?: string;
  /** Resonance units spent this imbue call. */
  resonance_spent?: number;
  /** Developed points accrued this call, the amount plus the bonus check's share (#4456). */
  developed_points_added?: number;
  /** The share of those points the bonus check added on top of one for one (#4456). */
  bonus_developed_points?: number;
  /** What the bonus check added, as a percentage of the amount (#4456). */
  bonus_percent?: number;
  /** Thread levels advanced this call (0 if blocked before levelling). */
  levels_gained?: number;
  /** New thread level after imbuing. */
  new_level?: number;
  /** New developed_points total after imbuing. */
  new_developed_points?: number;
  /**
   * Why the imbue was blocked (or "NONE" if it succeeded fully).
   * NONE | XP_LOCK | ANCHOR_CAP | LEVEL_CAP | INSUFFICIENT_BUCKET
   */
  blocked_by?: string;
  /** True when the thread's new level opened a perk the old level did not (#4458). */
  new_perks_open?: boolean;
}

// ---------------------------------------------------------------------------
// Thread perks (#4458)
//
// GET /api/magic/thread-perks/?thread=<id> answers one object (not paginated);
// GET .../held/?character_sheet=<id> answers one group per live thread; buy, refund
// and rename answer `{ detail, ...ids }` on success and `{ detail }` on a refusal.
// ---------------------------------------------------------------------------

export type ThreadPerkList = components['schemas']['ThreadPerkList'];
export type PerkPoints = components['schemas']['PerkPoints'];
export type PerkTag = components['schemas']['PerkTag'];
export type OwnedThreadPerk = components['schemas']['OwnedThreadPerk'];
export type AvailableThreadPerk = components['schemas']['AvailableThreadPerk'];
export type HeldThreadPerks = components['schemas']['HeldThreadPerks'];
export type BuyThreadPerkRequest = components['schemas']['ThreadPerkBuyRequest'];
export type RenameThreadPerkRequest = components['schemas']['ThreadPerkRenameRequest'];
export type PreviewThreadPerkRequest = components['schemas']['ThreadPerkPreviewRequest'];
export type PerkPreview = components['schemas']['PerkPreview'];
export type ShowThreadPerkRequest = components['schemas']['ThreadPerkShowRequest'];

// A resolved Mage Scar's spot on the body and sight text (#5403).
export type MageScar = components['schemas']['MageScar'];

/** Body of POST /api/magic/mage-scars/{id}/look/. A field left out is kept. */
export interface MageScarLookPayload {
  body_region?: BodyRegion | '';
  sight_text?: string;
}

/** The success body of buy, refund and rename (the endpoints answer a plain dict). */
export interface ThreadPerkResult {
  /** The action's line, for example "Bought Quicksilver Veins." */
  detail: string;
  holding_id: number;
  perk_id: number;
  thread_id: number;
  /** Buy only: the points the thread paid. */
  points_spent?: number;
  /** Refund only: the points that came back. */
  points_returned?: number;
}

// ---------------------------------------------------------------------------
// Pull Preview
//
// POST /api/magic/thread-pull-preview/ — schema now correct via @extend_schema.
// Re-export generated shapes.
// ---------------------------------------------------------------------------

export type PullPreviewRequest = Omit<
  components['schemas']['ThreadPullPreviewRequestRequest'],
  'exclude_gift' | 'scene_id' | 'character_sheet_id'
> & {
  /** The character the pull is for; `previewPull` sends it as `?character_sheet=`. */
  character_sheet_id: number;
  exclude_gift?: boolean;
  scene_id?: number | null;
};

/** One previewed effect in the preview response. */
export type PreviewedEffect = components['schemas']['ResolvedPullEffect'];

export type PullPreviewResponse = components['schemas']['ThreadPullPreviewResponse'];

/** One resonance's row on a thread: how much of it went in, and whether it leads (#5123). */
export type ThreadResonanceRow = components['schemas']['ThreadResonanceRow'];

/** One resonance that could pay for a pulled thread, with its cost, balance and perks (#5123). */
export type PayerOption = components['schemas']['PayerOption'];

/** One resonance a cast may be worked in, with its colour, kindling and cost cues (#5231). */
export type CastResonanceOption = components['schemas']['CastResonanceOption'];

/** The payer options for one pulled thread in a pull preview (#5123). */
export type ThreadPayerPreview = components['schemas']['ThreadPayerPreview'];

/** Burn numbers on a pull preview (#4736); null when the preview named no technique. */
export type BurnPreview = components['schemas']['BurnPreview'];

/** One resonance's row in the burn preview (#5347). */
export type BurnPartPreview = components['schemas']['BurnPartPreview'];

/** One resonance burned into a cast, and how many points of it (#5347). */
export type BurnPartRequest = components['schemas']['BurnPartRequestRequest'];

/** The safe amount of the Abyss and the surplus past it (#5347). */
export type SafeAmount = components['schemas']['SafeAmount'];

/** The cast's power line by line, with its total (#5347). */
export type CastPowerPreview = components['schemas']['CastPowerPreview'];

/** One line of the power preview (#5347). */
export type PowerPreviewLine = components['schemas']['PowerPreviewLine'];

// ---------------------------------------------------------------------------
// Teaching Offer accept
//
// POST /api/magic/teaching-offers/{id}/accept/ — schema now correct via
// @extend_schema on the backend. Re-export generated shapes.
// ---------------------------------------------------------------------------

export type AcceptTeachingOfferResponse = components['schemas']['AcceptTeachingOfferResponse'];

// ---------------------------------------------------------------------------
// Applicable Pulls
//
// POST /api/magic/applicable-pulls/ — schema is in generated types.
// Re-export generated shapes.
// ApplicablePullsRequestRequest (note: backend naming with "Request" suffix)
// is re-exported as ApplicablePullsRequest for the frontend convention.
// ---------------------------------------------------------------------------

/** Request body for POST /api/magic/applicable-pulls/ */
export type ApplicablePullsRequest = Omit<
  components['schemas']['ApplicablePullsRequestRequest'],
  'exclude_gift' | 'character_sheet_id'
> & {
  /** A social action's pull charges no Gift thread, so its picker leaves them out (#5363). */
  exclude_gift?: boolean;
};

/** One row in the applicable-pulls response: per-thread applicability status. */
export type ThreadApplicability = components['schemas']['ThreadApplicability'];

// ---------------------------------------------------------------------------
// Technique Builder — price/author request + cost breakdown response
//
// POST /api/magic/techniques/price/ and /api/magic/techniques/author/
// The generated schema uses TechniqueRequest for the request body and
// Technique for the response. The price endpoint returns a cost breakdown
// (a superset of Technique). We type the breakdown manually since the
// generated schema for these endpoints only shows Technique as response.
// ---------------------------------------------------------------------------

/** One dimension of the technique cost breakdown. */
export interface TechniqueCostLine {
  dimension: string;
  label: string;
  power_cost: number;
}

/** Full cost breakdown returned by the price endpoint and bundled into the author response. */
export interface TechniqueCostBreakdown {
  tier: number;
  budget: number;
  gross_cost: number;
  refund: number;
  total_cost: number;
  within_budget: boolean;
  lines: TechniqueCostLine[];
}

// ---------------------------------------------------------------------------
// Power Ledger — per-stage breakdown of a cast's power, plus final total.
//
// Returned (generated cleanly) as part of the cast result payload.
// ---------------------------------------------------------------------------

export type PowerLedger = components['schemas']['PowerLedger'];
export type PowerLedgerEntry = components['schemas']['PowerLedgerEntry'];

// ---------------------------------------------------------------------------
// Pending alterations (Mage Scars), #877
// ---------------------------------------------------------------------------

export type PendingAlteration = components['schemas']['PendingAlteration'];
export type PaginatedPendingAlterationList =
  components['schemas']['PaginatedPendingAlterationList'];
export type AlterationLibraryEntry = components['schemas']['LibraryEntry'];
export type AlterationResolveResponse = components['schemas']['AlterationResolutionResponse'];

/**
 * The resolve endpoint accepts two mutually exclusive payload shapes. The
 * generated AlterationResolutionRequest can't express this — its
 * default-valued magnitude fields are non-optional, which would force the
 * library pick to carry scratch-path fields. Local union instead; wire
 * contract: AlterationResolutionSerializer (src/world/magic/serializers.py).
 */
export interface AlterationLibraryPickPayload {
  library_template_id: number;
}

/**
 * Scratch-path payload for POST /api/magic/pending-alterations/{id}/resolve/.
 *
 * `parent_template_id` (lineage) is deliberately omitted — staff-only concept
 * with no player-facing flow; the wire schema accepts it but this surface never
 * sends it.
 */
export interface AlterationScratchPayload {
  name: string;
  player_description: string;
  observer_description: string;
  weakness_damage_type_id: number | null;
  weakness_magnitude: number;
  resonance_bonus_magnitude: number;
  social_reactivity_magnitude: number;
  is_visible_at_rest: boolean;
  /** Left out when the scar is not placed on the body yet. */
  body_region?: BodyRegion;
  sight_text?: string;
  /** What the room reads when the bearer arrives (#5422). Left out when blank. */
  entry_line?: string;
  /** What the bearer reads when she arrives. Needs `entry_line`. */
  own_entry_line?: string;
}

export type AlterationResolvePayload = AlterationLibraryPickPayload | AlterationScratchPayload;

// ---------------------------------------------------------------------------
// Entry-flourish offers, #1140
// ---------------------------------------------------------------------------

export type PendingEntryFlourishOffer = components['schemas']['PendingEntryFlourishOffer'];
export type PaginatedPendingEntryFlourishOfferList =
  components['schemas']['PaginatedPendingEntryFlourishOfferList'];

// Body for POST /api/magic/entry-flourish/respond/ + result.
// Generated via @extend_schema on EntryFlourishRespondView (#1140).
export type EntryFlourishRespondRequest = components['schemas']['EntryFlourishRespondRequest'];
export type EntryFlourishResult = components['schemas']['EntryFlourishResult'];

// ---------------------------------------------------------------------------
// The open chance to atone (#4733) and the rite of settling (#5124)
// ---------------------------------------------------------------------------

export type DriftConversionOffer = components['schemas']['DriftConversionOffer'];
export type DriftConversionCap = components['schemas']['DriftConversionCap'];
export type ThreadResonanceOptions = components['schemas']['ThreadResonanceOptions'];
export type ThreadResonanceOption = components['schemas']['ThreadResonanceOption'];
export type ConversionType = components['schemas']['ConversionTypeEnum'];
export type DriftQualifyingComponent = components['schemas']['DriftQualifyingComponent'];
export type PaginatedDriftConversionOfferList =
  components['schemas']['PaginatedDriftConversionOfferList'];

// GET and POST /api/magic/settling-rite/: what the rite would take, and its result.
export type SettlingRiteReading = components['schemas']['SettlingRiteReading'];
export type RiteReflection = components['schemas']['RiteReflection'];
export type RiteOffering = components['schemas']['RiteOffering'];
export type SettlingRitePerformRequest = Omit<
  components['schemas']['SettlingRitePerformRequest'],
  'character_sheet_id'
> & {
  /** The character performing; `performSettlingRite` sends it as `?character_sheet=`. */
  character_sheet_id: number;
};
export type SettlingRiteResult = components['schemas']['SettlingRiteResult'];

// ---------------------------------------------------------------------------
// Audere offers, #873
// ---------------------------------------------------------------------------

export type PendingAudereOffer = components['schemas']['PendingAudereOffer'];
export type PaginatedPendingAudereOfferList =
  components['schemas']['PaginatedPendingAudereOfferList'];

// Body for POST /api/magic/audere/respond/ (accept=false declines) + result.
// Generated via @extend_schema on AudereRespondView (#920).
export type AudereRespondRequest = components['schemas']['AudereRespondRequest'];
export type AudereOfferResult = components['schemas']['AudereOfferResult'];

// ---------------------------------------------------------------------------
// Audere Majora (Crossing offer), #543 — generated shapes (#920)
//
// The PendingAudereMajoraOfferViewSet is auto-detected by drf-spectacular;
// `eligible_paths` is now typed via @extend_schema_field on the serializer's
// get_eligible_paths, so the whole offer (and its paginated list) re-export
// cleanly. The respond endpoint is annotated via @extend_schema.
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Audere ultimate reveal + choice, #4098 — generated shapes.
//
// GET /api/magic/audere/ultimates/ and
// POST /api/magic/audere/ultimates/choose/ are `@extend_schema`-annotated
// (src/world/magic/views.py), so the generated schema types them cleanly.
// Re-exported rather than hand-rolled, single source of truth.
// ---------------------------------------------------------------------------

export type AudereUltimateState = components['schemas']['AudereUltimateState'];
export type UltimateReveal = components['schemas']['UltimateReveal'];
export type UltimateRevealGroup = components['schemas']['UltimateRevealGroup'];
export type UltimateRevealCard = components['schemas']['UltimateRevealCard'];
export type ReadiedUltimate = components['schemas']['ReadiedUltimate'];
export type ChooseUltimateRequest = Omit<
  components['schemas']['ChooseUltimateRequest'],
  'character_sheet_id'
>;

export type EligiblePath = components['schemas']['EligiblePath'];
export type PendingAudereMajoraOffer = components['schemas']['PendingAudereMajoraOffer'];
export type PaginatedPendingAudereMajoraOfferList =
  components['schemas']['PaginatedPendingAudereMajoraOfferList'];

export type AudereMajoraRespondRequest = components['schemas']['AudereMajoraRespondRequest'];
export type AudereMajoraCrossingResult = components['schemas']['AudereMajoraCrossingResult'];

export type PathOptions = components['schemas']['PathOptions'];
export type PathListItem = components['schemas']['PathList'];

/** A declared path intent as returned by GET /api/progression/path-intent/. */
export interface PathIntentDetail {
  id: number;
  intended_path: EligiblePath & Record<string, unknown>;
  declared_at: string;
}

/** Response shape for GET /api/progression/path-intent/. */
export interface PathIntentResponse {
  intent: PathIntentDetail | null;
}

/**
 * tier_caps is a SerializerMethodField, so the generated schema leaves it as
 * `{ [key: string]: unknown }`. Shape source of truth:
 * ALTERATION_TIER_CAPS in src/world/magic/constants.py.
 */
export interface AlterationTierCaps {
  social_cap: number;
  weakness_cap: number;
  resonance_cap: number;
  visibility_required: boolean;
}

export function getTierCaps(pending: PendingAlteration): AlterationTierCaps {
  return pending.tier_caps as unknown as AlterationTierCaps;
}

/** Mirrors MIN_ALTERATION_DESCRIPTION_LENGTH in src/world/magic/constants.py. */
export const MIN_ALTERATION_DESCRIPTION_LENGTH = 40;

// ---------------------------------------------------------------------------
// Motif style bindings, #2030
//
// GET /api/magic/motif-styles/, POST .../bind/, POST .../unbind/ are plain
// viewsets with hand-built Response bodies (no @extend_schema yet), so the
// generated schema records them as "No response body" — these are local,
// hand-rolled to mirror MotifStyleViewSet / ListMotifStylesAction's `data`
// dict (src/actions/definitions/motif_style.py). The Style catalog
// (`GET /api/items/styles/`) IS a generated ReadOnlyModelViewSet, so its
// types are re-exported from the schema instead.
// ---------------------------------------------------------------------------

export type StyleCatalogEntry = components['schemas']['Style'];
export type PaginatedStyleList = components['schemas']['PaginatedStyleList'];

/** One bound style row, as returned inside GET /api/magic/motif-styles/'s `bindings` array. */
export interface MotifStyleBinding {
  style_id: number;
  style_name: string;
  /** Display string, e.g. "Bold" — Style.get_audacity_display(). */
  audacity: string;
  resonance_id: number;
  resonance_name: string;
}

/** One facet tied to a resonance, inside GET /api/magic/motif-styles/'s `facet_bindings` (#5021). */
export interface MotifFacetBinding {
  facet_id: number;
  facet_name: string;
  resonance_id: number;
  resonance_name: string;
}

/** Response for GET /api/magic/motif-styles/. */
export interface MotifStyleBindingsResponse {
  bindings: MotifStyleBinding[];
  facet_bindings: MotifFacetBinding[];
}

/** Request body for POST /api/magic/motif-styles/bind-facet/ and .../unbind-facet/ (#5021). */
export interface MotifFacetRequest {
  facet_id: number;
  resonance_id: number;
}

/** Request body for POST /api/magic/motif-styles/bind/. */
export interface BindMotifStyleRequest {
  style_id: number;
  resonance_id: number;
}

/** Request body for POST /api/magic/motif-styles/unbind/. */
export interface UnbindMotifStyleRequest {
  style_id: number;
}

// ---------------------------------------------------------------------------
// Glimpse aura action mutations, #2427
//
// CharacterAuraViewSet's set-glimpse-tags/set-glimpse-prose/link-glimpse-
// distinction/unlink-glimpse-distinction actions are now `@extend_schema`-annotated
// (src/world/magic/views.py) against their real input serializers
// (GlimpseSetTagsSerializer / GlimpseSetProseSerializer /
// GlimpseDistinctionLinkSerializer), so the generated schema types these bodies
// correctly — aliased here rather than hand-rolled, single source of truth.
// ---------------------------------------------------------------------------

/** Request body for POST /api/magic/character-auras/{id}/set-glimpse-tags/. */
export type SetGlimpseTagsRequest = components['schemas']['GlimpseSetTagsRequest'];

/** Request body for POST /api/magic/character-auras/{id}/set-glimpse-prose/. */
export type SetGlimpseProseRequest = components['schemas']['GlimpseSetProseRequest'];

/**
 * Request body for POST /api/magic/character-auras/{id}/link-glimpse-distinction/
 * and .../unlink-glimpse-distinction/.
 *
 * NOTE the semantic difference from CG: this id is a **CharacterDistinction**
 * row pk (the character's own distinction instance), not a catalog
 * `Distinction` id. CG links a distinction to the Glimpse through the offer
 * that produced the pick instead (#3675: the pick's `offer_ids` names the
 * Glimpse tag offer it came from, not a separate linked-ids list) - only this
 * post-CG sheet dialog links *existing* distinctions by id. Never mix the two
 * id spaces.
 */
export type GlimpseDistinctionLinkRequest = components['schemas']['GlimpseDistinctionLinkRequest'];

/** Request body for POST /api/magic/techniques/price/ and /api/magic/techniques/author/. */
export interface TechniqueDesignRequest {
  name: string;
  description: string;
  gift_id: number;
  effect_type_id: number;
  action_category: string;
  tier: number;
  intensity: number;
  control: number;
  anima_cost: number;
  consequence_pool_id?: number | null;
  restriction_ids?: number[];
  capability_grants?: {
    capability_id: number;
    base_value?: number;
    intensity_multiplier?: number;
  }[];
  damage_profiles?: {
    damage_type_id: number | null;
    damage_size: number;
  }[];
  applied_conditions?: {
    condition_id: number;
    base_severity?: number;
    base_duration_rounds?: number | null;
  }[];
  removed_conditions?: {
    condition_id: number;
    target_kind: 'self' | 'ally' | 'enemy';
    minimum_success_level?: number;
    remove_all_stacks?: boolean;
  }[];
  character_id?: number;
}

// ---------------------------------------------------------------------------
// Technique effect summary — the ONE shared shape every technique surface
// embeds (#2898). Backend: `TechniqueEffectSummarySerializer`
// (src/world/magic/serializers.py), serializing `Technique.cached_effect_summary`.
// Declared once here, hand-rolled rather than re-exported per-endpoint from the
// generated schema, so CG's `CGTechniqueOption`, the in-scene cast list's
// `CastableTechnique`, the character sheet's `CharacterSheetTechnique`, and this
// module's own `Technique` all embed the identical shape instead of four
// independently-drifting copies (the bug #2898 exists to fix).
// ---------------------------------------------------------------------------

/** One condition a technique applies or strips. */
export interface TechniqueConditionEffect {
  name: string;
  description: string;
  target_kind: string;
  minimum_success_level: number;
  stack_count: number;
}

/** One damage profile a technique resolves. */
export interface TechniqueDamageEffect {
  /** null = untyped damage. */
  damage_type: string | null;
  damage_size_label: string;
  uses_equipped_weapon: boolean;
  minimum_success_level: number;
}

/**
 * One Capability a cast of the technique gives (ADR-5503).
 *
 * What one cast can do; knowing the technique gives none of it. The server's
 * `summary` line names it ("Grants: Flight.").
 */
export interface TechniqueCapabilityEffect {
  name: string;
  description: string;
  base_value: number;
}

/** One treatment a technique performs on cast (#3682). */
export interface TechniqueTreatmentEffect {
  name: string;
  description: string;
  /** Name of the condition the treatment relieves. */
  treats: string;
  /** "self" | "ally" | "enemy" */
  target_kind: string;
  minimum_success_level: number;
}

/**
 * What a technique does. `summary` is the plain-words line authored
 * server-side (identical over telnet) — render it verbatim, never re-derive
 * or re-word it client-side. `is_underspecified` is true when nothing is
 * authored yet (86 of 272 techniques, at time of writing) — render a muted
 * "not yet catalogued" state, never blank space.
 */
export interface TechniqueEffectSummary {
  /** "self" | "ally" | "enemy" */
  relationship: string;
  hostile: boolean;
  /** "self" | "single" | "area" | "filtered_group" */
  target_type: string;
  /** "same" | "adjacent" | "any" | "reach_n" */
  reach: string;
  reach_hops: number;
  /** "physical" | "social" | "mental" */
  arena: string;
  anima_cost: number;
  applies: TechniqueConditionEffect[];
  removes: TechniqueConditionEffect[];
  damage: TechniqueDamageEffect[];
  treatments: TechniqueTreatmentEffect[];
  grants: TechniqueCapabilityEffect[];
  summary: string;
  is_underspecified: boolean;
}

// ---------------------------------------------------------------------------
// Per-caster technique forms (#2901). A variant does NOT replace a technique;
// it makes an alternate version available, so this is a list rather than one
// resolved answer. Declared beside `TechniqueEffectSummary` for the same
// reason it was: the character sheet and the in-scene cast list both embed it,
// and two hand-rolled copies would drift.
// ---------------------------------------------------------------------------

/**
 * One form of a technique a caster can work. `resonance_name` doubles as the
 * token a player passes to `cast <tech> variant=<resonance>`; the base form
 * (`variant_id === null`) is reached with `cast <tech> base`.
 *
 * Exactly one entry in a list carries `is_default` — the form a bare
 * `cast <tech>` works right now. `is_locked` entries are shown as a goal on
 * the character sheet and omitted from the in-scene cast list.
 */
export interface TechniqueForm {
  /** null = the base form. */
  variant_id: number | null;
  name: string;
  /** null = the base form, which is resonance-agnostic. */
  resonance_id: number | null;
  /** "" for the base form. */
  resonance_name: string;
  intensity: number;
  control: number;
  is_default: boolean;
  is_locked: boolean;
  /** 0 for the base form. */
  unlock_thread_level: number;
  thread_level: number;
  /**
   * True when this form applies because it was bought early (#4099) — the
   * caster's hold reached it before their thread did. False for the base
   * form and for any naturally-unlocked form.
   */
  is_early: boolean;
  effect_summary: TechniqueEffectSummary;
}

/**
 * One active thread perk held on a technique's thread (#4458). Additive, never
 * a sibling form (ADR-0072), so render it beside the form list rather than as
 * another row in it. The staff name and description always travel with the
 * player's own; a blank custom field means the player wrote nothing.
 */
export interface TechniquePerk {
  name: string;
  description: string;
  custom_name: string;
  custom_description: string;
  intensity_delta: number;
}

/** One item a price consumes on every cast that pays it (#4099). */
export interface TechniquePriceComponent {
  /** The authored item template name. */
  name: string;
  quantity: number;
}

/** The price the owner pays to cast a technique, authored text only (#4099). */
export interface TechniquePrice {
  name: string;
  description: string;
  power_bonus: number;
  /** Items consumed on each cast that pays the price; empty when none. */
  consumes: TechniquePriceComponent[];
  /** The authored name of the condition each paid cast inflicts, or null. */
  inflicts: string | null;
}

/** The next perk a technique's thread will reach (#4099, #4458). */
export interface TechniqueNextPerk {
  name: string;
  min_level: number;
  thread_level: number;
}

// ---------------------------------------------------------------------------
// Technique progress meters, #2739
//
// GET /api/magic/technique-progress/, POST .../{technique_id}/train/ are a
// plain ViewSet (no @extend_schema yet), so the generated schema records
// "No response body" for both — these are local, hand-rolled to mirror
// TechniqueProgressSerializer / TrainTechniqueAction.execute's `data` dict
// (src/world/magic/serializers.py, src/actions/definitions/technique_training.py).
// ---------------------------------------------------------------------------

/** One row from GET /api/magic/technique-progress/ — a learner's in-progress training meter. */
export interface TechniqueProgressMeter {
  id: number;
  technique_id: number;
  technique_name: string;
  points_accumulated: number;
  total_required: number;
  /** Anonymity-respecting display name (RosterTenure.display_name), or null for self-study. */
  teacher_name: string | null;
  /** False for a meter a player teacher or an Academy trainer opened (no self-study penalty). */
  is_self_study: boolean;
  /** TechniqueProgress.get_source_display() — e.g. "Teaching Offer" / "Academy Training". */
  source_label: string;
  /** Remaining weekly training points for this technique, or null when unavailable. */
  weekly_remaining: number | null;
}

/** Request body for POST /api/magic/technique-progress/{technique_id}/train/. */
export interface TrainTechniqueRequest {
  ap_to_invest?: number;
}

/** Response for a successful training session — TrainTechniqueAction's result.data. */
export interface TrainTechniqueResult {
  technique_id: number;
  outcome_name: string;
  points_before: number;
  points_after: number;
  total_required: number;
  technique_acquired: boolean;
  self_study: boolean;
}

// ---------------------------------------------------------------------------
// Technique picker (#4341): what a manifesting technique brings into a fight.
// ---------------------------------------------------------------------------

/** One manifesting technique the character knows, its options and the current pick. */
export type ManifestChoice = components['schemas']['ManifestChoice'];
/** One option: label, whether its bond holds, and why not when it does not. */
export type ManifestOptionChoice = components['schemas']['ManifestOptionChoice'];

// ---------------------------------------------------------------------------
// Your resonances (#5124): what is kindled, how strongly and why.
// ---------------------------------------------------------------------------

/** One resonance the character holds: kindled or not, the strength word, the reasons. */
export type KindledResonance = components['schemas']['KindledResonance'];

/**
 * A pull the character feels from the corruption they carry (#5177): "Intrusive Thoughts" while it
 * only stirs, "Compulsion" once it costs them rolls (`is_compulsion`, `present` while something
 * it cares about is in the scene).
 */
export type Impulse = components['schemas']['PaginatedKindledResonanceList']['impulses'][number];

/** What the kindled-resonances endpoint answers: the resonances, and the impulses beside them. */
export interface KindledReading {
  results: KindledResonance[];
  impulses: Impulse[];
}

// ---------------------------------------------------------------------------
// Recorded acts (#5327): what a pose or a journal entry points at to mark a resonance.
// ---------------------------------------------------------------------------

/** A resonance the situation suggested for an act, with the reason in player words. */
export type RecordedActSuggestion = components['schemas']['RecordedActSuggestion'];

/** One act her character took and has not marked yet, newest first (the endpoint orders them). */
export type RecordedAct = components['schemas']['RecordedAct'];

// ---------------------------------------------------------------------------
// Feeling (#5614): the words of the "Feeling" row on a pose.
// ---------------------------------------------------------------------------

/**
 * One word of the Feeling row: what one level costs her, the resonances it kindles, the depth she
 * carries and the cap. A plain word has a blank `fatigue_category` and a `level_cost` and `cap` of 0.
 */
export type MoodChoice = components['schemas']['MoodChoice'];

// ---------------------------------------------------------------------------
// Reflections (#5124): the "Reflecting on" row on a pose or a journal entry.
// ---------------------------------------------------------------------------

/** One thing a pose or entry can reflect on: a kindled deed, or the unsettling resonance. */
export type ReflectionOption = components['schemas']['ReflectionOption'];

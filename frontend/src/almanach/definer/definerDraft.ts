/**
 * Definer Almanach browser draft (#3983 Plan B Task 4) — the definer's whole
 * house-claim journey (Seat, House, Family, Land, Estate) kept in
 * localStorage as the player fills it in across the definer chapters (Tasks
 * 5-6 build the House/Family/Land/Estate forms on top of this state; this
 * shell just needs somewhere durable to put the picks). Mirrors
 * `world-builder/document/useDraft.ts`'s localStorage discipline: every
 * read/write is try/catch wrapped, so private browsing, a storage quota, or
 * disabled storage degrade to "nothing remembered," never a crash — the
 * page must still render.
 */
import { useEffect, useRef, useState } from 'react';

import type {
  ClaimObservanceDraft,
  HouseClaimPayload,
  HouseTemplateOption,
} from '@/character-creation/api';
import type { ClaimKinRelation } from '@/character-creation/types';

export interface DefinerKin {
  key: string;
  name: string;
  relation: ClaimKinRelation;
  gender_id: number | null;
  age: number | null;
  is_deceased: boolean;
  born_into_id: number | null;
  born_into_name: string;
  is_household: boolean;
}

export interface DefinerLand {
  title_id: number;
  land_name: string;
  description: string;
  hall_name: string;
  land_shape_names: string[];
}

export interface DefinerDraft {
  realm_id: number | null;
  title_id: number | null;
  template_id: number | null;
  house_name: string;
  words: string;
  colors: string;
  sigil_description: string;
  backstory: string;
  facet_picks: Record<number, number[]>;
  principles: Record<string, number>;
  founder_relation: ClaimKinRelation;
  founder_is_heir: boolean;
  kin: DefinerKin[];
  lands: Record<number, DefinerLand>;
  estate_name: string;
  estate_description: string;
  /** The house's days of remembrance (#4206), written on the House chapter. */
  observances: ClaimObservanceDraft[];
}

function emptyDraft(): DefinerDraft {
  return {
    realm_id: null,
    title_id: null,
    template_id: null,
    house_name: '',
    words: '',
    colors: '',
    sigil_description: '',
    backstory: '',
    facet_picks: {},
    principles: {},
    founder_relation: 'head',
    founder_is_heir: true,
    kin: [],
    lands: {},
    estate_name: '',
    estate_description: '',
    observances: [],
  };
}

// The key keeps its old `founder` spelling on purpose: renaming it would orphan every
// in-progress browser draft a player has saved (ADR-0314).
function draftKey(draftId: number): string {
  return `almanach-founder-${draftId}`;
}

function readDefinerDraft(draftId: number): DefinerDraft {
  try {
    const raw = window.localStorage.getItem(draftKey(draftId));
    if (!raw) return emptyDraft();
    return { ...emptyDraft(), ...(JSON.parse(raw) as Partial<DefinerDraft>) };
  } catch {
    return emptyDraft();
  }
}

function writeDefinerDraft(draftId: number, draft: DefinerDraft): void {
  try {
    window.localStorage.setItem(draftKey(draftId), JSON.stringify(draft));
  } catch {
    // Storage unavailable — the draft is a convenience, never a requirement.
  }
}

function removeDefinerDraft(draftId: number): void {
  try {
    window.localStorage.removeItem(draftKey(draftId));
  } catch {
    // Storage unavailable — nothing to clean up.
  }
}

let kinSeq = 0;
/** A stable per-row key for a freshly added kin entry — not sent to the
 * server (`toClaimPayload` drops it), just a React list key / edit handle. */
function nextKinKey(): string {
  kinSeq += 1;
  return `kin-${Date.now()}-${kinSeq}`;
}

export interface UseDefinerDraftResult {
  draft: DefinerDraft;
  set: <K extends keyof DefinerDraft>(k: K, v: DefinerDraft[K]) => void;
  addKin: (k: Omit<DefinerKin, 'key'>) => void;
  updateKin: (key: string, patch: Partial<DefinerKin>) => void;
  removeKin: (key: string) => void;
  setLand: (titleId: number, patch: Partial<DefinerLand>) => void;
  reset: () => void;
}

/** `remoteValue`-free version of `useDraft` (`world-builder/document/
 * useDraft.ts`) — there's no server value to fall back to; a fresh draft
 * starts empty and is built up entirely client-side until the review step
 * (Task 6) submits it. */
export function useDefinerDraft(draftId: number): UseDefinerDraftResult {
  const [draft, setDraftState] = useState<DefinerDraft>(() => readDefinerDraft(draftId));
  // The latest draft, independent of React's render cycle: two mutators
  // called back to back in one handler (a claim writes title, realm and
  // template together) must each build on the other's result, not on the
  // `draft` value captured when the handler started.
  const latest = useRef<DefinerDraft>(draft);

  useEffect(() => {
    const fresh = readDefinerDraft(draftId);
    latest.current = fresh;
    setDraftState(fresh);
    // Only re-sync when the draft identity changes.
  }, [draftId]);

  const persist = (build: (current: DefinerDraft) => DefinerDraft) => {
    const next = build(latest.current);
    latest.current = next;
    setDraftState(next);
    writeDefinerDraft(draftId, next);
  };

  const set = <K extends keyof DefinerDraft>(k: K, v: DefinerDraft[K]) => {
    persist((current) => ({ ...current, [k]: v }));
  };

  const addKin = (k: Omit<DefinerKin, 'key'>) => {
    persist((current) => ({ ...current, kin: [...current.kin, { ...k, key: nextKinKey() }] }));
  };

  const updateKin = (key: string, patch: Partial<DefinerKin>) => {
    persist((current) => ({
      ...current,
      kin: current.kin.map((kin) => (kin.key === key ? { ...kin, ...patch } : kin)),
    }));
  };

  const removeKin = (key: string) => {
    persist((current) => ({ ...current, kin: current.kin.filter((kin) => kin.key !== key) }));
  };

  const setLand = (titleId: number, patch: Partial<DefinerLand>) => {
    persist((current) => {
      const existing: DefinerLand = current.lands[titleId] ?? {
        title_id: titleId,
        land_name: '',
        description: '',
        hall_name: '',
        land_shape_names: [],
      };
      return { ...current, lands: { ...current.lands, [titleId]: { ...existing, ...patch } } };
    });
  };

  const reset = () => {
    removeDefinerDraft(draftId);
    const empty = emptyDraft();
    latest.current = empty;
    setDraftState(empty);
  };

  return { draft, set, addKin, updateKin, removeKin, setLand, reset };
}

type PrincipleAxis = 'mercy' | 'method' | 'status' | 'change' | 'allegiance' | 'power';

/**
 * The definer's whole draft as the nested claim-submission payload (Plan B
 * Task 3's `POST /api/character-creation/drafts/{id}/house-claim/` body,
 * Task 6's review step calls this). `DefinerKin` carries no `basis` field
 * yet — Task 4's shell has no UI for a household position's basis text —
 * so every kin row submits `basis: ''` until a later task adds one.
 *
 * The draft may hold answers to another seat's charter: a pick for a question this one does
 * not ask stays out, and a principle goes up as the slider shows it, inside this charter's
 * range (#5773).
 */
export function toClaimPayload(d: DefinerDraft, template: HouseTemplateOption): HouseClaimPayload {
  const patronQuestion = template.charter_questions.find((question) => question.sets_patron);
  const principle = (axis: PrincipleAxis) =>
    Math.min(
      template[`${axis}_max`] ?? 5,
      Math.max(template[`${axis}_min`] ?? -5, d.principles[axis] ?? 0)
    );
  return {
    title: d.title_id ?? 0,
    template: template.id,
    house_name: d.house_name,
    backstory: d.backstory,
    words: d.words,
    colors: d.colors,
    sigil_description: d.sigil_description,
    // The patron question is answered with a god (#5110): its pick goes up as
    // `patron_being_id`, never among the option picks.
    facets: Object.entries(d.facet_picks)
      .filter(([definitionId]) =>
        template.charter_questions.some(
          (question) => question.id === Number(definitionId) && !question.sets_patron
        )
      )
      .map(([definitionId, options]) => ({
        definition: Number(definitionId),
        options,
      })),
    patron_being_id: patronQuestion ? (d.facet_picks[patronQuestion.id]?.[0] ?? null) : null,
    mercy: principle('mercy'),
    method: principle('method'),
    status: principle('status'),
    change: principle('change'),
    allegiance: principle('allegiance'),
    power: principle('power'),
    founder_relation: d.founder_relation,
    founder_is_heir: d.founder_is_heir,
    kin: d.kin.map((kin) => ({
      name: kin.name,
      relation: kin.relation,
      gender: kin.gender_id,
      age: kin.age,
      is_deceased: kin.is_deceased,
      born_into: kin.born_into_id,
      basis: '',
      is_household: kin.is_household,
    })),
    lands: Object.values(d.lands).map((land) => ({
      title: land.title_id,
      land_name: land.land_name,
      description: land.description,
      hall_name: land.hall_name,
      land_shapes: land.land_shape_names,
    })),
    estate: { name: d.estate_name, description: d.estate_description },
    observances: d.observances.map((row) => ({
      ic_month: row.ic_month,
      ic_day: row.ic_day,
      name: row.name,
      lore: row.lore,
    })),
  };
}

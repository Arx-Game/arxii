/**
 * Resonance burn helpers for the Strain area (#4736, #5347). A burn is a list of parts, one
 * per resonance she holds; the preview ceiling is shared by all of them.
 */

import { shareInWords } from './aura';
import type {
  BurnPartPreview,
  BurnPartRequest,
  BurnPreview,
  CastPowerPreview,
  CharacterResonance,
  PayerOption,
  PreviewedEffect,
  SafeAmount,
  Thread,
} from './types';

/** Points chosen to burn, by resonance id. A resonance left out burns nothing. */
export type BurnPoints = Record<number, number>;

/** A resonance she holds with something in balance, as the burn rows name it. */
export interface HeldResonance {
  id: number;
  name: string;
  affinityName: string;
  balance: number;
}

/** The burn state a Strain area renders: the preview, its safe amount and power, and the picks. */
export interface StrainBurn {
  /** Burn numbers from the pull preview; null hides the rows. */
  preview: BurnPreview | null;
  /** The safe amount of the Abyss and the surplus past it; null without a technique. */
  safe: SafeAmount | null;
  /** The cast's power line by line; null without a technique. */
  power: CastPowerPreview | null;
  /** The resonances she holds, for the rows' names and affinities. */
  held: HeldResonance[];
  points: BurnPoints;
  onChange: (resonanceId: number, points: number) => void;
  /** Tier of the pull, for the ceiling line when the preview names no intensity tier. */
  tier?: number;
  /**
   * Resonances whose part a Compulsion set (#5347). The preview does not carry this, so the
   * caller that knows it (a stored burn part's `forced`) passes the ids; each shows the
   * "Set by the Abyss" chip and cannot be edited.
   */
  forcedResonanceIds?: number[];
}

/** The part of a thread the pull helpers read: its leading resonance and its rows. */
export interface PulledThread {
  id?: number;
  resonance: number;
  resonance_name: string;
  resonances?: { resonance_id: number; resonance_name: string }[];
}

/** The resonance paying for ``thread``: the player's pick, else its leading resonance (#5123). */
export function payerFor(
  thread: { id?: number; resonance: number },
  payers: Record<number, number>
): number {
  return (thread.id === undefined ? undefined : payers[thread.id]) ?? thread.resonance;
}

function payerName(
  thread: PulledThread,
  payerId: number,
  nameOf?: (id: number) => string | undefined
): string {
  if (payerId === thread.resonance) return thread.resonance_name;
  const row = (thread.resonances ?? []).find((r) => r.resonance_id === payerId);
  return row?.resonance_name ?? nameOf?.(payerId) ?? `Resonance #${payerId}`;
}

/**
 * The distinct resonances paying for the pulled threads, in thread order (#5066). With a
 * ``payers`` map (thread id to resonance id, #5123) a thread is paid by its pick; a thread
 * left out is paid by its leading resonance. ``nameOf`` names a payer that is not one of
 * the thread's own rows.
 */
export function pulledResonances(
  threads: PulledThread[],
  payers: Record<number, number> = {},
  nameOf?: (id: number) => string | undefined
): { id: number; name: string }[] {
  const seen = new Map<number, string>();
  for (const thread of threads) {
    const payerId = payerFor(thread, payers);
    if (!seen.has(payerId)) seen.set(payerId, payerName(thread, payerId, nameOf));
  }
  return [...seen].map(([id, name]) => ({ id, name }));
}

/**
 * A thread's resonance mix in words, never numbers: "mostly Fury, some Domination". A
 * thread with one resonance names it alone. The words come from `shareInWords`, the same
 * thresholds the aura reads: the leader is "mostly" once it is most of the thread, another
 * resonance is "some", or "a little" when it is a trace.
 */
export function threadMixInWords(
  rows: { resonance_name: string; amount: number; leads: boolean }[]
): string {
  const held = rows.filter((row) => row.amount > 0 || row.leads);
  if (held.length === 0) return '';
  if (held.length === 1) return held[0].resonance_name;
  const total = held.reduce((sum, row) => sum + row.amount, 0);
  const ordered = [...held].sort(
    (a, b) => Number(b.leads) - Number(a.leads) || b.amount - a.amount
  );
  return ordered
    .map((row, index) => {
      const words = shareInWords(row.amount, total);
      if (index === 0) {
        return words === 'most' || words === 'nearly all'
          ? `mostly ${row.resonance_name}`
          : row.resonance_name;
      }
      return `${words === 'a trace' ? 'a little' : 'some'} ${row.resonance_name}`;
    })
    .join(', ');
}

/**
 * Whether the player picks who pays a pulled thread: when it holds several resonances, or
 * when its own resonance cannot pay the cost (any held resonance may pay, so the player
 * must be able to name another). A thread of one resonance that can pay itself shows no
 * choice.
 */
export function showsPayerChoice(
  thread: { resonance: number; resonances?: unknown[] },
  options: { resonance_id: number; affordable: boolean }[]
): boolean {
  if ((thread.resonances ?? []).length > 1) return true;
  const own = options.find((o) => o.resonance_id === thread.resonance);
  return own !== undefined && !own.affordable;
}

/**
 * The payer a thread starts on: its leading resonance, or the first one that can pay when
 * the leader cannot. With no payer able to afford it, the leader, so the shortfall shows
 * on the leading resonance's own row.
 */
export function defaultPayerId(
  thread: { resonance: number },
  options: { resonance_id: number; affordable: boolean }[]
): number {
  const own = options.find((o) => o.resonance_id === thread.resonance);
  if (own === undefined || own.affordable) return thread.resonance;
  return options.find((o) => o.affordable)?.resonance_id ?? thread.resonance;
}

/** The resonances she holds with something in balance, in the order given. */
export function heldResonances(rows: CharacterResonance[]): HeldResonance[] {
  return rows
    .filter((row) => (row.balance ?? 0) > 0)
    .map((row) => ({
      id: row.resonance,
      name: row.resonance_name,
      affinityName: row.resonance_detail.affinity_name,
      balance: row.balance ?? 0,
    }));
}

/** The parts a preview asks about: one per held resonance, with the points chosen (or 0). */
export function burnPartRequests(held: HeldResonance[], points: BurnPoints): BurnPartRequest[] {
  return held.map((r) => ({ resonance_id: r.id, points: Math.max(points[r.id] ?? 0, 0) }));
}

/** One burn row: a resonance she can still burn after the pull is paid, with its preview part. */
export interface BurnRow {
  id: number;
  name: string;
  affinityName: string;
  part: BurnPartPreview;
}

/** The rows to show: a part with something left in balance after the pull is paid. */
export function burnRows(preview: BurnPreview | null, held: HeldResonance[]): BurnRow[] {
  if (!preview || !preview.available) return [];
  return preview.parts
    .filter((part) => part.balance > 0)
    .map((part) => {
      const known = held.find((r) => r.id === part.resonance_id);
      return {
        id: part.resonance_id,
        name: known?.name ?? part.resonance_name,
        affinityName: known?.affinityName ?? '',
        part,
      };
    });
}

/** The most one resonance may be set to: its balance, and what the shared ceiling leaves. */
export function rowMaximum(preview: BurnPreview, points: BurnPoints, resonanceId: number): number {
  const part = preview.parts.find((p) => p.resonance_id === resonanceId);
  if (!part) return 0;
  const others = preview.parts
    .filter((p) => p.resonance_id !== resonanceId)
    .reduce((sum, p) => sum + Math.min(points[p.resonance_id] ?? 0, p.balance), 0);
  return Math.max(Math.min(part.balance, preview.ceiling - others), 0);
}

/**
 * The burn that will be sent: each chosen part held to its balance, and the whole held to
 * the one ceiling, in preview order. Parts with nothing chosen are left out.
 */
export function effectiveBurn(preview: BurnPreview | null, points: BurnPoints): BurnPartRequest[] {
  if (!preview || !preview.available) return [];
  let room = preview.ceiling;
  const sent: BurnPartRequest[] = [];
  for (const part of preview.parts) {
    const take = Math.max(Math.min(points[part.resonance_id] ?? 0, part.balance, room), 0);
    if (take > 0) sent.push({ resonance_id: part.resonance_id, points: take });
    room -= take;
  }
  return sent;
}

/** The points a burn comes to across its parts. */
export function burnTotal(burn: BurnPartRequest[]): number {
  return burn.reduce((sum, part) => sum + part.points, 0);
}

// ---------------------------------------------------------------------------
// Perk rows (#5123): how a payer's effects read on a pulled thread
// ---------------------------------------------------------------------------

const EFFECT_LABELS: Record<string, string> = {
  FLAT_BONUS: 'Bonus to this cast',
  INTENSITY_BUMP: 'Intensity',
  VITAL_BONUS: 'Bonus to a vital',
  CAPABILITY_GRANT: 'Grants a capability',
  RESISTANCE: 'Resistance',
  NARRATIVE_ONLY: 'Flavor',
};

export function perkWords(raw: string): string {
  const spaced = raw.replace(/_/g, ' ').toLowerCase();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/**
 * The label a perk row carries: what it does, in play words. A capability perk names the
 * capability it grants and a resistance names the damage type, so the row says the actual
 * effect.
 */
export function effectLabel(effect: PreviewedEffect): string {
  if (effect.kind === 'CAPABILITY_GRANT') {
    return effect.capability_name ? `Grants ${effect.capability_name}` : 'Grants a capability';
  }
  if (effect.kind === 'RESISTANCE') {
    return `Resistance to ${effect.resistance_damage_type_name ?? 'all damage'}`;
  }
  const base = EFFECT_LABELS[effect.kind] ?? perkWords(effect.kind);
  return effect.vital_target ? `${base}: ${perkWords(effect.vital_target)}` : base;
}

/**
 * The value a perk row carries. A capability perk carries its curved magnitude; a perk
 * with no number (flavor only) has none.
 */
export function effectValue(effect: PreviewedEffect): string {
  if (effect.kind === 'NARRATIVE_ONLY') return '';
  if (effect.kind === 'CAPABILITY_GRANT') {
    return effect.capability_value === null ? '' : `${effect.capability_value}`;
  }
  // A perk with no number reaches the wire as null, whatever the type says.
  const value = effect.scaled_value as number | null;
  if (value === null) return '';
  const signed = effect.kind === 'FLAT_BONUS' || effect.kind === 'INTENSITY_BUMP';
  return signed && value > 0 ? `+${value}` : `${value}`;
}

/**
 * How a numeric perk's amount was worked out: the authored value times the level
 * multiplier. A product that is not whole is shown with its rounding ("6 x 0.9 = 5.4,
 * rounded to 5"), so the working always reads the same as the amount beside it.
 */
export function perkWorking(effect: PreviewedEffect): string | null {
  if (effect.authored_value === null) return null;
  const times = `${effect.authored_value} x ${effect.level_multiplier}`;
  // Multipliers move in tenths; fix the float product to one place before comparing.
  const product = Number((effect.authored_value * effect.level_multiplier).toFixed(1));
  if (Number.isInteger(product) || Math.round(product) !== effect.scaled_value) return times;
  return `${times} = ${product}, rounded to ${effect.scaled_value}`;
}

/**
 * Where the thread level a perk was read at comes from. The leading resonance reads the
 * thread's full level; another resonance on the thread reads lower.
 */
export function levelReadLine(thread: Thread, option: PayerOption): string {
  const row = (thread.resonances ?? []).find((r) => r.resonance_id === option.resonance_id);
  if (row?.leads !== false) return `${option.level_read}`;
  const name = option.resonance_name;
  return `${option.level_read} (thread is ${thread.level}; ${name} is not its leading resonance)`;
}

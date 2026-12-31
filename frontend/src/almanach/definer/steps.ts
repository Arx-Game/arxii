/**
 * Definer Almanach step/tier helpers (#3983 Plan B Task 4). `TIER_RANK`
 * mirrors `ladder/tree.ts`'s `TIER_ORDER` (which itself mirrors
 * `world.societies.houses.constants.TitleTier`, #3091) as a numeric rank —
 * the Claim gate on `SeatPicker`'s trailing column compares a row's tier
 * rank against the definer's Upbringing ceiling
 * (`OriginTemplate.max_claim_tier`). Duplicated here rather than exported
 * from `ladder/tree.ts` (that file is Plan A Task 8's, outside this task's
 * file scope) — six literal entries, unlikely to drift since `TitleTier`
 * itself is a closed, rarely-touched enum.
 */
import type { ClaimableTitle, HouseTemplateOption } from '@/character-creation/api';
import type { OriginTemplate } from '@/character-creation/types';

import { STATES } from '../copy';
import type { LadderRow } from '../types';

export type DefinerStep = 'seat' | 'house' | 'family' | 'land' | 'estate' | 'record';

/** Shallowest (biggest) tier ranks highest, mirroring `TIER_ORDER`'s order. */
export const TIER_RANK: Record<string, number> = {
  empire: 6,
  kingdom: 5,
  duchy: 4,
  march: 3,
  county: 2,
  barony: 1,
};

/**
 * The definer's Claim ceiling as a rank number: a blank `max_claim_tier`
 * (no Upbringing restriction, or a fixture built before Task 3 wires the
 * field up) permits every tier — 99 sits above every real `TIER_RANK` value.
 */
export function permittedRank(maxClaimTier: string | undefined): number {
  if (!maxClaimTier) return 99;
  return TIER_RANK[maxClaimTier] ?? 99;
}

/** The charters of `title` whose kind of family `upbringing` offers. An upbringing that names
 * no kinds offers them all. */
export function fittingTemplates(
  title: ClaimableTitle | undefined,
  upbringing: OriginTemplate | null
): HouseTemplateOption[] {
  const kinds = upbringing?.claimable_kind_ids ?? [];
  return (title?.templates ?? []).filter((t) => kinds.length === 0 || kinds.includes(t.kind));
}

/**
 * Whether the definer may take `row` as their seat: what the server asks of it when the house
 * is filed (`validate_claim_fits_draft`), less the realm, since the page lists one realm only.
 * A title needs a charter to found the house on. `titles`, which brings them, is undefined
 * until it is loaded, and until then no title is known to have one.
 */
export function canClaim(
  row: LadderRow,
  upbringing: OriginTemplate | null,
  titles: ClaimableTitle[] | undefined
): boolean {
  const charters = fittingTemplates(
    titles?.find((title) => title.id === row.title_id),
    upbringing
  );
  // A row internal to another rung's chain (`chain_top_id !== title_id`) is never claimed by
  // itself, whether or not it is named yet: `comes_with` cannot gate this, because it reads ""
  // for an undefined chain top (#3983 final review I5).
  return (
    row.chain_top_id === row.title_id &&
    row.claimable &&
    !row.held &&
    row.state === STATES.unclaimed &&
    (TIER_RANK[row.tier] ?? 0) <= permittedRank(upbringing?.max_claim_tier) &&
    charters.length > 0
  );
}

/** One chapter entry inside a Definer Almanach contents-rail group
 * (`DefinerContentsGroup.entries`) — `step` the chapter it opens, `label`
 * the `<li>` text. */
export interface DefinerContentsEntry {
  step: DefinerStep;
  label: string;
}

/**
 * One `.mv` block of the Definer Almanach's contents rail (plates F-I
 * onward `.contents`) — `label` is the block's own `.mv .label` heading.
 * The plate carries THREE `.mv` blocks, not two: "Holdings" appears twice,
 * split by the "House" block between them (Holdings›Seat, then
 * House›House,Family, then Holdings›Land,Estate) — fix round 1, Finding 1:
 * grouping by label collapsed the two Holdings runs into one and reordered
 * Land/Estate ahead of House/Family. A literal list of groups, one per
 * plate `.mv`, makes that bug structurally impossible to reintroduce.
 */
export interface DefinerContentsGroup {
  label: string;
  entries: DefinerContentsEntry[];
}

export const DEFINER_CONTENTS: DefinerContentsGroup[] = [
  { label: 'Holdings', entries: [{ step: 'seat', label: 'The Seat' }] },
  {
    label: 'House',
    entries: [
      { step: 'house', label: 'The House' },
      { step: 'family', label: 'The Family' },
    ],
  },
  {
    label: 'Holdings',
    entries: [
      { step: 'land', label: 'The Land' },
      { step: 'estate', label: 'The Estate' },
    ],
  },
];

/**
 * Everything a claim on `titleId` grants (#3983 Plan B Task 6), mirroring
 * the backend's `claim_grants` (`world/societies/houses/almanach.py`)
 * client-side off the same ladder rows the Seat/Land chapters already fetch
 * — there is no per-claim "grants" read on the wire, so this has to be
 * derived from `LadderRow[]` rather than called.
 *
 * `claim_grants` groups titles by `seat_domain_id` (every title sharing one
 * physical seat — a duchy's own county and barony ride the same seat as the
 * duchy itself, `almanach.py`'s module docstring: "a count-or-higher rung
 * comes with the seat chain down to the barony that is its demesne").
 * `LadderRow` carries that grouping pre-resolved as `chain_top_id` (the seat
 * family's top title_id; equal to a row's own `title_id` for a chain top
 * itself) — filtering on it is a straight membership test, and unlike
 * `comes_with` (a name, blank for an undefined chain top, final review I5)
 * it never goes blank.
 *
 * Extras are the backend's `loose` query: a houseless barony whose nearest
 * rung ancestor is one of the chain rows and which is not itself another
 * rung's own chain member (`chain_top_id === title_id` — a barony that is
 * part of some OTHER county's chain is that county's own seat, excluded the
 * same way the backend excludes it via `_family_top(...) == b.pk`).
 */
export function grantsOf(rows: LadderRow[], titleId: number): LadderRow[] {
  const claimedRow = rows.find((row) => row.title_id === titleId);
  if (!claimedRow) return [];

  const chain = rows.filter((row) => row.chain_top_id === titleId);
  const chainIds = new Set(chain.map((row) => row.title_id));
  const extras = rows.filter(
    (row) =>
      row.tier === 'barony' &&
      !chainIds.has(row.title_id) &&
      row.parent_title_id != null &&
      chainIds.has(row.parent_title_id) &&
      row.chain_top_id === row.title_id &&
      row.state === STATES.unclaimed &&
      // A barony another application picked stays with that application.
      !row.held
  );

  return [...chain, ...extras];
}

/** The claimed rung's own facts the Land chapter and Record plate both
 * quote (#3983 Plan B Task 6): the claimed row itself, every barony
 * `grantsOf` grants (the Land leaf's table rows), and the chain's own seat
 * barony — the internal chain member sharing the claimed rung's own name in
 * `comes_with` (or the claimed row itself, when the claim IS a barony: a
 * bare barony claim has no internal chain member below it and is its own
 * seat, `comes_with === ''` like any other top row). */
export interface DefinerLandFacts {
  topRow: LadderRow;
  baronies: LadderRow[];
  seatBarony: LadderRow | null;
}

export function landFactsOf(rows: LadderRow[], titleId: number): DefinerLandFacts | null {
  const grants = grantsOf(rows, titleId);
  const topRow = grants[0];
  if (!topRow) return null;

  const baronies = grants.filter((row) => row.tier === 'barony');
  const seatBarony =
    topRow.tier === 'barony'
      ? topRow
      : (baronies.find((row) => row.comes_with === topRow.name) ?? null);

  return { topRow, baronies, seatBarony };
}

/** "the land" record line's own base clause (#3983 Plan B Task 6, plates
 * F-IV/F-VI's `.sofar`/`.val` rows): the top rung, the barony count, the seat
 * and the hall, one part each. Shared between `RecordSoFar`'s abbreviated line and
 * `DefinerRecord`'s own fuller one (which appends land shapes/produces) so
 * the two never drift on the shared prefix. */
export function landBaseLine(
  facts: DefinerLandFacts,
  lands: Record<number, { hall_name: string }>
): string[] {
  // A missing seat barony and a present-but-undefined one both print
  // "Undefined" — the two only diverge in the barony TABLE's own richer
  // three-way rendering (`DefinerLandsLeaf`'s `rungCell`), not in this
  // plain line.
  const seatName =
    facts.seatBarony && facts.seatBarony.is_defined ? facts.seatBarony.name : 'Undefined';
  const hall = facts.seatBarony
    ? lands[facts.seatBarony.title_id]?.hall_name || 'Undefined'
    : 'Undefined';
  const count = facts.baronies.length;
  return [
    facts.topRow.name,
    `${count} ${count === 1 ? 'barony' : 'baronies'}`,
    `seat ${seatName}, ${hall}`,
  ];
}

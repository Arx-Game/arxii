/**
 * SeatPicker (#3983 Plan B Task 4, plates F-I/F-I b) — the definer's own
 * realm ladder: the same `LevelBar`/`LadderTable` Plan A's staff page uses
 * (`useLadder(realmId, DEFINER_LADDER_MODE)`, opened to any authenticated player by
 * Plan B Task 3), plus a trailing Claim column `LadderTable`'s new
 * `trailingCell` prop adds. A row claims when the definer may take it
 * (`canClaim`, `./steps`); a held rung reads `held`, a rung bundled into its
 * parent's claim (`comes_with`) reads a dash — never a button either way.
 *
 * It shows one realm, the starting area's: the server refuses a house in any
 * other (#5773). A starting area with no realm takes a house in any, so the
 * heading then offers "Change realm" (`onSelectRealm`).
 */
import { useState, type ReactNode } from 'react';

import { LabelParts } from '@/components/LabelParts';
import { CLAIM, REVIEW_NOTE, STATES, houseHeading } from '../copy';
import { LadderTable } from '../ladder/LadderTable';
import { LevelBar } from '../ladder/LevelBar';
import {
  crownOrRootSwornTo,
  defaultPressedTier,
  levelBarTiers,
  tierNoun,
  unclaimedForTier,
} from '../ladder/tree';
import { useLadder, useRealms } from '../queries';
import { DEFINER_LADDER_MODE, type LadderRow } from '../types';

export interface SeatPickerProps {
  realmId: number;
  /** Whether the definer may take this row as their seat (`canClaim`, `./steps`). */
  isOpen: (row: LadderRow) => boolean;
  /** The row carrying the plate's `.sel` highlight — owned by the caller
   * (`DefinerAlmanach`) so the right rail can react to the same pick. */
  selectedTitleId: number | null;
  onSelectRow: (row: LadderRow) => void;
  /** Left out when the starting area names the realm. */
  onSelectRealm?: (realmId: number) => void;
  onClaim: (row: LadderRow) => void;
}

function capitalize(word: string): string {
  return word.length === 0 ? word : word[0].toUpperCase() + word.slice(1);
}

function trailingCell(
  row: LadderRow,
  isOpen: (row: LadderRow) => boolean,
  onClaim: (row: LadderRow) => void
): ReactNode {
  if (isOpen(row)) {
    const label = row.is_defined ? `${CLAIM} ${row.name}` : CLAIM;
    return (
      <button type="button" className="btn quiet sm" onClick={() => onClaim(row)}>
        {label}
      </button>
    );
  }
  if (row.chain_top_id !== row.title_id) {
    return <abbr title="none">—</abbr>;
  }
  if (row.state !== STATES.unclaimed) {
    return <span className="meta">{STATES.held.toLowerCase()}</span>;
  }
  return null;
}

export function SeatPicker({
  realmId,
  isOpen,
  selectedTitleId,
  onSelectRow,
  onSelectRealm,
  onClaim,
}: SeatPickerProps) {
  const { data: realmsPayload } = useRealms();
  const realms = realmsPayload?.results ?? [];
  const realm = realms.find((r) => r.id === realmId);
  const realmName = realm?.name ?? `Realm ${realmId}`;
  const { data: payload } = useLadder(realmId, DEFINER_LADDER_MODE);
  const rows = payload?.rows ?? [];
  const unclaimedByTier = payload?.unclaimed_by_tier ?? {};
  const fallbackTier = defaultPressedTier(rows);
  const [pressedTier, setPressedTier] = useState<string | null>(null);
  const effectivePressedTier = pressedTier ?? fallbackTier;

  const [tierOpen, setTierOpen] = useState(false);
  const [realmOpen, setRealmOpen] = useState(false);

  const tiers = levelBarTiers(rows);

  // Plate F-I's tier span reads "vassal of House Piropa" — whoever the
  // ladder's own root rows are sworn to, crown-suffix stripped, falling
  // back to any root row's plain `sworn_to` (`crownOrRootSwornTo`, `../ladder/tree`).
  const liegeName = crownOrRootSwornTo(rows);

  if (!payload) {
    return <p className="meta">Loading the ladder…</p>;
  }

  return (
    <>
      <h3>
        <span className="switcher">
          <button
            type="button"
            className="lnk plain"
            aria-label="Change tier"
            aria-haspopup="listbox"
            aria-expanded={tierOpen}
            onClick={() => setTierOpen((open) => !open)}
          >
            {effectivePressedTier ? capitalize(tierNoun(effectivePressedTier, 2)) : ''}
          </button>
          {tierOpen && (
            <ul className="switcher-list" role="listbox" aria-label="Tiers">
              {tiers.map((tier) => (
                <li key={tier} role="option" aria-selected={tier === effectivePressedTier}>
                  <button
                    type="button"
                    onClick={() => {
                      setPressedTier(tier);
                      setTierOpen(false);
                    }}
                  >
                    <LabelParts>
                      {capitalize(tierNoun(tier, 2))}
                      {unclaimedForTier(unclaimedByTier, tier)}
                    </LabelParts>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </span>{' '}
        of{' '}
        {onSelectRealm ? (
          <span className="switcher">
            <button
              type="button"
              className="lnk"
              aria-label="Change realm"
              aria-haspopup="listbox"
              aria-expanded={realmOpen}
              onClick={() => setRealmOpen((open) => !open)}
            >
              {realmName}
            </button>
            {realmOpen && (
              <ul className="switcher-list" role="listbox" aria-label="Realms">
                {realms.map((r) => (
                  <li key={r.id} role="option" aria-selected={r.id === realmId}>
                    <button
                      type="button"
                      onClick={() => {
                        setRealmOpen(false);
                        onSelectRealm(r.id);
                      }}
                    >
                      {r.name}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </span>
        ) : (
          realmName
        )}
        {liegeName !== '' && <span className="tier">vassal of {houseHeading(liegeName)}</span>}
      </h3>
      <LevelBar
        rows={rows}
        unclaimedByTier={unclaimedByTier}
        pressedTier={effectivePressedTier}
        onPressTier={setPressedTier}
      />
      <LadderTable
        rows={rows}
        pressedTier={effectivePressedTier}
        selectedTitleId={selectedTitleId}
        onSelectRow={onSelectRow}
        trailingCell={(row) => trailingCell(row, isOpen, onClaim)}
      />
      <div className="savebar">
        <span className="note">{REVIEW_NOTE}</span>
      </div>
    </>
  );
}

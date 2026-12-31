/**
 * Pick a Family (#6163): the houses and lands of the player's realm as cards, from its top
 * rung down, read from the ladder the house builder already loads. A card says whether a
 * character can be made in its house ("Characters") and how many lands under it are free for
 * a new house ("Vassal Houses"). The picked card's chain up to the crown sits in a panel beside
 * the cards, with "Join House X" or "Customize" under it.
 *
 * The cards follow the realm's own ranks: a realm with one top rung draws it on top and its
 * children in columns, a realm with several draws those in columns. A column shows its first
 * rank below it; a click on a card opens the lands under it. The unnamed baronies of a land are
 * alike, so one card stands for them all and Customize takes one of them (ruling 8).
 *
 * Each card is a box picked by its name (`PickName`, #5206). A house or land name with text is
 * a link, as a help word is: resting on it shows the short line, a click shows the long text in
 * the panel. A name with no text is plain.
 */
import { useState, type ReactNode } from 'react';

import { DEFINE_A_HOUSE, PICK_A_FAMILY, houseHeading } from '@/almanach/copy';
import { buildLadderTree, type LadderTreeNode } from '@/almanach/ladder/tree';
import { useLadder, useRealms } from '@/almanach/queries';
import { DEFINER_LADDER_MODE, type LadderRow } from '@/almanach/types';
import { Button } from '@/components/ui/button';
import { HelpText } from '@/help/HelpText';
import { HelpWord, HoverLine } from '@/help/HelpWord';
import { cn } from '@/lib/utils';
import { urls } from '@/utils/urls';

import { useCGExplanations } from '../../queries';
import type { Family } from '../../types';
import { capitalize } from '../../utils';

export interface HousesOverviewProps {
  realmId: number | null;
  /** Every house the claim path lists, whether or not it has a character left. */
  houses: Family[];
  /** Whether the player may take this land for a house of their own (`canClaim`). */
  isOpen: (row: LadderRow) => boolean;
  onJoin: (familyId: number) => void;
  onCustomize: (row: LadderRow) => void;
  /** The server's line for a land it would not give. */
  refusal: string | null;
  /** Given only when the starting area names no realm. */
  onSelectRealm?: (realmId: number) => void;
}

/** What the panel's reading box shows for a clicked name. */
interface Reading {
  title: string;
  text: string;
  /** The house's family, whose page the box links to; a land has no page. */
  familyId: number | null;
}

/** The family's short line, or '' when staff have not written it yet. The server blanks the
 * other texts on this page itself. */
function readable(text: string | undefined): string {
  const trimmed = (text ?? '').trim();
  return /^placeholder/i.test(trimmed) ? '' : trimmed;
}

/** A land with no name yet is called by its rank ("County"). */
function landName(row: LadderRow): string {
  return row.is_defined ? row.name : capitalize(row.tier);
}

/** The unnamed baronies with no house under one land: one card stands for them all. */
function isUnnamedBarony(row: LadderRow): boolean {
  return row.tier === 'barony' && !row.is_defined && row.house_id == null;
}

const GROUP_KEY = 'baronies-of-';

/** A land and every land it is sworn up through, top first. */
function chainOf(row: LadderRow | undefined, byId: Map<number, LadderRow>): LadderRow[] {
  const chain: LadderRow[] = [];
  for (let at = row; at && chain.length <= byId.size;) {
    chain.unshift(at);
    at = at.parent_title_id != null ? byId.get(at.parent_title_id) : undefined;
  }
  return chain;
}

/** A house with a character to take that holds no land in this realm. Houses of other realms
 * are left out: a starting area with no realm of its own is sent every realm's houses. */
function isUnlisted(family: Family, onLadder: Set<number | null>, realmId: number | null): boolean {
  return (
    family.available_characters > 0 &&
    !onLadder.has(family.id) &&
    (family.origin_realm == null || family.origin_realm === realmId)
  );
}

/** Fills `into` with the count of lands the player may take under each land, and returns the
 * count among `nodes` and everything under them. */
function countOpen(
  nodes: LadderTreeNode[],
  isOpen: (row: LadderRow) => boolean,
  into: Map<number, number>
): number {
  let total = 0;
  for (const node of nodes) {
    const below = countOpen(node.children, isOpen, into);
    into.set(node.row.title_id, below);
    total += below + (isOpen(node.row) ? 1 : 0);
  }
  return total;
}

/** A house's name: a link when its family has words to read, else plain. */
function HouseName({
  name,
  family,
  reading,
  onRead,
}: {
  name: string;
  family: Family | undefined;
  reading: boolean;
  onRead: (reading: Reading) => void;
}) {
  const line = readable(family?.description);
  const text = family?.house_description ?? '';
  if (!family || (!line && !text)) return <span className="ho-house">{name}</span>;
  return (
    <HoverLine line={line} shut={reading}>
      <button
        type="button"
        className="effect ho-house ho-link"
        onClick={() => onRead({ title: name, text: text || line, familyId: family.id })}
      >
        {name}
      </button>
    </HoverLine>
  );
}

function Card({
  id,
  name,
  hover,
  linked,
  kind,
  picked,
  onPick,
  children,
}: {
  id: string;
  name: string;
  hover: string;
  /** Whether a click opens a text to read: the name is then drawn as a link. */
  linked: boolean;
  kind: 'house' | 'open' | 'plain';
  picked: boolean;
  onPick: () => void;
  children: ReactNode;
}) {
  const linesId = `ho-lines-${id}`;
  return (
    <div className={cn('stance pickable ho-card', kind, picked && 'picked')}>
      <HoverLine line={hover} shut={picked}>
        <button
          type="button"
          className={cn('pick-name', linked && 'ho-link')}
          aria-pressed={picked}
          aria-describedby={linesId}
          onClick={onPick}
        >
          {name}
        </button>
      </HoverLine>
      <div id={linesId} className="ho-lines">
        {children}
      </div>
    </div>
  );
}

const charactersLine = (family: Family) => `Characters: ${family.available_characters} available`;
const vassalsLine = (count: number) => `Vassal Houses: ${count} available`;

/** The panel's box for the picked card: its chain, its house or "Available", its buttons.
 * `row` is the picked land (the realm's top land until one is picked); `groupParent` is the
 * county whose shared barony card is picked instead. */
function LandBox({
  row,
  groupParent,
  rows,
  houses,
  openBelow,
  isOpen,
  onJoin,
  onCustomize,
}: Pick<HousesOverviewProps, 'houses' | 'isOpen' | 'onJoin' | 'onCustomize'> & {
  row: LadderRow | undefined;
  groupParent: LadderRow | undefined;
  rows: LadderRow[];
  openBelow: Map<number, number>;
}) {
  const byId = new Map(rows.map((each) => [each.title_id, each]));
  const chain = groupParent ? chainOf(groupParent, byId) : chainOf(row, byId).slice(0, -1);
  const family = houses.find((each) => each.id === row?.family_id);
  const vassals = openBelow.get(row?.title_id ?? -1) ?? 0;
  // The barony card's Customize takes the county's first unnamed barony that is free.
  const customizeRow = groupParent
    ? rows.find(
        (each) =>
          each.parent_title_id === groupParent.title_id && isUnnamedBarony(each) && isOpen(each)
      )
    : row;
  const canCustomize = customizeRow != null && isOpen(customizeRow);
  let line = canCustomize ? 'Available' : 'No house yet';
  if (row?.house_name) line = houseHeading(row.house_name);
  return (
    <div className="ho-box">
      {chain.length > 0 && <p className="ho-chain">{chain.map(landName).join(' / ')}</p>}
      <h4>{row ? landName(row) : capitalize('barony')}</h4>
      <p>{line}</p>
      {row?.house_name && family && family.available_characters > 0 && (
        <>
          <p className="ho-count">{charactersLine(family)}</p>
          <Button onClick={() => onJoin(family.id)}>Join {houseHeading(row.house_name)}</Button>
        </>
      )}
      {canCustomize && customizeRow && (
        <Button onClick={() => onCustomize(customizeRow)}>{DEFINE_A_HOUSE}</Button>
      )}
      {vassals > 0 && <p className="ho-count">{vassalsLine(vassals)}</p>}
    </div>
  );
}

export function HousesOverview({
  realmId,
  houses,
  isOpen,
  onJoin,
  onCustomize,
  refusal,
  onSelectRealm,
}: HousesOverviewProps) {
  const { data: copy } = useCGExplanations();
  const { data: realmsPayload } = useRealms();
  const realms = realmsPayload?.results ?? [];
  const realm = realms.find((r) => r.id === realmId);
  const { data: ladder } = useLadder(realmId, DEFINER_LADDER_MODE);
  const rows = ladder?.rows ?? [];
  const [picked, setPicked] = useState<string | null>(null);
  const [reading, setReading] = useState<Reading | null>(null);
  const [realmOpen, setRealmOpen] = useState(false);

  const roots = buildLadderTree(rows);
  const byId = new Map(rows.map((row) => [row.title_id, row]));
  const familyOf = (row: LadderRow) =>
    row.family_id != null ? houses.find((family) => family.id === row.family_id) : undefined;
  const openBelow = new Map<number, number>();
  countOpen(roots, isOpen, openBelow);

  const groupParent = picked?.startsWith(GROUP_KEY)
    ? byId.get(Number(picked.slice(GROUP_KEY.length)))
    : undefined;
  const pickedRow = picked != null && !groupParent ? byId.get(Number(picked)) : undefined;
  const panelRow = groupParent ? undefined : (pickedRow ?? roots[0]?.row);
  const expanded = new Set(chainOf(groupParent ?? pickedRow, byId).map((row) => row.title_id));

  const pickRow = (row: LadderRow) => {
    setPicked(String(row.title_id));
    const text = row.land_text || row.land_line;
    setReading(text ? { title: landName(row), text, familyId: null } : null);
  };

  const renderCard = (row: LadderRow) => {
    const family = familyOf(row);
    const open = isOpen(row);
    const vassals = openBelow.get(row.title_id) ?? 0;
    let kind: 'house' | 'open' | 'plain' = 'plain';
    if (row.house_name) kind = 'house';
    else if (open) kind = 'open';
    return (
      <Card
        id={String(row.title_id)}
        name={landName(row)}
        hover={row.land_line}
        linked={!!(row.land_line || row.land_text)}
        kind={kind}
        picked={pickedRow?.title_id === row.title_id}
        onPick={() => pickRow(row)}
      >
        {row.house_name ? (
          <>
            <HouseName
              name={houseHeading(row.house_name)}
              family={family}
              reading={family != null && reading?.familyId === family.id}
              onRead={(next) => {
                setPicked(String(row.title_id));
                setReading(next);
              }}
            />
            {family != null && family.available_characters > 0 && (
              <span className="ho-count">{charactersLine(family)}</span>
            )}
          </>
        ) : (
          <span className={open ? 'ho-open' : 'ho-none'}>
            {open ? 'Available' : 'No house yet'}
          </span>
        )}
        {vassals > 0 && <span className="ho-count">{vassalsLine(vassals)}</span>}
      </Card>
    );
  };

  const renderGroup = (parent: LadderRow, baronies: LadderRow[]) => {
    const key = `${GROUP_KEY}${parent.title_id}`;
    const open = baronies.some(isOpen);
    return (
      <Card
        key={key}
        id={key}
        name={capitalize('barony')}
        hover=""
        linked={false}
        kind={open ? 'open' : 'plain'}
        picked={picked === key}
        onPick={() => {
          setPicked(key);
          setReading(null);
        }}
      >
        <span className={open ? 'ho-open' : 'ho-none'}>{open ? 'Available' : 'No house yet'}</span>
      </Card>
    );
  };

  const renderBranch = (parent: LadderRow, nodes: LadderTreeNode[]) => {
    const baronies = nodes.filter((node) => isUnnamedBarony(node.row)).map((node) => node.row);
    return (
      <div className="ho-branch">
        {nodes
          .filter((node) => !isUnnamedBarony(node.row))
          .map((node) => (
            <div key={node.row.title_id} className="ho-node">
              {renderCard(node.row)}
              {expanded.has(node.row.title_id) &&
                node.children.length > 0 &&
                renderBranch(node.row, node.children)}
            </div>
          ))}
        {baronies.length > 0 && renderGroup(parent, baronies)}
      </div>
    );
  };

  const top = roots.length === 1 ? roots[0] : null;
  const columns = top ? top.children : roots;
  const onLadder = new Set(rows.map((row) => row.family_id));
  // The row of houses with no land waits for the ladder.
  const unlisted = ladder ? houses.filter((family) => isUnlisted(family, onLadder, realmId)) : [];

  return (
    <section className="houses-overview">
      <div className="ho-head">
        <h3 className="theme-heading text-lg font-semibold">
          <HelpWord paragraphKey="family_overview_intro">{PICK_A_FAMILY}</HelpWord>
        </h3>
        {onSelectRealm ? (
          <span className="ho-realm">
            <button
              type="button"
              className="ho-link"
              aria-label="Change realm"
              aria-haspopup="listbox"
              aria-expanded={realmOpen}
              onClick={() => setRealmOpen((isShown) => !isShown)}
            >
              {realm?.formal_name || realm?.name}
            </button>
            {realmOpen && (
              <ul className="ho-realms" role="listbox" aria-label="Realms">
                {realms.map((r) => (
                  <li key={r.id} role="option" aria-selected={r.id === realmId}>
                    <button
                      type="button"
                      onClick={() => {
                        setRealmOpen(false);
                        setPicked(null);
                        setReading(null);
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
          realm && <span className="ho-realm">{realm.formal_name || realm.name}</span>
        )}
      </div>
      {copy?.family_overview_intro && <p className="ho-intro">{copy.family_overview_intro}</p>}

      <div className="ho-layout">
        <div className="ho-cards">
          {top && <div className="ho-top">{renderCard(top.row)}</div>}
          {columns.length > 0 && (
            <div className={cn('ho-columns', top && 'under-top')}>
              {columns.map((node) => (
                <div key={node.row.title_id} className="ho-column">
                  {renderCard(node.row)}
                  {node.children.length > 0 && renderBranch(node.row, node.children)}
                </div>
              ))}
            </div>
          )}
          {unlisted.length > 0 && (
            <ul className="ho-unlisted">
              {unlisted.map((family) => {
                const name = houseHeading(family.name);
                return (
                  <li key={family.id}>
                    <HouseName
                      name={name}
                      family={family}
                      reading={reading?.familyId === family.id}
                      onRead={setReading}
                    />
                    <span className="ho-count">{charactersLine(family)}</span>
                    <Button size="sm" onClick={() => onJoin(family.id)}>
                      Join {name}
                    </Button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        {(panelRow || groupParent || reading) && (
          <div className="ho-panel">
            {/* Beside the button that was pressed, and still there once the land is gone. */}
            {refusal && (
              <p role="alert" className="text-sm text-destructive">
                {refusal}
              </p>
            )}
            {(panelRow || groupParent) && (
              <LandBox
                row={panelRow}
                groupParent={groupParent}
                rows={rows}
                houses={houses}
                openBelow={openBelow}
                isOpen={isOpen}
                onJoin={onJoin}
                onCustomize={onCustomize}
              />
            )}
            {reading && (
              <div className="ho-box ho-reading">
                <h4>{reading.title}</h4>
                <HelpText text={reading.text} />
                <div className="ho-reading-foot">
                  {reading.familyId != null && (
                    <a href={urls.family(reading.familyId)} target="_blank" rel="noreferrer">
                      House page
                    </a>
                  )}
                  <Button variant="outline" size="sm" onClick={() => setReading(null)}>
                    Close
                  </Button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

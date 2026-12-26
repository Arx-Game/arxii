/**
 * AlmanachPage (#3983 Tasks 8-9) — the Almanach de Catenys staff
 * house-builder's route element for all three `/staff/almanach*` routes
 * (`App.tsx`). With no `:realmId`/`:houseId` it redirects to the first realm
 * (or shows a bare realm list when there are none yet, #3983 Task 8 decision
 * 4); `:houseId` renders Task 9's `HouseDocument` (plates S-III to S-VIII);
 * `:realmId` renders the realm ladder —
 * plates S-I/S-II's visual contract: the three-column `.almanac` grid
 * (contents rail | chapter | record rail), the realm name as a switcher
 * `<button>`, the `.lvl` level bar, the `.lad` disclosure table, and a save
 * bar dispatching `almanach_plant_rung`/`almanach_batch_unclaimed`.
 *
 * The record rail's "on record" `<dl>` leads with `crown` (derived from a
 * row's own " (crown)"-suffixed `sworn_to`, review fix round 1) plus
 * `default tithe` (`AlmanachRealm.default_tithe_pct`), followed by a
 * `useCharter(realmId)`-backed "Charter" section (final review deferred
 * item 1) — succession (with its codex link), particle (born, taken-in),
 * and the realm's own quiddity prompt, the same three facts the contents
 * rail's inert "Charter" `<li>` promises without a page to back them; that
 * `<li>` stays inert (no separate Charter route built) since the record
 * rail already surfaces the same three facts on the page it's already on.
 *
 * Plant a rung offers a root option (final review I9) whenever the level
 * bar sits on the ladder's own shallowest tier, or the ladder is empty —
 * `PlantRungDialog`'s `allowRoot`/`parent={null}` respectively; nested
 * planting under a selected rung is otherwise unchanged.
 */
import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { useQueryClient } from '@tanstack/react-query';

import { LabelParts } from '@/components/LabelParts';
import { worldBuilderKeys } from '@/world-builder/queries';
import { useAlmanachMutation, useCharter, useHouses, useLadder, useRealms } from './queries';
import { buildLadderTree, crownSwornTo, defaultPressedTier, levelBarTiers } from './ladder/tree';
import { LevelBar } from './ladder/LevelBar';
import { LadderTable } from './ladder/LadderTable';
import { PlantRungDialog } from './ladder/PlantRungDialog';
import { BatchUnclaimedDialog } from './ladder/BatchUnclaimedDialog';
import { LayOutDialog, type LayoutReport } from './ladder/LayOutDialog';
import { HouseDocument } from './document/HouseDocument';
import { FrontPage } from './front/FrontPage';
import { PersonPage } from './person/PersonPage';
import { TitlePage } from './title/TitlePage';
import { StaffFamilyPage } from './family/StaffFamilyPage';
import type { AlmanachRealm } from './types';
import { Crumbs } from './shared/Crumbs';
import './almanach.css';
import { urls } from '@/utils/urls';
import { titleUrl } from './shared/tier';

/**
 * Exported for the Definer Almanach's own Seat picker (#3983 Plan B Task 4),
 * which mirrors this exact `.switcher`/`.switcher-list` markup for its
 * "Change realm" control but drives a local draft field instead of this
 * component's own `navigate()` (that would route a definer out of character
 * creation into `/staff/almanach/...`, a route CG players can't reach) — see
 * Task 4's report for the full rationale.
 */
export function RealmSwitcher({
  realm,
  realms,
  realmId,
}: {
  realm?: AlmanachRealm;
  realms: AlmanachRealm[];
  realmId: number;
}) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);

  return (
    <span className="switcher">
      <button
        type="button"
        className="lnk"
        aria-label="Change realm"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {realm?.name ?? `Realm ${realmId}`}
      </button>
      {open && (
        <ul className="switcher-list" role="listbox" aria-label="Realms">
          {realms.map((r) => (
            <li key={r.id} role="option" aria-selected={r.id === realmId}>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  navigate(`/staff/almanach/realms/${r.id}`);
                }}
              >
                {r.name}
              </button>
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}

function RealmLadderPage({ realmId, realms }: { realmId: number; realms: AlmanachRealm[] }) {
  const realm = realms.find((r) => r.id === realmId);
  const { data: payload } = useLadder(realmId, 'staff');
  const { data: housesPayload } = useHouses(realmId);
  const rows = useMemo(() => payload?.rows ?? [], [payload]);
  const unclaimedByTier = payload?.unclaimed_by_tier ?? {};
  const tree = useMemo(() => buildLadderTree(rows), [rows]);
  const fallbackTier = useMemo(() => defaultPressedTier(rows), [rows]);

  const [pressedTier, setPressedTier] = useState<string | null>(null);
  useEffect(() => {
    setPressedTier(fallbackTier);
  }, [realmId, fallbackTier]);
  const effectivePressedTier = pressedTier ?? fallbackTier;

  const [plantOpen, setPlantOpen] = useState(false);
  const [batchOpen, setBatchOpen] = useState(false);
  const [layOutOpen, setLayOutOpen] = useState(false);
  const [selectedTitleId, setSelectedTitleId] = useState<number | null>(null);

  const plantMutation = useAlmanachMutation('almanach_plant_rung');
  const batchMutation = useAlmanachMutation('almanach_batch_unclaimed');
  const layOutMutation = useAlmanachMutation('almanach_lay_out');
  const queryClient = useQueryClient();
  const sendLayout = async (layout: string, commit: boolean) => {
    const result = await layOutMutation.mutateAsync({ realm_id: realmId, layout, commit });
    if (commit && result.success !== false) {
      queryClient.invalidateQueries({ queryKey: worldBuilderKeys.regionMaps() });
    }
    return result.success === false ? null : (result.data as LayoutReport | undefined);
  };

  const { data: charter } = useCharter(realmId);
  const houses = housesPayload?.results ?? [];
  // The savebar's plant/batch "under" context (review fix round 1, #3983
  // Task 8): whichever rung the staffer selected by clicking its name in the
  // ladder table, falling back to the shallowest root row when nothing is
  // selected yet — so there's always somewhere to nest a new county/barony.
  const selectedRow =
    (selectedTitleId != null ? rows.find((row) => row.title_id === selectedTitleId) : undefined) ??
    tree[0]?.row ??
    null;
  // I9: root-planting is offered whenever the level bar sits on the
  // ladder's own top tier (there's nothing shallower to nest a new
  // empire/kingdom/duchy under) or the ladder carries no rows at all.
  const topTier = levelBarTiers(rows)[0] ?? null;
  const allowRootPlant = topTier === null || effectivePressedTier === topTier;
  // Plate I's tier span reads "Grand Principality, Piropa" — the realm's
  // own formal name plus whoever holds its crown, read off any row's own
  // " (crown)"-suffixed `sworn_to` (`almanach_reads`'s only place that
  // suffix appears) rather than a field the realm read doesn't carry.
  // `crownSwornTo` (`./ladder/tree`), never the fuller definer-facing
  // `crownOrRootSwornTo` fallback — a staff realm ladder with no crowned
  // row genuinely has no crown to report, not a guessed root row's own
  // sworn_to (#3983 final review M12).
  const crownHolder = crownSwornTo(rows);

  if (!payload) {
    return (
      <div className="almanach">
        <div className="wrap p-6 text-sm text-muted-foreground">Loading the ladder…</div>
      </div>
    );
  }

  return (
    <div className="almanach">
      <div className="bar">
        <Crumbs
          trail={[
            { label: 'Almanach de Catenys', to: '/staff/almanach' },
            { label: realm?.name ?? `Realm ${realmId}` },
          ]}
        />
        <span className="right">
          <span className="mode">staff</span>
        </span>
      </div>
      <div className="almanac">
        <aside className="contents">
          <div className="mv">
            <span className="label">Realm</span>
            <ol>
              <li className="cur">The Ladder</li>
              <li className="ro">Charter</li>
            </ol>
          </div>
          <div className="mv">
            <span className="label">Houses</span>
            <ol>
              {houses.map((house) => (
                <li key={house.id} className={house.house_state === 'extinct' ? 'ro' : undefined}>
                  {house.house_state === 'extinct' ? (
                    <>
                      {house.name}
                      <small>extinct</small>
                    </>
                  ) : (
                    <Link to={`/staff/almanach/houses/${house.id}`}>{house.name}</Link>
                  )}
                </li>
              ))}
            </ol>
          </div>
        </aside>
        <main className="chapter">
          <h3>
            <RealmSwitcher realm={realm} realms={realms} realmId={realmId} />
            {(realm?.formal_name || crownHolder) && (
              <span className="tier">
                <LabelParts>
                  {realm?.formal_name}
                  {crownHolder}
                </LabelParts>
              </span>
            )}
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
            selectedTitleId={selectedRow?.title_id ?? null}
            onSelectRow={(row) => setSelectedTitleId(row.title_id)}
            rowHref={(row) => titleUrl(row.title_id)}
            linked
          />
          <div className="savebar">
            {selectedRow && (
              <span className="meta">
                under {selectedRow.is_defined ? selectedRow.name : `undefined ${selectedRow.tier}`}
              </span>
            )}
            <button type="button" className="btn quiet" onClick={() => setPlantOpen(true)}>
              ⊕ plant a rung
            </button>
            <button
              type="button"
              className="btn ghost"
              disabled={!selectedRow}
              onClick={() => setBatchOpen(true)}
            >
              batch unclaimed…
            </button>
            <button type="button" className="btn ghost" onClick={() => setLayOutOpen(true)}>
              load preset…
            </button>
          </div>
        </main>
        <aside className="record">
          <h4>on record</h4>
          <dl>
            <dt>crown</dt>
            <dd>{crownHolder ?? <abbr title="none">—</abbr>}</dd>
            <dt>default tithe</dt>
            <dd>
              {realm?.default_tithe_pct != null ? (
                `${realm.default_tithe_pct}%`
              ) : (
                <abbr title="none">—</abbr>
              )}
            </dd>
          </dl>
          <h4>Charter</h4>
          <dl>
            <dt>succession</dt>
            <dd>
              {charter?.succession_law ? (
                <>
                  {charter.succession_law.name}
                  {charter.succession_law.codex_entry_id != null && (
                    <>
                      {' '}
                      <Link to={urls.codexEntry(charter.succession_law.codex_entry_id)}>codex</Link>
                    </>
                  )}
                </>
              ) : (
                <abbr title="none">—</abbr>
              )}
            </dd>
            <dt>particle</dt>
            <dd>
              {charter ? (
                <LabelParts>
                  {charter.particle.born}
                  {charter.particle.taken_in}
                </LabelParts>
              ) : (
                <abbr title="none">—</abbr>
              )}
            </dd>
            <dt>quiddity</dt>
            <dd>{charter?.quiddity_prompt || <abbr title="none">—</abbr>}</dd>
          </dl>
        </aside>
      </div>
      <PlantRungDialog
        parent={
          selectedRow
            ? {
                title_id: selectedRow.title_id,
                name: selectedRow.is_defined ? selectedRow.name : 'Undefined',
                tier: selectedRow.tier,
              }
            : null
        }
        allowRoot={allowRootPlant}
        open={plantOpen}
        onClose={() => setPlantOpen(false)}
        realmId={realmId}
        onConfirm={async (payload) => {
          const result = await plantMutation.mutateAsync({
            realm_id: realmId,
            tier: payload.tier,
            name: payload.name,
            ...(!payload.atRoot && selectedRow ? { parent_title_id: selectedRow.title_id } : {}),
            ...(payload.held_by_org_id != null ? { held_by_org_id: payload.held_by_org_id } : {}),
          });
          const newTitleId = result.data?.title_id;
          if (result.success !== false && typeof newTitleId === 'number') {
            setSelectedTitleId(newTitleId);
          }
        }}
      />
      <LayOutDialog
        open={layOutOpen}
        realmId={realmId}
        realmName={realm?.name ?? ''}
        onClose={() => setLayOutOpen(false)}
        onPreview={(layout) => sendLayout(layout, false)}
        onLayOut={(layout) => sendLayout(layout, true)}
      />
      {selectedRow && (
        <BatchUnclaimedDialog
          parent={{
            title_id: selectedRow.title_id,
            name: selectedRow.is_defined ? selectedRow.name : 'Undefined',
            tier: selectedRow.tier,
          }}
          open={batchOpen}
          onClose={() => setBatchOpen(false)}
          onConfirm={(payload) => {
            batchMutation.mutate({
              parent_title_id: selectedRow.title_id,
              tier: payload.tier,
              count: payload.count,
              ...(payload.baronies_per_county != null
                ? { baronies_per_county: payload.baronies_per_county }
                : {}),
            });
          }}
        />
      )}
    </div>
  );
}

export function AlmanachPage() {
  const {
    realmId: realmIdParam,
    houseId,
    personId,
    titleId,
    familyId,
  } = useParams<{
    realmId?: string;
    houseId?: string;
    personId?: string;
    titleId?: string;
    familyId?: string;
  }>();
  const { data: realmsPayload } = useRealms();

  if (houseId) {
    return <HouseDocument houseId={Number(houseId)} />;
  }
  if (personId) {
    return <PersonPage personId={Number(personId)} />;
  }
  if (titleId) {
    return <TitlePage titleId={Number(titleId)} />;
  }
  if (familyId) {
    return <StaffFamilyPage familyId={Number(familyId)} />;
  }

  // The front page (#4239): every family in three rolls, search, and the
  // three Create buttons. The realm ladder is one roll down.
  if (!realmIdParam) {
    return <FrontPage />;
  }

  return <RealmLadderPage realmId={Number(realmIdParam)} realms={realmsPayload?.results ?? []} />;
}

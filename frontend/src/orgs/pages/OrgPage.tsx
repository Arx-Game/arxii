/**
 * OrgPage — organization detail page (#1446, house layer #1884).
 *
 * A click-through destination for organization links elsewhere in the app
 * (a realm hub's houses, a sheet's origin groups; the sheet's House row no longer
 * links here, since a Family pk is not an Organization pk, #4210). Family-rooted orgs render
 * the house block on top of the base metadata: fealty, titles, domains, and
 * the house feed (the Arx 1 informs replacement). The server answers anyone who
 * isn't an active member the same way as for an org that doesn't exist, so both
 * see one sentence.
 *
 * Route: /orgs/:id
 */

import { useMemo } from 'react';
import { Link, useParams } from 'react-router-dom';
import { LabelParts } from '@/components/LabelParts';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { urls } from '@/utils/urls';
import { Skeleton } from '@/components/ui/skeleton';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import {
  useOrganizationQuery,
  useHouseFeedQuery,
  useChooseCrisisOption,
  useStandingDeclarationsQuery,
} from '@/orgs/queries';
import { AppealsPanel } from '@/orgs/components/AppealsPanel';
import { OperationsSection } from '@/tasking/components/OperationsSection';
import { BoardPanel } from '@/boards/components/BoardPanel';
import { useBoardForOrgQuery } from '@/boards/queries';
import type { HouseCrisis, HouseDetail, HouseStature, StandingDeclaration } from '@/orgs/api';
import { DeclareStandingDialog } from '@/orgs/components/DeclareStandingDialog';
import { useOrganizationMembershipsQuery } from '@/reputation/queries';

// ---------------------------------------------------------------------------
// Loading skeleton
// ---------------------------------------------------------------------------

function OrgSkeleton() {
  return (
    <div className="animate-pulse space-y-2">
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-4 w-40" />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Members only: covers both non-member (query error) and missing/empty
// organization results. It must not say which of the two it is.
// ---------------------------------------------------------------------------

function MembersOnlyCard() {
  return (
    <Card>
      <CardContent className="py-8 text-center text-muted-foreground">
        Only members can open an organization&apos;s page.
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Inner page
// ---------------------------------------------------------------------------

const SEVERITY_LABEL: Record<string, string> = {
  trouble: 'Trouble',
  crisis: 'Crisis',
  catastrophe: 'Catastrophe',
};

const OPTION_LABEL: Record<string, string> = {
  pay: 'Pay it off',
  mission: 'Confront it',
  wait: 'Ride it out',
};

/** An open domain crisis awaiting the house's judgment call (#2238). */
function CrisisCard({ orgId, crisis }: { orgId: number; crisis: HouseCrisis }) {
  const mutation = useChooseCrisisOption(orgId);

  return (
    <div className="rounded-md border border-destructive/40 bg-destructive/5 p-3">
      <div className="flex items-center gap-2">
        <Badge variant="destructive">{SEVERITY_LABEL[crisis.severity] ?? crisis.severity}</Badge>
        <span className="font-semibold">
          {crisis.type_name || 'Crisis'} in {crisis.domain_name}
        </span>
      </div>
      {crisis.description && (
        <p className="mt-1 text-sm text-muted-foreground">{crisis.description}</p>
      )}
      {crisis.chosen_kind ? (
        <p className="mt-2 text-sm italic text-muted-foreground">
          Course chosen: {OPTION_LABEL[crisis.chosen_kind] ?? crisis.chosen_kind}
        </p>
      ) : (
        crisis.options.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-2">
            {crisis.options.map((option) => (
              <Button
                key={option.id}
                size="sm"
                variant="outline"
                disabled={mutation.isPending}
                onClick={() => mutation.mutate({ crisisId: crisis.id, optionId: option.id })}
              >
                {OPTION_LABEL[option.kind] ?? option.kind}
                {option.kind === 'pay' ? ` (${option.cost_coppers}c)` : ''}
              </Button>
            ))}
          </div>
        )
      )}
      {mutation.isError && (
        <p className="mt-2 text-sm text-destructive">
          {mutation.error instanceof Error ? mutation.error.message : 'That action failed.'}
        </p>
      )}
    </div>
  );
}

const TREND_ARROW: Record<string, string> = {
  rising: '↑',
  falling: '↓',
  steady: '→',
};

const STATURE_ROWS: Array<{ key: keyof HouseStature; label: string; hint: string }> = [
  { key: 'renown_strength', label: 'Renown', hint: 'The Gifted who stand with the house' },
  { key: 'military_strength', label: 'Military', hint: 'Banners and soldiery' },
  { key: 'economic_strength', label: 'Economy', hint: 'Coffers and income' },
  { key: 'allied_strength', label: 'Allies', hint: 'Strength sworn to defend the house' },
];

/** The house's standing in the world (#3091): headline first, numbers below. */
function StatureCard({ stature }: { stature: HouseStature }) {
  return (
    <Card data-testid="stature-card">
      <CardHeader className="pb-3">
        <div className="flex items-center gap-3">
          <CardTitle className="text-lg">Stature</CardTitle>
          {stature.band_name && (
            <Badge variant={stature.trend === 'falling' ? 'destructive' : 'secondary'}>
              {stature.band_name} {TREND_ARROW[stature.trend] ?? ''}
            </Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {stature.headline && <p className="text-base italic">{stature.headline}</p>}
        <div className="flex items-baseline gap-2">
          <span className="text-3xl font-semibold">{stature.perceived_total}</span>
          <span className="text-muted-foreground">as the world reckons it</span>
        </div>
        <ul className="space-y-1">
          {STATURE_ROWS.map(({ key, label, hint }) => (
            <li key={key} className="flex items-baseline justify-between">
              <span>
                {label} <span className="text-xs text-muted-foreground">{hint}</span>
              </span>
              <span className="tabular-nums">{stature[key] as number}</span>
            </li>
          ))}
          {stature.crisis_penalty > 0 && (
            <li className="flex items-baseline justify-between">
              <span>Open troubles</span>
              <span className="tabular-nums text-destructive">-{stature.crisis_penalty}</span>
            </li>
          )}
        </ul>
        <p className="text-muted-foreground">
          <LabelParts>
            {stature.realm_rank != null && stature.realm_cohort_size != null && (
              <>
                {ordinal(stature.realm_rank)} of {stature.realm_cohort_size} polities of the realm
              </>
            )}
            {stature.prestige_rank != null && (
              <>prestige rank {stature.prestige_rank} among all companies and houses</>
            )}
          </LabelParts>
        </p>
      </CardContent>
    </Card>
  );
}

function ordinal(n: number): string {
  const rem10 = n % 10;
  const rem100 = n % 100;
  if (rem10 === 1 && rem100 !== 11) return `${n}st`;
  if (rem10 === 2 && rem100 !== 12) return `${n}nd`;
  if (rem10 === 3 && rem100 !== 13) return `${n}rd`;
  return `${n}th`;
}

function HouseSection({ orgId, house }: { orgId: number; house: HouseDetail }) {
  const { data: feed = [] } = useHouseFeedQuery(orgId, true);

  return (
    <div className="space-y-4">
      {house.stature && <StatureCard stature={house.stature} />}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">
            {/* The family page (#4209): the public face of the house's people. */}
            House of <Link to={urls.family(house.family_id)}>{house.family_name}</Link>
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {house.open_crises.length > 0 && (
            <div className="space-y-2">
              {house.open_crises.map((crisis) => (
                <CrisisCard key={crisis.id} orgId={orgId} crisis={crisis} />
              ))}
            </div>
          )}
          {house.patron && (
            <p>
              <span className="text-muted-foreground">Patron:</span>{' '}
              {house.patron.codex_entry_id != null ? (
                <Link to={urls.codexEntry(house.patron.codex_entry_id)} className="underline">
                  {house.patron.being_name}
                </Link>
              ) : (
                house.patron.being_name
              )}
            </p>
          )}
          {house.facets.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {house.facets.map((aspect) => {
                const badge = (
                  <Badge variant="secondary" title={aspect.description}>
                    {aspect.definition}: {aspect.option}
                  </Badge>
                );
                const key = `${aspect.definition}-${aspect.option}`;
                // A pick that IS a god, a totem or a lore entry opens it (#4205).
                return aspect.target_entry_id != null ? (
                  <Link key={key} to={urls.codexEntry(aspect.target_entry_id)}>
                    {badge}
                  </Link>
                ) : (
                  <span key={key}>{badge}</span>
                );
              })}
            </div>
          )}
          {house.features.length > 0 && (
            <div>
              <h3 className="mb-1 font-semibold">Ways of the House</h3>
              <ul className="space-y-1">
                {house.features.map((feature) => (
                  <li key={feature.slug}>
                    <span className="font-medium">{feature.name}</span>{' '}
                    <span className="text-muted-foreground">- {feature.description}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {house.observances.length > 0 && (
            <div>
              <h3 className="mb-1 font-semibold">Days of Remembrance</h3>
              <ul className="space-y-1">
                {house.observances.map((day) => (
                  <li key={`${day.ic_month}-${day.ic_day}-${day.name}`}>
                    <LabelParts>
                      <span className="font-medium">{day.name}</span>
                      <span className="text-muted-foreground">{day.when}</span>
                    </LabelParts>
                    {day.lore && <p className="text-muted-foreground">{day.lore}</p>}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {house.liege_name && (
            <p>
              <span className="text-muted-foreground">Sworn to</span> {house.liege_name}
            </p>
          )}
          {house.vassal_names.length > 0 && (
            <p>
              <span className="text-muted-foreground">Vassals:</span>{' '}
              {house.vassal_names.join(', ')}
            </p>
          )}
          {house.titles.length > 0 && (
            <div>
              <h3 className="mb-1 font-semibold">Titles</h3>
              <ul className="space-y-1">
                {house.titles.map((title) => (
                  <li key={title.id} className="flex items-baseline justify-between">
                    <span>
                      {title.name}
                      <Badge variant="outline" className="ml-2 text-xs">
                        {title.tier}
                      </Badge>
                    </span>
                    <span className="text-muted-foreground">
                      {title.holder_name || (title.is_claimable ? 'vacant: claimable' : 'vacant')}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {house.domains.length > 0 && (
            <div>
              <h3 className="mb-1 font-semibold">Domains</h3>
              <ul className="space-y-1">
                {house.domains.map((domain) => (
                  <li key={domain.name} className="flex items-baseline justify-between">
                    <span>{domain.name}</span>
                    <span className="text-muted-foreground">
                      <LabelParts>
                        <>pop {domain.population}</>
                        <>prosperity {domain.prosperity}</>
                        <>unrest {domain.unrest}</>
                      </LabelParts>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-lg">House Tidings</CardTitle>
        </CardHeader>
        <CardContent>
          {feed.length === 0 ? (
            <p className="text-sm text-muted-foreground">No news yet.</p>
          ) : (
            <ul className="space-y-1 text-sm">
              {feed.map((item) => (
                <li key={`${item.kind}-${item.subject}-${item.headline}`}>
                  <Badge variant={item.kind === 'scandal' ? 'destructive' : 'secondary'}>
                    {item.category}
                  </Badge>{' '}
                  <span className="font-medium">{item.subject}</span>: {item.headline}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

const DIRECTION_LABEL: Record<StandingDeclaration['direction'], string> = {
  favor: 'Favored',
  disfavor: 'Disfavored',
};

/** Standing/History panel (#3290): the org's public favor/disfavor record + a
 * declare affordance for the viewer's own persona, when its rank in this org
 * carries `can_declare_standing`. */
function StandingSection({ orgId, orgName }: { orgId: number; orgName: string }) {
  const { data: declarations = [], isLoading } = useStandingDeclarationsQuery(orgId);

  const { entry } = useBrowsingIdentity();
  const characterId = entry?.character_id ?? null;
  const { data: myMemberships = [] } = useOrganizationMembershipsQuery(true);
  const canDeclare = useMemo(
    () =>
      myMemberships.some((m) => m.organization === orgId && m.rank?.can_declare_standing === true),
    [myMemberships, orgId]
  );

  const renderDeclarations = () => {
    if (isLoading) {
      return <Skeleton className="h-4 w-40" />;
    }
    if (declarations.length === 0) {
      return <p className="text-sm text-muted-foreground">No standing has been declared.</p>;
    }
    return (
      <ul className="space-y-2 text-sm">
        {declarations.map((d) => (
          <li key={d.id} className="space-y-0.5">
            <div className="flex items-center gap-2">
              <Badge variant={d.direction === 'favor' ? 'secondary' : 'destructive'}>
                {DIRECTION_LABEL[d.direction]}
              </Badge>
              <span className="font-medium">{d.target_persona_name}</span>
              <span className="text-muted-foreground">by {d.declared_by_persona_name}</span>
            </div>
            <p className="text-muted-foreground">{d.citation}</p>
          </li>
        ))}
      </ul>
    );
  };

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="text-lg">Standing Declarations</CardTitle>
          {canDeclare && characterId !== null && (
            <DeclareStandingDialog
              organizationId={orgId}
              organizationName={orgName}
              characterId={characterId}
            >
              <Button size="sm" variant="outline">
                Declare Standing
              </Button>
            </DeclareStandingDialog>
          )}
        </div>
      </CardHeader>
      <CardContent>{renderDeclarations()}</CardContent>
    </Card>
  );
}

/** Resolves the org's board and renders it once loaded (#3286); silent when absent
 * (a non-member sees nothing — the API gates read access server-side).
 *
 * `characterId` arrives as a prop, not a redux read here — mirrors every
 * other OrgPage panel (props / react-query only), keeps `OrgPageInner`
 * redux-free so its unit tests render without a store `<Provider>`, and
 * matches `RoomPanel`'s convention of taking the active character as a prop
 * from its caller rather than reading the store itself. */
function OrgBoardSection({ orgId, characterId }: { orgId: number; characterId?: number | null }) {
  const { data: board } = useBoardForOrgQuery(orgId);
  if (!board) return null;
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-lg">{board.name}</CardTitle>
      </CardHeader>
      <CardContent className="p-0">
        <BoardPanel boardId={board.id} boardName={board.name} characterId={characterId} />
      </CardContent>
    </Card>
  );
}

export function OrgPageInner({
  orgId,
  characterId = null,
}: {
  orgId: number;
  /** The active puppet's ObjectDB/CharacterSheet pk; posting on the Board tab
   * is disabled without one. Only the route-level `OrgPage` export resolves
   * this (from redux) — direct callers (tests) default to null/read-only. */
  characterId?: number | null;
}) {
  const { data: org, isLoading, isError } = useOrganizationQuery(orgId);

  if (isLoading) return <OrgSkeleton />;

  if (isError || !org) {
    return <MembersOnlyCard />;
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="pb-3">
          <div className="flex items-center gap-3">
            <CardTitle className="text-xl">{org.name}</CardTitle>
            <Badge variant="outline">{org.org_type_name}</Badge>
          </div>
        </CardHeader>
        <CardContent className="space-y-2">
          <p className="text-sm text-muted-foreground">{org.society_name}</p>
          {org.words && <p className="text-sm italic">&ldquo;{org.words}&rdquo;</p>}
          {org.colors && (
            <p className="text-sm">
              <span className="text-muted-foreground">Colors:</span> {org.colors}
            </p>
          )}
          {org.sigil_description && (
            <p className="text-sm">
              <span className="text-muted-foreground">Sigil:</span> {org.sigil_description}
            </p>
          )}
          {org.description && <p className="text-sm">{org.description}</p>}
          {org.ranks.length > 0 && (
            <div className="flex flex-wrap gap-2 pt-2">
              {org.ranks.map((rank) => (
                <Badge key={rank.id} variant="secondary" className="text-xs">
                  {rank.name}
                </Badge>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
      {org.house && <HouseSection orgId={orgId} house={org.house} />}
      <StandingSection orgId={orgId} orgName={org.name} />
      <AppealsPanel orgId={orgId} />
      <OperationsSection orgId={orgId} />
      <OrgBoardSection orgId={orgId} characterId={characterId} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page export
// ---------------------------------------------------------------------------

/** Resolves this tab's browsing identity (#3479) to an ObjectDB pk for the
 * Board tab's post/remove affordance. Lives only in the route-level export
 * below; `OrgPageInner` itself stays redux-free. */
function useActiveCharacterId(): number | null {
  const { entry } = useBrowsingIdentity();
  return entry?.character_id ?? null;
}

export function OrgPage() {
  const { id = '' } = useParams<{ id: string }>();
  const orgId = parseInt(id, 10);
  const characterId = useActiveCharacterId();

  if (isNaN(orgId) || orgId <= 0) {
    return (
      <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <MembersOnlyCard />
      </div>
    );
  }

  return (
    <div className="container mx-auto px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <ErrorBoundary>
        <OrgPageInner orgId={orgId} characterId={characterId} />
      </ErrorBoundary>
    </div>
  );
}

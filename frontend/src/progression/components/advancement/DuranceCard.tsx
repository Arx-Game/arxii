/**
 * DuranceCard (#3045) — the Ritual of the Durance readiness hub.
 *
 * Status: GET /api/progression/durance/status/ (DuranceStatusView) — mirrors
 * telnet `durance status` exactly (same selectors/services), no wider read
 * (#3045 spec's "Verified leak analysis": no wider serializer than telnet's
 * own output).
 *
 * Intent declare/clear reuses the EXISTING PathIntent seam (#954 —
 * `usePathIntent`/`useDeclarePathIntent`/`useClearPathIntent`,
 * `@/magic/queries`) against THIS card's own `eligible_paths` list — NOT
 * `useNextPathOptions`, which is a materially different, unfiltered-by-stage
 * query (see `world/progression/selectors.py`'s `eligible_advanced_paths_for`
 * vs `next_path_options`).
 *
 * The rite itself is opened and played in the room (`RoomRituals`).
 */

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useClearPathIntent, useDeclarePathIntent, usePathIntent } from '@/magic/queries';
import { useDuranceStatusQuery } from '@/progression/queries';

interface DuranceCardProps {
  characterId: number;
}

export function DuranceCard({ characterId }: DuranceCardProps) {
  const { data: status, isLoading, error } = useDuranceStatusQuery();
  const { data: intentData } = usePathIntent(characterId);
  const declareIntent = useDeclarePathIntent();
  const clearIntent = useClearPathIntent();

  const declaredPathId = intentData?.intent?.intended_path.id ?? null;
  const gate = status?.unlock_gate ?? null;

  // Takes the gate rather than reading `status`: the call site is inside a
  // `{status && ...}` guard, and TypeScript does not flow that narrowing into a
  // closure declared above it.
  const renderUnlockStatus = (gate: NonNullable<NonNullable<typeof status>['unlock_gate']>) => {
    if (gate.purchased) {
      return 'purchased';
    }
    if (gate.xp_cost === 0) {
      return (
        <Badge variant="outline" data-testid="durance-cost-unset">
          Cost unset
        </Badge>
      );
    }
    return `not purchased (cost ${gate.xp_cost} XP)`;
  };

  return (
    <Card data-testid="durance-card">
      <CardHeader>
        <CardTitle className="text-base">Durance</CardTitle>
        {status && (
          <CardDescription>
            Level {status.level}, seeking {status.target_level}
          </CardDescription>
        )}
      </CardHeader>
      <CardContent className="space-y-3">
        {isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
        {error && <p className="text-sm text-destructive">Failed to load Durance status.</p>}

        {status?.is_tier_boundary && (
          <p className="text-sm" data-testid="durance-tier-boundary">
            The next level is reached through Audere Majora, not the Durance.
          </p>
        )}

        {status && !status.is_tier_boundary && (
          <>
            {/* With nothing to buy the server sends no cost, so no XP line (#5338). */}
            {!gate?.advancement_authored ? (
              <p className="text-sm text-muted-foreground" data-testid="durance-no-unlock-gate">
                {gate && !gate.has_class_level
                  ? 'You have no class level to advance.'
                  : `No advancement to level ${status.target_level} yet.`}
              </p>
            ) : (
              <div className="space-y-1 rounded-lg border p-3" data-testid="durance-unlock-gate">
                {gate.ready ? (
                  <p className="font-medium text-green-600" data-testid="durance-ready">
                    Ready to advance to level {status.target_level}.
                  </p>
                ) : (
                  <>
                    <p className="font-medium">Not yet ready:</p>
                    {gate.failed_requirements.map((reason) => (
                      <p key={reason} className="text-sm text-muted-foreground">
                        {reason}
                      </p>
                    ))}
                  </>
                )}
                {/* A div, not a p: the status can be a Badge, which is a div. */}
                <div className="text-sm text-muted-foreground">
                  XP unlock: {renderUnlockStatus(gate)}
                </div>
              </div>
            )}

            {status.eligible_paths.length > 0 && (
              <div className="space-y-1">
                <p className="text-sm font-medium">Eligible paths at this stage</p>
                <div className="flex flex-wrap gap-1.5">
                  {status.eligible_paths.map((p) => (
                    <Button
                      key={p.id}
                      variant={p.id === declaredPathId ? 'default' : 'outline'}
                      size="sm"
                      disabled={declareIntent.isPending}
                      onClick={() => declareIntent.mutate({ characterId, pathId: p.id })}
                      data-testid={`durance-path-${p.id}`}
                    >
                      {p.name}
                      {p.id === declaredPathId && ' (declared)'}
                    </Button>
                  ))}
                  {declaredPathId !== null && (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={clearIntent.isPending}
                      onClick={() => clearIntent.mutate(characterId)}
                      data-testid="durance-clear-intent"
                    >
                      Clear
                    </Button>
                  )}
                </div>
              </div>
            )}

            <p className="text-sm text-muted-foreground" data-testid="durance-site-status">
              {status.site_present ? 'A Durance training site is here.' : 'No training site here.'}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  );
}

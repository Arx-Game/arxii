/**
 * ReclamationPage (#2368) — stolen-property claims: file at discovery, work the
 * trace hop by hop, then choose the recovery route (lawful seizure vs steal-back).
 *
 * Self-only surface; the current holder is never notified a claim exists.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import {
  advanceTrace,
  fetchClaimable,
  fetchMyClaims,
  fileClaim,
  reportClaim,
  takeBack,
  type ReclamationClaimRow,
} from '@/reclamation/api';
import { inventoryKeys } from '@/inventory/hooks/useInventory';
import { readAgain } from '@/lib/readAgain';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';

const OPEN_STATUS = 'open';

function ClaimCard({ claim }: { claim: ReclamationClaimRow }) {
  const qc = useQueryClient();
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['reclamation'] }).catch(() => {});
  };
  // Each reads the claims again after a refusal too: a claim whose item came home ends then.
  const advance = useMutation({ mutationFn: () => advanceTrace(claim.id), onSettled: invalidate });
  const report = useMutation({ mutationFn: () => reportClaim(claim.id), onSettled: invalidate });
  const steal = useMutation({
    mutationFn: () => takeBack(claim.id),
    // The item is in the claimant's pack now (#5775).
    onSuccess: () => readAgain(qc, inventoryKeys.all),
    onSettled: invalidate,
  });
  const isOpen = claim.status === OPEN_STATUS;

  return (
    <Card data-testid="claim-card">
      <CardHeader>
        <CardTitle className="flex items-center justify-between text-base">
          <span>{claim.item_name}</span>
          <span className="section-label font-normal">{claim.status_display}</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {claim.steps.length > 0 && (
          <ol className="space-y-1 text-sm text-muted-foreground">
            {claim.steps.map((step) => (
              <li key={step.position}>
                {step.position}. {step.revealed_text}
              </li>
            ))}
          </ol>
        )}
        {isOpen && !claim.trace_complete && (
          <p className="text-sm text-muted-foreground">The trace is not finished.</p>
        )}
        {isOpen && claim.trace_complete && <p className="text-sm font-medium">Trace complete.</p>}
        {isOpen && (
          <div className="flex flex-wrap gap-2">
            {!claim.trace_complete && (
              <Button
                size="sm"
                variant="outline"
                disabled={advance.isPending}
                onClick={() => advance.mutate()}
                title="A botched attempt stops the trace for a while."
              >
                Follow the trail
              </Button>
            )}
            {claim.trace_complete && (
              <>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={report.isPending}
                  onClick={() => report.mutate()}
                >
                  Report to the authorities
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={steal.isPending}
                  onClick={() => steal.mutate()}
                  title="Not a crime, but getting caught may complicate things."
                >
                  Steal it back
                </Button>
              </>
            )}
          </div>
        )}
        {(advance.isError || report.isError || steal.isError) && (
          <p className="text-sm text-destructive">
            {[advance.error, report.error, steal.error]
              .filter((e): e is Error => e instanceof Error)
              .map((e) => e.message)
              .join(' ')}
          </p>
        )}
        {advance.data?.chilled && (
          <p className="text-sm text-muted-foreground">The trail has gone cold. Try again later.</p>
        )}
        {report.data?.reported && (
          <p className="text-sm text-muted-foreground">
            Report filed. The holder now risks a charge for receiving stolen goods.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

export function ReclamationPage() {
  const qc = useQueryClient();
  const { data: claims = [], isLoading: claimsLoading } = useQuery({
    queryKey: ['reclamation', 'claims'],
    queryFn: fetchMyClaims,
  });
  const { data: claimable = [], isLoading: claimableLoading } = useQuery({
    queryKey: ['reclamation', 'claimable'],
    queryFn: fetchClaimable,
  });
  const file = useMutation({
    mutationFn: fileClaim,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['reclamation'] }).catch(() => {});
    },
  });

  if (claimsLoading || claimableLoading) {
    return <p className="p-8 text-muted-foreground">Loading…</p>;
  }

  return (
    <div className="container mx-auto max-w-3xl space-y-6 px-4 py-8">
      <h1 className="text-2xl font-bold">Stolen Property</h1>

      {claimable.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Unfiled thefts</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {claimable.map((row) => (
              <div
                key={row.item}
                className="flex items-center justify-between text-sm"
                data-testid="claimable-row"
              >
                <span>{row.item_name}</span>
                <Button
                  size="sm"
                  variant="outline"
                  disabled={file.isPending}
                  onClick={() => file.mutate(row.item)}
                >
                  File claim
                </Button>
              </div>
            ))}
            {file.isError && file.error instanceof Error && (
              <p className="text-sm text-destructive">{file.error.message}</p>
            )}
          </CardContent>
        </Card>
      )}

      {claims.length === 0 && claimable.length === 0 ? (
        <p className="text-muted-foreground" data-testid="reclamation-empty">
          No known thefts.
        </p>
      ) : (
        claims.map((claim) => <ClaimCard key={claim.id} claim={claim} />)
      )}
    </div>
  );
}

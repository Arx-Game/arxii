/**
 * StatusPanel — qualitative status card stack on the game rail's Status tab (#1446).
 *
 * DESIGN RULING: "The sheet describes; the scene does" — this panel is read-only
 * status; no spend/use buttons for health, stamina (fatigue), or anima, which
 * render as WORDS only (wound description, fatigue zone names, anima band) —
 * never the numeric StatBar used on the character sheet. Coins and Action
 * Points are currencies, so numbers are fine for those two lines.
 *
 * EXCEPTION (#1909): the Withdraw control on the coin line is a deliberate,
 * narrow carve-out — converting ledger coppers into a carriable loose-coin
 * cache is itself a physical-world act (a coin item lands in your hands),
 * not a spend/use ability. The ruling above still holds everywhere else.
 *
 * EXCEPTION (#5381): Rest, Sleep and Wake sit under the fatigue line. They are things
 * the character does in the world, as taking a breath is, not a spend of a pool from a
 * sheet: Rest costs action points (the cost is the server's, `rest_ap_cost` on the vitals
 * payload) and wipes fatigue, Sleep puts the character to sleep (the first Sleep of an
 * in-character day wipes fatigue, outside a fight) and Wake ends it. Each is dispatched
 * for this tab's character over its socket, and the server's own line for the outcome
 * (a refusal included: not at home, in a fight, too few action points) is shown under
 * them. Rest and Wake also write it in the feed. Nothing here says which of the three
 * applies: the page is not told whether the character is asleep or whether the day's Sleep
 * has been used.
 *
 * Mirrors VitalsPanel's null-on-403/404 behavior: when the vitals query yields
 * null (viewer doesn't own this character), the whole panel renders nothing.
 */

import { useCallback, useRef, useState } from 'react';
import { LabelParts } from '@/components/LabelParts';
import { useQueryClient } from '@tanstack/react-query';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { RestButton } from '@/fatigue/components/RestButton';
import { cn } from '@/lib/utils';
import { formatCoppers, parseCoppers } from '@/lib/currency';
import { addFeedNote } from '@/store/gameSlice';
import { useAppDispatch } from '@/store/hooks';
import { useActionResult } from '@/hooks/actionResultBus';
import type { ActionResultPayload } from '@/hooks/types';
import { useGameSocket } from '@/hooks/useGameSocket';
import { useCharacterAnima, useCharacterResonances } from '@/magic/queries';
import { useCharacterVitalsQuery } from '@/vitals/vitalsQueries';
import type { CharacterStatus } from '@/vitals/vitalsQueries';
import type { MyRosterEntry } from '@/roster/types';
import { useActionPoints, useCharacterPurse } from '../queries';

const STATUS_BADGE_CLASSES: Record<CharacterStatus, string> = {
  alive: 'bg-green-100 text-green-800 border-green-300',
  dying: 'bg-red-100 text-red-800 border-red-300',
  incapacitated: 'bg-amber-100 text-amber-800 border-amber-300',
  dead: 'bg-slate-200 text-slate-700 border-slate-400',
  unknown: 'bg-slate-100 text-slate-600 border-slate-300',
};

const ZONE_BADGE_CLASSES: Record<string, string> = {
  fresh: 'bg-green-100 text-green-800 border-green-300',
  strained: 'bg-yellow-100 text-yellow-800 border-yellow-300',
  tired: 'bg-orange-100 text-orange-800 border-orange-300',
  overexerted: 'bg-red-100 text-red-800 border-red-300',
  exhausted: 'bg-red-200 text-red-900 border-red-400',
};

const FATIGUE_POOL_LABELS = {
  physical: 'Physical',
  social: 'Social',
  mental: 'Mental',
} as const;

type Recovery = 'rest' | 'sleep' | 'wake';

interface StatusPanelProps {
  characterId: number;
  /** Active puppet name — required to dispatch Withdraw; the coin line is
   * read-only display without it. */
  characterName?: MyRosterEntry['name'];
}

export function StatusPanel({ characterId, characterName }: StatusPanelProps) {
  const { data: vitals, isLoading } = useCharacterVitalsQuery(characterId);
  const { data: anima } = useCharacterAnima(characterId);
  const { data: resonances = [] } = useCharacterResonances(characterId);
  const { data: purse } = useCharacterPurse(characterId);
  const { data: actionPoints } = useActionPoints(characterId);
  const { executeAction } = useGameSocket();
  const queryClient = useQueryClient();
  const dispatch = useAppDispatch();

  const [withdrawText, setWithdrawText] = useState('');
  // The server's line for the last Rest, Sleep or Wake (#5381). The result bus carries
  // every action's result with nothing to say which action it answers, so the panel
  // takes the first one to arrive after its own press.
  const awaitingRecovery = useRef<Recovery | null>(null);
  const [recoveryLine, setRecoveryLine] = useState<{ text: string; refused: boolean } | null>(null);

  // Withdraw/deposit/give-coins all land through the websocket action
  // dispatcher — invalidate the purse read on any successful action so the
  // balance stays live without a dedicated per-action payload shape.
  const handleActionResult = useCallback(
    (payload: ActionResultPayload) => {
      if (awaitingRecovery.current) {
        const action = awaitingRecovery.current;
        awaitingRecovery.current = null;
        setRecoveryLine(
          payload.message ? { text: payload.message, refused: !payload.success } : null
        );
        // Falling asleep already has a line in the feed: the Sleeping condition's own.
        if (action !== 'sleep' && payload.success && payload.message && characterName) {
          dispatch(
            addFeedNote({
              character: characterName,
              note: {
                kind: 'system',
                content: payload.message,
                timestamp: new Date().toISOString(),
              },
            })
          );
        }
      }
      if (!payload.success) return;
      queryClient.invalidateQueries({ queryKey: ['status', 'purse', characterId] }).catch(() => {});
      queryClient
        .invalidateQueries({ queryKey: ['character-vitals', characterId] })
        .catch(() => {});
      // A Rest spends action points.
      queryClient
        .invalidateQueries({ queryKey: ['status', 'action-points', characterId] })
        .catch(() => {});
    },
    [characterId, characterName, dispatch, queryClient]
  );
  useActionResult(handleActionResult);

  const handleRecovery = useCallback(
    (action: Recovery) => {
      if (!characterName) return;
      setRecoveryLine(null);
      awaitingRecovery.current = executeAction(characterName, action, {}) ? action : null;
    },
    [characterName, executeAction]
  );

  const handleWithdraw = useCallback(() => {
    if (!characterName) return;
    const amount = parseCoppers(withdrawText);
    if (amount == null) return;
    if (executeAction(characterName, 'withdraw_coins', { amount })) setWithdrawText('');
  }, [characterName, executeAction, withdrawText]);

  const handleTakeBreath = useCallback(() => {
    if (!characterName) return;
    executeAction(characterName, 'take_breath', {});
  }, [characterName, executeAction]);

  if (isLoading) {
    return (
      <Card data-testid="status-panel-loading">
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Status</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-full" />
        </CardContent>
      </Card>
    );
  }

  if (!vitals) return null;

  const animaBand = anima?.band;

  return (
    <Card data-testid="status-panel">
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="text-base">Status</CardTitle>
          <Badge
            variant="outline"
            className={cn('capitalize', STATUS_BADGE_CLASSES[vitals.status])}
          >
            {vitals.status}
          </Badge>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <section aria-label="Condition" className="space-y-1">
          <p className="text-sm text-muted-foreground">
            {vitals.wound_description || 'No wounds.'}
          </p>
        </section>

        {vitals.held_breath.length > 0 && (
          <section aria-label="Breath" className="space-y-1.5">
            <p className="text-sm font-medium">Holding breath</p>
            <ul className="space-y-0.5 text-sm text-muted-foreground">
              {vitals.held_breath.map((held) => (
                <li key={held.name}>
                  <LabelParts>
                    {held.name}
                    {held.rounds_remaining != null && `${held.rounds_remaining} rounds left`}
                  </LabelParts>
                </li>
              ))}
            </ul>
            {characterName && (
              <Button size="sm" variant="outline" onClick={handleTakeBreath}>
                Take a breath
              </Button>
            )}
          </section>
        )}

        <section aria-label="Fatigue" className="space-y-2">
          <p className="text-sm font-medium">Fatigue</p>
          <div className="flex flex-wrap gap-2">
            {(['physical', 'social', 'mental'] as const).map((pool) => (
              <Badge
                key={pool}
                variant="outline"
                className={cn('text-xs capitalize', ZONE_BADGE_CLASSES[vitals.fatigue[pool].zone])}
              >
                {FATIGUE_POOL_LABELS[pool]}: {vitals.fatigue[pool].zone}
              </Badge>
            ))}
          </div>
          {characterName && (
            <div className="flex flex-wrap items-center gap-1.5">
              <RestButton cost={vitals.rest_ap_cost} onRest={() => handleRecovery('rest')} />
              <Button size="sm" variant="outline" onClick={() => handleRecovery('sleep')}>
                Sleep
              </Button>
              <Button size="sm" variant="outline" onClick={() => handleRecovery('wake')}>
                Wake
              </Button>
            </div>
          )}
          {recoveryLine && (
            <p
              role={recoveryLine.refused ? 'alert' : 'status'}
              className={cn(
                'text-sm',
                recoveryLine.refused ? 'text-destructive' : 'text-muted-foreground'
              )}
            >
              {recoveryLine.text}
            </p>
          )}
        </section>

        {animaBand && (
          <section aria-label="Anima" className="space-y-1">
            <p className="text-sm font-medium">Anima</p>
            <Badge variant="outline" className="text-xs capitalize">
              {animaBand}
            </Badge>
          </section>
        )}

        <section aria-label="Resonances" className="space-y-1">
          <p className="text-sm font-medium">Resonances</p>
          {resonances.length === 0 ? (
            <p className="text-sm text-muted-foreground">No resonances yet.</p>
          ) : (
            <ul className="space-y-0.5 text-sm text-muted-foreground">
              {resonances.map((resonance) => (
                <li key={resonance.id}>{resonance.resonance_name}</li>
              ))}
            </ul>
          )}
        </section>

        <section aria-label="Purse" className="space-y-1.5">
          <p className="text-sm font-medium">Coin</p>
          <p className="text-sm text-muted-foreground">
            {purse ? formatCoppers(purse.balance ?? 0) : 'Unknown.'}
          </p>
          {purse && characterName && (
            <div className="flex items-center gap-1.5">
              <Input
                value={withdrawText}
                onChange={(e) => setWithdrawText(e.target.value)}
                placeholder="1g 2s 3c"
                aria-label="Amount to withdraw"
                className="h-8 text-xs"
              />
              <Button
                size="sm"
                variant="outline"
                onClick={handleWithdraw}
                disabled={parseCoppers(withdrawText) == null}
              >
                Withdraw
              </Button>
            </div>
          )}
        </section>

        <section aria-label="Action Points" className="space-y-1">
          <p className="text-sm font-medium">Action Points</p>
          <p className="text-sm text-muted-foreground">
            {actionPoints ? (
              <>
                {actionPoints.current} of {actionPoints.effective_maximum} this week
                {actionPoints.banked > 0 && ` (+${actionPoints.banked} banked)`}
              </>
            ) : (
              'Unknown.'
            )}
          </p>
        </section>
      </CardContent>
    </Card>
  );
}

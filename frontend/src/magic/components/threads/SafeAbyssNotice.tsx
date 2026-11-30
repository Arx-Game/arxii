/**
 * SafeAbyssNotice - the safe amount of the Abyss for a cast, shown with the burn rows (#5347).
 *
 * The warning appears only past safe. In a fight nobody can die in, one line says the
 * surplus costs nothing extra in its place.
 */

import type { SafeAmount } from '../../types';

export interface SafeAbyssNoticeProps {
  safe: SafeAmount;
}

export function SafeAbyssNotice({ safe }: SafeAbyssNoticeProps) {
  const fromThreads = Math.max(safe.safe - safe.spare_control, 0);
  const pastSafe = safe.surplus > 0;
  const waiverApplies = safe.waived && safe.abyss_reached > safe.safe;
  return (
    <div className="space-y-1" data-testid="safe-abyss">
      <div className="flex items-baseline justify-between border-t border-border/50 pt-1.5">
        <span className="text-xs font-semibold">Safe Abyss for this cast</span>
        <span className="font-mono text-xs font-semibold" data-testid="safe-abyss-number">
          {safe.safe}
        </span>
      </div>
      <p className="text-[10px] text-muted-foreground" data-testid="safe-abyss-parts">
        {fromThreads} is the Abyss&apos;s {safe.thread_share_percent}% share of what is in your
        pulled threads. {safe.spare_control} more come from spare control.
      </p>
      {pastSafe && (
        <p
          className="rounded-md border border-amber-500/50 bg-amber-500/10 px-2.5 py-1.5 text-xs text-amber-900 dark:text-amber-200"
          role="alert"
          data-testid="safe-abyss-surplus"
        >
          <b className="text-amber-700 dark:text-amber-500">
            {safe.surplus} of the Abyss {safe.surplus === 1 ? 'is' : 'are'} past safe.
          </b>{' '}
          Past safe, the Abyss can spread into your aura, into your threads and into corruption.
          After the cast you roll to contain it. Even with anima to spare, past safe can cost you a
          control mishap.
        </p>
      )}
      {waiverApplies && (
        <p className="text-xs text-muted-foreground" data-testid="safe-abyss-waived">
          Nobody can die in this fight, so the Abyss past safe costs nothing extra. Usual corruption
          still applies.
        </p>
      )}
    </div>
  );
}

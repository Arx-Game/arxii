/**
 * SafeAbyssNotice - the warning under the burn rows when a cast is past the safe Abyss (#5347).
 *
 * The warning appears only past safe, and nothing is drawn otherwise; the slider carries the
 * safe mark. In a fight nobody can die in, one line says going past the safe margin costs
 * nothing more.
 */

import type { SafeAmount } from '../../types';

export interface SafeAbyssNoticeProps {
  safe: SafeAmount;
}

/**
 * The one "past the safe margin" warning. The burn rows show it for a surplus, and the power
 * preview shows it where a failed resist would force a place's Abyss into the cast (#5347),
 * since all of that is past the safe margin.
 */
export function PastSafeWarning() {
  return (
    <p
      className="rounded-md border border-amber-500/50 bg-amber-500/10 px-2.5 py-1.5 text-xs text-amber-900 dark:text-amber-200"
      role="alert"
      data-testid="safe-abyss-surplus"
    >
      <b className="text-amber-700 dark:text-amber-500">Past the safe margin.</b> This can cause
      mishaps and corruption.
    </p>
  );
}

export function SafeAbyssNotice({ safe }: SafeAbyssNoticeProps) {
  const pastSafe = safe.surplus > 0;
  const waiverApplies = safe.waived && safe.abyss_reached > safe.safe;
  if (!pastSafe && !waiverApplies) return null;
  return (
    <div className="space-y-1" data-testid="safe-abyss">
      {pastSafe && <PastSafeWarning />}
      {waiverApplies && (
        <p className="text-xs text-muted-foreground" data-testid="safe-abyss-waived">
          Nobody can die in this fight. Going past the safe margin costs nothing more.
        </p>
      )}
    </div>
  );
}

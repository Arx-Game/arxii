/**
 * KindledChip (#5347): how strongly a resonance is kindled, in the word staff wrote for it.
 */

import { kindledLabel, kindledWord } from '@/magic/kindled';

interface Props {
  strength: string;
  'data-testid'?: string;
}

export function KindledChip({ strength, 'data-testid': testId }: Props) {
  return (
    <span
      className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-full bg-orange-100 px-2 py-px text-xs font-semibold text-orange-700 dark:bg-orange-950 dark:text-orange-300"
      data-testid={testId}
      aria-label={kindledLabel(strength)}
    >
      <span
        aria-hidden="true"
        className="size-[7px] rounded-full bg-orange-600 dark:bg-orange-400"
      />
      {kindledWord(strength)}
    </span>
  );
}

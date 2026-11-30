/**
 * The header of one result against a place (#3771): what was done, and a pill naming how the
 * roll went, coloured by the result name that ends the pill's words.
 */
import { cn } from '@/lib/utils';

const GREEN = 'border-emerald-600/60 text-emerald-700 dark:text-emerald-300';
const AMBER = 'border-amber-600/60 text-amber-700 dark:text-amber-400';
const RED = 'border-red-600/60 text-red-700 dark:text-red-400';

/** The server's four result names. A name that ends another is listed after it. */
const RESULT_TONES: [string, string][] = [
  ['Critical Success', GREEN],
  ['Critical Failure', RED],
  ['Success', GREEN],
  ['Failure', AMBER],
];

export function PlaceResultHeader({ title, result }: { title: string; result: string }) {
  const tone = RESULT_TONES.find(([name]) => result.endsWith(name))?.[1];
  return (
    <span className="flex flex-wrap items-baseline justify-between gap-2">
      <b>{title}</b>
      <span className={cn('rounded-full border px-2 text-[11px] font-bold', tone)}>{result}</span>
    </span>
  );
}

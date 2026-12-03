/**
 * One highlighted "Set off" row (#4154): a label, a secondary line and a meta tag. The same
 * row serves as an action in the "Your action" list and as a choice in the cast target picker.
 */

import { cn } from '@/lib/utils';

export interface SetOffRowProps {
  label: string;
  /** Second line under the label; omitted when empty. */
  detail?: string;
  /** Right-hand tag. */
  meta: string;
  selected?: boolean;
  disabled?: boolean;
  title?: string;
  testId?: string;
  onSelect: () => void;
}

export function SetOffRow({
  label,
  detail,
  meta,
  selected = false,
  disabled = false,
  title,
  testId,
  onSelect,
}: SetOffRowProps) {
  return (
    <button
      type="button"
      disabled={disabled}
      title={title}
      aria-pressed={selected}
      onClick={onSelect}
      data-testid={testId}
      className={cn(
        'flex w-full items-start justify-between gap-2 rounded border px-2.5 py-1.5 text-left',
        'border-emerald-700 bg-emerald-50 dark:border-emerald-600/70 dark:bg-emerald-950/30',
        'transition-colors',
        'hover:border-emerald-600 disabled:cursor-not-allowed disabled:opacity-50 dark:hover:border-emerald-500',
        selected && 'ring-1 ring-emerald-600 dark:ring-emerald-400'
      )}
    >
      <span className="min-w-0">
        <span className="block text-xs font-medium">{label}</span>
        {detail ? (
          <span className="block text-[11px] text-emerald-800 dark:text-emerald-300">{detail}</span>
        ) : null}
      </span>
      <span className="whitespace-nowrap text-[10px] text-muted-foreground">{meta}</span>
    </button>
  );
}

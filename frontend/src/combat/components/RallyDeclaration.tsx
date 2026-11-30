/**
 * RallyDeclaration (#3381, #3771): the Rally on the combat turn. It takes only the social
 * action, so it sits beside the main action: an ally picker, the ally's resonances the Rally
 * may name (#5124), and the declare button. A declared Rally reads "Rally <ally>".
 */
import { CompulsionChosenLine, CompulsionMark, type Compulsion } from './CompulsionBanner';
import { RallyResonancePick } from './RallyResonancePick';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { cn } from '@/lib/utils';
import type { components } from '@/generated/api';
import type { Participant } from '../types';

type RallyResonanceChoice = components['schemas']['RallyResonanceChoice'];

interface Props {
  allies: Participant[];
  /** The picked ally's participant pk as a string; '' = none picked. */
  allyId: string;
  resonances: RallyResonanceChoice[];
  resonanceId: string;
  /** The ally this round's declared Rally is for, or null when none is declared. */
  declaredAlly: Participant | null;
  error: string | null;
  /** Every control is inert: locked, out of the declaring phase, or mid-dispatch. */
  disabled: boolean;
  /** Locked or out of phase, ignoring dispatch: drives the button's styling. */
  inactive: boolean;
  pending: boolean;
  compulsion: Compulsion | null;
  onAllyChange: (value: string) => void;
  onResonanceChange: (value: string) => void;
  onDeclare: () => void;
}

export function RallyDeclaration({
  allies,
  allyId,
  resonances,
  resonanceId,
  declaredAlly,
  error,
  disabled,
  inactive,
  pending,
  compulsion,
  onAllyChange,
  onResonanceChange,
  onDeclare,
}: Props) {
  const picked = allies.find((ally) => String(ally.id) === allyId);
  // The place condition a landed Rally would move on the ally being rallied, if any.
  const eases = (picked ?? declaredAlly)?.rally_eases ?? null;
  return (
    <div className="space-y-1.5">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Social action
      </p>
      {declaredAlly !== null && (
        <div
          className="rounded border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300"
          data-testid="rally-declared-badge"
        >
          Rally {declaredAlly.character_name}
        </div>
      )}
      {compulsion && declaredAlly !== null && (
        <CompulsionChosenLine compulsion={compulsion} actionKey="rally" />
      )}
      <CompulsionMark compulsion={compulsion} actionKey="rally">
        <div className="space-y-1.5" data-testid="rally-control">
          <p className="text-sm font-semibold" data-testid="rally-heading">
            {picked ? `Rally ${picked.character_name}` : 'Rally an ally'}
          </p>
          <Select value={allyId} onValueChange={onAllyChange} disabled={disabled}>
            <SelectTrigger data-testid="rally-ally-select" className="h-8 text-xs">
              <SelectValue placeholder="Choose an ally" />
            </SelectTrigger>
            <SelectContent>
              {allies.map((ally) => (
                <SelectItem key={ally.id} value={String(ally.id)}>
                  {ally.character_name}
                </SelectItem>
              ))}
              {allies.length === 0 && (
                <SelectItem value="__none__" disabled>
                  No allies available
                </SelectItem>
              )}
            </SelectContent>
          </Select>
          {resonances.length > 0 && (
            <RallyResonancePick
              allyName={picked?.character_name ?? ''}
              resonances={resonances}
              selectedId={resonanceId}
              onSelect={onResonanceChange}
              disabled={disabled}
            />
          )}
          <button
            type="button"
            disabled={disabled || allyId === ''}
            onClick={onDeclare}
            data-testid="rally-confirm-btn"
            className={cn(
              'w-full rounded-md border px-4 py-1.5 text-xs font-semibold transition-colors',
              'disabled:cursor-not-allowed disabled:opacity-50',
              inactive || allyId === ''
                ? 'border-border bg-muted text-muted-foreground'
                : 'border-emerald-500/60 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/20'
            )}
          >
            {pending ? 'Declaring rally…' : 'Declare Rally'}
          </button>
        </div>
      </CompulsionMark>
      {eases !== null && (
        <p className="text-xs text-muted-foreground" data-testid="rally-eases-hint">
          A Rally that lands also eases {eases} by one level.
        </p>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-destructive" data-testid="rally-error">
          {error}
        </p>
      )}
    </div>
  );
}

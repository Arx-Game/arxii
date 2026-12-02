import { useState } from 'react';
import { Swords, ChevronDown, ChevronUp } from 'lucide-react';
import type { ActionResultData } from '../actionTypes';
import { getOutcomeTextColor } from '../lib/outcomeColor';
import { ActionResultNotes } from './ActionResultNotes';
import { ContainmentPanel } from './ContainmentPanel';

interface Props {
  content: string;
  result: ActionResultData;
}

function getOutcomeColor(outcome: string | null | undefined): string {
  if (!outcome) return 'border-l-blue-500';
  const lower = outcome.toLowerCase();
  if (lower.includes('success') || lower.includes('triumph')) return 'border-l-green-500';
  if (lower.includes('fail') || lower.includes('disaster')) return 'border-l-red-500';
  if (lower.includes('partial') || lower.includes('mixed')) return 'border-l-yellow-500';
  return 'border-l-blue-500';
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function ActionResult({ content, result }: Props) {
  const [expanded, setExpanded] = useState(false);

  const checkOutcome = result.action_resolution.main_result?.check_outcome ?? null;
  const borderColor = getOutcomeColor(checkOutcome);
  const outcomeTextColor = getOutcomeTextColor(checkOutcome);
  const techniqueInfo = result.technique_result;
  const displayAction = result.action_key ?? 'Action';
  const displayTechnique = result.technique_name;

  return (
    <div className={`rounded-md border-l-4 ${borderColor} bg-muted/30 px-4 py-3`}>
      <div className="flex items-start gap-2">
        <Swords className="mt-0.5 h-4 w-4 shrink-0 text-purple-500" />
        <div className="flex-1">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold">{displayAction}</span>
            {displayTechnique && (
              <span className="text-xs text-muted-foreground">using {displayTechnique}</span>
            )}
            {checkOutcome && (
              <span className={`text-sm font-medium ${outcomeTextColor}`}>{checkOutcome}</span>
            )}
          </div>

          {techniqueInfo && (
            <div className="mt-1 text-sm text-muted-foreground">
              {techniqueInfo.anima_spent} anima spent
            </div>
          )}

          <div className="mt-1">
            <ActionResultNotes technique={techniqueInfo} animaRecovery={result.anima_recovery} />
          </div>

          <ContainmentPanel technique={techniqueInfo} />

          <button
            className="mt-1 flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? (
              <>
                <ChevronUp className="h-3 w-3" /> Hide details
              </>
            ) : (
              <>
                <ChevronDown className="h-3 w-3" /> Show details
              </>
            )}
          </button>

          {expanded && (
            <div className="mt-2 rounded border bg-background p-2 text-xs text-muted-foreground">
              <p className="font-mono">{content}</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

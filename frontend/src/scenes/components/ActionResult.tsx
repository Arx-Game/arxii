import { useState } from 'react';
import { Swords, ChevronDown, ChevronUp, Sparkles } from 'lucide-react';
import type { ActionResultData, AnimaRecoveryData } from '../actionTypes';
import { getOutcomeTextColor } from '../lib/outcomeColor';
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
// Anima Recovery Panel
// ---------------------------------------------------------------------------

function AnimaRecoveryPanel({ data }: { data: AnimaRecoveryData }) {
  return (
    <div
      className="mt-2 flex items-center gap-2 rounded-md bg-indigo-950/40 px-3 py-2 text-sm"
      data-testid="anima-recovery-panel"
    >
      <Sparkles className="h-4 w-4 shrink-0 text-indigo-400" />
      <span className="text-indigo-300">
        Recovered {data.recovered} anima
        {data.patron_bonus ? (
          <span className="text-indigo-200" data-testid="anima-patron-share">
            {' '}
            (+{data.patron_bonus} from {data.patron_name})
          </span>
        ) : null}
        {data.soulfray_reduced > 0 && (
          <span className="ml-2 text-emerald-400">· {data.soulfray_reduced} soulfray reduced</span>
        )}
        <span className="ml-2 text-muted-foreground">· Pool now {data.new_pool}</span>
      </span>
    </div>
  );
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
            <div className="mt-1 text-sm text-gray-400">
              <span>{techniqueInfo.anima_spent} anima spent</span>
              {techniqueInfo.soulfray_stage && (
                <span className="ml-2 text-amber-400">
                  Soulfray: {techniqueInfo.soulfray_stage}
                </span>
              )}
              {techniqueInfo.mishap_label && (
                <span className="ml-2 text-red-400">Mishap: {techniqueInfo.mishap_label}</span>
              )}
            </div>
          )}

          <ContainmentPanel technique={techniqueInfo} />

          {result.anima_recovery && <AnimaRecoveryPanel data={result.anima_recovery} />}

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

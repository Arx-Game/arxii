import { useState } from 'react';
import { Swords, ChevronDown, ChevronUp, Sparkles } from 'lucide-react';
import type { ActionResultData, AnimaRecoveryData } from '../actionTypes';

interface Props {
  content: string;
  actionKey?: string;
  techniqueName?: string;
  outcome?: string;
  result?: ActionResultData;
}

interface ParsedAction {
  actionName: string;
  techniqueName: string | null;
  outcomeName: string | null;
  consequenceLabel: string | null;
  rawContent: string;
}

/**
 * Parse the backend content format:
 * "[ActionKey] using TechniqueName -- OutcomeName (ConsequenceLabel)"
 */
export function parseActionContent(content: string): ParsedAction {
  // Peeled off one clause at a time rather than matched by a single pattern with
  // four optional lazy groups: that pattern backtracked super-linearly, and each
  // step here is anchored and independent.
  const bracket = /^\[([^\]]+)\]([\s\S]*)$/.exec(content);
  if (!bracket) {
    return {
      actionName: 'Action',
      techniqueName: null,
      outcomeName: null,
      consequenceLabel: null,
      rawContent: content,
    };
  }

  let rest = bracket[2].trim();

  // Trailing "(ConsequenceLabel)".
  let consequenceLabel: string | null = null;
  const open = rest.lastIndexOf('(');
  if (open !== -1 && rest.endsWith(')')) {
    // The label may not itself contain ')', matching what the [^)]+ this replaced
    // would accept - "((x))" is not a labelled tail.
    const label = rest.slice(open + 1, -1);
    if (label && !label.includes(')')) {
      consequenceLabel = label;
      rest = rest.slice(0, open).trim();
    }
  }

  // " -- OutcomeName".
  let outcomeName: string | null = null;
  const dash = rest.indexOf('--');
  if (dash !== -1) {
    outcomeName = rest.slice(dash + 2).trim() || null;
    rest = rest.slice(0, dash).trim();
  }

  // "using TechniqueName".
  let techniqueName: string | null = null;
  if (/^using\s/i.test(rest)) {
    techniqueName = rest.replace(/^using\s+/i, '').trim() || null;
  }

  return {
    actionName: bracket[1],
    techniqueName,
    outcomeName,
    consequenceLabel,
    rawContent: content,
  };
}

function getOutcomeColor(outcome: string | null | undefined): string {
  if (!outcome) return 'border-l-blue-500';
  const lower = outcome.toLowerCase();
  if (lower.includes('success') || lower.includes('triumph')) return 'border-l-green-500';
  if (lower.includes('fail') || lower.includes('disaster')) return 'border-l-red-500';
  if (lower.includes('partial') || lower.includes('mixed')) return 'border-l-yellow-500';
  return 'border-l-blue-500';
}

function getOutcomeTextColor(outcome: string | null | undefined): string {
  if (!outcome) return '';
  const lower = outcome.toLowerCase();
  if (lower.includes('success') || lower.includes('triumph')) return 'text-green-400';
  if (lower.includes('fail') || lower.includes('disaster')) return 'text-red-400';
  if (lower.includes('partial') || lower.includes('mixed')) return 'text-yellow-400';
  return '';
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
// Containment panel (#5347)
// ---------------------------------------------------------------------------

/**
 * What a cast's Abyss past the safe amount did: the sentence naming how far past safe she
 * pushed, the cast's power in one line, and a numbered line for each place the surplus landed.
 * The server writes every sentence; a cast with no containment lines shows nothing.
 */
function ContainmentPanel({
  lines,
  powerLine,
  outcome,
}: {
  lines: string[];
  powerLine?: string;
  outcome?: string;
}) {
  const [pushed, ...landed] = lines;
  return (
    <div
      className="mt-2 space-y-1 rounded-md border bg-background px-3 py-2 text-sm"
      data-testid="containment-panel"
    >
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Containment
      </p>
      {powerLine && <p data-testid="containment-power-line">{powerLine}</p>}
      <p data-testid="containment-pushed">{pushed}</p>
      {outcome && (
        <p data-testid="containment-outcome">
          <span className="text-xs text-muted-foreground">Containment roll: </span>
          <span className={`font-medium ${getOutcomeTextColor(outcome)}`}>{outcome}</span>
        </p>
      )}
      <p className="pt-1 text-xs font-semibold text-muted-foreground">
        What landed from the surplus
      </p>
      {landed.length > 0 ? (
        <ol className="list-decimal space-y-0.5 pl-5" data-testid="containment-landed">
          {landed.map((line, index) => (
            <li key={`${index}-${line}`}>{line}</li>
          ))}
        </ol>
      ) : (
        <p data-testid="containment-nothing-landed">Nothing landed from the surplus.</p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function ActionResult({ content, actionKey, techniqueName, outcome, result }: Props) {
  const [expanded, setExpanded] = useState(false);

  // Structured data path — used when the backend returns full resolution data
  if (result?.action_resolution) {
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

            {techniqueInfo?.containment_lines && techniqueInfo.containment_lines.length > 0 && (
              <ContainmentPanel
                lines={techniqueInfo.containment_lines}
                powerLine={techniqueInfo.power_line}
                outcome={techniqueInfo.containment_outcome}
              />
            )}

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

  // Legacy string-parsing path — used for older interactions stored as plain text
  const parsed = parseActionContent(content);

  const displayAction = actionKey || parsed.actionName;
  const displayTechnique = techniqueName || parsed.techniqueName;
  const displayOutcome = outcome || parsed.outcomeName;
  const borderColor = getOutcomeColor(displayOutcome);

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
          </div>

          {displayOutcome && (
            <p className="mt-1 text-sm">
              <span className="font-medium">{displayOutcome}</span>
              {parsed.consequenceLabel && (
                <span className="ml-1 text-muted-foreground">({parsed.consequenceLabel})</span>
              )}
            </p>
          )}

          {!parsed.outcomeName && !actionKey && <p className="mt-1 text-sm">{content}</p>}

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

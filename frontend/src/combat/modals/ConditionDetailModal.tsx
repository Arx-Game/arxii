/**
 * ConditionDetailModal — inner content for the `condition` deep link (#551).
 *
 * Renders ONLY the inner modal content (DialogHeader/DialogTitle + body). The
 * DeepLinkModalHost owns the Dialog + DialogContent wrapper, so every kind's
 * content shares one consistent dialog frame.
 *
 * Data source: useConditionInstance(id) → ConditionInstance serializer.
 */

import { DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { useConditionInstance } from '@/conditions/queries';

export interface ConditionDetailModalProps {
  id: number;
}

export function ConditionDetailModal({ id }: ConditionDetailModalProps) {
  const { data: condition, isLoading, isError } = useConditionInstance(id);

  if (isLoading) {
    return (
      <DialogHeader>
        <DialogTitle>Condition</DialogTitle>
        <DialogDescription data-testid="condition-modal-loading">Loading…</DialogDescription>
      </DialogHeader>
    );
  }

  if (isError || !condition) {
    return (
      <DialogHeader>
        <DialogTitle>Condition</DialogTitle>
        <DialogDescription data-testid="condition-modal-error">
          Failed to load condition.
        </DialogDescription>
      </DialogHeader>
    );
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{condition.name}</DialogTitle>
        {condition.stage_name && (
          <DialogDescription data-testid="condition-modal-stage">
            Stage: {condition.stage_name}
          </DialogDescription>
        )}
      </DialogHeader>

      <div className="space-y-2 text-sm" data-testid="condition-modal-body">
        <p className="text-muted-foreground">{condition.description}</p>
        {condition.source_description && (
          <p className="text-xs text-muted-foreground" data-testid="condition-modal-source">
            Source: {condition.source_description}
          </p>
        )}
        <SeverityMeter severity={condition.severity} scale={condition.severity_scale} />
        <dl className="grid grid-cols-2 gap-1 text-xs">
          {condition.stacks > 1 && (
            <>
              <dt className="text-muted-foreground">Stacks</dt>
              <dd className="text-right font-mono">
                {condition.stacks}
                {condition.max_stacks ? ` / ${condition.max_stacks}` : ''}
              </dd>
            </>
          )}
        </dl>
      </div>
    </>
  );
}

interface SeverityMeterProps {
  severity: number;
  scale: number;
}

/**
 * Severity as the struggle meter (#5353): Break Free, a Rally and treatment move it down,
 * and at zero she is free.
 */
function SeverityMeter({ severity, scale }: SeverityMeterProps) {
  const full = Math.max(scale, severity, 1);
  return (
    <div className="space-y-1 text-xs" data-testid="condition-modal-severity">
      <div className="flex justify-between">
        <span className="text-muted-foreground">Severity</span>
        <span className="font-mono">
          {severity} / {full}
        </span>
      </div>
      <meter
        aria-label="Severity"
        min={0}
        max={full}
        value={severity}
        className="block h-2 w-full appearance-none overflow-hidden rounded bg-muted [&::-moz-meter-bar]:rounded [&::-moz-meter-bar]:bg-destructive [&::-webkit-meter-bar]:h-2 [&::-webkit-meter-bar]:rounded [&::-webkit-meter-bar]:border-0 [&::-webkit-meter-bar]:bg-muted [&::-webkit-meter-even-less-good-value]:rounded [&::-webkit-meter-even-less-good-value]:bg-destructive [&::-webkit-meter-optimum-value]:rounded [&::-webkit-meter-optimum-value]:bg-destructive [&::-webkit-meter-suboptimum-value]:rounded [&::-webkit-meter-suboptimum-value]:bg-destructive"
      />
    </div>
  );
}

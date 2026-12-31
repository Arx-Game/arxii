/**
 * What a GM writes when they put something at stake (#6146): what it is, and what a win and a
 * loss lead to. Shared by the "Add stake" forms in `StakesPanel` and by a new beat's form, so
 * the outcomes are asked for before the beat is played.
 */

import { useId } from 'react';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import type { StakeRequestBody, StakeSeverity } from '../../types';
import { SUBJECT_KIND_LABELS } from '../SubjectRefFields';
import { SEVERITY_OPTIONS } from './constants';
import type { Outcomes, StakeDraft } from './stakeDraft';

interface OutcomeFieldsProps {
  value: Outcomes;
  onChange: (next: Outcomes) => void;
}

export function OutcomeFields({ value, onChange }: OutcomeFieldsProps) {
  const id = useId();
  return (
    <>
      <div className="space-y-1">
        <Label htmlFor={`${id}-win`}>If the players win</Label>
        <Textarea
          id={`${id}-win`}
          rows={2}
          value={value.win}
          onChange={(e) => onChange({ ...value, win: e.target.value })}
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor={`${id}-loss`}>If the players lose</Label>
        <Textarea
          id={`${id}-loss`}
          rows={2}
          value={value.loss}
          onChange={(e) => onChange({ ...value, loss: e.target.value })}
        />
      </div>
    </>
  );
}

interface StakeDraftFieldsProps {
  value: StakeDraft;
  onChange: (next: StakeDraft) => void;
}

export function StakeDraftFields({ value, onChange }: StakeDraftFieldsProps) {
  const id = useId();
  return (
    <>
      <div className="space-y-1">
        <Label htmlFor={`${id}-summary`}>What is at stake (players see this)</Label>
        <Input
          id={`${id}-summary`}
          value={value.playerSummary}
          onChange={(e) => onChange({ ...value, playerSummary: e.target.value })}
          data-testid="stakes-add-custom-summary"
        />
      </div>
      <div className="grid grid-cols-2 gap-2">
        <select
          aria-label="Kind of stake"
          className="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
          value={value.subjectKind}
          onChange={(e) =>
            onChange({
              ...value,
              subjectKind: e.target.value as StakeRequestBody['subject_kind'],
            })
          }
          data-testid="stakes-add-custom-subject-kind"
        >
          {(Object.keys(SUBJECT_KIND_LABELS) as (keyof typeof SUBJECT_KIND_LABELS)[]).map(
            (kind) => (
              <option key={kind} value={kind}>
                {SUBJECT_KIND_LABELS[kind]}
              </option>
            )
          )}
        </select>
        <select
          aria-label="Severity"
          className="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
          value={value.severity}
          onChange={(e) =>
            onChange({ ...value, severity: Number(e.target.value) as StakeSeverity })
          }
          data-testid="stakes-add-custom-severity"
        >
          {SEVERITY_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      </div>
      <OutcomeFields value={value} onChange={(outcomes) => onChange({ ...value, ...outcomes })} />
    </>
  );
}

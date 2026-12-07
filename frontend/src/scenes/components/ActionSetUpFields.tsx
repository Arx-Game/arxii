/**
 * The controls a scene action is set up with (#5381), placed inside the roll's Context
 * (`CheckContext`): how hard the initiator pushes, the thread pull and what the action is
 * for. The action panel's set-up card and the composer's attached action both draw these
 * from one `useActionSetUp`, so both send the same fields.
 */

import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { ThreadPullPicker } from '@/magic/components/threads/ThreadPullPicker';
import { ContextField } from '@/quirks/components/CheckContext';
import { AIM_MAX_LENGTH, EFFORT_OPTIONS, type ActionSetUp } from '../hooks/useActionSetUp';

/** How hard the initiator pushes (#1275). */
export function EffortField({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <ContextField label="Effort">
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger className="h-7 text-xs" aria-label="Effort level">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {EFFORT_OPTIONS.map((opt) => (
            <SelectItem key={opt.value} value={opt.value} className="text-xs">
              {opt.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </ContextField>
  );
}

/**
 * What the action is for, the tail of the sentence the scene and the target read:
 * "... is trying to seduce Ser Aldric into leaving with her." One short optional line; the
 * server writes the sentence.
 */
export function AimField({
  value,
  onChange,
  disabled = false,
}: {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return (
    <Input
      value={value}
      onChange={(event) => onChange(event.target.value)}
      maxLength={AIM_MAX_LENGTH}
      disabled={disabled}
      // PLACEHOLDER wording, the owner's to replace.
      placeholder="…to what end? “into leaving with her”"
      aria-label="What the action is for"
      className="h-7 text-xs"
      data-testid="action-aim"
    />
  );
}

interface ActionSetUpFieldsProps {
  setUp: ActionSetUp;
  /** The acting character, whose threads the pull offers. */
  characterId: number | null;
  /** Whether this action can say what it is for (`takesAim`). */
  showAim: boolean;
  disabled?: boolean;
}

export function ActionSetUpFields({
  setUp,
  characterId,
  showAim,
  disabled = false,
}: ActionSetUpFieldsProps) {
  const { pull } = setUp;
  return (
    <>
      <EffortField value={setUp.effortLevel} onChange={setUp.setEffortLevel} />
      {setUp.takesPull && pull.pullsContext && characterId !== null && (
        <ContextField label="Thread">
          <ThreadPullPicker
            characterSheetId={characterId}
            actionContext={pull.pullsContext}
            selectedPulls={pull.selectedPulls}
            onPullsChange={pull.handlePullsChange}
            showInapplicable={pull.showInapplicable}
            onToggleInapplicable={pull.setShowInapplicable}
            onAutoRevertNotice={pull.setPullNotice}
            balanceByResonanceId={pull.balanceByResonanceId}
            payers={pull.payerPicks}
            onPayerChange={pull.setPayer}
            onPayerResolve={pull.resolvePayer}
            // The action is chosen before this set-up opens; there is none to change here.
            focusedActionNote={false}
          />
          {pull.pullNotice && <p className="mt-1 text-xs text-amber-400">{pull.pullNotice}</p>}
        </ContextField>
      )}
      {showAim && <AimField value={setUp.aim} onChange={setUp.setAim} disabled={disabled} />}
    </>
  );
}

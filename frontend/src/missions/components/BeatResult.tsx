/**
 * What a step led to, and how the mission ended when it was the last one (#5686).
 *
 * Shared by the solo BeatCard and the party's GroupBeatCard. Both stay on screen until the
 * player presses Continue, so the text is never taken away unread.
 */
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';

import { CheckLine } from '@/checks/CheckLine';
import { useResultHeld } from '@/checks/wheelHold';

import type { ResolvedBeat } from '../types';

function FavorRoll({
  invocation,
  held,
}: {
  invocation: NonNullable<ResolvedBeat['invocation']>;
  held: boolean;
}) {
  const line = invocation.check_line;
  return (
    <div className="space-y-1" data-testid="invocation-result-block">
      <div
        className="border-l-2 border-amber-600 pl-2 text-sm dark:border-amber-400"
        data-testid="invocation-call-line"
      >
        {invocation.call_line}
      </div>
      {held ? null : (
        <div className="text-sm italic text-muted-foreground" data-testid="invocation-outcome-line">
          {invocation.outcome_line}
        </div>
      )}
      <CheckLine line={line} who={line.roller_name || 'You'} isMine={false} held={held} />
    </div>
  );
}

function ContinueButton({ onContinue }: { onContinue: () => void }) {
  return (
    <div className="flex justify-end">
      <Button size="sm" variant="outline" onClick={onContinue}>
        Continue
      </Button>
    </div>
  );
}

export function BeatResult({
  result,
  onContinue,
  testId,
}: {
  result: ResolvedBeat;
  onContinue: () => void;
  testId: string;
}) {
  // The result's prose names the outcome, so it waits for the wheel that decides it.
  const held = useResultHeld();
  if (held && !result.invocation && !result.check_line) return null;
  return (
    <div className="space-y-2 rounded border bg-card p-3" data-testid={testId}>
      {result.invocation ? <FavorRoll invocation={result.invocation} held={held} /> : null}
      {result.check_line ? (
        <CheckLine
          line={result.check_line}
          who={result.check_line.roller_name || 'You'}
          isMine={false}
          held={held}
        />
      ) : null}
      {held ? null : (
        <>
          {result.outcome_name ? <Badge variant="outline">{result.outcome_name}</Badge> : null}
          <p className="whitespace-pre-wrap text-sm">{result.story_text}</p>
          {result.is_terminal ? (
            <p className="whitespace-pre-wrap text-sm italic text-muted-foreground">
              {result.epilogue || 'The story concludes.'}
            </p>
          ) : null}
          <ContinueButton onContinue={onContinue} />
        </>
      )}
    </div>
  );
}

/** A mission that ended without a result to show here, such as by a lesson learned elsewhere. */
export function StoryConcluded({
  closingText = '',
  onContinue,
  testId,
}: {
  closingText?: string;
  onContinue: () => void;
  testId: string;
}) {
  return (
    <div className="space-y-2 p-3 text-sm text-muted-foreground" data-testid={testId}>
      <p className="whitespace-pre-wrap">
        {closingText || 'This story has concluded: see your journal for how it ended.'}
      </p>
      <ContinueButton onContinue={onContinue} />
    </div>
  );
}

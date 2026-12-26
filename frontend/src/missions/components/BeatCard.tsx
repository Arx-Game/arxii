/**
 * BeatCard — the CK2-event view of one mission's current beat (#885).
 *
 * Framing prose (the node's authored flavor text), then the LIVE options
 * as succinct buttons (the server already applied location ∧ visibility —
 * an empty list means "nothing you can do HERE; follow the compass").
 * Clicking resolves: the roll/result prose renders in place (it also
 * lands in the scroll as a STORY narrative block), then Continue moves
 * to the next beat or the epilogue.
 *
 * A rolled option carries a Call on favor control (#4333): the chosen being's invocation
 * rolls first and its bonus joins the option's roll; the result shows the invocation's two
 * lines and the favor roll as a check line.
 *
 * A beat with an option that rolls shows the Context of that roll (#5381): a goal, a like or
 * a struggle and a reverie, sent with whichever rolled option she picks.
 */
import { useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';

import { CheckCard } from '@/checks/CheckCard';
import { CheckLine } from '@/checks/CheckLine';
import { useResultHeld } from '@/checks/wheelHold';
import { CheckContext } from '@/quirks/components/CheckContext';
import { NO_CHECK_CONTEXT, checkContextFields } from '@/quirks/checkContext';
import type { CheckContextDraft } from '@/quirks/types';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';
import { CallOnFavor } from '@/worship/components/CallOnFavor';
import type { InvocationChoice } from '@/worship/types';

import { ApiValidationError, flattenErrorMessage } from '../api';
import { useBeat, useEndedMissions, useResolveBeat } from '../queries';
import type { BeatOption, ResolvedBeat } from '../types';
import { BeatTrack } from './BeatTrack';
import { OptionButtonLabel } from './OptionButtonLabel';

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

function optionKey(option: BeatOption): string {
  return `${option.option_id}-${option.approach_id ?? 'authored'}`;
}

interface BeatCardProps {
  instanceId: number;
  /** Stable identifier of the player's current room (refetch key). */
  roomKey: string;
  /** The step is tied to no place (`compass_anywhere`), so with no option it waits for an act. */
  followsCharacter?: boolean;
}

export function BeatResult({
  result,
  held,
  onContinue,
}: {
  result: ResolvedBeat;
  held: boolean;
  onContinue: () => void;
}) {
  return (
    <div className="space-y-2 rounded border bg-card p-3" data-testid="beat-result">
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
          <div className="flex justify-end">
            <Button size="sm" variant="outline" onClick={onContinue}>
              Continue
            </Button>
          </div>
        </>
      )}
    </div>
  );
}

export function BeatCard({ instanceId, roomKey, followsCharacter = false }: BeatCardProps) {
  const { data: beat, isLoading } = useBeat(instanceId, roomKey);
  const resolve = useResolveBeat();
  const { dismiss } = useEndedMissions();
  const [result, setResult] = useState<ResolvedBeat | null>(null);
  const [invocations, setInvocations] = useState<Record<string, InvocationChoice | null>>({});
  // What the step's roll is about and whether a reverie is spent on it (#5381).
  const [checkContext, setCheckContext] = useState<CheckContextDraft>(NO_CHECK_CONTEXT);
  // A mission is played by the character this tab browses as, as the resolve call is.
  const characterId = useBrowsingIdentity().entry?.character_id ?? null;
  // The result's prose names the outcome, so it waits for the wheel that decides it.
  const held = useResultHeld();

  if (result) {
    const onContinue = () => {
      dismiss(instanceId);
      setResult(null);
    };
    return <BeatResult result={result} held={held} onContinue={onContinue} />;
  }

  if (isLoading) {
    return <div className="p-3 text-sm text-muted-foreground">…</div>;
  }
  if (!beat) {
    return (
      <div className="p-3 text-sm text-muted-foreground" data-testid="beat-concluded">
        This story has concluded: see your journal for how it ended.
      </div>
    );
  }

  return (
    <div className="space-y-2 rounded border bg-card p-3" data-testid="beat-card">
      {beat.flavor_text ? <p className="whitespace-pre-wrap text-sm">{beat.flavor_text}</p> : null}
      <BeatTrack track={beat.track} />
      {beat.options.length === 0 ? (
        <p className="text-xs text-muted-foreground" data-testid="beat-not-here">
          {followsCharacter
            ? 'There is no choice to make here. This step ends when the character does what it asks.'
            : 'There is nothing to do here. This mission goes on in another place.'}
        </p>
      ) : (
        <div className="space-y-1" data-testid="beat-options">
          {beat.options.some((option) => option.rolls_check) ? (
            <CheckContext
              characterId={characterId}
              value={checkContext}
              onChange={setCheckContext}
              disabled={resolve.isPending}
            />
          ) : null}
          {beat.options.map((option) => {
            const key = optionKey(option);
            const invocation = invocations[key] ?? null;
            return (
              <div key={key} className="space-y-1" data-testid="beat-option">
                <OptionButton
                  option={option}
                  pending={resolve.isPending}
                  onPick={() =>
                    resolve.mutate(
                      {
                        instanceId,
                        option_id: option.option_id,
                        approach_id: option.approach_id,
                        ...(invocation
                          ? { invoke_being_id: invocation.beingId, invoke_line: invocation.line }
                          : {}),
                        ...(option.rolls_check ? checkContextFields(checkContext) : {}),
                      },
                      {
                        onSuccess: (resolved) => {
                          setInvocations({});
                          setCheckContext(NO_CHECK_CONTEXT);
                          setResult(resolved);
                        },
                      }
                    )
                  }
                />
                {option.rolls_check ? (
                  <div className="flex justify-end">
                    <CallOnFavor
                      value={invocation}
                      onChange={(choice) => setInvocations((prev) => ({ ...prev, [key]: choice }))}
                      disabled={resolve.isPending}
                    />
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
      {resolve.error ? (
        <p className="text-xs text-destructive" data-testid="beat-error">
          {resolve.error instanceof ApiValidationError
            ? flattenErrorMessage(resolve.error.fieldErrors)
            : resolve.error.message}
        </p>
      ) : null}
    </div>
  );
}

function OptionButton({
  option,
  pending,
  onPick,
}: {
  option: BeatOption;
  pending: boolean;
  onPick: () => void;
}) {
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        className="h-auto w-full justify-between whitespace-normal py-1.5 text-left"
        disabled={pending}
        onClick={onPick}
      >
        <OptionButtonLabel option={option} />
      </Button>
      {option.check_card ? <CheckCard card={option.check_card} /> : null}
    </>
  );
}

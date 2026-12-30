/**
 * GroupBeatCard — the multiplayer group-decision beat (#1036/#2049).
 *
 * Mirrors BeatCard's shape (framing prose → options → result → continue) but
 * for GROUP_VOTE/JOINT nodes: shows the phase (pick/vote), everybody on the
 * mission with what each has done, the expiry countdown, and my own options.
 * "Expired" is a client-derived state — the server resolves lazily on next
 * fetch, so when the countdown hits zero we show a "waiting" message and
 * let the next refetch (or the cron backstop) resolve it.
 *
 * In the pick phase a rolled option takes a Call on favor choice (#4333), stored with the
 * pick; the invocation rolls when the node resolves, and only if this pick's check rolls.
 *
 * Below the options are the ways to help (#5786), each with its roll. Help stands for the
 * helper's pick and vote, so whoever has helped sees what help was given and no options; the
 * server says whether the reader is still asked, and which ways are still open.
 */
import { useEffect, useState } from 'react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';

import { CheckCard } from '@/checks/CheckCard';
import { useResultHeld } from '@/checks/wheelHold';
import { CallOnFavor } from '@/worship/components/CallOnFavor';
import type { InvocationChoice } from '@/worship/types';

import { ApiValidationError, flattenErrorMessage } from '../api';
import {
  useCastGroupVote,
  useDeclareSupport,
  useEndedMissions,
  useGroupBeat,
  useSubmitGroupPick,
} from '../queries';
import type { GroupBeatView, GroupMemberState, ResolvedBeat, SupportMove } from '../types';
import { BeatTrack } from './BeatTrack';
import { InvitePicker } from './InvitePicker';
import { MissionPaused } from './MissionPaused';
import { OptionButtonLabel } from './OptionButtonLabel';

interface GroupBeatCardProps {
  instanceId: number;
  /** Stable identifier of the player's current room (refetch key). */
  roomKey: string;
  /** Whether the viewer is the contract holder (shows the invite affordance). */
  isContractHolder?: boolean;
}

/** Where a group beat is in its lifecycle, for the badge. */
function beatPhaseLabel(expired: boolean, phase: string): string {
  if (expired) return 'expired';
  if (phase === 'vote') return 'voting';
  return 'picking';
}

export function GroupBeatCard({
  instanceId,
  roomKey,
  isContractHolder = false,
}: GroupBeatCardProps) {
  const { data: result, isLoading } = useGroupBeat(instanceId, roomKey);
  const [resolved, setResolved] = useState<ResolvedBeat | null>(null);
  const { dismiss } = useEndedMissions();

  // If the server resolved the beat (or we captured a resolution), show it.
  const resolvedBeat = resolved ?? result?.resolved ?? null;
  if (resolvedBeat) {
    const onContinue = () => {
      dismiss(instanceId);
      setResolved(null);
    };
    return <ResolvedView resolved={resolvedBeat} onContinue={onContinue} />;
  }

  if (isLoading) {
    return <div className="p-3 text-sm text-muted-foreground">…</div>;
  }

  const beat = result?.group_beat ?? null;
  if (!beat) {
    return (
      <div className="p-3 text-sm text-muted-foreground" data-testid="group-beat-concluded">
        This story has concluded: see your journal for how it ended.
      </div>
    );
  }

  if (beat.is_paused) return <MissionPaused />;

  return (
    <GroupBeatView
      instanceId={instanceId}
      beat={beat}
      onResolved={setResolved}
      isContractHolder={isContractHolder}
    />
  );
}

function ResolvedView({
  resolved,
  onContinue,
}: {
  resolved: ResolvedBeat;
  onContinue: () => void;
}) {
  // The result's prose names the outcome, so it waits for the wheel that decides it.
  const held = useResultHeld();
  if (held) return null;
  return (
    <div className="space-y-2 rounded border bg-card p-3" data-testid="group-beat-result">
      {resolved.outcome_name ? <Badge variant="outline">{resolved.outcome_name}</Badge> : null}
      <p className="whitespace-pre-wrap text-sm">{resolved.story_text}</p>
      {resolved.is_terminal ? (
        <p className="whitespace-pre-wrap text-sm italic text-muted-foreground">
          {resolved.epilogue || 'The story concludes.'}
        </p>
      ) : null}
      <div className="flex justify-end">
        <Button size="sm" variant="outline" onClick={onContinue}>
          Continue
        </Button>
      </div>
    </div>
  );
}

function GroupBeatView({
  instanceId,
  beat,
  onResolved,
  isContractHolder,
}: {
  instanceId: number;
  beat: GroupBeatView;
  onResolved: (beat: ResolvedBeat) => void;
  isContractHolder: boolean;
}) {
  const submitPick = useSubmitGroupPick();
  const castVote = useCastGroupVote();
  const { expired, secondsLeft } = useCountdown(beat.expires_at);
  const [invocations, setInvocations] = useState<Record<string, InvocationChoice | null>>({});

  const phaseLabel = beatPhaseLabel(expired, beat.phase);

  const renderOptions = () => {
    if (!beat.asks_reader) return null;
    if (beat.options.length === 0) {
      return (
        <p className="text-xs text-muted-foreground" data-testid="group-beat-not-here">
          {beat.waits_for_act
            ? beat.act_asked || 'This step ends when your character does what it asks.'
            : 'There is nothing to do here. This mission goes on in another place.'}
        </p>
      );
    }
    return (
      <div className="space-y-1" data-testid="group-beat-options">
        {beat.options.map((option) => {
          const key = `${option.option_id}-${option.approach_id ?? 'authored'}`;
          const invocation = invocations[key] ?? null;
          return (
            <div key={key} className="space-y-1">
              <GroupOptionButton
                option={option}
                phase={beat.phase}
                pickPending={submitPick.isPending}
                votePending={castVote.isPending}
                onPick={() =>
                  submitPick.mutate(
                    {
                      instanceId,
                      option_id: option.option_id,
                      approach_id: option.approach_id,
                      ...(invocation
                        ? { invoke_being_id: invocation.beingId, invoke_line: invocation.line }
                        : {}),
                    },
                    { onSuccess: (data) => data.resolved && onResolved(data.resolved) }
                  )
                }
                onVote={() =>
                  castVote.mutate(
                    { instanceId, option_id: option.option_id },
                    { onSuccess: (data) => data.resolved && onResolved(data.resolved) }
                  )
                }
              />
              {beat.phase !== 'vote' && option.rolls_check ? (
                <div className="flex justify-end">
                  <CallOnFavor
                    value={invocation}
                    onChange={(choice) => setInvocations((prev) => ({ ...prev, [key]: choice }))}
                    disabled={submitPick.isPending}
                  />
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    );
  };

  return (
    <div className="space-y-2 rounded border bg-card p-3" data-testid="group-beat-card">
      <div className="flex items-center justify-between gap-2">
        <Badge variant="secondary" data-testid="group-beat-phase">
          {phaseLabel}
        </Badge>
        {!expired && beat.expires_at ? (
          <span className="text-xs text-muted-foreground" data-testid="group-beat-countdown">
            {formatCountdown(secondsLeft)}
          </span>
        ) : null}
      </div>

      {beat.flavor_text ? <p className="whitespace-pre-wrap text-sm">{beat.flavor_text}</p> : null}

      <BeatTrack track={beat.track} />

      <ParticipantRow beat={beat} />

      {renderOptions()}

      <SupportSection
        instanceId={instanceId}
        moves={beat.support_moves}
        given={beat.declared_supports}
        onResolved={onResolved}
      />

      <RequestError error={submitPick.error} />
      <RequestError error={castVote.error} />

      {expired ? (
        <p className="text-xs text-muted-foreground" data-testid="group-beat-expired">
          Time is up. Waiting for the result.
        </p>
      ) : null}

      {isContractHolder ? <InvitePicker instanceId={instanceId} /> : null}
    </div>
  );
}

function GroupOptionButton({
  option,
  phase,
  pickPending,
  votePending,
  onPick,
  onVote,
}: {
  option: GroupBeatView['options'][number];
  phase: string;
  pickPending: boolean;
  votePending: boolean;
  onPick: () => void;
  onVote: () => void;
}) {
  const pending = phase === 'vote' ? votePending : pickPending;
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        className="h-auto w-full justify-between whitespace-normal py-1.5 text-left"
        disabled={pending}
        onClick={phase === 'vote' ? onVote : onPick}
        data-testid={`group-option-${option.option_id}`}
      >
        <OptionButtonLabel option={option} />
      </Button>
      {option.check_card ? <CheckCard card={option.check_card} /> : null}
    </>
  );
}

function RequestError({ error }: { error: Error | null }) {
  if (!error) return null;
  return (
    <p className="text-xs text-destructive" data-testid="group-beat-error">
      {error instanceof ApiValidationError ? flattenErrorMessage(error.fieldErrors) : error.message}
    </p>
  );
}

/** The help given at this beat, the ways the reader can still help, and what is only rumored. */
function SupportSection({
  instanceId,
  moves,
  given,
  onResolved,
}: {
  instanceId: number;
  moves: SupportMove[];
  given: GroupBeatView['declared_supports'];
  onResolved: (beat: ResolvedBeat) => void;
}) {
  const declare = useDeclareSupport();
  return (
    <>
      {given.length > 0 ? (
        <ul className="space-y-1 text-xs" data-testid="group-beat-help-given">
          {given.map((help) => (
            <li key={help.participant_id} className="flex flex-wrap items-center gap-2">
              <span>
                Help from {help.character_name}: {help.label}
              </span>
              {help.outcome_name ? <Badge variant="outline">{help.outcome_name}</Badge> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {moves.length > 0 ? (
        <div className="space-y-1" data-testid="group-beat-support">
          <div className="text-xs font-medium text-muted-foreground">Help instead</div>
          {moves.map((move) => (
            <SupportMoveRow
              key={move.source_id ? `${move.source_kind}-${move.source_id}` : move.rumor_text}
              move={move}
              pending={declare.isPending}
              onHelp={(source_kind, source_id) =>
                declare.mutate(
                  { instanceId, source_kind, source_id },
                  { onSuccess: (data) => data.resolved && onResolved(data.resolved) }
                )
              }
            />
          ))}
        </div>
      ) : null}
      <RequestError error={declare.error} />
    </>
  );
}

function SupportMoveRow({
  move,
  pending,
  onHelp,
}: {
  move: SupportMove;
  pending: boolean;
  onHelp: (sourceKind: string, sourceId: number) => void;
}) {
  const { source_kind, source_id, label, flavor, check_card, casts } = move;
  if (!source_kind || !source_id || !label) {
    return <p className="text-xs italic text-muted-foreground">{move.rumor_text}</p>;
  }
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        className="h-auto w-full justify-between whitespace-normal py-1.5 text-left"
        disabled={pending}
        onClick={() => onHelp(source_kind, source_id)}
        data-testid={`group-support-${source_kind}-${source_id}`}
      >
        <OptionButtonLabel
          option={{
            label,
            reasons: [],
            feeds: [],
            check_type_name: check_card?.check_name ?? null,
            base_risk: 0,
          }}
        />
      </Button>
      {flavor && flavor !== label ? (
        <p className="text-xs text-muted-foreground">{flavor}</p>
      ) : null}
      {casts ? <p className="text-xs text-muted-foreground">Casts {casts}</p> : null}
      {check_card ? <CheckCard card={check_card} /> : null}
    </>
  );
}

/** What a member has done at this beat, and whether the group still waits for them. */
function memberStatus(member: GroupMemberState, phase: string): { text: string; waits: boolean } {
  if (member.answer === 'none') return { text: 'no pick yet', waits: true };
  if (member.answer === 'picked' && phase === 'vote') return { text: 'no vote yet', waits: true };
  return { text: member.answer, waits: false };
}

function ParticipantRow({ beat }: { beat: GroupBeatView }) {
  return (
    <ul className="flex flex-wrap gap-x-3 gap-y-1" data-testid="group-beat-participants">
      {beat.members.map((member) => {
        const { text, waits } = memberStatus(member, beat.phase);
        return (
          <li
            key={member.participant_id}
            className={`text-xs ${waits ? 'font-medium text-foreground' : 'text-muted-foreground'}`}
          >
            {member.character_name}: {text}
          </li>
        );
      })}
    </ul>
  );
}

/**
 * Countdown hook — ticks every second from the ISO deadline.
 * Returns { expired: true } when the deadline has passed.
 */
function useCountdown(expiresAt: string | null): { expired: boolean; secondsLeft: number } {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!expiresAt) return;
    const interval = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(interval);
  }, [expiresAt]);

  if (!expiresAt) return { expired: false, secondsLeft: 0 };

  const deadline = Date.parse(expiresAt);
  if (Number.isNaN(deadline)) return { expired: false, secondsLeft: 0 };

  const secondsLeft = Math.max(0, Math.floor((deadline - now) / 1000));
  return { expired: secondsLeft <= 0, secondsLeft };
}

function formatCountdown(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${s.toString().padStart(2, '0')}`;
}

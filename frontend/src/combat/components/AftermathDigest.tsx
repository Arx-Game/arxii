/**
 * AftermathDigest, the per-participant post-encounter digest (#3551).
 *
 * Rendered under EncounterOutcomeBanner once an encounter concludes: the
 * roll as a check line, conditions carried out of the fight, legend earned,
 * how the running beat resolved, and whether peril is still tracked in scene
 * rounds. A GM sees one digest per participant carrying a non-null
 * aftermath payload; a player sees only their own, and that split is driven
 * purely by which participants the server sends an aftermath for, not by a
 * permission check in this component.
 *
 * Legend is reported plainly ("Deed remembered"), never framed as a fight
 * payout; it settles at the end, per the bards-make-songs test.
 */

import { CheckLine } from '@/checks/CheckLine';
import { ConditionBadge } from './ConditionBadge';
import { WonOverRows } from './WonOverRows';
import type { components } from '@/generated/api';

export type AftermathDigest = NonNullable<components['schemas']['Participant']['aftermath']>;

export interface AftermathDigestProps {
  digest: AftermathDigest;
  /** Character name header, shown only when the viewer sees several digests at once. */
  title?: string;
  /** Who the digest's roll belongs to, as the check line names them. */
  characterName: string;
  /** Threaded down to WonOverRows for the Bind/Settle/Take into service/Send
   * away dispatches (#4091). */
  characterId: number | null;
  /** The viewer's sheet: a roll by it shows the viewer an open control (#5373). */
  characterSheetId?: number | null;
  sceneId: string | null;
}

/** Upper-cases the first letter only, matching render_aftermath_digest's telnet
 * casing (BeatOutcome(...).label, e.g. "Success") - the raw API value the beat
 * line otherwise prints is lower-case ("success").
 */
function capitalizeFirst(value: string): string {
  return value.length > 0 ? value[0].toUpperCase() + value.slice(1) : value;
}

export function AftermathDigest({
  digest,
  title,
  characterName,
  characterId,
  characterSheetId = null,
  sceneId,
}: AftermathDigestProps) {
  const {
    consequence,
    conditions,
    legend,
    beat,
    objective,
    peril_round_active: perilRoundActive,
    won_over: wonOverRows,
  } = digest;
  const beatText = beat
    ? `${beat.resolution_text || 'The beat is resolved'} (${beat.tier_name ?? 'ungraded'}, ${capitalizeFirst(beat.outcome)})`
    : null;

  return (
    <div className="space-y-3" data-testid="aftermath-digest">
      {title && <h3 className="text-sm font-semibold text-foreground">{title}</h3>}

      {consequence && (
        <div data-testid="aftermath-consequence">
          <CheckLine
            line={consequence}
            who={characterName}
            isMine={consequence.roller_sheet_id === characterSheetId}
          />
        </div>
      )}

      {conditions.length > 0 && (
        <div className="space-y-1" data-testid="aftermath-conditions">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
            You carry out of the fight
          </p>
          <div className="flex flex-wrap gap-1">
            {conditions.map((condition) => (
              <ConditionBadge key={condition.id} condition={condition} />
            ))}
          </div>
        </div>
      )}

      {wonOverRows.length > 0 && (
        <div className="space-y-1" data-testid="aftermath-won-over">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
            Won over
          </p>
          <WonOverRows rows={wonOverRows} characterId={characterId} sceneId={sceneId} />
        </div>
      )}

      {legend.length > 0 && (
        <div className="space-y-1" data-testid="aftermath-legend">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
            Deed remembered
          </p>
          {legend.map((entry, index) => (
            <div key={`${entry.title}-${index}`} className="space-y-1">
              <p className="text-xs text-foreground">
                {entry.title} (+{entry.base_value} legend)
              </p>
              {entry.recognition?.map((recognition) => (
                <p
                  key={`${recognition.key}-${recognition.label}`}
                  className="pl-2 text-xs text-muted-foreground"
                  data-testid="aftermath-recognition"
                >
                  {recognition.label}
                </p>
              ))}
            </div>
          ))}
        </div>
      )}

      {objective && objective.branches.length > 0 && (
        <div className="space-y-1" data-testid="aftermath-objective">
          <p className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
            Objective result
          </p>
          {objective.branches.map((branch) => (
            <p
              key={`${branch.key}-${branch.column ?? 'route'}`}
              className="text-xs text-foreground"
            >
              {branch.label || branch.key}
            </p>
          ))}
        </div>
      )}

      {beatText && (
        <p className="text-xs text-muted-foreground" data-testid="aftermath-beat">
          {beatText}
        </p>
      )}

      {perilRoundActive && (
        <p className="text-xs text-amber-300" data-testid="aftermath-peril">
          Your peril is not over: a scene round now tracks it.
        </p>
      )}
    </div>
  );
}

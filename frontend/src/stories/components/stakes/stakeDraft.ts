/** What a GM has typed about a new stake, and the request it becomes (#6146). */

import { useGMProfileMine } from '@/gm/queries';
import { useAccount } from '@/store/hooks';
import type { StakeRequestBody, StakeSeverity } from '../../types';

export interface Outcomes {
  win: string;
  loss: string;
}

export const NO_OUTCOMES: Outcomes = { win: '', loss: '' };

export function outcomesBody(outcomes: Outcomes) {
  return { win_summary: outcomes.win.trim(), loss_summary: outcomes.loss.trim() };
}

export interface StakeDraft extends Outcomes {
  subjectKind: StakeRequestBody['subject_kind'];
  severity: StakeSeverity;
  playerSummary: string;
}

export const BLANK_STAKE: StakeDraft = {
  ...NO_OUTCOMES,
  subjectKind: 'personal_jeopardy',
  severity: 1,
  playerSummary: '',
};

export function isStakeWritten(draft: StakeDraft): boolean {
  return [draft.playerSummary, draft.win, draft.loss].some((text) => text.trim() !== '');
}

export function customStakeBody(beatId: number, draft: StakeDraft): StakeRequestBody {
  return {
    beat: beatId,
    template: null,
    subject_kind: draft.subjectKind,
    severity: draft.severity,
    player_summary: draft.playerSummary.trim(),
    ...outcomesBody(draft),
  };
}

/** Whether this GM may write a stake from scratch, or only pick a template. */
export function useMayWriteStakes(): boolean {
  const isStaff = useAccount()?.is_staff ?? false;
  const gmProfile = useGMProfileMine().data;
  return isStaff || (gmProfile?.allow_custom_stakes ?? false);
}

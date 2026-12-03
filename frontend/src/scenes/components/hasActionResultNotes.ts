import type { AnimaRecoveryData, TechniqueResultData } from '../actionTypes';

/** Whether a result has a soulfray stage, a mishap or an anima recovery to show. */
export function hasActionResultNotes(
  technique: TechniqueResultData | null | undefined,
  animaRecovery: AnimaRecoveryData | null | undefined
): boolean {
  return Boolean(technique?.soulfray_stage || technique?.mishap_label || animaRecovery);
}

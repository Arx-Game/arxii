/** Success levels run from worst to best; these match `world.checks.constants`. */
const BOTCH_LEVEL_MAX = -2;
const FAILURE_LEVEL_MAX = -1;
const PARTIAL_LEVEL_MAX = 0;
const SUCCESS_LEVEL_MAX = 1;

export interface LevelColor {
  bg: string;
  border: string;
  text: string;
}

const BOTCH: LevelColor = { bg: 'bg-red-900', border: 'border-red-700', text: 'text-red-100' };
const FAILURE: LevelColor = {
  bg: 'bg-amber-800',
  border: 'border-amber-600',
  text: 'text-amber-100',
};
const PARTIAL: LevelColor = {
  bg: 'bg-slate-700',
  border: 'border-slate-500',
  text: 'text-slate-100',
};
const SUCCESS: LevelColor = { bg: 'bg-teal-700', border: 'border-teal-500', text: 'text-teal-100' };
const CRITICAL: LevelColor = {
  bg: 'bg-yellow-600',
  border: 'border-yellow-400',
  text: 'text-yellow-100',
};

/** The colours of a success level: dark red, amber, slate, teal or gold, worst to best. */
export function levelColor(successLevel: number): LevelColor {
  if (successLevel <= BOTCH_LEVEL_MAX) return BOTCH;
  if (successLevel <= FAILURE_LEVEL_MAX) return FAILURE;
  if (successLevel <= PARTIAL_LEVEL_MAX) return PARTIAL;
  if (successLevel <= SUCCESS_LEVEL_MAX) return SUCCESS;
  return CRITICAL;
}

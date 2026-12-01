/** The text colour an outcome tier reads in: green for a success, red for a failure. */
export function getOutcomeTextColor(outcome: string | null | undefined): string {
  if (!outcome) return '';
  const lower = outcome.toLowerCase();
  if (lower.includes('success') || lower.includes('triumph')) return 'text-green-400';
  if (lower.includes('fail') || lower.includes('disaster')) return 'text-red-400';
  if (lower.includes('partial') || lower.includes('mixed')) return 'text-yellow-400';
  return '';
}

/** A name that starts with "The" reads "the" in the middle of a sentence; for display only. */
export function midSentence(name: string): string {
  return name.replace(/^The /, 'the ');
}

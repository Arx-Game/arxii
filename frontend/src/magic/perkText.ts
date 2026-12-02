/** The noun for a count on a perk screen: "perk point" for one, "perk points" otherwise. */
export function pointNoun(count: number, noun: string): string {
  return count === 1 ? noun : `${noun}s`;
}

/**
 * A name the code looks up ("noble_family") as a reader reads it ("Noble Family"). A name
 * somebody wrote has no underscore and stays as written.
 */
export function plainName(name: string): string {
  return name.includes('_') ? titleCase(name.replace(/_/g, ' ')) : name;
}

/** "agility" -> "Agility", "melee combat" -> "Melee Combat"; for display only. */
export function titleCase(name: string): string {
  return name.replace(/\b\p{L}/gu, (letter) => letter.toUpperCase());
}

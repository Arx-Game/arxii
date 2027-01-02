/**
 * A name as a typed one is compared with it: lower case and without accents, so "elodie" is
 * Élodie (#6285). The marks of other scripts stay: in them a mark makes another letter. The server compares them the same way (`src/core/plain_names.py`).
 */
export function plainName(name: string): string {
  return name
    .toLowerCase()
    .normalize('NFD')
    .replace(/([a-z])\p{M}+/gu, '$1')
    .normalize('NFC');
}

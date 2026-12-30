import { REALM_THEMES, type RealmTheme } from '@/components/realm-theme-provider';

import type { ApplicationStatus, CharacterDraft, StartingArea } from './types';

// =============================================================================
// Realm Theme Mapping
// =============================================================================

function isRealmTheme(value: string): value is RealmTheme {
  return (REALM_THEMES as readonly string[]).includes(value);
}

/** Get the realm theme from a starting area's backend data. Returns 'default' for unknown themes. */
export function getRealmTheme(area: StartingArea): RealmTheme {
  const theme = area.realm_theme;
  if (isRealmTheme(theme)) return theme;
  return 'default';
}

// =============================================================================
// Application Status Utilities
// =============================================================================

/**
 * Where an application stands, in one line with the character's name.
 *
 * Short by ruling (#5206, owner 2026-11-25: "the brevity is stylistic"). The submitted
 * line no longer reads the `review_banner_submitted` copy key: a staff-authored sentence
 * cannot carry the character's name.
 * `reviewedAt` is null until staff act, so a character its own player took back for editing
 * is not said to have been sent back (#6123).
 * No date (#5773): `expires_at` is set on a denial or withdrawal, and nothing is deleted on it.
 */
export function applicationStatusLine(
  status: ApplicationStatus,
  name: string,
  reviewedAt?: string | null
): string {
  switch (status) {
    case 'submitted':
      return `${name} submitted and awaiting review.`;
    case 'in_review':
      return `${name} in review.`;
    case 'revisions_requested':
      return reviewedAt === null ? `${name} open for editing.` : `${name} sent back for revisions.`;
    case 'approved':
      return `${name} approved.`;
    case 'denied':
      return `${name} denied.`;
    case 'withdrawn':
      return `${name} withdrawn.`;
  }
}

/** Map application status to a human-readable label. */
export function statusLabel(status: ApplicationStatus): string {
  const labels: Record<ApplicationStatus, string> = {
    submitted: 'Submitted',
    in_review: 'In Review',
    revisions_requested: 'Revisions Requested',
    approved: 'Approved',
    denied: 'Denied',
    withdrawn: 'Withdrawn',
  };
  return labels[status];
}

/** Map application status to a Badge variant. */
export function statusVariant(
  status: ApplicationStatus
): 'default' | 'secondary' | 'destructive' | 'outline' {
  switch (status) {
    case 'submitted':
    case 'in_review':
      return 'default';
    case 'revisions_requested':
      return 'outline';
    case 'approved':
      return 'secondary';
    case 'denied':
    case 'withdrawn':
      return 'destructive';
  }
}

/**
 * A character's display name from its parts.
 *
 * Shared by the identity stage and the review stage, which differ only in what
 * they show when no first name has been entered yet.
 */
export function composeFullName(
  firstName: string | null | undefined,
  familyName: string | null | undefined,
  fallback: string
): string {
  if (!firstName) return fallback;
  if (!familyName) return firstName;
  return `${firstName} ${familyName}`;
}

/**
 * A nobiliary particle joins its family name with a space unless it ends in an
 * apostrophe, which elides ("d'Ancien", not "d' Ancien").
 */
export function joinParticle(particle: string | null | undefined, familyName: string): string {
  if (!particle) return familyName;
  return particle.endsWith("'") ? `${particle}${familyName}` : `${particle} ${familyName}`;
}

/**
 * The draft's full name as every stage prints it (#5369): the first name, then the
 * server's surname for the draft, wearing the family's particle when the surname is
 * the claimed family's. The side panel, Identity and Review read "Ysolde Valeweep"
 * while Lineage read "Ysolde arn Valeweep"; they all compose it here now.
 */
export function draftFullName(draft: CharacterDraft, fallback: string): string {
  const surname = draft.surname ?? '';
  const family = draft.family;
  const worn =
    family && surname === family.name ? joinParticle(family.born_particle, surname) : surname;
  return composeFullName(draft.draft_data.first_name, worn, fallback);
}

/**
 * Height in inches as feet and inches (68 -> 5'8"), the form players read
 * heights in. The draft stores and PATCHes plain inches; this is display
 * only, and the number input on the appearance stage stays in inches.
 */
export function formatHeight(inches: number): string {
  const feet = Math.floor(inches / 12);
  const remainingInches = inches % 12;
  return `${feet}'${remainingInches}"`;
}

/**
 * Generate a gradient background color based on the area name.
 * Creates a consistent but varied appearance for each area.
 */
export function getGradientColors(name: string): [string, string] {
  // Simple hash function for consistent colors
  let hash = 0;
  for (let i = 0; i < name.length; i++) {
    hash = name.charCodeAt(i) + ((hash << 5) - hash);
  }

  // Generate two hue values for gradient
  const hue1 = Math.abs(hash % 360);
  const hue2 = (hue1 + 40) % 360; // Offset for second color

  return [`hsl(${hue1}, 40%, 25%)`, `hsl(${hue2}, 50%, 35%)`];
}

/**
 * A count with its noun, the noun plural unless the count is one: "1 pick", "3 picks".
 * For nouns that take a plain "s" (#5207: "1 picks" and "1 KINDS" were on the page).
 */
export function countNoun(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? '' : 's'}`;
}

/** A word with its first letter in upper case, for a name the server sends in lower case. */
export function capitalize(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

/**
 * The draft's species as the sheet names it (#5612): "Human Vampire" for a layered
 * species with its Life Before Undeath, else the species name.
 */
export function draftSpeciesName(draft: CharacterDraft): string | undefined {
  const species = draft.selected_species;
  if (!species) return undefined;
  const base = draft.selected_base_species;
  return species.is_layered && base ? `${base.name} ${species.name}` : species.name;
}

import type {
  SocialConsentCategory,
  SocialConsentCategoryRule,
  SocialConsentCategoryRuleModeEnum,
} from './types';

/**
 * Consent-mode presentation + tree-inheritance resolution (#2170).
 *
 * Mirrors the backend `world.consent.services.effective_consent_mode`: the nearest player
 * rule up the parent chain wins; with none, the category's own `default_mode` applies (#5412).
 * The frontend resolves the same walk-up client-side (over the loaded categories + rules) so
 * a row can show its *inherited* mode without an extra request.
 */

export type ConsentMode = SocialConsentCategoryRuleModeEnum;

/** Permissive → restrictive, matching the backend ConsentMode axis. */
export const MODE_ORDER: ConsentMode[] = [
  'everyone',
  'all_but_blacklist',
  'friends_whitelist',
  'rivals',
  'allowlist',
];

export const MODE_LABELS: Record<ConsentMode, string> = {
  everyone: 'Everyone',
  ask: 'Ask me each time',
  all_but_blacklist: 'Everyone except blacklist',
  friends_whitelist: 'Friends + whitelist',
  rivals: 'My declared rivals',
  allowlist: 'Allowlist only',
};

/**
 * A category that asks before acting (`asks_before_acting`, a makeover, #4187) offers
 * three plain choices in place of the social-action modes. They are the `ask`,
 * `everyone` and `allowlist` modes under names that say what they do to a deed that
 * waits for your answer; the whitelist skips the ask and the blacklist refuses either way.
 */
export const ASKING_MODE_ORDER: ConsentMode[] = ['ask', 'everyone', 'allowlist'];

export const ASKING_MODE_LABELS: Partial<Record<ConsentMode, string>> = {
  ask: 'Ask me',
  everyone: 'Always allow',
  allowlist: 'Never',
};

/** The picker label for `mode` on `category`: the asking names when the category asks. */
export function modeLabel(mode: ConsentMode, asksBeforeActing: boolean): string {
  return (asksBeforeActing ? ASKING_MODE_LABELS[mode] : undefined) ?? MODE_LABELS[mode];
}

/** Sentinel Select value for "no rule of my own": a rule above applies, else the default. */
export const INHERIT_VALUE = 'inherit';

/** A row on the `GET /api/consent/categories/modes/` response (#2170). */
export interface ConsentModeGuidance {
  value: ConsentMode;
  label: string;
  guidance: string;
}

/**
 * The nearest player rule on `categoryId`'s chain, starting at the category and walking up
 * through its parents, or `undefined` when the player has set none. Cycle-guarded so a
 * mis-seeded loop can't hang the walk.
 */
export function findNearestRule(
  categoryId: number,
  categoriesById: Map<number, SocialConsentCategory>,
  ruleByCategoryId: Map<number, SocialConsentCategoryRule>
): SocialConsentCategoryRule | undefined {
  const seen = new Set<number>();
  let current: SocialConsentCategory | undefined = categoriesById.get(categoryId);
  while (current && !seen.has(current.id)) {
    seen.add(current.id);
    const rule = ruleByCategoryId.get(current.id);
    if (rule?.mode) {
      return rule;
    }
    current = current.parent != null ? categoriesById.get(current.parent) : undefined;
  }
  return undefined;
}

/**
 * The mode that governs `category` given the nearest player rule on its chain (`undefined`
 * when the player set none): the rule's mode, else the category's own `default_mode`
 * (#5412). Lets a caller that has already walked the chain skip a second walk.
 */
export function modeGoverning(
  category: SocialConsentCategory | undefined,
  nearestRule: SocialConsentCategoryRule | undefined
): ConsentMode {
  return nearestRule?.mode ?? (category?.default_mode as ConsentMode | undefined) ?? 'everyone';
}

/**
 * The effective mode governing `categoryId` after tree inheritance: the nearest ancestor
 * (starting at the category) carrying a player rule wins; if none does, the category's own
 * `default_mode` (#5412). Mirrors `_effective_mode_from_chain` on the server.
 */
export function resolveEffectiveMode(
  categoryId: number,
  categoriesById: Map<number, SocialConsentCategory>,
  ruleByCategoryId: Map<number, SocialConsentCategoryRule>
): ConsentMode {
  return modeGoverning(
    categoriesById.get(categoryId),
    findNearestRule(categoryId, categoriesById, ruleByCategoryId)
  );
}

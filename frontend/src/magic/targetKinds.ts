import type { TargetKind } from './types';

/** What a thread is tied to, in words. The API sends only the code. */
export const TARGET_KIND_LABELS: Record<TargetKind, string> = {
  TRAIT: 'Trait',
  TECHNIQUE: 'Technique',
  FACET: 'Facet',
  RELATIONSHIP_TRACK: 'Relationship Track',
  RELATIONSHIP_CAPSTONE: 'Relationship Capstone',
  COVENANT_ROLE: 'Covenant Role',
  MANTLE: 'Mantle',
  SANCTUM: 'Sanctum',
  GIFT: 'Gift',
  ORGANIZATION: 'Organization',
};

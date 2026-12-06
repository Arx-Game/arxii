/**
 * Sheet update requests (#2631) — generated-type re-exports.
 *
 * TableUpdateRequestViewSet (/api/gm/table-update-requests/) and the
 * character-sheets profile-text-versions timeline endpoint.
 */

import type { StaffProseField } from '@/character_sheets/api';
import type { components } from '@/generated/api';

export type TableUpdateRequest = components['schemas']['TableUpdateRequest'];
export type PaginatedTableUpdateRequests = components['schemas']['PaginatedTableUpdateRequestList'];
export type ProfileTextVersion = components['schemas']['ProfileTextVersion'];
export type GMTableMembership = components['schemas']['GMTableMembership'];

export const REQUEST_KINDS = {
  PROFILE_TEXT: 'profile_text',
  DISTINCTION_CHANGE: 'distinction_change',
} as const;

export const REQUEST_STATUSES = {
  PENDING: 'pending',
  APPROVED: 'approved',
  REJECTED: 'rejected',
  WITHDRAWN: 'withdrawn',
  COMPLETED: 'completed',
} as const;

/** The prose a player may ask their GM to change: the background alone since #5381. */
export const PROFILE_TEXT_FIELDS = [{ value: 'background', label: 'Background' }] as const;

/**
 * Every versioned prose field's heading in the history timeline (#3988 widened the
 * versioned set past what a player may request).
 */
export const PROSE_FIELD_LABELS: Record<StaffProseField, string> = {
  background: 'Background',
  concept: 'Concept',
  quote: 'Quote',
  obituary: 'Obituary',
  description: 'Physical description',
  real_concept: 'Real concept',
  glimpse: 'Glimpse',
};

export const DISTINCTION_ACTIONS = {
  ADD: 'distinction_add',
  REMOVE: 'distinction_remove',
} as const;

export interface CreateUpdateRequestBody {
  membership: number;
  kind: string;
  reasoning: string;
  field?: string;
  proposed_text?: string;
  action?: string;
  distinction?: number;
  character_distinction?: number;
}

export interface SignoffBody {
  approve: boolean;
  notes?: string;
}

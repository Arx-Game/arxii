/**
 * Player report API — reporting problematic behavior from another player (#1279).
 *
 * Unlike feedback/bug-reports, a player report needs a reported persona, a category,
 * and the "what you already did" fields (asked_to_stop, blocked_or_muted).
 */

import { apiFetch } from '@/evennia_replacements/api';
import { throwApiError } from '@/lib/errors';

/** The query parameters a link to the report page fills the form from (#5403). */
export const REPORT_PERSONA_PARAM = 'persona';
export const REPORT_NAME_PARAM = 'name';

/** The report page with one face filled in. Only the face travels, never any of its text. */
export function reportPlayerHref(persona: { id: number; name: string }): string {
  const query = new URLSearchParams({
    [REPORT_PERSONA_PARAM]: String(persona.id),
    [REPORT_NAME_PARAM]: persona.name,
  });
  return `/report-player?${query.toString()}`;
}

export interface PlayerReportCreateRequest {
  reporter_persona: number;
  /** The face by id, from a link; else `reported_persona_name`. */
  reported_persona?: number;
  reported_persona_name?: string;
  category: string;
  behavior_description: string;
  asked_to_stop: boolean;
  blocked_or_muted: boolean;
  scene?: number;
  interaction?: number;
}

export interface PlayerReportCreateResponse {
  id: number;
}

export async function createPlayerReport(
  data: PlayerReportCreateRequest
): Promise<PlayerReportCreateResponse> {
  const res = await apiFetch('/api/player-submissions/player-reports/', {
    method: 'POST',
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    await throwApiError(res, 'Failed to submit report.');
  }
  return res.json();
}

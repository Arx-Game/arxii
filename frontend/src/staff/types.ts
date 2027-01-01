import type { Stage } from '@/character-creation/types';

// Inbox item from /api/staff_inbox/
export interface InboxItem {
  source_type: SubmissionCategory;
  source_pk: number;
  title: string;
  reporter_summary: string;
  created_at: string;
  status: string;
  detail_url: string;
  /** Kudos + standing columns for the sender (#2288); present on petition items. */
  sender_context?: SenderContext | null;
}

/** The sender's staff-contact track record (#2288). */
export interface SenderContext {
  kudos_total: number;
  actioned_count: number;
  dismissed_count: number;
  is_ignored: boolean;
}

// Paginated inbox response (extended pagination from staff_inbox)
export interface InboxResponse {
  count: number;
  next: string | null;
  previous: string | null;
  page_size: number;
  num_pages: number;
  current_page: number;
  /** Open items per category across the whole inbox, whichever categories were asked for. */
  category_counts: Record<SubmissionCategory, number>;
  results: InboxItem[];
}

// Feedback detail from /api/player_submissions/feedback/{id}/
export interface PlayerFeedback {
  id: number;
  reporter_account: number;
  reporter_account_username: string;
  reporter_persona: number | null;
  reporter_persona_name: string | null;
  description: string;
  creation_stage: Stage | null;
  location: number | null;
  created_at: string;
  status: string;
}

// A redacted, staff-editable draft for the "File GitHub issue" dialog (#1164).
export interface IssueDraft {
  title: string;
  body: string;
  stub_body: string;
}

// Bug report detail from /api/player_submissions/bug-reports/{id}/
export interface BugReport {
  id: number;
  reporter_account: number;
  reporter_account_username: string;
  reporter_persona: number;
  reporter_persona_name: string;
  description: string;
  location: number | null;
  created_at: string;
  status: string;
  github_issue_number: number | null;
  github_issue_url: string;
  issue_draft: IssueDraft;
}

// Player report detail from /api/player_submissions/player-reports/{id}/
export interface PlayerReport {
  id: number;
  reporter_account: number;
  reporter_account_username: string;
  reporter_persona: number;
  reporter_persona_name: string;
  reported_account: number;
  reported_account_username: string;
  reported_persona: number;
  reported_persona_name: string;
  behavior_description: string;
  asked_to_stop: boolean;
  blocked_or_muted: boolean;
  scene: number | null;
  interaction: number | null;
  location: number | null;
  created_at: string;
  status: string;
}

// System error report detail from /api/player_submissions/system-errors/{id}/
// Auto-captured runtime error (#1164) — system-authored, so the only writable field
// is `status`; everything else is captured at report time.
export interface SystemErrorReport {
  id: number;
  signature: string;
  label: string;
  exception_type: string;
  message: string;
  traceback: string;
  actor_persona: number | null;
  actor_persona_name: string | null;
  occurrence_count: number;
  first_seen: string;
  last_seen: string;
  status: string;
  github_issue_number: number | null;
  github_issue_url: string;
  issue_draft: IssueDraft;
}

// Response from the file-issue action.
export interface FiledIssue {
  github_issue_number: number | null;
  github_issue_url: string;
}

// Account history response from /api/staff_inbox/accounts/{id}/history/
export interface AccountHistoryCategory {
  items: InboxItem[];
  total: number;
  truncated: boolean;
}

export interface AccountHistory {
  reports_against: AccountHistoryCategory;
  reports_submitted: AccountHistoryCategory;
  feedback: AccountHistoryCategory;
  bug_reports: AccountHistoryCategory;
  character_applications: AccountHistoryCategory;
  gm_applications: AccountHistoryCategory;
}

// GM application detail from /api/gm/applications/{id}/
export interface GMApplication {
  id: number;
  account: number;
  account_username: string;
  application_text: string;
  staff_response: string;
  status: string;
  created_at: string;
  updated_at: string;
  reviewed_by: number | null;
  reviewed_by_username: string | null;
}

export type GMApplicationStatus = 'pending' | 'approved' | 'denied' | 'withdrawn';

// Account invites (#3054) — from /api/staff/invites/
export type AccountInviteStatus = 'pending' | 'redeemed' | 'revoked' | 'expired';

export interface AccountInvite {
  id: number;
  /** Blank on a link that the first person to use it may sign up with (#6087). */
  email: string;
  token: string;
  status: AccountInviteStatus;
  note: string;
  created_at: string;
  expires_at: string;
  redeemed_at: string | null;
  revoked_at: string | null;
  invited_by: number;
  invited_by_username: string;
  redeemed_by: number | null;
  redeemed_by_username: string | null;
}

// Roster-character applications (#3265) — players applying for staff-authored
// characters on the Available shelf, from /api/roster/applications/. Distinct
// from character_creation's DraftApplication (new player-made characters).
export type RosterApplicationStatus = 'pending' | 'approved' | 'denied' | 'withdrawn';

export interface RosterApplicationListItem {
  id: number;
  character_name: string;
  player_username: string;
  status: string;
  status_display: string;
  applied_date: string;
}

export interface RosterApplicationDetail extends RosterApplicationListItem {
  application_text: string;
  review_notes: string;
  reviewed_date: string | null;
  policy_review_info: Record<string, unknown> | null;
}

// Response shape from POST .../review/ — a discriminated union on `action`,
// NOT a RosterApplicationDetail. See RosterApplicationApprovalSerializer.save()
// in world/roster/serializers/applications.py.
export type RosterApplicationReviewResult =
  { action: 'approved'; tenure_created: boolean } | { action: 'denied'; success: boolean };

// Submission status values
export type SubmissionStatus = 'open' | 'reviewed' | 'dismissed';

// Category values for inbox filtering
export type SubmissionCategory =
  | 'player_feedback'
  | 'bug_report'
  | 'player_report'
  | 'character_application'
  | 'gm_application'
  | 'system_error'
  | 'petition'
  | 'catalog_suggestion'
  | 'check_proposal';

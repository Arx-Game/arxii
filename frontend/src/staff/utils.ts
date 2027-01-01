import type { BreadcrumbCrumb } from '@/missions/components/StudioBreadcrumb';
import type { InboxItem, PlayerFeedback, SubmissionStatus } from '@/staff/types';

/** Where staff open an inbox item. A path under `/admin/` is a Django admin page,
 *  outside the web app, so it is a full page load and not a router link. `null` means
 *  nothing in the web app or the admin reviews this kind yet. */
export function detailPath(item: InboxItem): string | null {
  switch (item.source_type) {
    case 'player_feedback':
      return `/staff/feedback/${item.source_pk}`;
    case 'bug_report':
      return `/staff/bug-reports/${item.source_pk}`;
    case 'player_report':
      return `/staff/player-reports/${item.source_pk}`;
    case 'character_application':
      return `/staff/roster-applications/${item.source_pk}`;
    case 'gm_application':
      return `/staff/gm-applications/${item.source_pk}`;
    case 'system_error':
      return `/staff/system-errors/${item.source_pk}`;
    case 'petition':
      return `/staff/petitions/${item.source_pk}`;
    case 'catalog_suggestion':
      return `/admin/arxii/catalogsuggestion/${item.source_pk}/change/`;
    case 'check_proposal':
      return null;
  }
}

export function opensInAdmin(path: string): boolean {
  return path.startsWith('/admin/');
}

export function statusVariant(status: string): 'default' | 'secondary' | 'outline' {
  switch (status) {
    case 'open':
      return 'default';
    case 'reviewed':
      return 'secondary';
    case 'dismissed':
      return 'outline';
    default:
      return 'outline';
  }
}

export const STATUS_OPTIONS: { label: string; value: SubmissionStatus | undefined }[] = [
  { label: 'All', value: undefined },
  { label: 'Open', value: 'open' },
  { label: 'Reviewed', value: 'reviewed' },
  { label: 'Dismissed', value: 'dismissed' },
];

/** The first step of every staff trail. */
export const STAFF_HOME: BreadcrumbCrumb = { label: 'Staff', to: '/staff' };
export const STAFF_INBOX: BreadcrumbCrumb = { label: 'Inbox', to: '/staff/inbox' };

/** Who sent a note: the face they wore and the account, or the account alone (#6180). */
export function feedbackSender(item: PlayerFeedback): string {
  const { reporter_persona_name: name, reporter_account_username: account } = item;
  return name ? `${name} (${account})` : account;
}

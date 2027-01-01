import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { PaginatedResponse } from '@/shared/types';
import type { DraftApplication } from '@/character-creation/types';
import {
  addStaffComment,
  approveApplication,
  claimApplication,
  denyApplication,
  getApplicationDetail,
  getApplications,
  getPendingApplicationCount,
  requestApplicationRevisions,
} from '@/character-creation/api';
import type {
  AccountHistory,
  AccountInvite,
  AccountInviteStatus,
  BugReport,
  GMApplication,
  GMApplicationStatus,
  InboxResponse,
  PlayerFeedback,
  PlayerReport,
  RosterApplicationDetail,
  RosterApplicationListItem,
  RosterApplicationStatus,
  SubmissionCategory,
  SubmissionStatus,
  SystemErrorReport,
} from './types';
import {
  getStaffInbox,
  getAccountHistory,
  getFeedbackList,
  getFeedbackDetail,
  updateFeedbackStatus,
  getBugReportList,
  getBugReportDetail,
  updateBugReportStatus,
  getPlayerReportList,
  getPlayerReportDetail,
  updatePlayerReportStatus,
  getOpenSubmissionCount,
  getSystemErrorList,
  getSystemErrorDetail,
  updateSystemErrorStatus,
  fileBugReportIssue,
  fileSystemErrorIssue,
  getGMApplicationList,
  getGMApplicationDetail,
  updateGMApplication,
  getAccountInviteList,
  fetchVerificationLink,
  issueAccountInvite,
  resendAccountInvite,
  revokeAccountInvite,
  getRosterApplications,
  getRosterApplicationDetail,
  reviewRosterApplication,
  getPendingRosterApplicationCount,
} from './api';

interface FileIssueArgs {
  id: number;
  title: string;
  body: string;
}

export const staffKeys = {
  all: ['staff'] as const,
  applications: (status?: string) => [...staffKeys.all, 'applications', status] as const,
  application: (id: number) => [...staffKeys.all, 'application', id] as const,
  pendingCount: () => [...staffKeys.all, 'pending-count'] as const,
  inbox: (categories?: SubmissionCategory[], page?: number, includeIgnored?: boolean) =>
    [...staffKeys.all, 'inbox', categories, page, includeIgnored ?? false] as const,
  inboxCount: () => [...staffKeys.all, 'inbox-count'] as const,
  feedback: (status?: string, page?: number, creationStage?: number) =>
    [...staffKeys.all, 'feedback', status, page, creationStage] as const,
  feedbackDetail: (id: number) => [...staffKeys.all, 'feedback-detail', id] as const,
  bugReports: (status?: string, page?: number) =>
    [...staffKeys.all, 'bug-reports', status, page] as const,
  bugReportDetail: (id: number) => [...staffKeys.all, 'bug-report-detail', id] as const,
  playerReports: (status?: string, page?: number) =>
    [...staffKeys.all, 'player-reports', status, page] as const,
  playerReportDetail: (id: number) => [...staffKeys.all, 'player-report-detail', id] as const,
  systemErrors: (status?: string, page?: number) =>
    [...staffKeys.all, 'system-errors', status, page] as const,
  systemErrorDetail: (id: number) => [...staffKeys.all, 'system-error-detail', id] as const,
  accountHistory: (id: number) => [...staffKeys.all, 'account-history', id] as const,
  gmApplications: (status?: string, page?: number) =>
    [...staffKeys.all, 'gm-applications', status, page] as const,
  gmApplicationDetail: (id: number) => [...staffKeys.all, 'gm-application-detail', id] as const,
  accountInvites: (status?: string, page?: number) =>
    [...staffKeys.all, 'account-invites', status, page] as const,
  rosterApplications: (status?: string, page?: number) =>
    [...staffKeys.all, 'roster-applications', status, page] as const,
  rosterApplication: (id: number) => [...staffKeys.all, 'roster-application', id] as const,
  rosterApplicationPendingCount: () =>
    [...staffKeys.all, 'roster-application-pending-count'] as const,
};

export function useApplications(statuses: readonly string[] = [], page = 1) {
  return useQuery<PaginatedResponse<DraftApplication>>({
    queryKey: [...staffKeys.applications(statuses.join(',')), page],
    queryFn: () => getApplications(statuses, page),
  });
}

export function useApplicationDetail(id: number | undefined) {
  return useQuery({
    queryKey: staffKeys.application(id!),
    queryFn: () => getApplicationDetail(id!),
    enabled: !!id,
  });
}

export function usePendingApplicationCount(enabled = true) {
  return useQuery({
    queryKey: staffKeys.pendingCount(),
    queryFn: getPendingApplicationCount,
    refetchInterval: 60_000,
    enabled,
  });
}

export function useClaimApplication() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: claimApplication,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useApproveApplication() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, comment }: { id: number; comment?: string }) =>
      approveApplication(id, comment),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useRequestRevisions() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, comment }: { id: number; comment: string }) =>
      requestApplicationRevisions(id, comment),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useDenyApplication() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, comment }: { id: number; comment: string }) => denyApplication(id, comment),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useAddStaffComment() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, text }: { id: number; text: string }) => addStaffComment(id, text),
    onSuccess: (_data, { id }) => {
      queryClient.invalidateQueries({ queryKey: staffKeys.application(id) });
    },
  });
}

// =============================================================================
// Staff Inbox Hooks
// =============================================================================

export function useStaffInbox(
  categories?: SubmissionCategory[],
  page?: number,
  includeIgnored?: boolean
) {
  return useQuery<InboxResponse>({
    queryKey: staffKeys.inbox(categories, page, includeIgnored),
    queryFn: () => getStaffInbox(categories, page, undefined, includeIgnored),
    // Switching category keeps the last reply on screen (and its counts) until the
    // new one arrives, so the filter row does not blank out.
    placeholderData: keepPreviousData,
  });
}

export function useOpenSubmissionCount(enabled = true) {
  return useQuery<number>({
    queryKey: staffKeys.inboxCount(),
    queryFn: getOpenSubmissionCount,
    refetchInterval: 60_000,
    enabled,
  });
}

// =============================================================================
// Player Feedback Hooks
// =============================================================================

export function useFeedbackList(status?: SubmissionStatus, page?: number, creationStage?: number) {
  return useQuery<PaginatedResponse<PlayerFeedback>>({
    queryKey: staffKeys.feedback(status, page, creationStage),
    queryFn: () => getFeedbackList(status, page, creationStage),
  });
}

export function useFeedbackDetail(id: number | undefined) {
  return useQuery<PlayerFeedback>({
    queryKey: staffKeys.feedbackDetail(id!),
    queryFn: () => getFeedbackDetail(id!),
    enabled: !!id,
  });
}

export function useUpdateFeedbackStatus() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: SubmissionStatus }) =>
      updateFeedbackStatus(id, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

// =============================================================================
// Bug Report Hooks
// =============================================================================

export function useBugReportList(status?: SubmissionStatus, page?: number) {
  return useQuery<PaginatedResponse<BugReport>>({
    queryKey: staffKeys.bugReports(status, page),
    queryFn: () => getBugReportList(status, page),
  });
}

export function useBugReportDetail(id: number | undefined) {
  return useQuery<BugReport>({
    queryKey: staffKeys.bugReportDetail(id!),
    queryFn: () => getBugReportDetail(id!),
    enabled: !!id,
  });
}

export function useUpdateBugReportStatus() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: SubmissionStatus }) =>
      updateBugReportStatus(id, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useFileBugReportIssue() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, title, body }: FileIssueArgs) => fileBugReportIssue(id, title, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

// =============================================================================
// Player Report Hooks
// =============================================================================

export function usePlayerReportList(status?: SubmissionStatus, page?: number) {
  return useQuery<PaginatedResponse<PlayerReport>>({
    queryKey: staffKeys.playerReports(status, page),
    queryFn: () => getPlayerReportList(status, page),
  });
}

export function usePlayerReportDetail(id: number | undefined) {
  return useQuery<PlayerReport>({
    queryKey: staffKeys.playerReportDetail(id!),
    queryFn: () => getPlayerReportDetail(id!),
    enabled: !!id,
  });
}

export function useUpdatePlayerReportStatus() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: SubmissionStatus }) =>
      updatePlayerReportStatus(id, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

// =============================================================================
// System Error Report Hooks (#1164)
// =============================================================================

export function useSystemErrorList(status?: SubmissionStatus, page?: number) {
  return useQuery<PaginatedResponse<SystemErrorReport>>({
    queryKey: staffKeys.systemErrors(status, page),
    queryFn: () => getSystemErrorList(status, page),
  });
}

export function useSystemErrorDetail(id: number | undefined) {
  return useQuery<SystemErrorReport>({
    queryKey: staffKeys.systemErrorDetail(id!),
    queryFn: () => getSystemErrorDetail(id!),
    enabled: !!id,
  });
}

export function useUpdateSystemErrorStatus() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }: { id: number; status: SubmissionStatus }) =>
      updateSystemErrorStatus(id, status),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useFileSystemErrorIssue() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, title, body }: FileIssueArgs) => fileSystemErrorIssue(id, title, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

// =============================================================================
// GM Application Hooks
// =============================================================================

export function useGMApplicationList(status?: GMApplicationStatus, page?: number) {
  return useQuery<PaginatedResponse<GMApplication>>({
    queryKey: staffKeys.gmApplications(status, page),
    queryFn: () => getGMApplicationList(status, page),
  });
}

export function useGMApplicationDetail(id: number | undefined) {
  return useQuery<GMApplication>({
    queryKey: staffKeys.gmApplicationDetail(id!),
    queryFn: () => getGMApplicationDetail(id!),
    enabled: !!id,
  });
}

export function useUpdateGMApplication() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      data,
    }: {
      id: number;
      data: { status?: GMApplicationStatus; staff_response?: string };
    }) => updateGMApplication(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

// =============================================================================
// Account Invite Hooks (#3054)
// =============================================================================

export function useAccountInviteList(status?: AccountInviteStatus, page?: number) {
  return useQuery<PaginatedResponse<AccountInvite>>({
    queryKey: staffKeys.accountInvites(status, page),
    queryFn: () => getAccountInviteList(status, page),
  });
}

export function useIssueAccountInvite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ email, note }: { email: string; note?: string }) =>
      issueAccountInvite(email, note),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useRevokeAccountInvite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => revokeAccountInvite(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useResendAccountInvite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => resendAccountInvite(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function useFetchVerificationLink() {
  // No cache invalidation: generating a link mutates nothing server-side (#3193).
  return useMutation({
    mutationFn: (email: string) => fetchVerificationLink(email),
  });
}

// =============================================================================
// Roster-Character Application Hooks (#3265)
// =============================================================================

export function useRosterApplications(status?: RosterApplicationStatus, page?: number) {
  return useQuery<PaginatedResponse<RosterApplicationListItem>>({
    queryKey: staffKeys.rosterApplications(status, page),
    queryFn: () => getRosterApplications(status, page),
  });
}

export function useRosterApplicationDetail(id: number | undefined) {
  return useQuery<RosterApplicationDetail>({
    queryKey: staffKeys.rosterApplication(id!),
    queryFn: () => getRosterApplicationDetail(id!),
    enabled: !!id,
  });
}

export function useReviewRosterApplication() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      action,
      reviewNotes,
    }: {
      id: number;
      action: 'approve' | 'deny';
      reviewNotes?: string;
    }) => reviewRosterApplication(id, action, reviewNotes),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: staffKeys.all });
    },
  });
}

export function usePendingRosterApplicationCount(enabled = true) {
  return useQuery({
    queryKey: staffKeys.rosterApplicationPendingCount(),
    queryFn: getPendingRosterApplicationCount,
    refetchInterval: 60_000,
    enabled,
  });
}

/** Every character application no staff member has picked up yet: new characters
 *  waiting for a claim, and roster characters waiting for a decision. */
export function useWaitingApplicationCount(enabled = true): number {
  const { data: fresh } = usePendingApplicationCount(enabled);
  const { data: roster } = usePendingRosterApplicationCount(enabled);
  return (fresh ?? 0) + (roster ?? 0);
}

// =============================================================================
// Account History Hook
// =============================================================================

export function useAccountHistory(accountId: number | undefined) {
  return useQuery<AccountHistory>({
    queryKey: staffKeys.accountHistory(accountId!),
    queryFn: () => getAccountHistory(accountId!),
    enabled: !!accountId,
  });
}

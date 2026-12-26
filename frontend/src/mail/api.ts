import type { PlayerMail, MailFormData, RosterTenureOption } from './types';
import type { PaginatedResponse } from '@/shared/types';
import { apiFetch } from '@/evennia_replacements/api';
import { readErrorDetail } from '@/lib/errors';

export async function fetchMail(page = 1): Promise<PaginatedResponse<PlayerMail>> {
  const res = await apiFetch(`/api/roster/mail/?page=${page}`);
  if (!res.ok) {
    throw new Error('Failed to load mail');
  }
  return res.json();
}

export async function sendMail(data: MailFormData): Promise<void> {
  const res = await apiFetch('/api/roster/mail/', {
    method: 'POST',
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    await readErrorDetail(res, 'Failed to send mail');
  }
}

export async function searchTenures(term: string): Promise<PaginatedResponse<RosterTenureOption>> {
  const res = await apiFetch(`/api/roster/tenures/?search=${encodeURIComponent(term)}`);
  if (!res.ok) {
    throw new Error('Failed to search tenures');
  }
  return res.json();
}

/** Mark a received message as read (idempotent; recipient-only via the scoped queryset). */
export async function markMailRead(id: number): Promise<PlayerMail> {
  const res = await apiFetch(`/api/roster/mail/${id}/mark-read/`, { method: 'POST' });
  if (!res.ok) {
    throw new Error('Failed to mark mail as read');
  }
  return res.json();
}

/** Count of unread, unarchived mail across the requester's tenures. */
export async function fetchUnreadMailCount(): Promise<number> {
  const res = await apiFetch('/api/roster/mail/unread-count/');
  if (!res.ok) {
    throw new Error('Failed to load unread mail count');
  }
  const data: { count: number } = await res.json();
  return data.count;
}

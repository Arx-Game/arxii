import { useState } from 'react';
import { toast } from 'sonner';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { SubmitButton } from '@/components/SubmitButton';
import type { AccountInvite, AccountInviteStatus } from '@/staff/types';
import {
  useAccountInviteList,
  useFetchVerificationLink,
  useIssueAccountInvite,
  useResendAccountInvite,
  useRevokeAccountInvite,
} from '@/staff/queries';
import { StudioBreadcrumb } from '@/missions/components/StudioBreadcrumb';
import { STAFF_HOME } from '@/staff/utils';

const STATUS_OPTIONS: { label: string; value: AccountInviteStatus | undefined }[] = [
  { label: 'All', value: undefined },
  { label: 'Pending', value: 'pending' },
  { label: 'Redeemed', value: 'redeemed' },
  { label: 'Revoked', value: 'revoked' },
  { label: 'Expired', value: 'expired' },
];

function statusVariant(
  status: AccountInviteStatus
): 'default' | 'secondary' | 'destructive' | 'outline' {
  switch (status) {
    case 'pending':
      return 'default';
    case 'redeemed':
      return 'secondary';
    case 'revoked':
    case 'expired':
      return 'destructive';
    default:
      return 'outline';
  }
}

function inviteLink(token: string): string {
  return `${window.location.origin}/register?invite=${token}`;
}

function IssueInviteForm() {
  const [email, setEmail] = useState('');
  const [note, setNote] = useState('');
  const [link, setLink] = useState<string | null>(null);
  const mutation = useIssueAccountInvite();

  const onSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    setLink(null);
    mutation.mutate(
      { email, note },
      {
        onSuccess: (invite) => {
          if (invite.email) {
            toast.success(`Invite sent to ${invite.email}.`);
          } else {
            const url = inviteLink(invite.token);
            setLink(url);
            navigator.clipboard?.writeText(url);
            toast.success('Invite link copied.');
          }
          setEmail('');
          setNote('');
        },
        onError: (err) => {
          toast.error(err instanceof Error ? err.message : 'Failed to issue invite.');
        },
      }
    );
  };

  return (
    <Card className="mb-6">
      <CardContent className="py-4">
        <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="invite-note">Who it's for (optional)</Label>
            <Input id="invite-note" value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="invite-email">Email it to (optional)</Label>
            <Input
              id="invite-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <SubmitButton isLoading={mutation.isPending}>
            {email ? 'Send Invite' : 'Create Invite Link'}
          </SubmitButton>
        </form>
        {link && <p className="mt-3 break-all text-sm text-muted-foreground">{link}</p>}
      </CardContent>
    </Card>
  );
}

/** Fallback when mail cannot reach a registered player (#3193): staff enter the
 * account's email and get its verification link to hand over directly, the same
 * trust model as Copy Link on an invite. */
function VerificationLinkForm() {
  const [email, setEmail] = useState('');
  const [link, setLink] = useState<string | null>(null);
  const mutation = useFetchVerificationLink();

  const onSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    setLink(null);
    mutation.mutate(email, {
      onSuccess: (data) => {
        setLink(data.link);
        navigator.clipboard?.writeText(data.link);
        toast.success('Verification link copied.');
      },
      onError: (err) => {
        toast.error(err instanceof Error ? err.message : 'Failed to generate link.');
      },
    });
  };

  return (
    <Card className="mb-6">
      <CardContent className="py-4">
        <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="verification-email">Verification link for an account</Label>
            <Input
              id="verification-email"
              type="email"
              placeholder="player@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>
          <SubmitButton isLoading={mutation.isPending} disabled={!email}>
            Copy Verification Link
          </SubmitButton>
        </form>
        {link && <p className="mt-3 break-all text-sm text-muted-foreground">{link}</p>}
      </CardContent>
    </Card>
  );
}

function InviteRow({ invite }: { invite: AccountInvite }) {
  const name = invite.email || invite.note || 'Invite link';
  const revoke = useRevokeAccountInvite();
  const resend = useResendAccountInvite();

  const handleCopyLink = () => {
    navigator.clipboard?.writeText(inviteLink(invite.token));
    toast.success('Invite link copied.');
  };

  const handleResend = () => {
    resend.mutate(invite.id, {
      onSuccess: () => toast.success(`Invite re-sent to ${invite.email}.`),
      onError: (err) =>
        toast.error(err instanceof Error ? err.message : 'Failed to resend invite.'),
    });
  };

  const handleRevoke = () => {
    revoke.mutate(invite.id, {
      onSuccess: () => toast.success(`Invite revoked: ${name}.`),
      onError: () => toast.error('Failed to revoke invite.'),
    });
  };

  return (
    <Card>
      <CardContent className="flex items-center justify-between gap-4 py-4">
        <div>
          <p className="font-medium">{name}</p>
          <p className="text-sm text-muted-foreground">
            Invited by {invite.invited_by_username} &middot;{' '}
            {new Date(invite.created_at).toLocaleDateString()}
            {invite.email && invite.note && <> &middot; {invite.note}</>}
            {invite.redeemed_by_username && <> &middot; Joined as {invite.redeemed_by_username}</>}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant={statusVariant(invite.status)}>{invite.status}</Badge>
          {invite.status === 'pending' && (
            <>
              {invite.email && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleResend}
                  disabled={resend.isPending}
                >
                  Resend Email
                </Button>
              )}
              <Button variant="outline" size="sm" onClick={handleCopyLink}>
                Copy Link
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={handleRevoke}
                disabled={revoke.isPending}
              >
                Revoke
              </Button>
            </>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

export function StaffInvitesPage() {
  const [statusFilter, setStatusFilter] = useState<AccountInviteStatus | undefined>(undefined);
  const { data, isLoading } = useAccountInviteList(statusFilter);
  const invites = data?.results;

  const renderInvites = () => {
    if (isLoading) {
      return <p className="text-muted-foreground">Loading...</p>;
    }
    if (!invites?.length) {
      return <p className="text-muted-foreground">No invites found.</p>;
    }
    return (
      <div className="space-y-3">
        {invites.map((invite) => (
          <InviteRow key={invite.id} invite={invite} />
        ))}
      </div>
    );
  };

  return (
    <div className="container mx-auto max-w-4xl px-4 py-8">
      <StudioBreadcrumb className="mb-2" crumbs={[STAFF_HOME, { label: 'Account Invites' }]} />
      <h1 className="mb-6 text-2xl font-bold">Account Invites</h1>

      <IssueInviteForm />
      <VerificationLinkForm />

      <div className="mb-6 flex flex-wrap gap-2">
        {STATUS_OPTIONS.map((opt) => (
          <Button
            key={opt.label}
            variant={statusFilter === opt.value ? 'default' : 'outline'}
            size="sm"
            onClick={() => setStatusFilter(opt.value)}
          >
            {opt.label}
          </Button>
        ))}
      </div>

      {renderInvites()}
    </div>
  );
}

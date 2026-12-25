/**
 * "Needs Attention" band (#3412 slice 2) — grouped by relatedness (see
 * MEMORY: notifications route by relatedness, never merge). An OOC group
 * (Mail) always shows first; a per-character group renders only for
 * a character with something pending (story messages, an event invitation, an org
 * membership offer) — a character with nothing pending gets no group at all.
 *
 * No "boards" row (review fix, ruled, not negotiable): there is no global
 * boards-index surface anywhere in the app (boards only mount in-room/in-org
 * via `BoardPanel`) — a link to `/game` was a false affordance (it isn't a
 * boards surface), so the row was removed rather than pointed at a
 * substitute. The absent-boards-surface seam is recorded at the plan level;
 * do not re-add a link here without a real destination.
 *
 * Invitations are the ones the server says can be answered, each under the
 * character it names (`viewer_character_id`). Offers are matched by
 * `active_persona_id`/`primary_persona_id`.
 */
import { useMemo } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { CountChip, Plate, PlateHead } from '@/components/folio';
import { useMailQuery, useUnreadMailCount } from '@/mail/queries';
import { fetchMyEventInvitations, respondToInvitation } from '@/events/queries';
import type { EventInvitation } from '@/events/types';
import { usePendingMembershipOffersQuery, useRespondToMembershipOffer } from '@/societies/queries';
import type { OrganizationMembershipOffer } from '@/societies/types';
import type { MyRosterEntry } from '@/roster/types';
import { urls } from '@/utils/urls';
import { StoryMessageChip } from './StoryMessageChip';

const invitationsKey = ['events', 'invitations', 'mine'] as const;

/** `entry.active_persona_id`/`primary_persona_id` -> the owning roster entry (mirrors EventInvitations.tsx). */
function buildPersonaToEntry(characters: MyRosterEntry[]): Map<number, MyRosterEntry> {
  const map = new Map<number, MyRosterEntry>();
  for (const entry of characters) {
    if (entry.active_persona_id != null) map.set(entry.active_persona_id, entry);
    if (entry.primary_persona_id != null) map.set(entry.primary_persona_id, entry);
  }
  return map;
}

function InvitationRow({ invitation }: { invitation: EventInvitation }) {
  const queryClient = useQueryClient();
  const respondMutation = useMutation({
    mutationFn: (response: 'accept' | 'decline') => respondToInvitation(invitation.id, response),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: invitationsKey }).catch(() => {});
      toast.success('Your RSVP was sent');
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const when = new Date(invitation.event_scheduled_real_time).toLocaleString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });

  return (
    <li className="flex items-center justify-between gap-2 py-1 text-sm">
      <span className="min-w-0">
        <Link to={urls.event(invitation.event)} className="hover:underline">
          {invitation.event_name}
        </Link>
        <span className="block text-muted-foreground">
          {when}
          {invitation.invited_by_name && `. Invited by ${invitation.invited_by_name}.`}
        </span>
      </span>
      <span className="flex gap-1">
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-6 rounded-none px-2 text-xs"
          disabled={respondMutation.isPending}
          onClick={() => respondMutation.mutate('accept')}
        >
          Accept
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-6 rounded-none px-2 text-xs"
          disabled={respondMutation.isPending}
          onClick={() => respondMutation.mutate('decline')}
        >
          Decline
        </Button>
      </span>
    </li>
  );
}

function OfferRow({ offer }: { offer: OrganizationMembershipOffer }) {
  const respondMutation = useRespondToMembershipOffer();

  return (
    <li className="flex items-center justify-between gap-2 py-1 text-sm">
      {/* PLACEHOLDER copy */}
      <span>Offer to join {offer.organization_name}</span>
      <span className="flex gap-1">
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="h-6 rounded-none px-2 text-xs"
          disabled={respondMutation.isPending}
          onClick={() => respondMutation.mutate({ offerId: offer.id, response: 'accept' })}
        >
          Accept
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-6 rounded-none px-2 text-xs"
          disabled={respondMutation.isPending}
          onClick={() => respondMutation.mutate({ offerId: offer.id, response: 'decline' })}
        >
          Decline
        </Button>
      </span>
    </li>
  );
}

export function AttentionBand({ characters }: { characters: MyRosterEntry[] }) {
  const unreadMail = useUnreadMailCount();
  // The paginated list's total distinguishes "no mail at all" from "all read"
  // for the row's state line — read mail stays reviewable either way, so the
  // row is always a live link, never a dead placeholder (Dan's copy ruling,
  // 2026-08-31).
  const { data: mailPage } = useMailQuery(1);
  const totalMail = mailPage?.count ?? 0;

  const { data: invitationsPage } = useQuery({
    queryKey: invitationsKey,
    queryFn: fetchMyEventInvitations,
  });
  const { data: offersPage } = usePendingMembershipOffersQuery();

  const personaToEntry = useMemo(() => buildPersonaToEntry(characters), [characters]);

  const invitationsByEntry = useMemo(() => {
    const map = new Map<number, EventInvitation[]>();
    for (const inv of invitationsPage?.results ?? []) {
      const entry = characters.find((c) => c.character_id === inv.viewer_character_id);
      if (!entry) continue;
      const list = map.get(entry.id) ?? [];
      list.push(inv);
      map.set(entry.id, list);
    }
    return map;
  }, [invitationsPage, characters]);

  const offersByEntry = useMemo(() => {
    const map = new Map<number, OrganizationMembershipOffer[]>();
    for (const offer of offersPage?.results ?? []) {
      if (offer.to_persona == null) continue;
      const entry = personaToEntry.get(offer.to_persona);
      if (!entry) continue;
      const list = map.get(entry.id) ?? [];
      list.push(offer);
      map.set(entry.id, list);
    }
    return map;
  }, [offersPage, personaToEntry]);

  const characterGroups = characters.filter((entry) => {
    const invites = invitationsByEntry.get(entry.id) ?? [];
    const offers = offersByEntry.get(entry.id) ?? [];
    return entry.unread_narrative_count > 0 || invites.length > 0 || offers.length > 0;
  });

  return (
    <Plate className="p-4">
      <PlateHead as="h2" className="mb-3">
        Needs Attention
      </PlateHead>

      <div className={characterGroups.length === 0 ? 'space-y-1' : 'space-y-1 border-b pb-3'}>
        <div className="flex items-center justify-between text-sm">
          <Link to="/profile/mail" className="hover:underline">
            Mail
          </Link>
          {unreadMail > 0 ? (
            <CountChip
              count={unreadMail}
              label={unreadMail === 1 ? 'unread message' : 'unread messages'}
            />
          ) : (
            // Empty-vs-all-read are different facts and read differently;
            // nothing renders until the list has answered which it is.
            mailPage != null && (
              <span className="text-muted-foreground">
                {totalMail > 0 ? 'Nothing unread.' : 'Empty, alas.'}
              </span>
            )
          )}
        </div>
      </div>

      {characterGroups.length > 0 && (
        <div className="space-y-4 pt-3">
          {characterGroups.map((entry) => {
            const invites = invitationsByEntry.get(entry.id) ?? [];
            const offers = offersByEntry.get(entry.id) ?? [];
            return (
              <div key={entry.id}>
                <PlateHead as="h3" className="mb-1">
                  {entry.name}
                </PlateHead>
                <ul className="divide-y">
                  {entry.unread_narrative_count > 0 && (
                    <li className="flex items-center justify-between py-1 text-sm">
                      <Link
                        to={`/characters/${entry.id}?section=growth#messages`}
                        className="hover:underline"
                      >
                        Story messages
                      </Link>
                      <StoryMessageChip entry={entry} />
                    </li>
                  )}
                  {invites.map((inv) => (
                    <InvitationRow key={inv.id} invitation={inv} />
                  ))}
                  {offers.map((offer) => (
                    <OfferRow key={offer.id} offer={offer} />
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
    </Plate>
  );
}

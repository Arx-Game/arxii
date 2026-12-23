/**
 * AudereOfferDialog — the single most dramatic prompt in combat (#873).
 *
 * Renders the Audere offer with full ceremony: the gate's stakes from
 * AudereThreshold, and — when present — the corruption advisory VERBATIM in a
 * role="alert" block (risk-is-always-explicit; the "character loss" sentence
 * must reach the player unedited).
 *
 * The heading is staff-authored (`offer_title`, #4101) and arrives as '' when
 * no AudereThreshold is configured; the dialog then keeps an accessible name
 * through a screen-reader-only fallback (#4101 final review, F10).
 */

import { Flame } from 'lucide-react';
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import type { PendingAudereOffer } from '@/magic/types';

/** Accessible name for the offer when the server's authored title or strip label is blank. */
export const AUDERE_OFFER_FALLBACK_NAME = 'Audere offer';

/**
 * The system line telling the player their control lowered the Soulfray stage the
 * offer needed (#4740). Mirrors the telnet `accept` listing's `control_lowered_line`.
 */
function controlLoweredLine(stagesLowered: number): string {
  if (stagesLowered <= 0) return '';
  const amount = stagesLowered === 1 ? 'one Soulfray stage' : `${stagesLowered} Soulfray stages`;
  return `Your control lets you break through ${amount} earlier than usual.`;
}

interface AudereOfferDialogProps {
  offer: PendingAudereOffer;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onAccept: () => void;
  onDecline: () => void;
  isPending: boolean;
  /** When set, renders a role="alert" failure line above the footer. */
  errorMessage?: string | null;
}

export function AudereOfferDialog({
  offer,
  open,
  onOpenChange,
  onAccept,
  onDecline,
  isPending,
  errorMessage = null,
}: AudereOfferDialogProps) {
  const controlLine = controlLoweredLine(offer.stages_lowered_by_control);
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent className="border-fuchsia-500/60 shadow-[0_0_60px_-12px] shadow-fuchsia-500/50">
        <AlertDialogHeader>
          <AlertDialogTitle className="flex items-center gap-2 text-2xl font-bold tracking-wide text-fuchsia-400">
            <Flame className="h-7 w-7" />
            {offer.offer_title || <span className="sr-only">{AUDERE_OFFER_FALLBACK_NAME}</span>}
          </AlertDialogTitle>
          <AlertDialogDescription className="text-base" data-testid="audere-offer-body">
            {offer.offer_body_text}
            {offer.reveal_framing_text ? (
              <span data-testid="audere-reveal-framing" className="text-fuchsia-300">
                {' '}
                {offer.reveal_framing_text}
              </span>
            ) : null}
          </AlertDialogDescription>
        </AlertDialogHeader>

        {controlLine ? (
          <p data-testid="audere-control-line" className="text-sm italic text-fuchsia-200">
            {controlLine}
          </p>
        ) : null}

        <div className="grid grid-cols-2 gap-3 rounded-md border border-fuchsia-500/30 bg-fuchsia-950/20 p-3 text-sm">
          <div>
            <span className="font-semibold text-fuchsia-300">+{offer.intensity_bonus}</span>{' '}
            Intensity
          </div>
          {offer.anima_pool_bonus > 0 ? (
            <div>
              <span className="font-semibold text-fuchsia-300">+{offer.anima_pool_bonus}</span>{' '}
              Anima maximum
            </div>
          ) : null}
        </div>

        {offer.advisory_text ? (
          <div
            role="alert"
            className="rounded-md border border-red-600/60 bg-red-950/40 p-3 text-sm font-medium text-red-200"
          >
            {offer.advisory_text}
          </div>
        ) : null}

        {errorMessage ? (
          <div
            role="alert"
            data-testid="audere-respond-error"
            className="rounded-md border border-red-600/60 bg-red-950/40 p-3 text-sm font-medium text-red-200"
          >
            {errorMessage}
          </div>
        ) : null}

        <AlertDialogFooter>
          <Button variant="outline" onClick={onDecline} disabled={isPending}>
            Hold Fast
          </Button>
          <Button
            className="bg-fuchsia-600 text-white hover:bg-fuchsia-500"
            onClick={onAccept}
            disabled={isPending}
          >
            <Flame className="mr-1.5 h-4 w-4" />
            Break Through
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

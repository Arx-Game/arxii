import { useEffect, useState } from 'react';
import { toast } from 'sonner';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';

import { AnimaRitualEditDialog } from '@/magic/components/AnimaRitualEditDialog';
import { useBrowsingIdentity } from '@/roster/useBrowsingIdentity';

import {
  endInteraction,
  resolveOffer,
  startInteraction,
  type InteractionOffer,
  type InteractionState,
} from '../interaction';

/** The offer that hands over to the ritual form: the player designs the ritual there (#5603). */
const ANIMA_RITUAL_OFFER: InteractionOffer['kind'] = 'anima_ritual';

interface NPCInteractionDialogProps {
  roleId: number;
  /** Dialog heading, e.g. "Summon the Blighton representative". */
  title: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Fired after a final offer resolves (refetch the books). */
  onConcluded?: () => void;
}

/**
 * The generic summoned-NPC loop (#930): start an interaction with a role,
 * pick from its offer menu, watch results land, done. Backed by the
 * npc_services InteractionViewSet state machine (one per character, and a new start
 * replaces the one that character left).
 *
 * An anima ritual offer ends the conversation and opens the ritual form in its place.
 */
export function NPCInteractionDialog({
  roleId,
  title,
  open,
  onOpenChange,
  onConcluded,
}: NPCInteractionDialogProps) {
  const [state, setState] = useState<InteractionState | null>(null);
  const [busy, setBusy] = useState(false);
  const [writingRitual, setWritingRitual] = useState(false);
  // The dangerous job she picked, until she takes it or goes back (#6119).
  const [risky, setRisky] = useState<InteractionOffer | null>(null);
  // The ritual form is for the character this tab plays, the one the NPC is talking to.
  const { entry } = useBrowsingIdentity();

  useEffect(() => {
    if (!open) {
      setState(null);
      setWritingRitual(false);
      setRisky(null);
      return;
    }
    let cancelled = false;
    setBusy(true);
    startInteraction(roleId)
      .then((fresh) => {
        if (!cancelled) setState(fresh);
      })
      .catch((error: Error) => {
        toast.error(error.message);
        onOpenChange(false);
      })
      .finally(() => {
        if (!cancelled) setBusy(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- start once per open
  }, [open, roleId]);

  const close = (dialogOpen: boolean) => {
    if (!dialogOpen && state && !state.closed) {
      void endInteraction().catch(() => undefined);
    }
    onOpenChange(dialogOpen);
  };

  const pick = (offer: InteractionOffer, acknowledgeRisk = false) => {
    setBusy(true);
    resolveOffer(offer.id, acknowledgeRisk)
      .then((fresh) => {
        setState(fresh);
        setRisky(fresh.risk_warning ? offer : null);
        if (offer.kind === ANIMA_RITUAL_OFFER) {
          // The form says the rest; the message is for a player who has no form.
          setWritingRitual(true);
        } else if (fresh.last_result_message) {
          toast.success(fresh.last_result_message);
        }
        if (fresh.closed) {
          onConcluded?.();
        }
      })
      .catch((error: Error) => toast.error(error.message))
      .finally(() => setBusy(false));
  };

  if (open && writingRitual && entry) {
    return (
      <AnimaRitualEditDialog
        ritual={null}
        characterSheetId={entry.character_id}
        open
        onOpenChange={close}
      />
    );
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>
            {state?.closed
              ? (state.last_result_message ?? 'The matter is settled.')
              : 'They hear you out.'}
          </DialogDescription>
        </DialogHeader>
        {busy && !state && <p className="text-sm text-muted-foreground">Sending for them…</p>}
        {risky && state?.risk_warning && (
          <div className="space-y-3">
            <p className="text-sm font-medium">{risky.label}</p>
            <p className="whitespace-pre-line text-sm">{state.risk_warning}</p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" disabled={busy} onClick={() => setRisky(null)}>
                Back
              </Button>
              <Button disabled={busy} onClick={() => pick(risky, true)}>
                Take the job
              </Button>
            </div>
          </div>
        )}
        {state && !state.closed && !risky && (
          <div className="flex flex-col gap-2">
            {state.available_offers.length === 0 && (
              <p className="text-sm text-muted-foreground">
                They have nothing to offer you right now.
              </p>
            )}
            {state.available_offers.map((offer) => (
              <Button
                key={offer.id}
                variant="outline"
                className="h-auto flex-wrap justify-between whitespace-normal py-2"
                disabled={busy || (offer.kind === ANIMA_RITUAL_OFFER && !entry)}
                onClick={() => pick(offer)}
              >
                <span>{offer.label}</span>
                {offer.is_final && <Badge variant="secondary">concludes</Badge>}
                {offer.price && (
                  <span className="basis-full text-left text-sm font-normal text-muted-foreground">
                    {offer.price.display}
                  </span>
                )}
                {offer.price?.teaching_line && (
                  <span className="basis-full text-left text-sm font-normal text-muted-foreground">
                    {offer.price.teaching_line}
                  </span>
                )}
                {offer.price?.fit_line && (
                  // The app's positive-text pair (the same one other success lines use).
                  <span className="basis-full text-left text-sm font-normal text-emerald-600 dark:text-emerald-400">
                    {offer.price.fit_line}
                  </span>
                )}
                {offer.price?.outsider_line && (
                  // The app's warning-text pair (amber), under the fit line.
                  <span className="basis-full text-left text-sm font-normal text-amber-700 dark:text-amber-400">
                    {offer.price.outsider_line}
                  </span>
                )}
              </Button>
            ))}
          </div>
        )}
        {state?.closed && (
          <Button onClick={() => close(false)} className="self-end">
            Done
          </Button>
        )}
      </DialogContent>
    </Dialog>
  );
}

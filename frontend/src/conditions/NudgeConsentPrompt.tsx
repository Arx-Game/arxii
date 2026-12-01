/**
 * NudgeConsentPrompt (#5347, demo Screen 4, the patient's frame).
 *
 * A cast can offer its target a behaviour-changing nudge: the technique's own condition, the
 * caster's signature's, or a vow perk's. The rest of the cast lands at once; only the nudge is
 * held, suppressed, until the target answers. This lists each held nudge with Accept and
 * Decline, answered through the `answer_condition_consent` registry action, and renders
 * nothing when none is waiting.
 */

import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { useDispatchPlayerAction } from '@/combat/queries';
import { isDispatchFailure } from '@/combat/types';
import type { ConditionInstance } from './api';
import { awaitingConsentKey, useAwaitingConsentConditions } from './queries';

interface NudgeConsentPromptProps {
  /** The active puppet's ObjectDB/CharacterSheet pk, or null/undefined with none active. */
  characterId?: number | null;
}

/**
 * The same sentence the telnet offer line opens with, naming the part of the cast that offers
 * the nudge: "Healer A's Mending Light mended you. Their vow perk Hands That Lift also offers
 * X.", "Ysmay's Honeyed Words reached you and offers X.", or "... Their signature Wolf's Hunger
 * also offers X." A technique that is not a heal "reached you" instead.
 */
function offerSentence(nudge: ConditionInstance): string {
  const caster = nudge.source_character_name;
  const technique = nudge.source_technique_name;
  if (!caster || !technique) return `A nudge is waiting for you: ${nudge.name}.`;
  const reached = nudge.source_technique_is_mend ? 'mended you' : 'reached you';
  const lead = `${caster}'s ${technique} ${reached}`;
  if (nudge.nudge_source === 'technique') return `${lead} and offers ${nudge.name}.`;
  const part = nudge.nudge_source === 'signature' ? 'Their signature' : 'Their vow perk';
  const named = nudge.nudge_source_name ? `${part} ${nudge.nudge_source_name}` : part;
  return `${lead}. ${named} also offers ${nudge.name}.`;
}

export function NudgeConsentPrompt({ characterId }: NudgeConsentPromptProps) {
  const id = characterId ?? null;
  const { data: nudges = [] } = useAwaitingConsentConditions(id);
  const { mutate, isPending } = useDispatchPlayerAction(id ?? 0);
  const queryClient = useQueryClient();

  if (nudges.length === 0) return null;

  const answer = (nudge: ConditionInstance, accept: boolean) => {
    mutate(
      {
        ref: { backend: 'registry', registry_key: 'answer_condition_consent' },
        kwargs: { condition_instance_id: nudge.id, accept },
      },
      {
        onSuccess: (result) => {
          if (result.message) {
            if (isDispatchFailure(result)) toast.error(result.message);
            else toast.success(result.message);
          }
          void queryClient.invalidateQueries({ queryKey: awaitingConsentKey(id) });
        },
        onError: (error: Error) => toast.error(error.message),
      }
    );
  };

  return (
    <div className="space-y-2" data-testid="nudge-consent-prompt">
      {nudges.map((nudge) => (
        <div
          key={nudge.id}
          className="space-y-2 rounded-md border border-amber-500/60 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-200"
          data-testid={`nudge-consent-${nudge.id}`}
        >
          <p>{offerSentence(nudge)}</p>
          {nudge.description && <p>{nudge.description}</p>}
          <p className="font-medium">
            {nudge.source_technique_is_mend
              ? 'Decline, and you keep the heal.'
              : 'Decline, and the rest of the cast stays.'}
          </p>
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={isPending}
              onClick={() => answer(nudge, true)}
              data-testid={`nudge-accept-${nudge.id}`}
            >
              Accept the nudge
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={isPending}
              onClick={() => answer(nudge, false)}
              data-testid={`nudge-decline-${nudge.id}`}
            >
              Decline the nudge
            </Button>
          </div>
        </div>
      ))}
    </div>
  );
}

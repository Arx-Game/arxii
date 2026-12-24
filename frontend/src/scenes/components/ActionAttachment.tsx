import { useState, useMemo, useCallback, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Zap, X, Loader2, Check } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { useAppSelector } from '@/store/hooks';
import { useMyRosterEntriesQuery } from '@/roster/queries';
import { useActionResult } from '@/hooks/actionResultBus';
import type { ActionResultPayload } from '@/hooks/types';
import { isMapOnlyAction } from '@/combat/roundActionHelpers';
import { usePersonaMenuQuery } from '@/game/persona-menu/personaMenuApi';
import { actionListKey, actionRoute } from '../actionRoute';
import { fetchPeopleHere, peopleHereKeys, useAvailableActionsQuery } from '../actionQueries';
import type { ActionAttachmentInfo, PlayerAction } from '../actionTypes';
import { takesAim, takesThreadPull } from '../hooks/useActionSetUp';
import { TargetPicker } from './TargetPicker';

/** Who the composer's line is addressed to first, when the room names their persona. */
export interface AttachmentTarget {
  name: string;
  personaId: number;
}

interface ActionAttachmentProps {
  sceneId: string;
  attachment: ActionAttachmentInfo | null;
  onAttach: (action: ActionAttachmentInfo) => void;
  onDetach: () => void;
  /**
   * The first persona the composer's line is addressed to (#5381). With one chosen, the
   * list also offers what the server lets this character do to them (the persona menu's
   * own `scene_actions`), attached on that persona as the menu's "Attach to Pose" attaches
   * it, so the composer shows the same set-up: effort, thread pull and aim.
   */
  target?: AttachmentTarget | null;
  /** Correlation id for the send that owns this attachment. */
  actionRequestId?: string | null;
}

export function ActionAttachment({
  sceneId: _sceneId,
  attachment,
  onAttach,
  onDetach,
  target = null,
  actionRequestId = null,
}: ActionAttachmentProps) {
  const [open, setOpen] = useState(false);
  // An action from the general list, waiting for the player to say who it is done to (#5777).
  const [targetingAction, setTargetingAction] = useState<PlayerAction | null>(null);

  // Resolve active character to numeric ObjectDB pk — same pattern as FocusPanel.
  const activeCharacterName = useAppSelector((state) => state.game.active);
  const { data: myRosterEntries = [] } = useMyRosterEntriesQuery();
  const characterId = useMemo(
    () => myRosterEntries.find((e) => e.name === activeCharacterName)?.character_id ?? null,
    [myRosterEntries, activeCharacterName]
  );

  const { data, isLoading } = useAvailableActionsQuery(characterId, {
    enabled: open,
    staleTime: 30_000,
  });

  // What may be done to the composer's target, asked of the server only while the list is
  // open and someone is chosen.
  const { data: targetMenu } = usePersonaMenuQuery(
    characterId,
    target?.personaId ?? 0,
    open && target !== null
  );
  // The generated shape drifts from the hand-written `PlayerAction` (see `PersonaMenu`).
  const targetActions = ((targetMenu?.scene_actions ?? []) as unknown as PlayerAction[]).filter(
    (action) => action.prerequisite_met && actionRoute(action) === 'ask'
  );
  // Who she sees here, listed by the server, as the action panel's picker lists them.
  const { data: peopleHere = [] } = useQuery({
    queryKey: peopleHereKeys.forCharacter(characterId ?? 0),
    queryFn: () => fetchPeopleHere(characterId!),
    enabled: targetingAction !== null && characterId !== null && characterId > 0,
  });

  // #3760 demo-fidelity review Finding 2 — the attached action's own
  // acknowledged/pending identity (demo Screen 7's "✓ <name> · acknowledged"
  // badge next to the composer's Send button). This still assumes the next
  // `action_result` on the bus is this dispatch's response: unlike
  // `CommandInput.tsx`'s own `handleActionResult` (which now matches on
  // `ActionResultPayload.client_request_id`, #3781), an attached action has
  // no client-minted id of its own to correlate against here, so the gap
  // this component's own attachment identity guards against
  // (`attachmentIdentity`, below) is a real, if narrow, exposure — a
  // different action's success while this one is in flight would flip
  // `acknowledged` early.
  // Resets to `pending` whenever a DIFFERENT action gets attached (a fresh
  // attachment is a fresh, unconfirmed attempt); stays `pending` across
  // re-renders of the SAME attachment until a successful result arrives.
  const attachmentIdentity = attachment
    ? `${attachment.actionKey}:${attachment.target ?? ''}`
    : null;
  const [acknowledged, setAcknowledged] = useState(false);
  useEffect(() => {
    setAcknowledged(false);
  }, [attachmentIdentity]);
  const handleActionResult = useCallback(
    (payload: ActionResultPayload) => {
      if (
        attachmentIdentity &&
        payload.success &&
        (actionRequestId == null || payload.client_request_id === actionRequestId)
      )
        setAcknowledged(true);
    },
    [attachmentIdentity, actionRequestId]
  );
  useActionResult(handleActionResult);

  /** Attach an action on the persona it is done to. */
  function attach(action: PlayerAction, on: AttachmentTarget) {
    const techniqueId = action.ref.technique_id ?? undefined;
    const actionKey =
      action.ref.registry_key ??
      action.action_template?.name.toLowerCase() ??
      action.display_name.toLowerCase();
    onAttach({
      actionKey,
      name: action.display_name,
      target: on.name,
      requiresTarget: true,
      techniqueId,
      targetPersonaId: on.personaId,
      takesPull: takesThreadPull(action),
      takesAim: takesAim(action),
    });
    setOpen(false);
  }

  /** An action from the general list names nobody yet, so it asks who first (#5777). */
  function askForTarget(action: PlayerAction) {
    setOpen(false);
    setTargetingAction(action);
  }

  function handleTargetPicked(ids: number[]) {
    const person = peopleHere.find((p) => p.persona_id === ids[0]);
    if (targetingAction !== null && person !== undefined) {
      attach(targetingAction, { name: person.name, personaId: person.persona_id });
    }
    setTargetingAction(null);
  }

  const availableActions: PlayerAction[] = (data?.results ?? [])
    // Moves, stunts and GM placements live on the map and combat panels (#4675). A line can
    // carry only an action that is asked of somebody (#5777).
    .filter(
      (a) =>
        a.prerequisite_met &&
        !isMapOnlyAction(a) &&
        actionRoute(a) === 'ask' &&
        a.target_spec !== null
    );
  const hasActions = availableActions.length > 0 || targetActions.length > 0;

  return (
    <div className="flex items-center gap-1">
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label="Attach action"
            title={attachment ? 'Click to detach action' : 'Attach action'}
            className={`flex h-6 w-6 items-center justify-center rounded text-xs hover:bg-accent hover:text-accent-foreground ${
              attachment ? 'bg-accent text-accent-foreground' : ''
            }`}
            onClick={(e) => {
              if (attachment) {
                e.preventDefault();
                onDetach();
              }
            }}
          >
            <Zap className="h-3.5 w-3.5" />
          </button>
        </PopoverTrigger>
        <PopoverContent
          side="top"
          align="start"
          className="w-56 p-2"
          // The target picker opens as this list closes. Handing the focus back to the button
          // would read as a press outside the picker and close it at once.
          onCloseAutoFocus={(event) => {
            if (targetingAction !== null) event.preventDefault();
          }}
        >
          {isLoading && (
            <div className="flex items-center gap-2 p-2 text-sm text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Loading...
            </div>
          )}
          {data && !hasActions && (
            <p className="p-2 text-sm text-muted-foreground">No actions available</p>
          )}
          {data && hasActions && (
            <div className="space-y-1">
              {target !== null && targetActions.length > 0 && (
                <fieldset aria-label={target.name} className="m-0 min-w-0 space-y-1 border-0 p-0">
                  <p className="px-2 pt-1 text-xs font-medium text-muted-foreground">
                    {target.name}
                  </p>
                  {targetActions.map((action) => (
                    <button
                      key={`on-${actionListKey(action)}`}
                      type="button"
                      className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm hover:bg-accent hover:text-accent-foreground"
                      onClick={() => attach(action, target)}
                    >
                      <Zap className="h-3.5 w-3.5 shrink-0" />
                      <span>{action.display_name}</span>
                    </button>
                  ))}
                  {availableActions.length > 0 && <hr className="border-border" />}
                </fieldset>
              )}
              {availableActions.map((action) => (
                <button
                  key={actionListKey(action)}
                  type="button"
                  className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm hover:bg-accent hover:text-accent-foreground"
                  onClick={() => askForTarget(action)}
                >
                  <Zap className="h-3.5 w-3.5 shrink-0" />
                  <span>{action.display_name}</span>
                </button>
              ))}
            </div>
          )}
        </PopoverContent>
      </Popover>

      {targetingAction?.target_spec && (
        <TargetPicker
          spec={targetingAction.target_spec}
          card={targetingAction.check_card}
          actionName={targetingAction.display_name}
          candidates={peopleHere.map((p) => ({ id: p.persona_id, name: p.name }))}
          onConfirm={handleTargetPicked}
          onCancel={() => setTargetingAction(null)}
        />
      )}

      {/* #3760 demo-fidelity review Finding 1 (round 2): Screen 7 shows ONE
          combined pill (check icon, action name, dot separator, then
          "acknowledged"), not the action chip and the acknowledged/pending
          status as two adjacent elements. The status (icon + text) is
          nested inside this same detach button, after the name and before
          the target text/detach-X, so it reads as one pill while the button
          keeps its exact pre-existing detach behavior (aria-label, onClick,
          structure) tests already cover. */}
      {attachment && (
        <button
          type="button"
          aria-label="Detach action"
          onClick={onDetach}
          className="flex items-center gap-1 rounded-full bg-accent px-2 py-0.5 text-xs text-accent-foreground hover:bg-accent/80"
        >
          <Zap className="h-3 w-3" />
          {attachment.name}
          <span
            data-testid="action-attachment-status"
            className={`flex items-center gap-1 ${
              acknowledged ? 'text-emerald-600' : 'text-amber-600'
            }`}
          >
            <span aria-hidden="true">&middot;</span>
            {acknowledged ? (
              <Check className="h-3 w-3" aria-hidden="true" />
            ) : (
              <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
            )}
            {acknowledged ? 'acknowledged' : 'pending'}
          </span>
          {attachment.requiresTarget && (
            <span className="text-muted-foreground">
              {attachment.target ? `\u2192 ${attachment.target}` : '(select target)'}
            </span>
          )}
          <X className="ml-1 h-3 w-3" />
        </button>
      )}
    </div>
  );
}

/**
 * A stage's typed fields, saved as one draft PATCH (#5369).
 *
 * Gift and Identity each hold a few text fields in a react-hook-form. This registers one
 * save of them with the page: the page runs it before the stage changes and, quietly, when
 * a field is left. Nothing is sent while the form is clean, and a save that answers clears
 * the form's dirty state so the next field left does not send the same values again.
 */

import { useCallback, useEffect } from 'react';
import { useUpdateDraft } from './queries';
import type { BeforeLeave } from './types';

type RegisterBeforeLeave = (check: BeforeLeave) => (() => void) | void;

/** The part of a react-hook-form this reads: its values, its dirty flag, its reset. */
interface StageForm<Values> {
  formState: { isDirty: boolean };
  getValues: () => Values;
  reset: (values: Values) => void;
}

export function useStageFormSave<Values extends object>(
  draftId: number,
  form: StageForm<Values>,
  onRegisterBeforeLeave: RegisterBeforeLeave | undefined
): void {
  const updateDraft = useUpdateDraft();
  const { getValues, reset } = form;
  // Read during render: react-hook-form tracks only the form state a render reads.
  const isDirty = form.formState.isDirty;

  const save = useCallback<BeforeLeave>(
    async (options) => {
      if (!isDirty) return true;
      try {
        await updateDraft.mutateAsync({ draftId, data: { draft_data: { ...getValues() } } });
        reset(getValues());
        return true;
      } catch {
        if (options?.quiet) return false;
        return window.confirm('Failed to save. Discard changes and continue?');
      }
    },
    [draftId, updateDraft, isDirty, getValues, reset]
  );

  useEffect(() => {
    if (!onRegisterBeforeLeave) return;
    // Return the unregister as cleanup (2026-07 audit): without it, an unmounted stage's
    // save closure stayed registered and re-fired on every later navigation, PATCHing
    // stale values over newer edits.
    return onRegisterBeforeLeave(save) ?? undefined;
  }, [onRegisterBeforeLeave, save]);
}

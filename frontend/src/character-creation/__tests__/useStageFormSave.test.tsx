/**
 * The save Gift and Identity share (#5369): nothing is sent for a clean form, a changed
 * field is sent once, and a quiet save that fails asks the player nothing.
 */

import { act, renderHook } from '@testing-library/react';
import { useForm } from 'react-hook-form';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { BeforeLeave } from '../types';
import { useStageFormSave } from '../useStageFormSave';

const mutateAsync = vi.fn();
vi.mock('../queries', () => ({ useUpdateDraft: () => ({ mutateAsync }) }));

interface Values {
  concept: string;
}

function mount() {
  let registered: BeforeLeave | null = null;
  const register = (check: BeforeLeave) => {
    registered = check;
  };
  const hook = renderHook(() => {
    const form = useForm<Values>({ defaultValues: { concept: '' } });
    useStageFormSave<Values>(7, form, register);
    return form;
  });
  return { form: () => hook.result.current, save: (quiet: boolean) => registered!({ quiet }) };
}

describe('useStageFormSave', () => {
  beforeEach(() => {
    mutateAsync.mockReset();
    mutateAsync.mockResolvedValue({});
  });

  it('sends nothing while the form is clean', async () => {
    const { save } = mount();
    await act(async () => {
      expect(await save(true)).toBe(true);
    });
    expect(mutateAsync).not.toHaveBeenCalled();
  });

  it('sends a changed field once, then nothing until it changes again', async () => {
    const { form, save } = mount();
    act(() => form().setValue('concept', 'A quiet knife', { shouldDirty: true }));
    await act(async () => {
      expect(await save(true)).toBe(true);
    });
    expect(mutateAsync).toHaveBeenCalledWith({
      draftId: 7,
      data: { draft_data: { concept: 'A quiet knife' } },
    });
    await act(async () => {
      await save(true);
    });
    expect(mutateAsync).toHaveBeenCalledTimes(1);
  });

  it('asks nothing when a quiet save fails, and asks before leaving', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    mutateAsync.mockRejectedValue(new Error('refused'));
    const { form, save } = mount();
    act(() => form().setValue('concept', 'A quiet knife', { shouldDirty: true }));
    await act(async () => {
      expect(await save(true)).toBe(false);
    });
    expect(confirm).not.toHaveBeenCalled();
    await act(async () => {
      expect(await save(false)).toBe(false);
    });
    expect(confirm).toHaveBeenCalledTimes(1);
    confirm.mockRestore();
  });
});

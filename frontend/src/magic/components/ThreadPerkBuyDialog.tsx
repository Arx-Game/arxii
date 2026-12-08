/**
 * ThreadPerkBuyDialog (#4458, demo Screen 2): the player names a perk and says how it looks.
 *
 * Opened on an available perk it buys the perk (POST thread-perks/buy/); opened on a held perk
 * it edits the player's own name and description (POST thread-perks/<id>/rename/). Either way
 * the staff name, staff description, effect chips and staff guidance sit above her two fields. A refunded
 * perk bought again starts with the text she wrote before (`refunded_custom_*`). A too-long
 * field is a 400 field error shown under its field; a refusal's `detail` shows in the dialog.
 *
 * Below them are the look text and sight text (#5403, demo screen 7): what stands in for a
 * blank one, and both filled for the persona worn now (POST thread-perks/preview/).
 */

import { useState } from 'react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  NO_DESCRIPTION,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { useDebouncedValue } from '@/hooks/useDebouncedValue';
import { ApiError, extractErrorMessage } from '@/lib/errors';
import { midSentence } from '@/lib/midSentence';
import { pointNoun } from '../perkText';
import { useBuyThreadPerk, usePerkPreview, useRenameThreadPerk } from '../queries';
import { PerkTags } from './PerkChips';
import type { AvailableThreadPerk, OwnedThreadPerk } from '../types';

export type PerkDialogTarget =
  { kind: 'buy'; perk: AvailableThreadPerk } | { kind: 'edit'; perk: OwnedThreadPerk };

interface ThreadPerkBuyDialogProps {
  threadId: number;
  /** The thread's owner: the character who buys or edits. */
  characterSheetId: number;
  target: PerkDialogTarget;
  /** The thread's free perk points, shown beside the cost of a buy. */
  freePoints: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

interface PerkText {
  name: string;
  description: string;
  look: string;
  sight: string;
}

function startingText(target: PerkDialogTarget): PerkText {
  if (target.kind === 'edit') {
    return {
      name: target.perk.custom_name,
      description: target.perk.custom_description,
      look: target.perk.custom_look_text,
      sight: target.perk.custom_sight_text,
    };
  }
  return {
    name: target.perk.refunded_custom_name,
    description: target.perk.refunded_custom_description,
    look: target.perk.refunded_custom_look_text,
    sight: target.perk.refunded_custom_sight_text,
  };
}

/** The first message the server sent for a field, or null. */
function fieldError(error: unknown, field: string): string | null {
  if (!(error instanceof ApiError)) return null;
  return error.fieldErrors?.[field]?.join(' ') ?? null;
}

interface LineFieldProps {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  error: string | null;
  /** Staff's text, shown only while it is what a blank field falls back to. */
  staffText: string;
}

function LineField({ id, label, value, onChange, error, staffText }: LineFieldProps) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Textarea id={id} value={value} onChange={(e) => onChange(e.target.value)} rows={2} />
      {error && <p className="text-sm text-destructive">{error}</p>}
      {staffText && (
        <div data-testid={`${id}-staff`}>
          <p className="text-sm font-medium">
            {value.trim()
              ? 'Staff text, used if the field above is blank'
              : 'Staff text, used because the field above is blank'}
          </p>
          <p className="text-sm">{staffText}</p>
        </div>
      )}
    </div>
  );
}

function PreviewLine({ label, line }: { label: string; line: string }) {
  return (
    <div>
      <p className="text-sm font-medium">{label}</p>
      <p className="rounded-md border border-border px-3 py-2 text-sm">{line}</p>
    </div>
  );
}

export function ThreadPerkBuyDialog({
  threadId,
  characterSheetId,
  target,
  freePoints,
  open,
  onOpenChange,
}: ThreadPerkBuyDialogProps) {
  const start = startingText(target);
  const [name, setName] = useState(start.name);
  const [description, setDescription] = useState(start.description);
  const [look, setLook] = useState(start.look);
  const [sight, setSight] = useState(start.sight);
  const buy = useBuyThreadPerk(threadId, characterSheetId);
  const rename = useRenameThreadPerk(threadId, characterSheetId);

  const buying = target.kind === 'buy';
  const mutation = buying ? buy : rename;
  const error = mutation.error;
  const nameError = fieldError(error, 'custom_name');
  const descriptionError = fieldError(error, 'custom_description');
  const lookError = fieldError(error, 'custom_look_text');
  const sightError = fieldError(error, 'custom_sight_text');
  const refusal =
    error && !nameError && !descriptionError && !lookError && !sightError
      ? extractErrorMessage(error, 'Failed to save the perk')
      : null;
  const staff = target.perk;

  const typedLook = useDebouncedValue(look);
  const typedSight = useDebouncedValue(sight);
  const hasLines = [
    typedLook,
    typedSight,
    staff.staff_look_text,
    staff.staff_sight_text,
    staff.inherited_look_text,
    staff.inherited_sight_text,
  ].some(Boolean);
  const { data: preview } = usePerkPreview(
    characterSheetId,
    hasLines
      ? {
          thread: threadId,
          perk: staff.perk_id,
          custom_look_text: typedLook,
          custom_sight_text: typedSight,
        }
      : null
  );

  // The server's answer was about the old text, so a new line text drops it.
  const changeLine = (set: (value: string) => void) => (value: string) => {
    if (mutation.isError) mutation.reset();
    set(value);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const close = { onSuccess: () => onOpenChange(false) };
    if (target.kind === 'buy') {
      buy.mutate(
        {
          thread: threadId,
          perk: target.perk.perk_id,
          custom_name: name,
          custom_description: description,
          // A blank is sent only when she cleared a text that came back with the perk.
          ...(look || look !== start.look ? { custom_look_text: look } : {}),
          ...(sight || sight !== start.sight ? { custom_sight_text: sight } : {}),
        },
        close
      );
    } else {
      rename.mutate(
        {
          holdingId: target.perk.holding_id,
          custom_name: name,
          custom_description: description,
          // A field left out keeps what is saved.
          ...(look !== start.look ? { custom_look_text: look } : {}),
          ...(sight !== start.sight ? { custom_sight_text: sight } : {}),
        },
        close
      );
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        {...NO_DESCRIPTION}
        className="max-h-[90vh] overflow-y-auto"
        data-testid="thread-perk-dialog"
      >
        <DialogHeader>
          <DialogTitle>{staff.staff_name}</DialogTitle>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          {staff.staff_description && (
            <p className="text-sm" data-testid="thread-perk-dialog-description">
              {staff.staff_description}
            </p>
          )}

          <PerkTags effects={staff.effects} />

          <div className="space-y-1.5">
            <Label htmlFor="thread-perk-custom-name">Custom name</Label>
            <Input
              id="thread-perk-custom-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              data-testid="thread-perk-name-input"
            />
            {nameError && (
              <p className="text-sm text-destructive" data-testid="thread-perk-name-error">
                {nameError}
              </p>
            )}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="thread-perk-custom-description">Custom description</Label>
            <Textarea
              id="thread-perk-custom-description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={5}
              data-testid="thread-perk-description-input"
            />
            {descriptionError && (
              <p className="text-sm text-destructive" data-testid="thread-perk-description-error">
                {descriptionError}
              </p>
            )}
            {staff.description_guidance && (
              <p className="text-xs text-muted-foreground" data-testid="thread-perk-guidance">
                {staff.description_guidance}
              </p>
            )}
          </div>

          <LineField
            id="thread-perk-look-text"
            label="Look text"
            value={look}
            onChange={changeLine(setLook)}
            error={lookError}
            // A text written for the perk this one upgrades stands in before staff's does.
            staffText={staff.inherited_look_text ? '' : staff.staff_look_text}
          />
          <LineField
            id="thread-perk-sight-text"
            label="Sight text"
            value={sight}
            onChange={changeLine(setSight)}
            error={sightError}
            staffText={staff.inherited_sight_text ? '' : staff.staff_sight_text}
          />
          <div>
            <p className="text-sm font-medium">Words in braces fill themselves</p>
            <p className="text-sm">
              <code>{'{name} {they} {them} {their}'}</code> and a verb such as{' '}
              <code>{'{touches}'}</code>
            </p>
          </div>
          {hasLines && preview?.look_line && (
            <PreviewLine
              label={`Look text as ${midSentence(preview.persona_name)}`}
              line={preview.look_line}
            />
          )}
          {hasLines && preview?.sight_line && (
            <PreviewLine
              label={`Sight text as ${midSentence(preview.persona_name)}`}
              line={preview.sight_line}
            />
          )}

          {target.kind === 'buy' && (
            <p className="flex flex-wrap gap-x-5 text-sm tabular-nums">
              <span>
                Costs <b>{target.perk.cost}</b> {pointNoun(target.perk.cost, 'perk point')}
              </span>
              <span>
                <b>{freePoints}</b> {pointNoun(freePoints, 'perk point')} free
              </span>
            </p>
          )}

          {refusal && (
            <p className="text-sm text-destructive" role="alert" data-testid="thread-perk-refusal">
              {refusal}
            </p>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={mutation.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending} data-testid="thread-perk-submit">
              {buying ? 'Buy' : 'Save'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

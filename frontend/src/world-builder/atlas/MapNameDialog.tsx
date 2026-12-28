/** The one dialog of the city map (#6002): a name, and where the new thing belongs. */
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

export interface MapNameAnswer {
  name: string;
  choice: number;
  extra: string;
  openNow: boolean;
}

export interface MapNameDialogProps {
  title: string;
  /** What to pick beside the name, such as the neighborhood; left out when there is nothing. */
  choiceLabel?: string;
  choices?: { value: number; label: string }[];
  initialChoice?: number;
  /** A second name, such as a building's first room. */
  extraLabel?: string;
  initialExtra?: string;
  /** Set to offer "Open it to players now", ticked or not. */
  openNow?: boolean;
  /** Resolves to whether it was made; a refusal keeps the dialog and what was typed. */
  onConfirm: (answer: MapNameAnswer) => Promise<boolean>;
  onClose: () => void;
}

export function MapNameDialog({
  title,
  choiceLabel,
  choices,
  initialChoice,
  extraLabel,
  initialExtra = '',
  openNow,
  onConfirm,
  onClose,
}: MapNameDialogProps) {
  const [name, setName] = useState('');
  const [choice, setChoice] = useState(initialChoice ?? choices?.[0]?.value ?? 0);
  const [extra, setExtra] = useState(initialExtra);
  const [open, setOpen] = useState(openNow ?? false);
  const [busy, setBusy] = useState(false);

  const confirm = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim() || busy) return;
    setBusy(true);
    const made = await onConfirm({
      name: name.trim(),
      choice,
      extra: extra.trim() || initialExtra,
      openNow: open,
    });
    setBusy(false);
    if (made) onClose();
  };

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent {...NO_DESCRIPTION} className="max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <form className="space-y-3" onSubmit={(event) => void confirm(event)}>
          <div>
            <Label htmlFor="map-name">Name</Label>
            <Input
              id="map-name"
              autoFocus
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </div>
          {choices && (
            <div>
              <Label htmlFor="map-choice">{choiceLabel}</Label>
              <select
                id="map-choice"
                className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                value={choice}
                onChange={(event) => setChoice(Number(event.target.value))}
              >
                {choices.map((each) => (
                  <option key={each.value} value={each.value}>
                    {each.label}
                  </option>
                ))}
              </select>
            </div>
          )}
          {extraLabel && (
            <div>
              <Label htmlFor="map-extra">{extraLabel}</Label>
              <Input
                id="map-extra"
                value={extra}
                onChange={(event) => setExtra(event.target.value)}
              />
            </div>
          )}
          {openNow !== undefined && (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={open}
                onChange={(event) => setOpen(event.target.checked)}
              />
              Open it to players now
            </label>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={!name.trim() || busy}>
              Add
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

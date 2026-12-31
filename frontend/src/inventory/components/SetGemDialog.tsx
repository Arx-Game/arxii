/**
 * SetGemDialog — the "Set a gem" button on a piece and its dialog (#6158). The holder picks
 * a gem they carry and may say where it sits; the words show on examine. It is permanent.
 */

import { useState } from 'react';
import { Gem } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Combobox } from '@/components/ui/combobox';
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
import { useInventory } from '../hooks/useInventory';
import { useSetGem } from '../hooks/useItemLifecycle';
import type { ItemInstance } from '../types';

interface SetGemDialogProps {
  item: ItemInstance;
  characterId?: number;
}

export function SetGemDialog({ item, characterId }: SetGemDialogProps) {
  const hasRoom = item.gem_room > 0;
  const inventory = useInventory(hasRoom ? characterId : undefined);
  const setGem = useSetGem();
  const [open, setOpen] = useState(false);
  const [gemId, setGemId] = useState('');
  const [narration, setNarration] = useState('');

  const gems = (inventory.data ?? []).filter((held) => held.is_gem);
  if (!hasRoom || gems.length === 0) return null;

  function handleOpen() {
    setGemId('');
    setNarration('');
    setGem.reset();
    setOpen(true);
  }

  function handleSet() {
    setGem.mutate(
      { itemId: item.id, gem: Number(gemId), narration: narration.trim() },
      { onSuccess: () => setOpen(false) }
    );
  }

  return (
    <>
      <Button type="button" variant="outline" size="sm" className="mr-2" onClick={handleOpen}>
        <Gem className="mr-1.5 h-3.5 w-3.5" />
        Set a gem
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent {...NO_DESCRIPTION}>
          <DialogHeader>
            <DialogTitle>Set a gem into {item.display_name}</DialogTitle>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-1.5">
              <Label>Gem (permanent)</Label>
              <Combobox
                items={gems.map((gem) => ({ value: String(gem.id), label: gem.display_name }))}
                value={gemId}
                onValueChange={setGemId}
                placeholder="Choose a gem"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="set-gem-narration">Description (optional)</Label>
              <Input
                id="set-gem-narration"
                value={narration}
                onChange={(e) => setNarration(e.target.value)}
                placeholder="Small rubies are sewn into the hem"
                maxLength={300}
              />
            </div>
            {setGem.isError && (
              <p className="text-sm text-destructive">{(setGem.error as Error).message}</p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button onClick={handleSet} disabled={!gemId || setGem.isPending}>
              Set
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

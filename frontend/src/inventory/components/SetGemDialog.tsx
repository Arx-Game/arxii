/**
 * SetGemDialog — the "Add Adornment" button on a piece and its dialog (#6158). The holder picks
 * from the gems and other materials they carry that can adorn a piece, as many as it has room
 * for. It is permanent.
 */

import { useState } from 'react';
import { Gem } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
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
  const [picked, setPicked] = useState<number[]>([]);

  const gems = (inventory.data ?? []).filter((held) => held.can_adorn && held.id !== item.id);
  if (!hasRoom || gems.length === 0) return null;

  function handleOpen() {
    setPicked([]);
    setOpen(true);
  }

  function handleAdd() {
    const names = gems.filter((gem) => picked.includes(gem.id)).map((gem) => gem.display_name);
    setGem.mutate(
      { itemId: item.id, gems: picked },
      {
        onSuccess: () => {
          setOpen(false);
          toast.success(`You adorned ${item.display_name} with ${names.join(', ')}.`);
        },
        // A toast, because the dialog goes when the gems that did go in were the last ones.
        onError: (error) => {
          setPicked([]);
          toast.error(error.message);
        },
      }
    );
  }

  return (
    <>
      <Button type="button" variant="outline" size="sm" className="mr-2" onClick={handleOpen}>
        <Gem className="mr-1.5 h-3.5 w-3.5" />
        Add Adornment
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Select Gems/Adornments for {item.display_name}</DialogTitle>
            <DialogDescription>You cannot take an adornment out again.</DialogDescription>
          </DialogHeader>
          <ul className="max-h-72 space-y-1 overflow-y-auto py-2">
            {gems.map((gem) => {
              const checked = picked.includes(gem.id);
              return (
                <li key={gem.id}>
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!checked && picked.length >= item.gem_room}
                      onChange={() =>
                        setPicked(
                          checked ? picked.filter((id) => id !== gem.id) : [...picked, gem.id]
                        )
                      }
                    />
                    {gem.display_name}
                  </label>
                </li>
              );
            })}
          </ul>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button onClick={handleAdd} disabled={picked.length === 0 || setGem.isPending}>
              Add
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

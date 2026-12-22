/**
 * FirstAnimaRitual: the sheet's block for its player while the character has no anima ritual.
 *
 * An NPC who can teach the ritual takes the button's place: the block names the NPC and the
 * room, and the form opens from talking to them (#5603, NPCInteractionDialog). With no such
 * NPC the button makes the ritual here, free and once (#5210). The server decides which, and
 * refuses a create that skips the NPC.
 */

import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { useAnimaRitualChoices } from '@/rituals/queries';
import { AnimaRitualEditDialog } from './AnimaRitualEditDialog';

export function FirstAnimaRitual({ characterSheetId }: { characterSheetId: number }) {
  const { data: choices, isPending } = useAnimaRitualChoices(characterSheetId);
  const [createOpen, setCreateOpen] = useState(false);

  if (isPending) return null;
  if (choices?.teacher) {
    const { name, room } = choices.teacher;
    return <p data-testid="anima-ritual-teacher">{`${name} teaches this in ${room}.`}</p>;
  }
  return (
    <div>
      <Button
        type="button"
        variant="outline"
        onClick={() => setCreateOpen(true)}
        data-testid="anima-ritual-create-button"
      >
        Create anima ritual
      </Button>
      {createOpen && (
        <AnimaRitualEditDialog
          ritual={null}
          characterSheetId={characterSheetId}
          open={createOpen}
          onOpenChange={setCreateOpen}
        />
      )}
    </div>
  );
}

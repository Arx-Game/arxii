/** The one kit disguise editor (#5403), shown for whichever character `kitEditor` names. */

import { useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';

import { detailsKeys } from '../detailsBoxQueries';
import { closeKitEditor, useKitEditorCharacter } from '../kitEditor';
import { DetailsBoxDialog } from './DetailsBoxDialog';

export function KitEditorHost() {
  const characterSheetId = useKitEditorCharacter();
  if (characterSheetId === null) return null;
  return <KitEditor characterSheetId={characterSheetId} />;
}

function KitEditor({ characterSheetId }: { characterSheetId: number }) {
  const qc = useQueryClient();
  // A kit just put on is not yet in the answer the way back reads.
  useEffect(() => {
    qc.invalidateQueries({ queryKey: detailsKeys.kitWorn(characterSheetId) }).catch(() => {});
  }, [qc, characterSheetId]);
  return (
    <DetailsBoxDialog
      key={characterSheetId}
      characterSheetId={characterSheetId}
      persona={null}
      open
      onOpenChange={(open) => {
        if (!open) closeKitEditor();
      }}
    />
  );
}

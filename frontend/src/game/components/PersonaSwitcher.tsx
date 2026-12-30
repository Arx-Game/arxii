import { useMemo, useState } from 'react';

import { PersonaAvatar, type PersonaAvatarSource } from '@/components/PersonaAvatar';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

import { useHeldPerks } from '@/magic/queries';

import { useKitWorn } from '../detailsBoxQueries';
import { openKitEditor } from '../kitEditor';
import {
  useCharacterPersonasQuery,
  useSetActivePersonaMutation,
  type SwitchablePersona,
} from '../personaQueries';
import { DetailsBoxDialog } from './DetailsBoxDialog';
import { GuiseSheetDialog } from './GuiseSheetDialog';

interface PersonaSwitcherProps {
  characterSheetId: number;
  activePersonaId: number | null;
  /** The name already printed beside the switcher; a lone face of that name is not repeated. */
  shownName?: string;
}

const TYPE_LABEL: Record<SwitchablePersona['persona_type'], string> = {
  primary: 'True self',
  established: 'Alt identity',
  temporary: 'Mask',
  alternate: 'Alternate form',
};

function avatarSource(p: SwitchablePersona): PersonaAvatarSource {
  return { name: p.name, thumbnailUrl: p.thumbnail_url, thumbnailMediaUrl: p.thumbnail_media_url };
}

/**
 * Control for the face the player is presenting as (#1043).
 *
 * Shows the worn identity and, when the character has more than one face, lets the
 * player switch via `POST /api/personas/set-active/`. The worn face is made
 * deliberately obvious so a player never acts as the wrong identity by accident.
 * A worn non-primary face also offers "Edit guise sheet…" (#1682) — its
 * fabricated bio, authored via `POST /api/personas/set-profile/`.
 *
 * The worn face's looks open in `DetailsBoxDialog` (#5403): "Physical characteristics…"
 * for a non-primary face, "Perks that show…" for the primary one when it holds a perk, whose
 * name is then the button when it is the only face. While a kit disguise is worn as a
 * persona, "Disguise: (persona name)" opens its editor again.
 *
 * Mounted in two places (#3412): `GameTopBar` (inside `/game`) and the header's
 * app-wide `SelectedCharacterChip` (`frontend/src/components/SelectedCharacterChip.tsx`)
 * — both pass the same `characterSheetId`/`activePersonaId` pair, so switching from
 * either mount point reads back identically from the other via the shared
 * `useCharacterPersonasQuery`/`useSetActivePersonaMutation` cache.
 */
export function PersonaSwitcher({
  characterSheetId,
  activePersonaId,
  shownName,
}: PersonaSwitcherProps) {
  const { data: personas = [] } = useCharacterPersonasQuery(characterSheetId);
  const setActive = useSetActivePersonaMutation();
  const [guiseOpen, setGuiseOpen] = useState(false);
  const [detailsOpen, setDetailsOpen] = useState(false);

  const worn = useMemo(
    () =>
      personas.find((p) => p.id === activePersonaId) ??
      personas.find((p) => p.persona_type === 'primary') ??
      personas[0],
    [personas, activePersonaId]
  );

  const primaryWorn = worn?.persona_type === 'primary';
  // The primary face has only its perks to set, so it needs one to have an editor.
  const { data: perkGroups } = useHeldPerks(characterSheetId, primaryWorn);
  const kit = useKitWorn(characterSheetId);

  if (!worn) return null;

  const hasEditor = !primaryWorn || (perkGroups ?? []).some((group) => group.owned.length > 0);

  // Mounted only while open: it reads what it edits.
  const detailsDialog = detailsOpen && (
    <DetailsBoxDialog
      characterSheetId={characterSheetId}
      persona={worn}
      open
      onOpenChange={setDetailsOpen}
    />
  );

  // A single face and no kit disguise: nothing to switch, so the name is all there is.
  if (personas.length <= 1 && !kit.data) {
    if (!hasEditor) {
      if (worn.name === shownName) return null;
      return <span className="min-w-0 truncate text-sm font-medium">{worn.name}</span>;
    }
    return (
      <>
        <button
          type="button"
          className="min-w-0 truncate text-left text-sm font-medium hover:underline"
          title="Perks that show"
          onClick={() => setDetailsOpen(true)}
        >
          {worn.name}
        </button>
        {detailsDialog}
      </>
    );
  }

  return (
    <>
      <DropdownMenu
        onOpenChange={(open) => {
          if (open) void kit.refetch();
        }}
      >
        <DropdownMenuTrigger
          className="flex min-w-0 max-w-full items-center gap-1.5 rounded px-2 py-1 text-sm font-medium ring-1 ring-primary/40 hover:bg-accent disabled:opacity-50"
          disabled={setActive.isPending}
          title="Switch identity"
        >
          <span className="truncate">{worn.name}</span>
          <span className="shrink-0 text-xs text-muted-foreground" aria-hidden>
            ▾
          </span>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="min-w-56">
          <DropdownMenuLabel>Presenting as</DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuRadioGroup
            value={worn.id.toString()}
            onValueChange={(value) => {
              const id = Number(value);
              if (id !== worn.id) {
                setActive.mutate(id);
              }
            }}
          >
            {personas.map((p) => (
              <DropdownMenuRadioItem key={p.id} value={p.id.toString()} className="gap-2">
                <PersonaAvatar source={avatarSource(p)} size="sm" />
                <span className="flex flex-col">
                  <span>{p.name}</span>
                  <span className="text-xs text-muted-foreground">
                    {TYPE_LABEL[p.persona_type]}
                  </span>
                </span>
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
          {(hasEditor || kit.data) && <DropdownMenuSeparator />}
          {!primaryWorn && (
            <DropdownMenuItem onSelect={() => setGuiseOpen(true)}>
              Edit guise sheet…
            </DropdownMenuItem>
          )}
          {hasEditor && (
            <DropdownMenuItem onSelect={() => setDetailsOpen(true)}>
              {primaryWorn ? 'Perks that show…' : 'Physical characteristics…'}
            </DropdownMenuItem>
          )}
          {kit.data && (
            <DropdownMenuItem onSelect={() => openKitEditor(characterSheetId)}>
              {`Disguise: ${kit.data.name}`}
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {worn.persona_type !== 'primary' && (
        <GuiseSheetDialog
          persona={worn}
          characterSheetId={characterSheetId}
          open={guiseOpen}
          onOpenChange={setGuiseOpen}
        />
      )}
      {detailsDialog}
    </>
  );
}

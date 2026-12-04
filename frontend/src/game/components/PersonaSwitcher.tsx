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
 * for a non-primary face, "Perks that show…" for the primary one, whose name is the button
 * when it is the only face.
 *
 * Mounted in two places (#3412): `GameTopBar` (inside `/game`) and the header's
 * app-wide `SelectedCharacterChip` (`frontend/src/components/SelectedCharacterChip.tsx`)
 * — both pass the same `characterSheetId`/`activePersonaId` pair, so switching from
 * either mount point reads back identically from the other via the shared
 * `useCharacterPersonasQuery`/`useSetActivePersonaMutation` cache.
 */
export function PersonaSwitcher({ characterSheetId, activePersonaId }: PersonaSwitcherProps) {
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

  if (!worn) return null;

  // Mounted only while open: it reads what it edits.
  const detailsDialog = detailsOpen && (
    <DetailsBoxDialog
      characterSheetId={characterSheetId}
      persona={worn}
      open
      onOpenChange={setDetailsOpen}
    />
  );

  // A single face — nothing to switch; name the worn identity, which opens its perks.
  if (personas.length <= 1) {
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
      <DropdownMenu>
        <DropdownMenuTrigger
          className="flex min-w-0 max-w-full items-center gap-1.5 rounded px-2 py-1 text-sm font-medium ring-1 ring-primary/40 hover:bg-accent disabled:opacity-50"
          disabled={setActive.isPending}
          title="Switch which identity you are presenting as"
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
          <DropdownMenuSeparator />
          {worn.persona_type !== 'primary' && (
            <DropdownMenuItem onSelect={() => setGuiseOpen(true)}>
              Edit guise sheet…
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => setDetailsOpen(true)}>
            {worn.persona_type === 'primary' ? 'Perks that show…' : 'Physical characteristics…'}
          </DropdownMenuItem>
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

import { useMemo } from 'react';
import { AccountMenuContent } from '@/components/ProfileDropdown';
import { DropdownMenu, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { PersonaMenu } from '@/scenes/components/PersonaMenu';
import { usePresence } from '@/presence/queries';
import { useAppSelector } from '@/store/hooks';
import { useMyRosterEntriesQuery } from '@/roster/queries';

import { WhereList } from './WhereList';

/**
 * Right-sidebar "Who" tab (#1463): online presence for the web game view.
 *
 * - **Online** — every online character by active persona, with a *coarse* idle marker
 *   (active / idle / away; never exact, so identical idle times can't out alts). The
 *   viewer's own characters (a row whose persona is one of their roster entries' worn
 *   faces) open the account menu instead of the persona menu (#4321): the way out of
 *   the game to the sheet, the Hall, the roster or settings in the same tab, with the
 *   socket kept (ADR-0295). The match is made against the viewer's own `mine` list,
 *   client-side; nothing new is sent to anyone.
 * - **Where** — people in public rooms, grouped by place (`WhereList`, #6062).
 */
export function PresencePanel({ roomId = null }: { roomId?: number | null }) {
  const activeCharacterName = useAppSelector((state) => state.game.active);
  const account = useAppSelector((state) => state.auth.account);
  const { data: myRosterEntries = [] } = useMyRosterEntriesQuery();
  const ownPersonaIds = useMemo(
    () => new Set(myRosterEntries.map((e) => e.active_persona_id)),
    [myRosterEntries]
  );
  const characterId = useMemo(
    () => myRosterEntries.find((e) => e.name === activeCharacterName)?.character_id ?? null,
    [myRosterEntries, activeCharacterName]
  );
  const { data, isLoading, isError } = usePresence(characterId);

  if (isLoading) {
    return <div className="p-3 text-sm text-muted-foreground">Loading…</div>;
  }
  if (isError || !data) {
    return <div className="p-3 text-sm text-muted-foreground">Could not load who is online.</div>;
  }

  return (
    <div className="flex flex-col gap-4 p-3 text-sm">
      <section>
        <h3 className="section-label mb-1">Online</h3>
        {data.who.length === 0 ? (
          <p className="text-muted-foreground">No one is online.</p>
        ) : (
          <ul className="space-y-0.5">
            {data.who.map((entry, i) => (
              <li key={`${entry.name}-${i}`} className="flex items-center justify-between gap-2">
                {account && ownPersonaIds.has(entry.persona_id) ? (
                  <DropdownMenu>
                    <DropdownMenuTrigger className="rounded px-1 hover:bg-accent focus:outline-none">
                      {entry.name}
                    </DropdownMenuTrigger>
                    <AccountMenuContent account={account} />
                  </DropdownMenu>
                ) : (
                  <PersonaMenu personaId={entry.persona_id} personaName={entry.name} leftClick>
                    <span>{entry.name}</span>
                  </PersonaMenu>
                )}
                {entry.idle && <span className="text-xs text-muted-foreground">{entry.idle}</span>}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h3 className="section-label mb-1">Where</h3>
        <WhereList rooms={data.where} characterId={characterId} roomId={roomId} />
      </section>
    </div>
  );
}

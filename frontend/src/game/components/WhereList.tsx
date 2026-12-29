/** Who is out in public, under the places they are in (#6062). */
import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Star } from 'lucide-react';

import { FormattedContent } from '@/components/FormattedContent';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { DirectionsButton } from '@/directions/DirectionsButton';
import { plainText } from '@/lib/formatParser';
import type { WhereRoom } from '@/presence/api';
import { narrowed, whereTree, type WherePlace } from '@/presence/whereTree';
import { PersonaMenu } from '@/scenes/components/PersonaMenu';

interface WhereListProps {
  rooms: WhereRoom[];
  characterId: number | null;
  roomId: number | null;
}

export function WhereList({ rooms, characterId, roomId }: WhereListProps) {
  const [text, setText] = useState('');
  const [friendsOnly, setFriendsOnly] = useState(false);
  const [folded, setFolded] = useState<ReadonlySet<number>>(new Set());
  const tree = useMemo(
    () => whereTree(narrowed(rooms, text, friendsOnly)),
    [rooms, text, friendsOnly]
  );

  if (rooms.length === 0) return <p className="text-muted-foreground">No one is in public.</p>;

  // A search shows everyone it finds, whatever was folded before.
  const searching = text.trim() !== '' || friendsOnly;
  const fold = (id: number) =>
    setFolded((now) => {
      const next = new Set(now);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const roomRow = (room: WhereRoom) => (
    <li key={`room-${room.room_id}`} className="py-1" data-testid={`where-room-${room.room_id}`}>
      <div className="flex items-baseline justify-between gap-2">
        <FormattedContent content={room.room_name} className="font-medium" />
        <span className="mr-auto text-xs tabular-nums text-muted-foreground">
          {room.people.length}
        </span>
        {room.room_id === roomId ? (
          <span className="shrink-0 text-xs text-muted-foreground">You are here</span>
        ) : (
          <DirectionsButton
            characterId={characterId}
            roomId={room.room_id}
            place={plainText(room.room_name)}
          />
        )}
      </div>
      <ul className="flex flex-wrap gap-x-2">
        {room.people.map((person) => (
          <li key={person.persona_id}>
            <PersonaMenu personaId={person.persona_id} personaName={person.name} leftClick>
              <span
                title={person.is_friend ? `${person.name}, friend` : person.name}
                className={person.is_friend ? 'text-emerald-700 dark:text-emerald-400' : undefined}
              >
                {person.first_name}
                {person.is_friend && (
                  <Star className="ml-0.5 inline h-3 w-3 fill-current" aria-hidden="true" />
                )}
              </span>
            </PersonaMenu>
          </li>
        ))}
      </ul>
    </li>
  );

  const placeRow = (place: WherePlace) => {
    const open = searching || !folded.has(place.id);
    const Arrow = open ? ChevronDown : ChevronRight;
    return (
      <li key={`area-${place.id}`}>
        <button
          type="button"
          className="flex w-full items-center gap-1 py-1 text-left hover:bg-accent"
          aria-expanded={open}
          aria-label={`${plainText(place.names.join(' - '))}, ${place.people} here`}
          onClick={() => fold(place.id)}
        >
          <Arrow className="h-3 w-3 shrink-0" aria-hidden="true" />
          <FormattedContent content={place.names.join(' - ')} className="min-w-0 flex-1" />
          <span className="text-xs tabular-nums text-muted-foreground">{place.people}</span>
        </button>
        {open && <ul className="ml-1.5 border-l pl-2">{contents(place)}</ul>}
      </li>
    );
  };

  const contents = (place: WherePlace) => (
    <>
      {place.rooms.map(roomRow)}
      {place.places.map(placeRow)}
    </>
  );

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-3">
        <Input
          type="search"
          placeholder="Find someone"
          aria-label="Find someone"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <Label className="flex shrink-0 items-center gap-2 text-xs">
          <Switch checked={friendsOnly} onCheckedChange={setFriendsOnly} />
          Friends
        </Label>
      </div>
      {tree.people === 0 ? (
        <p className="text-muted-foreground">No matches.</p>
      ) : (
        <ul>{contents(tree)}</ul>
      )}
    </div>
  );
}

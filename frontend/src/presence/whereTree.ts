import type { WhereRoom } from './api';
import { plainName } from '@/lib/plainName';

/** A place on the where list: an area, or several that hold nothing but the next one. */
export interface WherePlace {
  id: number;
  /** Outermost first, with their color codes. */
  names: string[];
  places: WherePlace[];
  rooms: WhereRoom[];
  people: number;
}

/** The rooms where somebody's name holds `text` and, with `friendsOnly`, a friend is. */
export function narrowed(rooms: WhereRoom[], text: string, friendsOnly: boolean): WhereRoom[] {
  const sought = plainName(text.trim());
  return rooms.filter((room) =>
    room.people.some(
      (person) => plainName(person.name).includes(sought) && (person.is_friend || !friendsOnly)
    )
  );
}

/** The rooms under the areas they are in. A room in no area stands at the root. */
export function whereTree(rooms: WhereRoom[]): WherePlace {
  const root: WherePlace = { id: 0, names: [], places: [], rooms: [], people: 0 };
  for (const room of rooms) {
    let place = root;
    place.people += room.people.length;
    for (const area of room.areas) {
      let next = place.places.find((each) => each.id === area.id);
      if (!next) {
        next = { id: area.id, names: [area.name], places: [], rooms: [], people: 0 };
        place.places.push(next);
      }
      next.people += room.people.length;
      place = next;
    }
    place.rooms.push(room);
  }
  root.places = root.places.map(joined);
  return root;
}

/** One line for a run of areas with a single area in each: "Old Town - East Side". */
function joined(place: WherePlace): WherePlace {
  const places = place.places.map(joined);
  if (places.length === 1 && place.rooms.length === 0) {
    return { ...places[0], id: place.id, names: [...place.names, ...places[0].names] };
  }
  return { ...place, places };
}

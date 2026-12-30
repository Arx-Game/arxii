import type { PlayerMap } from '@/directions/cityMapQueries';

const area = (id: number, name: string, level: number, parent_id: number | null) => ({
  id,
  name,
  level,
  parent_id,
  map_color: '',
  owner_color: '',
});

/** A small city of two neighborhoods: four streets in a line, a tavern off the last, a court inside the market. */
export function playerMap(): PlayerMap {
  const rooms = ['Gate', 'Lane', 'Market', 'Yard'].map((name, x) => ({
    id: 11 + x,
    name,
    area_id: x < 2 ? 2 : 3,
    x,
    y: 0,
    floor: 0,
  }));
  return {
    areas: [
      area(1, 'Harbor City', 50, null),
      area(2, 'West Side', 30, 1),
      area(3, 'East Side', 30, 1),
    ],
    rooms,
    exits: rooms.slice(1).flatMap((to, index) => [
      { id: 100 + index, name: 'east', from_room_id: rooms[index].id, to_room_id: to.id },
      { id: 200 + index, name: 'west', from_room_id: to.id, to_room_id: rooms[index].id },
    ]),
    inside: [{ room_id: 13, id: 31, name: 'Fountain Court' }],
    buildings: [
      { room_id: 14, area_id: 4, name: 'The Gilded Hare', rooms: [{ id: 21, name: 'Taproom' }] },
    ],
  };
}

export const TO_THE_TAPROOM = {
  destination_id: 21,
  destination: 'Taproom',
  steps: [
    { exit_id: 100, exit_name: 'east', room_id: 12 },
    { exit_id: 101, exit_name: 'east', room_id: 13 },
    { exit_id: 102, exit_name: 'east', room_id: 14 },
    { exit_id: 103, exit_name: 'hare', room_id: 21 },
  ],
};

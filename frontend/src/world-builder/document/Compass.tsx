/**
 * Compass (#3477 Task 6) — the manuscript's "Nearby rooms" marginalia: a
 * 3×3 neighborhood centered on the open room, built from the area's room
 * list (the same `WorldBuilderRoom[]` `RoomDocument` already holds via
 * `useAreaManagerQuery`). A filled cell opens that neighbor's own document;
 * an empty cell's ⊕ opens `AddDialog` in the existing `'rooms'` cell mode
 * (Task 5 — the same realize dialog `Lattice` uses for its own plotted
 * squares), pre-wired to link back to the room you're standing in. Under the
 * squares are the ways to any other room: in, out, up, down, a named exit (#6097).
 *
 * The dig/link math (cardinal naming, the "a fated passage" fallback for a
 * diagonal neighbor) is `Lattice`'s own — imported, not re-derived, so the
 * two ⊕ affordances can never drift on what a diagonal neighbor's exit gets
 * called. What Compass does NOT share with `Lattice` is the pending-link
 * bookkeeping: `Lattice` tracks a whole plotted grid's worth of pending
 * digs keyed by cell, whereas Compass only ever has one dialog open against
 * one neighbor cell at a time, so a single `useRef` (not a `Map`) is enough
 * — the "realize, then resolve once the id shows up" pattern is identical
 * (neither `staff_dig_room` nor `staff_link_rooms` returns the new row's
 * id), just simpler here because there's only ever one in flight.
 *
 * The silent-no-op bug Dan caught in the prototype was a ⊕ that opened the
 * dialog but never actually linked anything back — the pending-link effect
 * below exists specifically to close that gap for real.
 */
import { useEffect, useRef, useState } from 'react';

import { Plate, PlateHead } from '@/components/folio';
import { cn } from '@/lib/utils';

import { AddDialog, type AddDialogRealizePayload } from '../atlas/AddDialog';
import { directionBetween, FANCIFUL_EXIT_NAME } from '../atlas/latticeState';
import type { WorldBuilderExitDetail } from '../types';

const COMPASS_OFFSETS: { dx: number; dy: number }[] = [
  { dx: -1, dy: 1 },
  { dx: 0, dy: 1 },
  { dx: 1, dy: 1 },
  { dx: -1, dy: 0 },
  { dx: 0, dy: 0 },
  { dx: 1, dy: 0 },
  { dx: -1, dy: -1 },
  { dx: 0, dy: -1 },
  { dx: 1, dy: -1 },
];

export interface CompassRoom {
  id: number;
  name: string;
  gridX: number | null;
  gridY: number | null;
  floor: number;
}

/** A room that may stand beside this one: the same map, so in a city any neighborhood's. */
export interface CompassNeighbor {
  id: number;
  name: string;
  grid_x: number | null;
  grid_y: number | null;
  floor: number;
  published: boolean;
}

export interface CompassProps {
  areaId: number;
  currentRoom: CompassRoom;
  /** Every room on the current room's map: its building's, or its whole city's (#6002). */
  rooms: CompassNeighbor[];
  /** The current room's exits. */
  exits: Pick<WorldBuilderExitDetail, 'id' | 'name' | 'to_room_id' | 'to_room_name' | 'can_open'>[];
  /** Whether that map is a city's, where an unplaced room is placed from the map's own list. */
  onCityMap?: boolean;
  onOpenRoom: (roomId: number) => void;
  runAction: (key: string, kwargs: Record<string, unknown>) => void;
}

interface PendingLink {
  cellX: number;
  cellY: number;
  /** Captured at dig time, like every other field here — the resolve effect
   * must never read live component state (the viewer may have clicked through
   * to a neighbor before the refetch lands, and `currentRoom` moves with
   * them; the dialog's connection rows may also point at rooms other than
   * the one being stood in, per the redirectable-rows ruling). */
  floor: number;
  entrance: { roomId: number; exitName: string } | null;
  exit: { roomId: number; exitName: string } | null;
}

function roomAt(rooms: CompassNeighbor[], x: number, y: number, floor: number) {
  return rooms.find((r) => r.grid_x === x && r.grid_y === y && r.floor === floor);
}

export function Compass({
  areaId,
  currentRoom,
  rooms,
  exits,
  onCityMap = false,
  onOpenRoom,
  runAction,
}: CompassProps) {
  const placed = currentRoom.gridX != null && currentRoom.gridY != null;
  const [addCell, setAddCell] = useState<{ x: number; y: number } | null>(null);

  const roomOptions = rooms
    .filter((r) => r.grid_x != null && r.grid_y != null)
    .map((r) => ({ id: r.id, name: r.name }));

  const inSquares = new Set(
    placed
      ? COMPASS_OFFSETS.map(
          ({ dx, dy }) =>
            roomAt(rooms, currentRoom.gridX! + dx, currentRoom.gridY! + dy, currentRoom.floor)?.id
        )
      : []
  );
  const otherWays = exits.filter(
    (exit) => exit.to_room_id != null && !inSquares.has(exit.to_room_id)
  );

  // Only one ⊕ dialog is ever open at a time here (unlike Lattice's whole
  // plotted grid), so a single ref slot — not a Map — is enough.
  const pendingRef = useRef<PendingLink | null>(null);

  useEffect(() => {
    const pending = pendingRef.current;
    if (!pending) return;
    const newRoom = roomAt(rooms, pending.cellX, pending.cellY, pending.floor);
    if (!newRoom) return;
    // Mirrors `Lattice`'s own pendingLinksRef resolution exactly — same
    // paired-vs-one-sided dispatch shapes, connection targets from the
    // dialog's own (removable, redirectable) rows — so the two ⊕
    // affordances can never disagree on what a dig actually wires up.
    const { entrance, exit } = pending;
    if (entrance && exit && entrance.roomId === exit.roomId) {
      runAction('staff_link_rooms', {
        room_a_id: newRoom.id,
        room_b_id: entrance.roomId,
        name_ab: exit.exitName,
        name_ba: entrance.exitName,
      });
    } else {
      if (entrance) {
        runAction('staff_link_rooms', {
          room_a_id: entrance.roomId,
          room_b_id: newRoom.id,
          name_ab: entrance.exitName,
          name_ba: entrance.exitName,
        });
      }
      if (exit) {
        runAction('staff_link_rooms', {
          room_a_id: newRoom.id,
          room_b_id: exit.roomId,
          name_ab: exit.exitName,
          name_ba: exit.exitName,
        });
      }
    }
    pendingRef.current = null;
  }, [rooms, runAction]);

  const handleConfirm = (payload: AddDialogRealizePayload) => {
    if (!addCell || payload.kind !== 'room') return;
    const { x, y } = addCell;
    runAction('staff_dig_room', {
      area_id: areaId,
      name: payload.name,
      floor: currentRoom.floor,
      grid_x: x,
      grid_y: y,
    });
    // A removed row is honored (both removed = a deliberately free-standing
    // room, no pending entry at all); a redirected row links to the room the
    // dialog actually names, which need not be the one being stood in.
    if (payload.entrance || payload.exit) {
      pendingRef.current = {
        cellX: x,
        cellY: y,
        floor: currentRoom.floor,
        entrance: payload.entrance,
        exit: payload.exit,
      };
    }
    setAddCell(null);
  };

  const defaultNeighbor = (() => {
    if (!addCell) return null;
    const toCurrent = directionBetween(
      { gridX: addCell.x, gridY: addCell.y },
      { gridX: currentRoom.gridX, gridY: currentRoom.gridY }
    );
    const outName = toCurrent?.name ?? FANCIFUL_EXIT_NAME;
    const intoName = toCurrent?.opposite ?? FANCIFUL_EXIT_NAME;
    return { roomId: currentRoom.id, intoName, outName };
  })();

  return (
    <Plate className="p-2" data-testid="compass">
      <PlateHead as="h4" className="mb-2">
        Nearby rooms
      </PlateHead>
      {!placed && (
        <p
          className="mb-2 font-serif text-xs italic text-muted-foreground"
          data-testid="compass-unplaced-note"
        >
          {onCityMap
            ? "this room isn't on the city's map yet: open the map and place it from the list below it"
            : "this room isn't placed on the grid yet: on its area's map, click a planned square and type this room's name to place it"}
        </p>
      )}
      <div className="grid grid-cols-3 gap-0.5" data-testid="compass-grid">
        {COMPASS_OFFSETS.map(({ dx, dy }) => {
          if (dx === 0 && dy === 0) {
            return (
              <div
                key="here"
                className="theme-heading flex min-h-12 items-center justify-center border bg-accent px-1 text-center text-[0.8125rem]"
                data-testid="compass-here"
                aria-label="this room"
              >
                {currentRoom.name}
              </div>
            );
          }
          if (!placed) {
            return (
              <div
                key={`${dx},${dy}`}
                className="min-h-12 border border-dotted opacity-40"
                aria-hidden="true"
              />
            );
          }
          const x = currentRoom.gridX! + dx;
          const y = currentRoom.gridY! + dy;
          const neighbor = roomAt(rooms, x, y, currentRoom.floor);
          if (neighbor) {
            return (
              <button
                key={`${dx},${dy}`}
                type="button"
                className={cn(
                  'min-h-12 border px-1 text-center text-[0.7rem] hover:bg-accent',
                  !neighbor.published && 'border-dashed text-muted-foreground'
                )}
                onClick={() => onOpenRoom(neighbor.id)}
                data-testid={`compass-neighbor-${neighbor.id}`}
              >
                {neighbor.name}
              </button>
            );
          }
          return (
            <button
              key={`${dx},${dy}`}
              type="button"
              className="min-h-12 border border-dotted text-muted-foreground hover:text-primary"
              aria-label="build a neighboring room here"
              onClick={() => setAddCell({ x, y })}
              data-testid={`compass-add-${x}-${y}`}
            >
              ⊕
            </button>
          );
        })}
      </div>
      {otherWays.length > 0 && (
        <ul className="mt-2 space-y-1 text-sm" data-testid="compass-ways">
          {otherWays.map((exit) => (
            <li key={exit.id}>
              <button
                type="button"
                className="text-left underline-offset-2 enabled:hover:underline disabled:text-muted-foreground"
                disabled={!exit.can_open}
                onClick={() => onOpenRoom(exit.to_room_id!)}
              >
                {exit.name}: {exit.to_room_name}
              </button>
            </li>
          ))}
        </ul>
      )}

      <AddDialog
        mode="rooms"
        open={addCell != null}
        onOpenChange={(open) => {
          if (!open) setAddCell(null);
        }}
        onConfirm={handleConfirm}
        roomOptions={roomOptions}
        defaultNeighbor={defaultNeighbor}
      />
    </Plate>
  );
}

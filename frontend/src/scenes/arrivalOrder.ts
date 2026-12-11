/**
 * Which of two rows arrived later, for the unread rule (#5482).
 *
 * A stored row has a positive id that grows with arrival. A row of a temporary scene is
 * never stored: its id is negative and built from its send time, so a newer row has the
 * MORE negative id. Comparing both kinds with `>` made a temporary row never count as
 * unread. A mark left by the other kind of row always reads as older, so a temporary
 * scene's mark cannot hide the lines of the next stored scene.
 */
export function isNewerThan(id: number, mark: number): boolean {
  if (id >= 0) return id > mark;
  return mark >= 0 ? true : id < mark;
}

/** The newest of the ids given, by arrival; undefined when there are none. */
export function newestId(ids: Iterable<number>): number | undefined {
  let newest: number | undefined;
  for (const id of ids) {
    if (!Number.isFinite(id)) continue;
    if (newest === undefined || isNewerThan(id, newest)) newest = id;
  }
  return newest;
}

/**
 * Convert an Evennia dbref like ``#42`` to the numeric ObjectDB pk used by
 * REST endpoints and the websocket action dispatcher's ``<name>_id`` kwargs.
 *
 * Falls back to ``0`` when parsing fails — callers render their own
 * "unavailable" state for a bogus id rather than throwing inside a click
 * handler or a dispatch call.
 */
export function dbrefToId(dbref: string): number {
  const stripped = dbref.startsWith('#') ? dbref.slice(1) : dbref;
  const parsed = Number.parseInt(stripped, 10);
  return Number.isFinite(parsed) ? parsed : 0;
}

/** A stable key for a room-list row: its dbref, or the face a character row shows (#5403). */
export function roomRowKey(row: { dbref?: string; persona_id?: number | null }): string {
  return row.dbref ?? `persona-${row.persona_id}`;
}

/**
 * The action kwarg that names a room-list row: `<name>_persona_id` for a character, else
 * `<name>_id`. Null when the row carries neither (#5403).
 */
export function roomRowKwarg(
  row: { dbref?: string; persona_id?: number | null },
  name: string
): Record<string, number> | null {
  if (row.persona_id != null) return { [`${name}_persona_id`]: row.persona_id };
  const id = row.dbref ? dbrefToId(row.dbref) : 0;
  return id > 0 ? { [`${name}_id`]: id } : null;
}

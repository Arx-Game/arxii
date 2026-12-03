/**
 * The wheels a response says are on their way (#5373).
 *
 * A roll made through a REST endpoint sends its wheel on the websocket while the response
 * travels on HTTP, and either can arrive first. The server lists the wheels a request sent
 * to its own account in the `X-Wheels` response header, one `roll_id:interaction_id` pair
 * each. `apiFetch` hands every response to `noteWheelsHeader`, and the store holds a result
 * back from the screen until each listed wheel has arrived and landed.
 */

export const WHEELS_HEADER = 'X-Wheels';

/**
 * How long the page waits for a listed wheel that never arrives (a closed socket, a frame
 * the client dropped) before it stops holding results back for it. A ceiling on a wait that
 * normally ends when the wheel's frame arrives, never the signal that ends it.
 */
export const EXPECTED_WHEEL_GIVE_UP_MS = 8000;

/** A wheel the server has said it sent, whether or not its frame has reached the page. */
export interface ExpectedWheel {
  rollId: string;
  /** The feed row the wheel decides, or null when the roll has none. */
  interactionId: number | null;
}

export function parseWheelsHeader(value: string | null): ExpectedWheel[] {
  if (!value) return [];
  const wheels: ExpectedWheel[] = [];
  for (const entry of value.split(',')) {
    const [rollId, rowId = ''] = entry.trim().split(':');
    if (!rollId) continue;
    const interactionId = rowId === '' ? null : Number(rowId);
    wheels.push({
      rollId,
      interactionId:
        interactionId !== null && Number.isInteger(interactionId) ? interactionId : null,
    });
  }
  return wheels;
}

type Listener = (wheels: ExpectedWheel[]) => void;

let listener: Listener | null = null;

/** The store registers here, so `apiFetch` need not import it. */
export function onWheelsExpected(next: Listener | null): void {
  listener = next;
}

/** Tells the store about the wheels a response lists; a response with none does nothing. */
export function noteWheelsHeader(response: Response | undefined): void {
  const wheels = parseWheelsHeader(response?.headers?.get?.(WHEELS_HEADER) ?? null);
  if (wheels.length > 0) listener?.(wheels);
}

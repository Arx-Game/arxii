import type { InteractionWsPayload } from '@/hooks/types';

/** Adjustable browser guardrails. These are engineering defaults, not product limits. */
export interface NarrativeRetentionLimits {
  maxTemporaryPoses: number;
  maxBodyBytes: number;
  maxMountedBodies: number;
  maxCachedBodies: number;
}

export const DEFAULT_NARRATIVE_RETENTION_LIMITS: NarrativeRetentionLimits = {
  maxTemporaryPoses: 2_000,
  maxBodyBytes: 20 * 1024 * 1024,
  maxMountedBodies: 150,
  maxCachedBodies: 500,
};

export interface NarrativeBody {
  content: string;
  line?: string;
}

export interface NarrativeBodyCacheStats {
  entries: number;
  bytes: number;
  evictions: number;
}

/**
 * Whether the server can give this row's text again: a row of a stored scene is paged back
 * from the scene's REST history. Every other live row has its only copy in this tab, so its
 * text is never dropped (#5482): a temporary scene keeps no server log (its rows have negative
 * ids), and the quiet room's feed has no paged history behind it in this reader.
 */
export function isRefetchable(payload: { id: number | string; scene_id?: number | null }): boolean {
  return payload.scene_id != null && Number(payload.id) > 0;
}

function bodyKey(id: number | string, timestamp: string, scene?: number | null): string {
  return `${scene ?? 'none'}:${id}:${timestamp}`;
}

function utf8Bytes(value: string): number {
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(value).byteLength;
  return unescape(encodeURIComponent(value)).length;
}

/**
 * Normalized body cache for websocket pose text.
 *
 * Metadata remains Redux-owned; full text is kept here, module-local and account-resettable so
 * it cannot leak through Redux persistence or across logout/account changes. Only a body the
 * server can supply again (`isRefetchable`) is bounded, least recently read first; every other
 * body is pinned, because this tab holds the only copy and a line the player saw must keep its
 * text (#5482).
 */
export class NarrativeBodyCache {
  private readonly entries = new Map<string, { body: NarrativeBody; bytes: number }>();
  private readonly pinned = new Map<string, NarrativeBody>();
  private bytes = 0;
  private evictions = 0;

  constructor(
    private readonly limits: NarrativeRetentionLimits = DEFAULT_NARRATIVE_RETENTION_LIMITS
  ) {}

  put(
    payload: Pick<InteractionWsPayload, 'id' | 'timestamp' | 'content' | 'line'> & {
      scene_id?: number | null;
    }
  ): void {
    const key = bodyKey(payload.id, payload.timestamp, payload.scene_id);
    const body = {
      content: payload.content,
      ...(payload.line === undefined ? {} : { line: payload.line }),
    };
    if (!isRefetchable(payload)) {
      this.pinned.set(key, body);
      return;
    }
    const bytes = utf8Bytes(body.content) + utf8Bytes(body.line ?? '');
    const previous = this.entries.get(key);
    if (previous) this.bytes -= previous.bytes;
    this.entries.delete(key);
    this.entries.set(key, { body, bytes });
    this.bytes += bytes;
    this.trim();
  }

  get(id: number | string, timestamp: string, scene?: number | null): NarrativeBody | undefined {
    const key = bodyKey(id, timestamp, scene);
    const kept = this.pinned.get(key);
    if (kept) return kept;
    const entry = this.entries.get(key);
    if (!entry) return undefined;
    this.entries.delete(key);
    this.entries.set(key, entry);
    return entry.body;
  }

  delete(id: number | string, timestamp: string, scene?: number | null): void {
    const key = bodyKey(id, timestamp, scene);
    this.pinned.delete(key);
    const entry = this.entries.get(key);
    if (!entry) return;
    this.entries.delete(key);
    this.bytes -= entry.bytes;
  }

  clear(): void {
    this.entries.clear();
    this.pinned.clear();
    this.bytes = 0;
    this.evictions = 0;
  }

  stats(): NarrativeBodyCacheStats {
    return {
      entries: this.entries.size + this.pinned.size,
      bytes: this.bytes,
      evictions: this.evictions,
    };
  }

  private trim(): void {
    while (
      this.entries.size > this.limits.maxCachedBodies ||
      this.bytes > this.limits.maxBodyBytes
    ) {
      const oldest = this.entries.keys().next().value as string | undefined;
      if (!oldest) break;
      const entry = this.entries.get(oldest);
      this.entries.delete(oldest);
      this.bytes -= entry?.bytes ?? 0;
      this.evictions += 1;
    }
  }
}

export const narrativeBodyCache = new NarrativeBodyCache();

export function clearNarrativeBodyCache(): void {
  narrativeBodyCache.clear();
}

export function getNarrativeBody(
  payload: Pick<InteractionWsPayload, 'id' | 'timestamp'> & { scene_id?: number | null }
): NarrativeBody | undefined {
  return narrativeBodyCache.get(payload.id, payload.timestamp, payload.scene_id);
}

/** The text of a live row: what the frame carried, else the cached body. */
export function bodyTextOf(
  payload: Pick<InteractionWsPayload, 'id' | 'timestamp'> & {
    scene_id?: number | null;
    content?: string | null;
  }
): string {
  return payload.content || getNarrativeBody(payload)?.content || '';
}

/**
 * Whether a live row has lost its text here: a stored scene's row whose body the cache let go.
 * The feed leaves it out of the live rows and reads it from the scene's REST history instead,
 * so a row is never shown without its text (#5482).
 */
export function hasLostBody(
  payload: Pick<InteractionWsPayload, 'id' | 'timestamp'> & {
    scene_id?: number | null;
    content?: string | null;
  }
): boolean {
  return isRefetchable(payload) && !bodyTextOf(payload);
}

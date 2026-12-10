import { describe, expect, it } from 'vitest';
import { NarrativeBodyCache, hasLostBody, isRefetchable } from './narrativeRetention';

const LIMITS = {
  maxTemporaryPoses: 2_000,
  maxBodyBytes: 8,
  maxMountedBodies: 150,
  maxCachedBodies: 2,
};

describe('NarrativeBodyCache', () => {
  it('accounts UTF-8 bytes and evicts least recently used bodies of stored scene rows', () => {
    const cache = new NarrativeBodyCache(LIMITS);
    cache.put({ id: 1, timestamp: 'a', content: 'é', scene_id: 4 });
    cache.put({ id: 2, timestamp: 'b', content: 'two', scene_id: 4 });
    expect(cache.get(1, 'a', 4)?.content).toBe('é');
    cache.put({ id: 3, timestamp: 'c', content: 'three', scene_id: 4 });
    expect(cache.get(1, 'a', 4)).toBeDefined();
    expect(cache.get(2, 'b', 4)).toBeUndefined();
    expect(cache.stats().entries).toBe(2);
  });

  // Regression for #5482: a temporary scene keeps no server log, so a body the cache let go was
  // gone for good and the line showed no text.
  it('never drops the text of a temporary scene line, however much else arrives', () => {
    const cache = new NarrativeBodyCache(LIMITS);
    cache.put({ id: -1_000_000, timestamp: 't', content: 'only copy', scene_id: 9 });
    for (let id = 1; id <= 10; id += 1) {
      cache.put({ id, timestamp: `s${id}`, content: 'stored', scene_id: 4 });
    }
    expect(cache.get(-1_000_000, 't', 9)?.content).toBe('only copy');
  });

  it('never drops the text of a quiet room line, which has no paged history behind it', () => {
    const cache = new NarrativeBodyCache(LIMITS);
    cache.put({ id: 70, timestamp: 'r', content: 'in the room', scene_id: null });
    for (let id = 1; id <= 10; id += 1) {
      cache.put({ id, timestamp: `s${id}`, content: 'stored', scene_id: 4 });
    }
    expect(cache.get(70, 'r', null)?.content).toBe('in the room');
  });

  it('clears account-scoped text', () => {
    const cache = new NarrativeBodyCache();
    cache.put({ id: 1, timestamp: 'a', content: 'pose', scene_id: 4 });
    cache.put({ id: -2, timestamp: 'b', content: 'temporary', scene_id: 9 });
    expect(cache.stats().entries).toBe(2);
    cache.clear();
    expect(cache.stats()).toMatchObject({ entries: 0, bytes: 0, evictions: 0 });
    expect(cache.get(-2, 'b', 9)).toBeUndefined();
  });
});

describe('which rows the server can give back (#5482)', () => {
  it('a stored scene row can be paged back from the scene history', () => {
    expect(isRefetchable({ id: 12, scene_id: 4 })).toBe(true);
  });

  it('a temporary scene row and a quiet room row cannot', () => {
    expect(isRefetchable({ id: -12, scene_id: 9 })).toBe(false);
    expect(isRefetchable({ id: 12, scene_id: null })).toBe(false);
  });

  it('only a stored scene row without its text counts as lost', () => {
    const bare = { timestamp: 't', content: '' };
    expect(hasLostBody({ ...bare, id: 5, scene_id: 4 })).toBe(true);
    expect(hasLostBody({ ...bare, id: 5, scene_id: 4, content: 'said' })).toBe(false);
    expect(hasLostBody({ ...bare, id: -5, scene_id: 9 })).toBe(false);
  });
});

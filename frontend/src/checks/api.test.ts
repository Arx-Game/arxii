/**
 * The check reads ask the server for the exact path and query it serves (#5373).
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '@/evennia_replacements/api';
import { fetchCheckCallPreview, fetchCheckCard, fetchDifficultyWords } from './api';

vi.mock('@/evennia_replacements/api', () => ({
  apiFetch: vi.fn(),
}));

const requested: string[] = [];

function answer(body: unknown): void {
  vi.mocked(apiFetch).mockImplementation(async (url) => {
    requested.push(String(url));
    return { ok: true, json: async () => body } as Response;
  });
}

describe('check reads', () => {
  beforeEach(() => {
    requested.length = 0;
    vi.mocked(apiFetch).mockReset();
  });

  it('reads a check card with the check, word and character', async () => {
    answer({});

    await fetchCheckCard({ check_type: 7, difficulty: 'hard', character_id: 18 });

    expect(requested).toEqual(['/api/checks/card/?check_type=7&difficulty=hard&character_id=18']);
  });

  it('adds the scene to a check card read in a scene', async () => {
    answer({});

    await fetchCheckCard({ check_type: 7, difficulty: 'hard', character_id: 18, scene: 3 });

    expect(requested).toEqual([
      '/api/checks/card/?check_type=7&difficulty=hard&character_id=18&scene=3',
    ]);
  });

  it('reads a call preview with the scene and one targets value for each roller', async () => {
    answer({ story_level: null, rollers: [] });

    await fetchCheckCallPreview({ check_type: 7, difficulty: 'hard', scene: 3, targets: [1, 2] });

    expect(requested).toEqual([
      '/api/checks/call-preview/?check_type=7&difficulty=hard&scene=3&targets=1&targets=2',
    ]);
  });

  it('reads the difficulty words', async () => {
    answer([]);

    await fetchDifficultyWords();

    expect(requested).toEqual(['/api/checks/difficulty-words/']);
  });
});

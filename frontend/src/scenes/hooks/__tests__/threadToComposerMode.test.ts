import { describe, expect, it } from 'vitest';
import type { Interaction } from '../../types';
import { tabKeyToComposerMode, threadToComposerMode } from '../threadToComposerMode';
import { groupThreads, type Thread, type ThreadPersona } from '../useThreading';

const ALISE = { id: 1, name: 'Alise' };
const BEN = { id: 2, name: 'Ben' };
const CARO = { id: 3, name: 'Caro' };
/** The mask Alise's player also wears. */
const GREY_MASK = { id: 11, name: 'Grey Mask' };
const ROOM = 'The Grand Ballroom';

/** Every face of the character the player is playing now: her own, and her mask. */
const OWN_FACES: ReadonlySet<number> = new Set([ALISE.id, GREY_MASK.id]);

function line(overrides: Partial<Interaction> & { id: number }): Interaction {
  return {
    persona: { ...ALISE, thumbnail_url: '' },
    content: 'A word with you.',
    mode: 'pose',
    timestamp: `2026-07-11T00:00:0${overrides.id}Z`,
    scene: 1,
    place: null,
    place_name: null,
    receiver_persona_ids: [],
    target_persona_ids: [],
    ...overrides,
  } as Interaction;
}

function by(persona: { id: number; name: string }): Interaction['persona'] {
  return { ...persona, thumbnail_url: '' } as Interaction['persona'];
}

/** The one thread these lines make, with the people in the room known by name. */
function threadOf(lines: Interaction[], people: ThreadPersona[] = [BEN, CARO]): Thread {
  const { threads } = groupThreads(lines, ROOM, { people });
  expect(threads).toHaveLength(1);
  return threads[0];
}

describe('tabKeyToComposerMode (#2165)', () => {
  it('derives a locked whisper mode from a resolved thread', () => {
    const thread = threadOf([
      line({ id: 1, mode: 'whisper', receiver_persona_ids: [BEN.id] }),
      line({ id: 2, mode: 'whisper', persona: by(BEN), receiver_persona_ids: [ALISE.id] }),
    ]);
    const mode = tabKeyToComposerMode('whisper:1,2', [thread], ROOM, OWN_FACES);
    expect(mode.command).toBe('whisper');
    expect(mode.targets).toEqual(['Ben']);
    expect(mode.locked).toBe(true);
  });

  it('falls back to a target-less locked whisper for an unresolved whisper key', () => {
    const mode = tabKeyToComposerMode('whisper:3,4', [], ROOM, OWN_FACES);
    expect(mode.command).toBe('whisper');
    expect(mode.targets).toEqual([]);
    expect(mode.locked).toBe(true);
  });

  it('falls back to locked tabletalk for an unresolved place key', () => {
    const mode = tabKeyToComposerMode('place:7', [], ROOM, OWN_FACES);
    expect(mode.command).toBe('tt');
    expect(mode.locked).toBe(true);
  });
});

describe('threadToComposerMode answers the other people in a thread (#5759)', () => {
  it('whispers back to the other person when the player wrote first', () => {
    const thread = threadOf([
      line({ id: 1, mode: 'whisper', receiver_persona_ids: [BEN.id] }),
      line({ id: 2, mode: 'whisper', persona: by(BEN), receiver_persona_ids: [ALISE.id] }),
    ]);
    const mode = threadToComposerMode(thread, ROOM, OWN_FACES);
    expect(mode.targets).toEqual(['Ben']);
    expect(mode.targetPersonaId).toBe(BEN.id);
    expect(mode.label).toContain('Ben');
    expect(mode.label).not.toContain('Alise');
  });

  it('names the receiver of a whisper nobody has answered yet', () => {
    const thread = threadOf([line({ id: 1, mode: 'whisper', receiver_persona_ids: [BEN.id] })]);
    const mode = threadToComposerMode(thread, ROOM, OWN_FACES);
    expect(mode.targets).toEqual(['Ben']);
    expect(mode.label).toContain('Ben');
  });

  it("never answers the player's own mask", () => {
    // She whispered as the mask, and wears her own face now.
    const thread = threadOf([
      line({
        id: 1,
        mode: 'whisper',
        persona: by(GREY_MASK),
        receiver_persona_ids: [BEN.id],
      }),
      line({ id: 2, mode: 'whisper', persona: by(BEN), receiver_persona_ids: [GREY_MASK.id] }),
    ]);
    expect(threadToComposerMode(thread, ROOM, OWN_FACES).targets).toEqual(['Ben']);
  });

  it('addresses nobody rather than the player when the receiver is not known by name', () => {
    const thread = threadOf([line({ id: 1, mode: 'whisper', receiver_persona_ids: [BEN.id] })], []);
    expect(threadToComposerMode(thread, ROOM, OWN_FACES).targets).toEqual([]);
  });

  it('leaves the player out of a thread of poses, and nobody else', () => {
    const thread = threadOf([
      line({ id: 1, target_persona_ids: [CARO.id] }),
      line({ id: 2, persona: by(BEN), target_persona_ids: [CARO.id] }),
    ]);
    // Caro has written nothing, but the thread is addressed to her.
    expect(threadToComposerMode(thread, ROOM, OWN_FACES).targets).toEqual(['Ben', 'Caro']);
  });

  it('poses to the room, and says so, when nobody else in the thread is known', () => {
    const thread = threadOf([line({ id: 1, target_persona_ids: [CARO.id] })], []);
    const mode = threadToComposerMode(thread, ROOM, OWN_FACES);
    expect(mode.targets).toEqual([]);
    expect(mode.label).toContain(ROOM);
    expect(mode.label).not.toContain('Alise');
  });

  it('addresses the person posed at when only the player has written', () => {
    const thread = threadOf([line({ id: 1, target_persona_ids: [CARO.id] })]);
    const mode = threadToComposerMode(thread, ROOM, OWN_FACES);
    expect(mode.targets).toEqual(['Caro']);
    expect(mode.targetPersonaId).toBe(CARO.id);
  });
});

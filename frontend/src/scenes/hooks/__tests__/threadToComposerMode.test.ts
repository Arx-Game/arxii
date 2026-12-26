import { describe, expect, it } from 'vitest';
import type { ComposerMode } from '@/game/components/CommandInput';
import type { Interaction } from '../../types';
import {
  replyComposerMode,
  tabKeyToComposerMode,
  threadToComposerMode,
} from '../threadToComposerMode';
import { groupThreads, type Thread, type ThreadPersona } from '../useThreading';
import { makeInteraction } from '@/test/utils/interactionFixtures';

const ALISE = { id: 1, name: 'Alise' };
const BEN = { id: 2, name: 'Ben' };
const CARO = { id: 3, name: 'Caro' };
/** The mask Alise's player also wears. */
const GREY_MASK = { id: 11, name: 'Grey Mask' };
const ROOM = 'The Grand Ballroom';

/** Every face of the character the player is playing now: her own, and her mask. */
const OWN_FACES: ReadonlySet<number> = new Set([ALISE.id, GREY_MASK.id]);

function line(overrides: Partial<Interaction> & { id: number }): Interaction {
  return makeInteraction({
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
  });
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

const NARRATOR = { id: 99, name: 'Narrator' };
const POSE_TO_ROOM: ComposerMode = { command: 'pose', targets: [], label: `Pose in ${ROOM}` };

describe('a conversation that holds answers keeps its audience (#5778)', () => {
  it('whispers in a whisper whose lines are stored as answers', () => {
    const thread = threadOf([
      line({ id: 1, mode: 'whisper', receiver_persona_ids: [BEN.id], thread_id: 'a' }),
      line({
        id: 2,
        mode: 'whisper',
        persona: by(BEN),
        receiver_persona_ids: [ALISE.id],
        thread_id: 'b',
        root_thread_id: 'a',
      }),
    ]);
    const mode = threadToComposerMode(thread, ROOM, OWN_FACES);
    expect(mode.command).toBe('whisper');
    expect(mode.targets).toEqual(['Ben']);
  });

  it('names the one person a whisper reaches when several heard the words', () => {
    const thread = threadOf([
      line({ id: 1, mode: 'mutter', persona: by(BEN), receiver_persona_ids: [ALISE.id, CARO.id] }),
    ]);
    const mode = threadToComposerMode(thread, ROOM, OWN_FACES);
    expect(mode.targets).toEqual(['Ben']);
    expect(mode.label).toBe('Whisper to Ben');
  });

  it('speaks at the table in table talk whose lines are stored as answers', () => {
    const thread = threadOf([
      line({ id: 1, place: 7, place_name: 'The Hearth', receiver_persona_ids: [BEN.id] }),
      line({
        id: 2,
        persona: by(BEN),
        place: 7,
        place_name: 'The Hearth',
        receiver_persona_ids: [ALISE.id],
        thread_id: 'a',
      }),
    ]);
    const mode = threadToComposerMode(thread, ROOM, OWN_FACES);
    expect(mode.command).toBe('tt');
    expect(mode.placeId).toBe(7);
  });

  it('poses to the room in a fight, and never to the Narrator or to who was struck', () => {
    const thread = threadOf([
      line({ id: 1, mode: 'outcome', persona: by(NARRATOR), target_persona_ids: [ALISE.id] }),
      line({ id: 2, mode: 'outcome', persona: by(NARRATOR), target_persona_ids: [CARO.id] }),
    ]);
    const mode = threadToComposerMode(thread, ROOM, OWN_FACES);
    expect(mode.command).toBe('pose');
    expect(mode.targets).toEqual([]);
    expect(mode.label).toBe(`Pose in ${ROOM}`);
  });

  it('answers the people who spoke about a blow, not the Narrator', () => {
    const thread = threadOf([
      line({ id: 1, mode: 'outcome', persona: by(NARRATOR), thread_id: 'a' }),
      line({ id: 2, persona: by(BEN), thread_id: 'a' }),
    ]);
    expect(threadToComposerMode(thread, ROOM, OWN_FACES).targets).toEqual(['Ben']);
  });
});

describe('replyComposerMode gives an answer the audience of its line (#5778)', () => {
  const answer = (to: Interaction, current = POSE_TO_ROOM) =>
    replyComposerMode(to, current, ROOM, OWN_FACES);

  it('whispers back whatever conversation is selected', () => {
    for (const mode of ['whisper', 'mutter']) {
      const heard = line({ id: 1, mode, persona: by(BEN), receiver_persona_ids: [ALISE.id] });
      expect(answer(heard)).toMatchObject({
        command: 'whisper',
        targets: ['Ben'],
        targetPersonaId: BEN.id,
        locked: true,
      });
    }
  });

  it('never poses an answer to a whisper of the player\u2019s own', () => {
    const own = line({ id: 1, mode: 'whisper', receiver_persona_ids: [BEN.id] });
    expect(answer(own)).toMatchObject({ command: 'whisper', targets: [], locked: true });
    const toBen = { command: 'whisper', targets: ['Ben'], label: 'Whisper to Ben' };
    expect(answer(own, toBen)).toBe(toBen);
  });

  it('answers table talk at its table', () => {
    const dealt = line({ id: 1, persona: by(BEN), place: 7, place_name: 'The Hearth' });
    expect(answer(dealt)).toMatchObject({ command: 'tt', placeId: 7, locked: true });
  });

  it('answers a blow to the room and nobody by name', () => {
    const blow = line({ id: 1, mode: 'outcome', persona: by(NARRATOR) });
    const toBen = { command: 'pose', targets: ['Ben'], label: 'Pose to Ben' };
    expect(answer(blow, toBen)).toMatchObject({ command: 'pose', targets: [] });
    const say = { command: 'say', targets: [], label: 'Say' };
    expect(answer(blow, say).command).toBe('say');
  });

  it('leaves the way of speaking alone for a line the room heard', () => {
    const say = { command: 'say', targets: [], label: 'Say' };
    expect(answer(line({ id: 1, persona: by(BEN) }), say)).toBe(say);
  });
});

/** What a beat is called: the server sends the internal description to the story's GM only. */

import { beatLabel } from '../beatLabel';

describe('beatLabel', () => {
  it('names a Secret beat to the GM by what it is about (#5764)', () => {
    const beat = {
      player_hint: '',
      visibility: 'secret',
      internal_description: 'The ferryman works for the regent.',
    };
    expect(beatLabel(beat)).toBe('The ferryman works for the regent.');
  });

  it('keeps the placeholder for a Secret beat sent without its description', () => {
    const beat = { player_hint: '', visibility: 'secret', internal_description: null };
    expect(beatLabel(beat)).toBe('(Hidden Beat)');
  });

  it('uses the hint first', () => {
    const beat = {
      player_hint: 'Who took the ferry',
      visibility: 'hinted',
      internal_description: 'The ferryman works for the regent.',
    };
    expect(beatLabel(beat)).toBe('Who took the ferry');
  });
});

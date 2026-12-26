import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PerkInspect } from '../PerkInspect';
import type { PayerOption } from '../../../types';
import { makePayerOption, makeThread } from '@/test/utils/threadFixtures';

const thread = makeThread({
  name: 'Pyromancy',
  level: 30,
  target_kind: 'GIFT',
  resonance_name: 'Fury',
  resonances: [
    { resonance_id: 1, resonance_name: 'Fury', amount: 30, leads: true },
    { resonance_id: 2, resonance_name: 'Domination', amount: 10, leads: false },
  ],
});

const effect: PayerOption['effects'][number] = {
  kind: 'FLAT_BONUS',
  authored_value: 2,
  level_multiplier: 3,
  scaled_value: 6,
  vital_target: null,
  source_thread_id: 1,
  source_thread_level: 20,
  source_tier: 2,
  narrative_snippet: 'The fire bends toward whoever you mean to break.',
  inactive: false,
  inactive_reason: null,
  capability_name: null,
  capability_value: null,
  resistance_damage_type_name: null,
};

describe('PerkInspect', () => {
  it('shows the amount, how it was worked out, its source and the level read', () => {
    render(
      <PerkInspect
        thread={thread}
        option={makePayerOption({
          resonance_id: 2,
          resonance_name: 'Domination',
          effects: [effect],
          level_read: 20,
        })}
        open
        onOpenChange={vi.fn()}
      />
    );
    const panel = screen.getByTestId('perk-inspect-0');
    expect(panel).toHaveTextContent('Bonus to this cast');
    expect(panel).toHaveTextContent('Amount+6');
    expect(panel).toHaveTextContent('Worked out2 x 3');
    expect(panel).toHaveTextContent('Domination pull perk for Gift threads, tier 2');
    expect(panel).toHaveTextContent(
      'Thread level used20 (thread is 30; Domination is not its leading resonance)'
    );
    expect(panel).toHaveTextContent('The fire bends toward whoever you mean to break.');
  });

  it('reads the full thread level for the leading resonance', () => {
    render(
      <PerkInspect
        thread={thread}
        option={makePayerOption({ resonance_name: 'Fury', effects: [effect], level_read: 30 })}
        open
        onOpenChange={vi.fn()}
      />
    );
    expect(screen.getByTestId('perk-inspect-0')).toHaveTextContent('Thread level used30');
    expect(screen.getByTestId('perk-inspect-0')).not.toHaveTextContent('leading resonance');
  });

  it('says a held resonance the thread never took in has no perks and why', () => {
    render(
      <PerkInspect
        thread={thread}
        option={makePayerOption({ resonance_id: 3, resonance_name: 'Wonder', level_read: 30 })}
        open
        onOpenChange={vi.fn()}
      />
    );
    expect(screen.getByTestId('perk-inspect-none')).toHaveTextContent('No perks on this thread');
  });

  it('keeps a perk that is not active, with its reason', () => {
    const inactive = { ...effect, inactive: true, inactive_reason: 'Not in a sanctum.' };
    render(
      <PerkInspect
        thread={thread}
        option={makePayerOption({ resonance_name: 'Fury', effects: [inactive], level_read: 30 })}
        open
        onOpenChange={vi.fn()}
      />
    );
    expect(screen.getByTestId('perk-inspect-0')).toHaveTextContent('Not in a sanctum.');
  });
  it('shows the multiplier unrounded and the rounding, so the working matches the amount', () => {
    const level9 = { ...effect, authored_value: 6, level_multiplier: 0.9, scaled_value: 5 };
    render(
      <PerkInspect
        thread={thread}
        option={makePayerOption({ resonance_name: 'Fury', effects: [level9], level_read: 9 })}
        open
        onOpenChange={vi.fn()}
      />
    );
    const panel = screen.getByTestId('perk-inspect-0');
    expect(panel).toHaveTextContent('Amount+5');
    expect(panel).toHaveTextContent('Worked out6 x 0.9 = 5.4, rounded to 5');
  });

  it('names the capability a perk grants instead of a generic label', () => {
    const cowed = {
      ...effect,
      kind: 'CAPABILITY_GRANT',
      authored_value: null,
      scaled_value: null as unknown as number,
      capability_name: 'Cowed',
      capability_value: 2,
    };
    render(
      <PerkInspect
        thread={thread}
        option={makePayerOption({
          resonance_id: 2,
          resonance_name: 'Domination',
          effects: [cowed],
          level_read: 20,
        })}
        open
        onOpenChange={vi.fn()}
      />
    );
    const panel = screen.getByTestId('perk-inspect-0');
    expect(panel).toHaveTextContent('Grants Cowed');
    expect(panel).toHaveTextContent('Amount2');
    expect(panel).not.toHaveTextContent('Grants a capability');
  });
});

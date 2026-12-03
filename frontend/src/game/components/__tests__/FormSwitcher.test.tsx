import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { SwitchableAlternateSelf } from '../../formQueries';
import { FormSwitcher } from '../FormSwitcher';
import { checkCardFixture } from '@/combat/__tests__/checkCardFixture';

const { state } = vi.hoisted(() => ({
  state: { alternates: [] as SwitchableAlternateSelf[] },
}));

vi.mock('../../formQueries', () => ({
  useAlternateSelvesQuery: () => ({ data: state.alternates }),
  useShiftFormMutation: () => ({ mutate: vi.fn(), isPending: false, error: null }),
  useRevertFormMutation: () => ({ mutate: vi.fn(), isPending: false, error: null }),
}));

vi.mock('../../personaQueries', () => ({
  useCharacterPersonasQuery: () => ({ data: [] }),
  useSetPersonaProfileMutation: () => ({
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
    reset: vi.fn(),
    isPending: false,
    isError: false,
    error: null,
  }),
}));

vi.mock('../../faceQueries', () => ({
  useFacePortraitMutation: () => ({ mutate: vi.fn(), isPending: false }),
  useSetFaceDescriptionMutation: () => ({ mutateAsync: vi.fn(), isPending: false }),
  usePortraitChoicesQuery: () => ({ data: [], isError: false }),
}));
vi.mock('@/roster/gallery', () => ({ useMediaUsageQuery: () => ({ data: undefined }) }));

function alternate(id: number, name: string): SwitchableAlternateSelf {
  return {
    id,
    display_name: name,
    persona_name: null,
    form_name: name,
    has_combat_profile: false,
    has_techniques: false,
    is_active: false,
    compulsion: null,
    persona_id: null,
    thumbnail_url: '',
    has_portrait: false,
  };
}

describe('FormSwitcher', () => {
  // #4321: with nothing to shift into there is no form control at all, the
  // same rule PersonaSwitcher applies to a single face.
  it('draws nothing for a character with no alternate self', () => {
    state.alternates = [];
    const { container } = render(<FormSwitcher characterSheetId={1} />);
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText('True self')).not.toBeInTheDocument();
  });

  it('shows the worn form once an alternate self exists', () => {
    state.alternates = [alternate(2, 'Wolf')];
    render(<FormSwitcher characterSheetId={1} />);
    expect(screen.getByTitle('Shift into an alternate self')).toHaveTextContent('True self');
  });

  it('marks Revert with its difficulty word while a compulsion judges changing back', () => {
    state.alternates = [
      {
        ...alternate(2, 'Wolf'),
        is_active: true,
        compulsion: {
          condition_name: 'Berserk',
          wants_label: 'Attack an opponent',
          attack_target_name: 'Bandit Captain',
          check_name: 'Resist compulsion',
          wants: 'attack_opponent',
          forced_burn_bands: [],
          resonance_name: null,
          break_free_mode: 'none',
          break_free_check_name: null,
          break_free_card: null,
          against: [
            {
              action_key: 'revert_form',
              label: 'revert_form',
              forbidden: true,
              check_card: checkCardFixture({ difficulty_word: 'Daunting', rank_gap: -3 }),
            },
          ],
        },
      },
    ];
    render(<FormSwitcher characterSheetId={1} />);
    expect(screen.getByTestId('compulsion-difficulty-revert_form')).toHaveTextContent(
      'ForbiddenDaunting(−3)'
    );
  });
});

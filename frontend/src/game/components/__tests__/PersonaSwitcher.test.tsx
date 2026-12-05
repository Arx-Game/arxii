import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { SwitchablePersona } from '../../personaQueries';
import { PersonaSwitcher } from '../PersonaSwitcher';

const { state, mutate } = vi.hoisted(() => ({
  state: { personas: [] as SwitchablePersona[] },
  mutate: vi.fn(),
}));

vi.mock('../../personaQueries', () => ({
  useCharacterPersonasQuery: () => ({ data: state.personas }),
  useSetActivePersonaMutation: () => ({ mutate, isPending: false }),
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
vi.mock('../../detailsBoxQueries', () => ({
  useKitWorn: () => ({ data: false, refetch: vi.fn() }),
}));
vi.mock('@/magic/queries', () => ({ useHeldPerks: () => ({ data: [] }) }));

function persona(
  id: number,
  name: string,
  type: SwitchablePersona['persona_type']
): SwitchablePersona {
  return {
    id,
    name,
    persona_type: type,
    is_fake_name: type === 'temporary',
    thumbnail_url: null,
    thumbnail_media_url: null,
    guise_concept: '',
    guise_quote: '',
    guise_never_do: '',
    guise_protect: '',
    guise_fear: '',
    guise_background: '',
    description: '',
    has_portrait: false,
  };
}

describe('PersonaSwitcher', () => {
  it('shows the worn face when more than one identity exists', () => {
    state.personas = [
      persona(1, 'Bob the Great', 'primary'),
      persona(2, 'Robert DVile', 'established'),
    ];
    render(<PersonaSwitcher characterSheetId={1} activePersonaId={2} />);
    expect(screen.getByText('Robert DVile')).toBeInTheDocument();
  });

  it('renders just the name (no switcher) for a single identity', () => {
    state.personas = [persona(1, 'Bob the Great', 'primary')];
    render(<PersonaSwitcher characterSheetId={1} activePersonaId={1} />);
    expect(screen.getByText('Bob the Great')).toBeInTheDocument();
    expect(screen.queryByTitle(/Switch which identity/)).not.toBeInTheDocument();
  });
});

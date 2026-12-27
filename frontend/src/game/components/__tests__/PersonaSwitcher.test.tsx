import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { SwitchablePersona } from '../../personaQueries';
import { PersonaSwitcher } from '../PersonaSwitcher';
import { makeSwitchablePersona } from '@/test/utils/accountFixtures';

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
  useKitWorn: () => ({ data: null, refetch: vi.fn() }),
}));
vi.mock('@/magic/queries', () => ({ useHeldPerks: () => ({ data: [] }) }));

describe('PersonaSwitcher', () => {
  it('shows the worn face when more than one identity exists', () => {
    state.personas = [
      makeSwitchablePersona({ id: 1, name: 'Bob the Great' }),
      makeSwitchablePersona({ id: 2, name: 'Robert DVile', persona_type: 'established' }),
    ];
    render(<PersonaSwitcher characterSheetId={1} activePersonaId={2} />);
    expect(screen.getByText('Robert DVile')).toBeInTheDocument();
  });

  it('renders just the name (no switcher) for a single identity', () => {
    state.personas = [makeSwitchablePersona({ id: 1, name: 'Bob the Great' })];
    render(<PersonaSwitcher characterSheetId={1} activePersonaId={1} />);
    expect(screen.getByText('Bob the Great')).toBeInTheDocument();
    expect(screen.queryByTitle(/Switch which identity/)).not.toBeInTheDocument();
  });
});

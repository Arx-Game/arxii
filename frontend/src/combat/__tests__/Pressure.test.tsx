/**
 * Tests for the Pressure rail section (#4738): intensity, control, and the Fury chip.
 */

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { Pressure } from '../sections/Pressure';
import type { Participant } from '../types';
import { makeEncounter, makeParticipant } from '@/test/utils/encounterFixtures';

function tiredParticipant(overrides: Partial<Participant> = {}): Participant {
  return makeParticipant({
    fatigue: {
      physical: { current: 3, capacity: 12 },
      social: { current: 1, capacity: 9 },
      mental: { current: 4, capacity: 11 },
    },
    ...overrides,
  });
}

describe('Pressure', () => {
  it("shows the viewer's own intensity and control", () => {
    render(
      <Pressure
        encounter={makeEncounter({
          participants: [
            tiredParticipant({ intensity_modifier: 8, control_modifier: -6 }),
            tiredParticipant({
              id: 2,
              character_sheet_id: 2002,
              intensity_modifier: 30,
              control_modifier: 4,
            }),
          ],
        })}
        characterSheetId={1001}
      />
    );
    expect(screen.getByTestId('pressure-intensity')).toHaveTextContent('Intensity+8');
    expect(screen.getByTestId('pressure-control')).toHaveTextContent('Control-6');
  });

  it('shows the Fury chip once control has been surrendered', () => {
    render(
      <Pressure
        encounter={makeEncounter({
          participants: [
            tiredParticipant({
              intensity_modifier: 8,
              control_modifier: -6,
              fury_control_surrendered: 6,
            }),
          ],
        })}
        characterSheetId={1001}
      />
    );
    const chip = screen.getByTestId('pressure-fury-chip');
    expect(chip).toHaveTextContent('Fury: surrendered 6 control');
    // A light-theme colour and a dark one: a single pale red was unreadable on a white card.
    expect(chip).toHaveClass('text-red-700', 'dark:text-red-400');
  });

  it('shows no Fury chip when nothing was surrendered', () => {
    render(
      <Pressure
        encounter={makeEncounter({
          participants: [
            tiredParticipant({
              intensity_modifier: 0,
              control_modifier: 0,
              fury_control_surrendered: 0,
            }),
          ],
        })}
        characterSheetId={1001}
      />
    );
    expect(screen.getByTestId('pressure-section')).toBeInTheDocument();
    expect(screen.queryByTestId('pressure-fury-chip')).not.toBeInTheDocument();
  });

  it('renders nothing without a combat engagement', () => {
    render(
      <Pressure
        encounter={makeEncounter({ participants: [tiredParticipant()] })}
        characterSheetId={1001}
      />
    );
    expect(screen.queryByTestId('pressure-section')).not.toBeInTheDocument();
  });
});

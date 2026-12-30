/** The bar's clock (#1522): the game's own hour, the same for every player. */
import { screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { renderWithProviders } from '@/test/utils/renderWithProviders';
import { WeatherWidget } from '../WeatherWidget';

vi.mock('../../queries', () => ({
  useWeatherConditions: () => ({
    data: {
      ic_time: '0012-03-04T00:03:00+00:00',
      phase: 'night',
      season: 'winter',
      moon_phase: null,
      weather_type: null,
      emit_text: null,
    },
  }),
}));

describe('WeatherWidget', () => {
  const zone = process.env.TZ;
  beforeEach(() => {
    process.env.TZ = 'America/New_York';
  });
  afterEach(() => {
    if (zone === undefined) delete process.env.TZ;
    else process.env.TZ = zone;
  });

  // Regression for #6123: a player in New York read 07:07 PM at midnight in the game.
  it('shows the game hour in any time zone', () => {
    renderWithProviders(<WeatherWidget />);
    expect(screen.getByLabelText('Local time and weather')).toHaveTextContent(/12:03 AM/);
  });
});

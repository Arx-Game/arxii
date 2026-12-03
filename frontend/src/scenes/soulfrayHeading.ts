import type { SoulfrayWarningData } from './actionTypes';

/**
 * The heading of a Soulfray warning (#5397). The server's shortfall sentence ("This costs 14
 * more anima than you have, so it will leave you in <stage>.") already names the stage, so a
 * warning that shows it heads with the bare label; any other warning heads with the stage name,
 * which is then the only place it appears.
 */
export function soulfrayHeading(warning: SoulfrayWarningData, showsShortfallLine: boolean): string {
  return showsShortfallLine ? 'Soulfray Warning' : `Soulfray Warning: ${warning.stage_name}`;
}

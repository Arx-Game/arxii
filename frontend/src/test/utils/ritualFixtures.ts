/** The shared `RitualWithSchema` builder. */

import type { RitualWithSchema } from '@/rituals/types';

/** A service ritual with no input fields. */
export function makeRitual(overrides: Partial<RitualWithSchema> = {}): RitualWithSchema {
  return {
    id: 1,
    name: 'Test Ritual',
    description: '',
    narrative_prose: '',
    hedge_accessible: false,
    glimpse_eligible: false,
    execution_kind: 'SERVICE',
    input_schema: null,
    author_account_id: null,
    viewer_can_edit: false,
    check_config: null,
    client_hosted: false,
    participation_rule: 'FORMATION',
    min_participants: null,
    max_participants: null,
    is_imbuing: false,
    begun_on_covenant_page: false,
    ...overrides,
  };
}

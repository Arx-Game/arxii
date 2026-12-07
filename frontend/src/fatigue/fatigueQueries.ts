import type { components } from '@/generated/api';

// Sourced from the generated OpenAPI schema. `zone` is a ChoiceField on the wire
// (FatiguePoolStatusSerializer), so the union is generated, not hand-written.
export type FatigueZone = components['schemas']['ZoneEnum'];
export type FatiguePoolStatus = components['schemas']['FatiguePoolStatus'];
export type FatigueStatus = components['schemas']['VitalsFatigue'];

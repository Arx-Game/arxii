# Test Utilities

This directory provides helpers for writing frontend tests.

- `renderWithProviders.tsx` wraps components with the Redux store, React Query client, and React Router for rendering.
- `playerActionFixtures.ts` — `makeGMPlaceAction(positionId)` builds a `gm_place_in_position` `PlayerAction` (#3385), shared by `CombatTacticalMap.test.tsx` and `SceneTacticalMap.test.tsx`. Most `PlayerAction` fixtures stay local to their own test file (the established per-file convention here); this one moved here because it was duplicated byte-for-byte across two files exercising the same feature.

## One builder for each server object

Each builder below returns a complete object with defaults and takes one argument, the fields that differ: `makeThread({ level: 3 })`. Use the builder instead of writing one of these objects out by hand. A wrapper that sets the values one file shares (`relationshipThread`) calls the builder. When the server adds a required field, add it to the builder's default here.

| File                 | Builders                                                                                             |
| -------------------- | ---------------------------------------------------------------------------------------------------- |
| `codexFixtures.ts`   | `makeCodexEntry`                                                                                     |
| `journalFixtures.ts` | `makeJournalEntry`                                                                                   |
| `ritualFixtures.ts`  | `makeRitual`                                                                                         |
| `threadFixtures.ts`  | `makeThread`, `makeThreadHubSummary`, `makeCharacterResonance`, `makePayerOption`, `makePullPreview` |

Add additional utilities here as needed and update this document when they are introduced or modified.

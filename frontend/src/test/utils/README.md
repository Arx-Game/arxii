# Test Utilities

This directory provides helpers for writing frontend tests.

- `renderWithProviders.tsx` wraps components with the Redux store, React Query client, and React Router for rendering.

## One builder for each server object

Each builder below returns a complete object with defaults and takes one argument, the fields that differ: `makeThread({ level: 3 })`. In `playerActionFixtures.ts`, `makeMoveAction` also takes the place to move to, and `makeGMPlaceAction` takes only the place. Use the builder instead of writing one of these objects out by hand. A wrapper that sets the values one file shares (`visitedTable`, `ilsavetSheet`) calls the builder. When the server adds a required field, add it to the builder's default here.

| File                           | Builders                                                                                             |
| ------------------------------ | ---------------------------------------------------------------------------------------------------- |
| `accountFixtures.ts`           | `makeAccount`, `makeRosterEntry`, `makeSwitchablePersona`                                            |
| `characterCreationFixtures.ts` | `makeVisibleOffer`, `makeDraftDistinction`, `makeGlimpseTag`                                         |
| `characterSheetFixtures.ts`    | `makeCharacterSheet`                                                                                 |
| `checkFixtures.ts`             | `makeCheckCard`, `makeCheckLine`, `makeCheckWheel`                                                   |
| `codexFixtures.ts`             | `makeCodexEntry`                                                                                     |
| `encounterFixtures.ts`         | `makeEncounter`, `makeParticipant`, `makeTiredParticipant`, `makeOpponent`, `makePositionNode`       |
| `interactionFixtures.ts`       | `makeInteraction`                                                                                    |
| `itemFixtures.ts`              | `makeItemInstance`, `makeOutfit`                                                                     |
| `journalFixtures.ts`           | `makeJournalEntry`                                                                                   |
| `playerActionFixtures.ts`      | `makePlayerAction`, `makeActionRef`, `makeMoveAction`, `makeGMPlaceAction`                           |
| `quirkFixtures.ts`             | `makeQuirk`                                                                                          |
| `renownFixtures.ts`            | `makeRenown`                                                                                         |
| `ritualFixtures.ts`            | `makeRitual`                                                                                         |
| `sceneFixtures.ts`             | `makeSceneDetail`, `makeSceneSummary`                                                                |
| `storyFixtures.ts`             | `makeBeat`                                                                                           |
| `tableFixtures.ts`             | `makeGMTable`                                                                                        |
| `threadFixtures.ts`            | `makeThread`, `makeThreadHubSummary`, `makeCharacterResonance`, `makePayerOption`, `makePullPreview` |
| `worldBuilderFixtures.ts`      | `makeWorldBuilderArea`, `makeWorldBuilderRoom`, `makeWorldBuilderAreaManager`                        |

Add additional utilities here as needed and update this document when they are introduced or modified.

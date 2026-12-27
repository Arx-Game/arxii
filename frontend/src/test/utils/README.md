# Test Utilities

This directory provides helpers for writing frontend tests.

- `renderWithProviders.tsx` wraps components with the Redux store, React Query client, and React Router for rendering.
- `resizeObserver.ts` stands in for the browser's `ResizeObserver`, which jsdom does not have.
- The `*Fixtures.ts` files hold one builder per object the server sends, grouped by area. The
  table below lists them all.

## Building a server object

Each builder returns a complete object and takes one `overrides` argument. In
`playerActionFixtures.ts`, `makeMoveAction` also takes the place to move to, and
`makeGMPlaceAction` takes only the place. A test names only the fields it is about:

```ts
const encounter = makeEncounter({
  round_number: 2,
  participants: [makeParticipant({ health: 4 })],
});
```

- **Do not write the object out in a test file, and do not add a private builder.** The
  default has the type the page itself uses, so a new required field is one compile error in the
  builder's file. Most of those types are generated from the server's schema; the rest are written
  by hand beside the component. Before #5682 the same field had to be added to dozens of test files.
- **Do not cast an incomplete object** (`{ id: 1 } as unknown as Participant`). The cast hides a
  missing field from the compiler. Call the builder with `{ id: 1 }`.
- **A file may name its own situation** with a small function that calls the shared builder, such
  as `gmEncounter(overrides)` in `GMEncounterControls.test.tsx`. Give it a name of its own, and
  state only the fields that differ from the shared default.
- **A new object gets its builder here** when its second test file needs one.

## The builders

A wrapper that sets the values one file shares (`visitedTable`, `ilsavetSheet`) calls the builder.
When the server adds a required field, add it to the builder's default.

| File                           | Builders                                                                                                            |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------- |
| `accountFixtures.ts`           | `makeAccount`, `makeRosterEntry`, `makeSwitchablePersona`                                                           |
| `characterCreationFixtures.ts` | `makeVisibleOffer`, `makeDraftDistinction`, `makeGlimpseTag`                                                        |
| `characterSheetFixtures.ts`    | `makeCharacterSheet`                                                                                                |
| `checkFixtures.ts`             | `makeCheckCard`, `makeCheckLine`, `makeCheckWheel`                                                                  |
| `codexFixtures.ts`             | `makeCodexEntry`                                                                                                    |
| `encounterFixtures.ts`         | `makeEncounter`, `makeParticipant`, `makeTiredParticipant`, `makeOpponent`, `makePositionNode`, `makePendingAttack` |
| `interactionFixtures.ts`       | `makeInteraction`                                                                                                   |
| `itemFixtures.ts`              | `makeItemInstance`, `makeOutfit`                                                                                    |
| `journalFixtures.ts`           | `makeJournalEntry`                                                                                                  |
| `playerActionFixtures.ts`      | `makePlayerAction`, `makeActionRef`, `makeMoveAction`, `makeGMPlaceAction`                                          |
| `quirkFixtures.ts`             | `makeQuirk`                                                                                                         |
| `renownFixtures.ts`            | `makeRenown`                                                                                                        |
| `ritualFixtures.ts`            | `makeRitual`                                                                                                        |
| `sceneFixtures.ts`             | `makeSceneDetail`, `makeSceneSummary`                                                                               |
| `storyFixtures.ts`             | `makeBeat`                                                                                                          |
| `tableFixtures.ts`             | `makeGMTable`                                                                                                       |
| `threadFixtures.ts`            | `makeThread`, `makeThreadHubSummary`, `makeCharacterResonance`, `makePayerOption`, `makePullPreview`                |
| `worldBuilderFixtures.ts`      | `makeWorldBuilderArea`, `makeWorldBuilderRoom`, `makeWorldBuilderAreaManager`                                       |

Add additional utilities here as needed and update this document when they are introduced or modified.

# Test Utilities

This directory provides helpers for writing frontend tests.

- `renderWithProviders.tsx` wraps components with the Redux store, React Query client, and React Router for rendering.
- `resizeObserver.ts` stands in for the browser's `ResizeObserver`, which jsdom does not have.
- The `*Fixtures.ts` files hold one builder per object the server sends:
  - `accountFixtures.ts`: `makeAccount`, `makeRosterEntry`, `makeSwitchablePersona`
  - `checkFixtures.ts`: `makeCheckCard`, `makeCheckLine`, `makeCheckWheel`
  - `encounterFixtures.ts`: `makeEncounter`, `makeParticipant`, `makeOpponent`, `makePositionNode`
  - `interactionFixtures.ts`: `makeInteraction`
  - `playerActionFixtures.ts`: `makePlayerAction`, `makeActionRef`, `makeMoveAction`, `makeGMPlaceAction`
  - `sceneFixtures.ts`: `makeSceneDetail`, `makeSceneSummary`

## Building a server object

Each builder returns a complete object and takes one `overrides` argument. A test names only
the fields it is about:

```ts
const encounter = makeEncounter({ status: 'declaring', participants: [makeParticipant()] });
```

- **Do not write the object out in a test file, and do not add a private builder.** The return
  type comes from the generated API types, so a new required field is one compile error in the
  builder's file. Before #5682 the same field had to be added to dozens of test files.
- **Do not cast an incomplete object** (`{ id: 1 } as unknown as Participant`). The cast hides a
  missing field from the compiler. Call the builder with `{ id: 1 }`.
- **A file may name its own situation** with a small function that calls the shared builder, such
  as `gmEncounter(overrides)` in `GMEncounterControls.test.tsx`. Give it a name of its own, and
  state only the fields that differ from the shared default.
- **A new object gets its builder here** when its second test file needs one.

Add additional utilities here as needed and update this document when they are introduced or modified.

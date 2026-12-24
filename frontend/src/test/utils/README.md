# Test Utilities

This directory provides helpers for writing frontend tests.

- `renderWithProviders.tsx` wraps components with the Redux store, React Query client, and React Router for rendering.
- `resizeObserver.ts` stands in for the browser's `ResizeObserver`, which jsdom does not have.
- The `*Fixtures.ts` files hold one builder per object the server sends, grouped by area. For
  example, `encounterFixtures.ts` has `makeEncounter`, `makeParticipant`, `makeOpponent` and
  `makePositionNode`. `grep -rn "export function make" src/test/utils` lists them all.

## Building a server object

Each builder returns a complete object and takes one `overrides` argument (the two move
builders in `playerActionFixtures.ts` also take the place they move to). A test names only the
fields it is about:

```ts
const encounter = makeEncounter({ status: 'declaring', participants: [makeParticipant()] });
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

Add additional utilities here as needed and update this document when they are introduced or modified.

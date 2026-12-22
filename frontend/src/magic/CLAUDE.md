# Magic Module

Reference detail for this folder (models, flows, history) is in `REFERENCE.md` beside this file; the system doc is `docs/systems/magic.md`.

## File Inventory

### `api.ts`

- `imbueThreadAuto(characterSheetId, threadId, amount, resonanceId?)` — resolves the Rite of
  Imbuing via the serialized `is_imbuing` flag (NOT `service_function_path`,
  which the serializer never sends — the old filter made web imbuing dead on
  every server, #audit2), then POSTs `rituals/perform/` with
  `{ thread_id, amount, resonance_id? }` (`resonance_id` is the held resonance that pays;
  omitted, the thread's leading resonance pays, #5123). The canonical rite is CEREMONY-kind and the web is
  its client-hosted UI, so the backend fuses the `imbue` finisher into that
  one POST (performing the ceremony alone would only mint the pending effect).

**Motif style bindings (#2030):**

Wire contract: `MotifStyleViewSet` (`src/world/magic/views_motif_style.py`) —
`list`/`bind`/`unbind` dispatch `ListMotifStylesAction` / `BindMotifStyleAction` /
`UnbindMotifStyleAction` (`src/actions/definitions/motif_style.py`). These endpoints
are plain views (no `@extend_schema` yet), so the generated schema records "No
response body" for them — `MotifStyleBindingsResponse` / `BindMotifStyleRequest` /
`UnbindMotifStyleRequest` in `types.ts` are hand-rolled to mirror the action `data`
dicts instead. `GET /api/items/styles/` IS a generated `ReadOnlyModelViewSet`
(`items` app), so `PaginatedStyleList`/`StyleCatalogEntry` are re-exported cleanly.

**Cross-character scoping (#2030 review fix):** all three functions take a
`characterId` and send it as the `X-Character-ID` header — same mechanism as
`getPathIntent`/`putPathIntent` below. The backend (`MotifStyleViewSet`) resolves
that header (validated as owned via `CharacterContextMixin`) ahead of the caller's
active puppet, so viewing a non-puppeted alt's sheet reads/writes THAT alt's
bindings, not the puppet's. Falls back to the active puppet when the header is
omitted; a header naming an unowned character 404s rather than silently acting
as the puppet.

- `getMotifStyleBindings(characterId)` — GET `/api/magic/motif-styles/`
  (`X-Character-ID` header) → `MotifStyleBindingsResponse` (`{ bindings: MotifStyleBinding[] }`)
- `bindMotifStyle(characterId, body)` — POST `/api/magic/motif-styles/bind/`
  (`X-Character-ID` header), body `{ style_id, resonance_id }`. 400s (audacity cap
  exceeded, unclaimed resonance, unknown style) carry a `{detail}` string via
  `readErrorDetail`.
- `unbindMotifStyle(characterId, body)` — POST `/api/magic/motif-styles/unbind/`
  (`X-Character-ID` header), body `{ style_id }`. 400 (style not bound) carries a
  `{detail}` string.
- `getStyleCatalog()` — GET `/api/items/styles/` → `PaginatedStyleList`. Paginated
  (page_size=50, `ItemTemplatePagination`); the bind form only fetches the first
  page for the current catalog size — revisit if the catalog grows past 50 rows.

### `queries.ts`

- `usePendingAlterations()` — auth-guarded (`enabled: !!account`; no fetch while logged out); polls every 30 s via `refetchInterval`. `throwOnError` is deliberately NOT set — the hook backs the site-wide banner, which must degrade to rendering nothing on fetch errors instead of crashing every page through the error boundary.

**Note:** `previewPull` is NOT a hook — it's a plain `api.previewPull(body)` async function.
Pull previews are user-driven and ephemeral; components should debounce calls manually.

### `aura.ts` and `auraQueries.ts` (#5123)

`aura.ts` is the one place an aura's figures become language
(never a number to a player): `shareInWords(share, total)` (the backend `share_in_words`
thresholds in `world/magic/services/drift.py`, so every surface reads alike), `auraSentence(shares)`
("Mostly primal, a third abyssal.") and `affinitySlug`. `auraQueries.ts` holds
`useCharacterAuras(characterId | null, enabled)` (GET `/api/magic/character-auras/[?character=]`,
the owner's own auras with `settled_percent`, `unsettled`, `unsettled_line` and the live `picture`). It
reads again whenever the sheet opens and every 30 seconds after, as "Your resonances" does, so the two
agree. They live apart from `api.ts` and `queries.ts`, so a test that mocks `@/magic/queries` wholesale
must also mock `@/magic/auraQueries`.

### The picture of an aura (#5231, #5642, ADR-5642)

- **One drawing.** `auraSwirl.ts` is pure (`auraPaints`, `drawAura`, `colorAt`) and `AuraSwirl` is its only
  caller. Creation, a look and the sheet all mount it; a new place that shows an aura mounts it too.
- **A colour is always named.** Mount `AuraPicture`, which names the colour under the pointer, with
  `AuraColorList` or another list of names beside it. Only creation's strength step mounts `AuraSwirl` bare,
  because its cards are the names. It alone passes `lit`, the wide bloom and lit rim creation has had since
  #5231; anywhere else a kindled glow burns in that space.
- **What the server does not send stays unknown.** The sheet payload's `picture` is always calm. The live one
  comes from `useCharacterAuras` and is null for anyone but the character's own player, so never work out a
  strength or a Soulfray stage on the client.
- `SheetAura` is the sheet's: the picture, the sentence, the "Unsettled" status and the Soulfray line. It adds
  the affinity descriptions to the card (`useAffinities`), so a test that mocks
  `@/character-creation/queries` wholesale and renders `SpellbookTab` must give it `useAffinities`.
- jsdom has no canvas, so the shared test setup answers `getContext` with null and nothing is drawn. A test
  that reads pixels stubs its own context (`AuraPicture.test.tsx`).

### `components/CastResonancePicker.tsx` (#5231)

Nothing is drawn
with fewer than two options. Picking the default sends nothing (a worn alternate self's resonance is
its own default entry and is not on the Gift's thread, so the server would refuse its id); picking
any other sends `preferred_resonance_id`. It is separate from `TechniqueFormPicker`, which keeps choosing
forms: picking a variant form moves the resonance picker to that form's resonance, a pick made after
wins, and the base form leaves it alone.

### `components/threads/WeaveThreadWizard.tsx`

Step 2: select anchor — for RELATIONSHIP_TRACK this is a "with
whom" partner-then-type picker (#2159, #3957): partner choices come from one
`@/relationships/api.listMyTies()` call, kept where the tie holds at least one UNENDED
label whose `type` is among `ThreadHubSummary.weavable_relationship_type_ids`; a tie
payload already carries its labels, so there is no per-partner detail fetch. Companion
ties are dropped (no persona to weave with). Picking a partner reveals only that
partner's qualifying types, still within step 2 (`renderRelationshipTrackStep2`), and the
submitted `target_id` is a `RelationshipType` catalogue id, NOT a row on the tie. The
tier minimum is deliberately not checked client-side — the server refuses with the
sentence the player should read. The payload adds `target_persona_id` (the face the tie
is with, the tie payload's own `target_persona`, #5403) for this kind only:
`ThreadSerializer._resolve_partner_face` requires it
server-side.

### `components/glimpse/GlimpseFlow.tsx` + `glimpseTypes.ts` (#2427; CG mount replaced #3675 fix round 1; one answer for each part #5292)

**`AXIS_STEPS`** (exported; `GlimpseAxes` and the Gift stage's side panel reuse it) is the
parts in the order they are asked, each a `GlimpseAxisStep` `{axis, label, multi, givesCard,
lostInBlackout}`. Every `multi` is false (#5292): every part takes one answer, the sensory
chips included. `givesCard` is true for Trigger, The Reflection, Tone and Consequence;
`lostInBlackout` for The Reflection and Tone. It copies `GLIMPSE_AXIS_CONFIG` and
`GLIMPSE_AXIS_ORDER` in `world.magic.constants`; change both together.

**One rule for a click, `axisSelection.ts` (#5193).** `nextAxisSelection(axisTags,
selectedTagIds, clickedTagId, multi)` returns a part's picks after a click, and both
mounts call it (`GlimpseFlow` here, `GlimpseAxes` in character creation): a click on a
picked tag lets it go, a part that takes one answer swaps, a part that takes several
adds, and a tag whose `stands_alone` is true replaces every other pick of its part. No
part takes several today, so only the first two branches run; the rest is the kept way
back. Never write a second copy of this rule in a component.

### `components/PathIntentCard.tsx` (#954)

Card rendered on `MagicProgressionPage` that shows the character's current Path and lets
them declare which next-stage path they intend to pursue. Consumes `useNextPathOptions(characterId)`
and `usePathIntent(characterId)`. Framed as **"Your Path"** in all player-facing copy — never
"Audere Majora" (keep the transition name out of the UI). When `options` is empty the card
renders a "nothing to choose yet" sentinel (`data-testid="path-options-empty"`); when no
current path exists, the card renders nothing.

### The rite of settling and the open chance to atone (#4733, #5123, #5124)

Words live in
`riteText.ts`. Tests that mock `@/magic/queries` wholesale must add `useSettlingRite`,
`useReflectionOptions`, `usePendingDriftConversionOffers` and `usePerformSettlingRite`
(`SpellbookTab.test.tsx` does).

## Integration Points

- **NOT here:** Soul Tether _formation_ (acceptance) goes through
  `POST /api/magic/rituals/perform/` via `usePerformRitual` in the rituals module.

## Shared Hooks Outside This Module

**`useDamageTypes` lives in `frontend/src/conditions/queries.ts`.**
Consolidated there from an inline query that previously lived in `TechniqueBuilderPage`. Both
the alteration author form and the technique builder import it from that path. Do not inline
a new damage-type query here.

## Common Gotchas

**`tier_caps` is a `SerializerMethodField` — use `getTierCaps()`, not the raw field.**
The generated schema types `tier_caps` as an untyped dict (`Record<string, unknown>`). Always
call `getTierCaps(pending)` from `frontend/src/magic/types.ts` to get a properly typed
`AlterationTierCaps` object.

**The resolve endpoint accepts two mutually-exclusive payload shapes.**
`AlterationResolvePayload` is a union: `{ library_template_id: number }` for a library pick,
or `AlterationScratchPayload` for scratch authoring. The generated
`AlterationResolutionRequest` marks default-valued magnitude fields as required, so it cannot
express the library-pick shape; do not use it for this endpoint.

**The library endpoint returns a bare array, not a paginated object.**
`GET /api/magic/pending-alterations/{id}/library/` has `pagination_class=None` on that
action. `useAlterationLibrary(id).data` is `AlterationLibraryEntry[]`, not a paginated
wrapper. The `@extend_schema` decorator on the backend makes the generated schema reflect
this accurately.

**`SoulTetherDetail` is now generated (#920), re-exported — do not hand-roll it.**
`SoulTetherDetailView.get` carries `@extend_schema(responses={200: SoulTetherDetailSerializer})`,
so `components['schemas']['SoulTetherDetail']` exists. Same pattern for every soul-tether /
Audere respond + detail endpoint: annotate the view (or `@extend_schema_field` a method field),
run `just gen-api-types`, and re-export — never re-introduce a hand-rolled mirror that can drift.

**`soul_tether_role` is a string, not a union.**
The `SoulTetherRole` TextChoices (`ABYSSAL` / `CELESTIAL`) are not exposed in the generated
schema. Use string comparison rather than importing a local enum.

**Dissolve returns `void`.**
`POST /api/magic/soul-tether/dissolve/` returns HTTP 200 with no body. The `api.dissolveSoulTether`
function returns `Promise<void>`. The mutation hook `useDissolveSoulTether` has no `data`.

**`units_committed=0` is a decline.**
`useRespondToStageAdvance` accepts 0 as a valid input — it signals decline (not an error). The
returned result will have `declined: true`. A Sineating plea is declined through
`useDeclineSineating`, not with zero units.

**`CharacterResonance[]` (not paginated).**
The `GET /api/magic/character-resonances/` response is a bare array, not a paginated object.
`useCharacterResonances().data` is `CharacterResonance[]`, not `PaginatedList`.

**Path param is `relationship_id`, not a soul-tether id.**
`useSoulTetherDetail(relationshipId)` takes a `CharacterRelationship` PK. Either the Sinner's
or the Sineater's directional row PK is accepted by the backend.

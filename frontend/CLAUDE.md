# Frontend Development Guidelines

This file provides guidance for Claude Code when working with the React frontend.

**This is the game.** The frontend is not a companion to a text-based MUD - it is the primary and intended way players experience Arx. Every feature should be designed as a first-class web experience: interactive UI components, visual feedback, rich layouts. Think modern web RPG, not terminal emulator with a coat of paint.

## React Frontend Architecture

Modern React application with TypeScript, Vite, and Tailwind CSS powering the Arx game experience.

### Core Stack

- **React 18** with functional components and hooks
- **TypeScript** for type safety
- **Vite** for development and builds
- **Redux Toolkit** for global state
- **React Query** for server state
- **Tailwind CSS** + **Radix UI** for styling

### Key Patterns

- **Functional components only** with TypeScript interfaces
- **React Query** for server state, **Redux** for global client state only
- **Fonts are named in `src/fonts.ts` and nowhere else** (#5711). A component uses `font-serif`,
  `font-sans` or `font-mono`; a stylesheet uses `theme('fontFamily.serif')`; code that draws
  text on a canvas or in an SVG imports the stack. `font-mono` is for typed commands, codes and
  raw output. A column of numbers takes `tabular-nums` in the font around it
- **Custom hooks** for WebSocket management and game logic
- **Error boundaries** for graceful error handling. Two: the root one in `main.tsx` sits
  ABOVE `BrowserRouter`, the route-level one in `App.tsx` inside it. A fallback rendered
  by the root boundary may consume nothing mounted below it (no `useNavigate`, no app
  context); "Go home" there is `window.location.assign('/')` (#4195). `throwOnError: true` on
  a query reaches one of them only while its page has nothing to show (`queryClient.ts`). The
  header, banners and notices stand outside the routes and never throw: a query that both they
  and a page use asks `useInAPage()` (`lib/pageReads.ts`). The account query is the one
  exception, and throws only while there is no account to show
- **A screen that shows a check uses the components in `frontend/src/checks/`** (`CheckCard`
  before the roll, `CheckLine` and `CheckWheel` after it, `CheckModifiers` for the roller's own
  list). It knows a roll is the viewer's own by its `roller_persona_id`
  (`useViewerPersonaIds` and `isOwnRoll`), never by a character sheet id. It writes no difficulty
  text, modifier list or wheel of its own (#5373, ADR-5373-A). Those components take their colours from the theme tokens (`bg-card`, `border-border`,
  `text-muted-foreground`) and give every status colour a `dark:` variant, so a button placed inside
  a card reads in the light theme too; a fixed dark surface makes it unreadable there.

### Copy

- **Never explain what the screen already shows** (#4193). No caption saying who may see a
  thing ("Only you", "visible to everyone": privacy is a tone shift or a word in the
  label), no paragraph under a heading saying what the page is, no help sentence beside a
  control, no empty state that teaches ("No X yet. Do Y to get one." is "No X yet."). What
  stays: destructive-action confirmations, errors, account security, the public onboarding
  pages, bare costs and limits, and voice lines ApostateCD wrote. The
  `overexplaining-copy` hook (`tools/lint_overexplaining_copy.py`) catches the phrases a
  regex can name; the `overexplaining-copy-reviewer` agent reads a diff for the shape.
- **A name on screen is what a player expects to see, not what the model calls it** (#5017,
  owner ruling 2026-11-08: "Names should be what a player/user expects, not what would be the
  definition of the model for an agent"). Agents write copy with the code open, so the code's
  words leak onto the page: a link named for where it goes ("On the map"), a button named for
  the mutation (a "Name" button under a "name" label, reading Name, blank, Name), an empty box
  labelled with the FK ("holder"), an action named for the operation ("Add someone new"). Ask
  what a player calls the thing and what every other site does here: a globe icon; the bare
  field with "Name" as its placeholder, saving on Enter or blur; "Undefined ruler"; "Add
  family member". Glossary and model terms (holder, rung, node, kinsperson, org, tier,
  domain) are right in code and wrong on the page, staff pages included. A universal icon
  beats a verb phrase; a self-evident field gets no label and no button.

### Build & Code Splitting

- **Never use file path patterns in `manualChunks` for app code** — only split `node_modules` into vendor chunks. App code splitting creates circular chunk dependencies that work in Vite dev mode but crash in production (`Cannot access 'x' before initialization`). For feature-based splitting, use `React.lazy(() => import('./SomePage'))` at the route level instead
- **After any Vite config change, test the production build end-to-end** — run `pnpm build`, then verify the app loads on the Django/TwistedWeb server (port 4001). Vite dev mode (port 3000) resolves ESM imports differently and will not catch circular chunk dependencies or static file serving issues
- **`pnpm build` succeeding does not mean the app works** — the build only checks that code compiles. Module evaluation order, CORS on static files, and asset path rewriting are only testable against the production server
- **The build is made for `/` and served by Django from `/static/dist/`.** `FrontendAppView` rewrites the root paths in `index.html`; a URL a script builds at runtime (a lazy page's own stylesheet, an imported image) or a `url()` in a stylesheet never passes through that rewrite. `experimental.renderBuiltUrl` in `vite.config.ts` therefore makes every such URL relative to the file that holds it, and `scripts/check-built-urls.mjs` (run by `postbuild`) fails the build if one starts at the site root. Without it the family page, the first lazy page with a stylesheet of its own, asked for `/assets/FamilyPage-<hash>.css`, got the app shell, and showed "Unable to preload CSS" in production (Caddy sends `nosniff`; without that header the page loads unstyled instead). `vite preview` serves the build at `/`, so the mocked Playwright specs cannot see this class of fault; the live-server specs can (`e2e/family-seats.spec.ts`)
- **pnpm `overrides` live in `pnpm-workspace.yaml`, not `package.json`** — under pnpm v11+ the `package.json` `pnpm.overrides`/`onlyBuiltDependencies` fields are ignored. `package.json` must NOT have a `pnpm` block at all: pnpm 12 (the version `mise.toml` pins) refuses every `pnpm run` and `exec` with `ERR_PNPM_VERIFY_DEPS_BEFORE_RUN` while one exists. `frontend/pnpm-workspace.yaml` is the only home. Edit it, and confirm `git diff --stat pnpm-lock.yaml` is non-empty before running build/tests — otherwise the override silently had no effect

### Development

```bash
pnpm dev          # Start development server with Django API proxy
pnpm build        # Build production assets to src/web/static/dist/
pnpm test         # Run Vitest unit tests
pnpm test:e2e     # Run Playwright smoke tests against the production build
```

### Unit tests fail on React warnings

`src/test/setup.ts` fails any test during which React, Radix or react-redux logs a
development warning (#4677): an update outside `act()`, a dialog with no `Description`, a
duplicate key, invalid DOM nesting, a selector that returns a new object on every call. Fix
the cause: a test waits for what its update shows (`findBy*`, `waitFor`) or dispatches inside
`act()`; a dialog with no description spreads `NO_DESCRIPTION` from `components/ui/dialog.tsx`
on its content (one whose description is optional, or rendered by only some of its child steps,
spreads it only when absent); a selector's fallback
is a module-level constant, never an inline `[]` or `{}`. When an agent runs vitest, add
`--reporter=default`: vitest 5's agent reporter hides console output from passing tests.

### E2E Smoke Tests

Playwright tests in `e2e/` verify the production build actually loads and works. They run against Vite's preview server, which serves the same built bundle as Django but at `/`, where Django serves it at `/static/dist/` (see "Build & Code Splitting"). Run `pnpm build` first, then `pnpm test:e2e:fixtures` for every fixture-backed spec (what CI's `frontend-e2e` job runs; the live-server specs are listed in `e2e/live-specs.txt` and `e2e/manual-specs.txt`, see `docs/testing/README.md` "Where the browser specs run"). These catch issues that only appear in production builds — circular chunk dependencies, broken module loading, asset serving failures. Run these after any Vite config change or dependency update.

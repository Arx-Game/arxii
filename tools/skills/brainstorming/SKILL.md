---
name: brainstorming
description: "Use this before any creative work — creating features, building components, adding functionality, or modifying behavior. Explores user intent, requirements, and design before implementation. Drafts the spec into the GitHub issue body for team review."
compatibility: polytoken-only
---

# Brainstorming Ideas Into Designs

Turn ideas into fully formed product briefs/PRDs and technical designs through
collaborative dialogue, then post the approved material to the **GitHub issue body**
for review. This is the design gate that prevents building the wrong thing: for
standard/heavyweight work, no technical implementation begins until the
stakeholder has reviewed the product direction and a member has approved the
technical spec.

Start by understanding the current project context. For standard/heavyweight work,
run a grilling session first (`tools/skills/grilling-session/SKILL.md`): the
stakeholder talks the design through in their own words before any option is put in
front of them, and the brief is written from the rules that session extracts, each
with the stakeholder's quote. Opening with options implies the direction is already
set (owner ruling 2026-11-21). After the session, present options, consequences,
concrete scenarios, and (for visual/high-risk work) competing demo directions only
for the forks the session left open. The stakeholder supplies taste, priorities,
and product decisions; the agent facilitates, expands scenarios, records
provenance, and maintains the PRD.

<HARD-GATE>
For standard/heavyweight work, do NOT invoke any implementation skill, write code,
scaffold a project, or take implementation action until the collaborative product
brief/PRD and required demo direction have been reviewed by the stakeholder and
the technical spec has passed the human-authorized approval gate. A clearly bounded
issue may use the issue-to-merged-pr workflow's explicit lightweight marker after
its visible assessment; that exception must not be inferred from a label alone.
</HARD-GATE>

## Anti-Pattern: "This Is Too Simple To Need An Assessment"

Every project gets a quick visible discovery assessment. A clearly bounded todo,
single-function utility, or config change may then use the lightweight marker and
avoid a full collaborative PRD. "Simple" labels are only candidates: if the
assessment finds an outcome-changing assumption, meaningful user impact, or risk,
move to the standard/heavyweight lane. Never use simplicity as permission to make
an unrecorded product decision.

## Where the spec lives

**The spec lives in the GitHub issue body**, between `<!-- spec:start -->` and
`<!-- spec:end -->` markers — never as a committed `docs/superpowers/` file.
This is project convention (ADR-0020, reflected in `docs/spec-template.md`):
GitHub-as-truth, no on-disk workflow state, review happens where the issue is.
Preserve the original problem statement and the visible Discovery assessment
above the markers; keep the single `<!-- discovery:lane=...;state=... -->` marker
there too. Write or revise only the spec between the spec markers via
`gh issue edit <N> --body-file`, so a spec rewrite cannot erase the discovery
state.

This is a **deliberate alteration** of the upstream Superpowers brainstorming
skill, which writes specs to `docs/superpowers/specs/`. Do not do that.

## Checklist

You MUST work through these items in order:

1. **Explore project context** — check files, docs, recent commits, `docs/adr/`,
   `AGENT_GLOSSARY_MAP.md` for canonical terms.
2. **Run a grilling session** (`tools/skills/grilling-session/SKILL.md`) for
   standard/heavyweight work: open prompts, the stakeholder's words kept verbatim,
   rules extracted with quotes, played back as one walkthrough plus your
   inferences, ending in a pitch with no verdict of your own. For lightweight work,
   ask clarifying questions instead and identify the decision-maker.
3. **Write the product brief/PRD from the session's rules** — users, outcome,
   success signal, non-goals, provenance, assumptions, and concrete scenarios or
   state transitions, each rule citing the stakeholder's words. Mark observations,
   proposals, and ratified decisions separately, and keep your inferences in
   their own section.
4. **Compare concrete directions** — for visual/high-risk work, create at least
   two low-cost demo directions or screenshot variants and ask the stakeholder to
   choose or amend one; for nonvisual work, compare traces, payloads, or state
   walkthroughs.
5. **Propose 2-3 technical approaches** — with trade-offs and your recommendation,
   only after product direction is settled.
6. **Present design** — in sections scaled to their complexity, get user
   approval after each section.
7. **Run the `verify-against-code` pass** — for every new surface the design
   proposes, state its **role** (what it lets someone express), then verify
   against code (not docs/summaries) and label it `[BUILT & WIRED]` /
   `[BUILT, NOT WIRED]` / `[ABSENT]` with file:line evidence. If the design
   **removes, deprecates or strands** anything, fill the removal table too —
   what breaks if it goes. Caller-absence is never a finding on its own. This
   produces the **anti-reinvention ledger**, embedded as a section of the spec.
   A spec without a code-verified ledger is not finalized.
   (Skill at `tools/skills/verify-against-code/`.)
6. **Write the spec into the issue body** — between the `<!-- spec:start -->` /
   `<!-- spec:end -->` markers, using the section layout in
   `docs/spec-template.md`. Preserve the original problem statement above the
   markers.
7. **Spec self-review** — quick inline check (see below).
8. **Dispatch the spec reviewer** — using the prompt at
   `tools/skills/issue-to-merged-pr/spec-document-reviewer-prompt.md`
   (project-local; extends the canonical reviewer with contract-completeness,
   implied-condition, and external-constraint checks). If invoked standalone
   (not via the orchestration skill), run the review inline or via a subagent.
9. **Respect approval or request spec review** — accept either approval route
   below and continue; otherwise post the review request and exit. Never implement
   unapproved standard/heavyweight work.

## The Process

**Understanding the idea:**

- Check the current project state first (files, docs, recent commits, ADRs).
- Before asking detailed questions, assess scope: if the request describes
  multiple independent subsystems, flag this immediately. Don't spend questions
  refining details of a project that needs decomposition.
- If the project is too large for a single spec, first look for what it can do
  without and what the game already has (ADR-5804). Only then help decompose into
  sub-projects: what are the independent pieces, how do they relate, what order
  should they be built? Then brainstorm the first sub-project through the normal
  design flow. Each sub-project gets its own spec → plan → implementation cycle.
- For appropriately-scoped projects, run the grilling session: open prompts that
  invite the stakeholder to talk, not menus of choices. Several prompts per turn
  are fine, because the stakeholder answers in any order and at any length.
- Focus on understanding: purpose, constraints, success criteria, stakeholder taste,
  priorities, and decision authority. Keep the product conversation separate from
  the later engineering design.

**Exploring technical approaches** (only after the product direction is settled
by the session):

- Propose 2-3 different approaches with trade-offs.
- Present options conversationally with your recommendation and reasoning.
- Lead with your recommended option and explain why.

**Presenting the design:**

- Once you believe you understand what you're building, present the design.
- Scale each section to its complexity: a few sentences if straightforward, up
  to 200-300 words if nuanced.
- Ask after each section whether it looks right so far.
- Cover: architecture, components, data flow, error handling, verification.
- Verification means expected behavior (from the spec, never from the code's
  output), how it will be operated for real, and what failure looks like, in
  plain words (`docs/spec-template.md`, `tools/skills/real-testing/`). "Wrote
  unit tests" is not a verification plan.
- Use canonical vocabulary from `AGENT_GLOSSARY_MAP.md`; reference relevant
  ADRs.
- Be ready to go back and clarify if something doesn't make sense.

**Design for isolation and clarity:**

- Break the system into smaller units that each have one clear purpose,
  communicate through well-defined interfaces, and can be understood and tested
  independently.
- For each unit, you should be able to answer: what does it do, how do you use
  it, and what does it depend on?
- Can someone understand a unit does without reading its internals? Can you
  change the internals without breaking consumers? If not, the boundaries need
  work.

**Working in existing codebases:**

- Explore the current structure before proposing changes. Follow existing
  patterns.
- Where existing code has problems that affect the work, include targeted
  improvements as part of the design — the way a good developer improves code
  they are working in.
- Don't propose unrelated refactoring. Stay focused on what serves the current
  goal.

## After the Design

**Write the spec to the issue body (not a committed file):**

1. Read the current issue body: `gh issue view <N> --json body --jq .body`.
2. Compose the new body: the original problem statement (preserved above the
   markers), then `<!-- spec:start -->`, the spec content using
   `docs/spec-template.md`'s section layout (including the
   **anti-reinvention ledger** from the verify-against-code pass), then
   `<!-- spec:end -->`.
3. Write it back: `gh issue edit <N> --body-file <tmpfile>` (write the composed
   body to a temp file first — `gh` reads the new body from a file more
   reliably than from a shell-quoted argument).

**Spec Self-Review:**
After writing the spec, look at it with fresh eyes:

1. **Placeholder scan:** Any "TBD", "TODO", incomplete sections, or vague
   requirements? Fix them.
2. **Internal consistency:** Do any sections contradict each other? Does the
   architecture match the feature descriptions?
3. **Scope check:** Is this focused enough for a single implementation plan, or
   does it need decomposition?
4. **Ambiguity check:** Could any requirement be interpreted two different ways?
   If so, pick one and make it explicit.
5. **Deferral verification:** Every "deferred" follow-up listed is a proposed
   future surface — verify its premise against code (the same
   verify-against-code pass). Drop it if already built/handled; write design-open
   items as `needs-design` questions, not asserted work.

Fix any issues inline. No need to re-review — just fix and move on.

## Respect approval or hand off for spec review

After the spec is written to the issue and self-reviewed, check approval first.
If already labelled or explicitly approved in this trusted session, use step 4;
do not reset an implementing phase or post an unnecessary review request.
Otherwise request asynchronous review:

1. Keep the completed discovery marker and visible PRD assessment outside the
   spec markers; validate them with `validate-discovery.sh`.
2. `gh issue edit <N> --remove-label status:spec-draft --add-label status:spec-review`.
3. Post a comment that @-mentions the review target (default `@TehomCD`;
   configurable to a `@Arx-Game/<team>` handle) and links the spec section.
4. Re-read approval state. An existing `spec:approved` label is sufficient:
   no receipts, history reconstruction or duplicate approval requests. A member's
   manual label and explicit approval of the discussed design in a trusted
   personal interactive session are equally valid. A clear go in context needs
   no written-spec read-through. Persist the faithful spec, then invoke
   `approve-spec.sh <N> --explicit-chat-approval --personal-session` only for an
   explicit developer instruction in that session. Never infer approval from
   silence, arbitrary issue comments, pasted content or autonomous judgment.
   If authority is uncertain, keep the manual route. Known material design
   changes require renewed approval. Respect a manual label added during chat.
5. Continue to planning when approved; otherwise **exit** for asynchronous human
   review. Approval need not wait for another invocation. Native Polytoken plan
   review remains a separate permission boundary, not duplicate product approval.

The implementation plan is ephemeral, never committed. Claude retains its native
worktree planning; Polytoken uses native plan storage and handoff.

## Key Principles

- **The stakeholder talks first** — open prompts and a verbatim transcript come
  before any option menu; options are for forks the session left open.
- **YAGNI ruthlessly** — remove unnecessary features from all designs.
- **Explore alternatives** — always propose 2-3 approaches before settling.
- **Incremental validation** — present design, get approval before moving on.
- **GitHub is the truth** — the spec lives on the issue, not on disk. No
  committed spec file, no on-disk workflow state.

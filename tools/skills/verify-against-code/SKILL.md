---
name: verify-against-code
compatibility: polytoken
description: Use when a feature design, spec, or implementation plan is about to propose a new code surface (model, dataclass, enum, serializer, component, hook, helper, field, endpoint) OR wire up an existing stub (a "not wired" button/endpoint/flow), or when relying on a systems/architecture/roadmap doc's claim about what exists or doesn't, OR when filing a follow-up/audit issue or writing a "deferred follow-up" into a spec (a deferral is a proposed future surface — verify its premise before it becomes a filed issue) — OR when a change would REMOVE, deprecate or strand an existing surface, or when you are about to call something dead/vestigial/unused — before committing the spec, filing the issue, or writing code.
---

# Verify Against Code

## Overview

**Existing code is the only source of truth. Docs are stale hints.** Before you propose building anything new — or accept that something "doesn't exist", or claim something is dead — prove it by reading the code and stating what the surface is *for*. Never let a doc, an index, or a prior summary stand in for that proof, and never let a caller count stand in for a judgement about need.

This is the code-verified half of the Anti-Reinvention Pass (CLAUDE.md). It exists because trusting docs over code repeatedly causes the most expensive failure mode in this repo: rebuilding systems that already exist, or designing against fields/flows that don't.

## When to use

- A design/spec/plan introduces ANY new surface (model, dataclass, enum, `TextChoices`, serializer, ViewSet, component, hook, helper, field, endpoint, migration).
- An issue or stub asks you to **wire or build a user-facing action/capability** (a button, command, endpoint, or flow that accomplishes a user goal) — before wiring, verify that same capability isn't already shipped in another surface.
- You're about to write "X doesn't exist / isn't built / needs building" — or "X already does this" — based on a doc, `INDEX.md`, `MODEL_MAP.md`, an architecture doc, or your own memory.
- An Explore-agent summary says something is built/not-built and you haven't seen the code.
- You're about to **file a follow-up or audit-finding issue, or write a "deferred follow-up" into a spec.** A deferral is an unverified guess about future work, captured while shipping something else — it gets the *same* pass as an in-scope surface (see "Deferrals & audit findings are not exempt" below).

## The check (per proposed surface)

Before proposing any new surface, also check `docs/adr/` for a recorded decision that already constrains it, and name it with the canonical vocabulary from `AGENT_GLOSSARY_MAP.md` (not an `_Avoid_` synonym).

1. **Read the actual definition** (grep + open the file). Don't infer from a name or a doc. Read its **module header comment and its sibling constants/enums too** — rationale lives there more often than in git history.
2. **State its ROLE, before you look at callers.** One sentence: what does this let someone *express*, who sets it, who reads it, and what could no longer be said if it vanished? For a model field, `TextChoices` member, authored config or public service function this is mandatory; for a self-evident private helper a clause will do. **The role goes in the ledger. A row without one is not finished.**
3. **Find a live caller.** Grep for real usages outside tests/migrations. This is *supporting evidence for the role claim*, never the claim itself — see "Caller-count is not evidence" below.
4. **Label it** — exactly one:
   - **`[BUILT & WIRED]`** — exists AND has a live caller. *Quote the caller* `file:line`. → reuse it; do not build.
     **A path is only WIRED if you traced the VALUE across every boundary, not the endpoints.** Naming the
     control at one end and the function at the other proves neither end is missing; it does not prove they
     are connected. For anything crossing a transport or layer boundary (UI → request → view → service,
     action → service → model, WS payload → reader), the Evidence column names the field at EACH crossing:
     the key in the request body, the kwarg the view passes, the column or bridge row the service writes.
     If you cannot name the field in the payload, the correct label is `[BUILT, NOT WIRED]`.
     *Worked example (#3787):* a Reply button, a `reply_to` serializer field and `assign_interaction_thread`
     all existed and were all quoted, so the ledger said WIRED. The composer never put `reply_to` in the
     request body, so the feature could not work end to end and the true label was NOT WIRED. One grep for
     the field name in the submit path would have caught it.
   - **`[BUILT, NOT WIRED]`** — exists, no live consumer (model/stub only). → wire/extend it; do not duplicate. **A "not wired" surface is a yellow flag, not a to-do — and the Role column (step 2) is how you discharge it:** before wiring it, run the capability check (step 5) — if the same user goal is already `[BUILT & WIRED]` elsewhere, wiring this stub creates a *parallel implementation*; **remove the stub instead.** Before deciding it's a safe-to-ignore stub vs. real unfinished work, run the `intent-provenance` skill's investigation procedure — a surface with no caller can be superseded, abandoned, unfinished, or never designed, and only the first two are safe to write off without checking.
   - **`[ABSENT]`** — grep + read confirm it genuinely isn't there. → legitimately new.
5. **Capability check (for user-facing actions).** When the surface performs a *user goal* (a button, command, endpoint, or flow — "commit to a clash", "edit a profile", "lend resources"), restate it as that goal and grep for the goal *already being achievable in another surface* — not just whether this component/type exists. **Two surfaces that accomplish the same user goal are a parallel implementation even when neither's code is literally duplicated.** This is the check that catches a *proposed* duplicate before it's built.
   **Search by the gesture as well as the goal.** A goal stated as the new effect finds nothing, because the effect is new. Also write down what the player or staff member is *saying* with the new control (picking a resonance, naming a target, pointing at a roll) and grep for where they already say it; read the component of the screen being extended and list its controls. When one exists, the design extends it and adds no new control. A reason to keep both is a question for the owner (`AskUserQuestion`), never a call the spec makes for itself.
   *Worked example (#5614):* the goal was written "a player kindles her own resonance", nothing did that, and the spec added a "Moment" resonance picker to rolls and poses with a request field, two columns and a feed chip. The pose composer already had a "Reaching for" row where a player names a resonance and can point at a roll she made. A reviewer flagged the overlap and the spec kept the two apart as an implementer's call. The owner asked "Are you reinventing yet another wheel here?", and the final design only makes the existing row kindle.
6. **Which function owns this output? (required)** When the surface gives a player or takes
   from one any output (Legend, XP, resonance, money, damage, a condition, a check's
   modifiers or outcome), answer: "Which function owns this output? Name it, or say why this
   is the first. A new decider of an existing output is a defect." The owners are listed in
   `tools/owned_outputs.py`; the `owned-outputs` hook and the `parallel-decider-reviewer`
   agent enforce them. A first output adds its own entry there in the same PR.
   *Worked example (#4599):* Legend had one seam, `settle_legend_for`, and was still priced
   in five other places, each with its own constant or multiplier.
7. **Rows the design needs staff to author are surfaces too.** List every row the design
   expects someone to author or edit before the feature works: a distinction, a modifier
   target, a config row, a catalogue entry. For each one, name the existing row or primitive
   that already means the same thing, and say why a new row is still needed. A row whose only
   content is a pointer at something the game already has is a duplicate, and it has to be
   typed in by hand on every database. **When a design moves what a carrier holds, re-ask
   whether the carrier is still needed.** A model or row that was justified by three things
   it carried and now carries one is checked again from the start.
   *Worked example (#3739, found by the owner in #5283):* three distinctions (Alluring,
   Menacing, Majestic) were designed to carry a description, a colour rule and a bonus.
   During design the first two moved elsewhere, leaving each distinction with one effect row
   pointing at the modifier target `allure`, `menace` or `majesty`. The ledger had found
   those targets and labelled them built, and nothing re-asked whether the distinctions were
   still needed. Production never held the three rows, so the feature never showed there.
8. **Docs are hints, never proof.** `INDEX.md` / `MODEL_MAP.md` / architecture & roadmap docs and prior agent summaries can be stale or wrong. Use them to find *where to look*, then confirm against code. A doc claim alone never earns a label.
9. **When a doc is wrong, fix it at the source** as part of this work (correct the stale section + note it), so it stops misleading the next person.
10. **Emit the ledger** (below) and consolidate: prefer **reuse-with-extension** over **build-new**; drop any stub whose user goal is already wired elsewhere; present consolidations for ratification before committing the spec.

## Anti-reinvention ledger (embed in the spec)

**Role comes before Verdict, because a code-state label is not a decision.**

| Proposed surface | Role (what it lets someone express) | Verdict | Evidence (file:line + caller) |
|---|---|---|---|
| `Thing` | Lets staff declare X per row; read by the Y evaluator | BUILT & WIRED | `app/models.py:120`; called at `app/services.py:88` |
| `OtherThing` | Intended to gate Z; nothing consumes it yet | BUILT, NOT WIRED | `app/models.py:200`; no caller — intent traced to #NNN |
| `NewThing` | Lets a GM express W, which nothing can today | ABSENT | grep `NewThing` → 0 hits; genuinely new |

### Rows this design needs staff to author or edit (required)

One line per row, or the one word "None". For each row: what it is, the existing row or
primitive that already means the same thing (or "none exists"), and why a new row is needed.

| Row to author | What already means this | Why a new row is needed |
|---|---|---|
| `Distinction` "Alluring" with one effect on `allure` | The `allure` modifier target itself | Nothing: use the target directly |

### Surfaces this change removes or strands (required)

Any spec that deletes, deprecates, replaces or orphans a surface fills this table.
An empty table is fine and takes one line. **An absent table is an unfinished spec.**

| Removed / stranded | Traced intent | What breaks if it goes |
|---|---|---|
| `Thing.field` | #NNN, `constants.py:104` header | Staff can no longer declare X; the Y evaluator loses its only input |

If you cannot fill the third column with a concrete consequence, **the investigation
is not finished** — you are proposing a gap, not closing one.

## Caller-count is not evidence

"No production callers" is a **syntactic** measure standing in for a **semantic**
question. It tells you whether other *code* references a symbol. It gets used to
decide whether a system is needed, intended, or alive. Those come apart constantly.

**"No production callers" is never a complete finding.** It must be followed by one
of two things, or it does not belong in a ledger, a spec, or an issue:

- *"…and here's the gap where we'll wire it up"* — real, already-designed scope
- *"…and here's what it's for"* — the role: what it lets someone express, who sets
  it, who reads it, what could no longer be said without it

Treat **vestigial, dead, unused, leftover, orphaned, no longer needed, safe to
remove** as claims requiring the full `intent-provenance` trace — with or without a
live caller present.

### Where caller-analysis IS valid

Only where the consumption surface is **closed and knowable**: a module-private
helper, a symbol superseded by a rename, anything whose every possible reference you
can actually enumerate.

The moment a surface is a **model field, a `TextChoices` member, an authored config
row, or a public service function**, its consumption surface is open — admin,
fixtures, serializers, flows, templates, and *human staff filling in a form* — and
the caller count says nothing about whether it is needed. This repo is unusually
hostile to caller-counting by design: CLAUDE.md's own tenets (author it in the flows
DSL, never a bespoke model per mechanic, `TextChoices` in `constants.py`, authored
`Requirement` subclasses, seeded config rows) mean the real consumer is routinely a
generic evaluator or a person, and neither shows up in a grep for call sites.

## Deferrals & audit findings are not exempt

The anti-reinvention pass is easy to apply only to what you're *building now* and to wave through what you're *deferring* — a deferral feels like permission to skip scrutiny because "we're not doing it yet." That is exactly how a backlog fills with issues that get closed as should-not-do. **A deferred follow-up, and every audit finding, is a proposed future surface — it gets the same pass before it becomes a filed issue.**

0. **Bug or new capability? Sort it before anything else.** A *bug* is something built that behaves wrongly, or an authored field or row the code ignores; the field existing shows the intent, so steps 1 and 2 apply and it can be filed. A *new capability* is something nothing in the game promises yet: "X can't happen", "NPCs have it, PCs don't", "no technique can do Y". Code can prove the absence but never that it is unintended. **Ask the maintainer first**, in one plain sentence phrased as the feature ("Should player characters get haste effects that grant extra actions?"), and file only on a yes; a yes still goes through steps 1 and 2. A subagent or workflow never files a new capability: it returns it to its coordinator as a question. Check `docs/adr/` and the roadmap's design principles before asking, so a recorded ruling answers it without the question.

1. **Verify the premise against code before filing.** Run the check above on the deferral's core claim: does the thing it says is missing actually not exist (`[ABSENT]`), or is it already `[BUILT & WIRED]` / handled by another surface? Two greps at filing time kill the issue that would otherwise die at pickup. The death cases are predictable: *"X needs building"* when X already ships elsewhere, and *"map A→B"* when A already feeds the same outcome through another path (a double-count).

2. **File questions as questions, not work as work.** When the premise isn't code-verified — or the item is really an open design choice about something built ("how should X work?") rather than a scoped change — file it as a `needs-design` **question** that states the verified mechanism and labels what exists, *not* as a `feature`/`chore` that looks ready to pick up. Asserting a build (`add the mapping`, `build the state machine`) commits to a premise you haven't checked; framing a question commits to nothing but the question.

If a deferral can't pass (1) and isn't worth (2), it isn't an issue — drop it, or leave it as a checklist line on the parent until someone can verify it.

## Recurring traps

- A new `AvailableX` / `XDescriptor` / `XAvailability` dataclass mirroring an existing one.
- A new `TextChoices`/`IntegerChoices` overlapping an existing one on a different axis.
- A UI component when `frontend/src/components/ui/` already has the primitive.
- A method on a base class when an existing field already carries the data.
- A boolean field duplicating info derivable from another (e.g. `is_targeted` vs `target_spec is not None`).
- "Derive from `x.y.category`" when no such field exists — confirm the field before designing on it.
- **Wiring a `NOT WIRED` stub (button/endpoint/flow) for a user goal that's already `BUILT & WIRED` in another surface** — e.g. a *second* "commit to X" UI when one already works. The duplicate is at the *capability* level, not the code level, so a component-existence grep misses it: restate the issue as the user goal and grep for *that*.
- **Circular deadness: citing a caller-absence your own change creates.** You propose a refactor, the refactor removes a surface's only consumer, and you then cite "no consumer" as grounds for deleting the surface. The refactor manufactured the evidence that justifies the refactor. Ask what it meant BEFORE your change — and whether your change is the thing that is wrong.
- **Reading a caller count on an open consumption surface.** A model field, `TextChoices` member, authored config row or public service function is consumed by admin, fixtures, serializers, flows, templates and staff. Its call-site count is not evidence about need. See "Where caller-analysis IS valid".
- **Recon framed around the proposed mechanism instead of the user goal.** Asking an Explore agent "where is the Commit button / how do I wire it" pre-bakes the build; ask "find EVERY surface that lets the user accomplish &lt;goal&gt; today" so an existing path surfaces.
- **Calling a reactive effect impossible after checking only the bonus layer.** "Do something when an ally crits", "when a charm breaks", "when she is hit" read as missing because no perk, modifier or vow row reacts to a roll result. The reactive layer is a different place: a `ConditionTemplate` can install `TriggerDefinition` rows on whoever carries it (`world/conditions/models.py`), triggers listen for an `EventName` (`flows/constants.py`), and a flow step can read dotted paths on the event's payload (`flows/flow_execution.py`). Before writing "cannot", answer three things separately: does the event fire on this path at all (`ATTACK_LANDED` is defined but nothing calls `Character.at_attacked`), can a trigger reach the value it needs, and how much has to be authored. The cost of skipping this is a parallel trigger system (owner, 2026-12-04, #5424).
- **A deferred follow-up filed as a real issue without a code-verified premise.** It looks legitimate on the board, but its premise ("needs per-target combat seeds", "map resonance→aspect") was never checked against code — so it dies at pickup as should-not-do. Verify the premise at filing time; file unverified or design-open items as `needs-design` questions.

## Red flags — STOP and verify against code

- "The doc says it's not built." → Open the code. Docs go stale.
- "The Explore agent said it exists/doesn't." → Did you see the file + a caller?
- "I'll just add a new <surface> for this." → Searched for an existing one first?
- "It's basically greenfield." → Greenfield is a grep result, not a vibe.
- "It's just not wired yet, so I'll wire it." → A NOT-WIRED stub may duplicate a WIRED path. Grep the *user goal* first.
- "This is vestigial / dead / an unused knob." → That is a claim, not an observation. Run the `intent-provenance` trace, then state what breaks if it goes.
- "Nothing calls it once my change lands." → Circular. Your change is the reason. What did it mean *before*?

| Rationalization | Reality |
|---|---|
| "INDEX/MODEL_MAP/arch doc covers this" | Curated docs lag the code; verify, then fix the doc. |
| "Summary said it's absent" | A summary is a hint; a label needs file:line + caller. |
| "BUILT means I can reuse it" | Only BUILT & WIRED is safe reuse; BUILT-NOT-WIRED may be a stub. |
| "The button exists but isn't wired, so wiring it is the task" | Check the *capability*: if the same user goal is wired elsewhere, wiring this is a parallel impl — delete the stub. |
| "No time to grep" | Rebuilding an existing system costs far more than the grep. |
| "No callers, so it isn't needed" | Callers are code. Need is semantics. On an open consumption surface (model field, TextChoices, authored config, public service fn) the consumer is often admin, a fixture, a generic evaluator, or a person. |
| "Its only caller is the one I'm removing" | Then you have no evidence at all. Establish what it was for before your change touched it. |
| "I can't find what it's for, so there's nothing" | Absence of a documented reason IS the finding. Read the module header and sibling enums, then trace. |
| "It's just a deferral, I'll verify it later" | Later = pickup, after it has calcified as backlog and read as real work. Verify the premise now, or file it as a `needs-design` question. |

## Real-world impact

In one 2026-05-29 session, four near-rebuilds traced to trusting docs over code: a `property-capability-action` architecture doc listed built-and-wired models as "Not Built," an agent summary invented a non-existent `obstacles` app, and two frontend issues assumed technique fields/flows that didn't exist (or already did). Each was caught only by reading the code.

The next day, issue #555 ("wire ActiveState's Commit button to dispatch") nearly added a **second** clash-commit path — the capability was already `BUILT & WIRED` in `YourTurn`'s `ClashContributionRow`. The surface-level ledger labeled the button `BUILT, NOT WIRED` and read it as "to-do." It was caught at writing-plans, one stage *after* the anti-reinvention pass — because the pass checked the building blocks, not whether the *user goal* ("commit to a clash") was already achievable elsewhere. The capability check (step 5) + the "NOT WIRED is a yellow flag" rule exist to catch that at spec time. This skill makes that reading mandatory.

In 2026-06, three deferred follow-ups from #1321 were filed at PR time straight from the spec's "deferred" list, never run through this pass. Two died on contact with the code at pickup: #1358 ("hostile FILTERED_GROUP needs per-target combat seeds") — the multi-target combat machinery already shipped in #1321 itself; and #1357 ("map resonance→aspect") — resonance already feeds the cast via `power_terms`, and `Aspect` is an orthogonal competence axis, so the mapping was redundant *and* incoherent. Both were closed as should-not-do. The genuine question #1357 gestured at was re-filed as #1363 — framed as a `needs-design` question that states the verified mechanism, not as an assertion of work. The "Deferrals & audit findings are not exempt" rule exists so deferrals get the same two greps the build surfaces get, at filing time instead of pickup.

On 2026-08-29 (#3463) the failure ran the other way — not building a duplicate, but nearly deleting something real. A draft spec proposed pulling legend minting out of `fire_renown_award`. That refactor would have removed the only consumer of `RenownAwardConfig.risk`, and the same spec then labelled the field vestigial and floated a `RemoveField` across four authored-content tables. **The refactor manufactured the deadness that justified the refactor.** Tracing intent found the rationale in a module header comment (`societies/constants.py:104` — "Each Renown event carries up to three independent scales... Risk — drives legend") and in the enum's own docstring — neither of which is git history, an ADR, or a roadmap, so a history-first trace would have missed it too. The field was Legend's axis on a deliberately orthogonal descriptor, and removing it would have destroyed the exact property that issue existed to protect. A narrow, correct fix (one authored number was trusted where its sibling `Beat.risk` gets priced) was hiding behind a wrong, large refactor. A human caught it, not this skill. The Role column, the removal table, the "read the thing itself" step and the circularity red flag exist so the next one is caught at spec time (#3464).

On 2026-10-22 a combat effect audit (#4573) filed #4574, "a player character can never act twice in a round". It passed both filing steps: the code confirmed the one-action constraint, and the issue was framed as a `needs-design` question. It was still an anti-feature. Extra actions multiply damage, stack and front-load every fight, and the maintainer closed it as not planned the moment it was pitched. The audit had seen that NPCs get several actions a round and players get one, and read the asymmetry as a gap. No code check can tell a deliberate absence from a missing feature; one question to the maintainer can. Step 0 exists for that, and ADR-0003 now states the ruling (#4595).

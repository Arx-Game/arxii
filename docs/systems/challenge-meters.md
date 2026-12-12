# Challenge meters

Staff edit a draft in Django admin under Meter definitions. Start with a copy of a
preset (the **Copy to a new draft** action). The page holds the range, the timing
and a short label for each end of the meter. Each rule is a row in the Draft rules
table on that page: a role, a condition, a signed change, a clock and a position.
Open a rule with its Change link to edit its ordered effects. An effect names a
registered operation or picks a saved flow. An empty role allows any caller already
authorized for that action. The game still checks consent, visibility and who can roll.

Everything is a column or a row. Nothing is stored as JSON: a formula is a text
column, a rule list is rows ordered by position, the effects of a rule are rows
ordered by position, and the preview numbers are rows.

## Try a change

Copy the grip preset. Find the contest rule for ESCAPING. Give it a delta of
`-amount * 2`. Under Preview choose the event `contest`, the value 5 and the role
`ESCAPING`, and add the facts below as Preview facts. Save and continue editing.

| Fact | Value |
| --- | --- |
| amount | 2 |
| floor_value | 0 |
| ceiling | 10 |
| stage | 0 |
| last | 1 |

The draft reaches 1. A second preview starting at 3 reaches the lower end and
lists release. Preview never executes effects. Choose **Publish selected drafts**
from the definition list. Bind the preset key to the condition template. Existing
holds keep the revision they started with. To undo a publication, select a single
revision in Meter revisions and restore it for new starts. A revision page lists
the rules it published. A published key cannot be renamed.

## What a rule can read

- A formula can read numeric facts supplied by the action, including value,
  before, low, high and start. The result adds raw, delta and overshoot.
  Arithmetic, comparisons, boolean operators, min, max, abs, floor, ceil and
  round are available. Attribute access and arbitrary function calls are rejected.
- The matching role wins over a generic match. Higher priority wins within a role.
  Equal matches are an error. A rule with no matching event declines the attempt.
- Use cross with a threshold and up or down for inclusive crossings. Above and
  below use strict comparisons. Once prevents a second firing after recovery.
  Lower and upper fire on arrival. A reset can start the next stage inside
  the range. Close ends the current contest.
- Use a registered domain effect or a saved flow for a synchronous flow.
  Publication copies the flow and its steps into a frozen flow named after
  the revision, and the published effect points at the copy. Flows receive
  owner, actor, value and payload. A suspended or cancelled required flow aborts the transaction.
- Seconds, rounds and poses require the matching clock input from the caller.
  Automatic changes require an owner tick. For example a timed rampart can lose
  one integrity every two rounds with a tick delta of -1 and tick_rounds of 2.
  Expiry takes precedence. A standoff press can adjust difficulty from base,
  level and value before the roll.

## Ownership and deployment

The data path is intent → owner lock → pinned rules → native value → effects.
MeterState pins a revision by owner and slot. MeterFiredRule records each
once-only rule that state has used. MeterReceipt holds replay tokens, actor clocks,
the value before and after, and MeterReceiptRule rows name the rules the input
applied in order. The native field remains the value.
A linked LOCK reads condition severity. A WARD reads its rampart. A standalone
clash keeps its own progress. A PersuasionContest carries its opening request
and a StandoffGroup keeps the winning outcome until terms are selected.

### Tables

| Table | Holds |
| --- | --- |
| MeterDefinition | The draft: key, family, label, range and timing formulas, preview event, value and role |
| MeterDraftRule, MeterDraftEffect | The draft's rules by position, and each rule's effects by position (operation or live flow) |
| MeterPreviewFact | A named number the preview supplies |
| MeterRevision | The same columns as the draft, frozen at publication |
| MeterRevisionRule, MeterRevisionEffect | The published rules and effects; a flow effect points at the frozen copy |
| MeterState, MeterFiredRule | One meter on one owner and slot, and the once-only rules it has used |
| MeterReceipt, MeterReceiptRule | One accepted input and the rules it applied |

Repeat reads cost no queries. A revision reads its rule rows once and keeps the
result, because a published revision never changes. The definition catalog is read
once through `cached_all()`, and an owner remembers its meter state, or that it has
none, until `advance` creates or restarts the state or fails and rolls back. A first
read on an owner costs one query, for its state row.

Run the normal config prerequisites to load the 13 initial definitions. The
fixture in world/mechanics/meters/initial_5495.json is for initial provisioning.
Setup leaves existing drafts and publications alone. The schema migration adds
nullable links and new rows without rewriting production templates, bands or
awards. Existing unlinked clashes keep their old ownership. Before rollout,
check active holds against their sources and targets. Do not guess which
condition owns an ambiguous historical lock. Preserve a backup before reversing
the schema because reversal removes the new tables and their revision history.

# Challenge meters

Staff edit a draft in Django admin under Meter definitions. Start with a copy of a
preset. Set the range and give players a short label for each end. Each action rule
specifies a role, a condition, a signed change, a clock and an ordered list of effects.
An empty role allows any caller already authorized for that action. The game still
checks consent, visibility and who can roll.

## Try a change

Copy the grip preset. Find the contest rule for ESCAPING. Give it a delta of
`-amount * 2`. Save and continue editing with these preview inputs.

```json
{"event":"contest","value":5,"role":"ESCAPING","facts":{"amount":2,"floor_value":0,"ceiling":10,"stage":0,"last":1}}
```

The draft reaches 1. A second preview starting at 3 reaches the lower end and
lists release. Preview never executes effects. Choose **Publish selected drafts**
from the definition list. Bind the preset key to the condition template. Existing
holds keep the revision they started with. To undo a publication, select a single
revision in Meter revisions and restore it for new starts.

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
- Use a registered domain effect or `flow:Name` for a synchronous flow.
  Publication snapshots the flow steps. Flows receive owner, actor, value and
  payload. A suspended or cancelled required flow aborts the transaction.
- Seconds, rounds and poses require the matching clock input from the caller.
  Automatic changes require an owner tick. For example a timed rampart can lose
  one integrity every two rounds with a tick delta of -1 and tick_rounds of 2.
  Expiry takes precedence. A standoff press can adjust difficulty from base,
  level and value before the roll.

## Ownership and deployment

The data path is intent → owner lock → pinned rules → native value → effects.
MeterState pins a revision by owner and slot. MeterReceipt holds replay tokens,
actor clocks and the applied rule positions. The native field remains the value.
A linked LOCK reads condition severity. A WARD reads its rampart. A standalone
clash keeps its own progress. A PersuasionContest carries its opening request
and a StandoffGroup keeps the winning outcome until terms are selected.

Run the normal config prerequisites to load the 13 initial definitions. The
fixture in world/mechanics/meters/initial_5495.json is for initial provisioning.
Setup leaves existing drafts and publications alone. The schema migration adds
nullable links and new rows without rewriting production templates, bands or
awards. Existing unlinked clashes keep their old ownership. Before rollout,
check active holds against their sources and targets. Do not guess which
condition owns an ambiguous historical lock. Preserve a backup before reversing
the schema because reversal removes the new tables and their revision history.

# Projects: delayed multi-tick endeavors

A `Project` is a long-running effort that characters contribute to and that resolves later. Its
`kind` (`ProjectKind`) selects the per-kind details model and the handler that applies the
result. Code: `src/world/projects/`. The system that owns a kind holds its details model and
handler, and registers the handler at app-ready.

## Opening one

Every running project is created by `open_project`, then the caller creates the kind's details
row. Its docstring says why a hand-made row can be neither funded nor finished, and names the
one exception.

## Resolution

`scan_active_projects` is the cron tick.

- `SINGLE_THRESHOLD`: ready when the target is met or the time limit passes. It resolves in the
  same tick, "Success" if funded and "Failure" if not.
- `TIERED_PERIOD` (kinds in `TIERED_PERIOD_KINDS`): graded only at the time limit, by the kind's
  resolver (`register_tiered_resolver`).
- A kind with no handler or resolver stays `RESOLVING`.

Registration options:

- `register_kind_handler(..., success_only=True)`: the handler never runs for a failure.
- `register_instant_completion_kind`: the project resolves as soon as a contribution funds it
  (ransom, propaganda, item refinement).
- `register_expiry_only_kind`: meeting the target does not resolve it; only its own closing act
  or the time limit does (pledge).

## Contributing

`add_contribution` records a `Contribution` (`ContributionKind`: AP, money, item, check or
mission). AP and mission amounts add to progress one for one, money adds one per 100 coppers and
an item adds one. A check contribution uses a staff-authored `ContributionMethod` for the
project's kind (`check_type`, `ap_cost`, `progress_on_success`), and
`contribute_check_to_project` adds its progress at once on a success.

A contributor may attach how they helped (`set_contribution_story`), with a privacy setting on
each row. Telnet: `project` (`project/donate`, `project/check`, `project/story`,
`project/launch`). Web: `DonateToProjectAction`, `CheckContributeAction`,
`StoryContributeAction`.

Each contribution also counts toward the `projects.total_contributed` stat. A kind may pay the
contributor resonance (`ProjectKindResonanceAward`); see [magic.md](magic.md), "Resonance Gain
Surfaces".

## Propaganda campaigns (#1621)

The money-to-prestige kind. `launch_propaganda_campaign` (`world/societies/propaganda.py`,
action `launch_propaganda_campaign`, telnet `project/launch <scale>=<name>`) copies an authored
`PropagandaCampaignTier` onto the project's `PropagandaDetails`. A funded campaign fires the
sponsor's renown award once. One that runs out of time unfunded awards and refunds nothing.

# ADR-4599: One owner prices every Legend award as danger times held worth times stage

Legend used to have twelve writers and one gate: a High risk floor. Nothing below High paid anything, and everything at or above it paid a flat amount no matter how big the thing wagered was. **Every Legend award now goes through one seam, `world.societies.legend_settlement.settle_legend_for`, which prices a `LegendClaim` as danger x worth x stage x fight size.** The maintainer's rule, from #4599: a deed is worth the danger the character was really in, multiplied by what was held, and paid when the tale ends.

- **Danger** is the participant's own effective risk (ADR-0077), priced at `RiskCalibration.legend_award` with `RISK_LEGEND_AWARDS` as the fallback. The High floor is gone ("any real chance of death qualifies"), and the curve is steep instead ("scaled downward pretty rapidly for low risk"). None pays nothing.
- **Worth** is the sum over held stakes of scope size x severity size x held share. A stake that was lost adds nothing. A source with no stakes counts as 100%. A stake has a `scope` (Personal to World) never wider than its story's reach or its GM's `GMLevelCap.max_impact_tier`.
- **Stage** is when it is paid: a beat pays a small share scaled by the size of its fight, the story end pays the bulk once per table, a mission pays at its end, and an Audere crossing pays once. A boss at the party's level pays a separate notable-foe deed to everyone in the clash.
- **Every size is one percent in the `LegendSize` table**, a row staff can edit. The defaults in code are placeholders. No call site holds an amount.

The authored numbers that used to be the payout (`RenownAwardConfig.risk`, a mission line's amount, a `LEGEND_AWARD` effect's `legend_base_value` where the effect itself prices the deed, a standoff tier's `legend_value`) are now ceilings: a deed never pays more than the author wrote, and never a flat amount nobody was in danger for. The owned-outputs registry (`tools/owned_outputs.py`) is the mechanical check that no new Legend writer appears outside the seam.

A GM may declare danger after the fact when marking a beat (`BeatCompletion.danger_declared_after`), capped by their `max_beat_risk`. A contract locks at the higher of the beat's risk and the worst danger on its failure cascade. Spreading a tale is unchanged.

We rejected keeping the floor and adding scope on top (it still pays nothing for a very real danger below High), pricing at the party's average (ADR-0249's per-person pricing stands), and a per-deed authored amount (the flat amount is what let a lockpick mint a deed).

> Status: accepted · Source: issue #4599, maintainer rulings in the issue's grilling session; verify against `src/world/societies/legend_settlement.py` (`settle_legend_for`, `price_participant`), `src/world/societies/constants.py` (`LEGEND_SIZE_DEFAULTS`) and `src/world/stories/services/legend_settlement.py`. Amends ADR-0249 (the curve replaces the floor); supersedes ADR-0252 (honors are capped at double the deed's original value, not at what its event paid).

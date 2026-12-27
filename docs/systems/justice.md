# Justice — local law, crime taxonomy, persona pursuit heat (#1765, pipeline + sentence enforcement #1826/#2378)

**Heat** is *how actively local forces hunt a specific persona in a specific place* —
distinct from `SocietyReputation` (how a group regards you). Laws are per-area data;
knowledge propagation is the accrual engine; jurisdiction scopes everything to the
enforcing society's dominion. ADR-0080 records the jurisdiction decision.

## Models (`world/justice/models.py`, all SharedMemoryModel)

- **`CrimeKind`** — the normalized crime vocabulary (`slug`, `name`, `description`).
  Data rows (seeded via `world/seeds/justice.py`; 2 PLACEHOLDER rows). **CONTENT
  RULE (user-ratified): no sexual crimes of any nature, ever** — see the model
  docstring.
- **`AreaLaw`** — `(area FK, crime_kind FK, heat_weight, exempts, punishment)`.
  One area's posture toward one crime kind; unique per pair. `exempts=True` =
  explicitly legal here despite an ancestor's ban. `heat_weight` doubles as "how
  hard the local authority pursues it" (feudal local paramountcy — the winning
  local row IS the posture). `punishment` is admin-editable flavor (PLACEHOLDER).
- **`DeedCrimeTag`** — `(deed FK → societies.LegendEntry, crime_kind FK)`. Marks a
  legend deed as an instance of a crime. Lives in justice so `societies` stays
  dependency-free (FK specific→general).
- **`PersonaHeat`** — `(persona FK → scenes.Persona, area FK, society FK, value)`.
  One warrant: accumulated pursuit heat for a persona in an area under an enforcing
  society (captured at mint time, so the warrant survives later dominance changes).
  **Deliberately no established-or-primary guard** — TEMPORARY masks soak heat
  (burning the mask sheds pursuit; the cost is a mask holds no reputation/renown).
- **`HeatSource`** — allegation provenance per heat row (`deed` nullable, `amount`).
  Never verifies actorship: a false accusation is a divergence between allegation
  and truth, not a stored flag.
- **`AccusationCrimeClaim`** — `(secret OneToOne → secrets.Secret, crime_kind FK,
  real_deed nullable → societies.LegendEntry)`. The bridge that makes a
  player-authored ACCUSATION secret (frame-jobs, #1825) bite the *justice* system,
  not only reputation. The tier is emergent from the deed: `real_deed` null = a
  **wild L2** (a named crime with nothing underneath → fragile, easily refuted);
  `real_deed` set = an **L3 frame** (a crime that genuinely happened, pinned on
  someone who didn't do it → robust, because refuting it means proving innocence,
  not disproving the crime). Lives justice-side (FK into `secrets.Secret`) so
  `secrets` stays dependency-free (ADR-0010).
- **`CharacterCrimeNote`** (#4846) — `(sheet FK → CharacterSheet, crime_kind FK → CrimeKind
  (PROTECT), note, created_at)`. The crime a character is said to have committed, for a GM to
  pick up or never. First writer: character creation's finalize, when Jailbird's card asked the
  player to name it at Final Touches (`FinalTouchesPrompt.CRIME`). A note and nothing more: no
  `PersonaHeat`, no `DeedCrimeTag`, no Legend row. Admin-registered (`CharacterCrimeNoteAdmin`),
  on no serializer and no API. An FK rather than a one-to-one so a GM can add a second note by
  hand later. Lives here beside `CrimeKind` so `character_sheets` stays free of justice.

## Services (`world/justice/services.py`)

- `law_for(area, crime_kind)` — most-specific-wins up the parent chain (mirrors the
  `locations.effective_value` cascade); `exempts` short-circuits to None. Walks
  `parent` FKs directly (identity-map cheap), **not** the `AreaClosure` matview, so
  it behaves identically on the SQLite test tier.
- `enforcing_society_for(area)` — nearest `Area.dominant_society` walking up.
- `accrue_heat(*, persona, crime_kind, area, deed=None, scale=1)` — the one mint
  path. Judges the law at the knowledge/allegation location; enforcing society =
  nearest dominant society of the *winning law's* area; mints only when the
  location itself lies in that society's dominion (no extradition). Sanctuary (a
  guild-dominated building inside a hot city) and cross-border immunity are the
  same mismatch.
- `accrue_for_deed_knowledge(*, deed, room, new_knower_count)` — the knowledge-seam
  writer; scaled by new knowers. Falloff is **emergent from knowledge locality** —
  no distance math by design (ADR-0080).
- `heat_for(persona, room, *, include_sources=False) -> HeatReading` — the one read
  seam: sums the persona's rows on the room's ancestor chain whose society matches
  the room's own nearest dominant society.
- `associate_heat(*, from_persona, to_persona)` — the outing/identification seam
  (copies warrants; the mask keeps its own). Callers: the mission-report
  association chance today; the #1334 secrets-outing writer later.
- `report_witnessed_crime(*, persona, crime_kind, room) -> PersonaHeat | None`: the
  shared report core (#2987): `accrue_heat` at `area_for_room(room)` then a
  `bump_society_reputation` sting by the winning law's weight. Both live report
  paths delegate here: `missions.integrations.crime_watch.flag_crime` and the
  `world.justice.reaction_kinds` WITNESS handler's "report" choice, so a
  scene-witnessed deed and a mission-reported deed are judged identically.
- `tag_deed_crimes(deed, crime_kinds)` — idempotent tagging.
- `heat_decay_tick()` — daily cron (`justice.heat_decay` in `game_clock/tasks.py`),
  decays toward zero and deletes cold rows. Magnitudes PLACEHOLDER. The decay is one UPDATE,
  so the tick then copies each new value onto the heat rows already in memory; before #5557
  those rows kept their old value and the next crime saved it back.
- `heat_value_for(persona, area)` and `ExileDecree.active_for(persona, area)` read the
  persona's `cached_heat_rows` and `cached_exile_decrees` (#5557), which a `PersonaHeat` or
  `ExileDecree` save, delete or `update_with_reason` clears.
- **Accusation heat bridge (#1825):**
  - `record_accusation_crime(*, secret, crime_kind, real_deed=None)` — attaches (or
    updates, idempotent per secret) the alleged crime to an ACCUSATION secret.
  - `accrue_accusation_heat(*, secret, area, scale=1)` — reads the claim and defers
    to `accrue_heat`, landing heat on `secret.subject_face` (the face the accusation
    names, #5403, never the person under a mask) where `area`'s law criminalizes the
    alleged kind. Returns None if there's no claim or nothing is criminal there.
  - `file_criminal_accusation(*, accuser_persona, subject_persona, content, crime_kind,
    level=WHISPERS, real_deed=None, area=None, scale=1)` — the one-move composition:
    `secrets.mint_accusation` + `record_accusation_crime` + (when `area` given)
    `accrue_accusation_heat`. Lives justice-side because it depends on both systems
    (justice → secrets is the allowed direction, ADR-0010), keeping `secrets`
    unaware of justice.

## Writers (accrual)

1. **Deed knowledge** — `societies.knowledge_services.grant_deed_knowledge(room=…)`
   calls `accrue_for_deed_knowledge` when word of a crime-tagged deed lands
   somewhere (scene witnesses at deed birth, tellings via spread).
2. **Mission report** — `missions.integrations.crime_watch.flag_crime` (the live
   CRIME_WATCH sink): `MissionDeedRewardLine.ref` = CrimeKind slug → heat against
   the deed-time persona (`MissionInstance.accepted_as_persona` when the actor's,
   else active persona) at the report room + a `bump_society_reputation` sting.
   `ReportStyle.MOSTLY_ACCURATE` runs a dodge check (PROVISIONAL Persuasion) to
   skip both; reporting a masked run barefaced risks the association check.
3. **Bystander report (#2987)**: the WITNESS reaction-window kind
   (`world.justice.reaction_kinds.WITNESS_KIND`, registered `public=False` so
   reports stay anonymous). A PC present at a scene-witnessed public deed may
   choose "report", which resolves immediately (inside the reaction's own
   transaction, not at scene close): one `report_witnessed_crime` call per
   `DeedCrimeTag` on the deed, against the deed-time actor persona, at the
   scene's location (falling back to the actor's own current room). "Intervene"
   and "ignore" carry no mechanical effect: justice stays NPC-driven.

   The window itself is opened from the deed-creation seam, not from a
   separate call site: `societies.services.create_solo_deed` and
   `create_legend_event` both accept an `interaction` keyword and, right
   after the #1464 reach fork runs, call `open_witness_window` when all three
   hold: the caller passed an `interaction`, the deed's room is publicly
   listed, and the deed carries at least one `DeedCrimeTag`. This check is
   independent of the reach fork's own scandal/containment judgment; an
   untagged or non-crime deed simply never opens a window.

   Today only combat-aftermath deeds can reach the window in production.
   `ResolutionContext.interaction` (`world.checks.types`) carries the
   interaction through to `_legend_award`, and only
   `world.combat.services._apply_aftermath_rules` sets it: the encounter's
   OUTCOME interaction already exists and `context.participants` is already
   populated by the time its consequence pool fires. The generic scene-action
   pipeline is a named gap, not wired: `world.scenes.action_services`
   `_resolve_action_against_persona` builds its `ResolutionContext` (see the
   `GAP (#2987)` comment there) before its own result interaction exists, and never
   populates `participants` at all, so a `LEGEND_AWARD` effect cannot fire
   from a scene action today regardless of the interaction question.
   The authored half of the seam is `ConsequenceEffect.crime_kinds` (M2M to
   `CrimeKind`, read by `LEGEND_AWARD` only; tagged in the Consequence admin's
   effect inline; dropped from the content export because `CrimeKind` rows are
   seeder-owned pks): `_legend_award` passes the effect's kinds through
   `create_legend_event`, so the minted deed is born crime-tagged
   (`tag_deed_crimes`, evidence and all). A combat-aftermath `LEGEND_AWARD`
   effect a staff member tags is therefore a live producer of a public,
   crime-tagged, interaction-anchored deed with no further wiring;
   `integration_tests.pipeline.test_reaction_journey_e2e` runs that chain
   unmocked from the effect to the bystander's report. Known limit: one window
   per interaction, targeting the first tagged deed; a shared event with several
   tagged participants exposes only the first to a report, so a group-crime
   producer needs a target per deed before it ships (none exists today).

**Criminality is declared at deed birth** (user-ratified): mission runs tag every
legend entry minted at renown emission with the run's CRIME_WATCH kinds
(`renown_emission._tag_criminal_entries` — the crime belongs to the run, so each
participant soaks their own heat as word of their part spreads), and scene-born
deeds accept `crime_kinds=` on `create_solo_deed` / `create_legend_event`.

## Lifecycle: lie low, bribe, pardon, wanted (`world/justice/lifecycle.py`, #1826)

- **Lie low** (`LieLowState`, declared, never automatic): heat in that area decays at
  `LIE_LOW_DECAY_MULT` times the daily rate, and the member's organizations take a malus on
  `CRIME_KICKUP` collection there. Any interaction or fresh heat in the area ends it.
- **Bribe** (`attempt_bribe`): a coin sink priced by current heat and a check. The outcome band
  sets how much heat clears, and a botch mints a `bribery` crime.
- **Pardon** (`pardon_persona`): the magistrate office or an organization leader of the enforcing
  society. It clears the heat, lifts standing consequences (below) and writes a `PardonGrant`,
  which the `tidings` feed shows.
- **Wanted** (`wanted_rows_for_area`): at or above `WANTED_VALUE_FLOOR` a warrant is public: tier,
  presented name, society and crime kinds, never numbers. `GET /api/justice/wanted/` also carries
  the area's `held` captives awaiting trial (so others can help) and `viewer_can_pardon`. The room
  hub payload exposes `area_id`, and the web `WantedBoard` renders from it.

The player endpoints are `POST /api/justice/lie-low/`, `bribe/` and `pardon/`.

## Surfaces (self-only below the wanted tiers — leak table on #1765)

- Room desc line (`actions.definitions.examine_extras.gather_examine_extras`, the
  `LookAction` seam — ADR-0213) + `heat` field on the web room-state payload — tier
  only, nothing rendered when SAFE.
- Safe-now relief line on movement (`Character.at_post_move`) when dropping from
  ≥ HEAT_IS_ON to SAFE.
- `sheet/crime` telnet section + web **Crime** tab (own sheet only) over
  `GET /api/justice/heat/?character_sheet=<sheet>` (`PersonaHeatViewSet` — the sheet
  the page is about, guarded by `PlaysCatalogSheet`, scoped via `active_persona_for_sheet`, tiers only).
  `PersonaHeatSerializer` also exposes `society` (id) so the web Reputation tab
  can join heat against its own org/society standing rows client-side (#1446).
- `CharacterCrimeNote` (#4846) has no player surface at all: staff and GMs read it in the
  admin, and the character sheet payload never carries it (leak table of #4813).

## Constants

`HeatTier` ladder (SAFE / TENSE / DANGEROUS / HEAT_IS_ON / EXTREME_HEAT — names user-ratified), `HEAT_TIER_FLOORS`, `tier_for_value`, `DEFAULT_HEAT_WEIGHT`,
`HEAT_DECAY_PER_DAY` — all magnitudes PLACEHOLDER for the tuning pass.

## Accusation counter-play (#1825 — the full loop)

One `SecretLevel`-shaped dial: cost to mint ↔ harm ↔ difficulty to disprove ↔ framer's
exposure risk. Everything below is player-piloted — the justice *enforcement* side stays
NPC/automated by design tenet (#2378).

- **Crime evidence** (`models.CrimeEvidence`, `evidence.py`): a crime-tagged deed with a
  located scene leaves physical evidence there (one per deed, generated inside
  `tag_deed_crimes`). `gather_evidence` (Skulduggery check) mints a real `ItemInstance`
  (hand-offs/theft ride the item system; **holding evidence is a lead** —
  `StartInvestigationAction` accepts it); `dispose_evidence` destroys it and dampens the
  deed's future deed-knowledge heat to `DISPOSED_EVIDENCE_HEAT_FACTOR`% (all rows DISPOSED).
  States: AT_SCENE → GATHERED → TAMPERING → OFF_GRID → PRODUCED (or DISPOSED).
  Gathering, disposing and examining roll `evidence_difficulty`: Normal at the level of the
  roller's scene (1 with no scene), plus the row's `quality` as extra points (default 0, #5405).
- **Frame jobs** (`frame_jobs.py`, `models.FrameJobDetails`): an L3 frame only ever grows
  from a real crime's gathered evidence, doctored in a **Workshop of Iniquity**
  (`RoomFeatureKind`, strategy WORKSHOP_OF_INIQUITY) via a FRAME_JOB `Project` advanced
  with the seeded "Doctor the Evidence" Forge Evidence method. `start_frame_job` (takes
  `subject_persona`, stored on `FrameJobDetails.subject_persona`, #5403) guards: held GATHERED
  evidence, crime kind ∈ deed's tags, the patsy is not one of the framer's faces, the patsy's
  face is not the culprit's face (`same_face_for`: the same persona, or one the framer has
  discovered is the same person; another face of the culprit's character is a frame),
  `accusation_permitted`. `resolve_frame_job` (registered at app-ready) RE-CHECKS consent,
  files via `file_criminal_accusation` (heat lands at the crime's area), stores
  `tamper_quality` (the project's progress), sends the evidence OFF_GRID, and plants the
  counter-clue at the level nearest the tamper quality. Failure hands the evidence back.
- **Nullification** (`nullification.py`, `models.AccusationNullification`): the RESEARCH
  investigation's payoff (fired from `world.clues.research` for ACCUSATION targets).
  Full compensating reputation reversal (`secrets.reverse_secret_exposure`), gossip heat
  zeroed, the claim retracted (`AccusationCrimeClaim.retracted_at` — no further accrual;
  existing heat decays), and the falseness minted as an ACTION_ANCHORED **authorship
  secret about the framer** (granted to no one) with its own counter-clue, in three hubs at
  most across every area the rumor reached, the hottest area first (#5710) — the
  author-unmask trail, at the framer's level plus one for each grade of the charge above the
  first (#5405).
- **Denounce** (`denounce.py`, `models.DenounceRecord`): the consent-gated backfire.
  A holder of the authorship secret exposes it at a hub (`expose_secret` + heat on the
  `false-accusation` CrimeKind scaled by the original accusation's level). The
  Tom/Bob/Fred rule: *defending the accused* (secrets' `refute_accusation`) is open to
  all; *turning it on the author* requires the framer's own All Antagonism consent (#5412; it read Hostile before).
- **Case file** (`case_file.py`): filed frame evidence sits OFF_GRID.
  `produce_case_evidence` (gated by `has_local_authority` — PLACEHOLDER: active org
  membership under the room's enforcing society; the real gate is #2378) re-materializes
  it; `examine_evidence` rolls Scrutinize Evidence, and a forgery adds `tamper_quality` on
  top of the difficulty — beating the
  forger's work grants the counter-clue directly. Piloted characters only.

Actions: `gather_evidence`, `dispose_evidence`, `start_frame_job`,
`produce_case_evidence`, `examine_evidence` (+ secrets-side `smear_accusation`,
`refute_accusation`, `denounce_framer`, and `start_investigation` in
actions/definitions/investigation). Telnet: the `evidence` namespace, `frame`,
`accuse/refute`, `accuse/denounce`, `gossip smear`, `search start`.

## Pipeline (`world/justice/pipeline.py`, #1826/#2378)

Guard pressure to trial: `maybe_guard_encounter` rolls the trigger ladder
(NPC_TRANSACTION/PUBLIC_INTERACTION/ROOM_ARRIVAL, each gated behind its own tier floor)
against active public play only — never offline, never private rooms. It is called from
`dispatch_offer_effect` (NPC transactions), the interaction-recording seam and
`Character.at_post_move` (arrival). The captive's own case and the stand-trial control are on the
web Crime tab (`CrimeTab`, `GET /api/justice/my-case/`). An active
`ExileDecree` on the persona/area is always pressure-eligible regardless of current
heat (a breach never waits for heat to climb back up). `resolve_guard_encounter` runs
the evasion check (`_resolve_evasion_level`): escape clean / seen (+heat,
`EVASION_ESCAPE_HEAT_BUMP`) / captured; a still-pinned exile decree forces a
near-auto-botch (`EVASION_BOTCH_LEVEL`) — mundane evasion can't beat a pinned warrant —
UNLESS the persona is magically concealed (`sentences.is_magically_concealed`, seam
below). Capture opens a `JusticeCase` and brigs the captive (`_take_into_custody` —
routes to the area's Brig room feature via `room_features.brig_services
.find_brig_for_area`/`brig_has_capacity` when one exists with room, else the
instanced-cell default); a captured breach also mints its own `breach-of-exile`
CrimeKind heat (`_mint_breach_heat`, `BREACH_WEIGHT_BONUS`) on top of ordinary
prosecution weight. `failed_outs` on the new case is seeded from the persona's own
history in that area — a count of prior TRIED, non-acquitted cases
(`_prior_conviction_count`) — so escalation (ladder rungs above level 0, breach
past re-exile, both terminal kinds) climbs organically across repeat offenses
rather than resetting to 0 on every fresh capture.

**The trial waits on the captive** (`initiate_trial`) — an argument check by the accused.
The service also rolls one for each of its `helpers`, but nothing fills that list: the trial
request takes no helper, because nothing asks a character whether they will speak (#5690).
Others help beforehand, with evidence (`submit_exculpatory`: a character submits once in a
case, real or manufactured, whatever face they wear, and a player's other characters submit
nothing for the one who is accused, though the accused may; real evidence carries a fixed
weight; a manufactured submission is worth what the submitter's "Forge Evidence" check comes to,
#5728; a threshold releases outright; a manufactured
submission later exposed backfires on the SUBMITTER, never the accused). A FULL
verdict's sentence (`_apply_sentence`) scales with prosecution weight through
`_default_kind_and_amount`'s bands (FINE → HUMILIATION → EXILE/BRIG_TERM → terminal),
then `_ladder_kind_and_amount` lets the society's `SentenceLadderRung` override the
kind — except the lethal wall (ADR-0023): a rung can never produce
EXECUTION/BANISHMENT unless the terminal conditions independently hold (max weight AND
an exhausted case, `failed_outs >= EXECUTION_MIN_FAILED_OUTS`), and even then
`sentences.terminal_kind_for` downgrades EXECUTION to BANISHMENT for a PC who hasn't
opted into lethal consequences (ADR-0233 amends ADR-0023's scope note for this fork).
Evidence and the trial lock the case's row and then read its status (`_lock_open_case`), so
evidence that comes while the trial is heard is refused.
`initiate_trial` hands the resolved case to `sentences.schedule_sentence` and fires
`notifications.notify_verdict_safely`.

## Sentence enforcement (`world/justice/sentences.py`, #2378)

`schedule_sentence` routes a just-TRIED case's `sentence_kind` to its enforcement
path: FINE/HUMILIATION release outright (`apply_humiliation` — a deed-prestige hit,
clamped at zero, persisted onto `JusticeCase.humiliation_prestige_hit`; NO prose
beyond neutral procedural strings — Dan authors the real humiliation copy
personally). **Humiliation is two-layered (#2378 follow-up, ADR-0236, 2026-08-27
design call):** a PERMANENT physical brand (`mint_humiliation_brand` — a
documented no-op seam; the brand itself is scar substrate, TehomCD's domain, wired
here when the scar system exposes a minting API) atop a TEMPORARY reputational
layer that fades at `HUMILIATION_TERM_DAYS` — the prestige hit (restored by
`sentence_sweep_tick`'s restore leg, below) plus a persona-scoped examine/profile
explanation, `active_humiliation_mark`, surfaced as `PersonaSerializer
.humiliation_mark` (`world/scenes/serializers.py`) with neutral copy
(`constants.HUMILIATION_MARK_EXPLANATION` — never what the humiliation was, same
rule as `apply_humiliation`). BRIG_TERM holds until `JusticeCase.sentence_ends_at`
with a best-effort brig-visitation advert (`notifications.notify_brig_visitation`, OOC
to the accused's active friends — skipped entirely when the accused's persona is a
fake name, an identity-bridge guard: the advert names the persona, and sending it to
friends of the persona's tenure would bridge mask→character identity OOC); every
`end_captivity` call (the shared release used across FINE/HUMILIATION/EXILE/
CONFISCATION and the FULL-verdict path) is best-effort against a captivity that
already resolved on its own — a jailbreak or rescue before the sentence lands raises
`CaptivityError`, caught alongside the pre-existing not-found/invalid-status guards
rather than 500ing mid-enforcement; EXECUTION/BANISHMENT hold through the rescue window
(`JusticeCase.terminal_due_at = now + RESCUE_WINDOW_DAYS`); EXILE calls `apply_exile`
(mints an `ExileDecree`, pins heat via `pin_heat_for_decree`, ends captivity, ejects to
`Area.exile_destination` via `eject` — a null-safe no-op for a bodiless persona or an
area with no destination configured); CONFISCATION calls `apply_confiscation` (seizes
the accused's whole carried inventory into the area's Brig room via
`room_features.brig_services.find_brig_for_area`, recoverable not destroyed; falls
back to a double-rate fine, `_collect_fine_double`, when there's no Brig or no body).

`sentence_sweep_tick` is the daily cron body (`justice.sentence_sweep` in
`game_clock/tasks.py`): `_sweep_brig_releases` frees every HELD captivity whose
BRIG_TERM has matured; `_sweep_humiliation_restores` (#2378 follow-up) restores the
exact stored `humiliation_prestige_hit` for every TRIED HUMILIATION case whose
`resolved_at` has aged past `HUMILIATION_TERM_DAYS`, then zeroes the field
(idempotent — a restored or never-debited case never matches again). This reads
like the automatic-gain shape ADR-0081 forbids, but isn't one: it reverses a loss
`apply_humiliation` itself inflicted automatically, closing a debt the system
created against itself (ADR-0236). `_sweep_terminals` carries out (or voids) every
terminal sentence whose rescue window has closed — a rescue or an escape (captivity
no longer HELD by sweep time) voids it (`notify_verdict_safely(reason=VOIDED)`,
never the CARRIED_OUT copy); otherwise `_carry_out_execution` re-judges the lethal
wall
(`terminal_kind_for`) before carrying it out — a sentence_kind of EXECUTION judged
up to `RESCUE_WINDOW_DAYS` earlier may no longer clear the wall by carry-out time
(e.g. an NPC persona's sheet gets claimed by a player without lethal-consequences
opt-in during the window); when it no longer clears, `sentence_kind` is updated to
BANISHMENT and saved, and carry-out delegates to `_carry_out_banishment` so the
record stays truthful about what actually happened. `_carry_out_execution` itself
releases the captivity slot BEFORE killing the character — ordering matters,
`resolve_captivity` unconditionally flips lifecycle back to ALIVE as part of freeing
the cell. The kill goes through `world.vitals.services.mark_executed`, which routes
through `_mark_dead` (the single death writer), so an executed character dies like any
other: the vitals row reads DEAD with `died_at`, the sheet's `lifecycle_state` is set
DEAD, the condolence is delivered, the estate settlement window opens and the kinsperson
is flagged deceased. Execution never writes `lifecycle_state` directly. `_carry_out_banishment` mints a permanent
`ExileDecree`, pins heat, ejects — mirrors `apply_exile`'s captivity-then-eject
ordering for the same reason.

A pardon (`lifecycle.pardon_persona`) never waits on this sweep. It voids a scheduled
terminal directly at grant time — clears `terminal_due_at`, releases a HELD captive,
and fires the VOIDED notice itself, so the sweep never sees that case again — and
releases any open AWAITING_TRIAL case outright via `pipeline._release(case,
CaseStatus.RELEASED_PARDON)`, so a pardoned captive never stands trial on the erased
warrant. `_sweep_terminals`'s own `CaseStatus.RELEASED_PARDON` check stays as a
belt-and-braces double-void guard; in practice an AWAITING_TRIAL-origin case never
carries a terminal `sentence_kind`, so the branch doesn't fire, but the status is now
a real, written value rather than an orphaned enum member.

`active_public_marks(area)` derives the public record on read (no stored, expiring
row) from three live sources: still-term-limited humiliations
(`HUMILIATION_TERM_DAYS`), active `ExileDecree` rows (permanent when `ends_at` is
null), and pending terminal countdowns (`terminal_due_at` in the future, not yet
carried out) — surfaced on the wanted board (`GET /api/justice/wanted/`'s `records`
field, `PublicMarkSerializer`) and `GET /api/justice/my-case/`'s sentence/countdown
fields (`MyCaseSerializer`) for the captive's own case. `active_humiliation_mark
(persona)` is its persona-scoped sibling (#2378 follow-up) — the same
term-limited-by-arithmetic humiliation lookup, but keyed on one persona rather than
one area, for the examine/profile surface (`PersonaSerializer.humiliation_mark`)
rather than an area's wanted board. The verdict itself also fires a `tidings`
VERDICT feed item (`tidings.services._verdict_items` — neutral procedural headline
naming only the sentence kind, never humiliation specifics: there is no narrative
data on `JusticeCase` to leak).

**Verdict-notification audience and records permanence, ratified (#2378 follow-up,
ADR-0236):** `notify_verdict`'s existing reachable audience (accused + exculpatory
submitters, direct narrative message) plus the area-scoped public record
(`active_public_marks`, the wanted board, the `tidings` VERDICT item) is the
INTENDED final shape — accusers/victims were never meant to get a direct push
beyond what the area feed already carries (see the accuser-routing-gap note in
`notifications.py`); no code changed for this ruling, only the design-call
confirmation. Public records are permanent IC history — nothing prunes an
`ExileDecree` or a case's trace from the record except an explicit pardon
(`lifecycle.pardon_persona`) or an `AccusationNullification`; already true in code,
now recorded as a deliberate principle rather than an implicit default.

`is_magically_concealed(persona)` is the ratified magic-exception seam (spec #2378
§5): magical concealment (invisibility, shapechange) should bypass the mundane exile
gauntlet absent magical detection. Always returns False today — the magical-detection
taxonomy is TehomCD's substrate. It should ride the existing security-check oracle
(`resolve_security_check(SecurityCheckKind.SNEAK)`, `world.checks.security_services`)
that stealth/guard detection already uses (`world.stealth.services`,
`world.npc_services.guard_services`), coordinating with TehomCD's magical-detection
taxonomy rather than inventing a parallel check — wire it when that taxonomy exists.

### Models (additions, #2378)

- **`ExileDecree`** — one persona's standing banishment from one area under one
  society. `ends_at` null = permanent (a banishment); set = a term (an exile).
  `lifted_at` records an early pardon. `pin_until` is the heat-pin window. `case` is
  SET_NULL so the decree survives a purged case. `ExileDecree.active_for(persona,
  area)` is the one read seam every enforcement caller uses.
- **`SentenceLadderRung`** — `(society, level, sentence_kind, flavor)`, unique per
  `(society, level)`. `level` is matched against `failed_outs - 1`. `flavor` is
  PLACEHOLDER realm text pending the lore pass. Seeded for Umbros/Inferna via
  `seeds.seed_placeholder_sentence_ladders` (skips a society gracefully when absent).
- **`PersonaHeat.pinned_until`** — decay-exempt hold at value through an exile pin
  (`pin_heat_for_decree`).
- **`JusticeCase.sentence_ends_at`/`terminal_due_at`/`terminal_carried_out_at`** —
  brig release / exile term end; rescue-window deadline; when a terminal was actually
  carried out.
- **`JusticeCase.humiliation_prestige_hit`** (#2378 follow-up) — the exact deed-prestige
  amount `apply_humiliation` debited; read back and re-credited by
  `sentence_sweep_tick`'s restore leg, then zeroed (idempotence guard).
- **`Area.exile_destination`** (`world/areas/models.py`) — the RoomProfile the
  banished are ejected to (outside the walls); null = no physical move.

## Deferred (verified against code, updated #2378 follow-up)

Still open from before this slice: #1334 secrets-outing writer (calls
`associate_heat`); allied-society warrant sharing; NPC false-accusers (a content loop
over this machinery) — future content issue. Newly deferred by the sentence-enforcement
slice itself (all #2378): **arena/trial-by-combat mechanics** — `ARENA_TRIAL` rungs are
seeded but INERT (substituted for `BRIG_TERM` at consult time) pending TehomCD's combat
substrate; **magical-detection wiring** for `is_magically_concealed` (TehomCD, seam
above); **the humiliation brand itself** — `mint_humiliation_brand` is a documented
no-op seam pending TehomCD's scar-minting API (#2378 follow-up, ADR-0236); **realm
sentencing-ladder content, execution-method prose, and the lines players read in the
sentencing paths above** (lore/Apostate pass: `HUMILIATION_MARK_EXPLANATION` and the
sentence, verdict and imprisonment notices in `world/justice/notifications.py`); **humiliation prose
specifically** stays Apostate-authored only — the mechanics hooks (`apply_humiliation`,
`HUMILIATION_MARK_EXPLANATION`) are neutral by design and never narrative.

## Authored law postures (Apostate, 2026-07-03 — transcribe to AreaLaw when the grid lands)

The kind vocabulary is seeded; law rows await authored `Area` rows. Ratified
postures: **the victim decides the kind at the tagging seam** (assault is a
crime *upon the gentle*; caste transgression is Luxen's khati-touch line; joy
is contraband only for those low enough to prosecute); **weak crowns, strong
local control** — author the interesting rows at duchy/barony level, thin
kingdom defaults. Heat: the abyssal statutes VERY hot wherever they are law;
murder hot everywhere; most else low and target-dependent. Realm sketches:
Luxen outlaws all abyssal practice (capital), sacrilege, and nearly every
pleasure for the lower castes; Umbros/Ariwn/Inferna/Aythirmok outlaw
demon-summoning and unbonded great works, and require puissant-or-greater
abyssal mages to announce themselves with their soul-tether on entry
(failure-to-announce); sacrilege elsewhere is a *local* law only where a
domain is sworn to its god (much of Inferna holds Envala as patron).

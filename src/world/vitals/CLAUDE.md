# Vitals System — Survivability Pipeline

Character mortality, health tracking, and the acute-peril dying state. System-agnostic — called by
combat, poison, spells, exhaustion, and any other damage source.

**Source:** `src/world/vitals/`
**Models:** `CharacterVitals`, `VitalsConsequenceConfig`, `Wound`

---

## Key Files

### `models.py`
- **`CharacterVitals`** (SharedMemoryModel, OneToOne on `CharacterSheet`): mortality marker
  (`life_state`: `ALIVE` / `DEAD`) + health (`health`, `max_health`, `base_max_health` — null means
  derive from level/stamina/role). `died_at` timestamp set on death. Consciousness and dying are
  conditions, not fields. #2287 adds `died_in_scene` (FK `scenes.Scene`, the active scene at the
  body's location when `_mark_dead` fired — bounds the ghost emit window and death-kudos
  eligibility; null for offscreen deaths) and `retired_at` (set by `retire_character`; the final
  puppet lock — see "Death off-ramp" below).
- **`VitalsConsequenceConfig`** (singleton pk=1): tunable difficulty scaling (`knockout_base_difficulty_level`,
  `death_base_difficulty_level`, `wound_base_difficulty_level` + per-percent scalars; each base
  column, and the wake one below, counts levels above the scene's level, #5405) and the global
  `knockout_pool`, `default_wound_pool`, `default_death_pool`, and `physical_damage_type` (the
  type untyped damage is, read by `conditions.services.resolved_damage_type`, #4742). #2287 adds the wake-arc knobs
  (`wake_base_difficulty_level`, `wake_scaling_per_percent_tenths`, `wake_ease_per_round_tenths`,
  `wake_guaranteed_rounds`), `auto_retire_days`, and the admin-editable `death_condolence_body`
  (PLACEHOLDER text seeded; final wording is ApostateCD's).

- **`Wound`** (#5436, ADR-5436; the table keeps the old `WoundDetails` name `arxii_wounddetails`): one
  injury a heal can mend, its own record and not a condition's detail row. `character_sheet` (FK, CASCADE,
  `related_name="wounds"`), `kind` (`WoundKind`: `MAJOR` is one blow at or past the major-wound
  threshold, `MINOR` is one character's damage below it in one round of one fight, one per sheet, fight
  and round), `condition_instance` (nullable FK, SET_NULL: blank for a minor wound, for a major wound whose
  check passed, and once the condition is cured), `damage_taken` (the wound's size), `health_mended_total`
  (the running sum every mend restored, across healers), `created_encounter` / `created_round` (the fight
  and round it landed in; damage before round 1 counts as round 1), `source_affinity`. A heal names a
  wound: `TreatmentAttempt.target_wound`, `CombatRoundAction.focused_wound` and
  `SceneActionRequest.target_wound` point at it.

### `constants.py`
- **`CharacterLifeState`** (`TextChoices`): `ALIVE` / `DEAD` — the binary mortality axis.
- **Derived wire statuses**: `DERIVED_STATUS_DEAD/DYING/INCAPACITATED/ALIVE` — computed at read time
  by `derive_character_status`; never persisted.
- **Health thresholds**: `KNOCKOUT_HEALTH_THRESHOLD = 0.20`, `DEATH_HEALTH_THRESHOLD = 0.0`,
  `PERMANENT_WOUND_THRESHOLD = 0.50`.
- **Peril pool names** (natural keys; seed via `world.vitals.factories`):
  `POOL_BLEED_OUT_TERMINAL`, `POOL_ABANDONMENT_ENEMY`, `POOL_ABANDONMENT_PVP`,
  `POOL_ABANDONMENT_ENVIRONMENTAL`.

### `harm/` (#5691)
- **Hurt a character only with `deal_harm(sheet, harm)`** (`harm/services.py`). `Harm` carries the
  amount, the damage type and the cause. Never write `vitals.health` for a harm, and never call
  `_lower_health` or `roll_injuries` from outside this package.
- **`cause` names who did it.** Every harm one character does to another names them: the rule that a
  player's character never kills another player's (ADR-0023) reads it.
- **A rule about harm goes inside this package**: `_lower_health` for what absorbs a harm,
  `injuries.py` for what it does to the body. Callers do not change.
- **A new kind of harm subclasses `Harm`** and overrides only whether it can kill, what its injuries
  are judged by, or what runs around the injury rolls. It never skips or repeats a shared step, and
  it needs an example in `EveryKindOfHarm`
  (`integration_tests/fuzz/test_lethal_damage_properties.py`).
- `apply_clamped_chronic_damage` is the one other way to lose health. It never injures.

### `services.py`
Life state, survival checks, dying, waking and mending:
- `is_dead(sheet) -> bool`, `is_alive(sheet) -> bool` — mortality gate (degrades gracefully on
  missing sheet).
- `can_act(sheet) -> bool` — coarse round-participation gate: `not dead AND awareness > 0`. A
  dying-but-conscious character keeps awareness → True. An Unconscious character has awareness 0 →
  False.
- `derive_character_status(sheet) -> str` — compute dead/dying/incapacitated/alive label at read
  time; never a persisted field.
- `mend_wound(healer, target, wound, amount, cap_fraction=None)` — the double-bounded mend
  (ADR-0156). Takes a `Wound` (see `wounds.py` below). A wound that lands while its bearer is an
  ACTIVE participant of an unfinished fight is stamped with `Wound.created_encounter`/`created_round`
  (#4810); its healable share loses `MovementConfig.wound_cap_shrink_per_round` percent per round since
  the end of the round after it landed, read from the wound's own fight and held at that fight's last
  round once it ends (#5436), so a mend in another fight reads the first fight's clock. A wound that did
  not land in a fight never shrinks. A major wound also remembers the affinity that caused it (#5347,
  `Wound.source_affinity`, stamped by `_record_major_wound` through `_wound_source_affinity`: the damage
  type's resonance's affinity, else the attacker's through `entity_affinity`; steel from an unaffined attacker has
  none). A healing technique's affinity edge and the `WOUND_SOURCE_AFFINITY` situation read it.
- `advance_bleed_out(sheet) -> bool` — called once per round for each participant carrying
  Bleeding Out. Non-terminal stages: resist-check; failure advances stage. Terminal stage: delegates
  to `_resolve_terminal_bleed_out` (guarded pool, not unconditional death). Returns True iff the
  character died.

**Acute-peril dying state (#1479) — guarded consequence pool (ADR-0049):**
- `_resolve_peril_via_pool(sheet, instance, pool, *, death_permitted) -> bool` — shared
  death-gated core: resolves a `ConditionInstance` through an authored `ConsequencePool`;
  excludes `character_loss` (`die`) candidates when the caller-supplied `death_permitted` is
  False (ADR-0023). `death_permitted` is computed by the caller: bleed-out and abandonment via
  `death_is_permitted`, battle Surrounded via `not has_death_deferred(...)`. Surrounded passes
  `deals_lethal_hit=True` (#5664): its `die` row deals a lethal hit instead of killing, and
  `death_is_permitted` is asked when the bleeding out that hit starts ends. Clears the
  acute-peril condition on BOTH death and survival so `_danger_persists` returns False, except
  after a Surrounded hit the victim lived through, which leaves them Surrounded. Returns True
  iff character died.
- `_resolve_terminal_bleed_out(sheet, instance) -> bool` — routes to `_resolve_peril_via_pool`
  with the `bleed_out_terminal` pool; seeding gap holds the victim (never kills ungated).
- `resolve_abandonment(sheet) -> bool` — resolves an abandoned victim's fate through the
  source-appropriate pool (`select_abandonment_pool`); no-op when no resolvable acute-peril
  instance (rescue beats the check); seeding gap holds rather than kills.

### `wounds.py` (#5436, ADR-5436)
Every point of health fight damage takes lands in a wound a heal can partly mend; a heal names the wound it mends.
- `record_minor_damage(sheet, amount) -> Wound | None` adds the health taken by a hit below the major-wound
  threshold to the character's minor wound for the fight's current round (made on first damage). It does
  nothing outside a fight, for `amount <= 0` and for a body with no sheet. Callers: the below-threshold
  branch of `_process_wound_tier` (`deal_harm`: NPC blows, reflected blows, traps,
  falls, battles, technique damage) and the condition damage tick (one call per target with the tick's
  total). A hit at or past the threshold that took health is a
  major `Wound` of its own (`_record_major_wound` in `harm/injuries.py`), sized by the health it took,
  made whether or not its check applied a condition. A hit that took no health makes no `Wound` row,
  though its check may still apply a wound condition.
- **The healable share** (`wound_share`, `healable_left`): `NEVER_TO_FULL_FRACTION` (0.75) less
  `MovementConfig.wound_cap_shrink_per_round` (5) percentage points for each round that has passed since
  the end of the round after the wound landed (one round of grace: a wound is at its full share through
  the round after it landed). The clock is read from the wound's own fight, live or finished, and stays at
  that fight's last round afterwards, so the share never grows back and a mend in another fight reads
  the first fight's clock. `healable_left` is the share of the wound's size less `health_mended_total`.
- **Minor wounds fill**: a minor wound of the fight's current round is still collecting damage
  (`is_filling`) and cannot be healed until the next round; the picker lists it as "Heals next round".
  `is_open` is not filling and `healable_left > 0`; no wound ever heals to full in a fight.
- `listed_wounds(wounds)` / `listed_wounds_of(sheet)` are what a healer is shown (open and filling),
  major wounds first, then by round, then oldest. The web endpoint and the telnet `wounds` listing both
  read it, so a number in `wounds <name>` is the place of the wound in the web list.
  `open_wounds(sheet)` is the open ones.
- `choose_mend_wound(target_sheet, chosen) -> Wound | None`: the named wound when it is the target's and
  open, else the open wound with the most `healable_left` (the newest breaks a tie), else none. A
  declaration that named a wound that closed before the round resolved falls back this way.
- `wound_label` is "Major wound" or "Round N injuries", never a condition's name; `wound_summary` is the
  telnet line, "Round 1 injuries (round 1, size 21, can still heal 14)" or "... heals next round)".
- `shares_scene_or_fight(requester, patient_sheet_id)`: who may read a patient's wounds (the patient, an
  active participant of the same unfinished fight, a character with the patient in a room with an active
  scene). The same rule gates `GET /api/vitals/wounds/?participant=<combat participant id>` (`WoundViewSet`) and telnet
  `wounds <name>` (`commands/conditions.py`).
  The endpoint names the patient by combat participant because the fight payload gives every other
  participant a null `character_sheet_id`; the permission resolves the sheet, and an unknown participant
  answers 403 like an outsider.
- **Telnet and web**: `wounds <name>` lists the wounds; `cast <technique> at <name> wound=<n>` names one
  by its number, in a fight declaration (`focused_wound_id` on the cast, validated by
  `_validate_focused_wound`) and in a scene cast (`CastTechniqueAction` `focused_wound_id` into
  `request_technique_cast(chosen_wound=...)`); a cast with no wound named mends the wound with the most
  left. The web picker sends `focused_wound_id` and the scene treat panel `target_wound_id`.
- **Refusals are the shared target lines**, never wound-specific ones. `wound_aim_refusal(wound,
  patient_sheet_id)` returns `ActionDispatchError.TARGET_INVALID` ("That is not a valid target.": no such
  wound, or not the patient's) or `TARGET_UNAVAILABLE` ("That cannot be done now.": closed, nothing left,
  or a minor wound still filling); a wound named with no target is `TARGET_MISSING` ("Choose a target
  first."). The fight declaration, the scene cast and the telnet `wound=<n>` parsing all use them, and
  `WoundNotThePatients` / `WoundNotOpen` carry the same lines. A character not at the table is the
  the shared not-found line, `'Garrick' not found.`, quoting what was typed.

### `peril_designations.py` (#4739)
Bleeding Out, Plummeting and Surrounded are whichever templates
`VitalsConsequenceConfig.bleed_out_condition` / `plummeting_condition` / `surrounded_condition`
name; no game code finds them by name, so staff may rename them. `bleed_out_condition_id()`,
`plummeting_condition_id()`, `surrounded_condition_id()` (and `plummeting_template()`,
`surrounded_template()`) return `None` when unset, and the mechanic then does nothing (the
Required content dashboard lists it). Guard on `None` before filtering a nullable column by
one (`filter(x_id=None)` is `IS NULL`); `__in` lists drop it. Seeds and the
`BleedingOutConditionFactory` call `designate_unset_peril_conditions(...)`, which never
overwrites a staff choice. Seed names: `BLEED_OUT_SEED_TEMPLATE_NAME`,
`SURROUNDED_SEED_TEMPLATE_NAME` (`conditions/constants.py`), `PLUMMETING_SEED_TEMPLATE_NAME`
(`areas/positioning/constants.py`): seeds, factories and tests only.

### `peril_resolution.py`
Involved-party classification and death-permission helpers used by both `services.py` and
`world.scenes.round_services`:
- `acute_peril_condition_ids() -> list[int]`: the designated Bleeding Out's id (empty when
  unset, #4739). PLUMMETING is EXCLUDED: falls are environmental and self-completing; the
  hold/abandonment logic does not apply.
- `acute_peril_instances(sheet) -> QuerySet` — active Bleeding-Out `ConditionInstance`s on a victim.
- `is_pc_source(source_character) -> bool` — True iff the source is a player character
  (`is_player_character`: active tenure or live puppet; a story NPC never counts, ADR-4418);
  False for None / NPCs.
- `is_away_player(sheet) -> bool` — True for a player's character whose player is not connected;
  a story NPC never is, played or not (#5664).
- `death_is_permitted(*, victim_sheet, source_character=None) -> bool` — False for `death_deferred`
  victims, story-protected victims and a PC source against a PvP-protected victim
  (`is_pvp_protected_victim`: ADR-0023); a PC source against a story NPC is permitted (ADR-4418).
  With no source, or when the victim is their own source, it is also False for a player's character
  whose player is not connected (#5664).
- `select_abandonment_pool(source_character, *, victim_sheet) -> ConsequencePool` — returns
  `abandonment_pvp` (PC source, PvP-protected victim) / `abandonment_enemy` /
  `abandonment_environmental` (no source, or the victim is their own source); raises
  `ConsequencePool.DoesNotExist` on seeding gap.
- `hostile_drove_round(victim_sheet, scene_round, declared_ids) -> bool` — True when the peril's
  `source_character` declared this round (their participant pk is in `declared_ids`); drives the
  hold/advance decision in `resolve_scene_round`.
- `potential_rescuer_present(victim_sheet, room, *, exclude_character_id=None) -> bool` — True when
  any conscious non-hostile non-victim is in the room; `exclude_character_id` omits the departing
  character for the solo-departure case.
- `mark_abandoned(victim_sheet, scene_round)` — stamps `ConditionInstance.abandoned_since_round`
  once (first hold beat); no-op when no potential rescuer is present.
- `clear_abandoned(victim_sheet)` — clears the stamp when a hostile party drives again.

### `factories.py`
- `create_bleed_out_terminal_pool()` — seeds the `bleed_out_terminal` `ConsequencePool` (recover /
  stay_incapacitated / die). (A prior version of this doc listed a `create_bleed_out_condition()`
  here — it never existed; the Bleeding-Out template + stages are authored by
  `seeds.ensure_bleeding_out_condition()`, #2287.)
- `create_abandonment_pools()` — seeds all three abandonment pools (enemy / pvp / environmental);
  the `abandonment_enemy` pool includes a `captured_alive` outcome (CAPTURE effect, `EffectType.CAPTURE`)
  that creates a `HELD` `Captivity` — the merciful non-lethal alternative to death with no consent gate.

### `seeds.py` — production content (#2287)

`seed_survivability_content()` (cluster `"survivability"` in `world/seeds/clusters.py`) is what
makes the pipeline fire on a real database — before #2287 every pool lived only in test factories
and every injury roll was skipped. Idempotent (get_or_create / fill-only-when-
null so staff edits survive re-seeding). Seeds: the foundational `CapabilityType` rows
(awareness/movement/limb_use — without the awareness row `can_act` degrades to always-True), the
`Unconscious` condition + capability-zeroing effects, the `Bleeding Out` staged condition
(3 stages, Mortal Resolve resists), the `knockout`/`default_death`/`default_wound` pools wired
onto `VitalsConsequenceConfig`, the peril pools via the factories above, the `death`
KudosSourceCategory, the liminal dream room (tag `dream_liminal`, category `system`), and the
PLACEHOLDER condolence text.

### Wake arc — unconscious recovery (#2287)

`attempt_wake(sheet, *, in_combat_tick=False)` is Bleeding Out inverted: one Endurance roll per
round, difficulty `calculate_wake_difficulty` (scales with missing health, eases per round
unconscious and with healing), guaranteed wake at the `expires_at` deadline stamped by the
knockout tier (`wake_guaranteed_rounds × SECONDS_PER_ROUND`; the hourly
`conditions.expiration_cleanup` task is the force-wake backstop). Out of combat the attempt is
rate-limited via `ConditionInstance.last_resist_attempt_at`; `tick_round_for_targets` grants one
free roll per combat round. In a fight the rounds are the fight's own, however long each takes
(#5770): `count_wake_in_rounds` keeps them in `rounds_remaining` for a knockout the fight dealt, with
`expires_at` behind them as a time limit (the rounds and one more on the fight's timer), each round
end counts one and rolls once, `wake` gives no extra roll, and `settle_wake_into_clock` turns what
is left into a deadline when the fight ends or the fighter is taken out. Dying (active Bleeding
Out) blocks waking. Surface: `WakeAction` (key `wake`) / telnet `wake`.

**Dreamside perception:** while Unconscious, `perceives_dreamside` is True and the player's view
relocates to the liminal dream room (`get_dream_room`) — web room-state push, room-target look,
and `message_location` broadcasts all honor it. The dead are never dreamside (ghosts watch the
waking room). The dream realm proper replaces the placeholder room (#2290). A Sleeping character
is dreamside only while she holds an active condition carrying the `opens_dreamside` property
(`OPENS_DREAMSIDE_PROPERTY_NAME`, #5381); plain sleep leaves her perception in the waking room.

### Death off-ramp (#2287, ADR-0131)

`_mark_dead` additionally stamps `died_in_scene` and delivers the condolence
(`death_condolence_body`: character text + `character_died` WS frame, best-effort). The ghost
interlude: dead characters stay puppetable as spectators — `DEAD_ALLOWED_ACTION_KEYS`
(`actions/constants.py`) whitelists their verbs; `GhostWindowPrerequisite` bounds emit/pose to
the death scene while active or the IC day of death. Release: `retire_character` (player
`RetireCharacterAction`/`retire`, staff-forceable, `vitals.auto_retire` scheduler backstop after
`auto_retire_days`) sets `retired_at`, enforced at `Account.can_puppet_character` and
`PlayerData.get_available_characters`. **No resurrection path exists.**

### `death_kudos.py` (#2287)

`award_death_kudos(giver_account, dead_character)` — the capped graceful-death channel on the
existing account kudos (ADR-0115): death-scene GM/staff `max(20, 50% of lifetime XP spend)`,
participants `max(1, 5%)`, scaled grants aggregate-capped at 100% of lifetime spend
(`CharacterXP.total_spent` sum), post-cap trickle floors (1 player / 20 staff). Window:
death → retire. Offscreen deaths staff-only. Surfaces: `GiveDeathKudosAction` (key
`death_kudos`) / telnet `kudos death <name>`.

---

## Consequence Pools (authored; seeded via factories)

| Pool name | Outcomes | PC-source death gate |
|-----------|----------|---------------------|
| `bleed_out_terminal` | recover / stay_incapacitated / die | `die` excluded for PC source |
| `abandonment_enemy` | recover / stay_incapacitated / die / captured_alive | `die` excluded for PC source |
| `abandonment_pvp` | recover / stay_incapacitated / die | `die` always excluded (PC source) |
| `abandonment_environmental` | recover / stay_incapacitated / die | `die` excluded when `death_is_permitted` refuses it (death deferred, story-protected, player not connected) |

---

## Design Invariants

- **No unconditional `_mark_dead`** (ADR-0049): the terminal stage of every acute-peril condition
  resolves through a guarded pool, never a raw death call.
- **PvP is structurally non-lethal** (ADR-0023, ADR-4418): `death_is_permitted` returns False for a
  PC attacker against a PvP-protected victim, at the death-selection layer; a PC can kill a story NPC.
- **Damage can kill whatever dealt it** (#5664, ADR-5664): harm with no attacker (a fall, a poison, a
  trap) can end in death. `death_is_permitted` refuses it only for a victim whose death is deferred, a
  story-protected one, or a player's character whose player is not connected. So harm a player's
  character causes must name them, or it could kill another player's character.
- **Nobody dies because their player is away** (#5664): beside the rule above, a fall stops at 1
  health for a character whose player is not connected, and for one who could act and took no action
  in the round they land (`spared`); a live fight's round decides for a faller who is in it. In an OPEN
  or POSE_ORDER scene round everything about a dying participant who did not act waits, unless
  `hostile_drove_round`. A fight ticks every active participant.
- **Abandonment is action-driven** (ADR-0004): the grace window counts `round_number` beats, not
  wall-clock time.
- **Settled round effects use the clamp, never the pipeline** (#4120, ADR-4120): after combat,
  `settled_effects_tick` (conditions) damages through `apply_clamped_chronic_damage` only, never
  `deal_harm`, so a converted ROUNDS effect cannot knock out, wound or kill.
  The clamp is unconditional (no AFK flag). Acute peril (Bleeding Out, Plummeting) is not part
  of that lane. Scoped exception to the ADR-0004 rule above.
- **Plummet is exempt** from the hold/abandonment model: `acute_peril_condition_ids()` returns
  BLEED_OUT only; plummet descent always advances regardless of who drove the round.

# Companions

Generic bound-creature substrate (#672) plus one concrete consumer: a
Beastlord-style Gift that lets a PC bind a wild beast archetype as a
persistent, room-present companion.

## Models (`world.companions`)

- `CompanionArchetype` — staff-authored catalog row (`domain`, `name`,
  `description`, `bind_difficulty_level`, `capacity_cost`, `is_mount` — whether the
  archetype is ridable, #1843). Binding is
  archetype-selection: no discrete in-room "wild creature" object is required.
- `Companion` — the bound instance (`owner` → `CharacterSheet`, `archetype`,
  `granting_gift` → `magic.Gift`, `name`, `objectdb` → live `CompanionObject`,
  `bonded_at`/`released_at`, `ridden_by` — nullable unique FK →
  `CharacterSheet`, #1843, see "Mount riding" below). Never hard-deleted.

## Companion Capacity

Computed from the granting Gift's `Thread.level` via the existing
`ThreadPullEffect` mechanism (`TargetKind.GIFT`, `EffectKind.FLAT_BONUS`,
tier 0) — see `world.companions.services.companion_capacity`/
`used_companion_capacity`. No new enum values were added to the magic system.

## Room presence

`typeclasses.companions.CompanionObject` extends `Character` (see
ADR-0088). A new `Character.companions` cached-property handler
(`world.companions.handlers.CharacterCompanionHandler`) exposes a PC's active
companions: `active()` loads the list once per Character instance, `find(value)`
resolves a pk or case-insensitive name against that list with no query, and
`bind_companion`/`release_companion` call `invalidate()` after they write (the
`companion` command's name lookups all read the handler; #3657 tranche 17).
`Character.at_post_move` moves each active companion's
`objectdb` to the owner's new location (`quiet=True`) so companions follow
their owner between rooms. `CompanionObject.at_post_move` itself overrides
`Character.at_post_move` to skip the narrative-agent side effects (mission
triggers, trap detection, fame reactions, clue triggers, sunlight exposure,
resonance-alignment reconciliation) that assume a real story participant —
a companion arriving in a room shouldn't spring any of them. It passes over
`DefaultCharacter.at_post_move` too (#4329, ADR-4329): that hook's only work is a
stock look over Evennia's `desc` Attribute, and a companion has no window to read it.

## Binding

`actions.definitions.companions.BindCompanionAction` (`bind_companion` key) —
gated by `HasCompanionCapacityPrerequisite`, executes via the existing
`perform_check` primitive against `CompanionArchetype.bind_difficulty_level`.

`actions.definitions.companions.ReleaseCompanionAction` (`release_companion`
key, #1918) — releases a bonded companion: destroys its live object, sets
`released_at`, keeps the row. Reuses `_resolve_owned_companion` for
ownership + active validation (mirrors `CompanionFightAction`/
`DeployCompanionAction`).

## Mount riding (#1843)

A mount is a `Companion` whose archetype has `is_mount=True` — no separate
model or typeclass. `world.companions.services.mount_companion(sheet,
companion)` validates ownership, `is_active`, `archetype.is_mount`, a live
`objectdb`, and that neither side is already mounted/ridden (`Companion
.ridden_by` is a nullable **unique** FK → `CharacterSheet` — one rider per
mount, enforced at the DB level), then sets `ridden_by` and applies the
seeded "Mounted" `ConditionTemplate` (`world.companions.mount_content
.ensure_mount_conditions`) to the rider. `dismount_companion(sheet)` is the
inverse. Both raise `MountError` (a `user_message`-carrying exception,
mirroring `CompanionOrderError`) on failure.

Mounted carries **no passive check bonus** — it exists purely to gate two
combat maneuvers (see the Combat system doc's "Mounted combat" entry):
`CombatManeuver.CHARGE` (mounted charge into a normal attack, flat
check/damage bonuses doubled for an equipped `GearArchetype.LANCE`) and
`CombatManeuver.JOUST` (a mounted, lance-armed opposed pass, DUEL-only,
2 participants, both sides Mounted + LANCE-equipped). A joust's decisive
loss applies the seeded "Unhorsed" condition and force-dismounts the loser
directly (no reactive trigger needed — the resolver already holds both
sheets).

Three dismount triggers: voluntary (`companion dismount`), encounter exit
(`LeaveEncounterAction` force-dismounts on leaving combat), and companion
defeat (`resolve_companion_defeat`'s die outcome routes through
`release_companion`, which force-dismounts the rider before releasing the
companion).

Telnet: `companion mount <name or id>` / `companion dismount` (`CmdCompanion`,
`commands/companion.py`) dispatch `MountCompanionAction`/
`DismountCompanionAction` (`actions/definitions/companions.py`) on the same
REGISTRY seam every other companion verb uses.

## Companion emote (#3294)

Companions are characters, not turrets: an owner can pose *as* their bonded
companion in a social scene. `Interaction` (`world.scenes`) gains a nullable
`attributed_companion` FK -> `companions.Companion` (migration
`0163_interaction_attributed_companion`) — cosmetic feed attribution only.
`Interaction.persona` stays the companion's owner in every case, so block/
mute/consent/moderation all key on the same field they always have; the
attribution FK never substitutes for authorship (see the Scenes doc's
"Companion attribution" entry for the pipeline-side detail).

`actions.definitions.companions.CompanionEmoteAction` (`companion_emote`
key) — gated by `CompanionPresentPrerequisite` (owned by the actor, active,
AND co-located: `companion.objectdb.location == actor.location`). Presence
is usually automatic — `Character.at_post_move` already moves a PC's active
companions along with them (see "Room presence" above) — but the gate stops
a ghost-pose if a companion was ever left behind. Delivery is POSE-level,
same convention as `PoseAction`: the player writes the companion's own name
into the pose text (no auto name-prepend).

Telnet: `companion emote <name or id> <text>` (`CmdCompanion`). Web: `POST
/api/companions/companions/{id}/emote/` (see the Write endpoints table
below) plus a composer "as `<companion>`" toggle (`CompanionSelector.tsx`,
pattern-mirrors `LanguageSelector.tsx`) shown only when `CompanionSerializer
.is_present` is true for at least one bonded companion — never offered for
an absent one.

**Idempotency (#3782):** an optional `client_request_id` in the request body
routes `CompanionEmoteAction.execute()` through
`world.scenes.interaction_services.idempotent_record_interaction` — the same
wrapper `PoseAction`/`SayAction`/`WhisperAction` use (#3760) — so a retried
request (dropped connection) replays the stored `Interaction` instead of
double-posting, and a reused id against different text or a different
companion is a 400 conflict rather than a silent misattribution. Omitting the
field falls back to the plain `record_interaction` call unchanged (backward
compatible with any caller that predates the idempotency contract).

## Bond with the owner (#3575, ADR-0272)

A companion has no `CharacterSheet`, so the owner's bond toward it is a
`CharacterRelationship` whose `target_companion` points at the `Companion` row
(`target` is null on such rows, and so is `target_persona`). Only the bonded owner may hold one and it is active
from creation; writes toward a released companion are refused, and the rows survive
release (the `Companion` row is never hard-deleted). All four relationship verbs accept
the companion target on web (`target_companion_id`) and telnet (the companion's name).

In an escalating encounter, the companion's ALLY `CombatOpponent` reaching `DEFEATED`
emits `CHARACTER_INCAPACITATED`, and the owner surges once (`ALLY_FALLEN`) when their
relationship has a `fuels_escalation_spikes` track at or above the curve's
`spike_minimum_track_points`. The peril leg is inert for companions (no opponent peril
band). That surge fires the instant the companion falls, mid-fight - a different moment
in the fiction from what follows.

### Resolving the defeat (#3652, #1873 Decision 4)

When the fight ends, `resolve_companion_defeat(companion, risk_level)` decides what the
fall actually cost. At LOW/MODERATE/HIGH risk it is a no-op - the companion's combat
participation was ephemeral. At EXTREME or LETHAL risk it draws from the
`companion_defeat` `ConsequencePool` (authored content, staff-tunable in admin - see
below) and lands on one of three outcomes:

- `companion_recover` - nothing happens. The companion walks it off.
- `companion_stay_incapacitated` - the companion's `ObjectDB` receives the **Savaged**
  condition (`world/companions/defeat_content.py`). `default_duration_type =
  INGAME_TIME`, 72 IC hours, expiring itself through the sweep inside
  `get_active_conditions` - nothing schedules a recovery and no heal verb has to exist.
  `CompanionFitToFightPrerequisite` (`actions/prerequisites.py`) refuses `companion
  fight` and `companion deploy` while it holds; the companion is still present,
  poseable and rideable in every other respect.
- `companion_die` - `release_companion` (unchanged).

Two seams call it, one per scale, each after its own aftermath handling and before
cleanup:

- **Encounter scale**: `_resolve_companion_defeats` (`world/combat/services/`),
  called from `complete_encounter` right after `_apply_opponent_aftermath_pools`,
  inside the `outcome != ABANDONED` branch (a GM closing a scene administratively does
  not kill anyone's companion) and before `cleanup_completed_encounter` (the `die`
  outcome deletes the companion's `ObjectDB`, so the deletion runs after cleanup's
  sweeps have read it). It resolves each `DEFEATED` ALLY `CombatOpponent` with
  `summoned_by` set to a live companion via `resolve_bonded_companion(opponent)`
  (`world/companions/services.py`) - the one place that answers "is this ALLY opponent
  someone's living companion," shared with the #3575 surge above.
- **Battle scale**: `apply_companion_battle_outcome` (`world/companions/battle_wiring.py`),
  registered on the battle-conclusion hook registry (mirroring
  `world/ships/battle_wiring.py`). It resolves each `CompanionDeployment` whose vehicle's
  `BattleUnitStatus` is `DESTROYED`.

A `die` outcome at either scale calls `narrate_companion_loss(name, scene)`
(`world/companions/services.py`): one Narrator OUTCOME interaction, persisted in the
scene log and broadcast live to the room - the loss is public, the way the fall was.
The encounter scale also writes a line into the owner's private aftermath digest
(`AftermathDigest.companions_lost`, `world/combat/aftermath.py`); battles have no
aftermath digest, so the public scene line is the only record there.

The pool is authored content, not a constant compiled into a factory.
`world.seeds.clusters._seed_companions` creates the `companion_defeat`
`ConsequencePool` and resolves the `Savaged` `ConditionTemplate` (via
`ensure_companion_defeat_conditions`) for a fresh database; in production the default-rows
button makes both (#5640, #5662) and staff tune them in admin. Two `ContentDependency` sentinels in
`web/admin/tuning/required_content.py` (`companion-defeat-pool`, `savaged-condition`)
report either row missing rather than letting a defeat silently become a no-op.

## API

`world.companions.views.{CompanionViewSet, CompanionArchetypeViewSet}` —
mounted at `/api/companions/` (`companions` and `companion-archetypes`
router routes). Read endpoints are read-only; write endpoints converge on
`action.run()` as the request's acting persona (`ActingPersonaMixin`, the same pattern as `SanctumViewSet`).

### Write endpoints (#1918)

| Endpoint | Method | Body | Returns |
|---|---|---|---|
| `/api/companions/companions/bind/` | POST | `{archetype_id, gift_id, name}` | `{companion_id}` (201) / `{detail}` (400) |
| `/api/companions/companions/{id}/release/` | POST | — | `{}` (200) / `{detail}` (400) |
| `/api/companions/companions/{id}/fight/` | POST | — | `{opponent_id}` (200) / `{detail}` (400) |
| `/api/companions/companions/{id}/deploy/` | POST | — | `{vehicle_id}` (200) / `{detail}` (400) |
| `/api/companions/companions/{id}/order/` | POST | `{order_kind, target_id?, ability_id?, ally_id?}` | the action's data (200) / `{detail}` (400) |
| `/api/companions/companions/{id}/emote/` | POST | `{text, client_request_id?}` | `{}` (200) / `{detail}` (400) |

Detail-level endpoints (`release`/`fight`/`deploy`) scope the companion via
`get_queryset` (the caller's active companions); a foreign companion returns
404. The Action's `_resolve_owned_companion` re-validates ownership — defense
in depth, and keeps the Action usable from telnet where the id comes from text.

## Player surfaces

### Telnet (`companion` command, #1918)

`commands.companion.CmdCompanion` (`companion` key) — a `DispatchCommand`
routing subverbs through `dispatch_player_action` (the same REGISTRY seam the
web uses). Mirrors `CmdSanctum`.

```
companion                             — status hub (active companions + capacity)
companion status                      — (same)
companion list                        — (same)
companion bind archetype=<name or id> gift=<name or id> name=<text>
companion release <name or id>
companion fight <name or id>             — requires active encounter
companion deploy <name or id>            — requires active battle
companion emote <name or id> <text>      — pose as a bonded, present companion (#3294)
```

`name=` must be the final token on `bind` (it greedily consumes the rest of
the line so names with spaces work).

## Orders in a fight (#1921, #5853)

A companion fights with its own body: its `CombatOpponent.objectdb` is `Companion.objectdb`.
That link alone says which opponent is which companion.
`world.companions.services.resolve_bonded_companion(opponent)` reads it from the opponent's side
and `companion_opponent(companion, encounter)` from the companion's. A companion at home, a
released one and a summon that is nobody's companion have no order to give or take.

- **Taking an order** (`order_companion`): the companion needs an active place of its own in the
  fight, whatever other allies its owner has there.
- **Attack and hold** (`world/combat/services/npc/companion_orders.py`): applied while the round
  is planned, to the ordered companion only. Planning reads only opponents with a
  `threat_pool`, and `companion fight` sets none, so a companion sent in that way does not
  attack at all, ordered or not.
- **Defend** (`world/combat/services/damage/companion_defend.py`): the companion that was told
  takes the blow. If it falls, the ally takes the blow as aimed at the ally, less the health
  the companion had left. With several
  told to defend one ally, the first one still standing takes it.

The reply names the target as the fight shows it, and a character by the face worn
(`You order Old Grey to defend Stag Mask.`).

## Promotion after victory (#4091, ADR-4091)

`world.companions.services.promote_summon_to_companion` (#2502) has a second validation path
beside the summon path described above: a **charmed enemy**. On this path
`combat_opponent.objectdb` carries an active allegiance condition
(`ConditionTemplate.sets_allegiance = ALLY_OF_CASTER`) sourced by the promoting caster
(`_is_charmed_by_caster`, read by field, never by the condition's name). The opponent must be
either `ACTIVE` (promoted mid-fight) or `WON_OVER` with its encounter `COMPLETED` and its bind
window still open (`world.combat.won_over.bind_window_open`, Decision 19 of ADR-4091): the
charmer must still be in the room, not merely have charmed the enemy at some point. This is the
same predicate the won-over digest row's `can_bind` flag and telnet `companion promote` consult,
so all three agree on whether a bind is on offer.

On the charmed-enemy path, `bind_difficulty_level` is reduced by
`CompanionArchetype.charm_difficulty_reduction`, and the charm condition is consumed on a
successful bind. Stored allegiance stays `ENEMY` the whole time (derived-on-read, per ADR-4091);
only the effective allegiance says this opponent is friendly. The charmed enemy's own
`CombatOpponent.objectdb` is never transferred into the new `Companion`: `bind_companion` creates
a fresh `CompanionObject`, since the summon/mook body is the wrong typeclass for companion
behavior. On the `WON_OVER` path a successful bind deletes the nameless won-over body immediately
(`world.combat.won_over.delete_won_over_npc`, the same identity-map-safe guard the lapse sweep and
send away use); there is no later cleanup pass to rely on for that body.

Telnet: `companion promote <npc> archetype=<name or id> gift=<name or id> name=<text>`
(`CmdCompanion`, `commands/companion.py`), dispatching the same `PromoteSummonAction`
(`promote_summon` key) the web bind action uses.

## Consent-delegation (governing principle, not built)

An action requiring consent that targets a companion should route that
consent to the companion's **owner**, not the companion itself (it has no
account/Persona to ask). Nothing in this PR creates such an interaction
(hostile/behavior-altering technique-targeting is part of the deferred combat
work), so no code exists for this yet — `SceneActionRequest` only supports
target == consenter today. Build this alongside the combat-participation
follow-up, not before there's a real consumer.

## Manifested by a technique (#4118) [BUILT & WIRED]

A `CompanionArchetype` can be an option on a manifesting technique
(`TechniqueManifestOption.archetype`, `world.magic`). A character's
`CharacterManifestation.companion` names their own `Companion` of that archetype; the
manifest bond holds while the companion is theirs, matches the archetype and has no
`released_at`. `manifest_bound_entity`, on a successful, unbounced cast, moves the companion's body into
the caster's room, then calls `materialize_companion_as_combat_opponent` (unchanged) to put
it in the encounter. A Savaged companion (`companion_is_savaged`, the check
`CompanionFitToFightPrerequisite` also uses), a companion with no body, a caster with no
location, or a body that does not land in the caster's room manifests nothing. An archetype with no `CompanionAbility` rows would
arrive and never act; the `manifest-archetype-abilities` probe flags it. A cast creates no
new `Companion` row ([ABSENT]). See `docs/systems/magic.md`'s "Manifesting a bound entity".

## Tests

- `integration_tests/test_keeping_what_is_yours_journeys.py` (`KeepingACompanion`): bind,
  list, emote, mount, dismount, release and the promotion of a summon, typed and from the web.
- `integration_tests/test_a_companion_in_the_fight_journeys.py`: the REST endpoints, fight,
  deploy and orders at both scales (with two companions and a summon in one fight), Savaged, what a defeat costs at each risk, the promotion
  of a charmed enemy, and a Stables adding capacity.
- `integration_tests/fuzz/test_companion_properties.py`: capacity from thread level and
  Stables, used capacity, who may ride what, whose companion an ally is, and what staff may
  author on an ability or an order.
- `world/companions/tests/`: the seeders, the authored defeat rows, a promotion that rolls
  back whole, the service's own checks (the charmer is still in the room, the capacity limit,
  a summon already bound), who may read a companion list, and a death told to the room only.

## Deferred (see #672 issue body for the full list)

- Combat participation mechanics — the player surface now exists (`companion
  fight`/`companion deploy` + web `fight`/`deploy` endpoints, #1918), bridging
  companions into encounters/battles via `CompanionFightAction`/
  `DeployCompanionAction`. The deeper combat-participation logic (targeting,
  round-by-round control) remains future work. Orders are described in "Orders in a fight".
- Enthralling/dominating an existing full-Persona NPC or PC (`needs-design`) —
  also needs the delegated-consent extension above.
- Other domains (necromancer, elemental, construct, spirit) reusing this
  substrate — future Path/Gift content work.

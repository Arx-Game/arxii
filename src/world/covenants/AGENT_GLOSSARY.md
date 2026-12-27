# Covenants glossary

**Covenant**:
A magically-empowered group oath — a blood-bound pact that binds its members under shared roles and goals. It is a per-kind extension of an `Organization` (a `Covenant` always has a backing org and shares its pk), scoped by a `CovenantType`.
_Avoid_: guild, faction, party.

**Covenant of the Durance**:
The `CovenantType.DURANCE` covenant — the default, life-journey kind of oath, distinct from a battle covenant. "Covenant of the Durance" is the display label of that type.
_Avoid_: a Durance, durance covenant.

**Naming rule: the structure is "Covenant" / "Covenant of the Durance"**:
The group structure is always called "Covenant" or, when the type needs stating, "Covenant of the Durance." Bare "the Durance" never names the structure — it names a character's own lifelong adventure (the personal journey the covenant supports), a distinct sense from the covenant itself. This applies to every user-facing surface (labels, action names, telnet output, API docs) as well as this glossary and the systems docs.
_Avoid_: "Durance" standing alone for the covenant/group; "the Durance" as a synonym for "Covenant of the Durance."

**Membership Standing** (`MembershipStanding`, #2992):
The durable membership tier on `CharacterCovenantRole.standing` — CORE or MINOR. Orthogonal to both Covenant Role (combat power) and Covenant Rank (administrative authority); a third membership axis answering "how fully is this character sworn in," not "what do they do" or "what can they administer."
_Avoid_: membership tier, membership level (ambiguous with character level).

**Core Member**:
`MembershipStanding.CORE` — the default, durable full membership standing (today's pre-#2992 behavior unchanged): sworn in through the level-band gate, may engage either the primary or secondary lane, and is the only standing `swear_core` upgrades a member to.
_Avoid_: full member (descriptive only, not the field's display label), sworn member.

**Minor Member**:
`MembershipStanding.MINOR` — guest standing (#2992): rides the secondary-vow lane (#2641, ADR-0159) exclusively, at `SecondaryVowConfig` potency, and may engage that lane without an engaged primary of their own (the one waiver `validate_secondary_engage_rules` grants a MINOR row — a guest's minor vow may be their only lit vow). Pressing Engage asks for the primary lane, so for a minor member the button is off and says why; the secondary lane lights by itself beside a covenant mate. A change of role keeps the standing (#5794). Bypasses `add_member`'s level-band join gate (`assert_membership_level_allowed`). DURANCE-only — `CharacterCovenantRole.clean()` rejects MINOR standing on any other `CovenantType` (`MinorStandingDuranceOnlyError`), and rejects engaging the primary lane (`MinorStandingRequiresSecondaryEngageError`, raised up front by `set_engaged_membership`). A core member may voluntarily `step_back_to_minor`; a minor member may be sworn up via `swear_core` (re-runs the level-band gate). Counts for co-presence like any active member — a lone core member with an engaged minor guest is no longer dark for auto-engage purposes.
_Avoid_: guest, associate, hanger-on (none are this codebase's field vocabulary — the display label is "Minor Member").

**War Covenant / Covenant of Battle**:
The `CovenantType.BATTLE` covenant — an oath sworn to a martial cause. A STANDING one can stand down into dormancy and *rise again* through a "call the banners" rise ritual; a CAMPAIGN one dissolves when its defining story concludes.
_Avoid_: setting active=true / "activating" a covenant (a dormant covenant rises via ritual, it is not flipped on).

**Covenant of the Court**:
The `CovenantType.COURT` covenant — a master/servants oath: a single powerful leader and the servants/apprentices/acolytes sworn to them across a wide power gulf (by design ≥1 power tier), explicitly not a co-adventuring party (e.g. "the Court of Shadows" serving the Shadowlord). Lets a peerless puissant hold a covenant role. The leader may be a worshipped being's avatar sheet (the avatar sheet is the master); a Chosen may serve her own patron's Court. (ADR-0057, ADR-4439-A.)
_Avoid_: retinue covenant (descriptive only), guild, household, mentor bond.

**Court Pact**:
The per-(Court covenant, servant) sworn-fealty bond (`CourtPact` in `world/covenants/models.py`).

**Court summons**:
A directed-offer summons from a Court master's role targeting a specific
servant (#2050). The servant accepts (starting the mission run with court
engagement + grant-ceiling credit) or declines (dropping affection + bumping
the refusal streak). Three refusals fire the master's escalation pool. The
primitive is generic on `npc_services` — any `NPCRole` can direct an offer; the
Court layer contributes its escalation config (`CourtGrantConfig
.summons_refusal_escalation_threshold` / `.summons_refusal_escalation_pool`).
See ADR-0102.
Active while `released_at IS NULL`; at most one active pact per `(covenant, servant_sheet)`
(partial-unique constraint). Carries `granted_pull_cap` — the master-set ceiling on the servant's
Court-role thread pull level. A servant with no active pact has an effective cap of 0 and cannot
pull their Court-role thread at all; the grant is the gate. Sworn via `swear_court_pact`; released
via `release_court_pact`; queried via `active_court_pact_for`.
`granted_pull_cap` is negotiable post-swearing (#1718) via a formal petition
(`OfferKind.COURT_GRANT`) or an emergency thread-bond draw — both monotonic, never decreasing.
_Avoid_: mentor bond, patron, indenture.

**Court mission / mission-driven engagement**:
The engagement gate for a Court servant: `can_engage_membership` is
`is_on_organization_business(character_sheet, covenant.organization)`
(`world/societies/on_business.py`, #2731), the same check an organization thread's free
boost uses. It is True when the servant stands in a room the Court's organization holds,
shares her scene or fight with a person the organization has an opinion of (its reputation
outside the Unknown band, or a nonzero `NpcRegard` held by the Court's leader, favorable or
hostile; #1717), or is a participant in an ACTIVE mission whose
`source_offer.role.faction_affiliation` matches the Court's organization, or in an active
story that names that organization as a subject (`StoryProtectedSubject`). The check is scene-wide, not
per-technique or per-target — a servant may only engage their Court role while
on active business for the Court's org, or while someone their master cares
about is right there with them.
_Avoid_: mission assignment (use "Court mission").

**Court Regard Pull Modulation**:
The Court covenant's stake in the magic app's Pull Target Modulation seam
(#1831): a Court servant's COVENANT_ROLE thread pull can be empowered by scaling
off the Court leader's signed `NpcRegard` (#1717) for the pull's live target,
sign-directed by the pull effect's authored Regard Polarity (offensive/protective/
neutral). Full entry: magic app glossary ("Regard Polarity", "Court Regard
Modulation", "Pull Target Modulation").
_Avoid_: regard bonus (ambiguous — regard itself is signed, but the polarity
match is what gates empowerment, not the raw value).

**Covenant Role**:
The combat-power axis of membership: a role's Sword/Shield/Crown combat-identity blend (`sword_weight`/`shield_weight`/`crown_weight`, summing to 1 on primary roles — not a single archetype pick, #2529, ADR-0149), speed_rank, role bonuses, and COVENANT_ROLE Thread-pull eligibility. Orthogonal to authority.
_Avoid_: rank, position, office, archetype (retired single-enum field).

**Secondary Vow (membership)**:
`CharacterCovenantRole.is_secondary` (#2641, ADR-0159) — a SECONDARY vow membership, held alongside a character's PRIMARY (`is_secondary=False`) vow of the same covenant type: fills a group gap or enables a hybrid fantasy, never a replacement for a real specialist. At most one engaged PRIMARY and one engaged SECONDARY per (character_sheet, covenant type). A secondary requires an engaged primary of the same type, may not share its ANCHOR role with that primary ("no same-vow secondary"), and its COVENANT_ROLE thread level is capped at the primary's. Chassis layers (Layer 1 combat-identity blend above, Layer 3 defense/gear/stat scaling) never read a secondary membership; Layer 2 (Technique Specialty) and Layer 4 (Situational Perk) do, scaled down by `SecondaryVowConfig.potency_tenths` (seeded ×0.6). A secondary also resolves at its anchor role only — no sub-role graduation, no deep rungs, no signature, no unique name — and its `TIER_FLOOR` Outcome Guarantees bind one tier weaker; `BOTCH_IMMUNITY` is unweakened (no numeric field to soften).
_Avoid_: primary role / primary (this codebase already uses "primary" for the anchor-vs-sub-role axis on `CovenantRole.parent_role` — a role with no `parent_role` is a "primary role" in THAT sense regardless of whether the membership holding it is a character's PRIMARY or SECONDARY vow; don't conflate the two "primary"s), off-hand vow, minor vow.

**Technique Specialty**:
A role's per-vow reward for casting techniques carrying a specific `magic.TechniqueFunction` label (`CovenantRoleTechniqueSpecialty`, NK `(covenant_role, function)`, `multiplier_tenths`) — **Layer 2** of ADR-0149's four-layer vow-power model. Unlike the combat-identity blend above, valid on both primary roles AND sub-roles, and a sub-role's rows ADD to the parent's rather than replacing them (a specialized/promoted member reads as strictly more specialized). Read by `covenant_role_specialty_power_term` (`world.magic.services.power_terms`). See the magic app glossary's "Technique Function" for the shared vocabulary. (#2443, ADR-0149's 2026-07-20 amendment.)
_Avoid_: conflating with the combat-identity blend (a coarser SWORD/SHIELD/CROWN axis) or with role-granted specialized technique *variants* (`CharacterTechnique.role_source`, a different #2022 mechanism).

**Defense Style**:
`DefenseStyle` (`world.covenants.constants`, #2533, ADR-0149 Layer 3) — how a covenant vow
defends: GEAR_SOAK (armor is the defense; labelled "Mitigation" since #4759, stored value
unchanged), EVASION (not being there is the defense), BARRIER (force/warding is the defense).
Code-defined vocabulary, not lore-repo content — Layer 4's
situational perks (#2536) key on these labels, and each style must have a distinct
shine-situation in that perk set (2026-07-20 niche ruling; exact tuning numbers are secondary).
_Avoid_: defense type, defense mode, archetype.

**Focus pick**:
A thread perk made for a vow (`VowFocusPick`, a proxy of `ThreadPerk` whose kind is covenant role;
#4759, widened by #4458). A vow holder buys it with the perk points her vow thread earns from its
level, through `world.magic.services.perks.buy_thread_perk`, and the purchase is a
`ThreadPerkHolding` on that thread. Its payload is the existing vow rows (added effects,
situational perks, vow stat scaling) that point at it through `focus_pick`; a row with no pick is
the base vow and applies to every holder. Every reader of those rows (the cast-time added
effects, the situational perk collector and `world.mechanics.services.vow_stat_scaling_bonus`)
skips a pick row for a holder whose thread does not hold that perk while it is active. A pick's
price comes from its `value` and its limits (`ThreadPerkLimit`, priced by
`world.covenants.focus_picks.pick_price`) and is paid from the thread's free perk points. A pick
has no fixed level of its own: its `min_thread_level` can be any thread level. Refunding the perk
changes it again, and the game refuses a refund in a scene. A secondary vow gets none. A
sub-role holder is offered the anchor's perks and the sub-role's (`choosable_role_ids`).
_Avoid_: talent, feat, perk (a situational perk is one kind of payload a pick can carry),
specialization (that is the resonance sub-role), pick level, pick budget, Rite of Re-swearing (all
removed by #4458; a thread perk is bought and refunded instead).

**Combat style**:
How a character was taught to fight with magic (`CombatStyle`, `CharacterSheet.combat_style`,
#4759): a Defense Style plus `armor_share_tenths`, how much of their armor counts. It replaced the
vow's per-role defense profile (dropped in #4975, ADR-4975): a
character with no style has no Defense Style and all their armor counts. Gear compatibility is
the style's too: a weapon or armor kind works with a vow only when the style lists the kind and
the vow, while clothing and jewelry always do.
Since #4884 it also has a **style skill** (its own Magic skill), a **hit stat** (the stat a
Strike hits with), the Traditions that teach it, the vows it works with and its weapon and
armor kinds (`CombatStyleGear`). A style can be ticked as taught by every Tradition, or as
working with every vow, instead of listing them (#5961). A vow it does not list gives her
nothing (#5967). Since #4921 a player chooses it in character creation from
the styles her Tradition teaches (`CharacterDraft.selected_combat_style`; the Gift stage's step
reads "Fighting style", the demo's label), and the Sphinx says whether it suits a vow.
_Avoid_: technique style (`TechniqueStyle` is how a Path or Gift casts, a different thing),
fighting stance, defense profile (the removed per-vow table).

**Style lapse**:
A combat style's skill not counting on one roll because the character is not fighting its
way (`StyleLapse`, `world.covenants.style_fit`, #4884): an attack with a weapon kind the
style does not list, a defense in armor it does not list, or a held vow it does not list.
The hit stat, defense type and armor share still apply; the breakdown strikes the style
through and says why. Never a refusal.
_Avoid_: style penalty (nothing is subtracted), off-style block.

**Situation**:
A code-defined label (`world.covenants.perks.constants.Situation`, a `TextChoices`) naming a precise, testable game-state condition a `VowSituationalPerk` can key on — e.g. `AT_RANGE`, `TARGET_DISTRACTED`, `ALLY_LOW_HEALTH`. Each value has exactly one registered evaluator (`world.covenants.perks.evaluators.SITUATION_EVALUATORS`, signature `(SituationContext) -> bool`). Adding a new Situation to the library is a code change (one enum value + one evaluator); attaching an existing Situation to a perk is a content edit forever after (#2536, ADR-0151, ruling 5).
_Avoid_: condition (that's `conditions.ConditionInstance`, a different, stateful applied-effect system a Situation evaluator may READ but never IS), trigger (Situations are polled/evaluated, not event-subscribed).

**Situational Perk**:
`VowSituationalPerk` — a `CovenantRole`-authored, deterministic bonus that fires when its attached Situations all hold (AND composition) for the ACTING character's resolution moment (a cast or a check), never on the perk-holder's own timer — **Layer 4** of ADR-0149's four-layer vow-power model, "the point of vows." Carries a `beneficiary` (SELF/COVENANT_ALLIES/WHOLE_GROUP — group-granting perks are first-class, not an edge case), an `effect_kind` (all four values live: POWER_BONUS/CHECK_BONUS shipped slice 1; TIER_FLOOR/BOTCH_IMMUNITY wired slice 2 — see Outcome Guarantee), an `announce_template`, and (TIER_FLOOR-only) a `floor_success_level`. Valid on both primary roles and sub-roles — a sub-role's perks ADD to the anchor's, mirroring Technique Specialty's ADD semantics, never Layer 1's anchor-only rule. No negative magnitudes anywhere (`PositiveIntegerField` — structural): a vow's weakness is the absence of a beneficial perk in that situation, never a malus. A POWER_BONUS or CHECK_BONUS perk is sized like a buff: its authored tenths are a share of one level's width at the rung of the HOLDER's vow thread (the COVENANT_ROLE thread on the perk's role anchor), so a covenant mate's perk helping someone else is sized by the mate, and a holder's other threads add nothing (#5093). (#2536, ADR-0151/ADR-0152.)
_Avoid_: proc, buff (both imply chance or unconditional — a Situational Perk is deterministic and conditional by design), trait.

**Perk Rung**:
`VowSituationalPerkRung` — an escalation tier on top of a `VowSituationalPerk`'s base Situations (e.g. a defense perk that intensifies further when allies are hurt, further still against Abyssal attackers). Resolution is strictly cumulative: rung N's required Situations = the perk's base Situations ∪ the extra Situations of rungs 1..N, so a higher rung can never fire without every lower rung's condition also holding; the highest qualifying rung's `magnitude_tenths` REPLACES the base value (never sums with it). (#2536, ADR-0151.)
_Avoid_: tier (ambiguous with power/opposition tiers elsewhere), level (that's thread level, a different scaling axis Perk Rungs sit on top of, not instead of).

**Outcome Guarantee**:
A `TIER_FLOOR` or `BOTCH_IMMUNITY` `VowSituationalPerk` firing and raising a `perform_check` outcome to an authored floor — Apostate's can't-botch principle (ruling 3): a character's specialization shouldn't be able to botch at the thing their vow is for. ABSOLUTE, never thread-scaled and never thread-gated (unlike `POWER_BONUS`/`CHECK_BONUS`, which do both) — a low-thread holder's guarantee is exactly as reliable as a high-thread holder's. Resolved by `world.checks.services._apply_outcome_guarantees`, called AFTER the outcome is determined (both the rolled and test-rig forced paths), and announces only when it actually altered the outcome (not merely eligible). (#2536 slice 2, ADR-0152.)
_Avoid_: bonus, buff (both imply an additive numeric change — a guarantee is a floor substitution, never additive).

**Tier Floor**:
`PerkEffectKind.TIER_FLOOR` — an Outcome Guarantee kind: the resolved `success_level` cannot land below the perk's authored `floor_success_level` (canonical −10..+10 scale, `VowSituationalPerk`-only field, `clean()`-required on TIER_FLOOR rows and rejected on every other `effect_kind`). The replacement outcome is the current `ResultChart`'s lowest outcome at/above the floor, falling back to the global `CheckOutcome` table, or a no-op if none is authored. (#2536 slice 2, ADR-0152.)
_Avoid_: result tier, OutcomeTier (retired enum — see `world.magic.services.sanctum_install`'s historical `CRITICAL_FAILURE_SUCCESS_LEVEL`; do not resurrect the name for this field).

**Botch Immunity**:
`PerkEffectKind.BOTCH_IMMUNITY` — an Outcome Guarantee kind sharing `TIER_FLOOR`'s floor mechanism with no field of its own: it binds only when the raw outcome is already a botch (`success_level <= world.checks.constants.BOTCH_SUCCESS_LEVEL_MAX`, the centralized botch-boundary constant) and floors it at the least-bad non-botch level (`BOTCH_SUCCESS_LEVEL_MAX + 1`). Never suppresses a botch silently — it downgrades to a plain failure and announces the perk that did it. (#2536 slice 2, ADR-0152.)
_Avoid_: crit immunity, botch protection (both suggest prevention rather than the downgrade-after-the-fact this mechanism actually performs).

**Beneficiary (perk)**:
The `PerkBeneficiary` axis on a `VowSituationalPerk` (SELF / COVENANT_ALLIES / WHOLE_GROUP) deciding who benefits when the perk fires at ANOTHER character's resolution moment: SELF fires only for the perk-owning holder's own actions; COVENANT_ALLIES fires for a co-present covenant-mate's action but structurally excludes the holder's own; WHOLE_GROUP fires for both. "Covenant-mate" here means a non-departed role (`left_at__isnull=True`) in a covenant the ACTING character is actively engaged in, AND physical co-presence for this resolution (same combat encounter / same active Scene) — the CANDIDATE mate's own `engaged` flag is irrelevant (#2536 reversal, Tehom 2026-07-20, ADR-0152: a KO'd or disengaged mate still in the fight keeps contributing group perks, so losing allies mid-encounter never weakens the survivors — no death-spiral); the ACTING character's own engagement is still required (stark-power rule, untouched). A member sharing a covenant but not co-present, or who left the encounter (FLED/REMOVED), does not extend or receive group-beneficiary perks (#2536, ADR-0151/ADR-0152 — see `world.covenants.perks.services`'s module docstring for the deliberately different provenance-situation rule).
_Avoid_: recipient, target (Situation's own `target` field is the acting character's action target, an unrelated concept — do not conflate).

**Vow-scaled maneuver effect**:
A `VowStatScaling` row whose `modifier_target` is a target in the "maneuver_effect" category (for example one scoped to "Rally: surge intensity" or "Interpose: partial protection"): an engaged holder of the role adds `bonus_per_level` for every 10 levels of her vow thread (`thread_rung`) to that maneuver effect's value, read through `world.mechanics.effect_targets.effect_value`. This is how a vow makes a maneuver stronger; it replaced the vow-only per-role action scaling table and its action keys, which #4783 removed. A Rally surge intensity of 200% doubles the band's intensity; the band's control change and condition are not scaled. (#4783, was #4739 and #2529.)
_Avoid_: surges given, covenant scaled action, action scaling (the removed table's names).

**Perk Scope**:
A `VowSituationalPerk` column narrowing WHEN a fired perk applies, distinct from a Situation
(which asks whether the game state itself holds): `mission_category`/`mission_template` (FKs,
CHECK_BONUS-only) and `battle_action_kind` (`BattleActionKind` CharField, CHECK_BONUS or
POWER_BONUS only) — `clean()` rejects each column authored outside its valid `effect_kind`
set. Every non-empty scope column on a row must match (AND); an empty scope always matches.
Checked by `perk_scope_matches` (`world.covenants.perks.services`), the single seam both fired-
perk delivery providers filter through. (#2536 slice 3, ADR-0153.) `roll_kind` ("Applies to",
CHECK_BONUS only, #5092) is a fourth: blank is any roll, `ATTACK` is an **Attack roll** (below).
_Avoid_: filter, condition (both are used elsewhere for different mechanisms — Scope is
specifically these typed columns, not a general predicate).

**Ally finder**:
The function a situation about an ally registers in `SITUATION_ALLY_FINDERS`
(`world.covenants.perks.evaluators`) that names WHICH covenant-mate made it true (their sheet id);
the situation's yes/no evaluator is "the finder found someone". It fills a perk announce line's
`{ally}`. (#5092.)
_Avoid_: ally resolver, helper.

**Attack roll**:
The one roll per attack on an opponent that a perk scoped "Applies to: Attack rolls" boosts: a
plain Strike's hit roll, an attack technique's roll (a cast at an opponent, a joust pass), and an
enchanted Strike's technique roll (not its hit roll). Never a dodge or defense roll, a cast at
oneself or an ally, a clash contribution, a penetration or damage roll. Marked by the roll's
caller on `SituationContext.roll_kind` (`PerkRollKind.ATTACK`). (#5092, ADR-5092.)
_Avoid_: attack technique roll (the first name, before plain Strikes were included), offense
check (the resolver's name covers non-attack casts too).

**Champion Duel (situation)**:
`Situation.CHAMPION_DUEL` — holds when the SUBJECT is a participant in a `CombatEncounter` whose
`is_champion_duel` flag is True, stamped exclusively by `world.battles.services
.open_champion_duel` (never by the siege-engine skirmish path, which shares the same duel
helper but carries no Champion-role requirement). A Situation, not a Perk Scope — see ADR-0153
for why. (#2536 slice 3, Battle wiring.)
_Avoid_: duel scope, battle scope (this is evaluated as game state, not authored as a scope
column).

**Combat Opened From Parley**:
`Situation.COMBAT_OPENED_FROM_PARLEY` — holds for the entire lifetime of a `CombatEncounter`
whose `opened_from_parley` flag is True, stamped by `world.combat.cast_seed
.seed_or_feed_encounter_from_cast` only when it CREATES (never feeds) an encounter from a
hostile cast landing inside an active, non-Battle-backed Scene, and by a standoff that either
side breaks (#4808, #5671) — "this fight started as a conversation that turned hostile." v1 approximation: the flag never clears once set, even long
after the fight's opening moment has passed. (#2536 slice 3, Task 4.)
_Avoid_: ambush (a related but narrower/stricter situation — see Ambush Underway below; the two
are not synonyms, `opened_from_parley` alone is one of two OR'd triggers for it).

**Ambush Underway**:
`Situation.AMBUSH_UNDERWAY` — holds only during ROUND 1 of a `CombatEncounter` that opened as a
surprise: either `opened_from_parley` is True, or a round-1 `CombatRoundAction` with
`from_entrance=True` exists (a dramatic technique-entrance opener, #2183). False from round 2
on regardless of how the fight opened — a documented v1 approximation trading precision for
zero new polling machinery. (#2536 slice 3, Task 4.) Enemies who attack first out of a standoff
ambush the party, as the party ambushes them by striking first (maintainer ruling 2026-12-23,
#5671); the perk's Origin Side says whose ambush it answers.
_Avoid_: surprise round, first strike (neither is this codebase's vocabulary for the mechanic).

**Ally Intercepted for Me**:
`Situation.ALLY_INTERCEPTED_FOR_ME` — holds when a covenant-mate of the HOLDER, co-present in
the SUBJECT's encounter, has an armed (`is_ready=True`) INTERPOSE declaration THIS round
targeting the subject specifically or guard-anyone (`focused_ally_target=None`). Ratified v1
judgment call: DECLARED-guard semantics — "the guarded moment is the situation," it does not
wait for the interpose to actually intercept damage (see ADR-0153 for the rejected
fired-marker-persistence alternative). Uses the same covenant-mate batching Ally Low Health
uses (one declarations query + one batched membership query, no queries in loops). (#2536
slice 3, Task 5.)
_Avoid_: guarded, protected (too generic — this is specifically an ARMED DECLARATION, not a
resolved block).

**Attacker Affinity**:
`Situation.ATTACKER_AFFINITY` (renamed from its original Abyssal-only situation, parameterized
#2623) — holds
when the DEFENSE-side `SituationContext.attacker` is typed to the row's authored `affinity` axis
(required Situation Parameter, an `Affinity` row (Celestial, Primal or Abyssal) — no longer
hardcoded to Abyssal). A `CombatOpponent` with a non-empty authored `affinity` matching the row's
axis is definitional (checked first, `threshold_percent` ignored); otherwise falls back to a
reachable `ObjectDB`'s `CharacterAura` — with `threshold_percent` set, that axis's Decimal
percentage must be ≥ the threshold; unset, the aura's `dominant_affinity` must equal the axis
(the pre-#2623 behavior, now the parameterless default). `None` — and this Situation False — on
every offense-side resolution, where `attacker` is never populated. The first Situation to read
the Defense-Side Seam (below). (#2536 slice 3 Task 6; renamed + parameterized #2623, ADR-0154.)
_Avoid_: attacker abyssal (superseded name — the family now covers all three axes, not only
Abyssal); target abyssal/target affinity (Situation's `target` field is the acting character's
OWN action target — an unrelated concept on offense; `attacker` is the incoming threat on
defense).

**Chosen Ground (situation)**:
`Situation.ON_CHOSEN_GROUND` — holds when the SUBJECT is a participant in a `CombatEncounter`
whose `on_chosen_ground` flag is True — "the fight was won yesterday." Mirrors Champion Duel's
shape exactly: one cached FK read off the resolution's participant, False outside combat.
Stamped exclusively at encounter-CREATE time by `world.combat.chosen_ground
.compute_on_chosen_ground`, called from the three PC-vs-NPC encounter-creation seams
(`seed_or_feed_encounter_from_cast`, `create_lethal_duel`, `open_place_encounter`) — never by
`create_pvp_duel` (PvP is never lethal). True iff the encounter's room holds a `Prepared
Ground` whose preparer is physically present there. (#2646.)
_Avoid_: home field, terrain advantage (this codebase's term is Chosen Ground / Prepared
Ground, not a generic RPG "home turf" bonus).

**Prepared Ground**:
`world.room_features.models.PreparedGround` — a room a character has readied as their
battleground ahead of time. Plain FK to `RoomProfile` (a room may hold several characters'
prepared grounds) but `prepared_by` is a OneToOne to `CharacterSheet` — one active prepared
ground per character; re-preparing elsewhere MOVES the row (`update_or_create`), never stacks
a second one. Recorded by `world.covenants.perks.services
.record_ground_preparation_from_cast` — a RIDER on an out-of-combat standalone cast of a
perception technique by a character holding an active engaged `CharacterCovenantRole`
whose `covenant_role.prepares_ground` flag is set (data-authored — not every role prepares
ground). "The vow never hands you a new verb": this is not a new player action, it answers to
an existing one (the cast). Consumed by Chosen Ground's evaluator via `CombatEncounter
.on_chosen_ground`. (#2646.)
_Avoid_: scouted location, home base (this codebase's term is Prepared Ground).

**Wind-up**:
A telegraphed NPC attack: a `ThreatPoolEntry` with `windup_rounds > 0` commits to a
`PendingOpponentAttack` at declaration instead of a same-round `CombatOpponentAction`, and
matures `windup_rounds` rounds later — pre-armed, not a mid-round interrupt (mirrors ADR-0118's
guardian-reaction shape, extended in ADR-0161). `Situation.ENEMY_WINDUP_UNDERWAY` holds for its
whole not-yet-matured lifetime; `ENEMY_WINDUP_CALLED_OUT` additionally requires `called_out`
(see Callout, below). `windup_telegraph` (blank → a generic fallback line) is the authored
broadcast text. (#2637.)
_Avoid_: charge-up, cast time (those describe a caster's own resolution delay, not an NPC's
authored multi-round threat).

**Interception (wind-up)**:
A PC's landing hit (damage > 0) on a winding-up opponent, adding `downgrades` to its
`PendingOpponentAttack` — `+1` blind, `+2` if the wind-up was called out. `downgrades >= 3`
(the "perfect chain") fully cancels the attack; below that, matured damage scales down
(`x(1 - 0.25*downgrades)`, floored at `x0.25`) via `CombatOpponentAction.damage_scale`. No new
button — rides the existing PC-attack-lands-damage moment (`_apply_windup_interception_rider`,
called from `_resolve_pc_action`). Distinct from `ALLY_INTERCEPTED_FOR_ME`'s guardian
INTERPOSE — this interception is offensive (a PC striking the winding-up opponent), not
protective. (#2637, ADR-0161.)

The PC-side sibling (#2705, ADR-0190) reuses this exact `downgrades` vocabulary for a
`SustainedAction` — any landing hit on a sustaining PC adds a flat downgrade
(`_apply_sustained_erosion_rider`, no blind/called-out split, since a PC's commitment is
telegraphed publicly the moment it's declared) until `downgrades >= absorption_budget`
breaks it. See `world/combat/AGENT_GLOSSARY.md`'s Sustained Action / Absorption Budget
entries for the full PC-side shape.
_Avoid_: cancel, interrupt (a single interception downgrades; it does not by itself cancel).

**Callout (wind-up)**:
The v1, partially-passive auto-callout: `CovenantRole.calls_out_windups` — when an engaged
member holds a flagged role (or rides its `parent_role`'s flag, mirroring
`blend_weight_for`), the FIRST wind-up telegraphed each round in that member's encounter is
automatically marked `called_out=True` (at most one call-out per round per encounter). Picks
THAT a wind-up gets called, not WHICH one when several telegraph the same round — choosing
WHICH is the flagged player-directed upgrade path, not yet built. (#2637 design 6.)
_Avoid_: The Know (a lore-repo niche name for a role archetype that might carry this flag —
the mechanic itself is generic data, not tied to any one authored role).

**Sent Flying / Consequence Moment**:
The plummet pattern's first "in-flight" clone, and the template for future consequence
events (#2638, ADR-0162): a `sends_flying` `ThreatPoolEntry`'s attack that lands damage
> 0 applies the seeded "Sent Flying" marker `ConditionTemplate` — a produced, reactable
moment, dual-dispatched loud ("X is sent FLYING by the blow!"). The moment is
IMMEDIATELY answerable by an armed guardian INTERPOSE (one more reaction this round, no
cap since #4676, no skill roll — a mid-air catch is a binary rescue, not gradeable
damage mitigation, unlike mundane Interpose); a caught victim's marker clears with a
celebration naming the catcher (+ the wind-up's caller, if the source attack was called
out). Left unanswered, the marker resolves EXPLICITLY at the end of `resolve_round` —
never a per-round DoT tick, and never the generic condition-duration countdown (the
template is `PERMANENT`, not a literal `ROUNDS`/1, so it can't race that tick) — either
launching the victim into an existing CHASM `Position` (handed off entirely to the
plummet system's own `maybe_emit_fall`/`begin_plummet` machinery) or debiting
`floor(sent_flying_damage * SENT_FLYING_IMPACT_FRACTION)` Physical damage through the
standard damage path with NO extra narration. `Situation.ALLY_SENT_FLYING` holds while a
covenant-mate currently carries the marker (mate scoping mirrors `ALLY_LOW_HEALTH`).
"Rescues are loud; absences are unremarked" — the same celebrate/silence boundary the
wind-up family already established.
_Avoid_: knockback (that's `ThreatPoolEntry.on_hit_consequence_pool`'s existing
MOVE_TO_POSITION effect — a same-instant reposition with no reactable window; Sent
Flying is specifically the plummet-pattern clone: marker + window + explicit
resolution), stun (Sent Flying never gates the victim's own actions — it is purely a
consequence-in-flight marker for OTHERS to answer).

**Defense-Side Seam**:
The evaluation point making situational perks reachable on a defender's OWN roll, not only the
attacker's: `SituationContext.attacker` (populated only here, `None` on every offense-side
resolution) threaded by `world.combat.services.resolve_npc_attack` into the defender's real
`perform_check` call — the ONLY defense-check site doing so in v1. Reuses the existing
`applicable_perks`/`_PerkResolver`/delivery-seam machinery rather than a parallel defense
pipeline (see ADR-0153's rejected alternative). Makes CHECK_BONUS/TIER_FLOOR/BOTCH_IMMUNITY
perks — including `ATTACKER_AFFINITY`-gated ones — fire on defense for the first time. (#2536
slice 3, Task 6, ADR-0153.)
_Avoid_: defense pipeline (there is no separate one — that was the rejected design).

**Situation Parameters / `SituationParams`**:
The typed knobs authored on ONE situation-requirement row (`VowSituationalPerkSituation` or
`VowSituationalPerkRung`), carried via `SituationRequirementMixin` (`world.covenants.models`,
#2623): `threshold_percent` (0-100, percent-shaped floors — aura-axis floor, ally-health
fraction), `count_threshold` (count-shaped floors — surrounded lock count, minimum affection),
`affinity` (FK to `Affinity`, the axis selector for attacker typing), `origin_side`
(`SituationOriginSide` — see below). Which situation reads which params — and which it
REQUIRES — is `SITUATION_PARAM_SPECS` (`world.covenants.perks.constants`); the mixin's `clean()`
enforces both directions, mirroring the per-effect-kind gating already on
`VowSituationalPerk.clean()`. Null/blank on every field = the pre-#2623 parameterless behavior
(the evaluator's module-constant default) — parameterless rows are byte-identical to before
#2623, not a breaking change. `.params` (a property on the mixin) builds the frozen, hashable
`SituationParams` dataclass (`perks/context.py`) an evaluator actually reads; `_PerkResolver`
keys its evaluation cache on `(situation, params, holder_pk)` so a rung can re-require the same
situation at a tighter parameter than its base row. See ADR-0154.
_Avoid_: situation config, situation options (this codebase's term is Situation Parameters,
plural columns on the requirement row itself — not a separate config object).

**`SituationOriginSide`**:
The `TextChoices` (`world.covenants.perks.constants`, #2623) an `origin_side` Situation
Parameter takes: `OURS` ("our side sprang it") or `THEIRS` ("their side sprang it"), blank =
side-blind (today's pre-#2623 behavior). Read by `AMBUSH_UNDERWAY`/`COMBAT_OPENED_FROM_PARLEY`
against `CombatEncounter.initiated_by_pc_side` (below) — `OURS` requires
`initiated_by_pc_side is True`, `THEIRS` requires `is False`, and a `NULL` initiator with a
non-blank `origin_side` means the situation does not hold (direction unprovable, never guessed).
v1 side model: the subject is always a PC, so PC-side = "ours" — a PvP refinement is out of
scope until PvP encounters thread perks at all. See ADR-0154.
_Avoid_: attacker side, defender side (this axis is about who OPENED the encounter, not who is
attacking/defending within it — a different question from `SituationContext.attacker`).

**`initiated_by_pc_side`**:
`CombatEncounter.initiated_by_pc_side` (`world.combat.models`, #2623) — `BooleanField(null=True)`
recording who sprang a fight: `True` = a PC participant's action opened it, `False` = the
opposing side did, `NULL` = unknown/undirected (duels, battles, staff-opened). Stamped `True`
unconditionally by `world.combat.cast_seed.seed_or_feed_encounter_from_cast` at CREATE — every
verified encounter-creation path today is PC-cast, so no code path can stamp `False` yet; that
gap is recorded honestly in ADR-0154 rather than papered over with an invented NPC-aggression
system. `False` is admin/GM-stampable in v1 (exposed in combat admin); the first
NPC-initiated-encounter service to land stamps it at creation. Read by `origin_side`-parameterized
situations (above).
_Avoid_: aggressor, first_mover (this codebase's field name is `initiated_by_pc_side` — a
PC/NPC-side fact, not a per-participant aggressor flag).

**Dormant Vow**:
An active `CharacterCovenantRole` membership that is currently DISENGAGED — the vow still
exists, but its Situational Perks do not fire while it sits unengaged. Ruling 2's "loud OFF
state" (#2536 slice 3, Task 7, ADR-0153): rather than silently doing nothing, a dormant vow
that WOULD have answered a resolution announces so — see Dormant Perk Firing below. A mate's
own dormancy is invisible to this mechanism entirely (only the SUBJECT'S OWN disengaged
memberships are ever dormant-checked — never a co-present ally's).
_Avoid_: inactive covenant, un-sworn (a dormant VOW is still sworn and still active — only its
`engaged` flag is False; do not conflate with "setting active=true" language the War Covenant
entry above already warns against for a different mechanic).

**Dormant Perk Firing**:
The result of `dormant_perk_firings` (`world.covenants.perks.services`) — every
`VowSituationalPerk` on the subject's own Dormant Vow(s) that WOULD have fired (same
`_PerkResolver` situation evaluation plus the Task-1 Perk Scope filter) had the role been
engaged. `announce_dormant_perks` delivers the exact line `"your vow lies dormant —
{perk.name} would have answered here"` to the HOLDER ALONE (a WHISPER-mode `Interaction` +
direct telnet `.msg()`) — NEVER the room, deliberately unlike `announce_fired_perks`'s room
broadcast for a LIVE firing (see ADR-0153 for why: a live firing is a spectacle for the scene, a
dormant notice is a private diagnostic for the one player it concerns). Wired into all three
fired-perk delivery seams, right after each one's own live `applicable_perks` call. Zero extra
queries when nothing is disengaged. (#2536 slice 3, Task 7, ADR-0153.)
_Avoid_: fired perk, live firing (the opposite concept — a Dormant Perk Firing is exactly the
firing that did NOT happen).

**Sphinx of Black Quartz**:
The diegetic Shroudwatch Academy vow-suitability oracle (#2640, ADR-0157), invoked
*"Sphinx of Black Quartz, judge my vow: [vow]."* A read-only report
(`world.covenants.sphinx.judge_vow`) that re-runs the kit∩role-demand join
`covenant_role_specialty_power_term` already uses, but as a **three-tier verdict**
instead of a resolution-time bonus — never pass/fail, and never a gate (soft-gate
ruling: a character may swear a vow the Sphinx warned about; Dormant Vow messaging
carries the informed-mismatch follow-through). The three tiers (`SphinxTier`):
- **TAKES** — "the vow will take": every authored demand is covered by the kit (or the
  vow is unauthored and makes no demands at all — an unauthored vow cannot reject).
- **DORMANT** — "the vow would lie dormant in places": at least one demand is covered,
  at least one is not.
- **NOT_YET** — "the vow will not take — yet": zero demands covered, paired with a
  shopping list of learnable techniques that would change the answer.
Surfaced three ways from one seam: the staff coverage audit (`audit_vow_coverage`,
built FIRST per the spec — every active anchor role × every active Tradition), the
player REST endpoint (self-character only), and the `sphinx <vow name>` telnet
command.
_Avoid_: qualification gate, prerequisite check (the Sphinx informs, it never blocks —
do not build a hard gate at role assignment on top of it).

**Insight (the)**:
The Know need's (scout/loremaster vows) once-per-fight ace (#2645). A character with an
engaged `CovenantRole.grants_insight` role, casting a perception technique in combat,
reads the fight and shares one entry drawn at random from the curated `InsightTableEntry`
table with an ally, the team, or themself — installing a large, narrowly-scoped, ONE-ROUND
condition. Once per encounter (`CombatParticipant.insight_used`); rides the existing cast per
the riding rule (no new button) — the skill expression is TIMING, holding the ace for the
moment that turns the fight. **Never instant-win** — that ceiling belongs to the audere arc;
enforced editorially by curation of the authored `condition` rows, not by any engine check.
Heavy, rare, and specific — distinct in weight from the light "Look out!" callout (#2637),
which is frequent/small/names-no-counter. Not a `VowSituationalPerk` (a deterministic,
always-on situational bonus) — the Insight is a single random draw, gated by a boolean role
flag, not the Layer 4 perk machinery above.
_Avoid_: situational perk, dormant vow (a different mechanism entirely — the Insight has no
dormant/disengaged variant, it simply doesn't fire off a disengaged role); "Look out!" callout
(the light, frequent sibling — see #2637, not this ace).

**Weakness Reading (the)**:
The Sage vow's boss-reading rider (#2665). A character with an engaged
`CovenantRole.reveals_weakness` role, casting a perception technique against a BOSS-tier
opponent, reads the boss and creates a `PendingSelection` from the boss's authored
`WeaknessPoolEntry` pool. The player chooses which weakness to actualize via the `select`
command; the chosen entry's `ConditionTemplate` is applied to the boss as a standing
enemy-side state for the rest of the encounter. Once per encounter
(`CombatParticipant.weakness_reading_used`); rides the existing cast per the riding rule (no
new button for the trigger). Distinct from the Insight (#2645): the Insight is a random draw
from a global table, while the Weakness Reading is a player choice from a per-boss pool, and
the condition persists (not one-round). "Anathema erodes; the Sage reveals what was always
true" — the actualized weakness is a standing enemy-side state, not an Anathema-style
authored delta.
_Avoid_: Insight (the random-draw sibling — see #2645); mage-scar weakness (a damage-type
vulnerability modifier on alteration templates, a completely different concept).

**Enhanced Assessment** (`CovenantRole.enhances_assessment`, #2716):
A covenant-role flag (initially the Sage) that grants a finer `consider` reading —
9-band fine bands + health/condition axes, vs. the 5-band coarse reading everyone gets.
Parallels `reveals_weakness` but is mechanically distinct: weakness reading is a
combat-active BOSS-only rider tied to PERCEPTION technique casts; enhanced assessment
is a pre-combat threat readout. The check still gates accuracy — this grants a better
tool, not a guaranteed result. Not coupled to `reveals_weakness`; other roles could
carry either flag independently.
_Avoid_: Sage reading (use **enhanced assessment** — the Sage is one source, not the mechanism).

**Pending Selection**:
`world.combat.models.PendingSelection` — a generic deferred player choice created during
combat resolution (#2665). The combat round is synchronous and cannot pause for a player
prompt; instead, a rider creates a `PendingSelection` and the player resolves it out-of-band
via the `select` command (telnet) or web endpoint. `selection_type` discriminates which
resolver handles it (currently `WEAKNESS`; future: `TAROT_DRAW`, etc.). The first consumer is
the Sage's weakness reading; the mechanism is intentionally generic so future menu-driven
archetypes can plug in without retrofit.
_Avoid_: the removed thread-crossing choice offers (#4458: a crossing's options are now thread
perks, `world/magic/models/perks.py`), which were domain-specific, not generic combat-scoped.

**Covenant Rank**:
The administrative-authority axis of membership: a per-covenant tier on the rank ladder (lower tier number = higher authority) whose capability flags gate invite / kick / manage / lead-rituals / request-gm. Orthogonal to Role. `can_lead_rituals` gates who may perform Covenant Sanctification and future covenant-led group rites (#708).
_Avoid_: role, level.

**Covenant Treasury**:
The `OrganizationTreasury` (`world.currency`) lazily created on a Covenant's backing `Organization` (`covenant_treasury(covenant)`, `world.covenants.treasury`, #2992). Any active member (core or minor) may `deposit_covenant_funds`; `withdraw_covenant_funds` is rank-gated (`membership.rank.tier <= treasury.spend_rank_max`, default 1 = Founder tier). Covenant treasury authority derives from `CharacterCovenantRole`, not `OrganizationMembership` — the societies-side generic-org membership services still refuse covenant orgs.
_Avoid_: covenant bank, covenant vault (this codebase's term is Covenant Treasury / `OrganizationTreasury`).

**GM Request (rank capability)**:
`CovenantRank.can_request_gm` (#2119) — the authority to post an open, broadcast
`GroupStoryRequest` asking any registered GM to run a story for the covenant.
Deliberately a *separate* flag from `can_invite`: admitting a member into the
covenant and petitioning an outside GM for oversight are different decisions,
and conflating them would let a recruiter unilaterally commit the covenant to
outside authority. The founder's rank holds it from the founding, and a leader gives it to any
rank (#5794). See `world/stories/AGENT_GLOSSARY.md`'s "Group Story
Request" for the request lifecycle this flag gates.
_Avoid_: can_invite (a distinct, narrower authority — see above), recruiter flag.

**Command Tier**:
The battle-command hierarchy axis of a `CovenantRole` (`command_tier`, #1710) — a
third axis alongside Role (combat power) and Rank (administrative authority),
settable only on `CovenantType.BATTLE` roles. See the battles app glossary for the
full Supreme/Subordinate Commander vocabulary.
_Avoid_: is_leadership (removed under #1027 — do not revive), rank.

**Champion (role flag)**:
`CovenantRole.is_champion_role` (#1710) — marks a Battle covenant role as eligible
to open/answer a single-combat duel for the covenant. See the battles app glossary
for "The Champion."
_Avoid_: duelist role, hero role.

**Mentor's Vow / Mentor Bond**:
A consensual bond pairing a higher-level mentor with a lower-level sidekick so a level-mismatched party scales fairly; the `MentorBond` record is active while `dissolved_at` is null.
_Avoid_: master/apprentice (a future flavor display-label only, with no model surface), patron, sponsor.

**Sworn Face** (`CharacterCovenantRole.sworn_as`, #4208, ADR-4208):
The `Persona` a vow was sworn under — one of the character's own, PRIMARY or ESTABLISHED, never a temporary mask. Presentation only: the world knows the vow by that face (the alt's sheet shows the alt's covenant, the roster names the alt), while the vow's mechanics stay on the sheet. Set once at joining (the active persona unless the service is told otherwise), carried across a role change, read by the sheet, the roster and `sheet/covenant`.
_Avoid_: persona-scoped membership (the row is sheet-keyed; only the face is persona-scoped), mask vow (a mask cannot swear).

**Vow added effect** (`VowAddedEffect`, #4581, ADR-4581-A):
A staff-authored payload a covenant vow adds to a technique cast: applied conditions, removed conditions, treatments and damage, the same shapes a technique carries itself. A header row (role, technique function, optional gift or technique, in or out of combat, one situation, whose casts it rides, how often, the holder's vow thread level it needs, and its severity, duration and damage scalers in tenths of what each lane's baseline gains per rung above that unlock, #5093) plus four child payload rows. Not a perk: a perk is a numeric bonus or outcome guarantee with an announced line; an added effect is something that lands on the cast. Never carries a behavior-altering condition (compulsion, charm, fear), which `clean()` refuses.
_Avoid_: vow rider (a rider is one of the five code-owned `CovenantRole` switches such as `grants_insight`), vow switch, vow perk (a perk is `VowSituationalPerk`).

**Upgrade (of a vow added effect)** (`VowAddedEffect.upgrades`, #4581):
The link by which one added effect replaces another for a holder who qualifies for both: a resonance sub-role's version of its parent role's effect, or a later-unlock effect on the same role. Every effect without the link adds. The replacement is decided before the once-per-round or once-per-fight limit is read, so a spent upgrade still suppresses the effect it replaces.
_Avoid_: override, evolution, tier-up (none is a field on the row).

**Added-effect firing** (`VowAddedEffectFiring`, #4581):
One recorded use of a once-per-round or once-per-fight vow added effect by one holder in one fight round. Play state in the combat ledger, written only when a cast lands (success level 1 or higher, not bounced by a ward), so a failed cast leaves the effect for the holder's next cast. Full entry: combat glossary.
_Avoid_: charge, cooldown (the ledger records a use; nothing counts down).
